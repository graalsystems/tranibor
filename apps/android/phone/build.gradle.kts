// The application of the people of apps (ADR 0394, S112-53): built, and empty until S112-54.
import java.util.Base64

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.serialization)
}

// Signed as `:app` is, by the same four variables: without `ANDROID_KEYSTORE_BASE64` the release build is
// unsigned, never debug-signed (see `app/build.gradle.kts`).
val keystoreBase64: String? = System.getenv("ANDROID_KEYSTORE_BASE64")?.takeIf { it.isNotBlank() }
val signingKeystore: File? = keystoreBase64?.let {
    layout.buildDirectory.file("signing/release.jks").get().asFile.also { file ->
        file.parentFile.mkdirs()
        file.writeBytes(Base64.getMimeDecoder().decode(it))
    }
}

// The hosts whose invitation links open the application without a question (App Links): the deployment's, given
// at build time (`-Ptranibor.appHosts=apps.example.com,…`). Each serves `/.well-known/assetlinks.json` with this
// build's certificate. Any other host is reached by scanning or pasting its link.
val appHosts: List<String> = ((project.findProperty("tranibor.appHosts") as String?) ?: System.getenv("TRANIBOR_PHONE_HOSTS"))
    .orEmpty().split(',').map { it.trim().lowercase() }.filter { it.isNotEmpty() }
    .onEach { require(it.matches(Regex("(\\*\\.)?[a-z0-9-]+(\\.[a-z0-9-]+)+"))) { "tranibor.appHosts: not a host name: $it" } }

/** The manifest of the App Links: the list of hosts is the build's, and a manifest holds no loop. */
abstract class AppLinksManifest : DefaultTask() {
    @get:Input abstract val hosts: ListProperty<String>
    @get:OutputFile abstract val manifest: RegularFileProperty

    @TaskAction
    fun write() {
        val data = hosts.get().joinToString("") { "                <data android:host=\"$it\" />\n" }
        val filter = if (data.isEmpty()) "" else """
        <activity android:name="systems.graal.tranibor.phone.MainActivity" android:exported="true">
            <intent-filter android:autoVerify="true">
                <action android:name="android.intent.action.VIEW" />
                <category android:name="android.intent.category.DEFAULT" />
                <category android:name="android.intent.category.BROWSABLE" />
                <data android:scheme="https" />
                <data android:pathPrefix="/a/" />
$data            </intent-filter>
        </activity>"""
        manifest.get().asFile.writeText(
            "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n" +
                "<manifest xmlns:android=\"http://schemas.android.com/apk/res/android\">\n" +
                "    <application>$filter\n    </application>\n</manifest>\n",
        )
    }
}

androidComponents {
    onVariants { variant ->
        val links = tasks.register<AppLinksManifest>("appLinks${variant.name.replaceFirstChar(Char::uppercase)}") {
            hosts.set(appHosts)
        }
        variant.sources.manifests.addGeneratedManifestFile(links, AppLinksManifest::manifest)
    }
}

android {
    namespace = "systems.graal.tranibor.phone"
    compileSdk {
        version = release(37) {
            minorApiLevel = 1
        }
    }

    defaultConfig {
        applicationId = "systems.graal.tranibor.phone"
        minSdk = 29
        targetSdk = 36
        versionCode = (project.findProperty("tranibor.versionCode") as String?)?.toInt() ?: 1
        versionName = (project.findProperty("tranibor.versionName") as String?) ?: "0.1.0"
    }

    // Two builds (ADR 0394 point 2): `store` asks for no message or call permission, which the CI checks on its
    // APK; what `direct` adds goes in `src/direct/`. One application id: a phone holds one or the other.
    flavorDimensions += "channel"
    productFlavors {
        create("store") { dimension = "channel" }
        create("direct") { dimension = "channel" }
    }

    buildFeatures { buildConfig = true }

    signingConfigs {
        if (signingKeystore != null) {
            create("release") {
                storeFile = signingKeystore
                storePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("ANDROID_KEY_ALIAS")
                keyPassword = System.getenv("ANDROID_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            // R8 off, as in `:app`.
            isMinifyEnabled = false
            signingConfigs.findByName("release")?.let { signingConfig = it }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    testOptions {
        unitTests.isIncludeAndroidResources = true
        unitTests.isReturnDefaultValues = true
    }

    lint {
        abortOnError = true
        warningsAsErrors = false
        checkReleaseBuilds = true
    }
}

kotlin {
    jvmToolchain(17)
}

// `ApkTest` reads the built APK of the variant it runs for: what `store` must not hold is read there.
tasks.withType<Test>().configureEach {
    val variant = name.removePrefix("test").removeSuffix("UnitTest")
    val type = if (variant.endsWith("Release")) "Release" else "Debug"
    val flavor = variant.removeSuffix(type).lowercase()
    val apks = layout.buildDirectory.dir("outputs/apk/$flavor/${type.lowercase()}")
    dependsOn("assemble$variant")
    inputs.files(apks)
    systemProperty("tranibor.apkDir", apks.get().asFile.absolutePath)
}

dependencies {
    implementation(project(":shared"))
    implementation(libs.androidx.activity)
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.webkit)
    implementation(libs.androidx.work.runtime)
    implementation(libs.unifiedpush.connector)
    implementation(libs.zxing.embedded)

    testImplementation(libs.junit)
    testImplementation(libs.kotlinx.coroutines.test)
    testImplementation(libs.okhttp.mockwebserver)
    testImplementation(libs.robolectric)
    testImplementation(libs.androidx.work.testing)
}
