package systems.graal.tranibor.phone.capture

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Looper
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.Switch
import android.widget.TextView
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import systems.graal.tranibor.phone.MainActivity
import systems.graal.tranibor.phone.PhoneNotifications

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class ScreenTest {
    private val rig = Rig(permissions = false)

    @After
    fun stop() = rig.server.close()

    private fun open(): MessagesAndCallsActivity {
        val intent = Intent(rig.context, MessagesAndCallsActivity::class.java).putExtra(PhoneNotifications.EXTRA_KEY, rig.app.key)
        val activity = Robolectric.buildActivity(MessagesAndCallsActivity::class.java, intent).setup().get()
        activity.until { rig.heard.isNotEmpty() && texts().any { it == "Text messages" || "asks for no" in it } }
        return activity
    }

    private fun MessagesAndCallsActivity.until(done: MessagesAndCallsActivity.() -> Boolean) {
        val end = System.currentTimeMillis() + 10_000
        while (true) {
            shadowOf(Looper.getMainLooper()).idle()
            if (done()) return
            check(System.currentTimeMillis() < end) { "not there: ${texts()}" }
            Thread.sleep(10)
        }
    }

    private fun views(root: View): Sequence<View> = sequence {
        yield(root)
        if (root is ViewGroup) for (i in 0 until root.childCount) yieldAll(views(root.getChildAt(i)))
    }

    private fun MessagesAndCallsActivity.all() = views(window.decorView).toList()
    private fun MessagesAndCallsActivity.texts() = all().filterIsInstance<TextView>().map { it.text.toString() }
    private fun MessagesAndCallsActivity.tagged(tag: String) = all().firstOrNull { it.tag == tag }
    private fun MessagesAndCallsActivity.press(tag: String) {
        (tagged(tag) as Button).performClick()
        shadowOf(Looper.getMainLooper()).idle()
    }

    private fun MessagesAndCallsActivity.answer(granted: Boolean) {
        val asked = shadowOf(this).lastRequestedPermission
        if (granted) rig.grant(*asked.requestedPermissions)
        val result = if (granted) PackageManager.PERMISSION_GRANTED else PackageManager.PERMISSION_DENIED
        onRequestPermissionsResult(asked.requestCode, asked.requestedPermissions, IntArray(1) { result })
        shadowOf(Looper.getMainLooper()).idle()
    }

    @Test
    fun theWebPageFindsThisScreen() {
        val main = Robolectric.buildActivity(MainActivity::class.java).setup().get()
        assertEquals("true", main.hello()["messages_and_calls"].toString())
        val intent = Intent(MainActivity.ACTION_MESSAGES_AND_CALLS).setPackage(rig.context.packageName)
        assertEquals(MessagesAndCallsActivity::class.java.name, intent.resolveActivity(rig.context.packageManager)?.className)
    }

    @Test
    fun openingItRegistersThePhoneWithEverythingOff() {
        open()
        val said = rig.heard.single()
        assertEquals("PUT", said.method)
        assertEquals(listOf("false", "false", "false"), listOf("messages", "missed_calls", "sends").map { said.body.text(it) })
    }

    @Test
    fun aScreenSaysWhatItIsForBeforeTheSystemAsksAndNotNowAsksNothing() {
        val screen = open()
        screen.press("see:messages")
        assertTrue(screen.texts().any { "cannot read the older ones" in it })
        screen.press("not-now")
        assertNull(shadowOf(screen).lastRequestedPermission)
        screen.press("see:missed_calls")
        screen.press("continue")
        assertEquals(
            listOf(Manifest.permission.READ_CALL_LOG),
            shadowOf(screen).lastRequestedPermission.requestedPermissions.toList(),
        )
    }

    @Test
    fun aRefusalTheSystemAskedNothingForShowsTheStepsOfRestrictedSettings() {
        val screen = open()
        screen.press("see:messages")
        screen.press("continue")
        screen.answer(granted = false)
        assertTrue("Your phone holds this back" in screen.texts())
        assertTrue(screen.all().any { it is RestrictedSettingsDrawing })
        screen.press("open-settings")
        assertEquals(
            "package:${rig.context.packageName}",
            shadowOf(screen).nextStartedActivity.dataString,
        )
        screen.press("back")
        assertTrue(screen.tagged("restricted:messages") != null)
    }

    @Test
    fun thePersonSeesWhatWouldLeaveThenSwitchesItOn() {
        val screen = open()
        screen.press("see:messages")
        screen.press("continue")
        screen.answer(granted = true)
        assertTrue(screen.texts().any { "Nothing yet" in it })
        rig.capture().received("+33612345678", "Bonjour")
        rig.capture().received("BNPPARIBAS", "Votre solde")
        rig.capture().received("+33611111111", "code 4821")
        screen.press("see:missed_calls") // draws the screen again
        screen.press("not-now")
        val lines = screen.texts()
        for (end in listOf("Would be sent", "Stays here: not from a telephone number", "Stays here: it holds a code")) {
            assertTrue(end, lines.any { it.endsWith(end) })
        }
        screen.press("never:+33612345678")
        assertTrue(screen.texts().any { it.endsWith("Stays here: on your “Never send” list") })
        assertEquals(1, rig.heard.size) // nothing but the registration

        val switch = screen.tagged("switch:messages") as Switch
        assertEquals(false, switch.isChecked)
        switch.isChecked = true
        screen.until { rig.capture().state().consents[rig.app.key]?.messages != null }
        assertEquals("true", rig.heard.last().body.text("messages"))
        // What was there before the yes does not leave.
        assertEquals(emptyList<Queued>(), rig.capture().state().queue)
        screen.until { (tagged("switch:messages") as Switch).isChecked }
        (screen.tagged("switch:messages") as Switch).isChecked = false
        assertNull(rig.capture().state().consents[rig.app.key]?.messages)
    }

    @Test
    fun aLateCheckIsSaid() {
        rig.grant(Manifest.permission.RECEIVE_SMS)
        runBlocking { rig.capture().switchOn(rig.app.key, Kind.MESSAGE) }
        rig.heard.clear()
        assertTrue(open().texts().none { "late" in it })
        rig.now += 2 * 60 * 60 * 1000
        rig.heard.clear()
        assertTrue(open().texts().any { "The last check is late" in it })
    }
}
