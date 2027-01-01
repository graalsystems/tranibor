package systems.graal.tranibor.phone.capture

import android.content.Context
import android.provider.CallLog
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import java.util.concurrent.TimeUnit
import systems.graal.tranibor.phone.sending.SendingWork

/**
 * The background work, all of it WorkManager's, which a restart of the phone keeps. A `ContentObserver` dies
 * with the process: the call log is watched by a request triggered by its address, made again after each run,
 * and looked at every [EVERY_MINUTES] minutes besides.
 */
object CaptureWork {
    const val SEND = "capture-send"
    const val WATCH = "capture-calls"
    const val NOW = "capture-now"
    const val CHECK = "capture-check"
    const val EVERY_MINUTES = 15L
    private const val REARM = "rearm"

    /** Sets the work to what the person's choices need: nothing when everything is off. */
    fun schedule(context: Context) {
        val state = Capture(context).state()
        val work = WorkManager.getInstance(context)
        val calls = state.consents.values.any { it.calls != null }
        val on = calls || state.consents.values.any { it.messages != null }
        if (calls) {
            work.enqueueUniqueWork(WATCH, ExistingWorkPolicy.KEEP, watch())
            work.enqueueUniqueWork(NOW, ExistingWorkPolicy.REPLACE, OneTimeWorkRequestBuilder<LookWorker>().build())
        } else {
            work.cancelUniqueWork(WATCH)
            work.cancelUniqueWork(NOW)
        }
        if (on) {
            val every = PeriodicWorkRequestBuilder<LookWorker>(EVERY_MINUTES, TimeUnit.MINUTES).build()
            work.enqueueUniquePeriodicWork(CHECK, ExistingPeriodicWorkPolicy.KEEP, every)
        } else {
            work.cancelUniqueWork(CHECK)
        }
        if (state.queue.isNotEmpty() || state.consents.values.any { it.unsaid }) send(context)
        SendingWork.schedule(context)
    }

    fun send(context: Context) {
        val request = OneTimeWorkRequestBuilder<SendWorker>()
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 1, TimeUnit.MINUTES)
            .build()
        WorkManager.getInstance(context).enqueueUniqueWork(SEND, ExistingWorkPolicy.APPEND_OR_REPLACE, request)
    }

    private fun watch() = OneTimeWorkRequestBuilder<LookWorker>()
        .setConstraints(Constraints.Builder().addContentUriTrigger(CallLog.Calls.CONTENT_URI, true).build())
        .setInputData(workDataOf(REARM to true))
        .build()

    /** A look at the call log, and the next watch when this run was one. */
    class LookWorker(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
        override suspend fun doWork(): Result {
            val capture = Capture(applicationContext)
            runCatching { capture.readCalls() }
            val state = capture.settle()
            capture.checked()
            if (state.queue.isNotEmpty() || state.consents.values.any { it.unsaid }) send(applicationContext)
            if (inputData.getBoolean(REARM, false) && state.consents.values.any { it.calls != null }) {
                // Appended: the run that enqueues it is still the unique work of this name.
                WorkManager.getInstance(applicationContext)
                    .enqueueUniqueWork(WATCH, ExistingWorkPolicy.APPEND_OR_REPLACE, watch())
            }
            return Result.success()
        }
    }

    class SendWorker(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
        override suspend fun doWork(): Result =
            if (Capture(applicationContext).upload()) Result.success() else Result.retry()
    }
}
