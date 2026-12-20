package com.jarvis.local

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.Signature
import java.security.spec.ECGenParameterSpec
import java.security.spec.X509EncodedKeySpec
import java.util.Base64

/**
 * The bytes the phone signs must be exactly what the PC's SYSTEM helper rebuilds and verifies (unlock_agent.control_message,
 * check_control). tests/fixtures: lock_control_fixtures.json was made by the helper's own Python (and its own check_control
 * accepted every signature in it), so a mismatch here would mean a phone the helper rejects.
 */
class LockControlTest {
    private val fixtures = JSONObject(javaClass.classLoader!!.getResourceAsStream("lock_control_fixtures.json")!!.reader().readText())
    private val device = fixtures.getString("device")
    private val nonce = fixtures.getString("nonce")
    private val stamp = fixtures.getLong("time")

    private fun cases() = (0 until fixtures.getJSONArray("cases").length()).map { fixtures.getJSONArray("cases").getJSONObject(it) }

    private fun canonicalOf(case: JSONObject): String {
        val p = case.getJSONObject("payload")
        return when (case.getString("action")) {
            "click" -> LockControl.canonicalClick(p.getInt("x"), p.getInt("y"))
            "key" -> LockControl.canonicalKey(p.getString("key"))
            else -> LockControl.canonicalText(p.getString("hex"))
        }
    }

    private fun hex(bytes: ByteArray) = bytes.joinToString("") { "%02x".format(it) }

    @Test
    fun theSignedMessageIsByteForByteWhatTheHelperBuilds() {
        for (case in cases()) {
            val ours = LockControl.message(device, nonce, stamp, case.getString("action"), canonicalOf(case))
            assertEquals(case.toString(), case.getString("message_hex"), hex(ours))
        }
    }

    @Test
    fun signaturesTheHelperAccepted_verifyOverOurMessage() {
        // Python signed these (DER ECDSA SHA-256) and the helper's check_control accepted them: our bytes + Java's verifier agree.
        val key = KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(Base64.getDecoder().decode(fixtures.getString("spki"))))
        for (case in cases()) {
            val verify = Signature.getInstance("SHA256withECDSA").apply { initVerify(key) }
            verify.update(LockControl.message(device, nonce, stamp, case.getString("action"), canonicalOf(case)))
            assertTrue(case.toString(), verify.verify(Base64.getDecoder().decode(case.getString("sig"))))
        }
    }

    @Test
    fun theFingerprintIsTheOneThePcShowsAndTheHelperUsesAsTheId() {
        val spki = Base64.getDecoder().decode(fixtures.getString("spki"))
        assertEquals(device, DeviceIdentity.fingerprint(spki))
    }

    private fun softwareSigner(): Triple<LockControl.Signer, java.security.PublicKey, MutableList<ByteArray>> {
        val pair = KeyPairGenerator.getInstance("EC").apply { initialize(ECGenParameterSpec("secp256r1")) }.generateKeyPair()
        val signed = mutableListOf<ByteArray>()
        val signer = LockControl.Signer(
            device = DeviceIdentity.fingerprint(pair.public.encoded),
            sign = { data -> signed += data; Signature.getInstance("SHA256withECDSA").run { initSign(pair.private); update(data); sign() } },
            clock = { stamp },
            nonce = { nonce },
        )
        return Triple(signer, pair.public, signed)
    }

    private fun verifies(key: java.security.PublicKey, data: ByteArray, sigB64: String) =
        Signature.getInstance("SHA256withECDSA").run { initVerify(key); update(data); verify(Base64.getDecoder().decode(sigB64)) }

    @Test
    fun aTapIsSignedAndHasOnlyTheFieldsTheHelperAllows() {
        val (signer, key, _) = softwareSigner()
        val body = JSONObject(signer.click(500, 400))
        assertEquals(setOf("device", "nonce", "time", "action", "sig", "x", "y"), body.keySet())
        assertEquals("click", body.getString("action"))
        assertEquals(500, body.getInt("x"))
        assertEquals(400, body.getInt("y"))
        assertEquals(stamp, body.getLong("time"))
        val expected = LockControl.message(body.getString("device"), nonce, stamp, "click", "x=500,y=400")
        assertTrue(verifies(key, expected, body.getString("sig")))
        // The same click, signed for other coordinates, does not verify: the numbers are covered by the signature.
        assertFalse(verifies(key, LockControl.message(body.getString("device"), nonce, stamp, "click", "x=501,y=400"), body.getString("sig")))
    }

    @Test
    fun aKeyIsSigned() {
        val (signer, key, _) = softwareSigner()
        val k = JSONObject(signer.key("enter"))
        assertEquals(setOf("device", "nonce", "time", "action", "sig", "key"), k.keySet())
        assertTrue(verifies(key, LockControl.message(k.getString("device"), nonce, stamp, "key", "key=enter"), k.getString("sig")))
    }

    @Test
    fun everyRequestUsesAFreshNonceAndTheCurrentTime() {
        val pair = KeyPairGenerator.getInstance("EC").apply { initialize(ECGenParameterSpec("secp256r1")) }.generateKeyPair()
        var now = 100L
        val nonces = ArrayDeque(listOf("AAAAAAAAAAAAAAAAAAAAAAAA", "BBBBBBBBBBBBBBBBBBBBBBBB"))
        val signer = LockControl.Signer("DEV-ID-1234", { ByteArray(8) }, clock = { now }, nonce = { nonces.removeFirst() })
        val first = JSONObject(signer.key("tab"))
        now = 105
        val second = JSONObject(signer.key("tab"))
        assertEquals(100L, first.getLong("time"))
        assertEquals(105L, second.getLong("time"))
        assertTrue(first.getString("nonce") != second.getString("nonce"))
        assertNotNull(pair)
    }

    @Test
    fun theRealNonceFitsTheHelpersPattern() {
        val pattern = Regex("[A-Za-z0-9_-]{16,64}")
        repeat(50) { assertTrue(pattern.matches(DeviceIdentity.newNonce())) }
    }

    @Test
    fun theFingerprintFitsTheHelpersIdPattern() {
        assertTrue(Regex("[A-Za-z0-9_-]{8,64}").matches(device))
    }

    @Test(expected = IllegalArgumentException::class)
    fun aTapOutsideTheFrameIsNotSigned() {
        softwareSigner().first.click(1001, 5)
    }

    @Test(expected = IllegalArgumentException::class)
    fun aKeyTheHelperDoesNotKnowIsNotSigned() {
        softwareSigner().first.key("f4")
    }

    @Test
    fun textTheHelperWouldRefuseIsNeverSent() {
        val signer = LockControl
        assertNull(signer.textBytes(""))
        assertNull(LockControl.textBytes("x".repeat(LockControl.TEXT_MAX + 1)))
        assertNull(LockControl.textBytes("a\nb"))
        assertNull(LockControl.textBytes("a\u0007b"))
        assertNull(LockControl.textBytes("a\u007Fb"))
        assertNull(LockControl.textBytes("hi 😀"))  // emoji: outside the basic plane
        assertNotNull(LockControl.textBytes("x".repeat(LockControl.TEXT_MAX)))
    }

    @Test
    fun textIsHexOfItsUtf8Bytes() {
        assertEquals("c3a9e282ac", LockControl.textHex("é€"))
        assertEquals(fixtures.getJSONArray("cases").getJSONObject(5).getJSONObject("payload").getString("hex"), LockControl.textHex("é€"))
        assertEquals("31323334", LockControl.textHex("1234"))
    }

    // ------------------------------------------------------------------ taps on a letterboxed picture

    @Test
    fun aTapMapsToZeroToOneThousandAcrossTheFrame() {
        // A 1600x900 frame in a 800x800 view is drawn 800x450 with 175 px bars above and below.
        assertEquals(Pair(500, 500), LockControl.mapTap(400f, 400f, 800f, 800f, 1600, 900))
        assertEquals(Pair(0, 0), LockControl.mapTap(0f, 175f, 800f, 800f, 1600, 900))
        assertEquals(Pair(1000, 1000), LockControl.mapTap(800f, 625f, 800f, 800f, 1600, 900))
        assertEquals(Pair(250, 750), LockControl.mapTap(200f, 175f + 450f * 0.75f, 800f, 800f, 1600, 900))
    }

    @Test
    fun aTapOnTheBlackBarsIsNotATapOnThePc() {
        assertNull(LockControl.mapTap(400f, 100f, 800f, 800f, 1600, 900))
        assertNull(LockControl.mapTap(400f, 700f, 800f, 800f, 1600, 900))
        assertNull(LockControl.mapTap(-1f, 400f, 800f, 800f, 1600, 900))
        assertNull(LockControl.mapTap(400f, 400f, 0f, 800f, 1600, 900))
        assertNull(LockControl.mapTap(400f, 400f, 800f, 800f, 0, 900))
    }

    @Test
    fun aTallFrameIsBarredAtTheSides() {
        // A 900x1600 frame in a 800x800 view is drawn 450x800, bars of 175 px left and right.
        assertEquals(Pair(500, 500), LockControl.mapTap(400f, 400f, 800f, 800f, 900, 1600))
        assertNull(LockControl.mapTap(100f, 400f, 800f, 800f, 900, 1600))
    }

    // ------------------------------------------------------------------ what the PC answers

    @Test
    fun theStatesTheOwnerMustBeToldApart() {
        fun problem(status: Int, body: String) = (LockControl.classify(status, body) as LockControl.Outcome.Failed).problem
        assertEquals(LockControl.Problem.NotLocked, problem(409, """{"error":"The PC isn't locked","reason":"not_locked"}"""))
        assertEquals(LockControl.Problem.TooFast, problem(429, """{"error":"slow","reason":"too_fast"}"""))
        assertEquals(LockControl.Problem.TooFast, problem(502, """{"error":"x","reason":"too_fast"}"""))
        assertEquals(LockControl.Problem.NotEnrolled, problem(403, """{"error":"not authorised","reason":"failed"}"""))
        assertEquals(LockControl.Problem.NotInstalled, problem(503, """{"error":"not set up"}"""))
        assertEquals(LockControl.Problem.Paused, problem(409, """{"error":"Iris is paused."}"""))
        assertEquals(LockControl.Problem.Paused, problem(409, """{"error":"Jarvis is paused."}"""))   // a PC not updated yet
        assertEquals(LockControl.Problem.TextOff, problem(503, """{"error":"Typing isn't available yet","reason":"text_off"}"""))
        assertEquals(LockControl.Problem.Busy, problem(429, """{"error":"busy","reason":"busy"}"""))
        assertEquals(LockControl.Problem.Unreachable, problem(0, ""))
    }

    @Test
    fun offAndOtherRefusalsKeepThePcsOwnWords() {
        val off = LockControl.classify(403, """{"error":"Controlling the lock screen is off. Turn it on.","reason":"off"}""")
        assertEquals("Controlling the lock screen is off. Turn it on.", (off as LockControl.Outcome.Refused).message)
        val grant = LockControl.classify(403, """{"error":"This phone doesn't have the permission."}""")
        assertEquals("This phone doesn't have the permission.", (grant as LockControl.Outcome.Refused).message)
        val garbage = LockControl.classify(500, "<html>")
        assertTrue(garbage is LockControl.Outcome.Refused)
        assertTrue(LockControl.classify(200, """{"ok":true,"detail":"clicked"}""") is LockControl.Outcome.Done)
        assertEquals("clicked", (LockControl.classify(200, """{"ok":true,"detail":"clicked"}""") as LockControl.Outcome.Done).detail)
    }

    @Test
    fun theLiveViewSignsTapsAndKeysWhileTheScreenIsProtectedAndPassesEverythingElseThrough() {
        assertEquals(LockControl.LiveRoute.Normal, LockControl.liveRoute(false, "click", "", 0.5, 0.5))
        assertEquals(LockControl.LiveRoute.Click(500, 250), LockControl.liveRoute(true, "click", "", 0.5, 0.25))
        assertEquals(LockControl.LiveRoute.Click(1000, 0), LockControl.liveRoute(true, "click", "", 1.0, 0.0))
        assertTrue(LockControl.liveRoute(true, "click", "", null, null) is LockControl.LiveRoute.Unsupported)
        assertEquals(LockControl.LiveRoute.Key("enter"), LockControl.liveRoute(true, "key", "enter", null, null))
        assertEquals(LockControl.LiveRoute.Key("esc"), LockControl.liveRoute(true, "key", "escape", null, null))
        assertTrue(LockControl.liveRoute(true, "key", "win", null, null) is LockControl.LiveRoute.Unsupported)  // not a key the helper accepts
        assertTrue(LockControl.liveRoute(true, "type", "", null, null) is LockControl.LiveRoute.Unsupported)  // typing is off on the PC
        assertTrue(LockControl.liveRoute(true, "right", "", 0.5, 0.5) is LockControl.LiveRoute.Unsupported)
        LockControl.KEYS.filter { it != "esc" }.forEach { assertEquals(LockControl.LiveRoute.Key(it), LockControl.liveRoute(true, "key", it, null, null)) }
    }

    @Test
    fun availabilityComesFromTheLiveStatusAndAnOlderPcIsNeverTakenAsOn() {
        val a = LockControl.Availability.parse(JSONObject("""{"secure_screen":{"on":true,"installed":true,"control":false}}"""))!!
        assertEquals(LockControl.Availability(viewOn = true, installed = true, controlOn = false), a)
        assertNull(LockControl.Availability.parse(JSONObject("""{"busy":false}""")))
        assertEquals(LockControl.Problem.ViewOff, LockControl.offProblem(false, LockControl.Availability(false, true, false)))
        assertEquals(LockControl.Problem.NotInstalled, LockControl.offProblem(false, LockControl.Availability(true, false, false)))
        assertEquals(LockControl.Problem.ControlOff, LockControl.offProblem(true, a))
        assertNull(LockControl.offProblem(false, a))  // viewing alone is fine
        assertNull(LockControl.offProblem(true, null))  // can't tell: the PC itself answers on the first tap
        assertNull(LockControl.offProblem(true, LockControl.Availability(true, true, true)))
    }

    @Test
    fun writesWhatThisPhoneSignsSoThePythonHelperCanCheckIt() {
        // tests/test_android_lock_control_fixture.py feeds this file to unlock_agent.check_control (skipped when it is absent).
        val pair = KeyPairGenerator.getInstance("EC").apply { initialize(ECGenParameterSpec("secp256r1")) }.generateKeyPair()
        val id = DeviceIdentity.fingerprint(pair.public.encoded)
        var counter = 0
        val signer = LockControl.Signer(
            id, { data -> Signature.getInstance("SHA256withECDSA").run { initSign(pair.private); update(data); sign() } },
            clock = { System.currentTimeMillis() / 1000 }, nonce = { DeviceIdentity.newNonce() },
        )
        val bodies = listOf(signer.click(500, 400), signer.click(0, 1000), signer.key("enter"), signer.key("backspace"))
        counter = bodies.size
        val out = JSONObject().put("spki", Base64.getEncoder().encodeToString(pair.public.encoded)).put("device", id)
            .put("bodies", org.json.JSONArray(bodies.map { JSONObject(it) }))
        java.io.File(System.getProperty("java.io.tmpdir"), "lock_control_kotlin_signed.json").writeText(out.toString())
        assertEquals(4, counter)
    }

    // ------------------------------------------------------------------ encrypted typing (shares its vector with tests/test_lock_text_encryption.py)

    private fun scalarKey(hex: String): java.security.PrivateKey {
        val params = java.security.AlgorithmParameters.getInstance("EC").apply { init(java.security.spec.ECGenParameterSpec("secp256r1")) }
            .getParameterSpec(java.security.spec.ECParameterSpec::class.java)
        return java.security.KeyFactory.getInstance("EC").generatePrivate(java.security.spec.ECPrivateKeySpec(java.math.BigInteger(hex, 16), params))
    }

    private val vectorHelper = HelperKey.parse("040217e617f0b6443928278f96999e69a23a4f2c152bdf6d6cdf66e5b80282d4ed194a7debcb97712d2dda3ca85aa8765a56f45fc758599652f2897c65306e5794")!!
    private val vectorEph = HelperKey.parse("04d65a93977caa3d1b081852ff57a79e465f1660577304baead505dd3a48589cf350185e895372df6221ea3a137557e473fddb6755f05bd507c3c533fce9c91285")!!

    @Test
    fun theTypedTextIsEncryptedToTheExactBytesThePythonHelperExpects() {
        val ephemeral = HelperKey.Ephemeral(scalarKey("22".repeat(32)), vectorEph)
        val sealed = HelperKey.seal(vectorHelper, ephemeral, "1474-B553-A27E-5FB4-791B", "AbCdEfGhIjKlMnOpQrSt", 1796470000L, "482915".toByteArray())!!
        assertEquals("f2be13c697548a77168bd7bc46a6e19abbfe7e3e544b636654fda6b3cd8f91939a2afad64a1306a73caaccddcc655a556e7de310a3a6c37143d56f519b1745e3aba5ee7d5dde01d6c2f294eb83487b78f32133e2eb9f6e8956aef066339f0652109539bca88b3723324507d9efb4e689aa1e55d12002be3c9197f0e37156022617210308008d776ed40c28a9368908c9a3ec84bb8b0524bbfe559ac044fa0a34be35d69868195e9f157280ef5b13feef0600cb90d4adfc78e1d69148142dc06d05cd5a0ed37f37e93320c5263f52978c7c91a27caac5f37020787a25e57d010ab4cee87f186cbd63b8852c21cf6a7cdb4f257b596e910b70c002f1abf080eb17", HelperKey.hex(sealed.ciphertext))
        assertEquals("762912997cd64ffb5774adfc8a4934c1d270bd8e72050ee255e11a1f0c511819", HelperKey.hex(sealed.tag))
    }

    @Test
    fun aFreshEphemeralKeyGivesAnotherCiphertextOfTheSameLengthWhateverTheTextLength() {
        val a = HelperKey.seal(vectorHelper, HelperKey.newEphemeral()!!, "d".repeat(8), "n".repeat(16), 1L, "1".toByteArray())!!
        val b = HelperKey.seal(vectorHelper, HelperKey.newEphemeral()!!, "d".repeat(8), "n".repeat(16), 1L, "x".repeat(64).toByteArray())!!
        assertEquals(HelperKey.BLOCK, a.ciphertext.size)
        assertEquals(a.ciphertext.size, b.ciphertext.size)
        assertEquals(65, HelperKey.newEphemeral()!!.point.size)
    }

    @Test
    fun aPointThatIsNotOnTheCurveIsNeverUsed() {
        val bad = byteArrayOf(4) + ByteArray(64) { 1 }
        assertNull(HelperKey.seal(bad, HelperKey.newEphemeral()!!, "d".repeat(8), "n".repeat(16), 1L, "1".toByteArray()))
        assertNull(HelperKey.seal(vectorHelper.copyOf(64), HelperKey.newEphemeral()!!, "d".repeat(8), "n".repeat(16), 1L, "1".toByteArray()))
    }

    @Test
    fun theSignedEncryptedRequestCarriesNoPlainTextAndTheSignatureCoversTheCipher() {
        val signed = mutableListOf<String>()
        val signer = LockControl.Signer("1474-B553-A27E-5FB4-791B", { message -> signed.add(String(message, Charsets.UTF_8)); ByteArray(8) { 1 } },
            clock = { 1796470000L }, nonce = { "AbCdEfGhIjKlMnOpQrSt" })
        val body = signer.etext("482915", vectorHelper, ephemeral = { HelperKey.Ephemeral(scalarKey("22".repeat(32)), vectorEph) })!!
        val json = JSONObject(body)
        assertEquals("etext", json.getString("action"))
        assertFalse(body.contains("482915"))
        assertFalse(body.contains(HelperKey.hex("482915".toByteArray())))
        assertEquals("f2be13c697548a77168bd7bc46a6e19abbfe7e3e544b636654fda6b3cd8f91939a2afad64a1306a73caaccddcc655a556e7de310a3a6c37143d56f519b1745e3aba5ee7d5dde01d6c2f294eb83487b78f32133e2eb9f6e8956aef066339f0652109539bca88b3723324507d9efb4e689aa1e55d12002be3c9197f0e37156022617210308008d776ed40c28a9368908c9a3ec84bb8b0524bbfe559ac044fa0a34be35d69868195e9f157280ef5b13feef0600cb90d4adfc78e1d69148142dc06d05cd5a0ed37f37e93320c5263f52978c7c91a27caac5f37020787a25e57d010ab4cee87f186cbd63b8852c21cf6a7cdb4f257b596e910b70c002f1abf080eb17", json.getString("ct"))
        assertEquals("jarvis-lock-control-v1\n1474-B553-A27E-5FB4-791B\nAbCdEfGhIjKlMnOpQrSt\n1796470000\netext\neph=04d65a93977caa3d1b081852ff57a79e465f1660577304baead505dd3a48589cf350185e895372df6221ea3a137557e473fddb6755f05bd507c3c533fce9c91285,ct=f2be13c697548a77168bd7bc46a6e19abbfe7e3e544b636654fda6b3cd8f91939a2afad64a1306a73caaccddcc655a556e7de310a3a6c37143d56f519b1745e3aba5ee7d5dde01d6c2f294eb83487b78f32133e2eb9f6e8956aef066339f0652109539bca88b3723324507d9efb4e689aa1e55d12002be3c9197f0e37156022617210308008d776ed40c28a9368908c9a3ec84bb8b0524bbfe559ac044fa0a34be35d69868195e9f157280ef5b13feef0600cb90d4adfc78e1d69148142dc06d05cd5a0ed37f37e93320c5263f52978c7c91a27caac5f37020787a25e57d010ab4cee87f186cbd63b8852c21cf6a7cdb4f257b596e910b70c002f1abf080eb17,tag=762912997cd64ffb5774adfc8a4934c1d270bd8e72050ee255e11a1f0c511819", signed.single())
        assertNull(signer.etext("", vectorHelper))
        assertNull(signer.etext("a".repeat(65), vectorHelper))
        assertNull(signer.etext("tab\there", vectorHelper))
    }

    @Test
    fun theKeyFingerprintHasTheShapeThePcShowsAndOnlyAWellFormedKeyParses() {
        assertTrue(Regex("[0-9A-F]{4}(-[0-9A-F]{4}){4}").matches(HelperKey.fingerprint(vectorHelper)))
        assertNull(HelperKey.parse("04" + "ab".repeat(63)))
        assertNull(HelperKey.parse("03" + "ab".repeat(64)))
        assertNotNull(HelperKey.parse("04" + "AB".repeat(64)))
    }

    @Test
    fun aPinIsAlwaysEncryptedWhateverThePcSaysItIsShowing() {
        assertEquals(LockControl.LiveRoute.Text("482915"), LockControl.liveRoute(false, "pin", "", null, null, "482915"))
        assertEquals(LockControl.LiveRoute.Text("482915"), LockControl.liveRoute(true, "pin", "", null, null, "482915"))
        assertTrue(LockControl.liveRoute(false, "pin", "", null, null, "") is LockControl.LiveRoute.Unsupported)
        assertTrue(LockControl.liveRoute(false, "pin", "", null, null, "x".repeat(65)) is LockControl.LiveRoute.Unsupported)
        assertNull(LockControl.Signer("1474-B553-A27E-5FB4-791B", { ByteArray(8) }, { 1L }, { "n".repeat(16) })
            .etext("482915", HelperKey.parse("04" + "ab".repeat(64))!!, { null }))
    }

    @Test
    fun theKeyIsTrustedOnlyWhenTheWholeFingerprintWasTyped() {
        val shown = HelperKey.fingerprint(vectorHelper)
        assertTrue(HelperKey.sameFingerprint(shown, shown))
        assertTrue(HelperKey.sameFingerprint(shown.replace("-", "").lowercase(), shown))
        assertFalse(HelperKey.sameFingerprint(shown.take(14), shown))                        // a prefix is not enough
        assertFalse(HelperKey.sameFingerprint(shown.dropLast(1) + (if (shown.last() == '0') '1' else '0'), shown))  // one digit off
        assertFalse(HelperKey.sameFingerprint("", shown))
    }

    @Test
    fun typingOnAProtectedScreenIsRoutedAndTheDecoyAnswersAreClassified() {
        assertEquals(LockControl.LiveRoute.Text("482915"), LockControl.liveRoute(true, "type", "", null, null, "482915"))
        assertTrue(LockControl.liveRoute(true, "type", "", null, null, "") is LockControl.LiveRoute.Unsupported)
        assertEquals(LockControl.LiveRoute.Normal, LockControl.liveRoute(false, "type", "", null, null, "x"))
        assertEquals(LockControl.Problem.TextUnreadable, (LockControl.classify(422, """{"reason":"bad_text","error":"couldn't read that"}""") as LockControl.Outcome.Failed).problem)
        assertTrue(LockControl.classify(503, """{"reason":"no_key","error":"Typing isn't set up"}""") is LockControl.Outcome.Refused)
    }
}
