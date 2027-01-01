package systems.graal.tranibor.phone

import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.webkit.CookieManager
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.widget.Button
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class MainActivityTest {
    private val origin = "https://apps.example.com"

    private fun open(intent: Intent? = null): MainActivity {
        val controller = Robolectric.buildActivity(MainActivity::class.java, intent ?: Intent(context, MainActivity::class.java))
        val activity = controller.setup().get()
        shadowOf(android.os.Looper.getMainLooper()).idle()
        return activity
    }

    private fun views(root: View): Sequence<View> = sequence {
        yield(root)
        if (root is ViewGroup) for (i in 0 until root.childCount) yieldAll(views(root.getChildAt(i)))
    }

    private fun MainActivity.web(): WebView? = views(window.decorView).filterIsInstance<WebView>().firstOrNull()
    private fun MainActivity.texts() = views(window.decorView).filterIsInstance<TextView>().map { it.text.toString() }.toList()

    private fun request(url: String, mainFrame: Boolean = true) = object : WebResourceRequest {
        override fun getUrl(): Uri = Uri.parse(url)
        override fun isForMainFrame() = mainFrame
        override fun isRedirect() = false
        override fun hasGesture() = true
        override fun getMethod() = "GET"
        override fun getRequestHeaders() = emptyMap<String, String>()
    }

    @Test
    fun theOnlySessionOpensItsAppWithItsCookie() {
        memorySessions(session())
        val web = open().web()!!
        assertEquals("$origin/a/acme/north", shadowOf(web).lastLoadedUrl)
        val cookies = CookieManager.getInstance().getCookie("$origin/api/v1/me/apps/acme/north")
        assertTrue(cookies, cookies.contains("tranibor_app=body.sig"))
    }

    @Test
    fun theWebViewReachesNoFileOfThePhone() {
        memorySessions(session())
        val settings = open().web()!!.settings
        assertFalse(settings.allowFileAccess)
        assertFalse(settings.allowContentAccess)
        assertTrue(settings.javaScriptEnabled)
        assertEquals(WebSettings.MIXED_CONTENT_NEVER_ALLOW, settings.mixedContentMode)
    }

    @Test
    fun anAddressOfAnotherOriginLeavesTheWebView() {
        memorySessions(session())
        val activity = open()
        val web = activity.web()!!
        val client = shadowOf(web).webViewClient
        assertFalse(client.shouldOverrideUrlLoading(web, request("$origin/a/acme/north/s/today")))
        assertNull(shadowOf(activity).nextStartedActivity)

        assertTrue(client.shouldOverrideUrlLoading(web, request("https://wa.me/33600000000?text=hi")))
        val started = shadowOf(activity).nextStartedActivity
        assertEquals(Intent.ACTION_VIEW, started.action)
        assertEquals("https://wa.me/33600000000?text=hi", started.dataString)

        // Refused and handed to nobody.
        assertTrue(client.shouldOverrideUrlLoading(web, request("intent://x#Intent;end")))
        assertNull(shadowOf(activity).nextStartedActivity)
        // The frame of a partner's page is the console's own business (its content security policy).
        assertFalse(client.shouldOverrideUrlLoading(web, request("https://pages.example.net/p", mainFrame = false)))
    }

    @Test
    fun severalAppsShowAListAndNoneShowsHowToAddOne() {
        memorySessions(session(app = "north"), session(app = "south"))
        val list = open()
        assertNull(list.web())
        val buttons = views(list.window.decorView).filterIsInstance<Button>().filter { it.tag != null }.toList()
        assertEquals(2, buttons.size)
        buttons[1].performClick()
        shadowOf(android.os.Looper.getMainLooper()).idle()
        assertEquals("$origin/a/acme/south", shadowOf(list.web()!!).lastLoadedUrl)

        memorySessions()
        val none = open()
        assertNull(none.web())
        assertTrue(none.texts().toString(), context.getString(R.string.add_scan) in none.texts())
    }

    @Test
    fun anInvitationAsksBeforeItIsUsed() {
        memorySessions()
        val link = "https://other.example.com/a/acme/north/join#${"t".repeat(32)}"
        val activity = open(Intent(Intent.ACTION_VIEW, Uri.parse(link), context, MainActivity::class.java))
        assertNull(activity.web())
        assertTrue(activity.texts().any { "other.example.com" in it })
    }

    @Test
    fun aLinkThatComesBackFromTheRecentApplicationsIsNotOpenedAgain() {
        memorySessions(session())
        val link = "https://other.example.com/a/acme/north/join#${"t".repeat(32)}"
        val intent = Intent(Intent.ACTION_VIEW, Uri.parse(link), context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY)
        assertEquals("$origin/a/acme/north", shadowOf(open(intent).web()!!).lastLoadedUrl)
    }

    @Test
    fun theManifestAsksForWhatItUsesAndForNoMessageOrCall() {
        val asked = context.packageManager
            .getPackageInfo(context.packageName, PackageManager.GET_PERMISSIONS).requestedPermissions!!.toList()
        for (name in listOf("CAMERA", "RECORD_AUDIO", "POST_NOTIFICATIONS", "INTERNET")) {
            assertTrue(name, "android.permission.$name" in asked)
        }
        if (BuildConfig.FLAVOR == "store") {
            assertEquals(emptyList<String>(), asked.filter { Regex("SMS|MMS|WAP_PUSH|CALL|READ_PHONE_").containsMatchIn(it) })
        }
    }
}
