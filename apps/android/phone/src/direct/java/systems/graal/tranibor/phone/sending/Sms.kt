package systems.graal.tranibor.phone.sending

import android.Manifest
import android.app.Activity
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.telephony.SmsManager
import android.telephony.SubscriptionManager
import android.telephony.TelephonyManager
import androidx.core.content.ContextCompat

/** A SIM a message can leave with. */
data class Sim(val id: Int, val name: String)

/** What this application asks of the phone's text messages. */
interface SmsPort {
    /** Whether this phone can send one: a tablet without a SIM cannot. */
    fun offered(): Boolean

    /** The SIM slots of the phone. */
    fun slots(): Int

    /** The SIMs in them, null when the application may not read them. */
    fun sims(): List<Sim>?

    /** The SIM the person set for messages in the phone's settings, null when the phone asks each time. */
    fun defaultSim(): Int?

    fun divide(sim: Int?, text: String): List<String>

    /** Gives one message to the system. [sent] has one intent a part, told what became of it. */
    fun send(sim: Int?, to: String, parts: List<String>, sent: List<PendingIntent>)
}

class AndroidSms(context: Context) : SmsPort {
    private val context = context.applicationContext
    private val telephony get() = context.getSystemService(TelephonyManager::class.java)

    override fun offered(): Boolean =
        context.packageManager.hasSystemFeature(PackageManager.FEATURE_TELEPHONY) &&
            telephony.isSmsCapable &&
            (0 until maxOf(1, slots())).any { telephony.getSimState(it) != TelephonyManager.SIM_STATE_ABSENT }

    @Suppress("DEPRECATION") // `activeModemCount` is Android 11's; this is the same count.
    override fun slots(): Int = telephony.phoneCount

    override fun sims(): List<Sim>? {
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.READ_PHONE_STATE) != PackageManager.PERMISSION_GRANTED) {
            return null
        }
        val manager = context.getSystemService(SubscriptionManager::class.java)
        return runCatching {
            manager.activeSubscriptionInfoList.orEmpty().map { Sim(it.subscriptionId, it.displayName.toString()) }
        }.getOrNull()
    }

    override fun defaultSim(): Int? = SubscriptionManager.getDefaultSmsSubscriptionId()
        .takeIf { it != SubscriptionManager.INVALID_SUBSCRIPTION_ID }

    @Suppress("DEPRECATION") // Before Android 12 the manager is not a service.
    private fun manager(sim: Int?): SmsManager = when {
        sim != null -> SmsManager.getSmsManagerForSubscriptionId(sim)
        Build.VERSION.SDK_INT >= 31 -> context.getSystemService(SmsManager::class.java)
        else -> SmsManager.getDefault()
    }

    override fun divide(sim: Int?, text: String): List<String> = manager(sim).divideMessage(text)

    override fun send(sim: Int?, to: String, parts: List<String>, sent: List<PendingIntent>) {
        manager(sim).sendMultipartTextMessage(to, null, ArrayList(parts), ArrayList(sent), null)
    }
}

/**
 * What the system says of one part. Not exported, reached by an explicit intent made here: no other
 * application can say that a message left.
 */
class SmsResultReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val id = intent.getStringExtra(ID) ?: return
        val part = intent.getIntExtra(PART, -1).takeIf { it >= 0 } ?: return
        val error = if (resultCode == Activity.RESULT_OK) null else named(resultCode)
        if (Sender(context).result(id, part, error)) SendingWork.now(context)
    }

    companion object {
        private const val ID = "id"
        private const val PART = "part"

        /** One intent a part: the data makes each its own to the system. */
        fun intent(context: Context, id: String, part: Int): PendingIntent = PendingIntent.getBroadcast(
            context, 0,
            Intent(context, SmsResultReceiver::class.java)
                .setData(Uri.fromParts("tranibor-sms", "$id/$part", null))
                .putExtra(ID, id).putExtra(PART, part),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        /** `SmsManager`'s name for the error, which the server takes as a code. */
        fun named(code: Int): String = when (code) {
            SmsManager.RESULT_ERROR_GENERIC_FAILURE -> "GENERIC_FAILURE"
            SmsManager.RESULT_ERROR_RADIO_OFF -> "RADIO_OFF"
            SmsManager.RESULT_ERROR_NULL_PDU -> "NULL_PDU"
            SmsManager.RESULT_ERROR_NO_SERVICE -> "NO_SERVICE"
            SmsManager.RESULT_ERROR_LIMIT_EXCEEDED -> "LIMIT_EXCEEDED"
            SmsManager.RESULT_ERROR_SHORT_CODE_NOT_ALLOWED -> "SHORT_CODE_NOT_ALLOWED"
            SmsManager.RESULT_ERROR_SHORT_CODE_NEVER_ALLOWED -> "SHORT_CODE_NEVER_ALLOWED"
            else -> "SMS_ERROR_${code.coerceAtLeast(0)}"
        }
    }
}
