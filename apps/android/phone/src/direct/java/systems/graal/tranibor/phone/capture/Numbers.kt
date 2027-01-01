package systems.graal.tranibor.phone.capture

import android.content.Context
import android.telephony.PhoneNumberUtils
import android.telephony.SubscriptionManager
import android.telephony.TelephonyManager
import java.util.Locale

/** A number written internationally (E.164), with the country of the SIM that received it. */
object Numbers {
    private val E164 = Regex("\\+[1-9][0-9]{5,14}")
    private val BETWEEN = Regex("[ \\u00A0\\u202F.\\-/()]")

    fun e164(context: Context, raw: String, subscription: Int? = null): String? {
        val typed = raw.trim()
        val plain = typed.replace(BETWEEN, "").let { if (it.startsWith("00")) "+" + it.drop(2) else it }
        val formatted = runCatching { PhoneNumberUtils.formatNumberToE164(typed, country(context, subscription)) }.getOrNull()
        return listOfNotNull(formatted, plain).firstOrNull { E164.matches(it) }
    }

    private fun country(context: Context, subscription: Int?): String {
        var phone = context.getSystemService(TelephonyManager::class.java)
        if (subscription != null && SubscriptionManager.isValidSubscriptionId(subscription)) {
            phone = phone?.createForSubscriptionId(subscription)
        }
        val sim = phone?.simCountryIso.orEmpty().ifEmpty { phone?.networkCountryIso.orEmpty() }
        return sim.ifEmpty { Locale.getDefault().country }.uppercase(Locale.ROOT)
    }
}
