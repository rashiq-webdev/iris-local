import java.security.MessageDigest
import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

// The offline Help (Iris Help) bundles the repository's own knowledge base, help/kb/*.json, as assets/help/kb/*.json.
// It is copied at build time into a generated folder, never committed under src/main (one source of truth: the PC's
// Help Center reads the same files). The task fails when nothing was copied; HelpKbBundleTest checks this wiring.
abstract class SyncHelpKb : DefaultTask() {
    @get:InputDirectory
    @get:PathSensitive(PathSensitivity.RELATIVE)
    abstract val source: DirectoryProperty

    @get:OutputDirectory
    abstract val output: DirectoryProperty

    @TaskAction
    fun copyKb() {
        val target = output.get().asFile.resolve("help/kb")
        target.deleteRecursively()
        target.mkdirs()
        val files = source.get().asFile.listFiles { f -> f.isFile && f.name.endsWith(".json") }.orEmpty()
        check(files.any { it.name != "manifest.json" }) { "help/kb has no article files: the Help knowledge base was not found" }
        files.forEach { it.copyTo(target.resolve(it.name), overwrite = true) }
    }
}
// The "Hey Iris" wake word model (docs/branding/HEY_IRIS_STATUS.md). The weights are derived from the owner's voice, so
// they are NOT in git and never in a public build: they are a build-time input. `-PirisWakeModel=<path to a .onnx>`
// bundles that one file as assets/wakeword/hey_iris.onnx (with its notice) and records its SHA-256 in
// BuildConfig.IRIS_WAKE_MODEL_SHA256. Swapping the model is replacing that file and rebuilding
// (scripts/build-android-iris.ps1). The build accepts any file of the expected size; the app checks the input shape
// when it loads it. A build WITHOUT the property compiles and runs with no wake word: it says so, and Talk still works.
// HeyIrisModelTest keeps the size equal to HeyIrisModel.SIZE_BYTES.
val irisWakeModelPath: String? = (project.findProperty("irisWakeModel") as String?)?.trim()?.ifEmpty { null }
val irisWakeModelBytes: ByteArray? = irisWakeModelPath?.let { path ->
    val file = File(path)
    require(file.isFile) { "irisWakeModel is not a file: $path" }
    file.readBytes().also {
        require(it.size == 7_406_175) { "irisWakeModel has ${it.size} bytes, not the 7,406,175 of a Hey Iris model: $path" }
    }
}
val irisWakeModelSha: String = irisWakeModelBytes
    ?.let { MessageDigest.getInstance("SHA-256").digest(it).joinToString("") { b -> "%02X".format(b) } }.orEmpty()
abstract class SyncIrisWakeModel : DefaultTask() {
    @get:InputFile
    @get:PathSensitive(PathSensitivity.NONE)
    abstract val model: RegularFileProperty

    @get:InputDirectory
    @get:PathSensitive(PathSensitivity.RELATIVE)
    abstract val notice: DirectoryProperty

    @get:OutputDirectory
    abstract val output: DirectoryProperty

    @TaskAction
    fun copyModel() {
        val bytes = model.get().asFile.readBytes()
        check(bytes.size == 7_406_175) { "irisWakeModel has ${bytes.size} bytes, not 7,406,175" }
        val target = output.get().asFile.resolve("wakeword")
        target.deleteRecursively()
        target.mkdirs()
        target.resolve("hey_iris.onnx").writeBytes(bytes)
        notice.get().asFile.resolve("wakeword").listFiles()?.forEach { it.copyTo(target.resolve(it.name), overwrite = true) }
    }
}
val syncIrisWakeModel = irisWakeModelPath?.let { path ->
    tasks.register<SyncIrisWakeModel>("syncIrisWakeModel") {
        model.set(File(path))
        notice.set(layout.projectDirectory.dir("src/irisWake/assets"))
        output.set(layout.buildDirectory.dir("generated/irisWakeAssets"))
    }
}
tasks.withType<Test>().configureEach { irisWakeModelPath?.let { environment("IRIS_WAKE_MODEL", it) } }

val syncHelpKb = tasks.register<SyncHelpKb>("syncHelpKb") {
    source.set(rootProject.layout.projectDirectory.dir("../help/kb"))
    output.set(layout.buildDirectory.dir("generated/helpKbAssets"))
}

android {
    namespace = "com.jarvis.local"
    compileSdk = 35

    // Release signing (launch brief D4): only when scripts/build-release.ps1 passes the key in the environment
    // (scripts/android_signing.py keeps it outside the repository, its password in Windows Credential Manager).
    // Without it the release APK is unsigned, as before; debug builds always use the debug key.
    val signingFile = System.getenv("JARVIS_KEYSTORE")
    signingConfigs {
        if (signingFile != null) {
            create("release") {
                storeFile = file(signingFile)
                storePassword = System.getenv("JARVIS_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("JARVIS_KEY_ALIAS")
                keyPassword = System.getenv("JARVIS_KEYSTORE_PASSWORD")
            }
        }
    }
    buildTypes {
        getByName("release") {
            if (signingFile != null) signingConfig = signingConfigs.getByName("release")
        }
        // The build that runs on the owner's phone (2026-12-03, battery): identical to the debug build and signed with
        // the same key (so it installs over it and keeps the pairing), but NOT debuggable. Android never fully
        // compiles a debuggable app: it stayed half-compiled, with the JIT compiler and garbage collector running
        // all the time (measured: the listening process used 56% of a CPU core). `assembleFast`; then
        // `adb shell cmd package compile -m speed -f com.jarvis.local` compiles it at once instead of overnight.
        create("fast") {
            initWith(getByName("debug"))
            isDebuggable = false
            signingConfig = signingConfigs.getByName("debug")
            matchingFallbacks += "debug"
        }
    }

    // The old "Hey Jarvis" wake-word classifier is not loaded by any code (only hey_iris.onnx is), but a stale copy in the
    // working tree was packaged into Beta 1's APK. Keep it out of every build (the shared mel/embedding models stay).
    androidResources {
        ignoreAssetsPattern = "!.svn:!.git:!.ds_store:!*.scc:.*:<dir>_*:!CVS:!thumbs.db:!picasa.ini:!*~:!hey_jarvis*"
    }

    defaultConfig {
        ndk { abiFilters += listOf("arm64-v8a") }  // phones only: keeps ONNX Runtime from adding ~60 MB
        applicationId = "com.jarvis.local"
        minSdk = 26
        targetSdk = 35
        // One version for every part of Jarvis: the repository's VERSION file (tests/test_version.py checks the others).
        // versionCode from it (2.0.0 -> 20000999), so each release installs over the last.
        val release = rootProject.file("../VERSION").readText().trim()
        val (major, minor, patch) = release.split(".").map { it.toInt() }
        // The file PRERELEASE says "beta.4", "beta.4.1" or "final". A beta: versionName 2.0.0-beta.4.1 and a versionCode between
        // beta.4 and beta.5, below the final 2.0.0, so a phone updates in place (beta.N.M = N * 10 + M, final = 999).
        // All are above the codes of Beta 1 to 4 (20000, 2000002 to 2000004). versionCode may only ever rise.
        val pre = rootProject.file("../PRERELEASE").takeIf { it.isFile }?.readText()?.trim().orEmpty()
        val beta = Regex("""beta\.([1-9]\d?)(?:\.([1-9]))?""").matchEntire(pre)?.groupValues
        require(pre == "final" || beta != null) { "PRERELEASE must be like beta.4 or beta.4.1, or final, not: $pre" }
        val base = major * 10_000 + minor * 100 + patch
        versionCode = base * 1000 + (if (beta != null) beta[1].toInt() * 10 + (beta[2].toIntOrNull() ?: 0) else 999)
        versionName = if (beta != null) "$release-$pre" else release
        // The Jarvis PC on your Tailscale network (HTTPS, tailnet-only): `jarvis.url=https://<your-pc>.<tailnet>.ts.net`
        // in android/local.properties (not committed), or -PjarvisUrl=... on the command line. `-PjarvisUrl=` (empty)
        // builds without an address even when local.properties has one: public builds (scripts/build-release.ps1).
        val localProps = Properties().apply {
            val file = rootProject.file("local.properties")
            if (file.isFile) file.inputStream().use { load(it) }
        }
        val jarvisUrl = ((project.findProperty("jarvisUrl") as String?) ?: localProps.getProperty("jarvis.url"))
            ?.trim()?.ifEmpty { null }
        if (jarvisUrl == null) {
            logger.warn("jarvis.url is not set in android/local.properties: the app will ask for the PC address")
        } else {
            require(jarvisUrl.startsWith("https://")) { "jarvis.url must be an https:// address" }
        }
        buildConfigField("String", "JARVIS_URL", "\"${jarvisUrl.orEmpty()}\"")
        // SHA-256 of the bundled Hey Iris model, or "" when the build has none (shown in Wake word check).
        buildConfigField("String", "IRIS_WAKE_MODEL_SHA256", "\"$irisWakeModelSha\"")
        // The on-phone model's engine (llama.cpp, src/main/cpp): its source lives outside this project.
        externalNativeBuild {
            cmake {
                val llama = (project.findProperty("llamaSrc") as String?)
                    ?: File(System.getProperty("user.home"), "sdk/llama.cpp-v1.0.0").path
                arguments += listOf("-DLLAMA_SRC=" + llama.replace('\\', '/'), "-DCMAKE_BUILD_TYPE=Release")
                // Build-machine paths (which name the Windows account) stay out of the libraries: every path under
                // the home folder is written as "~" (public launch: no personal values in release files).
                val noHome = "-ffile-prefix-map=" + System.getProperty("user.home").replace('\\', '/') + "=~"
                cppFlags += listOf("-O3", noHome)
                cFlags += listOf(noHome)
            }
        }
    }

    ndkVersion = "27.2.12479018"
    externalNativeBuild {
        cmake {
            path = file("src/main/cpp/CMakeLists.txt")
            version = "3.22.1"
            // CMake's working files outside OneDrive too (OneDrive turned its libraries into unreadable placeholders).
            buildStagingDirectory = File(System.getenv("LOCALAPPDATA") ?: System.getProperty("java.io.tmpdir"),
                "OpenJarvisLocal/android-build/cxx")
        }
    }

    buildFeatures {
        buildConfig = true
        compose = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

androidComponents {
    onVariants { variant ->
        variant.sources.assets?.addGeneratedSourceDirectory(syncHelpKb, SyncHelpKb::output)
        syncIrisWakeModel?.let { variant.sources.assets?.addGeneratedSourceDirectory(it, SyncIrisWakeModel::output) }
    }
}

dependencies {
    // Native screens in Jetpack Compose + Material 3, introduced beside the WebView (launch brief C5).
    implementation(platform("androidx.compose:compose-bom:2024.10.01"))
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")  // the icons of the Stitch redesign (2026-12-01)
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-tooling-preview")
    debugImplementation("androidx.compose.ui:ui-tooling")
    implementation("androidx.core:core-ktx:1.13.1")
    // One coroutine scope for the background service's work (Jarvis 2.0 milestone 3.8).
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
    // On-phone "Hey Iris" detection (the bundled livekit-wakeword model in assets/wakeword), like Gemini's instant response.
    implementation("com.microsoft.onnxruntime:onnxruntime-android:1.20.0")
    // The phone's own brain when the PC can't be reached: Claude, called directly from the phone (PhoneBrain.kt).
    implementation("com.anthropic:anthropic-java:3.3.0")
    // Security pins (OSV scan 2026-12-12): anthropic-java brings Jackson 2.19.4 (4 advisories in jackson-core, 12 in jackson-databind,
    // fixed in 2.21.7); LiveKit brings protobuf-javalite 3.22.0 (GHSA-735f-pc8j-v9w8, fixed in 3.25.5) and OpenTelemetry 1.62.0
    // (GHSA-ccrj-gw8r-854m, fixed in 1.67.0). Newer patch/minor versions of the same libraries, so nothing else changes.
    implementation(platform("com.fasterxml.jackson:jackson-bom:2.21.7"))
    implementation(platform("io.opentelemetry:opentelemetry-bom:1.67.0"))
    constraints { implementation("com.google.protobuf:protobuf-javalite:3.25.5") { because("GHSA-735f-pc8j-v9w8") } }
    // WebSocket for mirroring the screen (Connect C8); already pulled in by anthropic-java, declared on purpose
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    // Iris Live (WebRTC call with the PC's voice agent): the owner chose the LiveKit SDK on 2026-12-09 (adds ~15-20 MB).
    implementation("io.livekit:livekit-android:2.23.0")
    // Deferred, Doze-friendly sync for the optional Jarvis Companion (pinned; already in the Gradle cache)
    implementation("androidx.work:work-runtime-ktx:2.10.3")
    // Plain JVM unit tests for the app's pure logic (Jarvis 2.0 milestone 3.8): gradlew testDebugUnitTest
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")  // the real org.json (Android's is a stub in JVM tests)
}
