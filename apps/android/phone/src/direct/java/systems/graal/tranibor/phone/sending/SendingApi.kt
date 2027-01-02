package systems.graal.tranibor.phone.sending

import kotlinx.serialization.Serializable
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import systems.graal.tranibor.net.ApiJson
import systems.graal.tranibor.phone.AppApi

/** `AppPhoneMessages`. */
@Serializable
data class Claimed(val id: String, val to: String, val text: String)

@Serializable
data class ClaimedList(val items: List<Claimed>)

/** `AppPhoneMessageReport`. */
@Serializable
data class MessageReport(val outcome: String, val detail: String? = null)

/** The two calls of the outbox (S112-52). */
class SendingApi(origin: String, token: () -> String?) : AppApi(origin, token) {
    suspend fun claim(org: String, app: String): List<Claimed> =
        postEmpty("/me/apps/$org/$app/device/outbox/claims", ClaimedList.serializer()).items

    /** 204, and nothing else, says the server has it. */
    suspend fun report(org: String, app: String, message: String, report: MessageReport) {
        val url = url("/me/apps/$org/$app/device/outbox").newBuilder()
            .addPathSegment(message).addPathSegment("report").build()
        val body = ApiJson.encodeToString(MessageReport.serializer(), report).toRequestBody(jsonType)
        call(authorise(Request.Builder().url(url).post(body)).build()).use { if (it.code != 204) throw problem(it) }
    }
}
