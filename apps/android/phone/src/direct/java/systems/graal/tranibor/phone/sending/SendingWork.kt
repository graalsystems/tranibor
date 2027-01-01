package systems.graal.tranibor.phone.sending

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import java.util.concurrent.TimeUnit
import systems.graal.tranibor.phone.MainActivity
import systems.graal.tranibor.phone.capture.Capture

/** When the pass runs: at a push, at a result, when the application starts, and every quarter of an hour. */
object SendingWork {
    const val NOW = "sending-now"
    const val LATER = "sending-later"
    const val CHECK = "sending-check"
    const val EVERY_MINUTES = 15L

    fun schedule(context: Context) {
        val sends = Capture(context).state().consents.values.any { it.sends }
        val sender = Sender(context)
        sender.forget()
        val open = sender.state().rows.any { it.state == State.CLAIMED || it.toReport }
        val work = WorkManager.getInstance(context)
        if (!sends && !open) {
            work.cancelUniqueWork(CHECK)
            work.cancelUniqueWork(LATER)
            return
        }
        val every = PeriodicWorkRequestBuilder<PassWorker>(EVERY_MINUTES, TimeUnit.MINUTES).build()
        work.enqueueUniquePeriodicWork(CHECK, ExistingPeriodicWorkPolicy.KEEP, every)
        now(context)
    }

    /** No condition on the network: what is claimed already leaves without it. */
    fun now(context: Context) {
        WorkManager.getInstance(context).enqueueUniqueWork(
            NOW, ExistingWorkPolicy.APPEND_OR_REPLACE, OneTimeWorkRequestBuilder<PassWorker>().build(),
        )
    }

    /** A delay of its own rather than WorkManager's retry, which would hold back the next push. */
    fun later(context: Context, delay: Long) {
        val request = OneTimeWorkRequestBuilder<PassWorker>()
            .setInitialDelay(delay, TimeUnit.MILLISECONDS)
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .build()
        WorkManager.getInstance(context).enqueueUniqueWork(LATER, ExistingWorkPolicy.REPLACE, request)
    }

    class PassWorker(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
        override suspend fun doWork(): Result {
            Sender(applicationContext).pass()?.let { later(applicationContext, it) }
            return Result.success()
        }
    }
}

/** A push of kind `phone_outbox`, or the app's page after a press: something waits. */
class OutboxReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == MainActivity.ACTION_OUTBOX_NOW) runCatching { SendingWork.now(context) }
    }
}
