package com.jarvis.local

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.security.cert.CertificateException
import java.util.Base64
import javax.net.ssl.SSLHandshakeException

/**
 * Pairing at any address the PC lists (docs/security/PAIRING_ANY_ADDRESS.md): the proof, the v=2 QR link, the pins and the
 * switch between the PC's own addresses. The proof vectors were made by the PC's code (tests/test_connect_pairing_proof.py).
 */
class PairAnyAddressTest {
    private val pub = "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEsrOfB46rjTsB1jaDRiPsCzxMM/FLLxRhiMNC1Y6LPcl1BFvQPvryUPpAQ2OHfhOAKpbDQI/LgKLo7iZDb/BbEw=="
    private val fp = "AB".repeat(32)
    private val secret = "abcdefghijklmnopqrstuvwxyz012345"

    // ---- the proof, byte for byte what the PC checks -------------------------------------------------------------

    @Test fun theProofsMatchThePcsVectors() {
        val der = Base64.getDecoder().decode(pub)
        assertEquals("661e08d43b4c737c2d1c7757f75c24b003163d3780ba6c792acec7bb87684eab",
            PairingProof.proof("code", "123456", fp, "nonce-vector-0123456789", der))
        // a lower-case fingerprint gives the same proof: it is upper-cased inside the message
        assertEquals("7a17b3886b7e056643edf28212add539e0727186ee5b71359a4028f72da50e2a",
            PairingProof.proof("secret", "s3cret-s3cret-s3cret-0000", "ab".repeat(32), "nonce-vector-0123456789", der))
    }

    @Test fun theProofCoversTheCertificateTheNonceTheKindAndTheKey() {
        val der = Base64.getDecoder().decode(pub)
        val base = PairingProof.proof("code", "123456", fp, "n1", der)
        assertFalse(base == PairingProof.proof("code", "123456", "CD".repeat(32), "n1", der))  // another certificate (a relay)
        assertFalse(base == PairingProof.proof("code", "123456", fp, "n2", der))
        assertFalse(base == PairingProof.proof("secret", "123456", fp, "n1", der))
        assertFalse(base == PairingProof.proof("code", "123457", fp, "n1", der))
        assertFalse(base == PairingProof.proof("code", "123456", fp, "n1", der.copyOf().also { it[10] = 0 }))
    }

    @Test fun theCheckCodeIsFiveGroupsOfFour() {
        assertEquals("ABAB-ABAB-ABAB-ABAB-ABAB", PairingProof.checkCode(fp))
        assertEquals("0123-4567-89AB-CDEF-0123", PairingProof.checkCode("0123456789abcdef0123456789abcdef"))
        assertEquals("", PairingProof.checkCode(""))
    }

    // ---- typed addresses -----------------------------------------------------------------------------------------

    @Test fun aHomeAddressWithAPortCanBeTyped() {
        assertEquals("https://192.168.1.20:8766", PcAddress.normalize("192.168.1.20:8766"))
        assertEquals("https://10.0.0.5:8766", PcAddress.normalize("https://10.0.0.5:8766/"))
        for (typo in listOf("192.168.1.256:8766", "192.168.1:8766", "192.168.1.20:99999", "192.168.1.20:", "192.168.1.20:8766/x",
            "http://192.168.1.20:8766", "192.168.1.20 :8766", "0xC0A80114", "3232235796")) {
            assertNull(typo, PcAddress.normalize(typo))
        }
    }

    @Test fun hostAndPort() {
        assertEquals("192.168.1.20" to 8766, PcAddress.hostAndPort("https://192.168.1.20:8766"))
        assertEquals("pc.ts.net" to 443, PcAddress.hostAndPort("https://pc.ts.net"))
    }

    @Test fun namesThatAlwaysHaveARealCertificateNeverGetTheCompareWay() {
        assertTrue(PcAddress.alwaysHasRealCertificate("my-pc.tail1234.ts.net"))
        assertTrue(PcAddress.alwaysHasRealCertificate("app-name.duckdns.org."))
        assertFalse(PcAddress.alwaysHasRealCertificate("192.168.1.20"))
        assertFalse(PcAddress.alwaysHasRealCertificate("pc.example.net"))
        assertFalse(PcAddress.alwaysHasRealCertificate("evil-ts.net"))
    }

    // ---- the v=2 QR link -----------------------------------------------------------------------------------------

    @Test fun aV2LinkCarriesTheCertificateAndTheAddresses() {
        val link = PairLink.parse("jarvis-connect://pair?v=2&s=$secret&pc=DESKTOP-1&fp=${fp.lowercase()}&a=192.168.1.20%3A8766&a=10.0.0.5%3A8766")!!
        assertEquals(PairLink(secret, "DESKTOP-1", fp, listOf("https://192.168.1.20:8766", "https://10.0.0.5:8766")), link)
        assertTrue(link.isV2)
    }

    @Test fun anAddressLinkHasNoSecret() {
        val link = PairLink.parse("jarvis-connect://pair?v=2&pc=PC&fp=$fp&a=192.168.1.20%3A8766")!!
        assertEquals("", link.secret)
        assertTrue(link.isV2)
        assertNull(PairLink.parse("jarvis-connect://pair?v=2&s=short&pc=PC&fp=$fp&a=192.168.1.20%3A8766"))
    }

    @Test fun aV2LinkNeedsAFingerprintAndAnAddressAndHasNoAmbiguity() {
        val good = "jarvis-connect://pair?v=2&s=$secret&fp=$fp&a=192.168.1.20%3A8766"
        assertNotNull(PairLink.parse(good))
        assertNull(PairLink.parse("jarvis-connect://pair?v=2&s=$secret&a=192.168.1.20%3A8766"))                 // no fingerprint
        assertNull(PairLink.parse("jarvis-connect://pair?v=2&s=$secret&fp=${fp.dropLast(2)}&a=192.168.1.20%3A8766")) // short fingerprint
        assertNull(PairLink.parse("jarvis-connect://pair?v=2&s=$secret&fp=$fp"))                                  // no address
        assertNull(PairLink.parse("$good&fp=${"CD".repeat(32)}"))                                                 // fingerprint twice
        assertNull(PairLink.parse("$good&s=$secret"))                                                             // secret twice
        assertNull(PairLink.parse("$good&a=192.168.1.20%3A8766"))                                                 // same address twice
        assertNull(PairLink.parse("jarvis-connect://pair?v=2&s=$secret&fp=$fp" + (1..5).joinToString("") { "&a=10.0.0.$it%3A8766" })) // five
        assertNull(PairLink.parse("jarvis-connect://pair?v=3&s=$secret&fp=$fp&a=192.168.1.20%3A8766"))
    }

    @Test fun aV1LinkStillIgnoresExtraFields() {
        val link = PairLink.parse("jarvis-connect://pair?v=1&s=$secret&pc=PC&fp=$fp&a=192.168.1.20%3A8766")!!
        assertEquals(PairLink(secret, "PC"), link)
        assertFalse(link.isV2)
    }

    @Test fun addressesInALinkAreCheckedLikeTypedOnesAndMore() {
        assertEquals("https://192.168.1.20:8766", PairLink.pairAddress("192.168.1.20:8766"))
        assertEquals("https://100.100.1.2:8766", PairLink.pairAddress("100.100.1.2:8766"))       // the tunnel / carrier-grade range
        assertEquals("https://pc.example.net:8766", PairLink.pairAddress("pc.example.net:8766"))
        for (bad in listOf("127.0.0.1:8766", "169.254.169.254:80", "8.8.8.8:8766", "0.0.0.0:8766", "192.168.1.20", "192.168.1.20:0",
            "192.168.1.20:70000", "192.168.1.20:8766/x", "user@192.168.1.20:8766", "http://192.168.1.20:8766", "100.1.2.3:8766", "224.0.0.1:8766")) {
            assertNull(bad, PairLink.pairAddress(bad))
        }
    }

    // ---- pins ----------------------------------------------------------------------------------------------------

    @Test fun authorityOfAnHttpsUrl() {
        assertEquals("192.168.1.20:8766", LanClient.authorityOf("https://192.168.1.20:8766/app/events?since=1"))
        assertEquals("pc.ts.net:443", LanClient.authorityOf("https://PC.ts.net"))
        assertEquals("pc.ts.net:443", LanClient.authorityOf("wss://pc.ts.net/app/mirror"))
        assertNull(LanClient.authorityOf("http://192.168.1.20:8766"))
        assertNull(LanClient.authorityOf("not a url"))
    }

    @Test fun onlyWellFormedPinsAreRead() {
        val data = JSONObject().put("pins", JSONObject().put("192.168.1.20:8766", fp.lowercase()).put("bad:1", "xyz")
            .put("short:2", "AB").put("nothex:3", "Z".repeat(64)))
        assertEquals(mapOf("192.168.1.20:8766" to fp), LanClient.pinsFrom(data))
        assertEquals(emptyMap<String, String>(), LanClient.pinsFrom(JSONObject()))
    }

    @Test fun aDifferentCertificateAtAPinnedAddressIsAClearMismatchNotAFallback() {
        val wrapped = SSLHandshakeException("handshake failed").apply { initCause(CertificateException("not the paired PC")) }
        assertTrue(Jarvis.causedByPin(wrapped))
        assertFalse(Jarvis.causedByPin(SSLHandshakeException("PKIX path building failed")))   // a normal certificate failure is not it
        val message = Jarvis.PinMismatch("192.168.1.20:8766").message!!
        assertTrue(message.contains("192.168.1.20:8766"))
        assertTrue(message.contains("wasn't trusted") || message.contains("not trusted"))
    }

    // ---- what the PC tells the phone about its addresses ----------------------------------------------------------

    @Test fun theAddressesThePcListsAreKeptAndTheHomeCertificateIsPinned() {
        val data = JSONObject().put("paired_at", "https://192.168.1.20:8766")
        val told = JSONArray()
            .put(JSONObject().put("address", "https://my-pc.tail1.ts.net").put("mode", "ca").put("pair", true))
            .put(JSONObject().put("address", "https://192.168.1.20:8766").put("mode", "pinned").put("fingerprint", fp.lowercase()))
            .put(JSONObject().put("address", "https://app.duckdns.org").put("mode", "ca").put("pair", false))
            .put(JSONObject().put("address", "http://evil.example").put("mode", "ca"))              // not an https address: ignored
            .put(JSONObject().put("address", "https://other.example").put("mode", "pinned").put("fingerprint", "short")) // no pin from a bad fingerprint
        ConnectSync.learnAddresses(data, told, pinned = true)
        val known = (0 until data.getJSONArray("known").length()).map { data.getJSONArray("known").getString(it) }
        assertEquals(listOf("https://192.168.1.20:8766", "https://my-pc.tail1.ts.net", "https://app.duckdns.org", "https://other.example"), known)
        assertEquals(mapOf("192.168.1.20:8766" to fp), LanClient.pinsFrom(data))                    // only the pinned, well-formed one
    }

    @Test fun nothingIsLearnedBeforeThePhoneIsPinned() {
        val data = JSONObject()
        ConnectSync.learnAddresses(data, JSONArray().put(JSONObject().put("address", "https://a.ts.net").put("mode", "ca")), pinned = false)
        assertFalse(data.has("known"))
        ConnectSync.learnAddresses(data, null, pinned = true)
        assertFalse(data.has("known"))
    }

    @Test fun switchingAmongThePcsOwnAddressesKeepsThePairing() {
        val known = setOf("https://my-pc.tail1.ts.net", "https://192.168.1.20:8766", "https://app.duckdns.org")
        for (old in known) for (new in known) assertEquals(old != new, PcAddress.keepsPairingKnown(old, new, known))
        assertFalse(PcAddress.keepsPairingKnown("https://my-pc.tail1.ts.net", "https://other-pc.ts.net", known))  // another PC
        assertFalse(PcAddress.keepsPairingKnown("https://other-pc.ts.net", "https://my-pc.tail1.ts.net", known))
        assertFalse(PcAddress.keepsPairingKnown("https://a", "https://b", emptySet()))                            // nothing learned yet
    }

    @Test fun theKnownAddressesIncludeTheOneThePhonePairedAt() {
        val saved = JSONObject().put("paired_at", "https://192.168.1.20:8766").put("known", JSONArray().put("https://pc.ts.net"))
        assertEquals(setOf("https://192.168.1.20:8766", "https://pc.ts.net"), Jarvis.knownAddresses(saved))
        assertEquals(emptySet<String>(), Jarvis.knownAddresses(JSONObject()))
    }

    // ---- the links the PC really makes (tests/test_connect_pairing_proof.py LinkVectors) ---------------------------

    @Test fun theAppReadsEveryLinkThePcMakes() {
        val s = "S".repeat(32)
        val lan = PairLink.parse("jarvis-connect://pair?v=2&s=$s&pc=PC-1&fp=$fp&a=192.168.1.20%3A8766")!!
        assertEquals(PairLink(s, "PC-1", fp, listOf("https://192.168.1.20:8766")), lan)
        val addressOnly = PairLink.parse("jarvis-connect://pair?v=2&pc=PC-1&fp=$fp&a=192.168.1.20%3A8766")!!
        assertEquals(PairLink("", "PC-1", fp, listOf("https://192.168.1.20:8766")), addressOnly)
        val ca = PairLink.parse("jarvis-connect://pair?v=2&pc=PC-1&a=my-pc.tail1.ts.net")!!
        assertEquals(PairLink("", "PC-1", "", listOf("https://my-pc.tail1.ts.net")), ca)
        val custom = PairLink.parse("jarvis-connect://pair?v=2&pc=PC-1&fp=$fp&a=pc.example.net%3A443")!!
        assertEquals(listOf("https://pc.example.net:443"), custom.addresses)
    }

    @Test fun aLinkWithoutACertificateIsOnlyForANameAndNeverCarriesASecret() {
        assertNull(PairLink.parse("jarvis-connect://pair?v=2&s=abcdefghijklmnopqrstuvwxyz012345&a=my-pc.ts.net"))
        assertNull(PairLink.parse("jarvis-connect://pair?v=2&a=192.168.1.20%3A8766"))        // a number has no normal certificate
        assertNull(PairLink.parse("jarvis-connect://pair?v=2&a=a.ts.net&a=b.ts.net"))
    }
}
