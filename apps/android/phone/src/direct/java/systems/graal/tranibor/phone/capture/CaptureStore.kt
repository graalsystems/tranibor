package systems.graal.tranibor.phone.capture

import android.content.Context
import android.util.AtomicFile
import java.io.File
import java.security.MessageDigest
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import systems.graal.tranibor.auth.AesGcmBox
import systems.graal.tranibor.auth.SecretBox
import systems.graal.tranibor.phone.AppSession

/** [wire] is the event's `kind` of the contract. */
enum class Kind(val wire: String) { MESSAGE("message"), MISSED_CALL("missed_call") }

/**
 * What the person agreed to for one app, on the session that was open then: a new sign-in, which may be
 * another person, finds everything off. [messages] and [calls] are since when, so that nothing older leaves.
 * [sends] is the sending of S112-56, kept here because one `PUT` says all three. [unsaid]: the server has
 * not been told yet.
 */
@Serializable
data class Consent(
    val session: String,
    val messages: Long? = null,
    val calls: Long? = null,
    val sends: Boolean = false,
    val unsaid: Boolean = false,
) {
    fun since(kind: Kind) = if (kind == Kind.MESSAGE) messages else calls
    fun with(kind: Kind, since: Long?) = if (kind == Kind.MESSAGE) copy(messages = since) else copy(calls = since)

    companion object {
        /** Names a session without keeping its credential a second time. */
        fun of(session: AppSession): String =
            MessageDigest.getInstance("SHA-256").digest(session.token.encodeToByteArray()).joinToString("") { "%02x".format(it) }
    }
}

/** One event that waits to be sent. [id] is made once, so that the server takes it once. */
@Serializable
data class Queued(
    val key: String,
    val id: String,
    val kind: Kind,
    val number: String,
    val name: String? = null,
    val text: String? = null,
    val at: Long,
)

/** A message seen since the person allowed reading them, for the screen. No text when it holds a code. */
@Serializable
data class Seen(
    val sender: String,
    val number: String? = null,
    val text: String? = null,
    val code: Boolean = false,
    val at: Long,
)

/** Everything the capture keeps on the phone, in one blob. */
@Serializable
data class CaptureState(
    val consents: Map<String, Consent> = emptyMap(),
    val queue: List<Queued> = emptyList(),
    val seen: List<Seen> = emptyList(),
    /** The person's own list "Never send". */
    val never: List<String> = emptyList(),
    /** Counts, never descriptions: kept here by the rules, dropped unsent, refused by the app. */
    val kept: Int = 0,
    val dropped: Int = 0,
    val refused: Int = 0,
    /** The last missed call read, so that each is read once. */
    val lastCallId: Long = 0,
    val lastCallAt: Long = 0,
    /** By app, until when the server asked not to be sent to (`Retry-After` of a 429). */
    val holds: Map<String, Long> = emptyMap(),
    /** The last look at the call log. */
    val checkedAt: Long? = null,
)

/** The state, sealed at rest and written whole or not at all. One that does not open is an empty one. */
class CaptureStore(file: File, private val box: SecretBox) {
    private val file = AtomicFile(file)
    private val json = Json { ignoreUnknownKeys = true }

    fun read(): CaptureState = synchronized(LOCK) { load() }

    /** The activity, the receivers and the work change one blob: one at a time. */
    fun change(change: (CaptureState) -> CaptureState): CaptureState = synchronized(LOCK) {
        val before = load()
        val after = change(before)
        if (after != before) save(after)
        after
    }

    private fun load(): CaptureState {
        val sealed = runCatching { file.readFully() }.getOrNull() ?: return CaptureState()
        val plain = box.open(sealed) ?: return CaptureState()
        return runCatching { json.decodeFromString(CaptureState.serializer(), plain.decodeToString()) }
            .getOrDefault(CaptureState())
    }

    private fun save(state: CaptureState) {
        val sealed = box.seal(json.encodeToString(CaptureState.serializer(), state).encodeToByteArray())
        val out = file.startWrite()
        try {
            out.write(sealed)
            file.finishWrite(out)
        } catch (e: Exception) {
            file.failWrite(out)
            throw e
        }
    }

    companion object {
        private val LOCK = Any()
        fun file(context: Context) = File(context.noBackupFilesDir, "capture.sealed")
    }
}

/** What a test replaces: a JVM has no Android Keystore, and a week does not pass in a test. */
object CaptureGraph {
    var box: () -> SecretBox = { AesGcmBox.keystore("tranibor.phone.capture") }
    var now: () -> Long = System::currentTimeMillis
    var api: (AppSession) -> PhoneApi = { PhoneApi(it.origin, { it.token }) }
}
