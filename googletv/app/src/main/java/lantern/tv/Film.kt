package lantern.tv

import android.app.ActivityManager
import android.content.Context
import android.media.AudioFormat
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.Display
import android.view.Gravity
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.widget.FrameLayout
import androidx.annotation.OptIn
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.DataReader
import androidx.media3.common.Format
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.Tracks
import androidx.media3.common.VideoSize
import androidx.media3.common.util.ParsableByteArray
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DataSource
import androidx.media3.exoplayer.DecoderReuseEvaluation
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.Renderer
import androidx.media3.exoplayer.SeekParameters
import androidx.media3.exoplayer.analytics.AnalyticsListener
import androidx.media3.exoplayer.audio.AudioCapabilities
import androidx.media3.exoplayer.audio.AudioSink
import androidx.media3.exoplayer.audio.DefaultAudioSink
import androidx.media3.exoplayer.audio.ForwardingAudioSink
import androidx.media3.exoplayer.hls.HlsMediaSource
import androidx.media3.exoplayer.mediacodec.MediaCodecSelector
import androidx.media3.exoplayer.mediacodec.MediaCodecUtil
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.source.ProgressiveMediaSource
import androidx.media3.exoplayer.trackselection.DefaultTrackSelector
import androidx.media3.exoplayer.video.MediaCodecVideoRenderer
import androidx.media3.exoplayer.video.VideoRendererEventListener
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
import java.io.EOFException
import java.nio.ByteBuffer
import kotlin.math.abs
import kotlin.math.roundToInt
import org.json.JSONArray
import org.json.JSONObject

/**
 * The film: Android's player (ExoPlayer) on the layer behind the pages. The pages tell it what to do, see Page, and everything that happens is told to them, see `news`; web/tv.js makes
 * something like a <video> of that. Subtitles aren't its business: the pages draw them.
 */
@OptIn(UnstableApi::class)
class Film(private val main: Main, private val view: SurfaceView, private val tell: (JSONObject) -> Unit) {
    val screen = Screen(main, ::go)
    private var no = 0; private var url = ""; private var how = JSONObject()      // what the pages want to see. `no` comes back with every piece of news: some of it may be about the last film
    private var player: ExoPlayer? = null; private var session: MediaSession? = null; private var eyes: Eyes? = null
    private var wants = false                                              // to be playing
    private var at = 0L; private var asleep = false                        // Lantern is not in front: there is no player, and it goes on from here
    private var told = false                                               // the pages know its length and its tracks
    private var jumping = false; private var hold = false                  // hold: the film waits for the screen
    private var plain = false; private var trouble = ""                    // the sound is decoded here instead of being passed on: because it is set like that, or because the TV couldn't with this film after all
    private var waited = ""                                                // the film that it was tried with a second time to pass on the sound
    private var again = 0; private var bare = ""                           // how often it had to start afresh because the picture stood still; the film whose Dolby Vision is left out because that didn't help
    private var shown = 0; private var moved = 0L                          // pictures so far, and when the last one came
    private var large = ""                                                 // the film that has been refused because of its size. Whoever insists may see for himself
    private var fps = 0f; private var shape = 0f
    private var picture = ""; private var sound = ""; private var out = ""
    @Volatile private var sounds: List<String>? = null                     // of an MKV: the numbers of all its sound tracks, in their order
    private val later = Handler(Looper.getMainLooper())

    init {
        view.holder.addCallback(object : SurfaceHolder.Callback {
            override fun surfaceCreated(h: SurfaceHolder) = screen.tell(h.surface)
            override fun surfaceChanged(h: SurfaceHolder, f: Int, w: Int, hh: Int) {}
            override fun surfaceDestroyed(h: SurfaceHolder) {}
        })
    }

    /* ---- what the pages want ---- */
    fun open(no: Int, url: String, how: JSONObject) {
        this.no = no; this.url = url; this.how = how; asleep = false; wants = false; again = 0
        val p = how.optBoolean("plain"); if (p != plain || (trouble.isNotEmpty() && trouble != url)) { plain = p; trouble = ""; release() }
        start((how.optDouble("at", 0.0) * 1000).toLong())
    }
    fun close() {
        url = ""; asleep = false; wants = false; hold = false; screen.stop()
        player?.run { stop(); clearMediaItems() }
        session?.release(); session = null
        view.visibility = View.GONE; main.awake(false)
    }
    /** The pages have closed the player, or opened it. Between two episodes they don't, so the screen needn't change twice. */
    fun watching(on: Boolean) { if (!on) screen.back() }
    fun play(on: Boolean) {
        if (on && !wants && told && !hold) match()                         // the TV may have been off meanwhile, or on another input
        wants = on; if (!hold) player?.playWhenReady = on
    }
    fun seek(ms: Long) { at = ms; val p = player ?: return; jumping = true; p.seekTo(ms) }
    fun audio(i: Int) { val p = player ?: return; val g = all(p.currentTracks).getOrNull(i) ?: return; how.put("track", i); choose(p, g) }

    /** Lantern isn't in front any more: whatever is now needs the decoders. The place is kept. */
    fun sleep() { val p = player; if (p != null && url.isNotEmpty()) { at = p.currentPosition; asleep = true }; wants = false; release(); screen.back(); main.awake(false) }
    fun wake() { if (asleep) { asleep = false; start(at) } }

    fun release() {
        hold = false; screen.stop(); later.removeCallbacksAndMessages(null)
        val p = player; player = null; eyes = null                         // first: a decoder that is stuck complains when it is let go
        session?.release(); session = null; p?.release()
        view.visibility = View.GONE
    }

    /* ---- the player ---- */
    private fun start(from: Long) {
        told = false; jumping = false; sounds = null; picture = ""; sound = ""; out = ""; at = from; fps = how.optDouble("fps", 0.0).toFloat()
        val p = player ?: build().also { player = it }
        if (session == null) session = MediaSession.Builder(main, p).build()      // for the pause button of a phone, and "Hey Google, pause"
        view.visibility = View.VISIBLE; hold = false; match()
        p.trackSelectionParameters = p.trackSelectionParameters.buildUpon().clearOverrides().build()
        p.setMediaSource(source(), from); p.playWhenReady = wants && !hold
        if (!hold || !screen.box) p.prepare()                              // while HDMI changes, nobody seems to be there who takes Dolby Atmos
    }
    private fun match() { if (screen.match(fps)) { hold = true; player?.playWhenReady = false }; screen.tell(view.holder.surface) }
    private fun go() { hold = false; val p = player ?: return; if (p.playbackState == Player.STATE_IDLE && url.isNotEmpty()) p.prepare(); p.playWhenReady = wants }

    private fun build(): ExoPlayer {
        val here = plain || trouble.isNotEmpty()
        val renderers = object : DefaultRenderersFactory(main) {
            @Suppress("DEPRECATION")
            override fun buildAudioSink(c: Context, float: Boolean, params: Boolean): AudioSink? =
                if (here) DefaultAudioSink.Builder().setAudioCapabilities(AudioCapabilities.DEFAULT_AUDIO_CAPABILITIES).build() else super.buildAudioSink(c, float, params)?.let(::Passing)
            override fun buildVideoRenderers(c: Context, mode: Int, s: MediaCodecSelector, other: Boolean, h: Handler, l: VideoRendererEventListener, join: Long, out: ArrayList<Renderer>) {
                out += Eyes(MediaCodecVideoRenderer.Builder(c).setCodecAdapterFactory { Safe(codecAdapterFactory.createAdapter(it)) }.setMediaCodecSelector(s).setEnableDecoderFallback(other).setAllowedJoiningTimeMs(join)
                    .setEventHandler(h).setEventListener(l).setMaxDroppedFramesToNotify(MAX_DROPPED_VIDEO_FRAME_COUNT_TO_NOTIFY)) { fps }.also { eyes = it }
            }
        }.setExtensionRendererMode(DefaultRenderersFactory.EXTENSION_RENDERER_MODE_ON).setEnableDecoderFallback(true)      // FFmpeg decodes what the TV can neither pass on nor decode
        val load = DefaultLoadControl.Builder().setBufferDurationsMs(30_000, 180_000, 1_200, 3_000).setTargetBufferBytes(most shl 20).setPrioritizeTimeOverSizeThresholds(false).build()      // a short break in the connection goes unnoticed
        val tracks = DefaultTrackSelector(main, DefaultTrackSelector.Parameters.Builder().setAllowInvalidateSelectionsOnRendererCapabilitiesChange(true).build())       // headphones, a receiver: what can be passed on may change during a film
        val p = ExoPlayer.Builder(main, renderers).setTrackSelector(tracks).setLoadControl(load).setSeekParameters(SeekParameters(1_000_000, 500_000)).setHandleAudioBecomingNoisy(true)
            .setAudioAttributes(AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_MOVIE).build(), true)
            .setVideoChangeFrameRateStrategy(C.VIDEO_CHANGE_FRAME_RATE_STRATEGY_OFF).build()                          // see Screen
        p.trackSelectionParameters = p.trackSelectionParameters.buildUpon().setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true).build()
        p.setVideoSurfaceView(view); p.addListener(ears); p.addAnalyticsListener(facts)
        return p
    }
    /** How many megabytes of the film to have in memory. A Chromecast with Google TV has 1.5 or 2 GB for everything: if this takes too much of it, Android is busy making room, and the picture stutters. */
    private val most: Int by lazy {
        val m = main.getSystemService(ActivityManager::class.java); val ram = ActivityManager.MemoryInfo().also { m.getMemoryInfo(it) }.totalMem shr 20
        if (m.isLowRamDevice) 32 else minOf(m.largeMemoryClass * 2 / 5, (ram / 20).toInt()).coerceIn(48, 200)
    }

    /** What goes through to the receiver as it is. Android counts the bytes of that, and after 2^31 of them, which may be an hour of DTS-HD, some TVs lose their place: sound and picture drift apart. So it begins anew before that. */
    private inner class Passing(s: AudioSink) : ForwardingAudioSink(s) {
        private var bytes = 0L; private var count = false
        override fun configure(f: Format, size: Int, map: IntArray?) { count = f.sampleMimeType != MimeTypes.AUDIO_RAW; super.configure(f, size, map) }
        override fun handleBuffer(b: ByteBuffer, at: Long, units: Int): Boolean {
            val n = b.remaining(); val all = super.handleBuffer(b, at, units)
            if (count) { bytes += n - b.remaining(); if (bytes > MANY) { bytes = 0; later.post { player?.run { if (!jumping) seekTo(currentPosition - 50) } } } }
            return all
        }
        override fun flush() { bytes = 0; super.flush() }
        override fun reset() { bytes = 0; super.reset() }
    }

    private fun source(): MediaSource {
        val u = Uri.parse(url); val plainUrl = u.buildUpon().encodedAuthority((u.encodedAuthority ?: "").substringAfterLast('@')).build()        // without the login: that goes to its server, and nowhere else
        val data = Web.Factory("Lantern/" + BuildConfig.VERSION_NAME, plainUrl, u.userInfo)
        val item = MediaItem.Builder().setUri(plainUrl).setMediaMetadata(MediaMetadata.Builder().setTitle(how.optString("title")).setArtist(how.optString("sub"))
            .setArtworkUri(how.optString("pic").takeIf { it.isNotEmpty() }?.let(Uri::parse)).build()).build()
        return if (u.path.orEmpty().endsWith(".m3u8")) HlsMediaSource.Factory(data).setLoadErrorHandlingPolicy(Patience()).createMediaSource(item)
            else ProgressiveMediaSource.Factory(data as DataSource.Factory, Readers(main, screen, url == bare) { sounds = it }).setLoadErrorHandlingPolicy(Patience())
                .setContinueLoadingCheckIntervalBytes((most / 16) shl 20).createMediaSource(item)              // it stops for a moment every time: too often for a UHD Blu-ray at every single megabyte
    }

    /* ---- what happens ---- */
    private val ears = object : Player.Listener {
        override fun onTracksChanged(t: Tracks) { if (!t.isEmpty) tracks(t) }
        override fun onVideoSizeChanged(s: VideoSize) { if (s.height > 0) { fit(s.width * s.pixelWidthHeightRatio / s.height); news("size") { put("w", s.width).put("h", s.height) } } }
        override fun onRenderedFirstFrame() = news("first")
        override fun onIsPlayingChanged(on: Boolean) { news(if (on) "go" else "time"); later.removeCallbacks(tick); if (on) { moved = SystemClock.elapsedRealtime(); later.postDelayed(tick, 250) } }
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
            if (e.errorCode in 5000..5999 && !plain && trouble.isEmpty()) {
                if (hold) return                                           // HDMI is changing. See go()
                if (screen.box && waited != url) { waited = url; later.postDelayed({ if (p === player && p.playbackState == Player.STATE_IDLE) p.prepare() }, 1500); return }      // it also does when the first picture is HDR
                trouble = url; val t = p.currentPosition; release(); start(t); return                                                                                   // it said it could pass this sound on, but it can't
            }
            if (e.errorCode in STUCK && afresh(p)) return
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
    private val tick = object : Runnable { override fun run() { val p = player; if (p?.isPlaying == true) { news("time"); if (!still(p) || !afresh(p)) later.postDelayed(this, 250) } } }

    /** The sound goes on, but there hasn't been a new picture for a while: that happens to some decoders. */
    private fun still(p: ExoPlayer): Boolean {
        val n = p.videoDecoderCounters?.renderedOutputBufferCount ?: return false; val now = SystemClock.elapsedRealtime()
        if (n != shown || eyes?.done == true) { shown = n; moved = now }
        return now - moved > 6000
    }
    /** Everything from the beginning, at the same place. If that doesn't help, without Dolby Vision. */
    private fun afresh(p: ExoPlayer): Boolean {
        if (again > 1) return false
        if (++again == 2) bare = url
        val t = p.currentPosition; android.util.Log.w("Lantern", "the picture is stuck at $t: once more" + if (bare == url) ", without Dolby Vision" else ""); release(); start(t)
        return true
    }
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
        val name = how.optString("title") + how.optString("sub")
        if (v != null && !told && large != name && tooLarge(v)) { large = name; news("error") { put("code", 4).put("text", "size").put("w", v.width).put("h", v.height) }; p.stop(); return }
        if (v != null && v.height > 0) fit(v.width * v.pixelWidthHeightRatio / v.height)
        if (fps <= 0 && v != null && v.frameRate > 0) { fps = v.frameRate; match() }
        val first = !told; told = true
        news(if (first) "meta" else "tracks") {
            if (v != null) put("w", v.width).put("h", v.height)
            put("on", on).put("audio", JSONArray(list.map { JSONObject().put("lang", it?.getTrackFormat(0)?.language ?: "").put("label", it?.getTrackFormat(0)?.label ?: "") }))
        }
    }

    /** 4K on a Chromecast for HD, for example. Android would decode that without the chip that is there for it, at a few pictures a second. */
    private fun tooLarge(f: Format): Boolean {
        val chips = try { MediaCodecUtil.getDecoderInfosSoftMatch(MediaCodecSelector.DEFAULT, f, false, false).filter { it.hardwareAccelerated }.mapNotNull { it.capabilities?.videoCapabilities } } catch (_: MediaCodecUtil.DecoderQueryException) { return false }
        return f.height > 0 && chips.isNotEmpty() && chips.none { f.width <= it.supportedWidths.upper && f.height <= it.supportedHeights.upper }
    }

    /* ---- the screen ---- */
    private fun fit(ratio: Float) {
        if (ratio == shape) return
        val all = view.parent as View; val w = all.width; val h = all.height; if (w == 0 || ratio <= 0) return
        shape = ratio; val wide = ratio * h > w
        view.layoutParams = if (abs(ratio * h / w - 1) < 0.004) FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT, Gravity.CENTER)
            else FrameLayout.LayoutParams(if (wide) w else (h * ratio).roundToInt(), if (wide) (w / ratio).roundToInt() else h, Gravity.CENTER)
    }

    private companion object {
        const val MANY = 2_000_000_000L
        val STUCK = listOf(PlaybackException.ERROR_CODE_TIMEOUT, PlaybackException.ERROR_CODE_DECODER_INIT_FAILED, PlaybackException.ERROR_CODE_DECODING_FAILED)
        val PASSED = mapOf(C.ENCODING_AC3 to "Dolby Digital", C.ENCODING_E_AC3 to "Dolby Digital Plus", C.ENCODING_E_AC3_JOC to "Dolby Digital Plus with Atmos", C.ENCODING_DOLBY_TRUEHD to "Dolby TrueHD",
            C.ENCODING_DTS to "DTS", C.ENCODING_DTS_HD to "DTS-HD", AudioFormat.ENCODING_DTS_HD_MA to "DTS-HD MA", C.ENCODING_DTS_UHD_P2 to "DTS:X")
    }
}

/* ---------- reading a file ----------
   Android's own readers, with a few differences. Subtitles are left out, because they come by way of the helper and would only take up memory here. And Dolby Vision of a UHD Blu-ray (profile 7), which
   hardly any TV or box can decode, is shown as the HDR10 that it is as well; so is every other that can be, if it is to be left out (`bare`).
   Android's decoder for FLAC expects pieces of 32 kB at most and is told that there are larger ones: in 5.1 with 24 bits nearly all of them are, and it would leave them out without a word. */
@OptIn(UnstableApi::class)
private class Readers(private val c: Context, private val screen: Screen, private val bare: Boolean, private val sounds: (List<String>) -> Unit) : ExtractorsFactory {
    override fun createExtractors() = createExtractors(Uri.EMPTY, emptyMap())
    override fun createExtractors(uri: Uri, headers: Map<String, List<String>>): Array<Extractor> =
        DefaultExtractorsFactory().createExtractors(uri, headers).map { e -> Reader(if (e is MatroskaExtractor) Mkv(sounds) else e) }.toTypedArray()

    private inner class Reader(e: Extractor) : ForwardingExtractor(e) { override fun init(o: ExtractorOutput) = super.init(Out(o)) }

    private inner class Out(o: ExtractorOutput) : ForwardingExtractorOutput(o) {
        override fun track(id: Int, type: Int): TrackOutput = when (type) { C.TRACK_TYPE_TEXT, C.TRACK_TYPE_METADATA -> DiscardingTrackOutput(); else -> Track(super.track(id, type)) }
    }

    /** One track. If its picture is H.265 for the decoder, what Dolby Vision adds to it is left out: decoders by Amlogic would go by that, and a TV without Dolby Vision wouldn't get HDR10+ either, which many
        films have as well (github.com/androidx/media/issues/1941). This has to happen here. In the decoder's own memory it would be easier, but that is gone at the moment when the decoder gives up. */
    private inner class Track(t: TrackOutput) : ForwardingTrackOutput(t) {
        private var sift = false; private var b = ByteArray(0); private var n = 0; private var without = 0; private val part = ParsableByteArray()

        override fun format(f: Format) {
            val dolby = if (f.sampleMimeType == MimeTypes.VIDEO_DOLBY_VISION) Regex("dv(?:he|h1)\\.0?(\\d+)").find(f.codecs.orEmpty())?.groupValues?.get(1) else null
            val g = when {
                (dolby == "7" || dolby == "8") && (bare || !shows(f, dolby == "7")) -> f.buildUpon().setSampleMimeType(MimeTypes.VIDEO_H265).setCodecs(null).build()
                f.sampleMimeType == MimeTypes.AUDIO_FLAC && f.maxInputSize < 0 -> f.buildUpon().setMaxInputSize(1 shl 19).build()
                else -> f
            }
            if (g.sampleMimeType == MimeTypes.VIDEO_H265) { sift = true; without = 0 } else if (sift) direct()
            super.format(g)
        }
        private fun shows(f: Format, strict: Boolean) = screen.shows(Display.HdrCapabilities.HDR_TYPE_DOLBY_VISION) &&
            try { MediaCodecUtil.getDecoderInfos(MimeTypes.VIDEO_DOLBY_VISION, false, false).any { if (strict) it.isFormatSupported(c, f) else it.isFormatFunctionallySupported(c, f) } } catch (_: MediaCodecUtil.DecoderQueryException) { false }

        override fun sampleData(i: DataReader, length: Int, mayEnd: Boolean) = sampleData(i, length, mayEnd, TrackOutput.SAMPLE_DATA_PART_MAIN)
        override fun sampleData(d: ParsableByteArray, length: Int) = sampleData(d, length, TrackOutput.SAMPLE_DATA_PART_MAIN)
        override fun sampleData(i: DataReader, length: Int, mayEnd: Boolean, kind: Int): Int {
            if (!room(minOf(length, 1 shl 16))) return super.sampleData(i, length, mayEnd, kind)
            val got = i.read(b, n, minOf(length, 1 shl 16))
            if (got >= 0) n += got else if (!mayEnd) throw EOFException()
            return got
        }
        override fun sampleData(d: ParsableByteArray, length: Int, kind: Int) {
            if (!room(length)) return super.sampleData(d, length, kind)
            d.readBytes(b, n, length); n += length
        }
        /** Now a picture is complete: `size` bytes, and `after` more that belong to the next one. */
        override fun sampleMetadata(at: Long, flags: Int, size: Int, after: Int, key: TrackOutput.CryptoData?) {
            val end = n - after; val from = end - size
            if (!sift || end < 0) { give(0, n); n = 0; return super.sampleMetadata(at, flags, size, after, key) }
            val now = if (from < 0 || key != null) size else Units.drop(b, from, end)
            if (from < 0 || key != null) give(0, end) else give(from, now)           // from < 0: its beginning has gone on already, before the format was known
            super.sampleMetadata(at, flags, now, 0, key)
            System.arraycopy(b, end, b, 0, after); n = after
            if (now < size) without = 0 else if (++without == 50) direct()            // every picture has it, or none
        }
        private fun give(from: Int, length: Int) { if (length > 0) { part.reset(b, from + length); part.position = from; super.sampleData(part, length, TrackOutput.SAMPLE_DATA_PART_MAIN) } }
        /** From now on everything goes straight on. */
        private fun direct() { give(0, n); n = 0; b = ByteArray(0); sift = false }
        /** Whether there is room for `more` bytes to be looked at. A picture of more than 32 MB is a broken file. */
        private fun room(more: Int): Boolean {
            if (sift && n + more > 1 shl 25) direct()
            if (sift && n + more > b.size) b = b.copyOf(maxOf(n + more, 2 * b.size, 1 shl 18))
            return sift
        }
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

/** A picture in H.265 is a row of units, each of them behind the bytes 0 0 1: descriptions, then the picture itself, and what Dolby Vision adds at the end. */
object Units {
    /** Takes out what is Dolby Vision's, the units of the kinds 62 and 63, and moves the rest together. Returns how long the picture is now. */
    fun drop(b: ByteArray, from: Int, to: Int): Int {
        var at = next(b, from, to); if (at < 0) return to - from
        var end = at                                                                   // of what stays
        while (at >= 0) {
            val then = next(b, at + 3, to); val length = (if (then < 0) to else then) - at
            if ((b[at + 3].toInt() shr 1) and 63 < 62) { if (end != at) System.arraycopy(b, at, b, end, length); end += length }
            else if (then < 0 && end > from && b[end - 1].toInt() == 0) end--          // units may begin with one more zero
            at = then
        }
        return end - from
    }

    /** Where the next one begins, or -1. */
    private fun next(b: ByteArray, from: Int, to: Int): Int {
        var i = from + 2
        while (i < to - 1) {
            val x = b[i].toInt()
            if (x != 0 && x != 1) i += 3 else if (x == 1 && b[i - 1].toInt() == 0 && b[i - 2].toInt() == 0) return i - 2 else i++
        }
        return -1
    }
}
