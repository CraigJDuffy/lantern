package lantern.tv

import android.net.Uri
import android.util.Base64
import androidx.annotation.OptIn
import androidx.media3.common.C
import androidx.media3.common.PlaybackException
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.BaseDataSource
import androidx.media3.datasource.DataSource
import androidx.media3.datasource.DataSpec
import androidx.media3.datasource.HttpDataSource.HttpDataSourceException
import androidx.media3.datasource.HttpDataSource.InvalidResponseCodeException
import androidx.media3.exoplayer.upstream.DefaultLoadErrorHandlingPolicy
import androidx.media3.exoplayer.upstream.LoadErrorHandlingPolicy
import java.io.EOFException
import java.io.IOException
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL

/**
 * Reads a film from a server. Android's player has something like this, but that would send the login along when the server passes it on to another one, where the file really is (put.io does):
 * here only the server gets it that it belongs to.
 */
@OptIn(UnstableApi::class)
class Web private constructor(private val agent: String, private val home: Uri, private val login: String?) : BaseDataSource(true) {
    class Factory(private val agent: String, private val home: Uri, login: String?) : DataSource.Factory {
        private val basic = login?.let { "Basic " + Base64.encodeToString(it.toByteArray(), Base64.NO_WRAP) }
        override fun createDataSource() = Web(agent, home, basic)
    }

    private var line: HttpURLConnection? = null; private var data: InputStream? = null
    private var spec: DataSpec? = null; private var left = 0L; private var begun = false

    private fun mine(u: URL) = login != null && u.protocol.equals(home.scheme, true) && u.host.equals(home.host, true) && (if (u.port < 0) u.defaultPort else u.port) == (if (home.port < 0) u.defaultPort else home.port)

    override fun open(s: DataSpec): Long {
        spec = s; transferInitializing(s)
        try {
            var u = URL(s.uri.toString()); var hops = 0
            while (true) {
                val c = u.openConnection() as HttpURLConnection; line = c
                c.connectTimeout = 15_000; c.readTimeout = 20_000; c.instanceFollowRedirects = false
                c.setRequestProperty("User-Agent", agent); c.setRequestProperty("Accept-Encoding", "identity")
                if (s.position > 0 || s.length != C.LENGTH_UNSET.toLong()) c.setRequestProperty("Range", "bytes=${s.position}-" + if (s.length != C.LENGTH_UNSET.toLong()) "${s.position + s.length - 1}" else "")
                if (mine(u)) c.setRequestProperty("Authorization", login)
                val code = c.responseCode; val to = c.getHeaderField("Location")
                if (code in 300..399 && to != null && ++hops <= 10) { c.disconnect(); u = URL(u, to); if (u.protocol !in listOf("http", "https")) throw IOException("sent on to something else"); continue }
                if (code == 416 && c.getHeaderField("Content-Range")?.substringAfter('/') == "${s.position}") { left = 0; begun = true; transferStarted(s); return 0 }      // exactly at the end
                if (code !in 200..299) {
                    val why = InvalidResponseCodeException(code, c.responseMessage, if (code == 416) androidx.media3.datasource.DataSourceException(PlaybackException.ERROR_CODE_IO_READ_POSITION_OUT_OF_RANGE) else null, c.headerFields, s, ByteArray(0))
                    shut(); throw why
                }
                val i = c.inputStream; data = i; val size = c.getHeaderField("Content-Length")?.toLongOrNull() ?: -1L
                var skip = if (code == 200) s.position else 0L                                                     // a server that can't start in the middle
                if (skip > 16 shl 20) { shut(); throw HttpDataSourceException("this server can't start in the middle of a file", s, PlaybackException.ERROR_CODE_IO_UNSPECIFIED, HttpDataSourceException.TYPE_OPEN) }
                left = if (s.length != C.LENGTH_UNSET.toLong()) s.length else if (size >= 0) size - skip else C.LENGTH_UNSET.toLong()
                val rest = ByteArray(1 shl 16); while (skip > 0) { val n = i.read(rest, 0, minOf(skip, rest.size.toLong()).toInt()); if (n < 0) throw EOFException(); skip -= n }
                begun = true; transferStarted(s); return left
            }
        } catch (e: HttpDataSourceException) { throw e } catch (e: IOException) { shut(); throw HttpDataSourceException.createForIOException(e, s, HttpDataSourceException.TYPE_OPEN) }
    }

    override fun read(b: ByteArray, at: Int, most: Int): Int {
        if (most == 0) return 0
        if (left == 0L) return C.RESULT_END_OF_INPUT
        val n = try { data!!.read(b, at, if (left > 0) minOf(left, most.toLong()).toInt() else most) } catch (e: IOException) { throw HttpDataSourceException.createForIOException(e, spec!!, HttpDataSourceException.TYPE_READ) }
        if (n < 0) { if (left > 0) throw HttpDataSourceException.createForIOException(EOFException("the connection broke off"), spec!!, HttpDataSourceException.TYPE_READ); return C.RESULT_END_OF_INPUT }
        if (left > 0) left -= n
        bytesTransferred(n); return n
    }

    override fun getUri(): Uri? = line?.let { Uri.parse(it.url.toString()) }
    override fun getResponseHeaders(): Map<String, List<String>> = line?.headerFields?.filterKeys { it != null } ?: emptyMap()
    private fun shut() { line?.disconnect(); line = null; data = null }
    override fun close() { shut(); if (begun) { begun = false; transferEnded() } }
}

/** How long to go on trying when the connection breaks off: about half a minute, while the film plays on from memory. A server that says no is asked no more: the pages know how to get a fresh address. */
@OptIn(UnstableApi::class)
class Patience : DefaultLoadErrorHandlingPolicy(9) {
    override fun getRetryDelayMsFor(i: LoadErrorHandlingPolicy.LoadErrorInfo): Long {
        val e = i.exception
        return if (e is InvalidResponseCodeException && e.responseCode in 400..499 && e.responseCode != 408 && e.responseCode != 429) C.TIME_UNSET else super.getRetryDelayMsFor(i)
    }
}
