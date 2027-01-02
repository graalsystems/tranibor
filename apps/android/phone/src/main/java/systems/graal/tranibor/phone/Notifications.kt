package systems.graal.tranibor.phone

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequest
import androidx.work.PeriodicWorkRequest
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import org.unifiedpush.android.connector.FailedReason
import org.unifiedpush.android.connector.PushService
import org.unifiedpush.android.connector.UnifiedPush
import org.unifiedpush.android.connector.data.PushEndpoint
import org.unifiedpush.android.connector.data.PushMessage
import systems.graal.tranibor.net.ApiException
import systems.graal.tranibor.net.ApiJson

/** What waits for the person, screen by screen, as `MyApp` says it. */
object Waiting {
    /** How many more things wait than at the last look; nothing at the first one. */
    fun more(before: Map<String, Int>?, now: Map<String, Int>): Int =
        if (before == null) 0 else now.entries.sumOf { (it.value - (before[it.key] ?: 0)).coerceAtLeast(0) }
}

/** A pushed notice, the payload the web's worker reads (`apps/web/public/app-sw.js`). */
data class Notice(val title: String, val line: String, val url: String, val tag: String) {
    companion object {
        fun read(content: ByteArray): Notice {
            val root = runCatching { ApiJson.parseToJsonElement(content.decodeToString()).jsonObject }.getOrNull()
            fun text(of: JsonObject?, name: String) = (of?.get(name) as? JsonPrimitive)?.contentOrNull.orEmpty()
            val ref = root?.get("ref") as? JsonObject
            return Notice(
                text(root, "title"), text(root, "line"), text(root, "url"),
                text(ref, "kind").ifEmpty { "app" } + ":" + text(ref, "id"),
            )
        }

        /** The page a notice opens: [url] when it is a page of this very app, else the app's first. */
        fun pathFor(session: AppSession, url: String): String {
            val home = "/a/${session.org}/${session.app}"
            val full = if (url.startsWith("/") && !url.startsWith("//")) session.origin + url else url
            val read = AppAddress.parse(full)
            return read?.path?.takeIf {
                read.origin == session.origin && (it == home || it.startsWith("$home/"))
            } ?: home
        }
    }
}

/**
 * Telling the person that something waits, without Google's service (ADR 0394): a look every
 * [EVERY_MINUTES] minutes, and UnifiedPush where a distributor application is installed, with the same web
 * push subscription a browser registers.
 */
object PhoneNotifications {
    const val EVERY_MINUTES = 15
    const val ACTION_OPEN = "systems.graal.tranibor.phone.OPEN"
    const val EXTRA_KEY = "key"
    const val EXTRA_PATH = "path"
    private const val CHANNEL = "waiting"
    private const val WORK = "check"

    private fun prefs(context: Context): SharedPreferences =
        context.getSharedPreferences("tranibor.notify", Context.MODE_PRIVATE)

    private fun allowed(context: Context): Boolean {
        val granted = Build.VERSION.SDK_INT < 33 ||
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
        return granted && NotificationManagerCompat.from(context).areNotificationsEnabled()
    }

    /** `granted` once the person turned them on and the system lets them through; `ask` before. */
    fun permission(context: Context): String {
        val wanted = prefs(context).getBoolean("wanted", false)
        return when {
            wanted && allowed(context) -> "granted"
            wanted -> "denied"
            else -> "ask"
        }
    }

    fun want(context: Context) {
        prefs(context).edit().putBoolean("wanted", true).apply()
        schedule(context)
    }

    private fun pushed(context: Context, key: String): Boolean =
        prefs(context).contains("push:$key") && distributor(context) != null

    private fun distributor(context: Context): String? =
        runCatching { UnifiedPush.getAckDistributor(context) }.getOrNull()

    fun state(context: Context): JsonObject = buildJsonObject {
        put("permission", permission(context))
        put("push", prefs(context).all.keys.any { it.startsWith("push:") } && distributor(context) != null)
        put("every_minutes", EVERY_MINUTES)
    }

    private val connected = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

    fun schedule(context: Context) {
        if (!prefs(context).getBoolean("wanted", false)) return
        val work = WorkManager.getInstance(context)
        val request = PeriodicWorkRequest.Builder(CheckWorker::class.java, EVERY_MINUTES.toLong(), TimeUnit.MINUTES)
            .setConstraints(connected).build()
        work.enqueueUniquePeriodicWork(WORK, ExistingPeriodicWorkPolicy.KEEP, request)
        work.enqueueUniqueWork(
            "$WORK-now", ExistingWorkPolicy.REPLACE,
            OneTimeWorkRequest.Builder(CheckWorker::class.java).setConstraints(connected).build(),
        )
    }

    /** One look at one app: what waits, and the push subscription where there is a distributor. */
    suspend fun check(context: Context, session: AppSession, api: AppApi = AppApi(session.origin, { session.token })) {
        val me = try {
            api.me(session.org, session.app)
        } catch (e: ApiException) {
            // The session ended: nothing more is asked for it until the person signs in again.
            if (e.status == 401) forget(context, session.key)
            return
        }
        val now = me.screens.associate { it.id to it.waiting }
        val before = prefs(context).getString("waiting:${session.key}", null)?.let { saved ->
            runCatching {
                ApiJson.parseToJsonElement(saved).jsonObject.mapValues { (_, v) -> (v as JsonPrimitive).intOrNull ?: 0 }
            }.getOrNull()
        }
        prefs(context).edit()
            .putString("waiting:${session.key}", JsonObject(now.mapValues { JsonPrimitive(it.value) }).toString())
            .apply()
        if (distributor(context) != null) {
            api.pushState(session.org, session.app).publicKey?.let { key ->
                runCatching { UnifiedPush.register(context, instance = session.key, vapid = key) }
            }
        }
        // Where a push says it, the look says nothing: the person would be told twice.
        if (!pushed(context, session.key) && Waiting.more(before, now) > 0) {
            val words = inLanguage(context, session)
            val total = now.values.sum()
            post(
                context, session, "waiting", session.name,
                words.resources.getQuantityString(R.plurals.waiting, total, total),
                "/a/${session.org}/${session.app}",
            )
        }
    }

    private fun inLanguage(context: Context, session: AppSession): Context = context.createConfigurationContext(
        Configuration(context.resources.configuration).apply { setLocale(Locale.forLanguageTag(session.language)) },
    )

    fun post(context: Context, session: AppSession, tag: String, title: String, line: String, path: String) {
        if (permission(context) != "granted") return
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL, context.getString(R.string.channel_waiting), NotificationManager.IMPORTANCE_DEFAULT),
        )
        val id = "${session.key} $tag".hashCode()
        val open = Intent(context, MainActivity::class.java)
            .setAction(ACTION_OPEN)
            .putExtra(EXTRA_KEY, session.key)
            .putExtra(EXTRA_PATH, path)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        val tapped = PendingIntent.getActivity(
            context, id, open, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        // No content of what waits: the line is the platform's, and a locked screen shows less still.
        manager.notify(
            id,
            NotificationCompat.Builder(context, CHANNEL)
                .setSmallIcon(R.drawable.ic_waiting)
                .setContentTitle(title.ifEmpty { session.name })
                .setContentText(line)
                .setContentIntent(tapped)
                .setAutoCancel(true)
                .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
                .build(),
        )
    }

    fun forget(context: Context, key: String) {
        runCatching { UnifiedPush.unregister(context, key) }
        prefs(context).edit().remove("push:$key").remove("waiting:$key").apply()
    }

    fun registered(context: Context, key: String, id: String?) {
        prefs(context).edit().apply { if (id == null) remove("push:$key") else putString("push:$key", id) }.apply()
    }
}

/** The look every quarter of an hour. One app that does not answer does not stop the others. */
class CheckWorker(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    override suspend fun doWork(): Result {
        for (session in PhoneGraph.sessions(applicationContext).all()) {
            runCatching { PhoneNotifications.check(applicationContext, session) }
        }
        return Result.success()
    }
}

/** What a UnifiedPush distributor hands over; the instance of a registration is the session's key. */
class AppPushService : PushService() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    private fun session(key: String) = PhoneGraph.sessions(this).find(key)

    override fun onNewEndpoint(endpoint: PushEndpoint, instance: String) {
        val session = session(instance) ?: return
        val keys = endpoint.pubKeySet ?: return
        if (endpoint.temporary) return
        scope.launch {
            val id = runCatching {
                AppApi(session.origin, { session.token }).registerPush(
                    session.org, session.app,
                    PushDevice(endpoint.url, PushKeys(keys.pubKey, keys.auth), Build.MODEL.take(80).ifBlank { "Android" }),
                ).id
            }.getOrNull()
            PhoneNotifications.registered(applicationContext, instance, id)
        }
    }

    override fun onMessage(message: PushMessage, instance: String) {
        val session = session(instance) ?: return
        if (!message.decrypted) return
        val notice = Notice.read(message.content)
        // Heard by the sending of the `direct` build (S112-56); nobody else receives it.
        if (notice.tag.startsWith("phone_outbox:")) {
            sendBroadcast(Intent(MainActivity.ACTION_OUTBOX_NOW).setPackage(packageName))
        }
        PhoneNotifications.post(
            this, session, notice.tag, notice.title, notice.line, Notice.pathFor(session, notice.url),
        )
    }

    override fun onRegistrationFailed(reason: FailedReason, instance: String) =
        PhoneNotifications.registered(this, instance, null)

    override fun onUnregistered(instance: String) = PhoneNotifications.registered(this, instance, null)
}
