package systems.graal.tranibor.phone

import android.content.Context
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import systems.graal.tranibor.auth.AesGcmBox
import systems.graal.tranibor.auth.BlobStore
import systems.graal.tranibor.auth.PrefsBlobStore
import systems.graal.tranibor.auth.SecretBox

/**
 * One app a person is signed in to on this phone. [token] is the `cha_` credential: it goes to [origin], as a
 * bearer or as the web view's cookie, and to nobody else (no intent, no log, no message to the page).
 */
@Serializable
data class AppSession(
    val origin: String,
    val org: String,
    val app: String,
    val token: String,
    val name: String,
    val customer: String,
    val language: String,
) {
    /** What names this app of this instance. */
    val key: String get() = keyOf(origin, org, app)

    override fun toString() = "AppSession($key)"

    companion object {
        fun keyOf(origin: String, org: String, app: String) = "$origin/a/$org/$app"
    }
}

/** The sessions of this phone, sealed at rest in one blob. One that does not open is no session at all. */
class AppSessions(private val box: SecretBox, private val blobs: BlobStore) {
    private val json = Json { ignoreUnknownKeys = true }
    private val list = ListSerializer(AppSession.serializer())

    fun all(): List<AppSession> = synchronized(LOCK) {
        val blob = blobs.read() ?: return emptyList()
        val plain = box.open(blob)
        if (plain == null) {
            blobs.write(null)
            return emptyList()
        }
        runCatching { json.decodeFromString(list, plain.decodeToString()) }.getOrDefault(emptyList())
    }

    fun find(key: String): AppSession? = all().find { it.key == key }

    fun put(session: AppSession) = synchronized(LOCK) { write(all().filter { it.key != session.key } + session) }

    fun remove(key: String) = synchronized(LOCK) { write(all().filter { it.key != key }) }

    private fun write(sessions: List<AppSession>) =
        blobs.write(box.seal(json.encodeToString(list, sessions).encodeToByteArray()))

    companion object {
        /** The activity and the background work read and write the same blob. */
        private val LOCK = Any()

        fun of(context: Context) = AppSessions(
            AesGcmBox.keystore("tranibor.phone"),
            PrefsBlobStore(context.applicationContext, name = "apps", preferences = "tranibor.phone"),
        )
    }
}

/** What a test replaces: a JVM has no Android Keystore. */
object PhoneGraph {
    var sessions: (Context) -> AppSessions = AppSessions::of
}
