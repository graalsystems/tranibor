package systems.graal.tranibor.phone.capture

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.database.Cursor
import android.net.Uri
import android.os.Build
import android.provider.CallLog
import android.provider.ContactsContract
import androidx.core.content.ContextCompat
import java.time.Instant
import java.util.UUID
import java.util.concurrent.TimeUnit
import systems.graal.tranibor.net.ApiException
import systems.graal.tranibor.net.NetworkException
import systems.graal.tranibor.phone.AppSession
import systems.graal.tranibor.phone.BuildConfig
import systems.graal.tranibor.phone.PhoneGraph
import systems.graal.tranibor.phone.filter.Filter
import systems.graal.tranibor.phone.filter.Stays
import systems.graal.tranibor.phone.sending.SendingGraph

/** A line of the screen "What leaves this phone". */
data class Line(
    val kind: Kind,
    val sender: String,
    val number: String?,
    val text: String?,
    val why: Stays?,
    val at: Long,
)

/**
 * Messages and missed calls (ADR 0394, S112-55). Nothing is queued before the person said yes for one app and
 * one kind; the filter runs before anything is queued; what was agreed to and withdrawn is emptied at once.
 */
class Capture(context: Context) {
    private val context = context.applicationContext
    private val store = CaptureStore(CaptureStore.file(this.context), CaptureGraph.box())

    fun state(): CaptureState = store.read()

    /** A look at the call log was just made. */
    fun checked() {
        store.change { it.copy(checkedAt = CaptureGraph.now()) }
    }

    fun granted(permission: String) =
        ContextCompat.checkSelfPermission(context, permission) == PackageManager.PERMISSION_GRANTED

    private fun sessions() = PhoneGraph.sessions(context).all()

    private fun session(key: String) = PhoneGraph.sessions(context).find(key)

    /** Forgets what no longer stands: a session gone or renewed, a permission taken back, a week gone by. */
    fun settle(): CaptureState {
        val sessions = sessions()
        return store.change { settled(it, sessions) }
    }

    private fun settled(state: CaptureState, sessions: List<AppSession>): CaptureState {
        val open = sessions.associate { it.key to Consent.of(it) }
        var next = state.copy(consents = state.consents.filter { (key, consent) -> open[key] == consent.session })
        if (!granted(Manifest.permission.RECEIVE_SMS)) {
            next = next.consents.keys.fold(next) { s, key -> withdrawn(s, key, Kind.MESSAGE) }
        }
        if (!granted(Manifest.permission.READ_CALL_LOG)) {
            next = next.consents.keys.fold(next) { s, key -> withdrawn(s, key, Kind.MISSED_CALL) }
        }
        if (!granted(Manifest.permission.SEND_SMS) || !SendingGraph.sms(context).offered()) {
            next = next.copy(
                consents = next.consents.mapValues { (_, c) -> if (c.sends) c.copy(sends = false, unsaid = true) else c },
            )
        }
        val oldest = CaptureGraph.now() - KEPT_MS
        val queue = next.queue.filter { it.key in next.consents }
        val fresh = queue.filter { it.at > oldest }
        return next.copy(
            queue = fresh,
            dropped = next.dropped + queue.size - fresh.size,
            seen = if (sessions.isEmpty()) emptyList() else next.seen.filter { it.at > oldest },
        )
    }

    private fun withdrawn(state: CaptureState, key: String, kind: Kind): CaptureState {
        val consent = state.consents[key]?.takeIf { it.since(kind) != null } ?: return state
        return state.copy(
            consents = state.consents + (key to consent.with(kind, null).copy(unsaid = true)),
            queue = state.queue.filterNot { it.key == key && it.kind == kind },
        )
    }

    // ───────────── what arrives ─────────────

    /** One message, its parts joined. */
    fun received(sender: String, text: String, subscription: Int? = null) {
        val sessions = sessions()
        val number = if (Filter.isNumber(sender)) Numbers.e164(context, sender, subscription) else null
        val code = Filter.holdsCode(text)
        val name = number?.let(::contactName)
        val now = CaptureGraph.now()
        var queued = false
        store.change { before ->
            val state = settled(before, sessions)
            if (sessions.isEmpty() || !granted(Manifest.permission.RECEIVE_SMS)) return@change state
            val excerpt = if (code) null else text.clipped(EXCERPT)
            val seen = (state.seen + Seen(sender, number, excerpt, code, now)).takeLast(LAST)
            val why = Filter.whyItStays(sender, text, state.never, number)
            take(state.copy(seen = seen), Kind.MESSAGE, why, number, name, text.clipped(MAX_TEXT), now)
                .also { queued = it.queue.size > state.queue.size }
        }
        if (queued) CaptureWork.send(context)
    }

    /** One event, for every app that asked for its kind before it happened. */
    private fun take(
        state: CaptureState, kind: Kind, why: Stays?, number: String?, name: String?, text: String?, at: Long,
    ): CaptureState {
        val wanting = state.consents.filterValues { consent -> consent.since(kind).let { it != null && it <= at } }.keys
        if (wanting.isEmpty()) return state
        if (why != null || number == null) return state.copy(kept = state.kept + 1)
        val queue = state.queue + wanting.map { Queued(it, UUID.randomUUID().toString(), kind, number, name, text, at) }
        return state.copy(queue = queue.takeLast(MOST), dropped = state.dropped + maxOf(0, queue.size - MOST))
    }

    private data class Call(val id: Long, val number: String, val at: Long)

    /** The missed calls since [since], oldest first. A hidden number is left out. */
    private fun missedCalls(since: Long): List<Call> {
        if (!granted(Manifest.permission.READ_CALL_LOG)) return emptyList()
        val columns = arrayOf(CallLog.Calls._ID, CallLog.Calls.NUMBER, CallLog.Calls.DATE, CallLog.Calls.NUMBER_PRESENTATION)
        val cursor: Cursor = context.contentResolver.query(
            CallLog.Calls.CONTENT_URI, columns,
            "${CallLog.Calls.TYPE} = ? AND ${CallLog.Calls.DATE} >= ?",
            arrayOf(CallLog.Calls.MISSED_TYPE.toString(), since.toString()),
            "${CallLog.Calls._ID} ASC",
        ) ?: return emptyList()
        return cursor.use {
            buildList {
                while (it.moveToNext()) {
                    val number = it.getString(1).orEmpty()
                    val shown = it.getInt(3) == CallLog.Calls.PRESENTATION_ALLOWED
                    if (shown && number.any(Char::isDigit) && !number.startsWith("-")) add(Call(it.getLong(0), number, it.getLong(2)))
                }
            }
        }
    }

    /** Reads the call log since the last call seen, and never further back than the person's yes. */
    fun readCalls() {
        val sessions = sessions()
        val since = settle().consents.values.mapNotNull { it.calls }.minOrNull() ?: return
        val calls = missedCalls(since).map { it to Numbers.e164(context, it.number) }
        val names = calls.associate { (call, number) -> call.id to number?.let(::contactName) }
        var queued = false
        store.change { before ->
            var state = settled(before, sessions)
            val had = state.queue.size
            val (lastId, lastAt) = state.lastCallId to state.lastCallAt
            for ((call, number) in calls) {
                if (call.id <= lastId && call.at <= lastAt) continue
                val why = Filter.whyItStays(call.number, null, state.never, number)
                state = take(state, Kind.MISSED_CALL, why, number, names[call.id], null, call.at)
                    .copy(lastCallId = maxOf(state.lastCallId, call.id), lastCallAt = maxOf(state.lastCallAt, call.at))
            }
            queued = state.queue.size > had
            state
        }
        if (queued) CaptureWork.send(context)
    }

    /** The contact's name, when the person allowed reading the contacts. */
    private fun contactName(number: String): String? {
        if (!granted(Manifest.permission.READ_CONTACTS)) return null
        val uri = Uri.withAppendedPath(ContactsContract.PhoneLookup.CONTENT_FILTER_URI, Uri.encode(number))
        return runCatching {
            context.contentResolver.query(uri, arrayOf(ContactsContract.PhoneLookup.DISPLAY_NAME), null, null, null)
                ?.use { if (it.moveToFirst()) it.getString(0)?.clipped(MAX_NAME) else null }
        }.getOrNull()
    }

    /** The last ten messages and missed calls, with what the rule does with each. Nothing is sent from here. */
    fun preview(): List<Line> {
        val state = settle()
        val messages = state.seen.map {
            val why = Filter.whyItStays(it.sender, null, state.never, it.number)
                ?: if (it.code) Stays.CODE else if (it.number == null) Stays.NOT_A_NUMBER else null
            Line(Kind.MESSAGE, it.sender, it.number, it.text, why, it.at)
        }
        val calls = missedCalls(CaptureGraph.now() - KEPT_MS).takeLast(LAST).map {
            val number = Numbers.e164(context, it.number)
            val why = Filter.whyItStays(it.number, null, state.never, number)
                ?: if (number == null) Stays.NOT_A_NUMBER else null
            Line(Kind.MISSED_CALL, it.number, number, null, why, it.at)
        }
        return (messages + calls).sortedByDescending { it.at }.take(LAST)
    }

    // ───────────── the person's choices ─────────────

    /** Adds to "Never send", and empties what waited from that number. False when it is no number. */
    fun never(typed: String): Boolean {
        if (!Filter.isNumber(typed)) return false
        val number = Numbers.e164(context, typed) ?: typed.trim()
        store.change { state ->
            val (gone, queue) = state.queue.partition { Filter.same(it.number, number) }
            val never = if (state.never.any { Filter.same(it, number) }) state.never else state.never + number
            state.copy(never = never, queue = queue, kept = state.kept + gone.size)
        }
        return true
    }

    fun allow(number: String) {
        store.change { it.copy(never = it.never - number) }
    }

    fun forgetSeen() {
        store.change { it.copy(seen = emptyList()) }
    }

    /** Tells the app what this phone does (`PUT` device), and switches off what it says it does not take. */
    suspend fun register(key: String): Device {
        val session = session(key) ?: throw ApiException(401, "Unauthorized", "signed out")
        val consent = settle().consents[key]
        val said = update(consent?.messages != null, consent?.calls != null, consent?.sends == true)
        val device = ending(key) { CaptureGraph.api(session).register(session.org, session.app, said) }
        store.change { state ->
            var next = state
            if (said.messages && !device.messages) next = withdrawn(next, key, Kind.MESSAGE)
            if (said.missedCalls && !device.missedCalls) next = withdrawn(next, key, Kind.MISSED_CALL)
            val now = next.consents[key] ?: return@change next
            val heard = now.copy(sends = now.sends && device.sends, unsaid = false)
            val on = heard.messages != null || heard.calls != null || heard.sends
            next.copy(consents = if (on) next.consents + (key to heard) else next.consents - key)
        }
        return device
    }

    /** The person's yes, kept only once the app has taken it. False when this app does not ask for [kind]. */
    suspend fun switchOn(key: String, kind: Kind): Boolean {
        val session = session(key) ?: throw ApiException(401, "Unauthorized", "signed out")
        val consent = settle().consents[key]
        val said = update(
            messages = kind == Kind.MESSAGE || consent?.messages != null,
            calls = kind == Kind.MISSED_CALL || consent?.calls != null,
            sends = consent?.sends == true,
        )
        val device = ending(key) { CaptureGraph.api(session).register(session.org, session.app, said) }
        if (!device.on(kind)) return false
        val now = CaptureGraph.now()
        store.change { state ->
            val held = state.consents[key] ?: Consent(Consent.of(session))
            val next = held.with(kind, held.since(kind) ?: now).copy(unsaid = false)
            state.copy(consents = state.consents + (key to next), checkedAt = now)
        }
        CaptureWork.schedule(context)
        return true
    }

    /** Takes effect here at once; the app is told when it can be. */
    fun switchOff(key: String, kind: Kind) {
        store.change { withdrawn(it, key, kind) }
        CaptureWork.schedule(context)
    }

    /**
     * The switch of the sending (S112-56), which asks for its own permission first. False when this app sends
     * nothing. Kept with the two others because one `PUT` says all three.
     */
    suspend fun switchSends(key: String, on: Boolean): Boolean {
        val session = session(key) ?: throw ApiException(401, "Unauthorized", "signed out")
        val consent = settle().consents[key] ?: Consent(Consent.of(session))
        if (!on) {
            store.change { it.copy(consents = it.consents + (key to consent.copy(sends = false, unsaid = true))) }
            CaptureWork.schedule(context)
            return true
        }
        val said = update(consent.messages != null, consent.calls != null, true)
        val device = ending(key) { CaptureGraph.api(session).register(session.org, session.app, said) }
        if (!device.sends) return false
        store.change { state ->
            val held = state.consents[key] ?: Consent(Consent.of(session))
            state.copy(consents = state.consents + (key to held.copy(sends = true)))
        }
        CaptureWork.schedule(context)
        return true
    }

    private fun update(messages: Boolean, calls: Boolean, sends: Boolean) =
        DeviceUpdate(Build.MODEL.orEmpty().take(80).ifBlank { "Android" }, messages, calls, sends, BuildConfig.VERSION_NAME.take(32))

    /** The session ended (signed out, or ended in the console): nothing of it is kept to be sent. */
    fun ended(key: String) {
        store.change { state ->
            state.copy(consents = state.consents - key, queue = state.queue.filterNot { it.key == key })
        }
    }

    private suspend fun <T> ending(key: String, call: suspend () -> T): T = try {
        call()
    } catch (e: ApiException) {
        if (e.status == 401) ended(key)
        throw e
    }

    // ───────────── sending to the app ─────────────

    /**
     * Sends what waits, oldest first, [BATCH] at a time, and drops each event once the app answered for it.
     * False when something is kept for a later try.
     *
     * A batch the server cannot read (422) is sent again one event at a time, and the event refused alone is
     * dropped: one bad event holds nothing back. A 429 is not tried again before its `Retry-After`.
     */
    suspend fun upload(): Boolean {
        var all = true
        for (key in settle().consents.keys) {
            try {
                if (state().consents[key]?.unsaid == true) register(key)
                all = uploadTo(key) && all
            } catch (e: ApiException) {
                // 409, 429 and the rest keep the queue; after a 401 there is none left.
                if (e.status != 401) all = false
            } catch (e: NetworkException) {
                all = false
            }
        }
        return all
    }

    private suspend fun uploadTo(key: String): Boolean {
        var registered = false
        // How many of the next events go one by one, after a batch was refused whole.
        var alone = 0
        while (true) {
            val state = settle()
            val wait = (state.holds[key] ?: 0) - CaptureGraph.now()
            // A wait longer than any the server asks for is a clock that was set back.
            if (wait in 1..LONGEST_HOLD_MS && state.queue.any { it.key == key }) return false
            val batch = state.queue.filter { it.key == key }.sortedBy { it.at }.take(if (alone > 0) 1 else BATCH)
            val session = session(key)
            if (batch.isEmpty() || session == null) return true
            val events = batch.map {
                PhoneEvent(it.id, it.kind.wire, it.number, it.name, it.text, Instant.ofEpochMilli(it.at).toString())
            }
            val receipts = try {
                ending(key) { CaptureGraph.api(session).report(session.org, session.app, events) }
            } catch (e: ApiException) {
                if (e.status == 422) {
                    if (batch.size > 1) {
                        alone = batch.size
                    } else {
                        alone--
                        store.change { it.copy(queue = it.queue - batch.single(), refused = it.refused + 1) }
                    }
                    continue
                }
                val seconds = e.retryAfter
                if (e.status == 429 && seconds != null) {
                    val until = CaptureGraph.now() + seconds.coerceAtMost(LONGEST_HOLD_MS / 1000) * 1000
                    store.change { it.copy(holds = it.holds + (key to until)) }
                }
                if (registered || "no_device" !in e.codes) throw e
                registered = true
                register(key)
                continue
            }
            val answered = receipts.map { it.id }.toSet()
            store.change { state ->
                state.copy(
                    queue = state.queue.filterNot { it.key == key && it.id in answered },
                    refused = state.refused + receipts.count { it.outcome == "refused" },
                )
            }
            if (batch.any { it.id !in answered }) return false
            alone--
        }
    }

    private fun String.clipped(most: Int): String =
        if (length <= most) this else take(if (this[most - 1].isHighSurrogate()) most - 1 else most)

    companion object {
        val KEPT_MS = TimeUnit.DAYS.toMillis(7)
        const val BATCH = 50
        private val LONGEST_HOLD_MS = TimeUnit.DAYS.toMillis(1)
        const val LAST = 10
        private const val MOST = 1000
        private const val EXCERPT = 80
        private const val MAX_NAME = 120
        private const val MAX_TEXT = 4000
    }
}
