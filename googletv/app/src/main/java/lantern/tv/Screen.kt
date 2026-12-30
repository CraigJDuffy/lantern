package lantern.tv

import android.hardware.display.DisplayManager
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.Display
import android.view.Surface
import kotlin.math.abs
import kotlin.math.roundToInt

/** Where the picture goes: the screen of the TV itself or, if this is a box like the Chromecast with Google TV, the one at the other end of its HDMI cable. */
class Screen(private val main: Main, private val go: () -> Unit) {
    private val dm = main.getSystemService(DisplayManager::class.java); private val am = main.getSystemService(AudioManager::class.java)
    private val d: Display get() = dm.getDisplay(Display.DEFAULT_DISPLAY)
    private val later = Handler(Looper.getMainLooper())
    private var fps = 0f
    private var asked = 0L; private var old = 0; private var since = 0L    // for another rate: when, which mode it was then, and since when that is over

    /** The sound leaves through HDMI as well, so this is a box. (A TV with a receiver says ARC or eARC.) Without a TV that is on there is nothing to be seen of that, so once is enough. */
    val box: Boolean get() { if (!seen) seen = hdmi(); return seen }
    @Volatile private var seen = false
    private fun hdmi() = am.getDevices(AudioManager.GET_DEVICES_OUTPUTS).any { it.type == AudioDeviceInfo.TYPE_HDMI }

    /** Can it show Dolby Vision, HDR10+ …? See Display.HdrCapabilities. */
    @Suppress("DEPRECATION")
    fun shows(kind: Int) = d.run { (if (Build.VERSION.SDK_INT >= 34) mode.supportedHdrTypes else hdrCapabilities?.supportedHdrTypes)?.contains(kind) == true }

    /* ---- 24 pictures a second ----
       On a screen that shows 60 they judder. So it changes to the film's own rate, if the settings of the TV or the box allow that ("Match content frame rate"). It is asked for by way of the window
       and not of the film's surface, which counts for nothing before there is a picture on it: then the change would come in the middle of the first scene. */
    private val wish get() = if (Build.VERSION.SDK_INT < 31) DisplayManager.MATCH_CONTENT_FRAMERATE_UNKNOWN else dm.matchContentFrameRateUserPreference
    val matches get() = wish == DisplayManager.MATCH_CONTENT_FRAMERATE_ALWAYS
    /** How far this is from showing every picture equally long */
    private fun off(hz: Float): Float { val n = hz / fps; return if (n < 0.99f) 1f else abs(n - n.roundToInt()) / n }

    /** True if the film has to wait: for a second or two there is no picture, and on a box no sound either. `go` says when that is over. */
    fun match(f: Float): Boolean {
        stop(); fps = f
        if (f < 10 || !matches) return false
        val now = d.mode
        val best = if (off(now.refreshRate) < NEAR) now else d.supportedModes.filter { it.physicalWidth == now.physicalWidth && it.physicalHeight == now.physicalHeight && off(it.refreshRate) < NEAR }
            .minWithOrNull(compareBy({ (off(it.refreshRate) * 2000).roundToInt() }, { it.refreshRate > 61 }, { -it.refreshRate }))       // 50 rather than 25: the menus are smoother
        val t = SystemClock.elapsedRealtime(); if (want(best?.modeId ?: 0)) asked = t
        if (best === now || t - asked > 3000) return false                 // it is like that already, or it won't
        old = now.modeId; since = 0; later.postDelayed(look, 100)
        return true
    }
    private fun want(id: Int): Boolean { val w = main.window.attributes; if (w.preferredDisplayModeId == id) return false; w.preferredDisplayModeId = id; main.window.attributes = w; return true }
    private val look = object : Runnable {
        override fun run() {
            val t = SystemClock.elapsedRealtime()
            if (since == 0L && d.mode.modeId != old) since = t
            val over = if (since == 0L) t - asked > 3000 else t - since > (if (box) 2200 else 1000) && (!box || hdmi() || t - since > 6000)       // a TV takes a moment to show a picture again
            if (over) go() else later.postDelayed(this, 100)
        }
    }
    fun stop() = later.removeCallbacks(look)
    /** The usual rate again, for the menus */
    fun back() { stop(); fps = 0f; want(0) }

    /** Some screens can change without anybody noticing. For those Android wants to know it from the surface. */
    fun tell(s: Surface) {
        if (Build.VERSION.SDK_INT < 31 || fps < 10 || !s.isValid || wish == DisplayManager.MATCH_CONTENT_FRAMERATE_NEVER) return
        try { s.setFrameRate(fps, Surface.FRAME_RATE_COMPATIBILITY_FIXED_SOURCE, Surface.CHANGE_FRAME_RATE_ONLY_IF_SEAMLESS) } catch (_: RuntimeException) {}
    }

    private companion object { const val NEAR = 0.005f }
}
