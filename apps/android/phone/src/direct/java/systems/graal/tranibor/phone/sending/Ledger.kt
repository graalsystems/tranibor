package systems.graal.tranibor.phone.sending

import android.content.Context
import android.util.AtomicFile
import java.io.File
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import systems.graal.tranibor.auth.BlobStore
import systems.graal.tranibor.auth.SecretBox

/**
 * Where a message is. The order of the writes is the whole of the promise: a row in [CLAIMED] was never given
 * to the system, because [SENDING] is on the disk before `SmsManager` is called; a row in [SENDING] is never
 * given to it again, whatever happened.
 */
enum class State {
    CLAIMED,
    SENDING,

    /** Some parts left and others did not. Never reported: the server's lease makes it a doubt. */
    PARTIAL,

    /** The operator took every part. Not that it was read. */
    SENT,

    /** No part left. */
    FAILED,
}

/**
 * One message this phone claimed. [text] is kept until it is given to the system. [at] and [elapsed] are the
 * phone's two clocks just before the claim was asked. [closed]: nothing more is to be told to the server,
 * [told] that it took the report.
 */
@Serializable
data class Outgoing(
    val id: String,
    val key: String,
    val session: String,
    val to: String,
    val text: String,
    val at: Long,
    val elapsed: Long,
    val state: State = State.CLAIMED,
    val sim: Int? = null,
    val sendingAt: Long? = null,
    val parts: Int = 0,
    val left: Set<Int> = emptySet(),
    val stayed: Set<Int> = emptySet(),
    val detail: String? = null,
    val closed: Boolean = false,
    val told: Boolean = false,
    val reportAfter: Long = 0,
) {
    val over get() = state == State.SENT || state == State.FAILED
    val toReport get() = over && !closed
}

/** A message the server or the system says nothing of yet, [sim] the person's choice between two. */
@Serializable
data class LedgerState(val rows: List<Outgoing> = emptyList(), val sim: Int? = null)

/** The ledger, sealed at rest and written whole. It holds numbers and texts, as the capture's queue does. */
class Ledger(private val blobs: BlobStore, private val box: SecretBox) {
    private val json = Json { ignoreUnknownKeys = true }

    fun read(): LedgerState = synchronized(LOCK) { load() }

    fun change(change: (LedgerState) -> LedgerState): LedgerState = synchronized(LOCK) {
        val before = load()
        val after = change(before)
        if (after != before) blobs.write(box.seal(json.encodeToString(LedgerState.serializer(), after).encodeToByteArray()))
        after
    }

    fun row(id: String): Outgoing? = read().rows.find { it.id == id }

    /** Changes one row when [from] still holds of it. True when this caller made the change. */
    fun move(id: String, from: (Outgoing) -> Boolean, to: (Outgoing) -> Outgoing): Boolean {
        var moved = false
        change { state ->
            state.copy(rows = state.rows.map { if (it.id == id && from(it)) to(it).also { moved = true } else it })
        }
        return moved
    }

    private fun load(): LedgerState {
        val plain = blobs.read()?.let(box::open) ?: return LedgerState()
        return runCatching { json.decodeFromString(LedgerState.serializer(), plain.decodeToString()) }
            .getOrDefault(LedgerState())
    }

    private companion object {
        /** The pass, the results and the screen change one blob. */
        val LOCK = Any()
    }
}

/** The ledger's file: written whole or not at all, in no backup. */
class FileBlobs(context: Context) : BlobStore {
    private val file = AtomicFile(File(context.noBackupFilesDir, "sending.sealed"))

    override fun read(): ByteArray? = runCatching { file.readFully() }.getOrNull()

    override fun write(blob: ByteArray?) {
        if (blob == null) return file.delete()
        val out = file.startWrite()
        try {
            out.write(blob)
            file.finishWrite(out)
        } catch (e: Exception) {
            file.failWrite(out)
            throw e
        }
    }
}
