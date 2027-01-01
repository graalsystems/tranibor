package systems.graal.tranibor.net

import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.runInterruptible
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.serialization.KSerializer
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.Call
import okhttp3.Callback
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/**
 * How an application talks to one instance: its origin and the session token, if any. It sends requests and
 * reads answers, streams and problem documents; each application writes its own typed calls on top.
 */
open class ApiTransport(
    val origin: String,
    private val token: () -> String?,
    private val http: OkHttpClient = defaultHttp(),
    private val io: CoroutineDispatcher = Dispatchers.IO,
) {
    private val base: HttpUrl = Instance.apiBase(origin).toHttpUrl()
    protected val jsonType = "application/json".toMediaType()

    // ───────────── streams ─────────────

    protected suspend fun stream(builder: Request.Builder, onEvent: (SseEvent) -> Unit, longLived: Boolean = false) {
        val request = authorise(builder).header("Accept", "text/event-stream").build()
        val client = if (longLived) http.newBuilder().readTimeout(0, TimeUnit.MILLISECONDS).build() else http
        val response = callWith(client, request)
        response.use {
            if (!it.isSuccessful) throw problem(it)
            val source = it.body?.source() ?: return
            // The read blocks until the next event: it runs on [io], interruptible so that a cancel ends it, and
            // each event is handed to [onEvent] on the caller's own dispatcher (the UI's, which must never block).
            val events = Channel<SseEvent>(Channel.UNLIMITED)
            try {
                coroutineScope {
                    launch(io) {
                        try {
                            runInterruptible { readSse(source) { e -> events.trySend(e) } }
                        } finally {
                            events.close()
                        }
                    }
                    for (e in events) onEvent(e)
                }
            } catch (e: IOException) {
                currentCoroutineContext().ensureActive() // a cancel interrupts the read: that is not a dropped link
                throw NetworkException("The connection dropped.", e)
            }
        }
    }

    // ───────────── plumbing ─────────────

    protected fun url(path: String): HttpUrl = (base.toString().trimEnd('/') + path).toHttpUrl()

    protected fun authorise(builder: Request.Builder): Request.Builder {
        token()?.let { builder.header("Authorization", "Bearer $it") }
        return builder
    }

    protected suspend fun <T> get(path: String, out: KSerializer<T>): T =
        decode(call(authorise(Request.Builder().url(url(path)).get()).build()), out)

    /** Every item of a paged list: follows `next_cursor` while `has_more`, [PAGE_SIZE] at a time, at most [MAX_PAGES] pages. */
    protected suspend fun <T> all(path: String, item: KSerializer<T>): List<T> {
        val items = mutableListOf<T>()
        var cursor: String? = null
        repeat(MAX_PAGES) {
            val page = url(path).newBuilder().addQueryParameter("limit", PAGE_SIZE.toString())
                .apply { cursor?.let { addQueryParameter("cursor", it) } }.build()
            val read = decode(call(authorise(Request.Builder().url(page).get()).build()), Page.serializer(item))
            items += read.items
            cursor = read.meta.nextCursor
            if (!read.meta.hasMore || cursor == null) return items
        }
        return items
    }

    protected suspend fun <B, T> post(path: String, inp: KSerializer<B>, body: B, out: KSerializer<T>, auth: Boolean = true): T {
        val builder = Request.Builder().url(url(path)).post(ApiJson.encodeToString(inp, body).toRequestBody(jsonType))
        return decode(call((if (auth) authorise(builder) else builder).build()), out)
    }

    protected suspend fun <T> postEmpty(path: String, out: KSerializer<T>): T =
        decode(call(authorise(Request.Builder().url(url(path)).post(EMPTY)).build()), out)

    protected suspend fun <B, T> put(path: String, inp: KSerializer<B>, body: B, out: KSerializer<T>): T =
        decode(call(authorise(Request.Builder().url(url(path)).put(ApiJson.encodeToString(inp, body).toRequestBody(jsonType))).build()), out)

    protected suspend fun <T> putEmpty(path: String, out: KSerializer<T>): T =
        decode(call(authorise(Request.Builder().url(url(path)).put(EMPTY)).build()), out)

    protected suspend fun <T> delete(path: String, out: KSerializer<T>): T =
        decode(call(authorise(Request.Builder().url(url(path)).delete()).build()), out)

    protected suspend fun deleteNoBody(path: String) {
        call(authorise(Request.Builder().url(url(path)).delete()).build()).use { if (!it.isSuccessful) throw problem(it) }
    }

    protected fun <T> decode(response: Response, out: KSerializer<T>): T = response.use {
        if (!it.isSuccessful) throw problem(it)
        val text = it.body?.string().orEmpty()
        if (text.isBlank()) throw NetworkException("The server answered nothing.")
        try {
            ApiJson.decodeFromString(out, text)
        } catch (e: Exception) {
            throw NetworkException("The server's answer is not what this version of the app expects.", e)
        }
    }

    protected suspend fun call(request: Request): Response = callWith(http, request)

    private suspend fun callWith(client: OkHttpClient, request: Request): Response =
        suspendCancellableCoroutine { cont ->
            val call = client.newCall(request)
            cont.invokeOnCancellation { call.cancel() }
            call.enqueue(object : Callback {
                override fun onFailure(call: Call, e: IOException) {
                    if (cont.isActive) cont.resumeWithException(NetworkException("The instance cannot be reached.", e))
                }

                override fun onResponse(call: Call, response: Response) {
                    if (cont.isActive) cont.resume(response) else response.close()
                }
            })
        }

    companion object {
        /** The contract's largest `limit`. */
        const val PAGE_SIZE = 200
        const val MAX_PAGES = 20
        private val EMPTY: RequestBody = ByteArray(0).toRequestBody(null)

        fun defaultHttp(): OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(60, TimeUnit.SECONDS)
            .pingInterval(20, TimeUnit.SECONDS)
            .build()

        /** An RFC 9457 problem document, read for what the app reacts to. */
        fun problem(response: Response): ApiException {
            val text = runCatching { response.body?.string() }.getOrNull().orEmpty()
            val root = runCatching { ApiJson.parseToJsonElement(text).jsonObject }.getOrNull()
            val codes = linkedSetOf<String>()
            root?.get("code")?.let { (it as? JsonPrimitive)?.contentOrNull?.let(codes::add) }
            (root?.get("errors") as? JsonArray)?.forEach { e ->
                (e as? JsonObject)?.get("error")?.jsonPrimitive?.contentOrNull?.let(codes::add)
            }
            val title = root?.get("title")?.jsonPrimitive?.contentOrNull ?: "HTTP ${response.code}"
            val detail = root?.get("detail")?.jsonPrimitive?.contentOrNull.orEmpty()
            val retryAfter = response.header("Retry-After")?.trim()?.toLongOrNull()?.takeIf { it >= 0 }
            return ApiException(response.code, title, detail, codes, retryAfter)
        }
    }
}
