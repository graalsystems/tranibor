// What the two applications share and `:app` proved (S112-53): the transport to an instance and the sealed
// storage of a credential. The typed calls stay in each application. The packages are the ones these classes
// had in `:app` (`…tranibor.auth`, `…tranibor.net`), so that moving them changed no import.
plugins {
    alias(libs.plugins.android.library)
    alias(libs.plugins.kotlin.serialization)
}

android {
    namespace = "systems.graal.tranibor.shared"
    compileSdk {
        version = release(37) {
            minorApiLevel = 1
        }
    }

    defaultConfig { minSdk = 29 }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    lint {
        abortOnError = true
        warningsAsErrors = false
    }

    testOptions {
        unitTests.isIncludeAndroidResources = true
        unitTests.isReturnDefaultValues = true
    }
}

kotlin {
    jvmToolchain(17)
}

dependencies {
    // `api`: these types are in the signatures the applications see.
    api(libs.kotlinx.coroutines.android)
    api(libs.kotlinx.serialization.json)
    api(libs.okhttp)

    testImplementation(libs.junit)
    testImplementation(libs.kotlinx.coroutines.test)
    testImplementation(libs.okhttp.mockwebserver)
    testImplementation(libs.robolectric)
}
