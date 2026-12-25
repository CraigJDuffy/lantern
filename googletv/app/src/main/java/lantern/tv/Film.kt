package lantern.tv

import android.app.ActivityManager
import android.content.Context
import android.hardware.display.DisplayManager
import android.media.AudioFormat
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.Surface
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.widget.FrameLayout
import androidx.annotation.OptIn
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.Format
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.Tracks
import androidx.media3.common.VideoSize
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DataSource
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.DecoderReuseEvaluation
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.SeekParameters
import androidx.media3.exoplayer.analytics.AnalyticsListener
import androidx.media3.exoplayer.audio.AudioCapabilities
import androidx.media3.exoplayer.audio.AudioSink
import androidx.media3.exoplayer.audio.DefaultAudioSink
import androidx.media3.exoplayer.hls.HlsMediaSource
import androidx.media3.exoplayer.mediacodec.MediaCodecUtil
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.source.ProgressiveMediaSource
import androidx.media3.extractor.DefaultExtractorsFactory
import androidx.media3.extractor.DiscardingTrackOutput
import androidx.media3.extractor.Extractor
import androidx.media3.extractor.ExtractorOutput
import androidx.media3.extractor.ExtractorsFactory
import androidx.media3.extractor.ForwardingExtractor
import androidx.media3.extractor.ForwardingExtractorOutput
import androidx.media3.extractor.ForwardingTrackOutput
import androidx.media3.extractor.TrackOutput
import androidx.media3.extractor.mkv.MatroskaExtractor
import androidx.media3.extractor.text.SubtitleParser
import androidx.media3.session.MediaSession
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.abs
import kotlin.math.roundToInt

/**
 * The film: Android's player (ExoPlayer) on the layer behind the pages. The pages tell it what to do, see Page, and everything that happens is told to them, see `news`; web/tv.js makes
 * something like a <video> of that. Subtitles aren't its business: the pages draw them.
 */
@OptIn(UnstableApi::class)
class Film(private val main: Main, private val screen: SurfaceView, private val tell: (JSONObject) -> Unit) {
    private var no = 0; private var url = ""; private var how = JSONObject()      // what the pages want to see. `no` comes back with every piece of news: some of it may be about the last film
    private var player: ExoPlayer? = null; private var session: MediaSession? = null
    private var wants = false                                              // to be playing
    private var at = 0L; private var asleep = false                        // Lantern is not in front: there is no player, and it goes on from here
    private var told = false                                               // the pages know its length and its tracks
    private var jumping = false; private var hold = false
    private var plain = false; private var trouble = ""                    // the sound is decoded here instead of being passed on: because it is set like that, or because the TV couldn't with this film after all
    private var fps = 0f; private var shape = 0f
    private var picture = ""; private var sound = ""; private var out = ""
    @Volatile private var sounds: List<String>? = null                     // of an MKV: the numbers of all its sound tracks, in their order
    private val later = Handler(Looper.getMainLooper())

    init {
        screen.holder.addCallback(object : SurfaceHolder.Callback {
            override fun surfaceCreated(h: SurfaceHolder) = match()
            override fun surfaceChanged(h: SurfaceHolder, f: Int, w: Int, hh: Int) {}
            override fun surfaceDestroyed(h: SurfaceHolder) {}
        })
    }

    /* ---- what the pages want ---- */
    fun open(no: Int, url: String, how: JSONObject) {
        this.no = no; this.url = url; this.how = how; asleep = false; wants = false
        val p = how.optBoolean("plain"); if (p != plain || (trouble.isNotEmpty() && trouble != url)) { plain = p; trouble = ""; release() }
        start((how.optDouble("at", 0.0) * 1000).toLong())
    }
    fun close() {
        url = ""; asleep = false; wants = false; endHold()
        player?.run { stop(); clearMediaItems() }
        session?.release(); session = null
        screen.visibility = View.GONE; main.awake(false)
    }
    fun play(on: Boolean) { wants = on; if (!hold) player?.playWhenReady = on }
    fun seek(ms: Long) { at = ms; val p = player ?: return; jumping = true; p.seekTo(ms) }
    fun audio(i: Int) { val p = player ?: return; val g = all(p.currentTracks).getOrNull(i) ?: return; how.put("track", i); choose(p, g) }

    /** Lantern isn't in front any more: whatever is now needs the decoders. The place is kept. */
    fun sleep() { val p = player; if (p != null && url.isNotEmpty()) { at = p.currentPosition; asleep = true }; wants = false; release(); main.awake(false) }
    fun wake() { if (asleep) { asleep = false; start(at) } }

    fun release() {
        endHold(); later.removeCallbacks(tick)
        session?.release(); session = null; player?.release(); player = null
        screen.visibility = View.GONE
    }

    /* ---- the player ---- */
    private fun start(from: Long) {
        told = false; jumping = false; sounds = null; picture = ""; sound = ""; out = ""; at = from; fps = how.optDouble("fps", 0.0).toFloat()
        val p = player ?: build().also { player = it }
        if (session == null) session = MediaSession.Builder(main, p).build()      // for the pause button of a phone, and "Hey Google, pause"
        screen.visibility = View.VISIBLE; match()
        p.trackSelectionParameters = p.trackSelectionParameters.buildUpon().clearOverrides().build()
        p.setMediaSource(source(), from); p.playWhenReady = wants && !hold; p.prepare()
    }

    private fun build(): ExoPlayer {
        val here = plain || trouble.isNotEmpty()
        val renderers = object : DefaultRenderersFactory(main) {
            @Suppress("DEPRECATION")
            override fun buildAudioSink(c: Context, float: Boolean, params: Boolean): AudioSink? =
                if (here) DefaultAudioSink.Builder().setAudioCapabilities(AudioCapabilities.DEFAULT_AUDIO_CAPABILITIES).build() else super.buildAudioSink(c, float, params)
        }.setExtensionRendererMode(DefaultRenderersFactory.EXTENSION_RENDERER_MODE_ON).setEnableDecoderFallback(true)      // FFmpeg decodes what the TV can neither pass on nor decode
        val m = main.getSystemService(ActivityManager::class.java); val ram = ActivityManager.MemoryInfo().also { m.getMemoryInfo(it) }.totalMem shr 20
        val most = if (m.isLowRamDevice) 32 else minOf(m.largeMemoryClass * 2 / 5, (ram / 12).toInt()).coerceIn(48, 200)       // megabytes
        val load = DefaultLoadControl.Builder().setBufferDurationsMs(30_000, 180_000, 1_200, 3_000).setTargetBufferBytes(most shl 20).setPrioritizeTimeOverSizeThresholds(false).build()      // a short break in the connection goes unnoticed
        val p = ExoPlayer.Builder(main, renderers).setLoadControl(load).setSeekParameters(SeekParameters(1_000_000, 500_000)).setHandleAudioBecomingNoisy(true)
            .setAudioAttributes(AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_MOVIE).build(), true)
            .setVideoChangeFrameRateStrategy(C.VIDEO_CHANGE_FRAME_RATE_STRATEGY_OFF).build()                          // see match()
        p.trackSelectionParameters = p.trackSelectionParameters.buildUpon().setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true).build()
        p.setVideoSurfaceView(screen); p.addListener(ears); p.addAnalyticsListener(facts)
        return p
    }

    private fun source(): MediaSource {
        val u = Uri.parse(url); val plainUrl = u.buildUpon().encodedAuthority((u.encodedAuthority ?: "").substringAfterLast('@')).build()        // without the login: that goes to its server, and nowhere else
        val data = Web.Factory("Lantern/" + BuildConfig.VERSION_NAME, plainUrl, u.userInfo)
        val item = MediaItem.Builder().setUri(plainUrl).setMediaMetadata(MediaMetadata.Builder().setTitle(how.optString("title")).setArtist(how.optString("sub"))
            .setArtworkUri(how.optString("pic").takeIf { it.isNotEmpty() }?.let(Uri::parse)).build()).build()
        return if (u.path.orEmpty().endsWith(".m3u8")) HlsMediaSource.Factory(data).setLoadErrorHandlingPolicy(Patience()).createMediaSource(item)
            else ProgressiveMediaSource.Factory(data as DataSource.Factory, Readers(main) { sounds = it }).setLoadErrorHandlingPolicy(Patience()).createMediaSource(item)
    }

    /* ---- what happens ---- */
    private val ears = object : Player.Listener {
        override fun onTracksChanged(t: Tracks) { if (!t.isEmpty) tracks(t) }
        override fun onVideoSizeChanged(s: VideoSize) { if (s.height > 0) { fit(s.width * s.pixelWidthHeightRatio / s.height); news("size") { put("w", s.width).put("h", s.height) } } }
        override fun onRenderedFirstFrame() = news("first")
        override fun onIsPlayingChanged(on: Boolean) { news(if (on) "go" else "time"); later.removeCallbacks(tick); if (on) later.postDelayed(tick, 250) }
        override fun onPlayWhenReadyChanged(on: Boolean, why: Int) { stay(); if (!hold && on != wants) { wants = on; news("paused") { put("paused", !on) } } }      // the TV did that, or a phone
        override fun onPlaybackStateChanged(s: Int) {
            stay()
            when (s) {
                Player.STATE_BUFFERING -> if (told) news("wait")
                Player.STATE_READY -> { if (jumping) { jumping = false; news("jumped") }; news("go") }
                Player.STATE_ENDED -> { jumping = false; news("end") }
                else -> {}
            }
        }
        override fun onPlayerError(e: PlaybackException) {
            val p = player ?: return; android.util.Log.w("Lantern", "the film stopped: ${e.errorCodeName}", e)
            if (e.errorCode in 5000..5999 && !plain && trouble.isEmpty()) { trouble = url; val t = p.currentPosition; release(); start(t); return }                    // it said it could pass this sound on, but it can't
            news("error") { put("code", when (e.errorCode) { in 2000..2999 -> 2; in 3000..3999 -> 4; else -> 3 }).put("text", e.errorCodeName) }
        }
    }
    private val facts = object : AnalyticsListener {                       // for the stats
        override fun onVideoDecoderInitialized(e: AnalyticsListener.EventTime, name: String, at: Long, took: Long) { picture = name; more() }
        override fun onAudioDecoderInitialized(e: AnalyticsListener.EventTime, name: String, at: Long, took: Long) { sound = name; more() }
        override fun onAudioInputFormatChanged(e: AnalyticsListener.EventTime, f: Format, d: DecoderReuseEvaluation?) { if (f.sampleMimeType == MimeTypes.AUDIO_RAW) { sound = ""; more() } }       // nothing to decode
        override fun onAudioTrackInitialized(e: AnalyticsListener.EventTime, c: AudioSink.AudioTrackConfig) {
            val pcm = c.encoding in listOf(C.ENCODING_PCM_16BIT, C.ENCODING_PCM_24BIT, C.ENCODING_PCM_32BIT, C.ENCODING_PCM_FLOAT)
            if (!pcm) sound = ""
            out = if (pcm) "PCM " + when (val n = Integer.bitCount(c.channelConfig)) { 1 -> "mono"; 2 -> "stereo"; 6 -> "5.1"; 8 -> "7.1"; else -> "$n channels" } else PASSED[c.encoding] ?: "passed on"
            more()
        }
    }
    private fun more() = news("facts") { put("more", JSONObject().put("video", picture).put("audio", sound).put("out", out)) }
    private val tick = object : Runnable { override fun run() { if (player?.isPlaying == true) { news("time"); later.postDelayed(this, 250) } } }
    private fun stay() = main.awake(player?.run { playWhenReady && (playbackState == Player.STATE_BUFFERING || playbackState == Player.STATE_READY) } == true)

    private fun news(what: String, add: JSONObject.() -> Unit = {}) {
        val p = player ?: return
        val x = JSONObject().put("no", no).put("what", what).put("pos", p.currentPosition / 1000.0).put("runs", p.isPlaying).put("buf", p.bufferedPosition / 1000.0)
        if (p.duration > 0) x.put("dur", p.duration / 1000.0)
        p.videoDecoderCounters?.let { x.put("shown", it.renderedOutputBufferCount).put("dropped", it.droppedBufferCount) }
        tell(x.apply(add))
    }

    /* ---- the sound tracks ---- */
    /** All of them in the order of the file; null for one that nothing here can play. */
    private fun all(t: Tracks): List<Tracks.Group?> {
        val g = t.groups.filter { it.type == C.TRACK_TYPE_AUDIO }.sortedBy { it.mediaTrackGroup.id.toIntOrNull() ?: 0 }
        return sounds?.map { n -> g.firstOrNull { it.getTrackFormat(0).id == n } } ?: g
    }
    private fun choose(p: Player, g: Tracks.Group) { p.trackSelectionParameters = p.trackSelectionParameters.buildUpon().setOverrideForType(TrackSelectionOverride(g.mediaTrackGroup, 0)).build() }
    private fun tracks(t: Tracks) {
        val p = player ?: return; val list = all(t); val want = list.getOrNull(how.optInt("track", 0)); var on = list.indexOfFirst { it?.isSelected == true }
        if (!told && want != null && want.isSupported && !want.isSelected) { on = list.indexOf(want); choose(p, want) }
        val v = t.groups.firstOrNull { it.type == C.TRACK_TYPE_VIDEO }?.getTrackFormat(0)
        if (v != null && v.height > 0) fit(v.width * v.pixelWidthHeightRatio / v.height)
        if (fps <= 0 && v != null && v.frameRate > 0) { fps = v.frameRate; match() }
        val first = !told; told = true
        news(if (first) "meta" else "tracks") {
            if (v != null) put("w", v.width).put("h", v.height)
            put("on", on).put("audio", JSONArray(list.map { JSONObject().put("lang", it?.getTrackFormat(0)?.language ?: "").put("label", it?.getTrackFormat(0)?.label ?: "") }))
        }
    }

    /* ---- the screen ---- */
    private fun fit(ratio: Float) {
        if (ratio == shape) return
        val all = screen.parent as View; val w = all.width; val h = all.height; if (w == 0 || ratio <= 0) return
        shape = ratio; val wide = ratio * h > w
        screen.layoutParams = if (abs(ratio * h / w - 1) < 0.004) FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT, Gravity.CENTER)
            else FrameLayout.LayoutParams(if (wide) w else (h * ratio).roundToInt(), if (wide) (w / ratio).roundToInt() else h, Gravity.CENTER)
    }

    /** 24 pictures a second on a screen that shows 60 judder. The screen changes to the film's rate, if the TV's settings allow that ("Match content frame rate"); while it does, the film waits. */
    private fun match() {
        if (Build.VERSION.SDK_INT < 31 || fps < 10 || !screen.holder.surface.isValid) return
        val dm = main.getSystemService(DisplayManager::class.java); val allowed = dm.matchContentFrameRateUserPreference; val d = screen.display ?: return
        if (allowed == DisplayManager.MATCH_CONTENT_FRAMERATE_NEVER) return
        val always = allowed == DisplayManager.MATCH_CONTENT_FRAMERATE_ALWAYS
        try { screen.holder.surface.setFrameRate(fps, Surface.FRAME_RATE_COMPATIBILITY_FIXED_SOURCE, if (always) Surface.CHANGE_FRAME_RATE_ALWAYS else Surface.CHANGE_FRAME_RATE_ONLY_IF_SEAMLESS) }
        catch (_: RuntimeException) { return }
        if (!always || hold || suits(d.refreshRate) || d.supportedModes.none { it.physicalWidth == d.mode.physicalWidth && it.physicalHeight == d.mode.physicalHeight && suits(it.refreshRate) }) return
        hold = true; player?.playWhenReady = false
        dm.registerDisplayListener(change, later); later.postDelayed(goOn, 3000)
    }
    private fun suits(hz: Float): Boolean { val n = hz / fps; return n > 0.99f && abs(n - n.roundToInt()) < 0.005f * n }
    private val goOn = Runnable { endHold() }
    private val change = object : DisplayManager.DisplayListener {
        override fun onDisplayAdded(id: Int) {}
        override fun onDisplayRemoved(id: Int) {}
        override fun onDisplayChanged(id: Int) { if (hold && suits(screen.display?.refreshRate ?: 0f)) { later.removeCallbacks(goOn); later.postDelayed(goOn, 1000) } }       // a TV takes a moment to show a picture again
    }
    private fun endHold() {
        if (!hold) return
        hold = false; later.removeCallbacks(goOn); main.getSystemService(DisplayManager::class.java).unregisterDisplayListener(change)
        if (wants) player?.playWhenReady = true
    }

    private companion object {
        val PASSED = mapOf(C.ENCODING_AC3 to "Dolby Digital", C.ENCODING_E_AC3 to "Dolby Digital Plus", C.ENCODING_E_AC3_JOC to "Dolby Digital Plus with Atmos", C.ENCODING_DOLBY_TRUEHD to "Dolby TrueHD",
            C.ENCODING_DTS to "DTS", C.ENCODING_DTS_HD to "DTS-HD", AudioFormat.ENCODING_DTS_HD_MA to "DTS-HD MA", C.ENCODING_DTS_UHD_P2 to "DTS:X")
    }
}

/* ---------- reading a file ----------
   Android's own readers, with a few differences: subtitles are left out, because they come by way of the helper and would only take up memory here; and Dolby Vision of a UHD Blu-ray (profile 7),
   which hardly any TV can decode, is shown as the HDR10 that it is as well. */
@OptIn(UnstableApi::class)
private class Readers(private val c: Context, private val sounds: (List<String>) -> Unit) : ExtractorsFactory {
    override fun createExtractors() = createExtractors(Uri.EMPTY, emptyMap())
    override fun createExtractors(uri: Uri, headers: Map<String, List<String>>): Array<Extractor> =
        DefaultExtractorsFactory().createExtractors(uri, headers).map { e -> Reader(c, if (e is MatroskaExtractor) Mkv(sounds) else e) }.toTypedArray()

    private class Reader(private val c: Context, e: Extractor) : ForwardingExtractor(e) { override fun init(o: ExtractorOutput) = super.init(Out(c, o)) }

    private class Out(private val c: Context, o: ExtractorOutput) : ForwardingExtractorOutput(o) {
        override fun track(id: Int, type: Int): TrackOutput = when (type) { C.TRACK_TYPE_TEXT, C.TRACK_TYPE_METADATA -> DiscardingTrackOutput(); C.TRACK_TYPE_VIDEO -> Picture(c, super.track(id, type)); else -> super.track(id, type) }
    }

    private class Picture(private val c: Context, t: TrackOutput) : ForwardingTrackOutput(t) {
        override fun format(f: Format) = super.format(if (f.sampleMimeType == MimeTypes.VIDEO_DOLBY_VISION && Regex("dv(he|h1)\\.07").containsMatchIn(f.codecs.orEmpty()) && !shows(f)) f.buildUpon().setSampleMimeType(MimeTypes.VIDEO_H265).setCodecs(null).build() else f)
        private fun shows(f: Format) = try { MediaCodecUtil.getDecoderInfos(MimeTypes.VIDEO_DOLBY_VISION, false, false).any { it.isFormatSupported(c, f) } } catch (_: MediaCodecUtil.DecoderQueryException) { false }
    }

    /** MKV. Android's reader gives up on a file whose subtitles are packed, which many are, and it says nothing about sound tracks that it doesn't know. */
    private class Mkv(private val sounds: (List<String>) -> Unit) : MatroskaExtractor(SubtitleParser.Factory.UNSUPPORTED, FLAG_EMIT_RAW_SUBTITLE_DATA) {
        private val found = ArrayList<String>()
        override fun integerElement(id: Int, value: Long) { if (id != PACKED || value != 0L || getCurrentTrack(id).type != C.TRACK_TYPE_TEXT) super.integerElement(id, value) }
        override fun endMasterElement(id: Int) {
            if (id == TRACK) getCurrentTrack(id).let { if (it.type == C.TRACK_TYPE_AUDIO) { found += it.number.toString(); sounds(found.toList()) } }
            super.endMasterElement(id)
        }
        private companion object { const val PACKED = 0x4254; const val TRACK = 0xAE }
    }
}
