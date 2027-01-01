package systems.graal.tranibor.phone.sending

import android.Manifest
import android.content.Context
import android.os.SystemClock
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import systems.graal.tranibor.auth.BlobStore
import systems.graal.tranibor.net.ApiException
import systems.graal.tranibor.net.NetworkException
import systems.graal.tranibor.phone.AppSession
import systems.graal.tranibor.phone.PhoneGraph
import systems.graal.tranibor.phone.capture.Capture
import systems.graal.tranibor.phone.capture.CaptureGraph
import systems.graal.tranibor.phone.capture.Consent
import systems.graal.tranibor.phone.filter.Filter

/** What a test replaces. */
object SendingGraph {
    var sms: (Context) -> SmsPort = ::AndroidSms
    var blobs: (Context) -> BlobStore = ::FileBlobs

    /** Since the phone started: it does not move when the person sets the clock. */
    var elapsed: () -> Long = SystemClock::elapsedRealtime
    var api: (AppSession) -> SendingApi = { SendingApi(it.origin, { it.token }) }
}

/**
 * Claim, write down, send, report, in that order (ADR 0394, S112-56). A process may die at any point: the
 * ledger says what may still be done, and a message is given to `SmsManager` once at most.
 */
class Sender(context: Context) {
    private val context = context.applicationContext
    private val capture = Capture(this.context)
    private val sms = SendingGraph.sms(this.context)
    private val ledger = Ledger(SendingGraph.blobs(this.context), CaptureGraph.box())

    fun state(): LedgerState = ledger.read()

    fun choose(sim: Int) {
        ledger.change { it.copy(sim = sim) }
    }

    /** The SIM a message leaves with; null is the phone's own on a phone with one. */
    fun sim(): Int? = ledger.read().sim ?: sms.defaultSim()

    /** What keeps any message from leaving by this SIM choice, null when nothing does. */
    fun simTrouble(): String? {
        if (sms.slots() < 2) return null
        val sim = sim() ?: return "NO_SIM_CHOSEN"
        val held = sms.sims() ?: return null
        return if (held.none { it.id == sim }) "SIM_GONE" else null
    }

    /** What the system said of one part; true when that settled the message. */
    fun result(id: String, part: Int, error: String?): Boolean {
        var settled = false
        ledger.move(id, { it.state == State.SENDING && part < it.parts }) { row ->
            // A part that left stays left, whatever is said of it after.
            val left = if (error == null) row.left + part else row.left
            val stayed = if (error == null) row.stayed - part else if (part in left) row.stayed else row.stayed + part
            val state = when {
                left.size + stayed.size < row.parts -> State.SENDING
                stayed.isEmpty() -> State.SENT
                left.isEmpty() -> State.FAILED
                else -> State.PARTIAL
            }
            settled = state != State.SENDING
            row.copy(left = left, stayed = stayed, state = state, detail = error ?: row.detail)
        }
        return settled
    }

    /**
     * One pass over every app that sends. The answer is when to try again for what could not be done, in
     * milliseconds from now; null when nothing is left to try.
     */
    suspend fun pass(): Long? = ONE.withLock {
        val consents = capture.settle().consents
        forget()
        var next: Long? = null
        fun later(delay: Long) {
            next = minOf(next ?: delay, delay)
        }
        val keys = consents.filterValues { it.sends || it.unsaid }.keys +
            ledger.read().rows.filter { it.state == State.CLAIMED || it.toReport }.map { it.key }
        for (key in keys) {
            val session = PhoneGraph.sessions(context).find(key) ?: continue
            try {
                one(key, session)?.let(::later)
            } catch (e: ApiException) {
                if (e.status == 401) {
                    // Signed out in the console: nothing of this session is sent or told any more.
                    capture.ended(key)
                    ledger.change { state ->
                        state.copy(rows = state.rows.map { if (it.key == key) it.forgotten() else it })
                    }
                } else {
                    later(waitAfter(e))
                }
            } catch (e: NetworkException) {
                later(RETRY_MS)
            }
        }
        next
    }

    private suspend fun one(key: String, session: AppSession): Long? {
        // What is claimed leaves first: it needs no network, and its lease runs.
        send(key)
        if (capture.state().consents[key]?.unsaid == true) capture.register(key)
        var next = report(key, session)
        var registered = false
        var claims = 0
        while (claims < MOST_CLAIMS && sends(key) && sms.offered() && simTrouble() == null && room() >= CLAIM_ROOM) {
            val at = CaptureGraph.now()
            val elapsed = SendingGraph.elapsed()
            val claimed = try {
                SendingGraph.api(session).claim(session.org, session.app)
            } catch (e: ApiException) {
                if (registered || "no_device" !in e.codes) throw e
                registered = true
                capture.register(key)
                continue
            }
            if (claimed.isEmpty()) break
            claims++
            val by = Consent.of(session)
            for (message in claimed) {
                // One write a message: what is not on the disk is not sent.
                ledger.change { state ->
                    if (state.rows.any { it.id == message.id }) return@change state
                    val row = Outgoing(message.id, key, by, message.to, message.text, at, elapsed)
                    state.copy(rows = state.rows + row)
                }
            }
            send(key)
            next = report(key, session) ?: next
        }
        return next
    }

    private fun sends(key: String) = capture.settle().consents[key]?.sends == true

    /** Whether the server's lease of a claim still holds, told by the phone's own clocks and with a margin. */
    private fun leased(row: Outgoing): Boolean {
        val wall = CaptureGraph.now() - row.at
        val up = SendingGraph.elapsed() - row.elapsed
        // A negative time since the start: the phone was restarted, the wall's clock is all there is.
        return wall >= 0 && wall < LEASE_MS && up < LEASE_MS
    }

    private fun why(row: Outgoing): String? = when {
        !leased(row) -> "NOT_SENT_IN_TIME"
        !sends(row.key) -> "SENDING_OFF"
        !capture.granted(Manifest.permission.SEND_SMS) -> "PERMISSION"
        !sms.offered() -> "NO_SIM"
        // Never a short code, which costs money, nor a code that dials.
        !Filter.isNumber(row.to) -> "BAD_NUMBER"
        row.text.isEmpty() -> "EMPTY"
        else -> simTrouble()
    }

    /** Gives to the system what was claimed and never given. */
    private fun send(key: String) {
        for (row in ledger.read().rows.filter { it.key == key && it.state == State.CLAIMED }) {
            val refused = why(row)
            if (refused != null) {
                fail(row.id, State.CLAIMED, refused)
                continue
            }
            val sim = if (sms.slots() < 2) ledger.read().sim ?: sms.defaultSim() else sim()
            val parts = try {
                sms.divide(sim, row.text)
            } catch (e: Exception) {
                fail(row.id, State.CLAIMED, "SMS_UNAVAILABLE")
                continue
            }
            if (parts.size > LIMIT) {
                fail(row.id, State.CLAIMED, "TOO_LONG")
                continue
            }
            // Beyond the limit Android asks on the screen: it waits, and fails if its lease ends first.
            if (parts.size > room()) continue
            val sent = List(parts.size) { SmsResultReceiver.intent(context, row.id, it) }
            val mine = ledger.move(row.id, { it.state == State.CLAIMED }) {
                it.copy(state = State.SENDING, sendingAt = CaptureGraph.now(), parts = parts.size, sim = sim, text = "")
            }
            // Read again: a write that did not reach the disk would let the next run send it a second time.
            if (!mine || ledger.row(row.id)?.state != State.SENDING) continue
            try {
                sms.send(sim, row.to, parts, sent)
            } catch (e: SecurityException) {
                fail(row.id, State.SENDING, "PERMISSION")
            } catch (e: IllegalArgumentException) {
                fail(row.id, State.SENDING, "BAD_NUMBER")
            } catch (e: Exception) {
                // Nobody knows what the system did with it: it stays, and ends in doubt.
            }
        }
    }

    private fun fail(id: String, from: State, why: String) {
        ledger.move(id, { it.state == from }) { it.copy(state = State.FAILED, detail = why, text = "") }
    }

    /** How many more parts Android lets leave now without asking the person. */
    private fun room(): Int {
        val now = CaptureGraph.now()
        val spent = ledger.read().rows
            .filter { row -> row.sendingAt?.let { it > now - WINDOW_MS && it <= now + WINDOW_MS } == true }
            .sumOf { it.parts }
        return LIMIT - spent
    }

    /** Tells the server what became of each message, again and again until it took it. */
    private suspend fun report(key: String, session: AppSession): Long? {
        var next: Long? = null
        var registered = false
        for (row in ledger.read().rows.filter { it.key == key && it.toReport }) {
            val now = CaptureGraph.now()
            var wait = row.reportAfter - now
            if (wait in 1..LONGEST_WAIT_MS) {
                next = minOf(next ?: wait, wait)
                continue
            }
            val report = MessageReport(if (row.state == State.SENT) "sent" else "failed", row.detail.takeIf { row.state == State.FAILED })
            while (true) {
                try {
                    SendingGraph.api(session).report(session.org, session.app, row.id, report)
                    close(row.id, told = true)
                } catch (e: ApiException) {
                    when {
                        e.status == 401 -> throw e
                        !registered && "no_device" in e.codes -> {
                            registered = true
                            capture.register(key)
                            continue
                        }
                        // Not this device's message, or one the server cannot read: asking again changes nothing.
                        e.status == 404 || e.status == 422 -> close(row.id, told = false)
                        else -> {
                            wait = waitAfter(e)
                            ledger.move(row.id, { true }) { it.copy(reportAfter = now + wait) }
                            next = minOf(next ?: wait, wait)
                        }
                    }
                }
                break
            }
        }
        return next
    }

    private fun waitAfter(e: ApiException): Long {
        val said = e.retryAfter?.let(TimeUnit.SECONDS::toMillis)
        // A refusal that says no time (a suspended app, a 403) is not asked again every minute.
        return (said ?: if (e.status in 400..499) REFUSED_MS else RETRY_MS).coerceIn(1000, LONGEST_WAIT_MS)
    }

    private fun close(id: String, told: Boolean) {
        ledger.move(id, { true }) { it.copy(closed = true, told = told) }
    }

    /**
     * Forgets the numbers and texts of a session that is gone, or renewed, which may be another person: what
     * was claimed is never sent, what was not told never will be. Then drops the old rows.
     */
    fun forget() {
        val open = PhoneGraph.sessions(context).all().associate { it.key to Consent.of(it) }
        val now = CaptureGraph.now()
        ledger.change { state ->
            val rows = state.rows.map { row ->
                when {
                    open[row.key] != row.session -> row.forgotten()
                    row.toReport && now - row.at > KEPT_MS -> row.copy(closed = true)
                    else -> row
                }
            }
            val (recent, old) = rows.partition { row ->
                row.toReport || row.state == State.CLAIMED || now - row.at < WINDOW_MS
            }
            val kept = old.filter { now - it.at < SHOWN_MS }.takeLast(SHOWN)
            state.copy(rows = (recent + kept).sortedBy { it.at })
        }
    }

    /** Never sent and never told: its session is over. The number and the text go with it. */
    private fun Outgoing.forgotten() = copy(
        state = if (state == State.CLAIMED) State.FAILED else state,
        to = "", text = "", closed = true,
    )

    companion object {
        /** Thirty messages in thirty minutes, counted as Android counts them: a part is a message. */
        const val LIMIT = 30
        val WINDOW_MS = TimeUnit.MINUTES.toMillis(30)

        /** A claim brings five messages: none is asked for without room for two parts of each. */
        const val CLAIM_ROOM = 10
        private const val MOST_CLAIMS = 6

        /** The server's lease is three minutes; the phone stops thirty seconds before. */
        val LEASE_MS = TimeUnit.SECONDS.toMillis(150)
        private val RETRY_MS = TimeUnit.MINUTES.toMillis(1)
        private val REFUSED_MS = TimeUnit.MINUTES.toMillis(15)
        private val LONGEST_WAIT_MS = TimeUnit.HOURS.toMillis(1)
        private val KEPT_MS = TimeUnit.DAYS.toMillis(7)
        private val SHOWN_MS = TimeUnit.DAYS.toMillis(30)
        private const val SHOWN = 100

        /** The worker, a push and the screen may ask at once: one pass at a time. */
        private val ONE = Mutex()
    }
}
