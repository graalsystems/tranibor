package systems.graal.tranibor.phone

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import systems.graal.tranibor.net.ApiTransport
import systems.graal.tranibor.net.NetworkException

@Serializable
data class AppEntry(val org: String, val slug: String, val name: String, val customer: String)

@Serializable
data class SignedIn(val app: AppEntry, val credential: String? = null)

@Serializable
data class PublicApp(val name: String, val customer: String, val partner: String, val language: String = "en")

@Serializable
data class ScreenWaiting(val id: String, val waiting: Int = 0)

@Serializable
data class Me(val language: String = "en", val screens: List<ScreenWaiting> = emptyList())

@Serializable
data class PushState(@SerialName("public_key") val publicKey: String? = null)

@Serializable
data class PushKeys(val p256dh: String, val auth: String)

@Serializable
data class PushDevice(val endpoint: String, val keys: PushKeys, @SerialName("device_name") val deviceName: String)

@Serializable
data class PushRegistered(val id: String)

@Serializable
private data class Join(val token: String, val client: String, @SerialName("device_name") val deviceName: String)

@Serializable
private data class SignIn(
    val email: String,
    val code: String,
    val client: String,
    @SerialName("device_name") val deviceName: String,
)

/**
 * The calls this application makes to one instance. No redirect is followed: a credential, or an
 * invitation's token, goes to the address it was given for and nowhere a server sends it.
 */
open class AppApi(origin: String, token: () -> String?, http: OkHttpClient = withoutRedirects()) :
    ApiTransport(origin, token, http) {

    suspend fun publicApp(org: String, app: String): PublicApp = get("/public/apps/$org/$app", PublicApp.serializer())

    suspend fun join(org: String, app: String, invitation: String, deviceName: String): SignedIn = phone(
        post(
            "/public/apps/$org/$app/join", Join.serializer(), Join(invitation, "phone", deviceName),
            SignedIn.serializer(), auth = false,
        ),
    )

    suspend fun signIn(org: String, app: String, email: String, code: String, deviceName: String): SignedIn = phone(
        post(
            "/public/apps/$org/$app/sign-in", SignIn.serializer(), SignIn(email, code, "phone", deviceName),
            SignedIn.serializer(), auth = false,
        ),
    )

    suspend fun me(org: String, app: String): Me = get("/me/apps/$org/$app", Me.serializer())

    suspend fun signOut(org: String, app: String) {
        val request = Request.Builder().url(url("/me/apps/$org/$app/sign-out")).post(ByteArray(0).toRequestBody(null))
        call(authorise(request).build()).use { if (!it.isSuccessful) throw problem(it) }
    }

    suspend fun pushState(org: String, app: String): PushState =
        get("/me/apps/$org/$app/push-subscriptions", PushState.serializer())

    suspend fun registerPush(org: String, app: String, device: PushDevice): PushRegistered = post(
        "/me/apps/$org/$app/push-subscriptions", PushDevice.serializer(), device, PushRegistered.serializer(),
    )

    /** A phone is answered with its bearer, which must be fit to be a cookie's value too. */
    private fun phone(signed: SignedIn): SignedIn {
        if (signed.credential?.matches(CREDENTIAL) != true) {
            throw NetworkException("The server gave no credential for a phone.")
        }
        return signed
    }

    companion object {
        private val CREDENTIAL = Regex("cha_[A-Za-z0-9._=-]+")

        fun withoutRedirects(): OkHttpClient =
            defaultHttp().newBuilder().followRedirects(false).followSslRedirects(false).build()
    }
}
