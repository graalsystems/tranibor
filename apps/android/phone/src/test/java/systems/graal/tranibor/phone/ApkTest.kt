package systems.graal.tranibor.phone

import java.io.File
import java.util.zip.ZipFile
import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * The built APK of the variant under test, read (ADR 0394 point 2). `store` holds none of the classes that
 * read messages or calls, and no name of their permissions; `direct` holds them all, so that the reading is
 * proven to find them.
 */
class ApkTest {
    private val apk = File(checkNotNull(System.getProperty("tranibor.apkDir")) { "run by Gradle" })
        .listFiles { file -> file.name.endsWith(".apk") }!!.single()

    private fun content(of: (String) -> Boolean): List<String> = ZipFile(apk).use { zip ->
        zip.entries().asSequence().filter { of(it.name) }
            .map { entry -> String(zip.getInputStream(entry).readBytes(), Charsets.ISO_8859_1) }.toList()
    }

    private val direct = BuildConfig.FLAVOR == "direct"

    @Test
    fun theClassesThatReadMessagesAndCallsAreInTheDirectBuildAlone() {
        val code = content { it.endsWith(".dex") }
        for (name in listOf("capture/Capture;", "capture/SmsReceiver;", "capture/MessagesAndCallsActivity;", "filter/Filter;")) {
            assertEquals(name, direct, code.any { "Lsystems/graal/tranibor/phone/$name" in it })
        }
        // The rest of the application is in both.
        assertEquals(true, code.any { "Lsystems/graal/tranibor/phone/MainActivity;" in it })
    }

    @Test
    fun theirPermissionsAreInTheDirectBuildAlone() {
        val manifest = content { it == "AndroidManifest.xml" }.single()
        // A binary manifest holds its names in UTF-16 or in UTF-8.
        fun holds(name: String) = name in manifest || String(name.toByteArray(Charsets.UTF_16LE), Charsets.ISO_8859_1) in manifest
        assertEquals(true, holds("android.permission.INTERNET"))
        for (name in listOf("RECEIVE_SMS", "SEND_SMS", "READ_CALL_LOG", "READ_CONTACTS")) {
            assertEquals(name, direct, holds("android.permission.$name"))
        }
    }
}
