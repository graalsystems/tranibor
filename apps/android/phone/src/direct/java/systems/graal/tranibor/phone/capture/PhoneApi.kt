package systems.graal.tranibor.phone.capture

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import systems.graal.tranibor.phone.AppApi

/** `AppDeviceUpdate`. */
@Serializable
data class DeviceUpdate(
    val name: String,
    val messages: Boolean,
    @SerialName("missed_calls") val missedCalls: Boolean,
    val sends: Boolean,
    @SerialName("app_version") val appVersion: String? = null,
)

/** `AppDevice`. [asked]: what the installed version of the app declares. */
@Serializable
data class Device(
    val id: String,
    val messages: Boolean,
    @SerialName("missed_calls") val missedCalls: Boolean,
    val sends: Boolean,
    val asked: List<String> = emptyList(),
) {
    fun on(kind: Kind) = if (kind == Kind.MESSAGE) messages else missedCalls
}

/** `AppPhoneEvent`. */
@Serializable
data class PhoneEvent(
    val id: String,
    val kind: String,
    val number: String,
    val name: String? = null,
    val text: String? = null,
    val at: String,
)

@Serializable
data class PhoneEvents(val events: List<PhoneEvent>)

@Serializable
data class Receipt(val id: String, val outcome: String, val reason: String? = null)

@Serializable
data class Receipts(val items: List<Receipt>)

/** A phone's own calls (S112-51), beside those of every phone application. */
class PhoneApi(origin: String, token: () -> String?) : AppApi(origin, token) {
    suspend fun register(org: String, app: String, device: DeviceUpdate): Device =
        put("/me/apps/$org/$app/device", DeviceUpdate.serializer(), device, Device.serializer())

    suspend fun report(org: String, app: String, events: List<PhoneEvent>): List<Receipt> =
        post("/me/apps/$org/$app/device/events", PhoneEvents.serializer(), PhoneEvents(events), Receipts.serializer()).items
}
