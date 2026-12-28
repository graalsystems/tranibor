// The application of the people of apps (ADR 0394, S112-53): built, and empty until S112-54.
import java.util.Base64

plugins {
    alias(libs.plugins.android.application)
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

    lint {
        abortOnError = true
        warningsAsErrors = false
        checkReleaseBuilds = true
    }
}

kotlin {
    jvmToolchain(17)
}

dependencies {
    implementation(project(":shared"))
}
