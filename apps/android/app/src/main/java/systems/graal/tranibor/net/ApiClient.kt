package systems.graal.tranibor.net

import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody

/** The typed calls of this application, on the transport of `:shared`. */
class ApiClient(
    origin: String,
    token: () -> String?,
    http: OkHttpClient = ApiTransport.defaultHttp(),
    io: CoroutineDispatcher = Dispatchers.IO,
) : ApiTransport(origin, token, http, io) {
    // ───────────── sign-in (no token yet) ─────────────

    suspend fun startDevice(clientName: String, org: String? = null): DeviceAuthorization =
        post("/auth/device", DeviceStartRequest.serializer(), DeviceStartRequest("cli", clientName, org), DeviceAuthorization.serializer(), auth = false)

    /** One poll: the session, or the RFC 8628 error to react to (`authorization_pending`, `slow_down`, ...). */
    suspend fun pollDevice(deviceCode: String): PollResult {
        val request = Request.Builder().url(url("/auth/device/token"))
            .post(ApiJson.encodeToString(DeviceTokenRequest.serializer(), DeviceTokenRequest(deviceCode = deviceCode)).toRequestBody(jsonType))
            .build()
        return call(request).use { response ->
            val text = response.body?.string().orEmpty()
            if (response.isSuccessful) {
                PollResult.Granted(ApiJson.decodeFromString(DeviceToken.serializer(), text))
            } else {
                val error = runCatching { ApiJson.decodeFromString(DeviceTokenError.serializer(), text) }.getOrNull()
                PollResult.Pending(error?.error ?: "unexpected_${response.code}", error?.interval)
            }
        }
    }

    sealed interface PollResult {
        data class Granted(val token: DeviceToken) : PollResult
        data class Pending(val error: String, val interval: Int?) : PollResult
    }

    // ───────────── reads ─────────────

    suspend fun orgs(): List<Org> = all("/orgs", Org.serializer())

    suspend fun agents(org: String): List<Agent> = all("/orgs/$org/agents", Agent.serializer())

    suspend fun projects(org: String): List<ProjectRef> = all("/orgs/$org/projects", ProjectRef.serializer())

    suspend fun agentVersion(org: String, slug: String, version: Int): AgentVersion =
        get("/orgs/$org/agents/$slug/versions/$version", AgentVersion.serializer())

    suspend fun assistants(): List<MyAssistant> = get("/me/assistants", MyAssistantList.serializer()).items

    suspend fun conversations(): List<ConversationSummary> = get("/me/conversations", ConversationPage.serializer()).items

    suspend fun conversation(id: String): Conversation = get("/me/conversations/$id", Conversation.serializer())

    suspend fun activity(org: String): ActivityList = get("/orgs/$org/activity", ActivityList.serializer())

    suspend fun sessions(): List<SurfaceSession> = all("/me/sessions", SurfaceSession.serializer())

    suspend fun pending(): List<PendingItem> = get("/me/pending?limit=200", PendingList.serializer()).items

    suspend fun vapidKey(): String = get("/push/vapid-public-key", PushVapidKey.serializer()).publicKey

    suspend fun pushSubscriptions(): List<PushSubscription> =
        get("/me/push-subscriptions", ListSerializer(PushSubscription.serializer()))

    /** Idempotent on the endpoint (the server answers 200 for a known one, 201 for a new one). */
    suspend fun registerPush(body: PushSubscriptionCreate): PushSubscription =
        post("/me/push-subscriptions", PushSubscriptionCreate.serializer(), body, PushSubscription.serializer())

    suspend fun deletePush(id: String) = deleteNoBody("/me/push-subscriptions/$id")

    suspend fun testPush(id: String): PushTestResult = postEmpty("/me/push-subscriptions/$id/test", PushTestResult.serializer())

    suspend fun rawGet(path: String): JsonElement = get(path, JsonElement.serializer())

    // ───────────── gestures ─────────────

    suspend fun stopAgent(org: String, slug: String, reason: String): AgentStopResult =
        post("/orgs/$org/agents/$slug/stop", StopRequest.serializer(), StopRequest(reason), AgentStopResult.serializer())

    suspend fun setWatch(org: String, slug: String, on: Boolean): AgentSocial =
        if (on) put("/orgs/$org/agents/$slug/watch", WatchPut.serializer(), WatchPut(), AgentSocial.serializer())
        else delete("/orgs/$org/agents/$slug/watch", AgentSocial.serializer())

    suspend fun setStar(org: String, slug: String, on: Boolean): AgentSocial =
        if (on) putEmpty("/orgs/$org/agents/$slug/star", AgentSocial.serializer())
        else delete("/orgs/$org/agents/$slug/star", AgentSocial.serializer())

    suspend fun openConversation(org: String, assistant: String): Conversation =
        post("/me/assistants/$org/$assistant/conversations", AssistantConversationOpen.serializer(), AssistantConversationOpen(), Conversation.serializer())

    suspend fun cancelConversation(id: String): ConversationSummary =
        postEmpty("/me/conversations/$id/cancel", ConversationSummary.serializer())

    /** What "stop" means for an entry of the activity feed: a run is cancelled, an agent session closed, a conversation turn cancelled. */
    suspend fun stopActivity(org: String, entry: ActivityEntry, reason: String) {
        when (entry.kind) {
            "run" -> post("/runs/${entry.id}/cancel", StopRequest.serializer(), StopRequest(reason), JsonElement.serializer())
            "session" -> deleteNoBody("/orgs/$org/agent-sessions/${entry.id}")
            else -> cancelConversation(entry.id)
        }
    }

    suspend fun endSession(id: String) = deleteNoBody("/me/sessions/$id")

    /** A decision: the path and body come from [systems.graal.tranibor.pending.Decisions.requestFor]. */
    suspend fun decide(path: String, body: JsonObject?): JsonElement =
        if (body == null) postEmpty(path.removePrefix("/api/v1"), JsonElement.serializer())
        else post(path.removePrefix("/api/v1"), JsonObject.serializer(), body, JsonElement.serializer())

    suspend fun signOut(sessionId: String) = deleteNoBody("/me/sessions/$sessionId")

    // ───────────── streams ─────────────

    /** `POST …/responses` with `stream=true`; [onEvent] sees each server-sent event until the stream ends. */
    suspend fun streamResponse(org: String, slug: String, body: AgentResponseCreate, onEvent: (SseEvent) -> Unit) =
        stream(
            Request.Builder().url(url("/orgs/$org/agents/$slug/responses"))
                .post(ApiJson.encodeToString(AgentResponseCreate.serializer(), body).toRequestBody(jsonType)),
            onEvent,
        )

    /** A message of a durable conversation; its stream names the same events. */
    suspend fun streamMessage(conversationId: String, input: String, onEvent: (SseEvent) -> Unit) =
        stream(
            Request.Builder().url(url("/me/conversations/$conversationId/messages"))
                .post(ApiJson.encodeToString(ConversationMessageCreate.serializer(), ConversationMessageCreate(input)).toRequestBody(jsonType)),
            onEvent,
        )

    /** Every change of the organisation's activity until the caller cancels (or the link drops). */
    suspend fun streamActivity(org: String, onEvent: (SseEvent) -> Unit) =
        stream(Request.Builder().url(url("/orgs/$org/activity/stream")).get(), onEvent, longLived = true)
}
