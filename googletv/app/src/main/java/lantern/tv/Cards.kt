package lantern.tv

import android.annotation.SuppressLint
import android.content.Context
import android.net.Uri
import android.util.Log
import androidx.tvprovider.media.tv.TvContractCompat
import androidx.tvprovider.media.tv.WatchNextProgram
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.Executors

/** Continue Watching, for the row of the same name on the TV's own home screen. */
object Cards {
    private val one = Executors.newSingleThreadExecutor()

    fun show(c: Context, list: JSONArray) = one.execute { try { compare(c, (0 until list.length()).map { list.getJSONObject(it) }) } catch (e: Exception) { Log.w("Lantern", "no cards on the home screen: $e") } }

    @SuppressLint("RestrictedApi")
    private fun compare(c: Context, list: List<JSONObject>) {
        val all = TvContractCompat.WatchNextPrograms.CONTENT_URI; val there = HashMap<String, WatchNextProgram>(); val r = c.contentResolver
        r.query(all, WatchNextProgram.PROJECTION, null, null, null)?.use { while (it.moveToNext()) WatchNextProgram.fromCursor(it).let { p -> there[p.internalProviderId ?: ""] = p } }
        list.forEach { x ->
            val id = x.getString("id"); val old = there.remove(id); val at = x.getLong("at")
            if (old != null && !old.isBrowsable && old.lastEngagementTimeUtcMillis >= at) return@forEach          // somebody took it off the home screen. It comes back once more of it was watched
            val v = WatchNextProgram.Builder()
                .setType(if (x.getBoolean("tv")) TvContractCompat.WatchNextPrograms.TYPE_TV_EPISODE else TvContractCompat.WatchNextPrograms.TYPE_MOVIE)
                .setWatchNextType(if (x.getInt("pos") > 0) TvContractCompat.WatchNextPrograms.WATCH_NEXT_TYPE_CONTINUE else TvContractCompat.WatchNextPrograms.WATCH_NEXT_TYPE_NEXT)
                .setLastEngagementTimeUtcMillis(at).setTitle(x.getString("title")).setDescription(x.getString("note")).setInternalProviderId(id)
                .setPosterArtUri(Uri.parse(x.getString("pic"))).setPosterArtAspectRatio(TvContractCompat.PreviewPrograms.ASPECT_RATIO_16_9).setIntent(Main.open(c, id))
                .setLastPlaybackPositionMillis(x.getInt("pos") * 1000).setDurationMillis(x.getInt("dur") * 1000)
                .apply { if (x.getBoolean("tv")) setSeasonNumber(x.getInt("s")).setEpisodeNumber(x.getInt("e")) }.build().toContentValues()
            if (old == null) r.insert(all, v) else if (old.isBrowsable) r.update(TvContractCompat.buildWatchNextProgramUri(old.id), v, null, null)
            else { r.delete(TvContractCompat.buildWatchNextProgramUri(old.id), null, null); r.insert(all, v) }
        }
        there.values.forEach { r.delete(TvContractCompat.buildWatchNextProgramUri(it.id), null, null) }
        if (BuildConfig.DEBUG) r.query(all, WatchNextProgram.PROJECTION, null, null, null)?.use { while (it.moveToNext()) WatchNextProgram.fromCursor(it).let { p -> Log.d("Lantern", "card: ${p.internalProviderId} ${p.title} S${p.seasonNumber} E${p.episodeNumber} type ${p.type} next ${p.watchNextType} at ${p.lastPlaybackPositionMillis}/${p.durationMillis} ${p.lastEngagementTimeUtcMillis} ${p.isBrowsable} ${p.intentUri}") } }
    }
}
