package systems.graal.tranibor.auth

import android.app.Application
import android.content.Context
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

// Robolectric for one reason: an update must read the preference file the version before wrote. API 34, the
// newest one Robolectric runs on the build's JDK 17.
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], application = Application::class)
class SessionStoreTest {
    private class MemoryBlob : BlobStore {
        var blob: ByteArray? = null
        override fun read() = blob
        override fun write(blob: ByteArray?) { this.blob = blob }
    }

    /**
     * `session-before-shared.xml` was written by `SessionStore` and `PrefsBlobStore` as they were in `:app`, before
     * they moved here, sealed with [AesGcmBox.inMemory] (the Keystore does not exist on a JVM). A file or a key name
     * that moves signs everyone out: this test is what says so.
     */
    @Test fun `a session written by the version before is still read`() {
        val context: Context = RuntimeEnvironment.getApplication()
        val prefs = File(context.applicationInfo.dataDir, "shared_prefs").apply { mkdirs() }
        val written = checkNotNull(javaClass.getResourceAsStream("/session-before-shared.xml"))
        File(prefs, "tranibor.secure.xml").outputStream().use { out -> written.use { it.copyTo(out) } }

        val session = SessionStore(AesGcmBox.inMemory(), PrefsBlobStore(context)).load()

        assertEquals(Session("https://tranibor.example.com", "chs_written_before", "s-before", "2026-12-01T10:00:00Z"), session)
    }

    @Test fun `another preference name is another session`() {
        val context: Context = RuntimeEnvironment.getApplication()
        val box = AesGcmBox.inMemory()
        SessionStore(box, PrefsBlobStore(context, preferences = "other.secure")).save(Session("https://t", "x", "s"))
        assertNull(SessionStore(box, PrefsBlobStore(context)).load())
        assertEquals("x", SessionStore(box, PrefsBlobStore(context, preferences = "other.secure")).load()?.token)
    }

    @Test fun `a session survives a restart and is stored sealed`() {
        val blobs = MemoryBlob()
        val box = AesGcmBox.inMemory()
        SessionStore(box, blobs).save(Session("https://t.example.com", "chs_abc", "s1", "2026-11-19T10:00:00Z"))
        assertFalse(blobs.blob!!.decodeToString().contains("chs_abc"))
        assertEquals("chs_abc", SessionStore(box, blobs).load()?.token)
    }

    @Test fun `a blob that does not open is cleared, not kept`() {
        val blobs = MemoryBlob().also { it.blob = byteArrayOf(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18) }
        assertNull(SessionStore(AesGcmBox.inMemory(), blobs).load())
        assertNull(blobs.blob)
    }

    @Test fun `clearing forgets the session`() {
        val blobs = MemoryBlob()
        val store = SessionStore(AesGcmBox.inMemory(), blobs)
        store.save(Session("https://t", "x", "s"))
        store.clear()
        assertNull(store.load())
    }
}
