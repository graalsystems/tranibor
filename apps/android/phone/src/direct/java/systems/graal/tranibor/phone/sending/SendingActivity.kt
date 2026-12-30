package systems.graal.tranibor.phone.sending

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.text.format.DateUtils
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.Button
import android.widget.CompoundButton
import android.widget.LinearLayout
import android.widget.RadioButton
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.launch
import systems.graal.tranibor.net.ApiException
import systems.graal.tranibor.net.NetworkException
import systems.graal.tranibor.phone.AppSession
import systems.graal.tranibor.phone.PhoneGraph
import systems.graal.tranibor.phone.PhoneNotifications
import systems.graal.tranibor.phone.R
import systems.graal.tranibor.phone.capture.Capture
import systems.graal.tranibor.phone.capture.CaptureGraph
import systems.graal.tranibor.phone.capture.Consent
import systems.graal.tranibor.phone.capture.RestrictedSettingsDrawing

/**
 * "Send from this phone", for one app (S112-56): the switch and what it costs, the permission behind a screen
 * that says what for, the SIM when there are two, and the list "Sent by the app".
 */
class SendingActivity : ComponentActivity() {
    private lateinit var capture: Capture
    private lateinit var sender: Sender
    private lateinit var session: AppSession

    private var asked: List<String>? = null
    private var said: String? = null
    private var explaining = false
    private var restricted = false
    private var refusedOnce = false
    private var busy = false

    private val sendPermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) return@registerForActivityResult switch(true)
        refusedOnce = true
        // The system asked nothing: an application installed from a file is held back (Android 13 and later).
        val held = Build.VERSION.SDK_INT >= 33 && !shouldShowRequestPermissionRationale(Manifest.permission.SEND_SMS)
        if (held) restricted = true else said = getString(R.string.capture_refused)
        render()
    }

    private val simPermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (!granted) said = getString(R.string.sim_refused)
        render()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        capture = Capture(this)
        sender = Sender(this)
        val held = PhoneGraph.sessions(this).all()
        val key = intent.getStringExtra(PhoneNotifications.EXTRA_KEY)
        session = held.find { it.key == key } ?: held.singleOrNull() ?: return finish()
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (explaining || restricted) leaveStep() else finish()
            }
        })
        register()
    }

    override fun onResume() {
        super.onResume()
        if (!::session.isInitialized) return
        SendingWork.schedule(this)
        render()
    }

    private fun register() {
        lifecycleScope.launch {
            attempt {
                asked = capture.register(session.key).asked
                said = null
            }
        }
    }

    private suspend fun attempt(call: suspend () -> Unit) {
        try {
            call()
        } catch (e: ApiException) {
            said = if (e.status == 401) getString(R.string.capture_signed_out) else e.message
        } catch (e: NetworkException) {
            said = getString(R.string.no_network)
        }
        busy = false
        render()
    }

    private fun switch(on: Boolean) {
        said = null
        busy = true
        render()
        lifecycleScope.launch {
            attempt {
                if (!capture.switchSends(session.key, on)) said = getString(R.string.capture_not_asked)
            }
        }
    }

    private fun leaveStep() {
        explaining = false
        restricted = false
        render()
    }

    private fun render() {
        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            val space = dp(24)
            setPadding(space, space, space, space)
        }
        when {
            restricted -> column.restrictedSteps()
            explaining -> column.explain()
            else -> column.main()
        }
        val scroll = ScrollView(this).apply { addView(column) }
        ViewCompat.setOnApplyWindowInsetsListener(scroll) { view, insets ->
            val covered = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout(),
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

    private fun LinearLayout.explain() {
        words(R.string.explain_send_title, 24f)
        words(R.string.sending_price, 20f)
        words(R.string.explain_send)
        button(R.string.capture_continue, "continue") {
            explaining = false
            sendPermission.launch(Manifest.permission.SEND_SMS)
            render()
        }
        button(R.string.capture_not_now, "not-now") { leaveStep() }
    }

    private fun LinearLayout.restrictedSteps() {
        words(R.string.restricted_title, 24f)
        words(R.string.restricted_why)
        add(RestrictedSettingsDrawing(context))
        words(R.string.restricted_steps_send)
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
        words(R.string.sending_title, 24f)
        words(getString(R.string.capture_to, session.name, session.customer))
        words(R.string.sending_price, 20f)
        val on = capture.settle().consents[session.key]?.sends == true
        val known = asked
        said?.let { words(it) }
        if (known == null && said != null) button(R.string.retry, "retry") { register() }

        when {
            !SendingGraph.sms(context).offered() -> words(R.string.sending_no_sim)
            known != null && "sends" !in known && !on -> words(R.string.sending_not_asked)
            !capture.granted(Manifest.permission.SEND_SMS) -> {
                button(R.string.sending_allow, "allow-sending") { explaining = true; render() }
                if (refusedOnce && Build.VERSION.SDK_INT >= 33) {
                    button(R.string.restricted_link, "restricted") { restricted = true; render() }
                }
            }
            known != null || on -> {
                add(
                    Switch(context).apply {
                        tag = "switch:sends"
                        text = getString(R.string.sending_switch, session.name)
                        isChecked = on
                        isEnabled = !busy
                        setOnCheckedChangeListener { _: CompoundButton, checked: Boolean -> switch(checked) }
                    },
                )
                words(R.string.sending_rule)
                simChoice()
            }
        }
        sentByTheApp()
    }

    private fun LinearLayout.simChoice() {
        val sms = SendingGraph.sms(context)
        if (sms.slots() < 2) return
        words(R.string.sim_title, 20f)
        when (sender.simTrouble()) {
            "NO_SIM_CHOSEN" -> words(R.string.sim_none)
            "SIM_GONE" -> words(R.string.sim_gone)
        }
        val held = sms.sims()
        if (held == null) {
            words(R.string.sim_default)
            button(R.string.sim_choose, "choose-sim") { simPermission.launch(Manifest.permission.READ_PHONE_STATE) }
            return
        }
        val current = sender.sim()
        for (sim in held) {
            add(
                RadioButton(context).apply {
                    tag = "sim:${sim.id}"
                    text = sim.name
                    isChecked = sim.id == current
                    setOnClickListener {
                        sender.choose(sim.id)
                        SendingWork.now(context)
                        render()
                    }
                },
            )
        }
    }

    private fun LinearLayout.sentByTheApp() {
        words(R.string.sent_title, 20f)
        // Of this sign-in only: the person before may have been another.
        val by = Consent.of(session)
        val rows = sender.state().rows.filter { it.key == session.key && it.session == by && it.to.isNotEmpty() }.asReversed()
        if (rows.isEmpty()) words(R.string.sent_empty)
        for (row in rows) {
            val at = DateUtils.getRelativeTimeSpanString(row.at, CaptureGraph.now(), DateUtils.MINUTE_IN_MILLIS)
            val state = when (row.state) {
                State.CLAIMED -> R.string.sent_waiting
                State.SENDING -> {
                    val since = CaptureGraph.now() - (row.sendingAt ?: row.at)
                    if (since < Sender.LEASE_MS) R.string.sent_sending else R.string.sent_unknown
                }
                State.PARTIAL -> R.string.sent_partial
                State.SENT -> R.string.sent_sent
                State.FAILED -> R.string.sent_failed
            }
            words(
                listOfNotNull(
                    "${row.to} · $at",
                    getString(state),
                    getString(R.string.sent_not_told).takeIf { row.over && !row.told },
                ).joinToString("\n"),
            )
        }
    }
}
