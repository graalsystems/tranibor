package systems.graal.tranibor.phone.sending

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Looper
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.Switch
import android.widget.TextView
import androidx.activity.ComponentActivity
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
import systems.graal.tranibor.phone.PhoneNotifications
import systems.graal.tranibor.phone.capture.MessagesAndCallsActivity
import systems.graal.tranibor.phone.capture.Rig

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class SendingScreenTest {
    private val rig = Rig(permissions = false)

    @After
    fun stop() = rig.server.close()

    private fun <T : ComponentActivity> open(type: Class<T>): T {
        val intent = Intent(rig.context, type).putExtra(PhoneNotifications.EXTRA_KEY, rig.app.key)
        return Robolectric.buildActivity(type, intent).setup().get()
    }

    private fun views(root: View): Sequence<View> = sequence {
        yield(root)
        if (root is ViewGroup) for (i in 0 until root.childCount) yieldAll(views(root.getChildAt(i)))
    }

    private fun ComponentActivity.all() = views(window.decorView).toList()
    private fun ComponentActivity.texts() = all().filterIsInstance<TextView>().map { it.text.toString() }
    private fun ComponentActivity.tagged(tag: String) = all().firstOrNull { it.tag == tag }

    private fun ComponentActivity.until(done: () -> Boolean) {
        val end = System.currentTimeMillis() + 10_000
        while (true) {
            shadowOf(Looper.getMainLooper()).idle()
            if (done()) return
            check(System.currentTimeMillis() < end) { "not there: ${texts()}" }
            Thread.sleep(10)
        }
    }

    private fun ComponentActivity.press(tag: String) {
        (tagged(tag) as Button).performClick()
        shadowOf(Looper.getMainLooper()).idle()
    }

    private val price = "Messages you approve leave with your number, at your operator’s price"

    @Test
    fun thePermissionIsAskedForAfterAScreenThatSaysWhatItCosts() {
        val screen = open(SendingActivity::class.java)
        screen.until { rig.heard.isNotEmpty() }
        assertTrue(price in screen.texts())
        screen.press("allow-sending")
        assertNull(shadowOf(screen).lastRequestedPermission)
        screen.press("not-now")
        assertNull(shadowOf(screen).lastRequestedPermission)
        screen.press("allow-sending")
        assertTrue(price in screen.texts())
        screen.press("continue")
        val asked = shadowOf(screen).lastRequestedPermission
        assertEquals(listOf(Manifest.permission.SEND_SMS), asked.requestedPermissions.toList())
        rig.grant(Manifest.permission.SEND_SMS)
        screen.onRequestPermissionsResult(
            asked.requestCode, asked.requestedPermissions, intArrayOf(PackageManager.PERMISSION_GRANTED),
        )
        screen.until { (screen.tagged("switch:sends") as Switch?)?.isChecked == true }
        assertEquals(true, rig.capture().state().consents[rig.app.key]?.sends)
        (screen.tagged("switch:sends") as Switch).performClick()
        screen.until { (screen.tagged("switch:sends") as Switch?)?.isChecked == false }
        assertEquals(false, rig.capture().state().consents[rig.app.key]?.sends)
    }

    @Test
    fun theListSaysWhenAndWhatBecameOfEach() {
        rig.grant(Manifest.permission.SEND_SMS)
        val ledger = Sender(rig.context)
        runBlocking { rig.capture().switchSends(rig.app.key, true) }
        var claimed = false
        rig.other = { request, _ ->
            if (!request.url.encodedPath.endsWith("/claims") || claimed) null else {
                claimed = true
                mockwebserver3.MockResponse.Builder().body(
                    """{"items":[{"id":"m1","to":"+33600000001","text":"abc","lease_until":"2027-01-15T08:03:00Z"}]}""",
                ).build()
            }
        }
        runBlocking { ledger.pass() }
        ledger.result("m1", 0, null)
        val screen = open(SendingActivity::class.java)
        screen.until { screen.texts().any { "+33600000001" in it } }
        val line = screen.texts().single { "+33600000001" in it }
        assertTrue(line, line.lines().let { it[1] == "Sent" && it.last() == "The app has not been told yet." })
    }

    @Test
    fun theScreenOfWhatLeavesLeadsThere() {
        val screen = open(MessagesAndCallsActivity::class.java)
        screen.until { screen.tagged("sending") != null }
        screen.press("sending")
        assertEquals(SendingActivity::class.java.name, shadowOf(screen).nextStartedActivity.component?.className)
    }

    @Test
    fun aTabletWithoutASimIsNotOfferedIt() {
        rig.sms.offered = false
        val screen = open(MessagesAndCallsActivity::class.java)
        screen.until { rig.heard.isNotEmpty() && "Text messages" in screen.texts() }
        assertNull(screen.tagged("sending"))
        val sending = open(SendingActivity::class.java)
        sending.until { rig.heard.size >= 2 }
        assertNull(sending.tagged("allow-sending"))
        assertTrue(sending.texts().any { "no SIM" in it })
    }
}
