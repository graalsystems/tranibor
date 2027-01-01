package systems.graal.tranibor.phone

import kotlinx.coroutines.test.runTest
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Test
import systems.graal.tranibor.net.ApiException
import systems.graal.tranibor.net.NetworkException

/** The calls of the phone. The server here speaks clear text, so the origin is given as it is. */
class AppApiTest {
    private val server = MockWebServer()
    private lateinit var origin: String

    @Before
    fun start() {
        server.start()
        origin = server.url("").toString().trimEnd('/')
    }

    @After
    fun stop() = server.close()

    private fun answer(body: String, code: Int = 200) =
        server.enqueue(MockResponse.Builder().code(code).body(body).build())

    private val signedIn =
        """{"app":{"org":"acme","slug":"north","name":"Field desk","customer":"North"},"credential":"cha_body.sig"}"""

    @Test
    fun itJoinsAndSignsInAsAPhoneWithoutACredential() = runTest {
        answer(signedIn)
        answer(signedIn)
        val api = AppApi(origin, token = { null })
        assertEquals("cha_body.sig", api.join("acme", "north", "t".repeat(32), "Pixel").credential) // gitleaks:allow
        api.signIn("acme", "north", "a@example.org", "123456", "Pixel")
        val join = server.takeRequest()
        assertEquals("/api/v1/public/apps/acme/north/join", join.url.encodedPath)
        assertEquals("""{"token":"${"t".repeat(32)}","client":"phone","device_name":"Pixel"}""", join.body!!.utf8())
        assertNull(join.headers["Authorization"])
        val signIn = server.takeRequest()
        assertEquals("/api/v1/public/apps/acme/north/sign-in", signIn.url.encodedPath)
        assertEquals(
            """{"email":"a@example.org","code":"123456","client":"phone","device_name":"Pixel"}""",
            signIn.body!!.utf8(),
        )
    }

    @Test
    fun aCredentialThatIsNotAPhonesIsRefused() = runTest {
        for (credential in listOf("null", "\"abc\"", "\"cha_a;Domain=x\"")) { // gitleaks:allow
            answer("""{"app":{"org":"acme","slug":"north","name":"F","customer":"N"},"credential":$credential}""")
            val refused = runCatching { AppApi(origin, { null }).join("acme", "north", "t".repeat(32), "p") }
            assertEquals(credential, NetworkException::class, refused.exceptionOrNull()!!::class)
        }
    }

    @Test
    fun theCredentialFollowsNoRedirect() = runTest {
        val elsewhere = MockWebServer().also { it.start() }
        server.enqueue(MockResponse.Builder().code(307).addHeader("Location", elsewhere.url("/x").toString()).build())
        val refused = runCatching { AppApi(origin, { "cha_body.sig" }).me("acme", "north") } // gitleaks:allow
        assertEquals(307, (refused.exceptionOrNull() as ApiException).status)
        assertEquals(0, elsewhere.requestCount)
        assertEquals("Bearer cha_body.sig", server.takeRequest().headers["Authorization"]) // gitleaks:allow
        elsewhere.close()
    }
}
