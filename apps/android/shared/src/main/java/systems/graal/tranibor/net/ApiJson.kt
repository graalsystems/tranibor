package systems.graal.tranibor.net

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/** The JSON of the API: unknown members are ignored (the server grows faster than the app). */
val ApiJson = Json {
    ignoreUnknownKeys = true
    explicitNulls = false
    coerceInputValues = true
    encodeDefaults = true
}

/** The meta of a paged list (`PageMeta` in the contract): a cursor to the next page while there is more. */
@Serializable
data class PageMeta(
    @SerialName("next_cursor") val nextCursor: String? = null,
    @SerialName("has_more") val hasMore: Boolean = false,
)

/** A paged list (`OrgPage`, `AgentPage`, `BrowserSessionPage`… in the contract): `{items, meta}`, never a bare array. */
@Serializable
data class Page<T>(val items: List<T> = emptyList(), val meta: PageMeta = PageMeta())
