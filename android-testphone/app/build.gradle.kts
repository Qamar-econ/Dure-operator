plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "org.dure.testphone"
    compileSdk = 35
    defaultConfig {
        applicationId = "org.dure.testphone"
        // Android 11+: other apps cannot write into this app's files folder (used for pairing).
        minSdk = 26
        targetSdk = 35
        versionCode = 5
        versionName = "1.0.0"
    }
    // CI signs with Dure's own key (secrets DURE_KEYSTORE_B64 / DURE_KEYSTORE_PASS), so every update installs over
    // the last one. A local build without the key is signed with the debug key.
    val ks = System.getenv("DURE_KEYSTORE")
    if (ks != null) signingConfigs.create("dure") {
        storeFile = file(ks)
        storePassword = System.getenv("DURE_KEYSTORE_PASS")
        keyAlias = "dure"
        keyPassword = System.getenv("DURE_KEYSTORE_PASS")
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.findByName("dure") ?: signingConfigs.getByName("debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}
// No third-party libraries: the app uses only the Android SDK.
