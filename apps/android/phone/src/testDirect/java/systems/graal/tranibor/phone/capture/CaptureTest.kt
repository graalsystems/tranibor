package systems.graal.tranibor.phone.capture

import android.Manifest
import android.content.ComponentName
import android.content.Intent
import android.content.pm.PackageManager
import android.provider.CallLog
import android.provider.Telephony
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.testing.TestListenableWorkerBuilder
import androidx.work.workDataOf
import java.io.ByteArrayOutputStream
import kotlinx.coroutines.runBlocking
import mockwebserver3.MockResponse
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class CaptureTest {
    private val rig = Rig()
    private val key get() = rig.app.key

    @After
    fun stop() = rig.server.close()

    private fun on(kind: Kind = Kind.MESSAGE) = runBlocking { assertTrue(rig.capture().switchOn(key, kind)) }
    private fun upload() = runBlocking { rig.capture().upload() }
    private fun message(from: String = "06 12 34 56 78", text: String = "Bonjour, une fuite chez moi") =
        rig.capture().received(from, text)
    private fun queue() = rig.capture().state().queue

    // ───────────── consent ─────────────

    @Test
    fun nothingLeavesBeforeThePersonSaidYes() {
        rig.callLog().add("+33612345678", rig.now)
        message()
        rig.capture().readCalls()
        assertTrue(upload())
        assertEquals(emptyList<Queued>(), queue())
        assertEquals(emptyList<Asked>(), rig.heard.toList())
        // The screen still shows what the rule would do.
        assertEquals(2, rig.capture().preview().size)
    }

    @Test
    fun theYesIsOfOneKindAndIsToldFirst() {
        on(Kind.MESSAGE)
        val said = rig.heard.single()
        assertEquals("PUT /api/v1/me/apps/acme/north/device", "${said.method} ${said.path}")
        assertEquals(listOf("true", "false", "false"), listOf("messages", "missed_calls", "sends").map { said.body.text(it) })
        rig.callLog().add("+33612345678", rig.now)
        rig.capture().readCalls()
        message()
        assertEquals(listOf(Kind.MESSAGE), queue().map { it.kind })
        assertEquals("+33612345678", queue().single().number)
    }

    @Test
    fun aKindTheAppDoesNotAskForStaysOff() {
        rig.asks = listOf("missed_calls")
        assertFalse(runBlocking { rig.capture().switchOn(key, Kind.MESSAGE) })
        message()
        assertEquals(emptyList<Queued>(), queue())
    }

    @Test
    fun aYesThatCannotBeToldIsNoYes() {
        rig.server.close()
        assertTrue(runCatching { on() }.isFailure)
        message()
        assertEquals(emptyList<Queued>(), queue())
    }

    @Test
    fun withdrawnItIsEmptiedAtOnceWithNoNetworkAndToldLater() {
        on(Kind.MESSAGE)
        on(Kind.MISSED_CALL)
        message()
        rig.capture().switchOff(key, Kind.MESSAGE)
        assertEquals(emptyList<Queued>(), queue())
        assertTrue(rig.capture().state().consents.getValue(key).unsaid)
        rig.heard.clear()
        assertTrue(upload())
        assertEquals("false", rig.heard.single().body.text("messages"))
        assertFalse(rig.capture().state().consents.getValue(key).unsaid)
        rig.capture().switchOff(key, Kind.MISSED_CALL)
        upload()
        assertEquals(emptyMap<String, Consent>(), rig.capture().state().consents)
    }

    @Test
    fun theSwitchOfTheSendingIsKeptBesideTheTwoOthers() {
        rig.grant(Manifest.permission.SEND_SMS)
        assertTrue(runBlocking { rig.capture().switchSends(key, true) })
        on()
        assertEquals(listOf("true", "true"), listOf("messages", "sends").map { rig.heard.last().body.text(it) })
        runBlocking { rig.capture().switchSends(key, false) }
        upload()
        assertEquals(listOf("true", "false"), listOf("messages", "sends").map { rig.heard.last().body.text(it) })
        rig.asks = listOf("messages")
        assertFalse(runBlocking { rig.capture().switchSends(key, true) })
    }

    @Test
    fun aNewSignInStartsWithEverythingOff() {
        on()
        message()
        rig.sessions.put(rig.app.copy(token = "cha_other.sig")) // gitleaks:allow
        rig.heard.clear()
        assertTrue(upload())
        assertEquals(emptyList<Asked>(), rig.heard.toList())
        assertEquals(emptyList<Queued>(), queue())
        assertEquals(emptyMap<String, Consent>(), rig.capture().state().consents)
    }

    @Test
    fun aPermissionTakenBackIsAWithdrawal() {
        on()
        message()
        shadowOf(rig.context).denyPermissions(Manifest.permission.RECEIVE_SMS)
        assertNull(rig.capture().settle().consents[key]?.messages)
        assertEquals(emptyList<Queued>(), queue())
    }

    // ───────────── the filter at work ─────────────

    @Test
    fun whatStaysIsCountedAndNotDescribed() {
        on()
        assertTrue(rig.capture().never("06 99 88 77 66"))
        message("BNPPARIBAS", "Votre solde")
        message("+33612345678", "Your code is 482913")
        message("+33699887766", "a ce soir")
        val state = rig.capture().state()
        assertEquals(emptyList<Queued>(), state.queue)
        assertEquals(3, state.kept)
        // The screen says which and why; the text of a code is not even kept.
        assertNull(state.seen.single { it.code }.text)
        val file = String(CaptureStore.file(rig.context).readBytes(), Charsets.ISO_8859_1)
        for (clear in listOf("482913", "33699887766", "BNPPARIBAS", "a ce soir")) assertFalse(clear, clear in file)
    }

    @Test
    fun aNumberAddedToTheListEmptiesWhatWaitedFromIt() {
        on()
        message()
        message("+33611111111")
        assertTrue(rig.capture().never("0612345678"))
        assertEquals(listOf("+33611111111"), queue().map { it.number })
        assertFalse(rig.capture().never("maman"))
    }

    // ───────────── the queue ─────────────

    @Test
    fun theQueueSurvivesARestartAndSendsEachEventOnce() {
        on()
        message(text = "un")
        rig.now += 1000
        message(text = "deux")
        val ids = queue().map { it.id }
        // A new process: nothing but the file.
        assertTrue(runBlocking { Capture(rig.context).upload() })
        assertTrue(runBlocking { Capture(rig.context).upload() })
        val sent = rig.batches().single()
        assertEquals(ids, sent.map { it.text("id") })
        assertEquals(listOf("un", "deux"), sent.map { it.text("text") })
        assertEquals("message", sent[0].text("kind"))
        assertNull(sent[0]["name"])
        assertEquals("2027-01-15T08:00:00Z", sent[0].text("at"))
    }

    @Test
    fun aLostAnswerIsSentAgainWithTheSameId() {
        on()
        message()
        rig.refusals.add(MockResponse.Builder().code(502).build())
        assertFalse(upload())
        assertTrue(upload())
        val (first, again) = rig.batches()
        assertEquals(first, again)
        assertEquals(emptyList<Queued>(), queue())
    }

    @Test
    fun theyLeaveFiftyAtATimeOldestFirst() {
        on()
        repeat(120) {
            rig.now += 1
            message(text = "n$it")
        }
        assertTrue(upload())
        assertEquals(listOf(50, 50, 20), rig.batches().map { it.size })
        assertEquals((0 until 120).map { "n$it" }, rig.batches().flatten().map { it.text("text") })
    }

    @Test
    fun a409AndA429KeepTheBatch() {
        on()
        message()
        for (status in listOf(409, 429)) {
            rig.refusals.add(rig.problem(status, "app_suspended"))
            assertFalse(upload())
            assertEquals(1, queue().size)
        }
    }

    @Test
    fun aBatchRefusedWith422IsSentOneByOneAndOnlyTheRefusedEventIsDropped() {
        on()
        for (text in listOf("un", "deux", "trois")) {
            rig.now += 1
            message(text = text)
        }
        rig.refusals.add(rig.problem(422))
        rig.refuses = { it.text("text") == "deux" }
        assertTrue(upload())
        assertEquals(listOf(3, 1, 1, 1), rig.batches().map { it.size })
        assertEquals(emptyList<Queued>(), queue())
        assertEquals(1, rig.capture().state().refused)
    }

    @Test
    fun aRetryAfterOf429IsObeyed() {
        on()
        message()
        rig.refusals.add(rig.problem(429, retryAfter = 600))
        assertFalse(upload())
        rig.heard.clear()
        rig.now += 599_000
        assertFalse(upload())
        assertEquals(emptyList<Asked>(), rig.heard.toList())
        rig.now += 1000
        assertTrue(upload())
        assertEquals(emptyList<Queued>(), queue())
    }

    @Test
    fun aPhoneTheServerForgotRegistersAgainAndSends() {
        on()
        message()
        rig.heard.clear()
        rig.refusals.add(rig.problem(409, "no_device"))
        assertTrue(upload())
        assertEquals(listOf("POST", "PUT", "POST"), rig.heard.map { it.method })
        assertEquals(emptyList<Queued>(), queue())
    }

    @Test
    fun anEndedSessionKeepsNothingToSend() {
        on()
        message()
        rig.refusals.add(rig.problem(401))
        assertTrue(upload())
        assertEquals(emptyList<Queued>(), queue())
        assertEquals(emptyMap<String, Consent>(), rig.capture().state().consents)
    }

    @Test
    fun whatWasNotAnsweredForIsKept() {
        on()
        message(text = "un")
        rig.now += 1
        message(text = "deux")
        rig.receipts = { it.take(1) }
        assertFalse(upload())
        assertEquals(listOf("deux"), queue().map { it.text })
    }

    @Test
    fun afterSevenDaysAnEventIsDroppedAndCounted() {
        on()
        message()
        rig.now += Capture.KEPT_MS - 1
        assertEquals(1, rig.capture().settle().queue.size)
        rig.now += 1
        rig.heard.clear()
        assertTrue(upload())
        assertEquals(1, rig.capture().state().dropped)
        assertEquals(emptyList<Asked>(), rig.heard.toList())
    }

    // ───────────── text messages ─────────────

    /** An SMS-DELIVER PDU (3GPP TS 23.040) in UCS-2, from an international number. */
    private fun pdu(digits: String, text: String): ByteArray = ByteArrayOutputStream().apply {
        write(0) // the service centre
        write(0x04) // SMS-DELIVER, no more messages
        write(digits.length)
        write(0x91) // international
        digits.padEnd(digits.length + digits.length % 2, 'F').chunked(2).forEach { write("${it[1]}${it[0]}".toInt(16)) }
        write(0)
        write(0x08) // UCS-2
        write(byteArrayOf(0x62, 0x10, 0x10, 0x10, 0x00, 0x00, 0x00))
        val body = text.toByteArray(Charsets.UTF_16BE)
        write(body.size)
        write(body)
    }.toByteArray()

    @Test
    fun thePartsOfATextAreJoined() {
        on()
        val intent = Intent(Telephony.Sms.Intents.SMS_RECEIVED_ACTION)
            .putExtra("pdus", arrayOf<Any>(pdu("33612345678", "Bonjour, "), pdu("33612345678", "à demain.")))
            .putExtra("format", "3gpp")
        SmsReceiver().onReceive(rig.context, intent)
        assertEquals(listOf("+33612345678" to "Bonjour, à demain."), queue().map { it.number to it.text })
    }

    @Test
    fun onlyTheSystemReachesTheReceiverOfMessages() {
        val info = rig.context.packageManager.getReceiverInfo(ComponentName(rig.context, SmsReceiver::class.java), 0)
        assertEquals(Manifest.permission.BROADCAST_SMS, info.permission)
    }

    @Test
    fun theDirectBuildAsksForWhatItReads() {
        val asked = rig.context.packageManager
            .getPackageInfo(rig.context.packageName, PackageManager.GET_PERMISSIONS).requestedPermissions!!.toList()
        for (name in listOf("RECEIVE_SMS", "READ_CALL_LOG", "READ_CONTACTS", "RECEIVE_BOOT_COMPLETED", "SEND_SMS")) {
            assertTrue(name, "android.permission.$name" in asked)
        }
        assertFalse("android.permission.READ_SMS" in asked)
    }

    // ───────────── missed calls ─────────────

    @Test
    fun aMissedCallAfterTheYesIsReadOnce() {
        val log = rig.callLog()
        log.add("+33600000001", rig.now - 60_000) // history
        on(Kind.MISSED_CALL)
        rig.now += 60_000
        log.add("06 00 00 00 02", rig.now)
        log.add("+33600000003", rig.now, type = CallLog.Calls.INCOMING_TYPE)
        log.add("+33600000004", rig.now, presentation = CallLog.Calls.PRESENTATION_RESTRICTED)
        log.add("", rig.now)
        rig.capture().readCalls()
        rig.capture().readCalls()
        assertEquals(listOf("+33600000002"), queue().map { it.number })
        assertNull(queue().single().name)
        assertTrue(upload())
        rig.capture().readCalls()
        assertEquals(emptyList<Queued>(), queue())
        assertEquals("missed_call", rig.batches().single().single().text("kind"))
    }

    @Test
    fun aNameLeavesOnlyWithTheContactsPermission() {
        rig.contacts()
        on()
        message()
        rig.grant(Manifest.permission.READ_CONTACTS)
        rig.now += 1
        message()
        assertEquals(listOf(null, "Jeanne Martin"), queue().map { it.name })
    }

    // ───────────── the work ─────────────

    private fun works(name: String) = WorkManager.getInstance(rig.context).getWorkInfosForUniqueWork(name).get()
        .filter { it.state != WorkInfo.State.CANCELLED }

    @Test
    fun theCallLogIsWatchedByItsAddressAndTheWatchMadeAgain() {
        on(Kind.MISSED_CALL)
        val watch = works(CaptureWork.WATCH).single()
        assertEquals(listOf(CallLog.Calls.CONTENT_URI), watch.constraints.contentUriTriggers.map { it.uri })
        assertEquals(1, works(CaptureWork.CHECK).size)
        rig.now += 1000
        val run = TestListenableWorkerBuilder<CaptureWork.LookWorker>(rig.context)
            .setInputData(workDataOf("rearm" to true)).build()
        runBlocking { run.doWork() }
        assertEquals(2, works(CaptureWork.WATCH).size)
        assertEquals(rig.now, rig.capture().state().checkedAt)
        rig.capture().switchOff(key, Kind.MISSED_CALL)
        assertEquals(emptyList<WorkInfo>(), works(CaptureWork.WATCH).filter { !it.state.isFinished })
        assertEquals(emptyList<WorkInfo>(), works(CaptureWork.CHECK).filter { !it.state.isFinished })
    }

    @Test
    fun whatWaitsIsSentOnceThereIsANetwork() {
        on()
        message()
        val send = works(CaptureWork.SEND).last()
        assertEquals(androidx.work.NetworkType.CONNECTED, send.constraints.requiredNetworkType)
    }

    @Test
    fun aRestartSetsTheWorkAgain() {
        on(Kind.MISSED_CALL)
        WorkManager.getInstance(rig.context).cancelAllWork()
        BootReceiver().onReceive(rig.context, Intent(Intent.ACTION_BOOT_COMPLETED))
        assertEquals(1, works(CaptureWork.WATCH).size)
        assertEquals(1, works(CaptureWork.CHECK).size)
    }
}
