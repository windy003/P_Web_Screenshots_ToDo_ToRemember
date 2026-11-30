plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.toremember.watch"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.toremember.watch"
        // Wear OS 3 (Galaxy Watch 4 及之后) 的最低版本
        minSdk = 30
        targetSdk = 34
        versionCode = 1
        versionName = "2026/11/30-1"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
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
    // BoxInsetLayout:让内容避开圆形表盘的边角
    implementation("androidx.wear:wear:1.3.0")
    // 手表上的"小组件"(Tile)
    implementation("androidx.wear.tiles:tiles:1.4.0")
    implementation("androidx.wear.protolayout:protolayout:1.2.0")
    implementation("androidx.concurrent:concurrent-futures:1.1.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.7.3")
}
