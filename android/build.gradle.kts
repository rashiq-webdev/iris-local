plugins {
    id("com.android.application") version "8.10.1" apply false
    id("org.jetbrains.kotlin.android") version "2.0.21" apply false
    id("org.jetbrains.kotlin.plugin.compose") version "2.0.21" apply false
}

// Build output outside OneDrive: OneDrive synced and locked Gradle's temporary files (2026-11-26), failing builds.
// The APK is at %LOCALAPPDATA%\OpenJarvisLocal\android-build\app\outputs\apk\debug\app-debug.apk.
// JARVIS_ANDROID_BUILD_DIR overrides the folder (parallel worktrees must not share one build folder).
val localBuild = System.getenv("JARVIS_ANDROID_BUILD_DIR")?.takeIf { it.isNotBlank() }?.let { File(it) }
    ?: File(System.getenv("LOCALAPPDATA") ?: System.getProperty("java.io.tmpdir"), "OpenJarvisLocal/android-build")
allprojects {
    layout.buildDirectory.set(File(localBuild, project.name))
}
