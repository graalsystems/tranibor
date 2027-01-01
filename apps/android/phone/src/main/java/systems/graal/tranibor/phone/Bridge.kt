package systems.graal.tranibor.phone

import android.net.Uri
import android.util.Base64
import android.webkit.WebView
import androidx.webkit.JavaScriptReplyProxy
import androidx.webkit.WebMessageCompat
import androidx.webkit.WebViewCompat
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import systems.graal.tranibor.net.ApiJson

/** What the application does when the page asks. `answer` is called once, then or later. */
interface BridgeHost {
    fun hello(): JsonObject
    fun askNotifications(answer: (JsonObject) -> Unit)
    fun openSettings(screen: String)
    fun outboxNow()
    fun signIn(org: String, app: String, email: String, code: String, answer: (JsonObject) -> Unit)
    fun saveFile(name: String, mediaType: String, content: ByteArray)
}

/**
 * `window.traniborPhone` (`apps/web/src/lib/apps/native.ts`), given to the pages of [origin] with
 * `addWebMessageListener`, and heard from the main frame only: a partner's page runs in a frame, and nothing
 * it posts is read. Never `addJavascriptInterface`, which reaches every frame. No answer holds a credential.
 */
class Bridge(private val origin: String, private val host: BridgeHost) : WebViewCompat.WebMessageListener {

    override fun onPostMessage(
        view: WebView,
        message: WebMessageCompat,
        sourceOrigin: Uri,
        isMainFrame: Boolean,
        replyProxy: JavaScriptReplyProxy,
    ) {
        if (!isMainFrame || !WebRules.inside(origin, sourceOrigin.toString())) return
        val said = runCatching { ApiJson.parseToJsonElement(message.data.orEmpty()).jsonObject }.getOrNull() ?: return
        val id = (said["id"] as? JsonPrimitive)?.intOrNull ?: return
        fun text(name: String) = (said[name] as? JsonPrimitive)?.takeIf { it.isString }?.content.orEmpty()
        fun answer(more: JsonObject = EMPTY) {
            val ok = more["ok"] ?: JsonPrimitive(true)
            val reply = JsonObject(more + mapOf("id" to JsonPrimitive(id), "ok" to ok))
            // The page may be gone by now: nothing is owed to it then.
            runCatching { replyProxy.postMessage(reply.toString()) }
        }
        when (text("type")) {
            "hello" -> answer(host.hello())
            "ask-permission" -> host.askNotifications(::answer)
            "settings" -> answer().also { host.openSettings(text("screen")) }
            "outbox-now" -> answer().also { host.outboxNow() }
            "sign-in" -> {
                val org = text("org")
                val app = text("app")
                if (org.matches(AppAddress.SLUG) && app.matches(AppAddress.SLUG)) {
                    host.signIn(org, app, text("email"), text("code"), ::answer)
                } else {
                    answer(refusal(400, "unknown_app"))
                }
            }
            "file" -> {
                val content = runCatching { Base64.decode(text("content"), Base64.DEFAULT) }.getOrNull()
                if (content == null) {
                    answer(refusal(400, "unreadable"))
                } else {
                    val saved = runCatching { host.saveFile(text("name"), text("media_type"), content) }
                    answer(if (saved.isSuccess) EMPTY else refusal(500, "not_saved"))
                }
            }
            else -> answer(refusal(400, "unknown"))
        }
    }

    companion object {
        const val NAME = "traniborPhone"
        private val EMPTY = JsonObject(emptyMap())

        /** A status of 0: no answer came from the server. */
        fun refusal(status: Int, code: String): JsonObject = buildJsonObject {
            put("ok", false)
            put("status", status)
            put("code", code)
        }
    }
}
