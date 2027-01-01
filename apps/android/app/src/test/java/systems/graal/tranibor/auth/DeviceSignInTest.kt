package systems.graal.tranibor.auth

import java.io.IOException
import kotlinx.coroutines.runBlocking
import okhttp3.OkHttpClient
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import systems.graal.tranibor.net.ApiClient
import systems.graal.tranibor.net.DeviceAuthorization

class DeviceSignInTest {
    // ───────────── the device flow ─────────────

    private fun codes(expires: Int = 600, interval: Int = 5) =
        DeviceAuthorization("dev", "ABCD-EFGH", "https://t/device", "https://t/device?user_code=ABCD-EFGH", expires, interval)

    private fun flow(server: MockWebServer, waits: MutableList<Long>, clock: () -> Long = { 0L }) =
        DeviceSignIn(ApiClient(server.url("/").toString().trimEnd('/'), { null }), "Phone", now = clock, wait = { waits += it })

    private fun reply(code: Int, body: String) = MockResponse.Builder().code(code).addHeader("Content-Type", "application/json").body(body).build()

    @Test fun `the link can ask for a fresh sign-in`() = runBlocking {
        val server = MockWebServer().also { it.start() }
        val flow = flow(server, mutableListOf())
        assertEquals("https://t/device?user_code=ABCD-EFGH", flow.link(codes(), fresh = false))
        assertEquals("https://t/device?user_code=ABCD-EFGH&fresh=1", flow.link(codes(), fresh = true))
        server.close()
    }

    @Test fun `it polls at the interval until the person approves`() = runBlocking {
        val server = MockWebServer().also { it.start() }
        server.enqueue(reply(400, """{"error":"authorization_pending"}"""))
        server.enqueue(reply(200, """{"access_token":"chs_x","session_id":"s1","kind":"cli","expires_in":3600}"""))
        val waits = mutableListOf<Long>()
        val token = flow(server, waits).await(codes())
        assertEquals("chs_x", token.accessToken)
        assertEquals(listOf(5000L, 5000L), waits)
        server.close()
    }

    @Test fun `slow_down lengthens the wait`() = runBlocking {
        val server = MockWebServer().also { it.start() }
        server.enqueue(reply(400, """{"error":"slow_down","interval":10}"""))
        server.enqueue(reply(200, """{"access_token":"chs_x","session_id":"s1","kind":"cli","expires_in":3600}"""))
        val waits = mutableListOf<Long>()
        flow(server, waits).await(codes())
        assertEquals(listOf(5000L, 10000L), waits)
        server.close()
    }

    @Test fun `a poll that cannot reach the instance is skipped, as in the background while the person approves`() = runBlocking {
        val server = MockWebServer().also { it.start() }
        server.enqueue(reply(200, """{"access_token":"chs_x","session_id":"s1","kind":"cli","expires_in":3600}"""))
        var cut = 2
        val http = OkHttpClient.Builder().addInterceptor { chain ->
            if (cut-- > 0) throw IOException("network blocked for a background app") else chain.proceed(chain.request())
        }.build()
        val waits = mutableListOf<Long>()
        val api = ApiClient(server.url("/").toString().trimEnd('/'), { null }, http)
        val token = DeviceSignIn(api, "Phone", now = { 0L }, wait = { waits += it }).await(codes())
        assertEquals("chs_x", token.accessToken)
        assertEquals(listOf(5000L, 5000L, 5000L), waits)
        server.close()
    }

    @Test fun `a refusal in the console ends the sign-in with words`() {
        val server = MockWebServer().also { it.start() }
        server.enqueue(reply(400, """{"error":"access_denied"}"""))
        val e = assertThrows(SignInFailed::class.java) { runBlocking { flow(server, mutableListOf()).await(codes()) } }
        assertTrue(e.message!!.contains("refused"))
        server.close()
    }

    @Test fun `an expired code ends the sign-in`() {
        val server = MockWebServer().also { it.start() }
        repeat(3) { server.enqueue(reply(400, """{"error":"authorization_pending"}""")) }
        var t = 0L
        val e = assertThrows(SignInFailed::class.java) {
            runBlocking { flow(server, mutableListOf(), clock = { t.also { t += 400_000 } }).await(codes(expires = 600)) }
        }
        assertNotEquals("", e.message)
        server.close()
    }
}
