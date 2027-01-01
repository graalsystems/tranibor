package systems.graal.tranibor.phone

import android.content.Context
import android.net.Uri
import androidx.core.content.FileProvider
import java.io.File
import java.util.UUID

/**
 * What passes through the cache: a photo being taken for a form, a document of a card being opened. Both are a
 * customer's: emptied at each start of the application.
 */
object CacheFiles {
    private const val PHOTOS = "photos"
    private const val DOCUMENTS = "documents"

    fun empty(context: Context) {
        for (folder in listOf(PHOTOS, DOCUMENTS)) File(context.cacheDir, folder).deleteRecursively()
    }

    fun newPhoto(context: Context): File = File(folder(context, PHOTOS), "${UUID.randomUUID()}.jpg")

    fun document(context: Context, name: String, content: ByteArray): File {
        val safe = name.substringAfterLast('/').substringAfterLast('\\').filterNot { it.isISOControl() }
            .trimStart('.').takeLast(80).ifBlank { "file" }
        return File(folder(context, DOCUMENTS), safe).apply { writeBytes(content) }
    }

    fun uri(context: Context, file: File): Uri = FileProvider.getUriForFile(context, "${context.packageName}.files", file)

    private fun folder(context: Context, name: String) = File(context.cacheDir, name).apply { mkdirs() }
}
