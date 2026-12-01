plugins {
    id("com.android.application")
}

android {
    namespace = "dev.malo.pocket"
    compileSdk = 36

    defaultConfig {
        applicationId = "dev.malo.pocket"
        minSdk = 26
        targetSdk = 36
        versionCode = 6
        versionName = "0.6-animated"
    }

    buildTypes {
        debug { isMinifyEnabled = false }
        release { isMinifyEnabled = false }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
}
