package lantern.tv

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.hardware.display.DisplayManager
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.net.Uri
import android.os.Build
import android.view.Display
import android.webkit.JavascriptInterface
import androidx.annotation.OptIn
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MimeTypes
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.audio.AudioCapabilities
import androidx.media3.exoplayer.mediacodec.MediaCodecUtil
import org.json.JSONArray
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import kotlin.concurrent.thread

/** What the pages can ask of the TV. They know it as `LanternTV`, see web/tv.js. All of this is called on a thread of the WebView's. */
@OptIn(UnstableApi::class)
class Page(private val main: Main) {
    private fun ui(f: () -> Unit) = main.runOnUiThread { if (!main.isDestroyed) f() }

    @JavascriptInterface fun home() = Main.HELPER
    @JavascriptInterface fun helper() = ui { main.helper() }
    @JavascriptInterface fun wanted() = main.wanted().let { if (it.isEmpty()) "" else JSONObject().put("contentTarget", it).toString() }
    @JavascriptInterface fun leave() = ui { try { main.startActivity(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) } catch (_: ActivityNotFoundException) { main.moveTaskToBack(true) } }        // not to the app before it, which may be YouTube with a trailer
    @JavascriptInterface fun typing(on: Boolean) = ui { main.typing(on) }

    /* ---- the film ---- */
    @JavascriptInterface fun open(no: Int, url: String, how: String) = ui { main.film.open(no, url, JSONObject(how)) }
    @JavascriptInterface fun close() = ui { main.film.close() }
    @JavascriptInterface fun play() = ui { main.film.play(true) }
    @JavascriptInterface fun pause() = ui { main.film.play(false) }
    @JavascriptInterface fun seek(ms: Double) = ui { main.film.seek(ms.toLong()) }
    @JavascriptInterface fun audio(i: Int) = ui { main.film.audio(i) }

    /* ---- the TV ---- */
    @JavascriptInterface fun facts(): String {
        val d = main.getSystemService(DisplayManager::class.java).getDisplay(Display.DEFAULT_DISPLAY)
        @Suppress("DEPRECATION") val hdr = (if (Build.VERSION.SDK_INT >= 34) d.mode.supportedHdrTypes else d.hdrCapabilities?.supportedHdrTypes) ?: IntArray(0)
        val dv = try { MediaCodecUtil.getDecoderInfo(MimeTypes.VIDEO_DOLBY_VISION, false, false) != null } catch (_: MediaCodecUtil.DecoderQueryException) { false }
        val able = AudioCapabilities.getCapabilities(main, AudioAttributes.DEFAULT, null); val am = main.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        val usual = AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_MOVIE).build().platformAudioAttributes
        val to = if (Build.VERSION.SDK_INT >= 33) am.getAudioDevicesForAttributes(usual).map { it.type } else am.getDevices(AudioManager.GET_DEVICES_OUTPUTS).map { it.type }.sortedBy { ORDER.indexOf(it).let { n -> if (n < 0) 99 else n } }
        val out = to.firstOrNull() ?: AudioDeviceInfo.TYPE_BUILTIN_SPEAKER
        return JSONObject()
            .put("picture", JSONArray(listOf(Display.HdrCapabilities.HDR_TYPE_DOLBY_VISION to "Dolby Vision", Display.HdrCapabilities.HDR_TYPE_HDR10_PLUS to "HDR10+", Display.HdrCapabilities.HDR_TYPE_HDR10 to "HDR10", Display.HdrCapabilities.HDR_TYPE_HLG to "HLG")
                .filter { (t, _) -> t in hdr && (dv || t != Display.HdrCapabilities.HDR_TYPE_DOLBY_VISION) }.map { it.second }))
            .put("sound", JSONArray(listOf(C.ENCODING_AC3 to "Dolby Digital", C.ENCODING_E_AC3 to "Digital Plus", C.ENCODING_E_AC3_JOC to "Atmos", C.ENCODING_DOLBY_TRUEHD to "TrueHD", C.ENCODING_DTS to "DTS", C.ENCODING_DTS_HD to "DTS-HD")
                .filter { (e, _) -> able.supportsEncoding(e) }.map { it.second }))
            .put("out", if (out == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER) "tv_speaker" else "other").put("name", when (out) {
                AudioDeviceInfo.TYPE_BUILTIN_SPEAKER -> "TV speakers"; AudioDeviceInfo.TYPE_HDMI -> "HDMI"; AudioDeviceInfo.TYPE_HDMI_ARC -> "HDMI ARC"; AudioDeviceInfo.TYPE_HDMI_EARC -> "HDMI eARC"
                AudioDeviceInfo.TYPE_BLUETOOTH_A2DP, AudioDeviceInfo.TYPE_BLUETOOTH_SCO, AudioDeviceInfo.TYPE_BLE_HEADSET, AudioDeviceInfo.TYPE_BLE_SPEAKER -> "Bluetooth"
                AudioDeviceInfo.TYPE_LINE_DIGITAL -> "Optical"; AudioDeviceInfo.TYPE_WIRED_HEADPHONES, AudioDeviceInfo.TYPE_WIRED_HEADSET -> "Headphones"; AudioDeviceInfo.TYPE_LINE_ANALOG -> "Line out"
                AudioDeviceInfo.TYPE_USB_DEVICE, AudioDeviceInfo.TYPE_USB_HEADSET -> "USB"; else -> "" })
            .toString()
    }

    /** A trailer, in the TV's YouTube app. */
    @JavascriptInterface fun trailer(key: String): Boolean {
        if (!Regex("[\\w-]{5,20}").matches(key)) return false
        val i = Intent(Intent.ACTION_VIEW, Uri.parse("https://www.youtube.com/watch?v=$key"))
        for (app in listOf("com.google.android.youtube.tv", null)) try { main.startActivity(i.setPackage(app)); return true } catch (_: ActivityNotFoundException) {}
        return false
    }

    @JavascriptInterface fun cards(list: String) = Cards.show(main.applicationContext, JSONArray(list))

    /** Wakes a computer: a packet with its network address sixteen times over, to everybody at home. */
    @JavascriptInterface fun wake(mac: String): Boolean {
        if (!Regex("[0-9a-fA-F]{12}").matches(mac)) return false
        val one = mac.chunked(2).map { it.toInt(16).toByte() }.toByteArray(); var all = ByteArray(6) { -1 }
        repeat(16) { all += one }
        thread { try { DatagramSocket().use { s -> s.broadcast = true; repeat(3) { s.send(DatagramPacket(all, all.size, InetAddress.getByName("255.255.255.255"), 9)) } } } catch (_: java.io.IOException) {} }
        return true
    }

    private companion object {                                             // what is connected is rather what is used, before Android 13 tells
        val ORDER = listOf(AudioDeviceInfo.TYPE_BLUETOOTH_A2DP, AudioDeviceInfo.TYPE_HDMI_EARC, AudioDeviceInfo.TYPE_HDMI_ARC, AudioDeviceInfo.TYPE_HDMI, AudioDeviceInfo.TYPE_BUILTIN_SPEAKER)
    }
}
