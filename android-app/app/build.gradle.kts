plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.customerdesk.pro"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.customerdesk.pro"
        minSdk = 26
        targetSdk = 34
        versionCode = 11
        versionName = "4.1.0"
    }

    val ksPath = System.getenv("ANDROID_KEYSTORE_PATH") ?: ""
    val ksStorePw = System.getenv("ANDROID_STORE_PASSWORD") ?: ""
    val ksAlias = System.getenv("ANDROID_KEY_ALIAS") ?: ""
    val ksKeyPw = System.getenv("ANDROID_KEY_PASSWORD") ?: ksStorePw
    val hasPersistentKs = ksPath.isNotBlank() && file(ksPath).exists() && ksStorePw.isNotBlank() && ksAlias.isNotBlank()

    signingConfigs {
        if (hasPersistentKs) {
            create("persistent") {
                storeFile = file(ksPath)
                storePassword = ksStorePw
                keyAlias = ksAlias
                keyPassword = ksKeyPw
            }
        }
    }

    buildTypes {
        getByName("debug") {
            if (hasPersistentKs) {
                signingConfig = signingConfigs.getByName("persistent")
            }
        }
        release {
            isMinifyEnabled = false
            if (hasPersistentKs) {
                signingConfig = signingConfigs.getByName("persistent")
            }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.google.android.material:material:1.12.0")
    implementation("androidx.recyclerview:recyclerview:1.3.2")
    implementation("com.github.Dimezis:BlurView:version-4.0.0")
    implementation("com.google.zxing:core:3.5.3")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")
}
