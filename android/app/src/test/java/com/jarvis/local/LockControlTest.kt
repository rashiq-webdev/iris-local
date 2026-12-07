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
    fun aKeyAndTypedTextAreSignedToo() {
        val (signer, key, _) = softwareSigner()
        val k = JSONObject(signer.key("enter"))
        assertEquals(setOf("device", "nonce", "time", "action", "sig", "key"), k.keySet())
        assertTrue(verifies(key, LockControl.message(k.getString("device"), nonce, stamp, "key", "key=enter"), k.getString("sig")))
        val t = JSONObject(signer.text("1234")!!)
        assertEquals(setOf("device", "nonce", "time", "action", "sig", "hex"), t.keySet())
        assertEquals("31323334", t.getString("hex"))
        assertTrue(verifies(key, LockControl.message(t.getString("device"), nonce, stamp, "text", "hex=31323334"), t.getString("sig")))
        // The typed text itself is not in the request, only its hex, and nothing else carries it.
        assertFalse(t.toString().contains("\"1234\""))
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
        val signer = softwareSigner().first
        assertNull(signer.text(""))
        assertNull(signer.text("x".repeat(LockControl.TEXT_MAX + 1)))
        assertNull(signer.text("a\nb"))
        assertNull(signer.text("a\u0007b"))
        assertNull(signer.text("a\u007Fb"))
        assertNull(signer.text("hi 😀"))  // emoji: outside the basic plane
        assertNotNull(signer.text("x".repeat(LockControl.TEXT_MAX)))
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
        val bodies = listOf(signer.click(500, 400), signer.click(0, 1000), signer.key("enter"), signer.key("backspace"), signer.text("1234")!!, signer.text("é€")!!)
        counter = bodies.size
        val out = JSONObject().put("spki", Base64.getEncoder().encodeToString(pair.public.encoded)).put("device", id)
            .put("bodies", org.json.JSONArray(bodies.map { JSONObject(it) }))
        java.io.File(System.getProperty("java.io.tmpdir"), "lock_control_kotlin_signed.json").writeText(out.toString())
        assertEquals(6, counter)
    }
}
