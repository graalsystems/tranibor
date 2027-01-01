package systems.graal.tranibor.phone

import android.webkit.PermissionRequest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class WebRulesTest {
    private val origin = "https://apps.example.com"
    private val session = AppSession(origin, "acme", "north", "cha_eyJh.c2ln-_=", "Field desk", "North", "en") // gitleaks:allow

    @Test
    fun theCookieIsTheBearerWithoutItsPrefixForThatAppOnly() {
        val cookie = WebRules.cookie(session)
        assertEquals("https://apps.example.com/api/v1/me/apps/acme/north", cookie.url)
        assertEquals(
            "tranibor_app=eyJh.c2ln-_=; Path=/api/v1/me/apps/acme/north; Secure; HttpOnly; SameSite=Lax",
            cookie.value,
        )
    }

    @Test
    fun theCookieThatForgetsHasTheSamePathAndNoLife() {
        assertEquals(
            "tranibor_app=; Path=/api/v1/me/apps/acme/north; Secure; HttpOnly; SameSite=Lax; Max-Age=0",
            WebRules.forgetting(session).value,
        )
    }

    @Test
    fun onlyTheOriginStaysInside() {
        for (url in listOf(origin, "$origin/a/acme/north/s", "https://APPS.example.com:443/x?y#z")) {
            assertTrue(url, WebRules.inside(origin, url))
        }
        for (url in listOf(
            "http://apps.example.com/", "https://apps.example.com:8443/", "https://apps.example.com.evil.test/",
            "https://evil.test/?u=$origin", "https://apps.example.com@evil.test/",
            "https://user@apps.example.com/", "https://evil.test\\@apps.example.com/",
            "blob:$origin/1", "data:text/html,x", "javascript:alert(1)", "file:///etc/hosts", "null", "",
        )) {
            assertFalse(url, WebRules.inside(origin, url))
        }
    }

    @Test
    fun cameraAndMicrophoneAreForTheOriginOnly() {
        val asked = arrayOf(
            PermissionRequest.RESOURCE_VIDEO_CAPTURE, PermissionRequest.RESOURCE_AUDIO_CAPTURE,
            PermissionRequest.RESOURCE_PROTECTED_MEDIA_ID, PermissionRequest.RESOURCE_MIDI_SYSEX,
        )
        assertEquals(
            listOf(PermissionRequest.RESOURCE_VIDEO_CAPTURE, PermissionRequest.RESOURCE_AUDIO_CAPTURE),
            WebRules.grantable(origin, "$origin/", asked),
        )
        assertEquals(emptyList<String>(), WebRules.grantable(origin, "https://pages.example.net/", asked))
        assertEquals(emptyList<String>(), WebRules.grantable(origin, "null", asked))
    }

    @Test
    fun onlyOrdinaryAddressesAreHandedToAnotherApplication() {
        for (url in listOf("https://wa.me/33600000000", "mailto:a@example.org", "tel:+33600000000", "sms:+33600000000")) {
            assertTrue(url, WebRules.opensElsewhere(url))
        }
        for (url in listOf("intent://x#Intent;end", "file:///x", "content://x/y", "javascript:1", "market://x")) {
            assertFalse(url, WebRules.opensElsewhere(url))
        }
    }

    @Test
    fun aSessionSaysNothingOfItsCredential() {
        assertFalse(session.toString().contains("cha_"))
    }
}
