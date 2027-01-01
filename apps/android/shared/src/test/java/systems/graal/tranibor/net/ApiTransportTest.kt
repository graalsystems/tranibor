package systems.graal.tranibor.net

import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.Serializable
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import okhttp3.Request
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

/** The transport, told through a client that is neither application's: each writes its own typed calls on it. */
class ApiTransportTest {
    @Serializable
    data class Thing(val slug: String)

    private class Probe(origin: String, token: () -> String?) : ApiTransport(origin, token) {
        suspend fun things(): List<Thing> = all("/things", Thing.serializer())

        suspend fun watch(onEvent: (SseEvent) -> Unit) =
            stream(Request.Builder().url(url("/things/stream")).get(), onEvent, longLived = true)
    }

    private lateinit var server: MockWebServer
    private lateinit var api: Probe

    @Before fun up() {
        server = MockWebServer().also { it.start() }
        api = Probe(server.url("/").toString().trimEnd('/'), { "chs_secret" })
    }

    @After fun down() = server.close()

    private fun json(code: Int, body: String) = MockResponse.Builder().code(code).addHeader("Content-Type", "application/json").body(body).build()

    @Test fun `a request carries the bearer token and goes under the api prefix`() = runBlocking {
        server.enqueue(json(200, """{"items":[{"slug":"acme"}],"meta":{"next_cursor":null,"has_more":false}}"""))
        assertEquals("acme", api.things().single().slug)
        val request = server.takeRequest()
        assertEquals("/api/v1/things", request.url.encodedPath)
        assertEquals("Bearer chs_secret", request.headers["Authorization"])
    }

    @Test fun `a paged list is read as the contract gives it, every page followed`() = runBlocking {
        server.enqueue(json(200, """{"items":[{"slug":"a1"}],"meta":{"next_cursor":"c2","has_more":true}}"""))
        server.enqueue(json(200, """{"items":[{"slug":"a2"}],"meta":{"next_cursor":null,"has_more":false}}"""))
        assertEquals(listOf("a1", "a2"), api.things().map { it.slug })
        val first = server.takeRequest().url
        assertEquals("/api/v1/things", first.encodedPath)
        assertEquals("200", first.queryParameter("limit"))
        assertNull(first.queryParameter("cursor"))
        assertEquals("c2", server.takeRequest().url.queryParameter("cursor"))
    }

    // A timeout of its own: read on the caller's thread, the stream would hold this test until it ended.
    @Test(timeout = 15_000)
    fun `a stream is read off the caller's thread, which stays free, and a cancel ends it`() = runBlocking {
        // One byte a second after the first event: an open activity stream. Read on the caller's thread (the UI's),
        // it froze the app (ANR).
        server.enqueue(
            MockResponse.Builder().code(200).addHeader("Content-Type", "text/event-stream")
                .body("data: a\n\n" + ": keep-alive\n".repeat(20)).throttleBody(1, 1, TimeUnit.SECONDS).build(),
        )
        val first = CompletableDeferred<Unit>()
        val reading = launch { api.watch { first.complete(Unit) } }
        first.await() // the read is under way, the link stays open
        val t0 = System.nanoTime()
        repeat(5) { delay(50) }
        val free = (System.nanoTime() - t0) / 1_000_000
        assertTrue("the caller's thread was blocked for $free ms", free < 2_000)
        val t1 = System.nanoTime()
        reading.cancelAndJoin()
        val stopped = (System.nanoTime() - t1) / 1_000_000
        assertTrue("a cancel took $stopped ms to end the read", stopped < 2_000)
    }

    @Test fun `a step-up refusal is told apart from a dead session`() {
        server.enqueue(json(401, """{"title":"Unauthorized","detail":"fresh sign-in","code":"step_up_required"}"""))
        server.enqueue(json(401, """{"title":"Unauthorized","detail":"gone"}"""))
        val stepUp = assertThrows(ApiException::class.java) { runBlocking { api.things() } }
        val dead = assertThrows(ApiException::class.java) { runBlocking { api.things() } }
        assertTrue(stepUp.needsFreshSignIn)
        assertFalse(stepUp.sessionEnded)
        assertTrue(dead.sessionEnded)
    }

    @Test fun `codes of a validation error are gathered`() {
        server.enqueue(json(422, """{"title":"Invalid","errors":[{"error":"decision_requires_session"}]}"""))
        val e = assertThrows(ApiException::class.java) { runBlocking { api.things() } }
        assertTrue(e.needsOwnSession)
    }

    @Test fun `an unreachable instance is a network error`() {
        server.close()
        assertThrows(NetworkException::class.java) { runBlocking { api.things() } }
    }
}
