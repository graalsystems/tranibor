package systems.graal.tranibor.phone

import android.content.Context
import org.robolectric.RuntimeEnvironment
import systems.graal.tranibor.auth.AesGcmBox
import systems.graal.tranibor.auth.BlobStore

class MemoryBlobs(var blob: ByteArray? = null) : BlobStore {
    override fun read() = blob
    override fun write(blob: ByteArray?) { this.blob = blob }
}

val context: Context get() = RuntimeEnvironment.getApplication()

/** The sessions as the application keeps them, with a key held in memory: a JVM has no Android Keystore. */
fun memorySessions(vararg held: AppSession): AppSessions {
    val sessions = AppSessions(AesGcmBox.inMemory(), MemoryBlobs())
    held.forEach(sessions::put)
    PhoneGraph.sessions = { sessions }
    return sessions
}

fun session(origin: String = "https://apps.example.com", app: String = "north", token: String = "cha_body.sig") = // gitleaks:allow
    AppSession(origin, "acme", app, token, "Field desk", "North workshop", "en")
