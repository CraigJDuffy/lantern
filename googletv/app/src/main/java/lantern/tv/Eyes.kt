package lantern.tv

import android.media.MediaFormat
import androidx.annotation.OptIn
import androidx.media3.common.Format
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.DecoderReuseEvaluation
import androidx.media3.exoplayer.mediacodec.MediaCodecAdapter
import androidx.media3.exoplayer.mediacodec.MediaCodecInfo
import androidx.media3.exoplayer.video.MediaCodecVideoRenderer
import java.nio.ByteBuffer

/**
 * What decodes the picture: Android's own way of doing that, with two differences. Both are for decoders by Amlogic, such as the one in a Chromecast with Google TV, and neither does any harm elsewhere.
 * - It is told how many pictures a second there are (`fps`). ExoPlayer doesn't know that of an MKV, and then such a decoder hands them out as if there were 30: on a screen that has changed to the film's own
 *   rate some of them come too late, and it stutters. (github.com/androidx/media/pull/3657)
 * - A film of another size gets another decoder. While changing the size they sometimes crash, now and then together with the whole box. (github.com/androidx/media/issues/3570)
 */
@OptIn(UnstableApi::class)
class Eyes(b: MediaCodecVideoRenderer.Builder, private val fps: () -> Float) : MediaCodecVideoRenderer(b) {
    /** The picture has come to its end. The sound may go on. */
    val done get() = isEnded

    override fun getMediaFormat(f: Format, mime: String, most: CodecMaxValues, rate: Float, bare: Boolean, tunnel: Int): MediaFormat =
        super.getMediaFormat(f, mime, most, rate, bare, tunnel).apply { if (!containsKey(MediaFormat.KEY_FRAME_RATE) && fps() >= 10) setFloat(MediaFormat.KEY_FRAME_RATE, fps()) }

    override fun canReuseCodec(i: MediaCodecInfo, old: Format, new: Format): DecoderReuseEvaluation =
        if (old.width == new.width && old.height == new.height) super.canReuseCodec(i, old, new)
        else DecoderReuseEvaluation(i.name, old, new, DecoderReuseEvaluation.REUSE_RESULT_NO, DecoderReuseEvaluation.DISCARD_REASON_VIDEO_RESOLUTION_CHANGED)
}

/**
 * Between the player and a decoder. When a decoder gives up, its memory is gone at once, and if the player is just writing a picture there, the whole app goes down as well (github.com/androidx/media/issues/3650).
 * So the player writes to memory of our own, piece by piece as the picture comes, and from there it goes over in one go: if the decoder is still there, and otherwise that is an error like any other.
 */
@OptIn(UnstableApi::class)
class Safe(private val to: MediaCodecAdapter) : MediaCodecAdapter by to {
    private var own = ByteBuffer.allocateDirect(0); private var picture = own
    override fun getInputBuffer(i: Int): ByteBuffer? {
        val room = to.getInputBuffer(i)?.capacity() ?: return null
        if (own.capacity() < room) own = ByteBuffer.allocateDirect(room)
        own.clear().limit(room); picture = own.slice(); return picture
    }
    override fun useInputBuffer(r: Runnable) = r.run()
    override fun queueInputBuffer(i: Int, from: Int, size: Int, at: Long, flags: Int) {
        if (size > 0) to.useInputBuffer {
            val there = to.getInputBuffer(i) ?: throw IllegalStateException("the decoder is gone")
            picture.clear().position(from).limit(from + size); there.clear().position(from); there.put(picture)
        }
        to.queueInputBuffer(i, from, size, at, flags)
    }
    override fun registerOnBufferAvailableListener(l: MediaCodecAdapter.OnBufferAvailableListener) = to.registerOnBufferAvailableListener(l)      // it has a default, and then Kotlin doesn't pass it on by itself
}
