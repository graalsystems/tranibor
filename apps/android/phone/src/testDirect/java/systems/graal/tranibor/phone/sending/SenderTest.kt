package systems.graal.tranibor.phone.sending

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.os.Looper
import android.telephony.SmsManager
import androidx.work.WorkInfo
import androidx.work.WorkManager
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import mockwebserver3.MockResponse
import mockwebserver3.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.unifiedpush.android.connector.data.PushMessage
import org.robolectric.Robolectric
import systems.graal.tranibor.phone.AppPushService
import systems.graal.tranibor.phone.MainActivity
import systems.graal.tranibor.phone.capture.Rig
import systems.graal.tranibor.phone.capture.text

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class SenderTest {
    private val rig = Rig()
    private val key get() = rig.app.key
    private var crash = Crash()
    private var disk = CrashingBlobs(crash)

    /** The server's outbox: what is queued, and every report it took. */
    private val queued = ArrayDeque<Pair<String, String>>()
    private val reports = mutableListOf<Triple<String, String, String?>>()
    private val claims = ArrayDeque<MockResponse>()
    private val answers = ArrayDeque<MockResponse>()

    /** The parts whose result the system has not delivered yet. */
    private val results = ArrayDeque<Pair<Given, Int>>()
    private var delivered = 0

    @Before
    fun start() {
        rig.other = ::serve
        rig.grant(Manifest.permission.SEND_SMS)
        fresh()
        runBlocking { assertTrue(rig.capture().switchSends(key, true)) }
    }

    @After
    fun stop() = rig.server.close()

    private fun fresh() {
        crash = Crash()
        disk = CrashingBlobs(crash)
        SendingGraph.blobs = { disk }
        rig.sms.crash = crash
        rig.sms.given.clear()
        queued.clear()
        reports.clear()
        results.clear()
        delivered = 0
    }

    private fun serve(request: RecordedRequest, body: JsonObject): MockResponse? {
        val path = request.url.encodedPath
        if (path.endsWith("/outbox/claims")) {
            claims.removeFirstOrNull()?.let { return it }
            val items = generateSequence { queued.removeFirstOrNull() }.take(5).joinToString(",") { (id, text) ->
                """{"id":"$id","to":"${number(id)}","text":"$text","lease_until":"2027-01-15T08:03:00Z"}"""
            }
            return MockResponse.Builder().body("""{"items":[$items]}""").build()
        }
        if (path.endsWith("/report")) {
            answers.removeFirstOrNull()?.let { return it }
            reports.add(Triple(path.split('/').dropLast(1).last(), body.text("outcome")!!, body.text("detail")))
            return MockResponse.Builder().code(204).build()
        }
        return null
    }

    private fun number(id: String) = "+336000000" + id.removePrefix("m").padStart(2, '0')

    private fun queue(id: String, parts: Int = 1) = queued.add(id to "x".repeat(10 * parts))

    private fun pass() = runBlocking { Sender(rig.context).pass() }

    private fun state(id: String) = Sender(rig.context).state().rows.single { it.id == id }.state

    private fun gone(minutes: Long) {
        rig.now += TimeUnit.MINUTES.toMillis(minutes)
        rig.up += TimeUnit.MINUTES.toMillis(minutes)
    }

    /** The system delivers what it has: [error] says, by part, what did not leave. A result is delivered once. */
    private fun deliver(error: (Given, Int) -> String? = { _, _ -> null }) {
        while (delivered < rig.sms.given.size) {
            val given = rig.sms.given[delivered++]
            given.parts.indices.forEach { results.add(given to it) }
        }
        while (true) {
            val (given, part) = results.removeFirstOrNull() ?: return
            val id = shadowOf(given.sent[part]).savedIntent.getStringExtra("id")!!
            Sender(rig.context).result(id, part, error(given, part))
        }
    }

    // ───────────── never twice ─────────────

    private enum class Network(val error: (Int) -> String?) {
        EVERY_PART_LEAVES({ null }),
        NO_PART_LEAVES({ "RADIO_OFF" }),
        ONE_PART_STAYS({ if (it == 1) "GENERIC_FAILURE" else null }),
        THE_LAST_PART_LEAVES({ if (it < 2) "NO_SERVICE" else null }),
    }

    /** One life of the phone with a death at the crash point [at], then what a phone does afterwards. */
    private fun life(network: Network, at: Int): Boolean {
        fresh()
        queue("m1", parts = 3)
        queue("m2", parts = 3)
        crash.at = at
        fun steps() {
            pass()
            deliver { _, part -> network.error(part) }
            pass()
        }
        try {
            steps()
        } catch (_: Died) {
        }
        val died = crash.dead
        crash.revive()
        // A new process: at once, then long after the lease.
        steps()
        gone(10)
        steps()
        return died
    }

    private fun check(network: Network, at: Int) {
        val where = "$network, died at $at: given ${rig.sms.given.map { it.to }}, reports $reports"
        for (id in listOf("m1", "m2")) {
            val times = rig.sms.given.count { it.to == number(id) }
            assertTrue("sent twice — $where", times <= 1)
            val said = reports.filter { it.first == id }.map { it.second }.toSet()
            assertTrue("two answers — $where", said.size <= 1)
            val left = if (times == 0) 0 else (0 until 3).count { network.error(it) == null }
            if ("sent" in said) assertEquals("called sent — $where", 3, left)
            if ("failed" in said) assertEquals("half a message called failed — $where", 0, left)
        }
    }

    @Test
    fun whereverTheProcessDiesAMessageLeavesOnceAtMostAndHalfOfOneIsNeverAFailure() {
        for (network in Network.entries) {
            var at = 0
            while (life(network, ++at).also { check(network, at) }) assertTrue("no end", at < 200)
            // Claim, two rows, two sendings and six results, and the reports: the loop went through them all.
            assertTrue("$network: only $at points", at > 20)
        }
    }

    @Test
    fun aWriteThatDidNotReachTheDiskSendsNothing() {
        queue("m1")
        // The row is written; the write of `sending` is taken and lost.
        disk.keeps = { disk.writes != 2 }
        pass()
        assertTrue(disk.writes >= 2)
        assertEquals(emptyList<Given>(), rig.sms.given)
        assertEquals(State.CLAIMED, state("m1"))
        disk.keeps = { true }
        pass()
        assertEquals(1, rig.sms.given.size)
    }

    // ───────────── what is told ─────────────

    @Test
    fun everyPartTakenIsSent() {
        queue("m1", parts = 3)
        pass()
        assertEquals(3, rig.sms.given.single().parts.size)
        assertEquals(1, rig.sms.given.single().sim)
        assertEquals(State.SENDING, state("m1"))
        assertEquals(emptyList<Any>(), reports)
        deliver()
        pass()
        assertEquals(listOf(Triple("m1", "sent", null)), reports)
    }

    @Test
    fun threePartsOfWhichOneFailsAreReportedToNobody() {
        queue("m1", parts = 3)
        pass()
        deliver { _, part -> "RADIO_OFF".takeIf { part == 1 } }
        pass()
        gone(60)
        pass()
        assertEquals(State.PARTIAL, state("m1"))
        assertEquals(emptyList<Any>(), reports)
        assertEquals(1, rig.sms.given.size)
    }

    @Test
    fun threeThatFailAreAFailure() {
        queue("m1", parts = 3)
        pass()
        deliver { _, _ -> "RADIO_OFF" }
        pass()
        assertEquals(listOf(Triple("m1", "failed", "RADIO_OFF")), reports)
    }

    @Test
    fun theSameReportIsSentAgainUntilThe204() {
        queue("m1")
        pass()
        deliver()
        // A lost answer, then an answer that is not the 204.
        answers.add(MockResponse.Builder().code(502).build())
        answers.add(MockResponse.Builder().code(200).body("{}").build())
        rig.heard.clear()
        assertEquals(TimeUnit.MINUTES.toMillis(1), pass())
        gone(1)
        pass()
        gone(1)
        assertNull(pass())
        pass()
        val asked = rig.heard.filter { it.path.endsWith("/report") }
        assertEquals(3, asked.size)
        assertEquals(1, asked.map { it.path to it.body }.toSet().size)
        assertEquals(listOf(Triple("m1", "sent", null)), reports)
    }

    @Test
    fun a503IsGivenAgainAfterItsRetryAfterAndNotBefore() {
        queue("m1")
        pass()
        deliver()
        answers.add(rig.problem(503, retryAfter = 30))
        assertEquals(30_000L, pass())
        rig.heard.clear()
        rig.now += 29_000
        assertEquals(1000L, pass())
        assertEquals(0, rig.heard.count { it.path.endsWith("/report") })
        rig.now += 1000
        assertNull(pass())
        assertEquals(1, reports.size)
    }

    @Test
    fun aPhoneTheServerForgotRegistersAgain() {
        queue("m1")
        claims.add(rig.problem(409, "no_device"))
        rig.heard.clear()
        pass()
        assertEquals(listOf("claims", "device", "claims"), rig.heard.take(3).map { it.path.substringAfterLast('/') })
        assertEquals(1, rig.sms.given.size)
        deliver()
        answers.add(rig.problem(409, "no_device"))
        rig.heard.clear()
        pass()
        assertEquals(listOf("report", "device", "report"), rig.heard.take(3).map { it.path.substringAfterLast('/') })
        assertEquals(1, reports.size)
    }

    @Test
    fun aReportTheServerWillNeverTakeIsNotRepeated() {
        queue("m1")
        pass()
        deliver()
        answers.add(rig.problem(404))
        assertNull(pass())
        rig.heard.clear()
        pass()
        assertEquals(0, rig.heard.count { it.path.endsWith("/report") })
    }

    // ───────────── claimed and not given ─────────────

    /** Dies once the row of `claimed` is on the disk. */
    private fun claimedAndDead() {
        queue("m1")
        crash.at = 2
        assertTrue(runCatching { pass() }.exceptionOrNull() is Died)
        crash.revive()
        assertEquals(State.CLAIMED, state("m1"))
    }

    @Test
    fun aClaimedMessageIsSentAfterARestartWhileItsLeaseHolds() {
        claimedAndDead()
        gone(2)
        pass()
        assertEquals(1, rig.sms.given.size)
    }

    @Test
    fun aClaimedMessageWhoseLeaseEndedDidNotLeave() {
        claimedAndDead()
        gone(3)
        pass()
        assertEquals(emptyList<Given>(), rig.sms.given)
        assertEquals(listOf(Triple("m1", "failed", "NOT_SENT_IN_TIME")), reports)
    }

    @Test
    fun aClockSetBackDoesNotStretchTheLease() {
        claimedAndDead()
        rig.up += TimeUnit.MINUTES.toMillis(5)
        rig.now += 1000
        pass()
        assertEquals(emptyList<Given>(), rig.sms.given)
    }

    @Test
    fun switchedOffAfterTheClaimNothingLeaves() {
        claimedAndDead()
        runBlocking { rig.capture().switchSends(key, false) }
        pass()
        assertEquals(emptyList<Given>(), rig.sms.given)
        assertEquals(listOf(Triple("m1", "failed", "SENDING_OFF")), reports)
    }

    @Test
    fun thePermissionTakenBackIsSaidAndNothingIsAskedFor() {
        shadowOf(rig.context).denyPermissions(Manifest.permission.SEND_SMS)
        queue("m1")
        rig.heard.clear()
        pass()
        assertEquals(listOf("PUT"), rig.heard.map { it.method })
        assertEquals("false", rig.heard.single().body.text("sends"))
        assertEquals(1, queued.size)
    }

    @Test
    fun aNewSignInSendsNothingClaimedBeforeAndForgetsTheNumbers() {
        claimedAndDead()
        rig.sessions.put(rig.app.copy(token = "cha_other.sig")) // gitleaks:allow
        pass()
        assertEquals(emptyList<Given>(), rig.sms.given)
        assertEquals(emptyList<Any>(), reports)
        val row = Sender(rig.context).state().rows.single()
        assertEquals("", row.to + row.text)
    }

    @Test
    fun neitherAShortCodeNorACodeThatDialsIsSent() {
        rig.other = { request, body ->
            if (request.url.encodedPath.endsWith("/claims") && queued.isNotEmpty()) {
                queued.clear()
                val items = listOf("36789", "*123#").mapIndexed { i, to ->
                    """{"id":"b$i","to":"$to","text":"a","lease_until":"2027-01-15T08:03:00Z"}"""
                }
                MockResponse.Builder().body("""{"items":[${items.joinToString(",")}]}""").build()
            } else {
                serve(request, body)
            }
        }
        queue("m1")
        pass()
        assertEquals(emptyList<Given>(), rig.sms.given)
        assertEquals(listOf("BAD_NUMBER", "BAD_NUMBER"), reports.map { it.third })
    }

    @Test
    fun aSystemThatRefusesAtOnceIsAFailureAndOneNobodyUnderstandsIsNot() {
        queue("m1")
        rig.sms.fails = SecurityException()
        pass()
        assertEquals(listOf(Triple("m1", "failed", "PERMISSION")), reports)
        reports.clear()
        queue("m2")
        rig.sms.fails = IllegalStateException()
        pass()
        rig.sms.fails = null
        pass()
        assertEquals(State.SENDING, state("m2"))
        assertEquals(emptyList<Any>(), reports)
        assertEquals(emptyList<Given>(), rig.sms.given)
    }

    // ───────────── the limit, the SIM ─────────────

    private fun parts() = rig.sms.given.sumOf { it.parts.size }

    @Test
    fun thirtyPartsInThirtyMinutesAtMost() {
        (1..40).forEach { queue("m$it") }
        pass()
        assertTrue("${parts()}", parts() in 20..Sender.LIMIT)
        val first = parts()
        gone(29)
        pass()
        assertEquals(first, parts())
        gone(2)
        pass()
        assertEquals(40, parts())
    }

    @Test
    fun whatDoesNotFitInTheLimitWaitsThenIsAFailureAndTheRestStaysWithTheServer() {
        (1..7).forEach { queue("m$it", parts = 8) }
        pass()
        assertEquals(24, parts())
        assertEquals(2, queued.size)
        deliver()
        gone(3)
        pass()
        assertEquals(24, parts())
        assertEquals(listOf("NOT_SENT_IN_TIME", "NOT_SENT_IN_TIME"), reports.filter { it.second == "failed" }.map { it.third })
    }

    @Test
    fun aTextTooLongForTheLimitIsNotSent() {
        queue("m1", parts = 31)
        pass()
        assertEquals(listOf(Triple("m1", "failed", "TOO_LONG")), reports)
    }

    @Test
    fun withTwoSimsTheOneThePersonChoseSendsAndNoOther() {
        rig.sms.slots = 2
        rig.sms.held = listOf(Sim(1, "One"), Sim(2, "Two"))
        rig.sms.default = null
        queue("m1")
        pass()
        // The phone asks each time: nothing is claimed until the person chose.
        assertEquals(1, queued.size)
        Sender(rig.context).choose(2)
        pass()
        assertEquals(2, rig.sms.given.single().sim)
        rig.sms.held = listOf(Sim(1, "One"))
        queue("m2")
        pass()
        assertEquals(1, rig.sms.given.size)
        assertEquals(1, queued.size)
    }

    @Test
    fun aPhoneWithoutASimSaysItSendsNothing() {
        rig.sms.offered = false
        queue("m1")
        rig.heard.clear()
        pass()
        assertEquals("false", rig.heard.single().body.text("sends"))
        assertEquals(1, queued.size)
    }

    // ───────────── when it runs ─────────────

    private fun works(name: String) = WorkManager.getInstance(rig.context).getWorkInfosForUniqueWork(name).get()
        .filter { it.state != WorkInfo.State.CANCELLED }

    @Test
    fun aLookEveryQuarterOfAnHourWhileSomethingCanBeSentOrTold() {
        assertEquals(TimeUnit.MINUTES.toMillis(15), works(SendingWork.CHECK).single().periodicityInfo!!.repeatIntervalMillis)
        runBlocking { rig.capture().switchSends(key, false) }
        assertEquals(emptyList<WorkInfo>(), works(SendingWork.CHECK).filter { !it.state.isFinished })
    }

    @Test
    fun aPushOfTheOutboxStartsAPass() {
        val before = works(SendingWork.NOW).size
        val service = Robolectric.buildService(AppPushService::class.java).create().get()
        val notice = """{"v":1,"kind":"phone_outbox","title":"t","line":"l","ref":{"kind":"phone_outbox","id":"i"},"url":"/a/acme/north/s"}"""
        service.onMessage(PushMessage(notice.toByteArray(), true), key)
        shadowOf(Looper.getMainLooper()).idle()
        assertEquals(before + 1, works(SendingWork.NOW).size)
    }

    @Test
    fun theSystemsOwnIntentsSayWhatLeft() {
        SendingGraph.sms = ::AndroidSms
        val telephony = shadowOf(rig.context.getSystemService(android.telephony.TelephonyManager::class.java))
        shadowOf(rig.context.packageManager).setSystemFeature(android.content.pm.PackageManager.FEATURE_TELEPHONY, true)
        telephony.setSimState(0, android.telephony.TelephonyManager.SIM_STATE_READY)
        org.robolectric.shadows.ShadowSubscriptionManager.setDefaultSmsSubscriptionId(1)
        queued.add("m1" to "mot ".repeat(60))
        pass()
        @Suppress("DEPRECATION")
        val manager = SmsManager.getSmsManagerForSubscriptionId(1)
        val given = shadowOf(manager).lastSentMultipartTextMessageParams
        assertEquals(number("m1"), given.destinationAddress)
        assertTrue(given.parts.size > 1)
        given.sentIntents.forEach { it.send(Activity.RESULT_OK) }
        shadowOf(Looper.getMainLooper()).idle()
        assertEquals(State.SENT, state("m1"))
    }

    @Test
    fun onlyThisApplicationSaysWhatLeft() {
        val info = rig.context.packageManager.getReceiverInfo(
            android.content.ComponentName(rig.context, SmsResultReceiver::class.java), 0,
        )
        assertEquals(false, info.exported)
        val wake = Intent(MainActivity.ACTION_OUTBOX_NOW).setPackage(rig.context.packageName)
        val found = rig.context.packageManager.queryBroadcastReceivers(wake, 0).single().activityInfo
        assertEquals(OutboxReceiver::class.java.name to false, found.name to found.exported)
    }
}
