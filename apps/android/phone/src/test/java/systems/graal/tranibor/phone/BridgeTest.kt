package systems.graal.tranibor.phone

import android.net.Uri
import android.webkit.WebView
import androidx.webkit.JavaScriptExecutionException
import androidx.webkit.JavaScriptReplyProxy
import androidx.webkit.WebMessageCompat
import androidx.webkit.WebViewOutcomeReceiver
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class BridgeTest {
    private val origin = "https://apps.example.com"
    private val done = mutableListOf<String>()
    private val replies = mutableListOf<String>()

    private val host = object : BridgeHost {
        override fun hello() = buildJsonObject { put("build", "store") }.also { done += "hello" }
        override fun askNotifications(answer: (JsonObject) -> Unit) {
            done += "ask"
            answer(buildJsonObject { put("asked", true) })
        }
        override fun openSettings(screen: String) { done += "settings $screen" }
        override fun outboxNow() { done += "outbox" }
        override fun signIn(org: String, app: String, email: String, code: String, answer: (JsonObject) -> Unit) {
            done += "sign-in $org/$app $email $code"
            answer(buildJsonObject { })
        }
        override fun saveFile(name: String, mediaType: String, content: ByteArray) {
            done += "file $name $mediaType ${String(content)}"
        }
    }

    private val proxy = object : JavaScriptReplyProxy() {
        override fun postMessage(message: String) { replies += message }
        override fun postMessage(arrayBuffer: ByteArray) = error("text only")
        override fun executeJavaScript(
            script: String,
            receiver: WebViewOutcomeReceiver<String, JavaScriptExecutionException>?,
        ) = error("no script is run")
    }

    private fun send(message: String, from: String = origin, mainFrame: Boolean = true) {
        Bridge(origin, host).onPostMessage(
            WebView(RuntimeEnvironment.getApplication()), WebMessageCompat(message), Uri.parse(from), mainFrame, proxy,
        )
    }

    @Test
    fun aMessageFromAnInnerFrameIsIgnored() {
        send("""{"id":1,"type":"hello"}""", mainFrame = false)
        send("""{"id":2,"type":"sign-in","org":"acme","app":"north","email":"a@b.c","code":"123456"}""", mainFrame = false)
        assertEquals(emptyList<String>(), done)
        assertEquals(emptyList<String>(), replies)
    }

    @Test
    fun aMessageFromAnotherOriginIsIgnored() {
        send("""{"id":1,"type":"hello"}""", from = "https://pages.example.net")
        send("""{"id":1,"type":"hello"}""", from = "null")
        assertEquals(emptyList<String>(), done)
        assertEquals(emptyList<String>(), replies)
    }

    @Test
    fun eachMessageIsAnsweredWithItsNumber() {
        send("""{"id":7,"type":"hello"}""")
        send("""{"id":8,"type":"ask-permission","permission":"notifications"}""")
        send("""{"id":9,"type":"settings","screen":"messages"}""")
        send("""{"id":10,"type":"outbox-now"}""")
        send("""{"id":11,"type":"sign-in","org":"acme","app":"north","email":"a@b.c","code":"123456"}""")
        send("""{"id":12,"type":"file","name":"q.pdf","media_type":"application/pdf","content":"aGVsbG8="}""")
        assertEquals(
            listOf("hello", "ask", "settings messages", "outbox", "sign-in acme/north a@b.c 123456", "file q.pdf application/pdf hello"),
            done,
        )
        assertEquals("""{"build":"store","id":7,"ok":true}""", replies.first())
        assertEquals(6, replies.size)
    }

    @Test
    fun whatItDoesNotKnowIsRefusedAndWhatIsNotAMessageIgnored() {
        send("""{"id":1,"type":"read-the-token"}""")
        send("""{"id":2,"type":"sign-in","org":"../x","app":"north","email":"a@b.c","code":"123456"}""")
        send("not json")
        send("""{"type":"hello"}""")
        assertEquals(emptyList<String>(), done)
        assertEquals(2, replies.size)
        replies.forEach { assertEquals(true, it.contains("\"ok\":false")) }
    }
}
