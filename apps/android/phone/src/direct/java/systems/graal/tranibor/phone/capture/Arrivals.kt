package systems.graal.tranibor.phone.capture

import android.app.Application
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.provider.Telephony

/**
 * A text message, its parts joined. RCS (chat) messages are not text messages and never come here. Nothing
 * of a message is logged, and a failure says nothing of it.
 */
class SmsReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Telephony.Sms.Intents.SMS_RECEIVED_ACTION) return
        runCatching {
            val parts = Telephony.Sms.Intents.getMessagesFromIntent(intent) ?: return
            val subscription = intent.getIntExtra("subscription", -1).takeIf { it >= 0 }
            val capture = Capture(context)
            parts.filterNotNull().groupBy { it.originatingAddress.orEmpty() }.forEach { (sender, message) ->
                capture.received(sender, message.joinToString("") { it.messageBody.orEmpty() }, subscription)
            }
        }
    }
}

/** After a restart or an update: the work is set again, and the calls missed meanwhile are read. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED || intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) {
            runCatching { CaptureWork.schedule(context) }
        }
    }
}

/** The application of the `direct` build: each start sets the work again, which a battery saver may have cut. */
class CaptureApp : Application() {
    override fun onCreate() {
        super.onCreate()
        // A test's process has no WorkManager: the application starts all the same.
        runCatching { CaptureWork.schedule(this) }
    }
}
