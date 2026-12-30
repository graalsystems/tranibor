package systems.graal.tranibor.phone.capture

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.ContactsContract.CommonDataKinds.Phone
import android.provider.Settings
import android.text.InputType
import android.text.format.DateUtils
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.Button
import android.widget.CompoundButton
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.lifecycle.lifecycleScope
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.launch
import systems.graal.tranibor.net.ApiException
import systems.graal.tranibor.net.NetworkException
import systems.graal.tranibor.phone.AppSession
import systems.graal.tranibor.phone.PhoneGraph
import systems.graal.tranibor.phone.PhoneNotifications
import systems.graal.tranibor.phone.R
import systems.graal.tranibor.phone.filter.Stays
import systems.graal.tranibor.phone.sending.SendingActivity
import systems.graal.tranibor.phone.sending.SendingGraph

/**
 * "What leaves this phone", for one app (S112-55): what the rule would do with the last messages and calls, a
 * switch per kind, the list "Never send", and what is kept here. Each permission has its own screen before
 * the system's question, and "Not now" asks nothing.
 */
class MessagesAndCallsActivity : ComponentActivity() {
    private enum class Want(val permission: String, val title: Int, val why: Int) {
        MESSAGES(Manifest.permission.RECEIVE_SMS, R.string.explain_messages_title, R.string.explain_messages),
        CALLS(Manifest.permission.READ_CALL_LOG, R.string.explain_calls_title, R.string.explain_calls),
        NAMES(Manifest.permission.READ_CONTACTS, R.string.explain_names_title, R.string.explain_names),
    }

    private lateinit var capture: Capture
    private lateinit var session: AppSession

    /** What the installed version of the app asks for; null until it answered. */
    private var asked: List<String>? = null
    private var said: String? = null
    private var explaining: Want? = null
    private var restricted = false
    private var asking: Want? = null
    private var refusedOnce = false
    private var busy = false

    /** When the call log was last looked at before this screen was opened, which itself looks. */
    private var checkedBefore: Long? = null

    private val permission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        val want = asking ?: return@registerForActivityResult
        asking = null
        if (!granted) {
            refusedOnce = true
            // The system asked nothing: it may be holding the permission back from an application installed
            // from a file (Android 13 and later), which only the person can lift.
            val held = Build.VERSION.SDK_INT >= 33 && !shouldShowRequestPermissionRationale(want.permission)
            if (held && want != Want.NAMES) restricted = true else said = getString(R.string.capture_refused)
        } else if (want == Want.CALLS) {
            CaptureWork.schedule(this)
        }
        render()
    }

    private val contact = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val picked = result.data?.data ?: return@registerForActivityResult
        // The picker grants this one number, without the permission to read the contacts.
        val number = runCatching {
            contentResolver.query(picked, arrayOf(Phone.NUMBER), null, null, null)
                ?.use { if (it.moveToFirst()) it.getString(0) else null }
        }.getOrNull()
        never(number.orEmpty())
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        capture = Capture(this)
        val held = PhoneGraph.sessions(this).all()
        val key = intent.getStringExtra(PhoneNotifications.EXTRA_KEY)
        session = held.find { it.key == key } ?: held.singleOrNull() ?: return finish()
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (explaining != null || restricted) leaveStep() else finish()
            }
        })
        checkedBefore = capture.state().checkedAt
        register()
    }

    override fun onResume() {
        super.onResume()
        if (!::session.isInitialized) return
        render()
    }

    private fun register() {
        lifecycleScope.launch {
            try {
                asked = capture.register(session.key).asked
                said = null
                CaptureWork.schedule(this@MessagesAndCallsActivity)
            } catch (e: ApiException) {
                said = if (e.status == 401) getString(R.string.capture_signed_out) else e.message
            } catch (e: NetworkException) {
                said = getString(R.string.no_network)
            }
            render()
        }
    }

    private fun leaveStep() {
        explaining = null
        restricted = false
        render()
    }

    private fun never(number: String) {
        said = if (capture.never(number)) null else getString(R.string.never_not_a_number)
        render()
    }

    private fun switch(kind: Kind, on: Boolean) {
        said = null
        if (!on) {
            capture.switchOff(session.key, kind)
            return render()
        }
        busy = true
        render()
        lifecycleScope.launch {
            try {
                if (!capture.switchOn(session.key, kind)) said = getString(R.string.capture_not_asked)
            } catch (e: ApiException) {
                said = if (e.status == 401) getString(R.string.capture_signed_out) else e.message
            } catch (e: NetworkException) {
                said = getString(R.string.no_network)
            }
            busy = false
            render()
        }
    }

    // ───────────── drawing ─────────────

    private fun render() {
        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            val space = dp(24)
            setPadding(space, space, space, space)
        }
        val step = explaining
        when {
            restricted -> column.restrictedSteps()
            step != null -> column.explain(step)
            else -> column.main()
        }
        val scroll = ScrollView(this).apply { addView(column) }
        ViewCompat.setOnApplyWindowInsetsListener(scroll) { view, insets ->
            val covered = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime(),
            )
            view.setPadding(covered.left, covered.top, covered.right, covered.bottom)
            WindowInsetsCompat.CONSUMED
        }
        setContentView(scroll)
    }

    private fun dp(value: Int) = (value * resources.displayMetrics.density).toInt()

    private fun LinearLayout.add(view: View) = addView(view, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))

    private fun LinearLayout.words(text: String, size: Float = 16f) = add(
        TextView(context).apply {
            this.text = text
            textSize = size
            setPadding(0, 0, 0, dp(12))
        },
    )

    private fun LinearLayout.words(text: Int, size: Float = 16f) = words(getString(text), size)

    private fun LinearLayout.button(text: Int, name: String, pressed: () -> Unit) = add(
        Button(context).apply {
            setText(text)
            tag = name
            isAllCaps = false
            setOnClickListener { pressed() }
        },
    )

    private fun LinearLayout.explain(want: Want) {
        words(want.title, 24f)
        words(want.why)
        button(R.string.capture_continue, "continue") {
            explaining = null
            asking = want
            permission.launch(want.permission)
        }
        button(R.string.capture_not_now, "not-now") { leaveStep() }
    }

    private fun LinearLayout.restrictedSteps() {
        words(R.string.restricted_title, 24f)
        words(R.string.restricted_why)
        add(RestrictedSettingsDrawing(context))
        words(R.string.restricted_steps)
        button(R.string.restricted_open, "open-settings") {
            val own = Uri.fromParts("package", packageName, null)
            try {
                startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, own))
            } catch (_: ActivityNotFoundException) {
                // A phone without that screen.
            }
        }
        button(R.string.capture_back, "back") { leaveStep() }
    }

    private fun LinearLayout.main() {
        val state = capture.settle()
        val consent = state.consents[session.key]
        words(R.string.capture_title, 24f)
        words(getString(R.string.capture_to, session.name, session.customer))
        words(R.string.capture_rule)
        said?.let { words(it) }
        val known = asked
        if (known == null && said != null) button(R.string.retry, "retry") { register() }

        val kinds = listOf(
            Triple(Kind.MESSAGE, "messages", Want.MESSAGES),
            Triple(Kind.MISSED_CALL, "missed_calls", Want.CALLS),
        ).filter { (kind, name, _) -> known?.contains(name) == true || consent?.since(kind) != null }
        val sends = SendingGraph.sms(context).offered() && (known?.contains("sends") == true || consent?.sends == true)
        if (known != null && kinds.isEmpty() && !sends) words(R.string.capture_nothing_asked)
        if (sends) {
            button(R.string.sending_open, "sending") {
                startActivity(
                    Intent(context, SendingActivity::class.java).putExtra(PhoneNotifications.EXTRA_KEY, session.key),
                )
            }
        }

        for ((kind, name, want) in kinds) {
            val label = if (kind == Kind.MESSAGE) R.string.kind_messages else R.string.kind_calls
            words(label, 20f)
            if (!capture.granted(want.permission)) {
                button(R.string.capture_see, "see:$name") { explaining = want; render() }
                if (refusedOnce && Build.VERSION.SDK_INT >= 33) {
                    button(R.string.restricted_link, "restricted:$name") { restricted = true; render() }
                }
            } else {
                add(
                    Switch(context).apply {
                        tag = "switch:$name"
                        text = getString(R.string.capture_switch, session.name)
                        isChecked = consent?.since(kind) != null
                        isEnabled = !busy
                        setOnCheckedChangeListener { _: CompoundButton, on: Boolean -> switch(kind, on) }
                    },
                )
            }
        }

        if (kinds.any { capture.granted(it.third.permission) }) preview(state)
        if (kinds.isNotEmpty() && !capture.granted(Want.NAMES.permission)) {
            button(R.string.names_add, "names") { explaining = Want.NAMES; render() }
        }
        neverList(state)
        status(state, consent)
    }

    private fun LinearLayout.preview(state: CaptureState) {
        words(R.string.preview_title, 20f)
        words(R.string.preview_explain)
        val lines = capture.preview()
        if (lines.isEmpty()) words(R.string.preview_empty)
        for (line in lines) {
            val verdict = when (line.why) {
                null -> R.string.verdict_send
                Stays.NOT_A_NUMBER -> R.string.verdict_not_a_number
                Stays.CODE -> R.string.verdict_code
                Stays.NEVER -> R.string.verdict_never
            }
            val kind = if (line.kind == Kind.MESSAGE) R.string.line_message else R.string.line_call
            val at = DateUtils.getRelativeTimeSpanString(line.at, CaptureGraph.now(), DateUtils.MINUTE_IN_MILLIS)
            words(
                listOfNotNull("${getString(kind)} · ${line.sender} · $at", line.text, getString(verdict))
                    .joinToString("\n"),
            )
            val number = line.number
            if (number != null && line.why != Stays.NEVER) button(R.string.never_this, "never:$number") { never(number) }
        }
        if (state.seen.isNotEmpty()) button(R.string.preview_forget, "forget-seen") { capture.forgetSeen(); render() }
    }

    private fun LinearLayout.neverList(state: CaptureState) {
        words(R.string.never_title, 20f)
        words(R.string.never_explain)
        for (number in state.never) {
            words(number)
            button(R.string.never_remove, "allow:$number") { capture.allow(number); render() }
        }
        button(R.string.never_from_contacts, "pick") {
            try {
                contact.launch(Intent(Intent.ACTION_PICK, Phone.CONTENT_URI))
            } catch (_: ActivityNotFoundException) {
                // A phone without contacts.
            }
        }
        val typed = EditText(context).apply {
            tag = "never-number"
            setHint(R.string.never_hint)
            inputType = InputType.TYPE_CLASS_PHONE
        }
        add(typed)
        button(R.string.never_add, "never-add") { never(typed.text.toString()) }
    }

    private fun LinearLayout.status(state: CaptureState, consent: Consent?) {
        words(R.string.status_title, 20f)
        words(getString(R.string.status_waiting, state.queue.count { it.key == session.key }))
        words(getString(R.string.status_counts, state.kept, state.dropped, state.refused))
        if (consent != null && (consent.messages != null || consent.calls != null)) {
            val last = checkedBefore ?: state.checkedAt
            if (last != null) {
                val at = DateUtils.getRelativeTimeSpanString(last, CaptureGraph.now(), DateUtils.MINUTE_IN_MILLIS)
                words(getString(R.string.status_checked, at))
                if (CaptureGraph.now() - last > LATE_MS) words(R.string.status_late)
            }
        }
        words(R.string.status_kept)
    }

    private companion object {
        /** The look is every quarter of an hour: after an hour, something holds it back. */
        val LATE_MS = TimeUnit.HOURS.toMillis(1)
    }
}
