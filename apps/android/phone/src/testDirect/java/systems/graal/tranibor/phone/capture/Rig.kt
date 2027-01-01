package systems.graal.tranibor.phone.capture

import android.Manifest
import android.app.Application
import android.content.ContentProvider
import android.content.ContentValues
import android.database.Cursor
import android.database.MatrixCursor
import android.database.sqlite.SQLiteDatabase
import android.net.Uri
import android.provider.CallLog
import android.provider.ContactsContract
import android.telephony.TelephonyManager
import androidx.work.testing.SynchronousExecutor
import androidx.work.testing.WorkManagerTestInitHelper
import androidx.work.Configuration
import androidx.work.ListenableWorker
import androidx.work.Worker
import androidx.work.WorkerFactory
import androidx.work.WorkerParameters
import systems.graal.tranibor.phone.sending.FakeSms
import systems.graal.tranibor.phone.sending.FileBlobs
import systems.graal.tranibor.phone.sending.SendingGraph
import systems.graal.tranibor.phone.sending.SendingWork
import java.util.concurrent.CopyOnWriteArrayList
import mockwebserver3.Dispatcher
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.RecordedRequest
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.robolectric.Robolectric
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import systems.graal.tranibor.auth.AesGcmBox
import systems.graal.tranibor.net.ApiJson
import systems.graal.tranibor.phone.AppSession
import systems.graal.tranibor.phone.AppSessions
import systems.graal.tranibor.phone.memorySessions
import systems.graal.tranibor.phone.session

/** The call log of a test phone: the provider the system has, over a table in memory. */
class FakeCallLog : ContentProvider() {
    private lateinit var db: SQLiteDatabase

    override fun onCreate(): Boolean {
        db = SQLiteDatabase.create(null)
        db.execSQL("CREATE TABLE calls (_id INTEGER PRIMARY KEY AUTOINCREMENT, number TEXT, date INTEGER, type INTEGER, presentation INTEGER)")
        return true
    }

    fun add(number: String, at: Long, type: Int = CallLog.Calls.MISSED_TYPE, presentation: Int = CallLog.Calls.PRESENTATION_ALLOWED) {
        db.insert("calls", null, ContentValues().apply {
            put("number", number)
            put("date", at)
            put("type", type)
            put("presentation", presentation)
        })
    }

    override fun query(uri: Uri, projection: Array<String>?, selection: String?, args: Array<String>?, order: String?): Cursor =
        db.query("calls", projection, selection, args, null, null, order)

    override fun getType(uri: Uri): String? = null
    override fun insert(uri: Uri, values: ContentValues?): Uri? = null
    override fun delete(uri: Uri, selection: String?, args: Array<String>?) = 0
    override fun update(uri: Uri, values: ContentValues?, selection: String?, args: Array<String>?) = 0
}

/** The contacts: one person, whatever the number asked. */
class FakeContacts : ContentProvider() {
    override fun onCreate() = true
    override fun query(uri: Uri, projection: Array<String>?, selection: String?, args: Array<String>?, order: String?): Cursor =
        MatrixCursor(arrayOf(ContactsContract.PhoneLookup.DISPLAY_NAME)).apply { addRow(arrayOf("Jeanne Martin")) }
    override fun getType(uri: Uri): String? = null
    override fun insert(uri: Uri, values: ContentValues?): Uri? = null
    override fun delete(uri: Uri, selection: String?, args: Array<String>?) = 0
    override fun update(uri: Uri, values: ContentValues?, selection: String?, args: Array<String>?) = 0
}

/** The pass of the sending is enqueued and runs when the test says so, never beside it. */
object NoPassOnItsOwn : WorkerFactory() {
    class Idle(context: android.content.Context, parameters: WorkerParameters) : Worker(context, parameters) {
        override fun doWork(): Result = Result.success()
    }

    override fun createWorker(context: android.content.Context, name: String, parameters: WorkerParameters): ListenableWorker? =
        if (name == SendingWork.PassWorker::class.java.name) Idle(context, parameters) else null
}

data class Asked(val method: String, val path: String, val body: JsonObject)

/** A phone with a signed-in app, and the instance that answers it. */
class Rig(permissions: Boolean = true) {
    val context: Application = RuntimeEnvironment.getApplication()
    val server = MockWebServer()
    val heard = CopyOnWriteArrayList<Asked>()
    var now = 1_800_000_000_000L

    /** What the app declares. */
    var asks = listOf("messages", "missed_calls", "sends")

    /** Answers the events instead of the usual receipts, once each. */
    val refusals = ArrayDeque<MockResponse>()
    var receipts: (List<String>) -> List<String> = { it }

    /** The events the instance cannot read: any batch that holds one is a 422. */
    var refuses: (JsonObject) -> Boolean = { false }
    /** Answers a request in the stead of this instance, when it does not give null. */
    var other: (RecordedRequest, JsonObject) -> MockResponse? = { _, _ -> null }
    val sms = FakeSms()

    /** Since the phone started. */
    var up = 1_000_000L
    val sessions: AppSessions
    val app: AppSession

    init {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val body = ApiJson.parseToJsonElement(request.body?.utf8().orEmpty().ifEmpty { "{}" }).jsonObject
                heard.add(Asked(request.method, request.url.encodedPath, body))
                other(request, body)?.let { return it }
                return when {
                    request.method == "PUT" -> device(body)
                    request.url.encodedPath.endsWith("/claims") -> MockResponse.Builder().body("""{"items":[]}""").build()
                    else -> events(body)
                }
            }
        }
        server.start()
        app = session(origin = server.url("").toString().trimEnd('/'))
        sessions = memorySessions(app)
        CaptureGraph.box = { AesGcmBox.inMemory() }
        CaptureGraph.now = { now }
        SendingGraph.sms = { sms }
        SendingGraph.blobs = ::FileBlobs
        SendingGraph.elapsed = { up }
        shadowOf(context.getSystemService(TelephonyManager::class.java)).setSimCountryIso("fr")
        if (permissions) grant(Manifest.permission.RECEIVE_SMS, Manifest.permission.READ_CALL_LOG)
        WorkManagerTestInitHelper.initializeTestWorkManager(
            context,
            Configuration.Builder().setExecutor(SynchronousExecutor()).setWorkerFactory(NoPassOnItsOwn).build(),
        )
    }

    fun grant(vararg permissions: String) = shadowOf(context).grantPermissions(*permissions)

    fun callLog(): FakeCallLog = Robolectric.buildContentProvider(FakeCallLog::class.java).create(CallLog.AUTHORITY).get()

    fun contacts() {
        Robolectric.buildContentProvider(FakeContacts::class.java).create(ContactsContract.AUTHORITY)
    }

    private fun device(body: JsonObject): MockResponse {
        fun on(name: String, ask: String) = body[name]!!.jsonPrimitive.content == "true" && ask in asks
        val list = asks.joinToString(",") { "\"$it\"" }
        return MockResponse.Builder().body(
            """{"id":"d1","name":"Pixel","messages":${on("messages", "messages")},""" +
                """"missed_calls":${on("missed_calls", "missed_calls")},"sends":${on("sends", "sends")},"asked":[$list]}""",
        ).build()
    }

    private fun events(body: JsonObject): MockResponse {
        refusals.removeFirstOrNull()?.let { return it }
        if (body["events"]!!.jsonArray.any { refuses(it.jsonObject) }) return problem(422)
        val ids = body["events"]!!.jsonArray.map { it.jsonObject["id"]!!.jsonPrimitive.content }
        val items = receipts(ids).joinToString(",") { """{"id":"$it","outcome":"opened"}""" }
        return MockResponse.Builder().body("""{"items":[$items]}""").build()
    }

    fun problem(status: Int, code: String = "x", retryAfter: Int? = null) =
        MockResponse.Builder().code(status).body("""{"title":"No","code":"$code"}""")
            .apply { if (retryAfter != null) addHeader("Retry-After", retryAfter.toString()) }.build()

    /** The batches of events the instance received. */
    fun batches(): List<List<JsonObject>> =
        heard.filter { it.method == "POST" }.map { asked -> asked.body["events"]!!.jsonArray.map { it.jsonObject } }

    fun capture() = Capture(context)
}

fun JsonObject.text(name: String) = this[name]?.jsonPrimitive?.content
