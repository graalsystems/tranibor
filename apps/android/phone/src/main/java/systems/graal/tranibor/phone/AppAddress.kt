package systems.graal.tranibor.phone

import java.net.URI
import systems.graal.tranibor.net.Instance

/**
 * A page of an app, from a link or a scanned code: `https://<host>/a/{org}/{app}/…`. The token of an
 * invitation is the whole fragment of `…/join`, and of no other page.
 */
data class AppAddress(val origin: String, val org: String, val app: String, val path: String, val token: String?) {
    override fun toString() = "$origin$path"

    companion object {
        /** A slug: nothing that could leave a path or end a cookie's value. */
        val SLUG = Regex("[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
        private val TOKEN = Regex("[A-Za-z0-9._~=-]{20,200}")

        fun parse(text: String): AppAddress? {
            val uri = runCatching { URI(text.trim()) }.getOrNull() ?: return null
            if (!"https".equals(uri.scheme, ignoreCase = true) || uri.rawUserInfo != null) return null
            val origin = runCatching { Instance.normalise("https://${uri.rawAuthority}") }.getOrNull() ?: return null
            val path = uri.rawPath.orEmpty()
            val parts = path.split('/').filter { it.isNotEmpty() }
            if (parts.size < 3 || parts[0] != "a" || !parts.all { it.matches(SLUG) }) return null
            val joining = parts.size == 4 && parts[3] == "join"
            val token = uri.rawFragment?.takeIf { joining }
            if (joining && token != null && !token.matches(TOKEN)) return null
            return AppAddress(origin, parts[1], parts[2], "/" + parts.joinToString("/"), token)
        }
    }
}
