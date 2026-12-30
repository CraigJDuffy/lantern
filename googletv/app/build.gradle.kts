import groovy.json.JsonSlurper
import java.io.RandomAccessFile
import java.security.MessageDigest
import java.util.Properties

plugins {
    id("com.android.application")
    id("com.chaquo.python")
}

/* The pages and the helper are the ones of the LG version, one folder up. What is different here is in web/ and python/. */
val lantern: File = rootDir.parentFile
val number = File(rootDir, "VERSION").readText().trim()
/* The key that says that an update comes from the same hands. It is not part of the source: without it the app can be built, but not signed. */
val key = Properties().apply { File(System.getenv("LANTERN_SIGNING") ?: "${System.getProperty("user.home")}/.lantern-signing/key.properties").takeIf { it.isFile }?.inputStream()?.use { load(it) } }

android {
    namespace = "lantern.tv"
    compileSdk = 36
    buildToolsVersion = "36.0.0"
    defaultConfig {
        applicationId = (JsonSlurper().parse(File(lantern, "appinfo.json")) as Map<*, *>)["id"] as String
        minSdk = 28
        targetSdk = 36
        versionName = number
        versionCode = number.split(".").fold(0) { n, x -> n * 100 + x.toInt() }
        ndk { abiFilters += listOf("arm64-v8a", "armeabi-v7a") }          // many TVs run Android in 32 bits on a processor that could do 64
    }
    signingConfigs {
        if (key.isNotEmpty()) create("own") {
            storeFile = File(key.getProperty("file")); storePassword = key.getProperty("password"); keyAlias = key.getProperty("alias"); keyPassword = key.getProperty("password")
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = true; isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "rules.pro")
            signingConfig = signingConfigs.findByName("own")
        }
    }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    buildFeatures { buildConfig = true }
    packaging { resources.excludes += listOf("META-INF/*.version", "META-INF/{AL2.0,LGPL2.1}", "DebugProbesKt.bin", "kotlin/**") }
    lint { checkReleaseBuilds = false }
}

dependencies {
    val media3 = "1.9.5"
    implementation("androidx.media3:media3-exoplayer:$media3")
    implementation("androidx.media3:media3-exoplayer-hls:$media3")          // what the helper on a Mac converts
    implementation("androidx.media3:media3-session:$media3")
    implementation("org.jellyfin.media3:media3-ffmpeg-decoder:1.9.0+1")     // DTS and TrueHD for TVs that can't
    implementation("androidx.tvprovider:tvprovider:1.1.0")
}

/* ---- the pages ---- */
abstract class Pages : DefaultTask() {
    @get:InputFiles @get:PathSensitive(PathSensitivity.RELATIVE) abstract val from: ConfigurableFileCollection
    @get:Input abstract val number: Property<String>
    @get:Internal abstract val home: DirectoryProperty
    @get:Internal abstract val own: DirectoryProperty
    @get:OutputDirectory abstract val out: DirectoryProperty

    @TaskAction fun make() {
        val o = out.get().asFile; o.deleteRecursively()
        val texts = sortedMapOf<String, String>()
        fun read(f: File) = f.readText(Charsets.UTF_8)
        val h = home.get().asFile; val g = own.get().asFile
        texts["index.html"] = read(File(h, "index.html"))
        texts["css/app.css"] = read(File(h, "css/app.css")) + read(File(g, "tv.css"))
        File(h, "js").listFiles { f -> f.name.endsWith(".js") }!!.forEach { texts["js/" + it.name] = read(it) }
        texts["js/tv.js"] = read(File(g, "tv.js"))
        /* words.txt: what is called otherwise here. "@ file", then "- as it is there" and "+ as it is here". Each of them has to be there exactly once: if the LG version changes, this says so. */
        var file = ""; var old = ""
        File(g, "words.txt").readLines().forEachIndexed { i, l ->
            when (l.take(2)) {
                "@ " -> file = l.drop(2)
                "- " -> old = l.drop(2)
                "+ ", "+" -> {
                    val n = texts.getValue(file).windowed(old.length).count { it == old }
                    if (n != 1) throw GradleException("words.txt, line ${i + 1}: this is in $file $n times: $old")
                    texts[file] = texts.getValue(file).replace(old, l.drop(2))
                }
            }
        }
        val v = Regex("Lantern \\d+\\.\\d+\\.\\d+<")
        if (v.findAll(texts.getValue("index.html")).count() != 1) throw GradleException("index.html: the version is not where it was")
        texts["index.html"] = texts.getValue("index.html").replace(v, "Lantern ${number.get()} for Google TV<")
        texts.forEach { (n, t) -> File(o, "app/$n").apply { parentFile.mkdirs(); writeText(t, Charsets.UTF_8) } }
        File(g.parentFile, "licences").copyRecursively(File(o, "licences"))
    }
}
val pages = tasks.register<Pages>("pages") {
    home = lantern; own = File(rootDir, "web"); number = project.the<com.android.build.api.dsl.ApplicationExtension>().defaultConfig.versionName
    from.from(File(lantern, "index.html"), File(lantern, "css"), File(lantern, "js"), File(rootDir, "web"), File(rootDir, "licences"))
}

androidComponents {
    onVariants { v ->
        v.sources.assets?.addGeneratedSourceDirectory(pages, Pages::out)
    }
}

/* ---- one byte of FFmpeg ----
   Its TrueHD decoder has a part of its own for processors in 32 bits, and that one runs on through the memory when a piece of the sound is damaged: Lantern would be gone in the middle of a film.
   (See github.com/NuvioMedia/NuvioTV/pull/5124.) Boxes that can't pass TrueHD on, and run Android in 32 bits, would always need it. ff_mlpdsp_init_arm() chooses it if the processor knows ARMv5TE;
   here that "if" becomes "never", and FFmpeg takes the part that every other processor uses. */
val sha = { f: File -> MessageDigest.getInstance("SHA-256").digest(f.readBytes()).joinToString("") { "%02x".format(it) } }
tasks.matching { it.name.startsWith("merge") && it.name.endsWith("NativeLibs") }.configureEach {
    doLast {
        outputs.files.asFileTree.matching { include("**/armeabi-v7a/libffmpegJNI.so") }.forEach { f ->
            if (sha(f) == "96cad106422545e36ac26433d5152550ac943be2527786861ab2cc7845bb9d60") RandomAccessFile(f, "rw").use { it.seek(0xc343b); it.write(0xea) }       // beq -> b
            if (sha(f) != "ca66d6cc8c401e31c78839202ad4dfb70e52e08957971e7b174b5fa6ffc33138") throw GradleException("this is another libffmpegJNI.so than the one that this change is for: look again whether it needs that")
        }
    }
}

/* ---- the helper ---- */
val helper = tasks.register<Sync>("helper") {
    from(File(lantern, "transcoder")) { include("server.py", "light.py", "phone.py", "remote.html") }
    from(File(lantern, "lantern-icon-large.png"), File(rootDir, "python"))
    into(layout.buildDirectory.dir("helper"))
}
chaquopy {
    defaultConfig {
        version = "3.11"                                                     // the last one that also exists in 32 bits
        pyc { src = false }                                                  // that would need the same Python on this computer; the TV does it, once
    }
    sourceSets { getByName("main") { setSrcDirs(listOf(layout.buildDirectory.dir("helper"))) } }
}
tasks.matching { it.name.contains("Python") }.configureEach { dependsOn(helper) }
