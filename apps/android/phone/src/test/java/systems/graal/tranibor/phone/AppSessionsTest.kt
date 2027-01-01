package systems.graal.tranibor.phone

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import systems.graal.tranibor.auth.AesGcmBox

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class AppSessionsTest {
    private val blobs = MemoryBlobs()
    private val sessions = AppSessions(AesGcmBox.inMemory(), blobs)

    @Test
    fun severalAppsAreKeptSealedAndReadAgainAfterARestart() {
        sessions.put(session(app = "north"))
        sessions.put(session(app = "south", token = "cha_other.sig")) // gitleaks:allow
        sessions.put(session(app = "north", token = "cha_new.sig")) // gitleaks:allow
        val again = AppSessions(AesGcmBox.inMemory(), blobs)
        assertEquals(listOf("cha_other.sig", "cha_new.sig"), again.all().map { it.token }) // gitleaks:allow
        assertFalse(String(blobs.blob!!, Charsets.ISO_8859_1).contains("cha_"))
        again.remove(session(app = "north").key)
        assertEquals(listOf("south"), again.all().map { it.app })
    }

    @Test
    fun aBlobThatDoesNotOpenIsNoSession() {
        sessions.put(session())
        val other = AppSessions(AesGcmBox.inMemory(ByteArray(32) { 9 }), blobs)
        assertEquals(emptyList<AppSession>(), other.all())
        assertNull(blobs.blob)
    }
}
