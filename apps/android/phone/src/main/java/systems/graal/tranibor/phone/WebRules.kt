package systems.graal.tranibor.phone

import android.net.Uri
import android.webkit.PermissionRequest

/** A cookie as `CookieManager` takes it: the address it is for, and the `Set-Cookie` line. */
data class Cookie(val url: String, val value: String)

/** What the web view may do, kept apart from it so that each rule is read and tested by itself. */
object WebRules {
    private const val NAME = "tranibor_app"
    private const val PREFIX = "cha_"
    private val ELSEWHERE = setOf("http", "https", "mailto", "tel", "sms", "smsto", "geo")
    private val CAPTURE = listOf(PermissionRequest.RESOURCE_VIDEO_CAPTURE, PermissionRequest.RESOURCE_AUDIO_CAPTURE)

    /** Whether [url] is of the instance [origin] itself: same scheme, host and port, and no user-info. */
    fun inside(origin: String, url: String?): Boolean {
        if (url == null || '\\' in url) return false
        val own = Uri.parse(origin)
        val asked = Uri.parse(url)
        if (!asked.isHierarchical || !"https".equals(asked.scheme, ignoreCase = true)) return false
        if (asked.encodedAuthority?.contains('@') != false) return false
        return own.host.equals(asked.host, ignoreCase = true) && port(own) == port(asked)
    }

    private fun port(uri: Uri) = if (uri.port == -1) 443 else uri.port

    /** Whether an address that leaves the web view is handed to another application, or dropped. */
    fun opensElsewhere(url: String): Boolean = Uri.parse(url).scheme?.lowercase() in ELSEWHERE

    /**
     * The session of the web view (S112-22): the bearer without its prefix, sent to the routes of this app
     * only. Its path and attributes are the server's own.
     */
    fun cookie(session: AppSession): Cookie = line(session, session.token.removePrefix(PREFIX), "")

    fun forgetting(session: AppSession): Cookie = line(session, "", "; Max-Age=0")

    private fun line(session: AppSession, value: String, more: String): Cookie {
        val path = "/api/v1/me/apps/${session.org}/${session.app}"
        return Cookie(session.origin + path, "$NAME=$value; Path=$path; Secure; HttpOnly; SameSite=Lax$more")
    }

    fun holdsCookie(cookies: String?): Boolean = cookies?.split(';')?.any { it.trim().startsWith("$NAME=") } == true

    /** Of what a page asks: the camera and the microphone, to the origin only. Nothing else, to nobody. */
    fun grantable(origin: String, asking: String, resources: Array<String>): List<String> =
        if (inside(origin, asking)) resources.filter { it in CAPTURE } else emptyList()
}
