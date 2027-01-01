package systems.graal.tranibor.phone.sending

import android.app.PendingIntent
import systems.graal.tranibor.auth.BlobStore

/** What `SmsManager` was given. */
data class Given(val sim: Int?, val to: String, val parts: List<String>, val sent: List<PendingIntent>)

/** The process is killed here. An `Error`, so that nothing of the application catches it. */
class Died : Error("the process died")

/** Numbers the points where the process may die, and kills it at [at]: everything after fails too. */
class Crash {
    var at = 0
    var seen = 0
    var dead = false

    fun point() {
        if (dead) throw Died()
        seen++
        if (seen == at) {
            dead = true
            throw Died()
        }
    }

    fun revive() {
        at = 0
        dead = false
    }
}

class FakeSms : SmsPort {
    var offered = true
    var slots = 1
    var held: List<Sim>? = listOf(Sim(1, "One"))
    var default: Int? = 1
    var crash = Crash()

    /** Thrown by the next sending. */
    var fails: Exception? = null
    val given = mutableListOf<Given>()

    override fun offered() = offered
    override fun slots() = slots
    override fun sims() = held
    override fun defaultSim() = default

    /** Ten characters a part. */
    override fun divide(sim: Int?, text: String) = text.chunked(10)

    override fun send(sim: Int?, to: String, parts: List<String>, sent: List<PendingIntent>) {
        crash.point()
        fails?.let { throw it }
        given.add(Given(sim, to, parts, sent))
        crash.point()
    }
}

/** The disk, with a death just before a write and just after it. */
class CrashingBlobs(private val crash: Crash) : BlobStore {
    var blob: ByteArray? = null

    /** False for a disk that takes a write and keeps nothing, as `AtomicFile` may when the rename fails. */
    var keeps: () -> Boolean = { true }
    var writes = 0

    override fun read() = blob

    override fun write(blob: ByteArray?) {
        crash.point()
        writes++
        if (keeps()) this.blob = blob
        crash.point()
    }
}
