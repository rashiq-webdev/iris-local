package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.security.KeyFactory
import java.security.Signature
import java.security.cert.CertificateException
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate
import java.security.spec.X509EncodedKeySpec
import java.util.Base64

/**
 * Jarvis Connect C2 on the phone. The vectors below were made by the PC's own code (jarvis_core/connect_identity.py
 * and the cryptography package), so these tests prove the phone and the PC agree byte for byte.
 */
class ConnectTest {
    private val pub = "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEsrOfB46rjTsB1jaDRiPsCzxMM/FLLxRhiMNC1Y6LPcl1BFvQPvryUPpAQ2OHfhOAKpbDQI/LgKLo7iZDb/BbEw=="
    private val sig = "MEUCIQCps9WDry8VNifkfyYhViZW5yKcZVtV8qLrxdotqxZ7vQIgPh5h93g/wj7cdJbSwp+g8WGZbj9vO23xKky9jG3oveY="
    private val cert = "MIIBCjCBsaADAgECAgEBMAoGCCqGSM49BAMCMA8xDTALBgNVBAMMBHRlc3QwHhcNMjYwMTAxMDAwMDAwWhcNMzUxMjMwMDAwMDAwWjAPMQ0wCwYDVQQDDAR0ZXN0MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEsrOfB46rjTsB1jaDRiPsCzxMM/FLLxRhiMNC1Y6LPcl1BFvQPvryUPpAQ2OHfhOAKpbDQI/LgKLo7iZDb/BbEzAKBggqhkjOPQQDAgNIADBFAiA2kRB8ekjK+nlrBYs3oe9H4OCHZQsXAZLWpJ3iLThaxQIhAJlhWko9dSDjLH5qCDXiJv3IRoIT+XrAHFBeE+O9Za31"
    private val certPin = "7329736E9B5250C56769368C875B4DE3D5434DF49024C40CDB749F68CEBA7F48"

    @Test fun theSignedMessageIsTheOneThePcChecks() {
        val key = KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(Base64.getDecoder().decode(pub)))
        val message = DeviceIdentity.message("post", "/app/status?x=1", 1795700000, "vector-nonce-123456")
        val ok = Signature.getInstance("SHA256withECDSA").run {
            initVerify(key); update(message); verify(Base64.getDecoder().decode(sig))
        }
        assertTrue(ok)
    }

    // The same vector is checked by tests/test_signature_v2.py on the PC (connect_identity.message_v2).
    private val pubV2 = "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEhAVoa5LGy33SsgQz1ncCUl0PywQ+HnS61HYJ+aU1+csxpGry6imhcHy89oBDY4KlZzL43gu6QgCW0K9vyQ5XUg=="
    private val hashV2 = "96be94e0ff812fb80fb0eea7b8fed8cb815fd099f2111db82f1393fae7f0fcc6"
    private val sigV2 = "MEUCIQCi/hf+tpCj9QpFUtG2DcCYoa5RT0DaMEgjgGI9nl50DAIgRp1rmaSdMYOJVC0Us3TtXvBay9NiV4axk1b/qEMAloY="

    @Test fun theSecondSignatureCoversTheBodyTheWayThePcChecksIt() {
        val body = "{\"action\":\"tap\"}".toByteArray()
        assertEquals(hashV2, DeviceIdentity.bodyHash(body))
        val key = KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(Base64.getDecoder().decode(pubV2)))
        fun matches(bytes: ByteArray) = Signature.getInstance("SHA256withECDSA").run {
            initVerify(key)
            update(DeviceIdentity.messageV2("post", "/screen/input?x=1", 1795700000, "vector-nonce-123456", DeviceIdentity.bodyHash(bytes)))
            verify(Base64.getDecoder().decode(sigV2))
        }
        assertTrue(matches(body))
        assertFalse(matches("{\"action\":\"type\"}".toByteArray()))
    }

    @Test fun bothSignatureHeadersAreSentWithOneNonce() {
        val headers = DeviceIdentity.headers("GET", "/x", ByteArray(0), 1795700000, "abcdefghijklmnopqrst") { byteArrayOf(1, 2, 3) }
        assertEquals(mapOf(
            "X-Jarvis-Sig" to "1795700000.abcdefghijklmnopqrst.AQID",
            "X-Jarvis-Sig2" to "1795700000.abcdefghijklmnopqrst.e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855.AQID",
        ), headers)
    }

    @Test fun theFingerprintMatchesThePc() {
        assertEquals("B348-4C07-F2F1-F944-DF86", DeviceIdentity.fingerprint(Base64.getDecoder().decode(pub)))
    }

    @Test fun theHeaderAndNonceHaveThePcsFormat() {
        val header = DeviceIdentity.header("GET", "/x", 1795700000, "abcdefghijklmnopqrst") { byteArrayOf(1, 2, 3) }
        assertEquals("1795700000.abcdefghijklmnopqrst.AQID", header)
        val nonce = DeviceIdentity.newNonce()
        assertTrue(Regex("^[A-Za-z0-9_-]{16,64}$").matches(nonce))
        assertFalse(nonce == DeviceIdentity.newNonce())
    }

    @Test fun onlyThePinnedCertificateIsTrusted() {
        val x509 = CertificateFactory.getInstance("X.509")
            .generateCertificate(Base64.getDecoder().decode(cert).inputStream()) as X509Certificate
        LanClient.checkPin(arrayOf(x509), certPin)                                   // no exception
        for (wrong in listOf(certPin.replaceRange(0, 1, "0"), "", certPin.lowercase())) {
            try {
                LanClient.checkPin(arrayOf(x509), wrong)
                fail("trusted a certificate that isn't pinned: $wrong")
            } catch (_: CertificateException) {}
        }
        try { LanClient.checkPin(arrayOf(), certPin); fail("trusted no certificate") } catch (_: CertificateException) {}
    }

    @Test fun pairingLinksAreCheckedStrictly() {
        val secret = "abcdefghijklmnopqrstuvwx"
        val good = PairLink.parse("jarvis-connect://pair?v=1&s=$secret&pc=DESKTOP-1&h=10.0.0.66&fp=$certPin")
        assertNotNull(good)
        assertEquals(PairLink(secret, "DESKTOP-1"), good)   // extra fields (an address, a certificate) are ignored
        assertNull(PairLink.parse("jarvis-connect://pair?v=2&s=$secret"))
        assertNull(PairLink.parse("jarvis-connect://pair?v=1&s=short"))
        assertNull(PairLink.parse("https://pair?v=1&s=$secret"))
        assertNull(PairLink.parse("jarvis-connect://other?v=1&s=$secret"))
        assertEquals("evilscript", PairLink.parse("jarvis-connect://pair?v=1&s=$secret&pc=%3Cevil%3Escript")!!.pc)
    }

    @Test fun homeAddressesOnly() {
        for (ok in listOf("10.0.0.2", "172.16.4.1", "172.31.255.255", "192.168.1.5")) assertTrue(ok, PairLink.privateIpv4(ok))
        for (bad in listOf("100.101.102.103", "8.8.8.8", "172.32.0.1", "192.168.1", "192.168.01.5", "localhost", "127.0.0.1"))
            assertFalse(bad, PairLink.privateIpv4(bad))
    }

    @Test fun theKnownHomeAddressIsKeptWhileListed() {
        assertEquals("192.168.1.9", ConnectSync.chooseHost(listOf("192.168.1.5", "192.168.1.9"), "192.168.1.9"))
        assertEquals("192.168.1.5", ConnectSync.chooseHost(listOf("192.168.1.5"), "192.168.1.9"))
        assertNull(ConnectSync.chooseHost(listOf("100.1.2.3"), ""))
    }
}
