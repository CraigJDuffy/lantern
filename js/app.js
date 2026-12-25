/* Lantern — WebDAV media browser for LG webOS. Needs webOS 23 or newer (Chromium 94).
   Names are read in names.js, folders in webdav.js, posters and descriptions come from meta.js. */
(function () {
  'use strict';

  /* ---------- helpers ---------- */
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  var storageWarned = false;
  var store = {
    get: function (k, d) { try { var v = localStorage.getItem('lantern.' + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set: function (k, v) {
      try { localStorage.setItem('lantern.' + k, JSON.stringify(v)); return true; }
      catch (e) { if (!storageWarned) { storageWarned = true; toast('Storage is full — use Settings → Clear cache to free space.', 6000); } return false; }
    }
  };
  var lastOops = 0;
  window.onerror = function (msg) { try { if (Date.now() - lastOops > 30000) { lastOops = Date.now(); toast('Something went wrong: ' + msg, 6000); } } catch (e) {} };
  function noop() {}
  /* fetch JSON, giving up after `ms` */
  function json(url, opt, ms) {
    var ctl = new AbortController(), t = setTimeout(function () { ctl.abort(); }, ms || 30000);
    return fetch(url, Object.assign({ signal: ctl.signal }, opt)).then(function (r) { return r.json(); })
      .then(function (j) { clearTimeout(t); return j; }, function (e) { clearTimeout(t); throw e; });
  }
  function fmt(t) {
    t = Math.max(0, Math.floor(t || 0));
    var h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = t % 60;
    return (h ? h + ':' + (m < 10 ? '0' : '') : '') + m + ':' + (s < 10 ? '0' : '') + s;
  }
  function mins(m) { return m ? (m >= 60 ? Math.floor(m / 60) + 'h ' + (m % 60 ? m % 60 + 'm' : '') : m + 'm') : ''; }
  var toastTimer;
  function toast(msg, ms) {
    var t = $('#toast'); t.textContent = msg; t.classList.add('show');
    clearTimeout(toastTimer); toastTimer = setTimeout(function () { t.classList.remove('show'); }, ms || 3500);
  }
  function topIn(el, container) {
    var y = 0;
    while (el && el !== container) { y += el.offsetTop; el = el.offsetParent; }
    return y;
  }

  /* ---------- format badges ---------- */
  var normKey = Names.normKey;
  /* compact labelled chips for format details (episode cards) */
  var CHIP = { '4K': ['4K', 'c-4k'], '1080p': ['1080p', 'c-x'], 'DOLBY VISION': ['DV', 'c-dv'], 'HDR10': ['HDR', 'c-hdr'], 'HDR10+': ['HDR10+', 'c-hdr'],
    'ATMOS': ['ATMOS', 'c-atmos'], 'DD+': ['DD+', 'c-x'], 'TRUEHD': ['TrueHD', 'c-x'], 'DTS': ['DTS', 'c-x'] };
  function icons(fl) {
    return (fl || []).map(function (b) { var c = CHIP[b[0]]; return c ? '<span class="chip ' + c[1] + '" title="' + esc(b[0]) + '">' + c[0] + '</span>' : ''; }).join('');
  }
  function badges(fl) { return fl.map(function (b) { return '<span class="badge ' + b[1] + '">' + b[0] + '</span>'; }).join(''); }
  function quality(fl) {
    var q = 0;
    fl.forEach(function (b) { q += { '4K': 4, 'DOLBY VISION': 2, 'HDR10+': 1.5, 'HDR10': 1, 'ATMOS': 1, '1080p': 1 }[b[0]] || 0; });
    return q;
  }
  function vlabel(fl) { return fl.length ? fl.map(function (b) { return b[0]; }).join(' · ') : 'Standard'; }

  /* ---------- library ---------- */
  var lib = { items: [] };

  /* `old`: the files that were there last time. If one of them only moved or was renamed, what was watched of it moves along. */
  function buildLibrary(files, old) {
    var items = mergeByTmdb(titles(files, old));
    carryHistory(items);
    return items;
  }
  function titles(files, old) {                                // as the files call them, before TMDB says that some of them are the same
    var map = {}, items = [], inDir = {}, oldDir = {}, moved = {}, now = {};
    var dirOf = function (f) { return (f.root || 0) + '|' + f.rel.join('/'); };
    var years = {}, all = files.map(function (f) { inDir[dirOf(f)] = (inDir[dirOf(f)] || 0) + 1; return f; }).map(function (f) { return Names.parse(f, inDir[dirOf(f)]); });
    all.forEach(function (p) { var k = normKey(p.title); if (p.kind === 'tv' && p.year) (years[k] = years[k] || {})[p.year] = 1; });
    var idOf = function (p) {                                  // the year of a show counts only if there are two of that name: Doctor Who (1963) and Doctor Who (2005)
      var k = normKey(p.title); return p.kind === 'tv' ? 't:' + k + (p.year && Object.keys(years[k] || {}).length > 1 ? ':' + p.year : '') : 'm:' + k + ':' + (p.year || '');
    };
    var place = function (p) {                                 // a daily show: the season and episode of that day, if TMDB has said it
      var d = p.date && Meta.dayOf(idOf(p), p.date); if (d) { p.season = d[0]; p.ep = d[1]; } else p.day = p.date; return p;
    };
    files.forEach(function (f) { now[f.url] = 1; });
    (old || []).forEach(function (f) { oldDir[dirOf(f)] = (oldDir[dirOf(f)] || 0) + 1; });
    (old || []).forEach(function (f) {
      if (now[f.url]) return;
      var p = place(Names.parse(f, oldDir[dirOf(f)])), k = idOf(p) + '|' + p.season + 'x' + p.ep; (moved[k] = moved[k] || []).push(f.url);
    });
    all.map(place).forEach(function (p) {
      var f = p.file, id = idOf(p), it = map[id], e = { file: f, flags: p.flags, alts: moved[id + '|' + p.season + 'x' + p.ep] || [] };
      if (!it) { it = map[id] = { id: id, kind: p.kind, title: p.title, year: p.year, episodes: [], versions: [], flags: p.flags, mtime: 0, vi: 0 }; items.push(it); }
      it.mtime = Math.max(it.mtime, f.mtime || 0); if (!it.year && p.year) it.year = p.year;
      if (p.lead && p.year === it.year) it.lead = 1;
      if (!it.tag && (p.tmdb || p.imdb || p.tvdb)) it.tag = { tmdb: p.tmdb, imdb: p.imdb, tvdb: p.tvdb };
      if (p.kind === 'tv') { e.season = p.season; e.ep = p.ep; if (p.till) e.till = p.till; if (p.date) e.date = p.date; if (p.day) e.day = p.day; it.episodes.push(e); } else it.versions.push(e);
    });
    items.forEach(finish);
    return items;
  }
  function entriesOf(it) { return it.kind === 'movie' ? it.versions : it.episodes; }
  function endOf(e) { return e.till || e.ep; }                 // some files hold two episodes, or more
  function numOf(e) { return e.till ? e.ep + '–' + e.till : e.ep; }
  function epNo(e, dot, all) {                                 // "S5 E3"; all: with every episode in the file; the date if that is all that is known (e.day)
    return e.day ? dayOf(e.day).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : 'S' + e.season + (dot ? ' · E' : ' E') + (all ? numOf(e) : e.ep);
  }
  function finish(it) {
    var rootOf = function (e) { return e.file.root || 0; };
    var merge = function (win, lose) { win.alts = win.alts.concat(lose.file.url, lose.alts); return win; };
    if (it.kind === 'tv') {
      var seen = {}, best = {};
      it.episodes.forEach(function (e) {
        if (seen[e.file.url]) return; seen[e.file.url] = 1;
        var k = e.season + 'x' + e.ep, b = best[k];                                                          // earlier library folder wins, then the better picture
        best[k] = !b ? e : (rootOf(e) < rootOf(b) || (rootOf(e) === rootOf(b) && quality(e.flags) > quality(b.flags))) ? merge(e, b) : merge(b, e);
      });
      it.episodes = Object.keys(best).map(function (k) { return best[k]; }).sort(function (a, b) { return (a.season || 1e6) - (b.season || 1e6) || a.ep - b.ep; });      // specials last
      it.flags = it.episodes[0].flags;
    } else {
      var minRoot = Math.min.apply(null, it.versions.map(rootOf)), out = it.versions.filter(function (v) { return rootOf(v) !== minRoot; });
      it.versions = it.versions.filter(function (v) { return rootOf(v) === minRoot; }).sort(function (a, b) { return quality(b.flags) - quality(a.flags); });
      out.forEach(function (v) { merge(it.versions[0], v); });
      pickVersion(it); it.flags = it.versions[0].flags;
    }
  }
  function pickVersion(it) {                                   // the one that was started, else the best one
    var at = 0; it.vi = 0;
    it.versions.forEach(function (v, i) { var p = progress[v.file.url]; if (p && p.at > at) { at = p.at; it.vi = i; } });
  }
  /* Merge entries that TMDB says are the same show/movie (different folder naming, split seasons...). */
  function mergeByTmdb(items) {
    var byT = {}, out = [];
    items.forEach(function (it) {
      var m = Meta.get(it.id), k = m && m.tmdb ? it.kind + m.tmdb : '', host = k && byT[k];
      if (!host) { if (k) byT[k] = it; out.push(it); return; }
      host.episodes = host.episodes.concat(it.episodes); host.versions = host.versions.concat(it.versions);
      host.aka = (host.aka || []).concat(it.id, it.aka || []);
      host.mtime = Math.max(host.mtime, it.mtime); finish(host);
    });
    return out;
  }
  /* The same episode twice (a converted copy in one folder, the original in another), or a file that moved: what was watched of the other one counts for the one in the list. */
  function carryHistory(items) {
    var n = 0;
    items.forEach(function (it) {
      entriesOf(it).forEach(function (e) {
        var u = e.file.url;
        e.alts.forEach(function (a) {
          var w = watched[a], p = progress[a];
          if (w && w > (watched[u] || 0) && w > (watchDel[u] || 0)) { watched[u] = w; n++; }
          if (p && p.at > ((progress[u] && progress[u].at) || 0) && p.at > (progDel[u] || 0) && p.at > (watched[u] || 0)) { progress[u] = p; n++; }
        });
      });
    });
    if (n) saveHist();
  }

  /* ---------- progress / watched ---------- */
  var progress = store.get('progress', {}), watched = store.get('watched', {}), progDel = store.get('progDel', {}), watchDel = store.get('watchDel', {});
  var HIST = { progress: progress, watched: watched, progDel: progDel, watchDel: watchDel }, histRev = 0;
  function saveProgress(url, pos, dur) {
    if (!(dur > 0) || !isFinite(dur) || !(pos >= 0)) return;
    var cr = chOf('credits') || (detected && detected.credits), over = pos / dur > 0.95 || (cr && pos / dur > 0.85 && pos >= cr.start);      // in the credits is finished, too
    if (over) { if (!watched[url] || progress[url]) markWatched(url); }
    else if (pos > 15) { progress[url] = { pos: pos, dur: dur, at: Date.now() }; histRev++; store.set('progress', progress); }
  }
  function saveHist() { histRev++; Object.keys(HIST).forEach(function (h) { store.set(h, HIST[h]); }); scheduleSync(4000); publish(1500); }
  function setWatched(urls, on) {
    var n = Date.now();
    urls.forEach(function (u) {
      if (on) { watched[u] = n; delete watchDel[u]; } else if (watched[u]) { delete watched[u]; watchDel[u] = n; }
      if (progress[u]) { delete progress[u]; progDel[u] = n; }
    });
    saveHist();
  }
  function markWatched(url) { setWatched([url], true); }

  /* ---- watch history kept on the helper, so it survives reinstalls and is shared between TVs ---- */
  var syncTimer = null, syncBusy = false, syncAgain = false;
  function pathKey(u) { try { return new URL(u).pathname; } catch (e) { return u; } }
  function scheduleSync(ms) { clearTimeout(syncTimer); syncTimer = setTimeout(syncHistory, ms || 3000); }
  function syncHistory() {
    if (!lib.items.length && !Object.keys(follow).length) return;
    if (syncBusy) { syncAgain = true; return; }
    syncBusy = true; syncAgain = false;
    var byPath = {}, out = { progress: {}, watched: {}, progDel: {}, watchDel: {}, shows: follow, fixes: fix }, rev = histRev, mac = false;
    lib.items.forEach(function (it) { entriesOf(it).forEach(function (e) { byPath[pathKey(e.file.url)] = e.file.url; }); });
    Object.keys(byPath).forEach(function (pk) { Object.keys(HIST).forEach(function (h) { var v = HIST[h][byPath[pk]]; if (v != null) out[h][pk] = v; }); });
    (tcBase() && macUp !== false ? Promise.resolve(tcBase()) : TV.helper()).then(function (base) {
      mac = base !== TV.HELPER;
      return json(base + '/sync?profile=' + encodeURIComponent(getCfg().profile || 'home'), { method: 'POST', body: JSON.stringify(out) }, 20000);
    }).then(function (m) {
      if (!m || !m.progress || !m.watched) return;
      mergeShows(m.shows || {}); mergeFixes(m.fixes || {});
      if (mac && store.get('followSeed', 0) === 1) addPast(Object.keys(m.watched).concat(Object.keys(m.progress))).then(function (ok) { if (ok) { store.set('followSeed', 2); lookAhead(); } });
      if (rev !== histRev) { syncAgain = true; return; }                   // something was watched in the meantime: don't overwrite it, ask again
      var before = JSON.stringify([progress, watched]);
      Object.keys(byPath).forEach(function (pk) {
        var u = byPath[pk];
        if (m.progress[pk]) progress[u] = m.progress[pk]; else delete progress[u];
        if (m.watched[pk]) watched[u] = m.watched[pk]; else delete watched[u];
        if (m.progDel && m.progDel[pk]) progDel[u] = m.progDel[pk];
        if (m.watchDel && m.watchDel[pk]) watchDel[u] = m.watchDel[pk];
      });
      if (JSON.stringify([progress, watched]) === before) return;
      Object.keys(HIST).forEach(function (h) { store.set(h, HIST[h]); });
      histRev++; publish(1500);
      if (current === 'home') redrawHome();
    }).catch(noop).then(function () { syncBusy = false; if (syncAgain) scheduleSync(2000); });
  }
  function itemWatched(it) {
    if (it.kind === 'movie') return it.versions.some(function (v) { return !!watched[v.file.url]; });
    return it.episodes.length > 0 && it.episodes.every(function (e) { return !!watched[e.file.url]; });
  }
  function pct(url) { var p = progress[url]; return p ? Math.min(100, p.pos / p.dur * 100) : 0; }

  /* Watched episodes that have been deleted since. Lantern still knows how far you got in that show, and the helper what its intro sounds like.
     past[id] = { season, ep, at: the one seen last, urls: [[season, ep, url], ...] the latest four } */
  var past = store.get('past', {});
  function pastOf(it) {
    var best = null;
    idsOf(it).forEach(function (id) { var p = past[id]; if (p && (!best || p.at > best.at)) best = p; });
    return best;
  }
  function idsOf(it) { return [it.id].concat(it.aka || []); }     // a show can be known under several names, see mergeByTmdb
  function keepPast(before, after) {                           // before, after: the library with and without them
    var n = 0;
    before.forEach(function (it) {
      if (it.kind !== 'tv') return;
      var ids = idsOf(it), now = after.filter(function (x) { return idsOf(x).some(function (id) { return ids.indexOf(id) >= 0; }); });
      var gone = it.episodes.filter(function (e) {
        return watched[e.file.url] && e.season && !e.day && !now.some(function (x) { return x.episodes.some(function (y) { return y.season === e.season && y.ep === e.ep; }); });
      });
      if (!gone.length) return;
      var p = Object.assign({ at: 0, urls: [] }, pastOf(it));
      gone.forEach(function (e) {
        var u = e.file.url, at = watched[u];
        if (at > p.at) { p.season = e.season; p.ep = endOf(e); p.at = at; }
        p.urls = p.urls.filter(function (x) { return x[2] !== u; }).concat([[e.season, e.ep, u]]);
      });
      p.urls = p.urls.sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; }).slice(-4);
      ids.forEach(function (id) { past[id] = p; }); n++;
    });
    if (n) store.set('past', past);
  }

  /* ---- following: every show that is or was in the library, so that Lantern can say when it goes on, whether there are files of it now or not. And films somebody waits for.
     follow[number at TMDB, with an m before that of a film] = { id: as in the library, title, year, s, e: the latest episode there ever was of it, far: 1 if the show is seasons ahead of that,
     on: 1 or 0 once somebody has chosen, gone: 1 when it was taken off the list, at: when that was chosen,
     from: [s, e] for a show that never was in the library, but was added by hand: the latest episode at that time. Only what comes after it is news } ---- */
  var follow = store.get('follow', {});
  function keyOf(it) { var n = it.tmdb || (Meta.get(it.id) || {}).tmdb; return n ? (it.kind === 'movie' ? 'm' : '') + n : ''; }
  function newest(eps) {                                       // the latest of these episodes, without the specials -> [season, episode]
    return eps.reduce(function (t, e) { return e.day ? t : e.season > t[0] || (e.season && e.season === t[0] && endOf(e) > t[1]) ? [e.season, endOf(e)] : t; }, [0, 0]);
  }
  function noteShow(num, x, top, here) {                       // here: there are files of it. -> has anything changed?
    var f = follow[num], was = JSON.stringify(f || 0), m = Meta.get(x.id) || {}, on = Math.max(m.last ? m.last.s : 0, m.soon ? m.soon.s : 0);
    if (!f) f = follow[num] = { id: x.id, title: m.title || x.title, year: m.year || x.year || 0, s: 0, e: 0, at: 0 };
    if (top[0] > f.s || (top[0] === f.s && top[1] > f.e)) { f.s = top[0]; f.e = top[1]; }
    if (here) { f.id = x.id; if (f.gone) { delete f.gone; f.at = Date.now(); } }               // it is back
    if (on && (here || f.far == null)) f.far = f.s && f.s < on - 1 ? 1 : 0;                     // somebody with season 5 doesn't wait for season 37; without files that stays as it was
    return JSON.stringify(f) !== was;
  }
  function keepShows() {
    var n = 0;
    lib.items.forEach(function (it) {
      var k = keyOf(it), f = follow[k]; if (!k) return;
      if (it.kind === 'tv') { if (noteShow(k, it, newest(it.episodes.concat(pastOf(it) || [])), true)) n++; }
      else if (f && !f.gone) { f.gone = 1; f.at = Date.now(); n++; }                            // the film is here: nothing to wait for any more
    });
    away().forEach(function (x) {
      var f = follow[x.tmdb], m = Meta.get(x.id); if (x.kind === 'movie') return;
      if (f.far == null && noteShow(x.tmdb, x, [0, 0])) n++;
      if (!f.s && !f.from && m && m.airAt) { f.from = m.last ? [m.last.s, m.last.e] : [0, 0]; n++; }        // just added by hand: what is out by now is no news
    });
    if (n) store.set('follow', follow);
  }
  function away() {                                            // what is on the list without files, made to look like the titles in the library
    var here = {};
    lib.items.forEach(function (it) { var k = keyOf(it); if (k) here[k] = 1; idsOf(it).forEach(function (id) { here[id] = 1; }); });
    return Object.keys(follow).filter(function (k) { return !follow[k].gone && !here[k] && !here[follow[k].id]; }).map(function (k) {
      var f = follow[k], film = k.charAt(0) === 'm'; return { id: f.id, kind: film ? 'movie' : 'tv', tmdb: +(film ? k.slice(1) : k), title: f.title, year: f.year, episodes: [], versions: [], flags: [], mtime: 0, vi: 0 };
    });
  }
  function awayOf(id) { return away().filter(function (x) { return x.id === id; })[0]; }
  function onList(it) { return follow[keyOf(it)] || null; }
  function follows(it) { var f = onList(it); return !f || (f.on != null ? !!f.on : !f.far); }
  function setShow(list, change) {                             // somebody has chosen
    list.forEach(function (it) { var f = onList(it); if (f) { Object.assign(f, change); f.at = Date.now(); } });
    store.set('follow', follow); libRev++; scheduleSync(); sendCalendar();
  }
  function mergeShows(theirs) {                                // from the helper: the later choice counts, and the later episode, unless the later choice is a show that was just added by hand
    var was = JSON.stringify(follow), fresh = function (x, y) { return x.at > y.at && x.id.indexOf('t:~') === 0; };
    Object.keys(theirs).forEach(function (n) {
      var t = theirs[n], f = follow[n];
      if (!f) { follow[n] = t; return; }
      if (fresh(t, f)) { f.id = t.id; f.s = t.s; f.e = t.e; }
      else if (!fresh(f, t) && (t.s > f.s || (t.s === f.s && t.e > f.e))) { f.s = t.s; f.e = t.e; }
      if (t.at > f.at) { f.at = t.at; ['on', 'gone', 'from'].forEach(function (k) { if (t[k] == null) delete f[k]; else f[k] = t[k]; }); }
    });
    if (JSON.stringify(follow) === was) return;
    store.set('follow', follow); libRev++;
    if (current === 'home') redrawHome();
    if (Meta.enabled()) lookAhead();
  }
  /* The first time: the shows there used to be. Their names are read from the addresses of what was watched, as in a scan. -> false if TMDB didn't answer */
  function fileOf(u) {                                         // an address, as if the file had just been found there
    var p = WebDAV.plain(pathKey(u)), base = WebDAV.plain(pathKey(getCfg().url || '')) + '/'; if (p.indexOf(base) === 0) p = p.slice(base.length);
    WebDAV.rootNames().forEach(function (r) { if (p.indexOf(r + '/') === 0) p = p.slice(r.length + 1); });
    var rel = p.split('/').filter(Boolean); return { name: rel.pop() || '', rel: rel };
  }
  function addPast(urls) {
    var had = {}, ok = true;
    urls.forEach(function (u) {
      var x = Names.parse(fileOf(u), false), id = 't:' + normKey(x.title);
      if (x.kind !== 'tv' || !x.season || x.date || x.title === 'Unknown') return;
      (had[id] = had[id] || { id: id, kind: 'tv', title: x.title, year: x.year, episodes: [] }).episodes.push({ season: x.season, ep: x.ep, till: x.till });
    });
    return Object.keys(had).reduce(function (before, id) {
      return before.then(function () { return Meta.lookup(had[id]); }).then(function (m) { if (!m) ok = false; else if (m.tmdb) noteShow(m.tmdb, had[id], newest(had[id].episodes)); });
    }, Promise.resolve()).then(function () { store.set('follow', follow); return ok; });
  }
  function firstShows() {
    if (store.get('followSeed', 0)) return Promise.resolve();
    Meta.shows().forEach(function (x) { noteShow(x.tmdb, x, newest([pastOf(x) || {}, { season: x.s, ep: 0 }])); });
    return addPast(Object.keys(watched).concat(Object.keys(progress))).then(function (ok) { if (ok) { store.set('followSeed', 1); scheduleSync(); } });
  }

  /* For a show: which episode to play next, and whether to resume it. Specials only count when one was started. */
  function nextEp(it) {
    var main = it.episodes.filter(function (e) { return e.season > 0; }), prog = null, last = -1, doneAt = 0, gone = pastOf(it);
    if (!main.length) main = it.episodes;
    it.episodes.forEach(function (e) { var p = progress[e.file.url]; if (p && (!prog || p.at > progress[prog.file.url].at)) prog = e; });
    main.forEach(function (e, i) { var w = watched[e.file.url]; if (w && w >= doneAt) { doneAt = w; last = i; } });
    if (gone && gone.at > doneAt) {                            // the one seen last has been deleted: go on from where it was
      doneAt = gone.at; last = -1;
      main.forEach(function (e, i) { if (e.season < gone.season || (e.season === gone.season && e.ep <= gone.ep)) last = i; });
    }
    if (prog && progress[prog.file.url].at >= doneAt) return { ep: prog, resume: true };
    if (!doneAt) return { ep: main[0], resume: false };
    var fresh = function (e) { return !watched[e.file.url]; }, rest = main.slice(last + 1), n = rest.filter(fresh)[0];
    if (!n && rest.length && doneAt - watched[rest[0].file.url] > 12 * 36e5) n = rest[0];          // all seen long ago: someone is watching it again
    return n ? { ep: n, resume: false, upNext: true } : { ep: main.filter(fresh)[0] || main[0], resume: false, finished: true };
  }
  function lastAt(it) {
    var t = it.kind === 'tv' ? (pastOf(it) || { at: 0 }).at : 0;
    entriesOf(it).forEach(function (e) { var u = e.file.url; t = Math.max(t, (progress[u] && progress[u].at) || 0, watched[u] || 0); });
    return t;
  }
  function isContinuing(it) {
    if (!lastAt(it)) return false;
    if (it.kind === 'movie') return it.versions.some(function (v) { return !!progress[v.file.url]; });
    return !nextEp(it).finished;
  }
  function continuing() { return lib.items.filter(isContinuing).sort(function (a, b) { return lastAt(b) - lastAt(a); }); }
  /* The titles and episodes that are in the library now and weren't in this one, in words. Another copy, or a file with a new name, is nothing new. */
  function newSince(before) {
    var had = {}, key = function (id, e) { return id + '|' + e.season + 'x' + e.ep; }, out = [];
    before.forEach(function (it) { idsOf(it).forEach(function (id) { entriesOf(it).forEach(function (e) { had[key(id, e)] = 1; }); }); });
    lib.items.forEach(function (it) {
      var list = entriesOf(it).filter(function (e) { return !idsOf(it).some(function (id) { return had[key(id, e)]; }); });
      if (list.length) out.push(dispTitle(it) + (it.kind === 'tv' ? ' ' + eList(list) : ''));
    });
    return out.length > 3 ? out.slice(0, 2).join(', ') + ' and ' + (out.length - 2) + ' more' : out.join(', ');
  }
  function itemPct(it) {
    if (it.kind === 'movie') return Math.max.apply(null, it.versions.map(function (v) { return pct(v.file.url); }));
    var n = nextEp(it); return n.resume ? pct(n.ep.file.url) : 0;
  }

  /* ---------- screens & focus ---------- */
  var current = 'home', stack = [], lastFocus = {};

  function show(name, target) {
    if (current !== name) { lastFocus[current] = document.activeElement; stack.push({ name: current, fid: focusedFid(), id: detailId, season: detailSeason, ep: detailEpUrl, folk: folk, who: whom }); }
    current = name;
    applyScreen();
    focusEl(target || (lastFocus[name] && document.body.contains(lastFocus[name]) ? lastFocus[name] : $('.screen:not(.hidden) .f')), true);
  }
  function applyScreen() {
    $$('.screen').forEach(function (s) { s.classList.toggle('hidden', s.id !== 's-' + current); });
    $('#shade').classList.toggle('hidden', current === 'player');
    $('#backdrop').classList.toggle('hidden', current === 'player');
  }

  /* A question on top of the page. choices: [{title, sub, del, go}]; the focus starts on the last one, so that has to be the harmless one. */
  var asking = null;
  function question(title, text, choices, pic) {
    var a = document.activeElement;
    $('#ask-p').innerHTML = pic || ''; $('.ask-box').classList.toggle('pic', !!pic);
    asking = { el: a, fid: focusedFid() };
    $('#ask-t').textContent = title; $('#ask-x').textContent = text;
    $('#ask-b').innerHTML = choices.map(function (c, i) { return '<button class="f' + (c.del ? ' del' : '') + '" data-c="' + i + '">' + esc(c.title) + (c.sub ? '<small>' + esc(c.sub) + '</small>' : '') + '</button>'; }).join('');
    $('#ask-b').onclick = function (e) { var b = e.target.closest('.f'); if (b) choices[+b.getAttribute('data-c')].go(); };
    $('#ask').classList.remove('hidden');
    var first = choices.map(function (c) { return !!c.first; }).indexOf(true);
    focusEl(first < 0 ? $('#ask-b').lastElementChild : $('#ask-b').children[first], true);
  }
  function closeQuestion(fid) {                                // fid: where to go instead of back to where you were
    var was = asking; if (!was) return;
    asking = null; $('#ask').classList.add('hidden');
    var here = $$('.screen:not(.hidden) .f').filter(function (e) { return e.offsetParent !== null; }), by = function (f) { return here.filter(f)[0]; };
    focusEl((!fid && by(function (e) { return e === was.el; })) || by(function (e) { return e.getAttribute('data-fid') === String(fid || was.fid); }) || by(function (e) { return e.id === 'd-play' || e.classList.contains('active'); }) || here[0], true);
  }

  function leaveApp() { if (window.webOS && webOS.platformBack) webOS.platformBack(); else if (window.close) window.close(); }
  function back() {
    if (current === 'settings' && !getCfg().url) { leaveApp(); return; }
    if (current === 'home') {
      if (filter !== 'all') { setFilter('all'); return; }                 // from Movies, TV Shows or Search first to Home
      leaveApp(); return;
    }
    if (asking) { asking = null; $('#ask').classList.add('hidden'); }
    var leftPlayer = current === 'player', played = leftPlayer && curEntry, done;
    if (leftPlayer) { stopPlayer(); done = justSeen(); }
    if (leftPlayer && sleep && !sleep.at) setSleep(0);          // "after this episode": it was left before its end
    var to = stack.pop() || { name: 'home' };
    while (to.name === 'detail' && !findItem(to.id)) to = stack.pop() || { name: 'home' };      // its files were deleted meanwhile
    current = to.name; applyScreen();
    if (current === 'detail' && to.id !== detailId) { detailId = to.id; detailSeason = to.season; detailEpUrl = to.ep; renderDetail(findItem(to.id), to.fid || 'd-play'); return; }      // from one title to the next by way of an actor
    if (current === 'cast' && to.folk !== folk) { folk = to.folk; drawFolk(to.fid); return; }
    if (current === 'person' && to.who !== whom) { whom = to.who; drawPerson(to.fid); return; }
    if (current === 'follow') { drawFollow(pick && pick.added ? 'f' + pick.added : 'f-add'); return; }
    if (current === 'home') { if (homeDrawn !== homeState()) refreshHome(); clearTimeout(outTimer); outTimer = setTimeout(tellOut, 1500); }
    if (current === 'detail' && leftPlayer) {                         // progress changed while playing: redraw Resume/watched state
      var di = findItem(detailId), ld = lastFocus.detail, fid = (ld && ld.getAttribute && ld.getAttribute('data-fid')) || 'd-play';
      if (di && played && played.season != null && di.kind === 'tv' && !mixed) { if (/^e\d/.test(fid)) fid = 'e' + played.ep; detailSeason = played.season; }      // the episode you were watching, not the one you began with
      if (di) { renderDetail(di, fid); if (done) askSeen(done); return; }
    }
    focusEl(lastFocus[current] && document.body.contains(lastFocus[current]) ? lastFocus[current] : $('.screen:not(.hidden) .f'), true);
    if (done) askSeen(done);
  }

  /* Arrow keys. Left/right stay on the line you are on. Up/down go to the nearest line, and on it to the closest thing that is in view. */
  function navigate(dir) {
    var cur = document.activeElement, rows = $('#rows'), top = rows.getBoundingClientRect().top;
    var all = $$('.f', $(asking ? '#ask' : '.screen:not(.hidden)')).filter(function (e) { return e.offsetParent !== null && !e.disabled; });
    if (!cur || all.indexOf(cur) < 0) { focusEl(all[0]); return; }
    var c = cur.getBoundingClientRect(), cx = c.left + c.width / 2, cy = c.top + c.height / 2, best = null, d = dir === 'left' || dir === 'up' ? -1 : 1;
    var box = all.filter(function (e) { return e !== cur; }).map(function (e) {
      var r = e.getBoundingClientRect(), inRows = rows.contains(e);
      return { e: e, x: r.left + r.width / 2, y: r.top + r.height / 2, h: r.height, inRows: inRows, seen: r.right > 0 && r.left < innerWidth && (!inRows || r.bottom > top + 10) };
    });
    if (cur.closest('.d-corner') && (dir === 'down' || (dir === 'right' && !cur.nextElementSibling))) { focusEl($('#d-play')); return; }      // from the corner back to the beginning
    if (dir === 'left' || dir === 'right') {
      box.forEach(function (b) {
        if (Math.abs(b.y - cy) <= Math.min(b.h, c.height) / 2 && (b.x - cx) * d > 4 && (!best || (b.x - best.x) * d < 0)) best = b;
      });
    } else {
      var pick = function (list) {
        list = list.filter(function (b) { return (b.y - cy) * d > Math.min(b.h, c.height) / 2; });
        var near = Math.min.apply(null, list.map(function (b) { return (b.y - cy) * d; }));
        list = list.filter(function (b) { return (b.y - cy) * d - near < b.h / 2; });
        if (list.some(function (b) { return b.seen; })) list = list.filter(function (b) { return b.seen; });
        var usual = list.filter(function (b) { return b.e.classList.contains('active') || b.e.classList.contains('here'); })[0];      // the chosen tab, the episode you were on
        var off = function (b) { return Math.abs(b.x - cx); }, least = Math.min.apply(null, list.map(off));
        return usual || list.filter(function (b) { return off(b) - least < 20; }).sort(function (a, b) { return a.x - b.x; })[0];      // two equally close ones: the left one
      };
      var here = rows.contains(cur);
      best = pick(box.filter(function (b) { return b.inRows === here; })) || pick(box);            // in the library first, only then up to the menu
    }
    if (best) focusEl(best.e);
  }

  /* `now`: without the smooth scrolling */
  function focusEl(t, now) {
    if (!t) return;
    var was = fast; if (now) fast = true;
    t.focus({ preventScroll: true });                          // the page scrolls itself, see below
    fast = was;
  }
  var byPointer = false, fast = false;              // focus given by the pointer must not make the page scroll away under it; a held key skips the smooth scrolling
  function scrollTo_(el, prop, v, now) { v = Math.max(0, v); if (fast || now) { el.style.scrollBehavior = 'auto'; el[prop] = v; el.style.scrollBehavior = ''; } else el[prop] = v; }
  document.addEventListener('focusin', function (e) {
    var el = e.target; if (!el.classList) return;
    var rem = innerWidth / 96, strip = el.closest('.strip, .seasons'), rows = $('#rows'), blk = rows.contains(el) && (el.closest('.row') || el.closest('.grid'));
    if (!byPointer) {
      if (strip) scrollTo_(strip, 'scrollLeft', el.offsetLeft - strip.clientWidth * 0.1);
      if (el.classList.contains('crow')) scrollTo_(el.parentNode, 'scrollTop', el.offsetTop - el.parentNode.clientHeight * 0.4);
      if (blk) scrollTo_(rows, 'scrollTop', !blk.classList.contains('grid') ? topIn(blk, rows) - rem * 0.5 : el.offsetTop > blk.firstElementChild.offsetTop + 4 ? topIn(el, rows) - rem * 3 : 0);      // in the first line of a grid the choices above it stay in view
      else if (rows.contains(el)) scrollTo_(rows, 'scrollTop', 0);
    }
    if (el.classList.contains('card')) {
      heroFor(el.getAttribute('data-id'));
      if (filter !== 'all' && gridShown < gridList.length && $$('.card', el.parentNode).indexOf(el) >= gridShown - 16) appendGrid();
    }
    if (el.classList.contains('epc')) {
      epInfo(el);
      $$('.here', el.parentNode).forEach(function (x) { x.classList.remove('here'); }); el.classList.add('here');
      detailEpUrl = el.getAttribute('data-url');
      var di = findItem(detailId), eb = $('#d-epwatch'), ep = di && epByUrl(di, detailEpUrl);
      if (ep) { if (eb) eb.textContent = epWatchLabel(di); warm(ep.file, 800); }
    }
    else if (el.classList.contains('btn')) epInfo(null);
  });

  /* Text fields stay read-only until OK is pressed on them: otherwise the TV's keyboard pops up over every field you pass on the way. */
  var keyboardUp = false;
  function edit(el) { el.blur(); el.readOnly = false; focusEl(el); }
  function searched(a) { if (a.id === 'q') drawSearch(); else if (a.id === 'p-q') findTitles(true); else return false; if (a.id === 'q') navigate('down'); return true; }
  function editing() { var a = document.activeElement; return !!a && a.tagName === 'INPUT' && !a.readOnly; }
  document.addEventListener('focusout', function (e) { if (e.target.tagName === 'INPUT') e.target.readOnly = true; });
  document.addEventListener('keyboardStateChange', function (e) {
    var up = !!(e.detail && e.detail.visibility), a = document.activeElement;
    if (!up && keyboardUp && a && a.tagName === 'INPUT') a.readOnly = true;                       // closed with Back: the arrows move between fields again
    keyboardUp = up;
  });
  document.addEventListener('click', function (e) { if (e.target.tagName === 'INPUT' && e.target.readOnly) edit(e.target); });

  /* The Magic Remote's pointer: what it touches gets the focus, but only when the pointer moves and not when the page moves under it. */
  var mx = -1, my = -1;
  document.addEventListener('mousemove', function (e) {
    if (Math.abs(e.clientX - mx) + Math.abs(e.clientY - my) < 4) return;
    mx = e.clientX; my = e.clientY;
    if (current === 'player') { if (curFile && !msgOpen) showOsd(3000); return; }
    var el = e.target.closest && e.target.closest('.f');
    if (el && el !== document.activeElement && !editing()) { byPointer = true; focusEl(el); byPointer = false; }
  });
  document.addEventListener('wheel', function (e) {
    e.preventDefault();                                          // the browser would scroll as well
    var d = e.deltaY > 0 ? 1 : -1, step = innerHeight / 9 * d, r = $('#rows'), s = $('.d-low .strip');
    if (asking) return;
    if (current === 'player') { if (panel.open) movePanel(d); }
    else if (current === 'home') { scrollTo_(r, 'scrollTop', r.scrollTop + step, true); if (r.scrollTop + r.clientHeight * 2 > r.scrollHeight) appendGrid(); }
    else if (/^(clean|follow|pick|cast|person)$/.test(current)) { r = $({ clean: '#c-list', follow: '#f-list', pick: '#p-list', cast: '#a-list', person: '#w-list' }[current]); scrollTo_(r, 'scrollTop', r.scrollTop + step, true); }
    else if (current === 'detail' && s) scrollTo_(s, 'scrollLeft', s.scrollLeft + step * 2, true);
  }, { passive: false });

  var KEY = { LEFT: 37, UP: 38, RIGHT: 39, DOWN: 40, OK: 13, BACK: 461, ESC: 27, BKSP: 8, PLAY: 415, PAUSE: 19, FF: 417, RW: 412, STOP: 413, RED: 403, YELLOW: 405, BLUE: 406, INFO: 457, CHUP: 33, CHDOWN: 34, MENU: 93 };

  document.addEventListener('keydown', function (e) {
    var k = e.keyCode, a = document.activeElement, typing = editing();
    if (k === 1536 || k === 1537) return;                                                       // the pointer appeared / went away
    fast = e.repeat;
    if (night) { e.preventDefault(); stayOn(); return; }
    if (e.repeat && (k === KEY.OK || k === KEY.BACK || k === KEY.PLAY || k === KEY.PAUSE)) { e.preventDefault(); return; }      // holding OK on a title would open it and start it, holding Back would close the app
    if (current === 'player') { playerKey(e); return; }
    if (asking && (k === KEY.BACK || k === KEY.ESC || k === KEY.BKSP)) { e.preventDefault(); closeQuestion(); return; }
    if ((k === KEY.YELLOW || k === KEY.RED) && a && a.getAttribute && a.getAttribute('data-url')) { (k === KEY.RED ? askDelete : toggleWatched)(a.getAttribute('data-url')); return; }
    if (k === KEY.MENU && a && a.getAttribute && a.getAttribute('data-url') && !asking) { e.preventDefault(); episodeMenu(a.getAttribute('data-url')); return; }
    if (typing && (k === KEY.BACK || k === KEY.ESC)) { e.preventDefault(); a.readOnly = true; return; }                        // first leave the field, then the page
    if (k === KEY.BACK || k === KEY.ESC || (k === KEY.BKSP && !typing)) { e.preventDefault(); back(); return; }
    if (typing && (k === KEY.LEFT || k === KEY.RIGHT)) return;
    if (k === KEY.LEFT) { e.preventDefault(); navigate('left'); }
    else if (k === KEY.RIGHT) { e.preventDefault(); navigate('right'); }
    else if (k === KEY.UP) { e.preventDefault(); navigate('up'); }
    else if (k === KEY.DOWN) { e.preventDefault(); navigate('down'); }
    else if ((k === KEY.CHUP || k === KEY.CHDOWN) && !typing) { e.preventDefault(); for (var i = 0; i < 3; i++) navigate(k === KEY.CHUP ? 'up' : 'down'); }
    else if (k === KEY.PLAY) { if (!asking) playFocused(a); }
    else if (k === KEY.OK && a) {
      if (typing) { e.preventDefault(); a.readOnly = true; if (!searched(a)) navigate('down'); }                  // done with this field
      else if (a.tagName === 'INPUT') { e.preventDefault(); edit(a); }
      else if (a.classList.contains('f')) { e.preventDefault(); a.click(); }
    }
  });
  function playFocused(el) {                                    // the Play button on the remote: play what is highlighted right away
    var it = el && el.classList.contains('card') && findItem(el.getAttribute('data-id'));
    if (current === 'detail') { if (el && el.classList.contains('epc')) el.click(); else $('#d-play').click(); }
    else if (it && it.kind === 'tv') play(it.episodes, it.episodes.indexOf(nextEp(it).ep), true, it);
    else if (it) { pickVersion(it); play([it.versions[it.vi]], 0, true, it); }
  }

  /* ---------- home ---------- */
  var filter = 'all', homeDrawn = '', libRev = 0;
  function homeState() { return histRev + ':' + libRev + ':' + isoDay(Date.now()); }        // while this stays the same, the library on screen is up to date

  function artOf(m, wide) { return wide && m.backdrop ? m.backdrop.replace('/w1280/', '/w780/') : m.poster || ''; }      // a card doesn't need the full-size picture
  function cardHTML(it, wide, note) {                          // note: something else to say about it than how far you are
    var m = Meta.get(it.id) || {}, p = note ? 0 : itemPct(it), img = artOf(m, wide), cap = '<span>' + esc(m.title || it.title) + '</span>';
    if (note) cap += '<small>' + esc(note) + '</small>';
    else if (wide && it.kind === 'tv') { var n = nextEp(it).ep; cap += '<small>' + epNo(n, true) + '</small>'; }
    return '<div class="f card' + (wide ? ' wide' : '') + '" tabindex="-1" data-id="' + esc(it.id) + '">' +
      '<div class="poster"' + (img ? ' style="background-image:url(' + esc(img) + ')"' : '') + '>' + (img ? '' : '<div class="ph">' + esc(it.title) + '</div>') +
      (note ? '' : '<div class="tags">' + badges(it.flags.filter(function (b) { return b[1]; }).slice(0, 2)) + '</div>') +
      (!note && itemWatched(it) ? '<i class="chk">✓</i>' : '') +
      (p > 0 ? '<div class="prog"><i style="width:' + p + '%"></i></div>' : '') + '</div>' +
      '<div class="cap">' + cap + '</div></div>';
  }
  function rowHTML(title, list, wide, note, more) {
    if (!list.length && !more) return '';
    return '<div class="row" data-row="' + esc(title) + '"><h3>' + esc(title) + '</h3><div class="strip">' + list.map(function (it) { return cardHTML(it, wide, note && note(it)); }).join('') + (more || '') + '</div></div>';
  }
  function dispTitle(it) { var m = Meta.get(it.id); return (m && m.title) || it.title; }
  function byTitle(a, b) { return dispTitle(a).localeCompare(dispTitle(b)); }
  function byAdded(a, b) { return b.mtime - a.mtime; }

  var gridList = [], gridShown = 0, lastQuery = '', GRID_CHUNK = 60;
  function appendGrid() {                                      // big libraries: draw the grid in chunks as you scroll
    var g = $('#grid'); if (!g || gridShown >= gridList.length) return;
    var part = gridList.slice(gridShown, gridShown + GRID_CHUNK);
    g.insertAdjacentHTML('beforeend', part.map(function (it) { return cardHTML(it, false); }).join(''));
    gridShown += part.length;
  }
  /* Movies and TV Shows: in which order, and which of them. Each of the two pages remembers its own. */
  var SORTS = { title: 'A–Z', added: 'Newest first', rating: 'Best rated' };
  function view() { return Object.assign({ sort: 'title', fresh: false, genre: '' }, store.get('view', {})[filter]); }
  function setView(o) { var all = store.get('view', {}); all[filter] = Object.assign(view(), o); store.set('view', all); drawGrid(); }
  function genresOf(it) { return (Meta.get(it.id) || {}).genres || []; }
  function rated(it) { return (Meta.get(it.id) || {}).rating || 0; }
  function gridHTML() {                                        // the line above the grid; the rest is filled in by drawGrid
    var all = lib.items.filter(function (i) { return i.kind === filter; }), names = [];
    all.forEach(function (it) { genresOf(it).forEach(function (g) { if (names.indexOf(g) < 0) names.push(g); }); });
    var pill = function (what, value, text) { return '<button class="f tab" data-v="' + what + '" data-g="' + esc(value) + '" data-fid="v-' + what + esc(value) + '">' + esc(text) + '</button>'; };
    var list = Object.keys(follow).some(function (k) { return !follow[k].gone && (k.charAt(0) === 'm') === (filter === 'movie'); });
    return !all.length && !list ? '' : '<div class="grid-h">' + (filter === 'movie' ? 'Movies' : 'TV Shows') + ' <span id="g-n"></span></div>' +
      '<div class="seasons gsel">' + pill('sort', '', '') + pill('fresh', '', 'Not watched yet') + (list ? pill('follow', '', 'Following') : '') + (names.length > 1 ? '<i></i>' + pill('genre', '', 'All genres') + names.sort().map(function (g) { return pill('genre', g, g); }).join('') : '') + '</div><div class="grid" id="grid"></div>';
  }
  function drawGrid() {
    var v = view(), g = $('#grid'), all = lib.items.filter(function (i) { return i.kind === filter; });
    if (!g) return;
    if (v.genre && !all.some(function (it) { return genresOf(it).indexOf(v.genre) >= 0; })) v.genre = '';
    gridList = all.filter(function (it) { return (!v.fresh || !itemWatched(it)) && (!v.genre || genresOf(it).indexOf(v.genre) >= 0); })
      .sort(function (a, b) { return (v.sort === 'added' ? byAdded(a, b) : v.sort === 'rating' ? rated(b) - rated(a) : 0) || byTitle(a, b); });
    gridShown = 0; g.innerHTML = gridList.length ? '' : '<div class="empty-s">' + (all.length ? 'Nothing here with this choice.' : 'There are no ' + (filter === 'movie' ? 'films' : 'shows') + ' in your library now.') + '</div>';
    appendGrid();
    $('#g-n').textContent = gridList.length < all.length ? gridList.length + ' of ' + all.length : all.length;
    $$('.gsel .tab').forEach(function (b) {
      var what = b.getAttribute('data-v'), value = b.getAttribute('data-g');
      if (what === 'sort') b.textContent = 'Order: ' + SORTS[v.sort];
      b.classList.toggle('active', what === 'fresh' ? v.fresh : what === 'genre' && value === v.genre);
    });
  }
  function pickView(b) {
    var what = b.getAttribute('data-v'), k = Object.keys(SORTS), v = view();
    if (what === 'follow') { openFollow(); return; }
    setView(what === 'sort' ? { sort: k[(k.indexOf(v.sort) + 1) % k.length] } : what === 'fresh' ? { fresh: !v.fresh } : { genre: b.getAttribute('data-g') });
  }

  /* ---- what is still to come of a show: the next episode, or one that is out and not here yet ---- */
  function dayOf(date) { var p = date.split('-'); return new Date(+p[0], p[1] - 1, +p[2]); }
  function daysTo(date) { var n = new Date(); return Math.round((dayOf(date) - new Date(n.getFullYear(), n.getMonth(), n.getDate())) / 864e5); }
  function dayText(date) {
    var n = daysTo(date);
    return n === 0 ? 'today' : n === 1 ? 'tomorrow' : n === -1 ? 'yesterday' : dayOf(date).toLocaleDateString('en-GB', n > 1 && n < 7 ? { weekday: 'long' } : n < 0 ? { day: 'numeric', month: 'long' } : { weekday: 'short', day: 'numeric', month: 'long' });
  }
  function toCome(it, ahead) {                                 // -> {s, e, date, out: it can be had already} or null, for a film {what, date, out}; at most 90 days ahead, or that many
    ahead = ahead || 90;
    if (it.kind === 'movie') { var w = it.tmdb ? filmDate(it) : null; return w && daysTo(w.date) > -21 && daysTo(w.date) < ahead ? w : null; }
    var m = it.kind === 'tv' && Meta.get(it.id), f = m && onList(it), have = it.episodes.concat(pastOf(it) || [], f ? { season: f.s, ep: f.e } : [], f && f.from ? { season: f.from[0], ep: f.from[1] } : []);
    var lacks = function (x) {                                 // somebody on season 5 doesn't wait for season 37, unless that show is ticked on the list
      return x && x.s > 0 && (!it.episodes.length || (f && f.on) || have.some(function (e) { return e.season >= x.s - 1; })) && !have.some(function (e) { return e.season > x.s || (e.season === x.s && endOf(e) >= x.e); });
    };
    if (m && lacks(m.last) && daysTo(m.last.date) <= 0 && daysTo(m.last.date) > -21) return Object.assign({ out: true }, m.last);
    return m && lacks(m.soon) && daysTo(m.soon.date) >= 0 && daysTo(m.soon.date) < ahead ? m.soon : null;
  }
  /* A film on the list: when it can be seen next, or since when it can be watched at home. what: cinema, digital, disc or tv */
  function filmDate(it) {
    var d = (Meta.get(it.id) || {}).dates || {}, by = function (a, b) { return d[a] < d[b] ? -1 : 1; }, home = ['digital', 'disc', 'tv'].filter(function (k) { return d[k]; }).sort(by)[0];
    if (home && daysTo(d[home]) <= 0) return { what: home, date: d[home], out: true };
    var next = [home, 'cinema'].filter(function (k) { return k && d[k] && daysTo(d[k]) >= 0; }).sort(by)[0];
    return next ? { what: next, date: d[next] } : null;
  }
  var WHERE = { cinema: 'In cinemas', digital: 'Digital release', disc: 'Disc release', tv: 'On TV' };
  function coming() {
    return lib.items.concat(away()).filter(function (it) { return toCome(it) && follows(it); }).sort(function (a, b) { return toCome(a).date < toCome(b).date ? -1 : 1; });
  }
  function comeText(c) { return c.what ? WHERE[c.what] + ' ' + dayText(c.date) : 'S' + c.s + ' · E' + c.e + (c.out ? ' came out ' : ' ') + dayText(c.date); }
  function lookAhead() {
    var n = Object.keys(follow).length;
    keepShows();
    firstShows().then(function () { return askAbout(lib.items.filter(function (it) { return it.kind === 'tv'; }).concat(away().filter(follows))); }).then(function (news) {
      keepShows();                                             // only now it is known how far each of them is
      if (news || Object.keys(follow).length !== n) { libRev++; if (current === 'home') redrawHome(); else if (current === 'follow' && !asking) drawFollow(); }
      tellOut(); sendCalendar();
    });
  }
  /* The same for a calendar: everything that is announced, however far ahead. The Mac's helper keeps it, and a phone or computer can subscribe to it there. */
  var calSent = '', calTimer = null;
  function calendarRows() {                                    // -> [{k: number at TMDB, title, date, s, e, name}], for a film {k, title, date, what}
    var rows = [];
    return lib.items.concat(away()).filter(function (it) { return (it.kind === 'tv' || it.tmdb) && follows(it); }).reduce(function (before, it) {
      var m = Meta.get(it.id) || {}, put = function (x) { rows.push(Object.assign({ k: keyOf(it), title: dispTitle(it) }, x)); }, c = toCome(it, 1000);
      if (it.kind === 'movie') { Object.keys(m.dates || {}).forEach(function (w) { if (daysTo(m.dates[w]) > -21) put({ date: m.dates[w], what: WHERE[w] }); }); return before; }
      if (c && c.out) put({ date: c.date, s: c.s, e: c.e, name: c.name });
      return !c || !m.soon ? before : before.then(function () { return Meta.announced(it); }).then(function (eps) { eps.forEach(put); });
    }, Promise.resolve()).then(function () { return rows.sort(function (a, b) { return a.date < b.date ? -1 : a.date > b.date ? 1 : a.k < b.k ? -1 : a.k > b.k ? 1 : (a.e || 0) - (b.e || 0); }); });
  }
  function calendarAt() { var p = getCfg().profile || 'home'; return '/calendar' + (p === 'home' ? '' : '?profile=' + encodeURIComponent(p)); }
  function sendCalendar() {
    clearTimeout(calTimer);
    calTimer = setTimeout(function () {
      var base = tcBase(); if (!base || macUp === false || !Meta.enabled() || !(lib.items.length || Object.keys(follow).length)) return;
      calendarRows().then(function (rows) {
        var body = JSON.stringify({ rows: rows }); if (body === calSent) return;
        return json(base + calendarAt(), { method: 'POST', body: body }, 10000).then(function (j) { if (j.ok) { calSent = body; $('#f-cal').classList.remove('hidden'); } });
      }).catch(noop);
    }, 3000);
  }
  function askAbout(list) {                                    // asks TMDB about one title after the other -> is there anything new?
    return list.reduce(function (before, it) {
      return before.then(function (news) { return (it.tmdb ? Meta.recall(it) : Promise.resolve(false)).then(function (a) { return Meta.airing(it).then(function (b) { return news || a || b; }); }); });
    }, Promise.resolve(false));
  }
  /* Says once that a new episode or a film is out: on the home screen, and not on top of something else that is being said there. */
  var outTimer = null;
  function outKey(c) { return c.what || c.s + 'x' + c.e; }
  function tellOut() {
    var told = store.get('outTold', {}), list = coming().filter(function (it) { var c = toCome(it); return c.out && onList(it) && told[keyOf(it)] !== outKey(c); }), eps = [], films = [];
    clearTimeout(outTimer);
    if (!list.length || current !== 'home' || asking || document.hidden) return;
    if ($('#toast').classList.contains('show')) { outTimer = setTimeout(tellOut, 1500); return; }
    list.forEach(function (it) { var c = toCome(it); told[keyOf(it)] = outKey(c); if (c.what) films.push(dispTitle(it)); else eps.push(dispTitle(it) + ' S' + c.s + ' E' + c.e); });
    store.set('outTold', told);
    toast([eps.length ? 'New episode' + (eps.length > 1 ? 's' : '') + ' out: ' + someOf(eps) : '', films.length ? 'Out now: ' + someOf(films) : ''].filter(Boolean).join(' · '), 8000);
  }
  function someOf(names) { return names.length > 3 ? names.slice(0, 2).join(', ') + ' and ' + (names.length - 2) + ' more' : names.join(', '); }
  var LIST = '*list';                                          // the last card of that row leads to the list of these titles
  function listCard() {
    var n = lib.items.concat(away()).filter(function (it) { return (it.kind === 'tv' || it.tmdb) && onList(it) && follows(it); }).length;
    return '<div class="f card wide more" tabindex="-1" data-id="' + LIST + '"><div class="poster"><div class="ph">Following</div></div><div class="cap"><span>' + (n ? 'Everything you follow' : 'Follow a show or film') + '</span><small>' + (n ? n + (n === 1 ? ' title' : ' titles') : 'Know when it is out') + '</small></div></div>';
  }

  function drawSearch() {
    var g = $('#grid'), s = Names.fold(lastQuery); if (!g || filter !== 'search') return;
    var later = function (it) { return Names.fold(dispTitle(it)).indexOf(s) === 0 ? 0 : 1; };                     // titles that begin with it come first
    gridList = !s ? [] : lib.items.filter(function (i) { return Names.fold(dispTitle(i)).indexOf(s) >= 0 || Names.fold(i.title).indexOf(s) >= 0; })
      .sort(function (a, b) { return later(a) - later(b) || byTitle(a, b); });
    gridShown = 0; g.innerHTML = gridList.length ? '' : '<div class="empty-s">' + (s ? 'No matches for “' + esc(lastQuery) + '”' : 'Type to search your library') + '</div>';
    appendGrid();
  }
  function renderHome() {
    var rows = $('#rows'), html = '', of = function (kind) { return lib.items.filter(function (i) { return i.kind === kind; }); };
    $$('#s-home .tab[data-filter]').forEach(function (t) { t.classList.toggle('active', t.getAttribute('data-filter') === filter); });
    $('#s-home').classList.toggle('grid-mode', filter !== 'all');
    homeDrawn = homeState();
    if (filter === 'all') {
      html += rowHTML('Continue Watching', continuing(), true);
      var soon = coming().slice(0, 12), none = !lib.items.length, next = (!none || getCfg().url) && Meta.enabled() ? rowHTML('Coming Up', soon, true, function (it) { return comeText(toCome(it)); }, listCard()) : '';
      if (soon.length) html += next;
      html += rowHTML('Recently Added Movies', of('movie').sort(byAdded).slice(0, 24));
      html += rowHTML('Recently Added TV Shows', of('tv').sort(byAdded).slice(0, 24)) + (soon.length ? '' : next);      // nothing coming: only the way to the list, at the end
      if (none && next) html += '<div class="empty-s none">' + whyEmpty() + '</div>';      // nothing to play, but what is coming is still worth knowing
    } else if (filter === 'search') {
      html = '<div class="searchbar"><input class="f" id="q" type="text" placeholder="Search your library…" autocomplete="off" readonly></div><div class="grid" id="grid"></div>';
    } else html = gridHTML();
    rows.innerHTML = html; scrollTo_(rows, 'scrollTop', 0, true);
    if (filter === 'search') {
      var q = $('#q'), t = null; q.value = lastQuery;
      q.oninput = function () { lastQuery = q.value; clearTimeout(t); t = setTimeout(drawSearch, 200); };
      drawSearch();
    } else if (filter !== 'all') drawGrid();
    $('#empty').classList.toggle('hidden', !!html);
    if (html) return;
    $('#empty').innerHTML = lib.items.length ? 'Nothing here yet.' : whyEmpty();
    heroClear();
  }
  function whyEmpty() {
    return scanning ? 'Reading your library…<br><span id="scan-n"></span>'
      : !getCfg().url ? 'No library yet.<br>Open <b>Settings</b> to connect your WebDAV server.'
      : (scanProblem ? esc(scanProblem) : 'There are no videos in your library folders.') + '<br>Choose <b>Rescan</b> to try again, or check the <b>Settings</b>.';
  }
  /* Draw the library again without losing your place: the same title in the same row, or else the one that took its place. */
  function placeOf(el) {
    var box = el && el.closest && el.closest('.row, .grid');
    return box && el.classList.contains('card') ? { id: el.getAttribute('data-id'), row: box.getAttribute('data-row'), i: $$('.card', box).indexOf(el) } : null;
  }
  function cardAt(p) {
    if (!p) return null;
    if (filter !== 'all') { var k = gridList.map(function (it) { return it.id; }).indexOf(p.id); if (k < 0) k = Math.min(p.i, gridList.length - 1); while (gridShown <= k && $('#grid')) appendGrid(); }
    var box = $$('#rows .row, #rows .grid').filter(function (r) { return r.getAttribute('data-row') === p.row; })[0], cards = box ? $$('.card', box) : [];
    var same = function (c) { return c.getAttribute('data-id') === p.id; };
    return cards.filter(same)[0] || cards[Math.min(p.i, cards.length - 1)] || $$('#rows .card').filter(same)[0] || null;
  }
  function refreshHome() {
    var a = asking && current === 'home' ? asking.el : document.activeElement, mine = $('#rows').contains(a), el = mine ? a : lastFocus.home, p = placeOf(el), fid = !p && el && $('#rows').contains(el) && el.getAttribute('data-fid');
    if (filter === 'search') { drawSearch(); homeDrawn = homeState(); } else renderHome();
    lastFocus.home = cardAt(p) || (fid && $$('#rows [data-fid]').filter(function (b) { return b.getAttribute('data-fid') === fid; })[0]) || (el && document.body.contains(el) ? el : null) || $('#s-home .card') || $('#s-home .tab.active');
    if (asking && mine) asking.el = lastFocus.home;            // drawn again behind a question: that is where it leads back to
    return lastFocus.home;
  }
  function redrawHome() {                                      // something changed while the library is on screen
    var a = document.activeElement, mine = a === document.body || $('#rows').contains(a), t = refreshHome();
    if (mine) focusEl(t, true);
  }
  var today = isoDay(Date.now());
  function newDay() {                                          // the app stays open for days: what was "tomorrow" is "today" now
    var d = isoDay(Date.now());
    if (current === 'home') { if (homeDrawn !== homeState()) redrawHome(); }
    else if (current === 'follow' && !asking && d !== today) drawFollow();
    today = d;
  }
  function setFilter(f) {
    filter = f; renderHome();
    if (f === 'search') { edit($('#q')); return; }
    focusEl($('#s-home .tab.active'));
    var c = $('#s-home .card'); if (c) heroFor(c.getAttribute('data-id'));
  }
  function findItem(id) { return lib.items.filter(function (i) { return i.id === id || (i.aka && i.aka.indexOf(id) >= 0); })[0]; }

  function heroClear() { $('#hero-title').textContent = ''; $('#hero-meta').innerHTML = ''; $('#hero-overview').textContent = ''; $('#hero-badges').innerHTML = ''; setBackdrop(''); }
  var lastBackdrop = '';
  function setBackdrop(url) {
    var b = $('#backdrop');
    if (url === lastBackdrop) return;
    lastBackdrop = url;
    if (!url) { b.classList.remove('on'); return; }
    var im = new Image();
    im.onload = function () { if (url !== lastBackdrop) return; b.style.backgroundImage = 'url(' + url + ')'; b.classList.add('on'); };
    im.src = url;
  }
  function metaLine(it, m) {
    var meta = [];
    if (m.rating) meta.push('<span class="star">★ ' + m.rating + '</span>');
    if (m.year || it.year) meta.push(m.year || it.year);
    if (it.kind === 'tv') { if (m.seasons || it.episodes.length) meta.push(m.seasons ? m.seasons + ' Season' + (m.seasons > 1 ? 's' : '') : it.episodes.length + ' episodes'); }
    else if (m.runtime) meta.push(mins(m.runtime));
    if (m.genres && m.genres.length) meta.push(m.genres.slice(0, 3).join(', '));
    var c = toCome(it); if (c) meta.push(c.what ? comeText(c) : c.out ? 'S' + c.s + ' E' + c.e + ' came out ' + dayText(c.date) : 'Next: S' + c.s + ' E' + c.e + ', ' + dayText(c.date));
    return meta.map(function (x) { return '<span>' + x + '</span>'; }).join('');
  }
  var heroTimer = null;
  function heroFor(id) {
    var it = id === LIST ? { id: id, title: 'Following', flags: [], episodes: [] } : findItem(id) || awayOf(id); if (!it) return;
    var m = id === LIST ? { overview: 'The shows you have or had in your library, and the shows and films you have added. Lantern looks every day whether there is something new. Take off the list what you don’t want to hear about any more.' } : Meta.get(it.id) || {}, words = function () {
      if (filter !== 'all') return;
      $('#hero-title').textContent = m.title || it.title;
      $('#hero-badges').innerHTML = badges(it.flags);
      $('#hero-meta').innerHTML = metaLine(it, m);
      $('#hero-overview').textContent = m.overview || '';
    }, held = fast;
    if (!held) words();                                        // running along a row with the key held down: only for the title you stop at
    clearTimeout(heroTimer);
    heroTimer = setTimeout(function () { if (held) words(); setBackdrop(m.backdrop || ''); }, 180);
  }

  function fetchMetadata() {
    if (!Meta.enabled()) return;
    var todo = lib.items.filter(function (it) { return Meta.missing(it.id) && it.title !== 'Unknown'; }), left = todo.length;
    if (!left) { lookAhead(); moreGenres(); tellHelper(); findDays(); }
    function done() {
      if (--left > 0) return;
      lookAhead(); moreGenres(); tellHelper(); findDays(); publish(1500);
      var before = lib.items.length;
      lib.items = mergeByTmdb(lib.items);
      if (lib.items.length === before) return;                   // some titles turned out to be the same show
      carryHistory(lib.items); libRev++;
      if (current === 'home') redrawHome();
    }
    function next() {
      var it = todo.shift(); if (!it) return;
      Meta.lookup(it).then(function (m) {
        if (m && !m.none) $$('#s-home .card[data-id="' + CSS.escape(it.id) + '"]').forEach(function (card) {
          var p = $('.poster', card), img = artOf(m, card.classList.contains('wide')), ph = $('.ph', p);
          if (img) { p.style.backgroundImage = 'url(' + img + ')'; if (ph) ph.remove(); }
          $('.cap span', card).textContent = m.title || it.title;
          if (card === document.activeElement) heroFor(it.id);
        });
      }).catch(noop).then(function () { done(); next(); });
    }
    for (var i = 0; i < 4; i++) next();
  }

  /* Daily shows go by the date in their files' names. Once TMDB has said which episodes those are, the library is put together again. */
  function findDays() {
    lib.items.reduce(function (before, it) {
      var days = it.episodes.map(function (e) { return e.day; }).filter(Boolean);
      return !days.length ? before : before.then(function (news) { return Meta.findDays(idsOf(it), days).then(function (more) { return news || more; }); });
    }, Promise.resolve(false)).then(function (news) {
      if (!news) return;
      if (current === 'player') { libSig = ''; return; }       // the next look at the server does it
      lib.items = buildLibrary(store.get('files', [])); libRev++; keepShows(); tellHelper(); publish(1500);
      if (current === 'home') redrawHome(); else if (current === 'detail' && !asking) { var it = findItem(detailId); if (it) { detailSeason = null; renderDetail(it, 'd-play'); } }
    });
  }

  /* Titles looked up by an older version have no genres yet. One after the other, there is no hurry. */
  function moreGenres() {
    var todo = lib.items.filter(function (it) { var m = Meta.get(it.id); return m && !m.none && !m.genres; }), some = todo.length;
    (function next() {
      var it = todo.shift(); if (it) { Meta.details(it).then(next); return; }
      if (some && current === 'home' && (filter === 'movie' || filter === 'tv')) redrawHome();
    })();
  }
  /* The Mac's helper gets everything ready for a new file before anybody watches it. It knows the files, but not which title of TMDB each of them is. */
  function tellHelper() {
    var list = [], base = tcBase();
    if (!base || macUp === false) return;
    lib.items.forEach(function (it) {
      var m = Meta.get(it.id); if (!m || !m.tmdb) return;
      entriesOf(it).forEach(function (e) { list.push([pathKey(e.file.url), it.kind, m.tmdb, e.season || 0, e.ep || 0]); });
    });
    var body = JSON.stringify({ files: list });
    if (!list.length || body === told) return;
    json(base + '/library', { method: 'POST', body: body }, 10000).then(function (j) { if (j.ok) told = body; }).catch(noop);
  }
  var told = '';

  /* ---- Continue Watching on the TV's own home screen, for a home screen that shows what the apps recommend ---- */
  var cardsOut = '', cardTimer = null;
  function publish(ms) { clearTimeout(cardTimer); cardTimer = setTimeout(sendCards, ms); }
  function sendCards() {
    if (!(window.PalmServiceBridge || TV.google) || !lib.items.length) return;
    var more = [];
    var part = function (type, id, title, note, pic) {
      var im = { url: pic, width: pic ? 300 : 0, height: pic ? 169 : 0, bgColor: '' };
      return { type: type, contentId: id, titleText: title, category: note, image: im, image_4k: im, promotionId: '', onClick: { targetAppId: TV.APP, contentId: id, launchParam: id ? { contentTarget: id } : null } };
    };
    var list = continuing().slice(0, 12).map(function (it) {
      var m = Meta.get(it.id) || {}, n = it.kind === 'tv' ? nextEp(it) : null, e = n ? n.ep : it.versions[it.vi || 0], p = (!n || n.resume) && progress[e.file.url];
      more.push({ id: it.id, title: dispTitle(it), note: m.overview || '', pic: (m.backdrop || m.poster || '').replace(/\/w\d+\//, '/w780/'), tv: !!n, s: n ? e.season : 0, e: n ? e.ep : 0, pos: p ? Math.round(p.pos) : 0, dur: p ? Math.round(p.dur) : 0, at: lastAt(it) });
      return part('content', it.id, dispTitle(it), [n ? epNo(e, true) : '', p ? Math.max(1, Math.round((p.dur - p.pos) / 60)) + ' min left' : ''].filter(Boolean).join(' · ') || 'Continue', (m.backdrop || m.poster || '').replace(/\/w\d+\//, '/w300/'));
    }), sig = JSON.stringify(TV.google ? more : list);
    if (sig === cardsOut) return;
    TV.cards([part('title', '', 'Lantern', '', '')].concat(list), more).then(function () { cardsOut = sig; }, noop);
  }
  /* Lantern was opened with one of those cards: go on with that title right away. */
  var wanted = '';
  function launched(p) {
    if (typeof p === 'string') try { p = JSON.parse(p); } catch (e) { p = null; }
    if (p && p.contentTarget) { wanted = String(p.contentTarget); openWanted(); }
  }
  function openWanted() {
    var it = wanted && findItem(wanted); if (!it) return;      // the library hasn't been read yet: takeOver asks again
    wanted = '';
    if (asking) { asking = null; $('#ask').classList.add('hidden'); }
    if (current === 'player') {
      if (qItem && idsOf(qItem).indexOf(it.id) >= 0 && loaded) { if (video.paused) togglePlay(); return; }
      stopPlayer();
    }
    stack = []; current = 'home'; applyScreen(); openDetail(it.id); $('#d-play').click();
  }

  /* ---------- detail ---------- */
  var detailId = null, detailSeason = null, detailEpUrl = null, detailRev = 0;
  function focusedFid() { var a = document.activeElement; return a && a.getAttribute ? a.getAttribute('data-fid') : null; }

  function openDetail(id, fid) {
    var it = findItem(id); if (!it) return;
    if (it.kind === 'movie') pickVersion(it);
    var known = Meta.get(it.id), next = it.kind === 'tv' ? nextEp(it).ep : it.versions[it.vi];
    show('detail');                                             // first, so that the page can be measured while it is drawn
    detailId = it.id; detailEpUrl = null; detailSeason = next.season;
    renderDetail(it, fid || 'd-play');
    warm(next.file, 300);
    Meta.lookup(it).then(function (m) { return m && !m.none ? Meta.details(it) : false; }).then(function (news) { return Meta.airing(it).then(function (n) { return news || n; }); }).then(function (news) {
      if ((news || Meta.get(it.id) !== known) && current === 'detail' && detailId === it.id) renderDetail(it, focusedFid());
    });
  }

  function renderDetail(it, focusFid) {
    var m = Meta.get(it.id) || {}, el = $('#s-detail'), isTv = it.kind === 'tv', me = ++detailRev;
    var n = isTv ? nextEp(it) : null, target = isTv ? n.ep : it.versions[it.vi || 0], list = isTv ? it.episodes : [target];
    var resume = isTv && !n.resume ? null : progress[target.file.url], name = isTv ? epNo(target) : '';
    var label = resume ? '▶ Resume ' + (isTv ? name + ' · ' : '') + fmt(resume.pos) : isTv ? (n.upNext ? '▶ Up Next · ' : '▶ Play ') + name : '▶ Play';
    var fl = isTv ? it.flags : target.flags, seasons = [];
    it.episodes.forEach(function (e) { if (seasons.indexOf(e.season) < 0) seasons.push(e.season); });
    if (isTv && seasons.indexOf(detailSeason) < 0) detailSeason = seasons[0];
    var btn = function (id, text, cls) { return '<button class="f btn' + (cls || '') + '" id="' + id + '" data-fid="' + id + '">' + text + '</button>'; };

    var ov = m.overview || (Meta.enabled() ? '' : 'Add a TMDB API key in Settings to see posters and descriptions.');
    el.innerHTML =
      '<div class="d-top"><div class="d-badges">' + badges(fl) + '</div>' +
      '<h1>' + esc(m.title || it.title) + '</h1>' +
      (m.tagline ? '<div class="tagline">' + esc(m.tagline) + '</div>' : '') +
      '<div class="hero-meta">' + metaLine(it, m) + '</div>' +
      '<p class="ov" id="d-ov" data-def="' + esc(ov) + '">' + esc(ov) + '</p>' +
      (isTv && m.cast && m.cast.length ? '<div class="cast"><b>Starring</b> ' + esc(m.cast.join(', ')) + '</div>' : '') +
      '<div class="btns">' + btn('d-play', label, ' primary') + (resume ? btn('d-start', 'Play from start') : '') +
      (!isTv && it.versions.length > 1 ? btn('d-ver', 'Version: ' + esc(vlabel(fl)) + ' (' + ((it.vi || 0) + 1) + '/' + it.versions.length + ')') : '') +
      (isTv ? btn('d-epwatch', epWatchLabel(it)) : '') +
      (isTv && it.episodes.length > 2 ? btn('d-mix', 'Shuffle') : '') +
      btn('d-watch', isTv ? (seasonDone(it) ? 'Mark season unwatched' : 'Mark season watched') : (itemWatched(it) ? 'Mark unwatched' : 'Mark watched')) +
      btn('d-del', 'Delete…', ' del') +
      '</div></div>' + '<div class="d-corner">' + (m.trailer ? '<button class="f pill" id="d-trail" data-fid="d-trail">Trailer</button>' : '') + (isTv && m.cast && m.cast.length ? '<button class="f pill" id="d-folk" data-fid="d-folk">Cast</button>' : '') + (Meta.enabled() ? '<button class="f pill" id="d-fix" data-fid="d-fix">Wrong title?</button>' : '') + '</div>' +       // in the corner: with the longest labels the line above is full
      (isTv ? '<div class="d-low"><div class="seasons">' + seasons.map(function (s) { return '<button class="f tab' + (s === detailSeason ? ' active' : '') + '" data-s="' + s + '" data-fid="s' + s + '">' + (s ? 'Season ' + s : 'Specials') + '</button>'; }).join('') + '</div>' +
        '<div class="strip eps" id="d-eps"></div><div class="dhint">On an episode: Yellow button marks it watched or unwatched &nbsp;·&nbsp; Red button deletes it</div></div>' : '<div class="d-low hidden" id="d-cast"><h3>Cast</h3><div class="strip"></div></div>');
    setBackdrop(m.backdrop || '');

    var idx = list.indexOf(target);
    $('#d-play').onclick = function () { play(list, idx, true, it); };
    if (resume) $('#d-start').onclick = function () { play(list, idx, false, it); };
    if ($('#d-ver')) $('#d-ver').onclick = function () { it.vi = ((it.vi || 0) + 1) % it.versions.length; warm(it.versions[it.vi].file, 800); renderDetail(it, 'd-ver'); };
    $('#d-watch').onclick = function () {
      var some = isTv ? it.episodes.filter(function (e) { return e.season === detailSeason; }) : it.versions;
      setWatched(some.map(function (e) { return e.file.url; }), !(isTv ? seasonDone(it) : itemWatched(it)));
      renderDetail(it, 'd-watch');
    };
    $('#d-del').onclick = function () { askDelete(); };
    if ($('#d-fix')) $('#d-fix').onclick = function () { openFix(it); };
    if ($('#d-folk')) $('#d-folk').onclick = function () { openFolk(it); };
    if (!isTv) Meta.cast(it).then(function (list) {
      var box = $('#d-cast'), strip = $('.strip', box); if (me !== detailRev || !list.length) return;
      strip.innerHTML = list.slice(0, 30).map(function (c) { return '<div class="f act" tabindex="-1" data-fid="a' + c.id + '">' + portrait(c, 'face') + '<b>' + esc(c.name) + '</b><small>' + esc(c.role) + '</small></div>'; }).join('');
      strip.onclick = function (e) { var a = e.target.closest('.act'); if (a) openPerson(list[$$('.act', strip).indexOf(a)], it); };
      box.classList.remove('hidden');
      if (current === 'detail' && /^a\d/.test(focusFid || '') && !asking) focusEl($('[data-fid="' + focusFid + '"]', strip), true);
    });
    if ($('#d-trail')) $('#d-trail').onclick = function () { showTrailer(m.trailer); };
    if ($('#d-mix')) $('#d-mix').onclick = function () { shuffle(it); };
    if (isTv) {
      var eps = it.episodes.filter(function (e) { return e.season === detailSeason; }), strip = $('#d-eps'), drawn = null;
      var here = [epByUrl(it, detailEpUrl), target, eps[0]].filter(function (e) { return e && e.season === detailSeason; })[0];      // the episode to land on when you go down to the list
      $('#d-epwatch').onclick = function () { var u = (epByUrl(it, detailEpUrl) || target).file.url; setWatched([u], !watched[u]); renderDetail(it, 'd-epwatch'); };
      $('.seasons', el).onclick = function (e) { var b = e.target.closest('.tab'); if (b) { detailSeason = +b.getAttribute('data-s'); detailEpUrl = null; renderDetail(it, 's' + detailSeason); } };
      strip.onclick = function (e) { var c = e.target.closest('.epc'), ep = c && epByUrl(it, c.getAttribute('data-url')); if (ep) play(list, list.indexOf(ep), true, it); };
      var draw = function (arr) {
        var names = {}, sig = JSON.stringify(arr), fid = focusedFid(), left = strip.scrollLeft;
        if (sig === drawn) return;
        drawn = sig; arr.forEach(function (x) { names[x.n] = x; });
        strip.innerHTML = eps.map(function (e) {
          var nm = names[e.ep] || {}, u = e.file.url, p = pct(u);
          return '<div class="f epc' + (e === here ? ' here' : '') + '" tabindex="-1" data-url="' + esc(u) + '" data-fid="e' + e.ep + '" data-ov="' + esc(nm.name ? epNo(e, true) + ' — ' + nm.name + (nm.overview ? '. ' + nm.overview : '') : '') + '">' +
            '<div class="still"' + (nm.still ? ' style="background-image:url(' + esc(nm.still) + ')"' : '') + '><span class="eno">' + (e.day ? +e.day.slice(8) : numOf(e)) + '</span>' +
            (watched[u] ? '<i class="chk">✓</i>' : '') + (p ? '<div class="prog"><i style="width:' + p + '%"></i></div>' : '') + '</div>' +
            '<div class="et"><b>' + (e.day ? epNo(e) : numOf(e) + '. ' + esc(nm.name || 'Episode ' + e.ep)) + '</b><div class="eicons">' + (nm.runtime ? '<small>' + mins(nm.runtime) + '</small>' : '') + icons(e.flags) + '</div></div></div>';
        }).join('');
        scrollTo_(strip, 'scrollLeft', left, true);
        if (/^e\d/.test(fid || '')) focusEl($('[data-fid="' + fid + '"]', strip), true);
      };
      draw(Meta.seasonNow(m.tmdb, detailSeason));                                            // what is known already, at once
      var h = $('.here', strip); if (h) scrollTo_(strip, 'scrollLeft', h.offsetLeft - strip.clientWidth * 0.1, true);
      Meta.season(m.tmdb, detailSeason, endOf(eps[eps.length - 1])).then(function (arr) { if (me === detailRev && arr.length) draw(arr); });
    }
    if (current === 'detail' && focusFid && !asking) focusEl($('[data-fid="' + focusFid + '"]', el) || $('#d-play'), true);
  }
  /* ---------- who plays in it, and where you know them from ---------- */
  var folk = null, whom = null;                                // the pages: folk = { it, list } the cast of a show, whom = { c: one of them, it: the title you came from, d: what TMDB knows, rows }
  function portrait(c, cls) { return '<div class="' + cls + '"' + (c.photo ? ' style="background-image:url(' + esc(c.photo) + ')"' : '') + '>' + (c.photo ? '' : esc((c.name || c.title || ' ').charAt(0))) + '</div>'; }
  function openFolk(it) {
    var f = folk = { it: it, list: null };
    $('#a-list').innerHTML = ''; show('cast'); drawFolk();
    Meta.cast(it).then(function (l) { f.list = l; if (f === folk && current === 'cast') drawFolk(); });
  }
  function drawFolk(fid) {
    $('#a-head').textContent = dispTitle(folk.it); $('#a-sum').textContent = folk.list && folk.list.length ? 'OK shows what else you know them from' : '';
    $('#a-list').innerHTML = !folk.list ? '<div class="empty-s">Looking…</div>' : folk.list.map(function (c, i) {
      return '<div class="f crow" tabindex="-1" data-i="' + i + '" data-fid="a' + c.id + '">' + portrait(c, 'cpic face') + '<p><b>' + esc(c.name) + '</b><small>' + esc(c.role) + '</small></p><em class="wide">' + (c.n ? c.n + (c.n === 1 ? ' episode' : ' episodes') : '') + '</em></div>';
    }).join('') || '<div class="empty-s">TMDB doesn’t say who plays in it.</div>';
    if (!asking) focusEl((fid && $('#a-list [data-fid="' + fid + '"]')) || $('#a-list .crow'), true);
  }
  $('#a-list').onclick = function (e) { var r = e.target.closest('.crow'); if (r) openPerson(folk.list[+r.getAttribute('data-i')], folk.it); };

  /* The titles somebody here has or had: { key of the title: that in words }. The shows are on the list; of films whose files are gone the addresses are remembered for a while. */
  function mine() {
    var out = {}, here = {};
    lib.items.forEach(function (it) { entriesOf(it).forEach(function (e) { here[e.file.url] = 1; }); });
    Object.keys(follow).forEach(function (k) { var f = follow[k]; if (f.s) out[k] = f.e ? 'You had it up to S' + f.s + ' E' + f.e : 'You had season ' + f.s; });
    Object.keys(watched).concat(Object.keys(progress)).forEach(function (u) {
      if (here[u]) return;
      [1, 0].forEach(function (near) { var x = Names.parse(fileOf(u), near), m = x.kind === 'movie' && Meta.get('m:' + normKey(x.title) + ':' + (x.year || '')); if (m && m.tmdb) out['m' + m.tmdb] = 'You had it'; });
    });
    lib.items.forEach(function (it) { var k = keyOf(it); if (k) out[k] = 'In your library'; });
    return out;
  }
  /* -> { know: the ones from above, other: the best known of the rest }, both without the title you came from */
  function knownFrom(d, it) {
    var had = mine(), k0 = keyOf(it), all = d.list.filter(function (x) { return keyOf(x) !== k0; }), know = all.filter(function (x) { x.had = had[keyOf(x)] || ''; return x.had; });
    return { know: know, other: all.filter(function (x) { return !x.had && x.worth > 0; }).slice(0, know.length > 4 ? 12 : 20) };
  }
  function lifeText(d) {
    var y = function (s) { return +s.slice(0, 4); }, day = function (s) { return /^\d{4}-\d\d-\d\d$/.test(s) ? dayOf(s).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' }) : s; };
    if (!d.born) return '';
    var end = d.died || isoDay(Date.now()), age = y(end) - y(d.born) - (end.slice(5) < d.born.slice(5) ? 1 : 0);
    return (d.died ? day(d.born) + ' – ' + day(d.died) + ' (' + age + ')' : 'Born ' + day(d.born) + ' (' + age + ')') + (d.place ? ' · ' + d.place : '');
  }
  function openPerson(c, it) {
    var w = whom = { c: c, it: it, d: null, rows: [] };
    $('#w-list').innerHTML = ''; show('person'); drawPerson();
    Meta.person(c.id).then(function (d) { w.d = d || { list: [], none: true }; if (w === whom && current === 'person') drawPerson(); });
  }
  function drawPerson(fid) {
    var c = whom.c, d = whom.d, k = d && knownFrom(d, whom.it), row = function (x, i) {
      return '<div class="f crow tall" tabindex="-1" data-i="' + i + '" data-fid="t' + keyOf(x) + '"><span class="cpic"' + (x.poster ? ' style="background-image:url(' + esc(x.poster.replace('/w342/', '/w154/')) + ')"' : '') + '></span><p><b>' + esc(x.title) + '<i>' + esc([x.year, x.kind === 'tv' ? 'Show' : 'Film'].filter(Boolean).join(' · ')) + '</i></b><small>' +
        esc((x.as ? 'as ' + x.as : '') + (x.kind === 'tv' && x.n ? (x.as ? ', ' : '') + x.n + (x.n === 1 ? ' episode' : ' episodes') : '')) + '</small></p><em class="wide">' + esc(x.had || '') + '</em></div>';
    };
    $('#w-face').outerHTML = portrait(c, 'face').replace('<div', '<div id="w-face"');
    $('#w-head').textContent = c.name; $('#w-sum').textContent = [c.role ? 'as ' + c.role : '', d ? lifeText(d) : ''].filter(Boolean).join(' · ').replace(/^a/, 'A');
    whom.rows = k ? k.know.concat(k.other) : [];
    $('#w-list').innerHTML = !d ? '<div class="empty-s">Looking…</div>' : d.none ? '<div class="empty-s">TMDB didn’t answer. Try again in a moment.</div>' :
      (k.know.length ? '<h3>You know them from</h3>' + k.know.map(row).join('') : '') + (k.other.length ? '<h3>' + (k.know.length ? 'Also known for' : 'Known for') + '</h3>' + k.other.map(function (x, i) { return row(x, k.know.length + i); }).join('') : '') || '<div class="empty-s">Nothing else is known.</div>';
    if (!asking) focusEl((fid && $('#w-list [data-fid="' + fid + '"]')) || $('#w-list .crow'), true);
  }
  $('#w-list').onclick = function (e) {
    var r = e.target.closest('.crow'), x = r && whom.rows[+r.getAttribute('data-i')], k = x && keyOf(x), it = k && lib.items.filter(function (i) { return keyOf(i) === k; })[0];
    if (it) openDetail(it.id); else if (x) askTitle(x);
  };
  /* A title that isn't in the library: what it is about, its trailer, and whether to follow it. */
  function askTitle(x) {
    var f = follow[keyOf(x)], on = f && !f.gone && follows({ id: f.id, kind: x.kind, tmdb: x.tmdb }), list = [{ title: 'Trailer', sub: 'Opens the YouTube app', go: function () {
      Meta.trailer(x.kind, x.tmdb).then(function (key) { if (key) { closeQuestion(); showTrailer(key); } else toast('There is no trailer for it.', 3500); }, function () { toast('TMDB didn’t answer. Try again in a moment.', 3500); });
    } }];
    if (x.kind === 'tv' || !x.date || daysTo(x.date) > -200) list.push(on ? { title: 'Stop following', go: function () { closeQuestion(); dropShow(x); } } : { title: 'Follow', sub: x.kind === 'tv' ? 'Lantern tells you when it goes on' : 'Lantern tells you when it comes out', go: function () { closeQuestion(); addShow(x); } });
    question(x.title + (x.year ? ' (' + x.year + ')' : ''), x.overview.length > 420 ? x.overview.slice(0, 400).replace(/\s+\S*$/, '') + ' …' : x.overview || 'There is no description.', list.concat({ title: 'Close', go: function () { closeQuestion(); } }));
  }
  function showTrailer(key) { TV.trailer(key).catch(function () { toast('The YouTube app didn’t open. Is it installed on this TV?', 5000); }); }
  function epByUrl(it, url) { return it.episodes.filter(function (e) { return e.file.url === url; })[0]; }
  function epWatchLabel(it) {
    var e = epByUrl(it, detailEpUrl) || nextEp(it).ep;
    return 'Mark ' + epNo(e) + (watched[e.file.url] ? ' unwatched' : ' watched');
  }
  function seasonDone(it) {
    var eps = it.episodes.filter(function (e) { return e.season === detailSeason; });
    return eps.length > 0 && eps.every(function (e) { return !!watched[e.file.url]; });
  }
  function epInfo(card) {
    var ov = $('#d-ov'); if (!ov) return;
    var txt = card ? card.getAttribute('data-ov') : '';
    ov.textContent = txt || ov.getAttribute('data-def') || '';
  }
  function toggleWatched(url) {
    var it = findItem(detailId);
    setWatched([url], !watched[url]);
    if (it && current === 'detail') renderDetail(it, focusedFid());
  }

  /* The same two things for a remote without coloured buttons: OK held down (Google TV), or the Menu key of a keyboard. */
  function episodeMenu(url) {
    var it = findItem(detailId), e = it && epByUrl(it, url), nm = e && Meta.seasonNow((Meta.get(it.id) || {}).tmdb, e.season).filter(function (x) { return x.n === e.ep; })[0]; if (!e || current !== 'detail') return;
    question(epNo(e, true, true) + (nm && nm.name ? ' — ' + nm.name : ''), '', [
      { title: watched[url] ? 'Mark unwatched' : 'Mark watched', first: true, go: function () { closeQuestion(); toggleWatched(url); } },
      { title: 'Delete…', del: true, go: function () { closeQuestion(); askDelete(url); } },
      { title: 'Close', go: function () { closeQuestion(); } }]);
  }

  /* ---------- deleting files ---------- */
  function bytes(files) { return files.reduce(function (s, f) { return s + (f.size || 0); }, 0); }
  function sizeOf(files) { return sizeText(bytes(files)); }
  function sizeText(n) { return n >= 1e9 ? (n / 1e9).toFixed(1) + ' GB' : Math.max(1, Math.round(n / 1e6)) + ' MB'; }
  function eList(eps) {                                        // "S5 E1–E3, E7"
    var out = '', s = null, from = null, last = null, close = function () { if (last !== null && last !== from) out += (last === from + 1 ? ', E' : '–E') + last; };
    eps.forEach(function (e) {
      if (e.season === s && e.ep === last + 1) { last = endOf(e); return; }
      close(); if (e.day) { out += (out ? ', ' : '') + epNo(e); s = null; return; }
      out += (out ? ', ' : '') + (e.season !== s ? 'S' + e.season + ' ' : '') + 'E' + e.ep; s = e.season; from = e.ep; last = endOf(e);
    });
    close(); return out;
  }
  /* The files of these episodes or versions, with every other copy of them that is still there, such as the original of a converted one:
     otherwise that copy would take its place in the library. twins: only copies with the same name (one version of a film out of several). */
  function filesNow() { var now = {}; store.get('files', []).forEach(function (f) { now[f.url] = f; }); return now; }
  function filesOf(entries, twins, now) {
    var out = [], id = function (f) { return f.rel.concat(f.name.replace(/\.[^.]+$/, '')).join('/').toLowerCase(); };
    var add = function (f) { if (f && out.indexOf(f) < 0) out.push(f); };
    now = now || filesNow();
    entries.forEach(function (e) {
      add(now[e.file.url]);
      (twins || entries).forEach(function (x) { if (twins || x === e) x.alts.forEach(function (u) { if (now[u] && (!twins || id(now[u]) === id(e.file))) add(now[u]); }); });
    });
    return out;
  }
  function askDelete(url) {
    var it = findItem(detailId), m = it && Meta.get(it.id) || {}, list = [];
    if (!it || current !== 'detail' || asking) return;
    var add = function (title, note, entries, twins, what) {
      var files = filesOf(entries, twins), names = WebDAV.rootNames(), dirs = [];
      if (!files.length) return;
      files.forEach(function (f) { var n = names[f.root || 0]; if (n && dirs.indexOf(n) < 0) dirs.push(n); });
      list.push({ title: title, sub: [note, (files.length > 1 ? files.length + ' files' + (dirs.length > 1 ? ' in ' + dirs.join(' and ') : '') + ', ' : '') + sizeOf(files)].filter(Boolean).join(' · '), del: true, go: function () { deleteFiles(it, files, what || title); } });
    };
    if (it.kind === 'tv') {
      var seenAt = function (e) { return watched[e.file.url] || 0; }, here = it.episodes.filter(function (e) { return e.season === detailSeason; }), all = it.episodes.filter(seenAt), seen = here.filter(seenAt);
      var one = epByUrl(it, url || detailEpUrl) || seen.slice().sort(function (a, b) { return seenAt(b) - seenAt(a); })[0] || here[0];
      var nm = Meta.seasonNow(m.tmdb, one.season).filter(function (x) { return x.n === one.ep; })[0], season = detailSeason ? 'season ' + detailSeason : 'the specials';
      add(epNo(one) + (nm && nm.name ? ' — ' + nm.name : ''), seenAt(one) ? 'Watched' : progress[one.file.url] ? 'Not finished yet' : 'Not watched yet', [one]);
      if (seen.length && !(seen.length === 1 && seen[0] === one)) add(seen.length === 1 ? 'The watched episode of ' + season : 'All ' + seen.length + ' watched episodes of ' + season, eList(seen), seen);
      if (all.length > seen.length) add(all.length === 1 ? 'The watched episode of the show' : 'All ' + all.length + ' watched episodes of the show', eList(all), all);
    } else {
      var v = it.versions[it.vi || 0], many = it.versions.length > 1, state = itemWatched(it) ? 'Watched' : it.versions.some(function (x) { return progress[x.file.url]; }) ? 'Not finished yet' : 'Not watched yet';
      if (many) add('Only this version: ' + vlabel(v.flags), '', [v], it.versions, dispTitle(it) + ', ' + vlabel(v.flags));
      add(many ? 'The film, all ' + it.versions.length + ' versions' : 'This film', state, it.versions, null, dispTitle(it));
    }
    list.push({ title: 'Cancel', go: function () { closeQuestion(); } });
    askAway(list);
  }
  function atPutio() { return /(^|[\/@.])put\.io([:\/]|$)/i.test(getCfg().url); }
  function forGood() { return atPutio() ? 'put.io keeps deleted files in its trash for 14 days, unless you have turned the trash off.' : 'Deleted files can’t be brought back from here.'; }
  function askAway(list) {
    question('Delete from ' + (atPutio() ? 'put.io' : 'the server') + '?', 'This deletes the files themselves, not only the entry in Lantern. ' + forGood(), list);
  }
  /* Back from the player with something finished: may it go? The harmless answer has the cursor. sat: since when this sitting lasts. Not after shuffling, and not when the sleep timer is about to end the evening. */
  var sat = 0;
  function justSeen() {
    var now = filesNow(), it = qItem;
    if (!it || !queue || mixed || !sat || store.get('askSeen', true) === false || night || (sleep && sleep.at && sleep.at - Date.now() < 9e4)) return null;
    var eps = queue.filter(function (e) { var u = e.file.url; return (watched[u] || 0) >= sat && !progress[u] && now[u]; });
    sat = 0;
    return eps.length ? { it: it, eps: eps } : null;
  }
  function askSeen(s) {
    var it = s.it, film = it.kind !== 'tv', files = filesOf(film ? it.versions : s.eps), e = s.eps[0], many = s.eps.length > 1 && !film, m = Meta.get(it.id) || {};
    if (!files.length || asking) return;
    var nm = film ? null : Meta.seasonNow(m.tmdb, e.season).filter(function (x) { return x.n === e.ep; })[0];
    var what = film ? dispTitle(it) : many ? eList(s.eps) : epNo(e) + (nm && nm.name ? ' — ' + nm.name : '');
    question(film ? 'Delete this film now?' : many ? 'Delete the ' + s.eps.length + ' episodes you have just watched?' : 'Delete the episode you have just watched?', (film ? '' : dispTitle(it) + ', ') + what + '. ' + forGood(), [
      { title: 'Delete', sub: (files.length > 1 ? files.length + ' files, ' : '') + sizeOf(files), del: true, go: function () { deleteFiles(it, files, what); } },
      { title: 'Don’t ask again', sub: 'The Clean up page has a switch that brings the question back', go: function () { store.set('askSeen', false); closeQuestion(); } },
      { title: 'Keep', go: function () { closeQuestion(); } }]);
  }
  /* Deletes them, three at a time, while the question box tells how far it is, and takes them out of the library. -> what is gone, what went wrong first, is that box still open? */
  function removeFiles(files, what) {
    var subs = store.get('subs', {}), todo = files.slice(), gone = [], bad = null, n = 0, mine = asking;
    $('#ask-t').textContent = 'Deleting…'; $('#ask-b').innerHTML = '';
    var next = function () {
      var f = todo.shift(); if (!f) return Promise.resolve();
      n++; if (asking === mine) $('#ask-x').textContent = what + (files.length > 1 ? ' (' + n + ' of ' + files.length + ')' : '');
      return WebDAV.remove(f.url).then(function () {
        gone.push(f);
        return Promise.all((subs[f.url] || []).map(function (s) { return WebDAV.remove(s.url).catch(noop); }));      // the subtitle files that belong to it
      }, function (e) { bad = bad || e; if (!e.status || e.status === 401 || e.status === 403) todo = []; }).then(next);      // that would only happen again with the rest
    };
    return Promise.all([next(), next(), next()]).then(function () { if (gone.length) forget(gone); return { gone: gone, bad: bad, open: !!mine && asking === mine }; });
  }
  function sayGone(files, what, r) {
    if (r.bad) toast((r.gone.length ? files.length - r.gone.length + ' of ' + files.length + ' files' : 'That') + ' could not be deleted: ' + r.bad.message + '.', 8000);
    else toast('Deleted: ' + what + ' (' + sizeOf(files) + ')' + (waits.length ? '. You’ll hear when ' + (waits.length > 1 ? 'they go' : 'it goes') + ' on.' : ''), waits.length ? 6500 : 4500);
    scan('quiet');                                             // a look at what is really there now; one that is still running would bring them back
  }
  function deleteFiles(it, files, what) {
    var eps = it.episodes.filter(function (e) { return e.season === detailSeason; }), at = eps.map(function (e) { return 'e' + e.ep; }).indexOf(asking && asking.fid);
    removeFiles(files, what).then(function (r) {
      var here = current === 'detail' && idsOf(it).indexOf(detailId) >= 0, still = idsOf(it).map(findItem).filter(Boolean)[0], open = r.open;
      var left = still && still.kind === 'tv' ? still.episodes.filter(function (e) { return e.season === detailSeason; }) : [];
      if (here && !still) back();                              // nothing left of it
      else if (here) { detailId = still.id; renderDetail(still, open ? null : focusedFid()); }
      else if (current === 'home') redrawHome();
      if (open && asking && current === 'home') { asking = null; $('#ask').classList.add('hidden'); focusEl(refreshHome(), true); }
      if (open && asking) closeQuestion(at >= 0 && left.length ? 'e' + left[Math.min(at, left.length - 1)].ep : 'd-del');
      sayGone(files, what, r);
    });
  }

  /* ---------- clean up: everything that has been watched, the biggest first ---------- */
  var seenList = [], picked = {};                             // picked: which of them are ticked, by key
  function openClean() { picked = {}; show('clean'); drawClean('c0'); }
  function drawClean(fid) {                                    // fid: where the cursor goes; without it, it stays
    var now = filesNow(), had = {}, keep = fid || focusedFid(), y = $('#c-list').scrollTop;
    var add = function (it, entries, key, name) {
      var u = entries.map(function (e) { return e.file.url; }), at = Math.max.apply(null, u.map(function (x) { return watched[x] || 0; }));
      if (!at || u.some(function (x) { return progress[x]; })) return;                        // not seen yet, or being watched again
      var files = filesOf(entries, null, now); if (files.length) seenList.push({ it: it, key: key, name: name, at: at, files: files, size: bytes(files), flags: entries[0].flags });
    };
    seenList = [];
    lib.items.forEach(function (it) {
      var m = Meta.get(it.id) || {};
      if (it.kind === 'movie') { add(it, it.versions, it.id, it.versions.length > 1 ? it.versions.length + ' versions' : m.year || it.year || ''); return; }
      it.episodes.forEach(function (e) {
        var nm = Meta.seasonNow(m.tmdb, e.season).filter(function (x) { return x.n === e.ep; })[0];
        add(it, [e], e.file.url, epNo(e, true) + (nm && nm.name ? ' — ' + nm.name : ''));
      });
    });
    seenList.sort(function (a, b) { return b.size - a.size; });
    seenList.forEach(function (x) { had[x.key] = 1; }); Object.keys(picked).forEach(function (k) { if (!had[k]) delete picked[k]; });
    $('#c-list').innerHTML = seenList.map(function (x, i) {
      var m = Meta.get(x.it.id) || {}, pic = (m.backdrop || m.poster || '').replace(/\/w\d+\//, '/w300/');
      return '<div class="f crow" tabindex="-1" data-i="' + i + '" data-fid="c' + i + '"><i class="box"></i><span class="cpic"' + (pic ? ' style="background-image:url(' + esc(pic) + ')"' : '') + '></span><p><b>' + esc(dispTitle(x.it)) + '</b><small>' +
        esc([x.name, 'watched ' + dayText(isoDay(x.at)), x.files.length > 1 ? x.files.length + ' files' : ''].filter(Boolean).join(' · ')) + '</small></p>' + icons(x.flags) + '<em>' + sizeText(x.size) + '</em></div>';
    }).join('') || '<div class="empty-s">Nothing to clean up: what you have watched is gone already.</div>';
    drawPicked();
    if (current !== 'clean' || asking) return;
    var n = /^c\d+$/.test(keep || '') ? Math.min(+keep.slice(1), seenList.length - 1) : -1;
    if (!fid) scrollTo_($('#c-list'), 'scrollTop', y, true);
    focusEl((n >= 0 && $('[data-fid="c' + n + '"]')) || (keep && $('#s-clean #' + CSS.escape(keep))) || $('#s-clean .f'), true);
  }
  function isoDay(at) { var d = new Date(at), two = function (n) { return (n < 10 ? '0' : '') + n; }; return d.getFullYear() + '-' + two(d.getMonth() + 1) + '-' + two(d.getDate()); }
  function pickedOnes() { return seenList.filter(function (x) { return picked[x.key]; }); }
  function drawPicked() {
    var p = pickedOnes(), all = seenList.reduce(function (s, x) { return s + x.size; }, 0), sum = p.reduce(function (s, x) { return s + x.size; }, 0);
    $('#c-sum').textContent = seenList.length ? seenList.length + ' watched, ' + sizeText(all) + ' in all' + (p.length ? ' · ' + p.length + ' selected, ' + sizeText(sum) : ' · OK selects') : '';
    $$('#c-list .crow').forEach(function (r, i) { r.classList.toggle('on', !!picked[seenList[i].key]); });
    $('#c-ask').textContent = 'Ask after watching: ' + (store.get('askSeen', true) === false ? 'Off' : 'On');
    $('#c-all').textContent = p.length && p.length === seenList.length ? 'Select none' : 'Select all'; $('#c-all').disabled = !seenList.length; $('#c-del').disabled = !p.length;
  }
  $('#c-list').onclick = function (e) {
    var r = e.target.closest('.crow'), x = r && seenList[+r.getAttribute('data-i')]; if (!x) return;
    if (picked[x.key]) delete picked[x.key]; else picked[x.key] = 1;
    drawPicked();
  };
  $('#c-all').onclick = function () { var all = pickedOnes().length < seenList.length; picked = {}; if (all) seenList.forEach(function (x) { picked[x.key] = 1; }); drawPicked(); };
  $('#c-ask').onclick = function () { store.set('askSeen', store.get('askSeen', true) === false); drawPicked(); };
  $('#c-del').onclick = function () {
    var p = pickedOnes(), files = [], names = [];
    p.forEach(function (x) { x.files.forEach(function (f) { if (files.indexOf(f) < 0) files.push(f); }); var n = dispTitle(x.it); if (names.indexOf(n) < 0) names.push(n); });
    if (!files.length) return;
    var what = p.length === 1 ? names[0] + (p[0].it.kind === 'tv' ? ', ' + p[0].name : '') : p.length + ' watched ones from ' + (names.length > 3 ? names.length + ' titles' : names.join(', '));
    askAway([{ title: 'Delete ' + what, sub: files.length + (files.length > 1 ? ' files, ' : ' file, ') + sizeOf(files), del: true, go: function () {
      removeFiles(files, what).then(function (r) {
        if (r.open && asking) { asking = null; $('#ask').classList.add('hidden'); }
        if (current === 'clean') drawClean(asking ? null : 'c0'); else if (current === 'home') redrawHome(); else if (current === 'detail') { var it = findItem(detailId); if (it) renderDetail(it, focusedFid()); else back(); }
        sayGone(files, what, r);
      });
    } }, { title: 'Cancel', go: function () { closeQuestion(); } }]);
  };
  /* ---------- following: the list, and a way to tidy it up ---------- */
  var flw = [];                                                // the shows on the page
  function epName(x) { return 'S' + x.s + ' E' + x.e + (x.name && !/^episode \d+$/i.test(x.name) ? ' — ' + x.name : ''); }
  function onDay(date) { var t = dayText(date), y = date.slice(0, 4); return /^(today|tomorrow|yesterday)$/.test(t) ? t : 'on ' + t + (y === isoDay(Date.now()).slice(0, 4) || Math.abs(daysTo(date)) < 60 ? '' : ' ' + y); }
  /* What is known about it: { c: as toCome, but without a limit in time; kind: 0 something to come or just out, 1 nothing announced, 2 it has ended, 3 not followed } */
  function aboutShow(it) {
    if (it.kind === 'movie') return aboutFilm(it);
    var m = Meta.get(it.id) || {}, f = onList(it), l = m.last, s = m.soon && daysTo(m.soon.date) >= 0 ? m.soon : null, upTo = function (x, s, e) { return x.s < s || (x.s === s && x.e <= e); }, had = function (x) { return upTo(x, f.s, f.e) || (!!f.from && upTo(x, f.from[0], f.from[1])); };
    var out = l && l.s > 0 && !had(l) && daysTo(l.date) > -21 ? l : null, old = l && l.s > 0 && !had(l) && !out ? l : null;
    return { it: it, f: f, m: m, out: out, old: old, soon: s, over: !!m.over && !s, kind: !follows(it) ? 4 : out || s ? 0 : m.over ? 2 : 1, date: (out || s || {}).date || '' };
  }
  function aboutFilm(it) {                                     // text: all that is known about its dates
    var m = Meta.get(it.id) || {}, d = m.dates || {}, c = filmDate(it), old = c && c.out && daysTo(c.date) <= -21, say = [];
    if (d.cinema && !(c && c.out)) say.push('In cinemas ' + (daysTo(d.cinema) < 0 ? 'since ' + onDay(d.cinema).replace(/^on /, '') : onDay(d.cinema)));
    ['digital', 'disc', 'tv'].filter(function (k) { return d[k]; }).sort(function (a, b) { return d[a] < d[b] ? -1 : 1; }).slice(0, 1).forEach(function (k) { say.push(WHERE[k] + ' ' + onDay(d[k])); });
    if (d.cinema && daysTo(d.cinema) < -300 && (!c || old)) say = ['Came out in ' + d.cinema.slice(0, 4)];
    return { it: it, f: onList(it), m: m, film: true, text: say.join(' · ') || (m.tmdb ? 'No date yet' : ''), over: false, kind: !follows(it) ? 4 : old ? 3 : c ? 0 : 1, date: c && !old ? c.date : '' };
  }
  function hadText(x) { return x.it.episodes.length ? x.it.episodes.length + (x.it.episodes.length === 1 ? ' episode' : ' episodes') + ' in your library' : !x.f.s ? (x.f.from ? 'added by you' : '') : x.f.e ? 'you had up to S' + x.f.s + ' E' + x.f.e : 'you had season ' + x.f.s; }
  function openFollow() {
    show('follow'); drawFollow('first');
    askAbout(away()).then(function (news) { keepShows(); if (news && current === 'follow' && !asking) drawFollow(); });           // those that aren't ticked haven't been asked about
  }
  function drawFollow(fid) {                                   // fid: where the cursor goes; without it, it stays on its show
    var heads = ['Coming up', 'Nothing announced', 'Ended', 'Films that are out', 'Not followed'], last = -1, keep = fid || focusedFid(), y = $('#f-list').scrollTop, short = function (d) {
      var n = daysTo(d), t = dayOf(d); return n > -2 && n < 7 ? dayText(d) : t.toLocaleDateString('en-GB', Math.abs(n) < 300 ? { day: 'numeric', month: 'short' } : { month: 'short', year: 'numeric' });
    };
    flw = lib.items.concat(away()).filter(function (it) { return (it.kind === 'tv' || it.tmdb) && onList(it); }).map(aboutShow).filter(function (x) { return !(x.over && x.it.episodes.length); });     // ended, and still here: there is nothing to choose
    flw.sort(function (a, b) { return a.kind - b.kind || (a.kind ? 0 : a.date < b.date ? -1 : a.date > b.date ? 1 : 0) || byTitle(a.it, b.it); });
    $('#f-list').innerHTML = flw.map(function (x, i) {
      var pic = (x.m.backdrop || x.m.poster || '').replace(/\/w\d+\//, '/w300/'), head = x.kind !== last ? '<h3>' + heads[x.kind] + '</h3>' : ''; last = x.kind;
      var what = x.film ? x.text : x.out ? 'New: ' + epName(x.out) + (x.soon ? ' · the next one ' + onDay(x.soon.date) : '') : x.soon ? 'Next: ' + epName(x.soon) : x.over ? 'Ended' + (x.m.last ? ' with ' + epName(x.m.last) : '')
        : (x.kind === 1 ? '' : 'Nothing announced') + (x.old ? (x.kind === 1 ? '' : ' · ') + 'S' + x.old.s + ' E' + x.old.e + ' came out ' + onDay(x.old.date) : x.kind === 1 && x.f.from && x.m.last ? 'So far up to ' + epName(x.m.last) : '');
      return head + '<div class="f crow" tabindex="-1" data-i="' + i + '" data-fid="f' + keyOf(x.it) + '"><i class="box"></i><span class="cpic"' + (pic ? ' style="background-image:url(' + esc(pic) + ')"' : '') + '></span><p><b>' + esc(dispTitle(x.it)) + (x.film ? '<i>Film</i>' : '') + '</b><small>' +
        esc([what, x.film ? '' : hadText(x)].filter(Boolean).join(' · ').replace(/^y/, 'Y')) + '</small></p><em>' + esc(x.date ? short(x.date) : x.over && x.m.last ? x.m.last.date.slice(0, 4) : '') + '</em></div>';
    }).join('') || '<div class="empty-s">Nothing here yet. Every show in your library appears here, and stays when its files are gone. Other shows, and films, can be added with the button above.</div>';
    drawTicks();
    if (current !== 'follow' || asking) return;
    if (!fid) scrollTo_($('#f-list'), 'scrollTop', y, true);
    focusEl($$('#s-follow .f').filter(function (e) { return !e.disabled && (e.getAttribute('data-fid') || e.id) === keep; })[0] || $('#f-list .crow') || $('#s-follow .f'), true);
  }
  function unwanted(what) { return flw.filter(function (x) { return !x.it.episodes.length && (what === 'over' ? x.over : !follows(x.it)); }); }      // only shows without files: the others would be back at once
  function drawTicks() {
    var on = flw.filter(function (x) { return follows(x.it); }).length;
    $$('#f-list .crow').forEach(function (r) { r.classList.toggle('on', follows(flw[+r.getAttribute('data-i')].it)); });
    $('#f-sum').textContent = flw.length ? 'OK ticks what you want to hear about · ' + on + ' of ' + flw.length : '';
    $('#f-add').disabled = !Meta.enabled();
    [['over', 'Remove ended'], ['off', 'Remove unticked']].forEach(function (b) { var n = unwanted(b[0]).length, e = $('#f-' + b[0]); e.textContent = b[1] + (n ? ' (' + n + ')' : ''); e.disabled = !n; });
  }
  $('#f-list').onclick = function (e) {
    var r = e.target.closest('.crow'), x = r && flw[+r.getAttribute('data-i')]; if (!x) return;
    setShow([x.it], { on: follows(x.it) ? 0 : 1 }); drawTicks();
  };
  ['over', 'off'].forEach(function (what) {
    $('#f-' + what).onclick = function () {
      var list = unwanted(what), names = list.map(function (x) { return dispTitle(x.it); }); if (!list.length) return;
      setShow(list.map(function (x) { return x.it; }), { gone: 1 }); drawFollow('f-' + what);
      toast('Off the list: ' + someOf(names), 5000);
    };
  });
  /* A title without files, chosen in "Coming Up": there is nothing to play, but something to say. */
  function askShow(id) {
    var it = awayOf(id), x = it && aboutShow(it), list = [], text = []; if (!it || asking) return;
    if (x.film) text.push(x.text + '.');
    if (x.out) text.push(epName(x.out) + ' came out ' + onDay(x.out.date) + '.');
    if (x.soon) text.push((x.out ? 'The next one' : epName(x.soon)) + ' comes out ' + onDay(x.soon.date) + '.');
    if (!x.film) text.push('There are no files of this show in your library ' + (it.id.charAt(2) === '~' ? 'yet' : 'now' + (hadText(x) ? '; ' + hadText(x) : '')) + '.');
    if (x.out) list.push({ title: 'I’ve seen S' + x.out.s + ' E' + x.out.e, sub: 'Shows when the one after it comes out', go: function () { setShow([it], { s: x.out.s, e: x.out.e }); closeQuestion(); redrawHome(); } });
    if (x.m.trailer) list.push({ title: 'Trailer', sub: 'Opens the YouTube app', go: function () { closeQuestion(); showTrailer(x.m.trailer); } });
    list.push({ title: 'Stop following', sub: 'It can be ticked again on the list', go: function () { setShow([it], { on: 0 }); closeQuestion(); redrawHome(); toast('Lantern won’t tell you about ' + dispTitle(it) + ' any more.', 4500); } });
    list.push({ title: 'Everything you follow', go: function () { closeQuestion(); openFollow(); } }, { title: 'Close', go: function () { closeQuestion(); } });
    question(dispTitle(it), text.join(' '), list);
  }

  /* ---------- choosing a title at TMDB by hand: the right one for a film or show that was taken for another, or a new one to follow ----------
     fix[id of a title] = { n: its number at TMDB, 0: it has none, -1: to be found as usual again, at: when that was chosen }. The files keep their names, and what was watched stays. */
  var fix = store.get('fix', {}), pick = null;                 // pick: what the page is about: { kind, ids: the titles to correct (none: something to follow), list: what was found, no: counts the searches, added: the title followed last }
  Meta.setFixes(fix);
  function matchOf(ids) { return ids.map(Meta.get).filter(function (m) { return m && m.tmdb; })[0] || {}; }

  function openFix(it, some) {                                 // some: only these of the titles that TMDB takes for the same
    var all = titles(store.get('files', [])).filter(function (x) { return idsOf(it).indexOf(x.id) >= 0; });
    if (!some && all.length > 1) {
      question('Which files are wrong?', 'Lantern shows these as one, because it took them for the same ' + (it.kind === 'tv' ? 'show' : 'film') + '.', all.map(function (x) {
        var n = x.episodes.length; return { title: x.title + (x.year ? ' (' + x.year + ')' : ''), sub: n ? n + (n === 1 ? ' episode' : ' episodes') : '', go: function () { closeQuestion(); openFix(it, [x]); } };
      }).concat({ title: 'All of them', go: function () { closeQuestion(); openFix(it, all); } }, { title: 'Cancel', go: function () { closeQuestion(); } }));
      return;
    }
    some = some || (all.length ? all : [it]);
    var x = some[0], m = Meta.get(x.id) || {};
    pick = { kind: it.kind, ids: some.map(function (y) { return y.id; }), list: [], no: 0 };
    $('#p-head').textContent = it.kind === 'tv' ? 'Which show is it?' : 'Which film is it?';
    $('#p-sum').textContent = (m.tmdb ? '“' + x.title + '” was taken for ' + m.title + (m.year ? ' (' + m.year + ')' : '') + '.' : 'Nothing was found for “' + x.title + '”.') + ' Choose the right one. What you have watched stays as it is.';
    openPick(x.title);
  }
  function openAdd() {
    pick = { kind: 'any', ids: null, list: [], no: 0 };
    $('#p-head').textContent = 'Add a title'; $('#p-sum').textContent = 'Lantern tells you when a show goes on or a film comes out. OK adds a title or takes it off.';
    openPick('');
  }
  function openPick(words) {
    var fixing = !!pick.ids;
    $('#p-auto').classList.toggle('hidden', !fixing || !pick.ids.some(Meta.fixOf)); $('#p-none').classList.toggle('hidden', !fixing);
    $('#p-q').value = words; $('#p-q').placeholder = pick.kind === 'any' ? 'Search for a show or film…' : pick.kind === 'tv' ? 'Search for a show…' : 'Search for a film…';
    $('#p-list').innerHTML = ''; show('pick', $('#p-q')); findTitles(fixing);
  }
  /* jump: go to the first result as soon as it is there */
  function findTitles(jump) {
    var p = pick, no = ++p.no, words = $('#p-q').value.trim(), was = $('#p-list').innerHTML;
    clearTimeout(pickTimer);
    if (!was || jump) $('#p-list').innerHTML = '<div class="empty-s">Searching…</div>';
    if (p.ids && !words) { p.list = []; drawPick(false, 'Type the title.'); return; }
    Meta.find(p.kind, words).then(function (l) { p.list = l; return l.length ? '' : 'Nothing found. Fewer words may help, or the original title.'; }, function () { p.list = []; return 'TMDB didn’t answer. Try again in a moment.'; }).then(function (none) {
      if (p !== pick || no !== p.no || current !== 'pick') return;
      drawPick(jump, none, !words);
    });
  }
  function ticked(x) {
    if (pick.ids) return matchOf(pick.ids).tmdb === x.tmdb;
    var f = follow[keyOf(x)]; return !!f && !f.gone && follows({ id: f.id, kind: x.kind, tmdb: x.tmdb });
  }
  function drawPick(jump, none, popular) {
    $('#p-list').innerHTML = none ? '<div class="empty-s">' + none + '</div>' : (popular ? '<h3>Popular this week</h3>' : '') + pick.list.map(function (x, i) {
      return '<div class="f crow tall' + (ticked(x) ? ' on' : '') + '" tabindex="-1" data-i="' + i + '" data-fid="p' + (pick.ids ? x.tmdb : keyOf(x)) + '"><i class="box"></i><span class="cpic"' + (x.poster ? ' style="background-image:url(' + esc(x.poster.replace('/w342/', '/w154/')) + ')"' : '') + '></span><p><b>' +
        esc(x.title) + '<i>' + esc([x.year, pick.ids ? '' : x.kind === 'tv' ? 'Show' : 'Film', x.land].filter(Boolean).join(' · ')) + '</i></b><small>' + esc(x.overview || 'No description') + '</small></p><em>' + (x.rating ? '★ ' + x.rating.toFixed(1) : '') + '</em></div>';
    }).join('');
    scrollTo_($('#p-list'), 'scrollTop', 0, true);
    var a = document.activeElement; if (jump && a === $('#p-q') && !editing()) focusEl($('#p-list .crow') || a, true);
  }
  var pickTimer = null;
  $('#p-q').oninput = function () { clearTimeout(pickTimer); pickTimer = setTimeout(findTitles, 500); };
  $('#p-list').onclick = function (e) {
    var r = e.target.closest('.crow'), x = r && pick.list[+r.getAttribute('data-i')]; if (!x || pick.busy) return;
    if (pick.ids) { if (ticked(x) && !pick.ids.some(Meta.fixOf)) back(); else correct(x.tmdb, x); return; }
    var on = !ticked(x); r.classList.toggle('on', on);
    if (on) addShow(x); else dropShow(x);
  };
  $('#p-none').onclick = function () { correct(0); };
  $('#p-auto').onclick = function () { correct(-1); };
  $('#f-add').onclick = openAdd;
  $('#f-cal').onclick = function () {
    var at = tcBase().replace(/^http/, 'webcal') + calendarAt().replace('/calendar', '/calendar.ics'), pic = QR.svg(at);
    question('What’s coming up, in your calendar', (pic ? 'Point the camera of an iPhone or iPad at the code and confirm. ' : 'Open the status page of the helper on the phone. ') + 'From then on its calendar shows the dates of everything you follow.\n\nFor other calendars: ' + at, [{ title: 'Close', go: function () { closeQuestion(); } }], pic);
  };

  function correct(n, x) {
    var p = pick, was = matchOf(p.ids).tmdb, now = Date.now(); if (p.busy) return;
    p.busy = true; toast('Looking it up…', 20000);
    p.ids.forEach(function (id) { fix[id] = { n: n, at: now }; });
    store.set('fix', fix);
    rematch(p.ids).then(function (ok) {
      var it = findItem(p.ids[0]), m = it && Meta.get(it.id) || {};
      if (p.kind === 'tv' && was && was !== m.tmdb) unlist(was, p.ids);
      toast(!ok ? 'TMDB didn’t answer. Lantern will try again by itself.' : m.tmdb ? 'Now shown as ' + m.title + (m.year ? ' (' + m.year + ')' : '') + '.' : 'Now shown as its files are called.', 4500);
      if (pick !== p || current !== 'pick') return;
      if (it && stack.length && stack[stack.length - 1].name === 'detail') detailId = stack[stack.length - 1].id = it.id;
      back(); if (it && current === 'detail') openDetail(it.id, 'd-fix');
    });
  }
  /* These titles have another match now: look them up, and put the library together again. -> did TMDB answer? */
  function rematch(ids) {
    var files = store.get('files', []), list = titles(files).filter(function (x) { return ids.indexOf(x.id) >= 0; });
    return Promise.all(list.map(Meta.lookup)).then(function () {
      lib.items = buildLibrary(files); libRev++; keepShows(); fetchMetadata(); publish(1500); scheduleSync();
      return !list.some(function (x) { return Meta.missing(x.id); });
    });
  }
  function unlist(num, ids) {                                  // that show got on the list of followed ones only by the wrong match
    var f = follow[num]; if (!f || ids.indexOf(f.id) < 0 || lib.items.some(function (it) { return it.kind === 'tv' && (Meta.get(it.id) || {}).tmdb === num; })) return;
    f.id = 't:~' + num; f.s = f.e = f.far = 0; f.at = Date.now(); if (!f.from) f.gone = 1;       // and what there was of it, was of another one
    store.set('follow', follow); libRev++;
  }
  function mergeFixes(theirs) {                                // from the helper: the later choice counts
    var news = Object.keys(theirs).filter(function (id) { var t = theirs[id]; if (fix[id] && fix[id].at >= t.at) return false; fix[id] = t; return true; });
    if (!news.length) return;
    store.set('fix', fix);
    rematch(news).then(function () { if (current === 'home') redrawHome(); else if (current === 'detail' && !asking) { var it = findItem(detailId); if (it) renderDetail(it, focusedFid()); } });
  }

  /* Follow a title that was never in the library. Its id can't be one that files would get, as in "t:theoffice": there may be another show of that name. */
  function addShow(x) {
    var k = keyOf(x), film = x.kind === 'movie', f = follow[k], own = (film ? 'm:~' : 't:~') + x.tmdb, m = f && Meta.get(f.id), it, told;
    if (film && lib.items.some(function (i) { return keyOf(i) === k; })) { $$('#p-list [data-fid="p' + k + '"]').forEach(function (r) { r.classList.remove('on'); }); toast(x.title + ' is in your library already.', 4000); return; }
    if (pick) pick.added = k;
    if (!f) f = follow[k] = { id: own, title: x.title, year: x.year || 0, s: 0, e: 0, at: 0, far: 0 };
    if (m && (m.tmdb || m.none) && m.tmdb !== x.tmdb) { f.id = own; f.s = f.e = f.far = 0; }      // those files are of another show
    if (f.gone) delete f.from;                                 // on the list again: only what comes from now on is news
    it = { id: f.id, tmdb: x.tmdb, kind: x.kind, title: x.title, year: x.year, episodes: [] };
    setShow([it], { on: 1, gone: undefined });
    Meta.recall(it).then(function () { return Meta.airing(it); }).then(function () {
      var a; keepShows(); libRev++; scheduleSync(); sendCalendar(); m = Meta.get(f.id) || {}; a = aboutShow(it);
      if (film && (told = toCome(it)) && told.out) { m = store.get('outTold', {}); m[k] = outKey(told); store.set('outTold', m); m = Meta.get(f.id); }      // said right here
      toast('Following ' + x.title + '.' + (m.tmdb !== x.tmdb ? '' : film ? (a.text ? ' ' + a.text + '.' : '') : a.soon ? ' ' + epName(a.soon) + ' comes out ' + onDay(a.soon.date) + '.' : a.over ? ' It has ended, so nothing new is expected.' : ' Nothing new has been announced yet.'), 5000);
    });
  }
  function dropShow(x) {
    var k = keyOf(x), here = lib.items.some(function (it) { return keyOf(it) === k; });
    setShow([{ id: follow[k].id, kind: x.kind, tmdb: x.tmdb }], here ? { on: 0 } : { gone: 1 });
    toast(x.title + ' is off your list.', 3000);
  }

  /* These files are gone from the server: take them out of the library. */
  function forget(files) {
    var gone = {}, subs = store.get('subs', {}), before = lib.items, rest, without = away().map(function (x) { return x.id; });
    keepShows();
    files.forEach(function (f) { gone[f.url] = 1; delete subs[f.url]; });
    rest = store.get('files', []).filter(function (f) { return !gone[f.url]; });
    store.set('files', rest); store.set('subs', subs); libSig = Names.signature(rest);
    lib.items = buildLibrary(rest); keepPast(before, lib.items); libRev++;
    if (gone[detailEpUrl]) detailEpUrl = null;
    waits = away().filter(function (x) { return x.kind === 'tv' && without.indexOf(x.id) < 0 && follows(x) && !(Meta.get(x.id) || {}).over; });
  }
  var waits = [];                                              // followed shows whose last files were just deleted

  /* ---------- player ---------- */
  var video = $('#video'), osdTimer;
  var queue = null, qIdx = 0, qItem = null, curFile = null, curEntry = null, curInfo = null;
  var tok = 0, req = 0;                                  // tok: this film or episode, req: this attempt at opening it. An answer that comes in late carries an old number and is ignored.
  var loaded = false, bornAt = 0;                                 // the file is open and has a position / when the TV was given the address
  var startAt = 0, lastPos = 0;                          // where to begin, and the last place that was seen for certain (both in film time)
  var tOffset = 0, tDur = 0, tcId = null, transcoding = false, oneWay = false, tcMode = '', tcAudio = -1, macUp = null, viaTv = false, triedHelper = false;
  var audioWish = -1, audioPicked = false, pendingAudio = -1, pendingEmbedded = [], carry = {};
  var drops = 0, good = 0, errAt = -1, stuckAt = -1, stuckSince = 0, beats = 0, ahead = 0, thumbed = 0, msgOpen = false, retry = null;
  var panel = { open: false, tab: 'Audio', view: 'list', sel: {} };

  /* ---- chapters ---- */
  var INTRO_RE = /^(intro|opening|title( sequence)?)\b|\bintro\b/i, RECAP_RE = /^previously\b|\brecap\b/i, CREDITS_RE = /\bcredits\b|\bending\b|\boutro\b/i;
  /* By its name and place. "Intro End" or "Credits End" only marks where that part is over: from there on the film continues, as in a "Post-Credits Scene". */
  function chKind(c) {
    if (!c || /\bend$|\b(post|mid|after)\b.*credits|credits scene/i.test(c.title.trim())) return '';
    if (CREDITS_RE.test(c.title) && c.start > dur() * 0.6) return 'credits';
    if (c.end - c.start >= 400 || c.start >= dur() * 0.4) return '';                          // "Opening Night" halfway through is an ordinary chapter
    return RECAP_RE.test(c.title) ? 'recap' : INTRO_RE.test(c.title) ? 'intro' : '';
  }
  function chOf(kind) { return chapters().filter(function (c) { return chKind(c) === kind; })[0]; }
  function chapters() { var c = curInfo && curInfo.chapters; return c && c.length > 1 ? c : []; }
  function chapterAt(t) { var c = chapters(), i = -1; for (var k = 0; k < c.length; k++) if (t >= c[k].start - 0.01) i = k; return i; }
  function renderMarks() {
    var c = chapters(), d = dur(), h = '';
    if (d > 0) c.forEach(function (ch, i) { if (i > 0) h += '<i style="left:' + (ch.start / d * 100) + '%"></i>'; });
    $('#bar-marks').innerHTML = h;
  }
  function jumpChapter(dir) {
    var c = chapters(); if (!c.length) return;
    var t = pos(), i = chapterAt(t), target;
    if (dir > 0) target = i + 1 < c.length ? c[i + 1].start : null;
    else target = (t - (c[i] ? c[i].start : 0) > 3 || i <= 0) ? (c[i] ? c[i].start : 0) : c[i - 1].start;
    if (target != null) { commitSeek(target); showOsd(3500); }
  }

  /* ---- seeking ---- */
  /* While the helper is still converting, the TV treats the stream as a live broadcast and quietly ignores every jump; `seekable` is only sensible once the conversion is complete. */
  function canJump(rel) { var s = video.seekable; return !!s && s.length > 0 && s.start(0) >= 0 && rel >= s.start(0) && rel < s.end(s.length - 1) - 1; }
  function commitSeek(abs) {
    var d = dur(); abs = Math.max(0, d ? Math.min(abs, Math.max(0, d - 1)) : abs);
    lastPos = abs; offer = undo = null;                                                       // after a jump there may be something to skip again
    if ((skipFor(abs) || {}).intro) autoDone = true;                                           // somebody wants to see it
    if (!loaded) { startAt = abs; if (transcoding) convert(abs); }                       // still opening: begin there instead
    else if (!transcoding) video.currentTime = abs;
    else if (!oneWay && canJump(abs - tOffset)) video.currentTime = abs - tOffset;
    else convert(abs);
  }

  /* ---- scrub mode: ◀ ▶ move a preview marker (with a thumbnail from the helper); it jumps there after a short pause or on OK ---- */
  var scrub = { on: false, t: 0, n: 0, timer: null, imgTimer: null };
  function thumbUrl(t, soon) {                              // soon: nobody is waiting for this one yet
    var base = able('pictures'); if (!base || !curFile) return '';
    var d = dur(), b = Math.max(0, Math.min(Math.round(t / 10) * 10, Math.max(0, d - 2)));
    return base + '/thumb?src=' + srcOf(curFile) + '&t=' + b + (soon && base === TV.HELPER ? '&soon=1' : '');
  }
  function showScrub(dir, wait) {
    var d = dur() || 1, pc = Math.max(0, Math.min(100, scrub.t / d * 100)), card = $('#scrub');
    card.classList.remove('hidden');
    card.style.left = Math.max(9, Math.min(91, pc)) + '%';
    $('#bar-scrub').style.left = pc + '%'; $('#bar-scrub').classList.remove('hidden');
    $('#scrub-time').textContent = fmt(scrub.t) + (d ? '  /  ' + fmt(d) : '');
    var ci = chapterAt(scrub.t); $('#scrub-ch').textContent = ci >= 0 && chapters()[ci] ? chapters()[ci].title : '';
    clearTimeout(scrub.imgTimer);
    var url = thumbUrl(scrub.t), img = $('#scrub-img');
    if (!url) { img.classList.add('hidden'); return; }
    scrub.imgTimer = setTimeout(function () {
      if (!scrub.on) return;
      var im = new Image();
      im.onload = function () { if (scrub.on && img.getAttribute('data-want') === url) { img.src = url; img.classList.remove('hidden', 'stale'); } };
      img.setAttribute('data-want', url); img.classList.add('stale'); im.src = url;
      (scrub.n ? [10, -10] : [10 * dir, 20 * dir]).forEach(function (s) { if (thumbUrl(scrub.t + s) !== url) new Image().src = thumbUrl(scrub.t + s, true); });      // where the next press will lead
    }, wait);
  }
  function scrubKey(dir, repeat) {
    var first = !scrub.on;
    if (first) { scrub.on = true; scrub.t = pos(); scrub.n = 0; }
    scrub.n = repeat ? scrub.n + 1 : 0;
    var step = scrub.n > 24 ? 120 : scrub.n > 10 ? 60 : scrub.n > 3 ? 30 : 10;
    var d = dur(); scrub.t = Math.max(0, Math.min(d || 1e9, scrub.t + dir * step));
    showScrub(dir, first ? 0 : 140); showOsd(3000);                          // further presses: only once the marker rests
    clearTimeout(scrub.timer); scrub.timer = setTimeout(commitScrub, 1100);
  }
  function endScrub() { scrub.on = false; clearTimeout(scrub.timer); clearTimeout(scrub.imgTimer); $('#scrub').classList.add('hidden'); $('#bar-scrub').classList.add('hidden'); $('#scrub-img').classList.add('hidden'); }
  function commitScrub() { var t = scrub.t; endScrub(); commitSeek(t); }

  /* ---- intro / credits found by the helper when the file has no (useful) chapters ---- */
  var detected = null, segsFor = null, segRun = 0, known = null;      // known: what the Mac had already found out about this file
  function segUrl(base, entry, d, later) {
    var peers = [], k = onlineKey(entry);
    if (qItem && qItem.kind === 'tv' && queue && !chOf('intro')) {                            // the other episodes are only needed to find the intro
      var near = function (a, b) { return Math.abs(a.ep - entry.ep) - Math.abs(b.ep - entry.ep); }, had = pastOf(qItem);
      peers = queue.filter(function (e) { return e !== entry && e.season === entry.season; }).sort(near);
      if (peers.length < 2 && had) peers = peers.concat(had.urls.map(function (x) { return { season: x[0], ep: x[1], file: { url: x[2] } }; })      // deleted ones: the helper still knows their sound
        .filter(function (e) { return e.season === entry.season && e.ep !== entry.ep; }).sort(near));
      peers = peers.slice(0, 4).map(function (e) { return WebDAV.streamUrl(e.file.url); });
    }
    return base + '/segments?src=' + srcOf(entry.file) + '&peers=' + encodeURIComponent(peers.join('|')) + (d ? '&dur=' + d.toFixed(1) : '') + (later ? '&later=1' : '') +
      (k ? '&tmdb=' + k.tmdb + '&kind=' + k.kind + '&s=' + k.s + '&e=' + k.e : '');
  }
  function chapterSkips() { return !!chOf('credits') && (!!chOf('intro') || !(qItem && qItem.kind === 'tv')); }      // nothing left to find
  /* What the Mac has found out is kept on the TV as well, for all episodes: it is there at once, and also while the Mac is away. rev: changes when there is something new. */
  var knownFor = null;
  function keepSkips(rev) {
    if (!rev || rev === store.get('skips', {}).rev) return;
    json(tcBase() + '/segments/known', null, 15000).then(function (j) { if (j.by) store.set('skips', { rev: j.rev, by: j.by }); }).catch(noop);
  }
  function knownSkips(url) {
    var p = pathKey(url), k;
    try { p = decodeURIComponent(p); } catch (e) {}
    k = (store.get('skips', {}).by || {})[p];
    return k ? { intro: k[1] ? { start: k[0], end: k[1] } : null, credits: k[2] ? { start: k[2], end: k[3] } : null } : null;
  }
  function pollSegments() {
    var whom = function () { return macUp ? tcBase() : TV.can('skips') ? TV.HELPER : ''; };          // the Mac checks the times it is told against the film; the TV's own can only pass on the sure ones
    if (!curFile || !loaded || segsFor === curFile || chapterSkips()) return;
    if (knownFor !== curFile) { knownFor = curFile; known = knownSkips(curFile.url); if (known) detected = detected || known; }
    if (!whom() || (known && !(macUp && tcBase()))) return;
    if (!(qItem && qItem.kind === 'tv') && lastPos < dur() * 0.75) return;                    // a film only has credits to look for, and those can wait
    segsFor = curFile;
    var t = tok, entry = curEntry, run = ++segRun, ours = function () { return t === tok && run === segRun; };
    (function poll(n) {
      var base = whom(), mac = !!base && base !== TV.HELPER, again = function (ms) { if (n < 120) setTimeout(function () { if (ours()) poll(n + 1); }, ms); };
      if (!base) { again(15000); return; }
      json(segUrl(base, entry, dur()), null, mac ? 4000 : 20000).then(function (j) {
        if (!ours()) return;
        if (j.intro || j.credits) { var was = j.state === 'working' && detected || {}; detected = { intro: j.intro || was.intro, credits: j.credits || was.credits }; }      // what is known already stays until it has finished looking
        if (j.state === 'working') again(n < 5 ? 2000 : n < 15 ? 6000 : 12000);                // the analysis runs in the background; with times to go by it only takes seconds
      }).catch(function () { again(mac && !macUp ? 0 : n < 4 ? 3000 : 15000); });             // the Mac has fallen asleep since the last film: ask the TV
    })(0);
  }

  /* ---- "Skip intro" / "Skip credits" / "Next episode" ---- */
  var skipTarget = null, offer = null;                        // offer: which button this is, and from which moment of the film it has been on screen
  /* For a show where somebody switched it on, the intro is skipped without asking, once per episode. For a few seconds after that OK leads back to it. */
  var autoDone = false, undo = null;                          // undo: {to: where it was, a, b: the part of the film in which that is offered}
  function autoOn() { var o = store.get('autoSkip', {}); return !!qItem && qItem.kind === 'tv' && idsOf(qItem).some(function (id) { return o[id]; }); }
  function setAuto(on) { idsOf(qItem).forEach(function (id) { remember('autoSkip', id, on ? 1 : 0); }); }
  function skipFor(t) {
    var c = chapters(), a = chapterAt(t), b = a + 1, k = chKind(c[a]), d = dur(), n = nextEntry(), I = detected && detected.intro, C = detected && detected.credits, end;
    while (k && chKind(c[a - 1]) === k) a--;                                                  // "Intro 01" and "Intro 02" are skipped in one go
    while (k && chKind(c[b]) === k) b++;
    end = c[b] ? c[b].start : d;
    if (k === 'intro' || k === 'recap') return end - t > 4 ? { id: k + a, from: c[a].start, to: end, label: 'Skip ' + k, secs: 12, intro: k === 'intro' } : null;
    if (k && d - end > 15) return end - t > 4 ? { id: k + a, to: end, label: 'Skip credits', secs: 25 } : null;        // a scene after the credits
    if (I && !chOf('intro') && t >= I.start - 1 && I.end - t > 4) return { id: 'i', from: I.start, to: I.end, label: 'Skip intro', secs: 12, intro: true };
    if (k ? d - t > 5 : C && !chOf('credits') && t >= C.start - 1 && d - t > 8) return { id: 'c', to: d - 1, next: !!n, label: n ? 'Next episode' : 'Skip credits', secs: 25 };
    return null;
  }
  function skipCheck() {
    var el = $('#skip'), t = pos(), s = null;
    skipTarget = null;
    if (loaded && !msgOpen && !panel.open && !scrub.on) {
      s = skipFor(t);
      if (s && s.intro && !autoDone && t >= s.from && !video.paused && !video.seeking && autoOn()) {
        autoDone = true; commitSeek(s.to); undo = { to: t, a: s.to - 10, b: s.to + 8 };
        return;
      }
      if (undo && (t < undo.a || t > undo.b)) undo = null;
      if (undo) skipTarget = { to: undo.to, label: 'Intro skipped · Watch it', undo: true };
      else if (!s) offer = null;
      else if (!offer || offer.id !== s.id || t < offer.at - 1) offer = { id: s.id, at: t };       // counted from when it can first be used, and again after jumping back
      if (!undo && s && t - offer.at < s.secs) skipTarget = s;
    }
    if (skipTarget) $('#skip-label').textContent = skipTarget.label;
    el.classList.toggle('hidden', !skipTarget);
  }
  /* the episode after this one; the specials at the end of the list don't follow on from the last regular episode */
  function nextEntry() {
    var n = qItem && qItem.kind === 'tv' && queue && queue[qIdx + 1];
    return n && (n.season !== 0 || (curEntry && curEntry.season === 0)) ? n : null;
  }
  function doSkip() {
    var s = skipTarget; if (!s) return;
    skipTarget = null; $('#skip').classList.add('hidden');
    if (s.next) { goOn(true); return; }
    commitSeek(s.to); if (!s.undo) offer = { id: s.id, at: -1e9 };                                         // used up, even if the TV lands a little before the end
  }
  /* this one is finished: tick it off, then the next episode, or back to its page. byHand: somebody pressed the button for that */
  function goOn(byHand) {
    var n = nextEntry();
    if (!mixed) setWatched([curFile.url], true);
    loaded = false;                                                                           // nothing left to remember about this one
    if (!byHand && sleep && !sleep.at) { sleep.at = Date.now() + 20000; n = null; lastMinute(); }           // "after this episode"
    if (!n) { back(); return; }
    var a = curInfo && curInfo.audio && audioPicked && curInfo.audio[audioWish], s = subOpts[subIdx];
    carry = { audio: a || carry.audio, sub: s && s.kind !== 'online' ? s : null };            // the next episode keeps the languages chosen here
    qIdx++; startFile(n, false);
  }

  /* position and length in film time, whatever the TV is really playing */
  function pos() { return loaded ? tOffset + (video.currentTime || 0) : startAt; }
  function dur() { var d = video.duration; return loaded && !transcoding && d > 0 && isFinite(d) ? d : tDur; }      // a stream that is still being converted has no length of its own
  function saveNow() { if (loaded && curFile && !mixed) saveProgress(curFile.url, lastPos, dur()); }

  function srcOf(file) { return encodeURIComponent(WebDAV.streamUrl(file.url)); }
  function busy(text) { $('#spinner').classList.toggle('hidden', text === false); $('#busy').textContent = text || ''; }
  function osd(on) { $('#osd').classList.toggle('show', on); $('#s-player').classList.toggle('up', on); }

  function play(list, idx, resume, item, mix) { leaveFile(); sat = Date.now(); queue = list; qIdx = idx; qItem = item; carry = {}; mixed = !!mix; startFile(list[idx], resume); }
  /* All episodes in a random order. Nothing is ticked off and no place is remembered: the show stays where you are in it. */
  var mixed = false;
  function shuffle(it) {
    var list = it.episodes.filter(function (e) { return e.season > 0; }), i, k, x;
    if (!list.length) list = it.episodes.slice();
    for (i = list.length - 1; i > 0; i--) { k = Math.floor(Math.random() * (i + 1)); x = list[i]; list[i] = list[k]; list[k] = x; }
    play(list, 0, false, it, true);
  }

  function startFile(entry, resume) {
    leaveFile();
    curFile = entry.file; curEntry = entry;
    var t = tok, p = resume && progress[curFile.url], m = qItem && Meta.get(qItem.id), line = '';
    startAt = lastPos = p ? Math.max(0, p.pos - 3) : 0; tDur = p ? p.dur : 0;
    if (qItem && qItem.kind === 'tv') {
      line = (entry.day ? epNo(entry) : 'Season ' + entry.season + (entry.till ? ' · Episodes ' : ' · Episode ') + numOf(entry)) + (mixed ? ' · Shuffle' : '');
      if (m && m.tmdb) Meta.season(m.tmdb, entry.season, entry.ep).then(function (arr) {                 // add the episode's name when we have it
        var e = arr.filter(function (x) { return x.n === entry.ep; })[0];
        if (e && e.name && t === tok) $('#osd-sub').textContent = epNo(entry, true, true) + ' — ' + e.name + (mixed ? ' · Shuffle' : '');
      });
    } else if (m) line = [m.year, m.runtime ? mins(m.runtime) : ''].filter(Boolean).join(' · ');
    $('#osd-title').textContent = (m && m.title) || (qItem && qItem.title) || curFile.name;
    $('#osd-sub').textContent = line;
    if (current !== 'player') show('player');
    tick(); showOsd(4000);
    openFile(startAt);
  }

  /* Let go of the current file: remember where it was and stop everything that belongs to it. */
  function leaveFile(linger) {
    saveNow();
    tok++; req++; clearTimeout(picTimer); unload(linger);
    closePanel(); endScrub(); hideMsg(); dropSub();
    curFile = curEntry = curInfo = null; pendingEmbedded = []; tDur = 0; transcoding = false; triedHelper = false;
    audioWish = pendingAudio = -1; audioPicked = false; subOpts = []; subIdx = -1; subDelay = 0; subsReady = false;
    drops = good = beats = ahead = thumbed = 0; errAt = -1; forgetCast(); detected = known = knownFor = segsFor = skipTarget = offer = undo = said = null; autoDone = through = noAhead = false;
    $('#bar-marks').innerHTML = ''; $('#skip').classList.add('hidden');
  }
  function unload(linger) {                                 // empties the screen; the TV closes the connection. linger: somebody else does that in a moment
    loaded = false; bornAt = 0; tOffset = 0; tcMode = ''; tcAudio = -1; showWho(null);
    var who = oneWay ? TV.HELPER : tcBase();                  // who converts this one
    if (tcId && who) fetch(who + '/stop?id=' + tcId).catch(noop);
    tcId = null; oneWay = false;
    if (video.getAttribute('src')) try { video.pause(); if (!linger) { video.removeAttribute('src'); video.load(); } } catch (e) {}
  }
  function stopPlayer() {
    var changed = pic && store.get('picBefore', {})[pic.range] && loaded && !document.hidden;
    leaveFile(changed); scheduleSync(1500); publish(1500);
    if (changed) {
      var t = tok, once = function () { if (t === tok && video.getAttribute('src')) unload(); };
      setPic(null).then(once, once); setTimeout(once, 1500);
    }
    clearTimeout(osdTimer); osd(false); busy(false); clearInterval(infoTimer); $('#info').classList.add('hidden');
  }

  /* ---- helpers ----
     The TV's own (see tv.js) finds the real download link and reads the details and subtitles of a film: enough to watch most of them.
     The one on the Mac can do that too, and with FFmpeg everything else: convert sound the TV can't play, make seek pictures, find intros. It may be asleep, or not exist.
     macUp: did it answer the last time? viaTv: the TV's own knows this film. ---- */
  function tcBase() { var c = getCfg().tc || ''; if (c && !/^https?:\/\//i.test(c)) c = 'http://' + c; return c.replace(/\/+$/, ''); }
  function near() { return viaTv ? TV.HELPER : tcBase(); }
  /* Seek pictures, online subtitles, names, sound: the Mac does it if it is there, because it is faster; otherwise the TV's own helper, as far as it can. -> its address, or '' */
  var tvCan = [];
  function able(what) { return macUp && tcBase() ? tcBase() : tvUp && tvCan.indexOf(what) >= 0 ? TV.HELPER : ''; }

  /* Open the current file at a position; also used to pick up again after the connection broke off. Both helpers are asked, and the first useful answer counts. */
  function openFile(at, fresh) {
    var src = srcOf(curFile), r = ++req, ours = function () { return r === req; }, done = false, left = 2, spare = null;
    startAt = lastPos = at; bornAt = 0; clearTimeout(warmTimer); busy(fresh ? 'Reconnecting…' : '');
    var prepare = function (base) { return json(base + '/prepare?src=' + src + (fresh ? '&fresh=1' : ''), null, 40000); };
    var use = function (j) { done = true; opened(j, ours); };
    var answer = function (j, tv) {
      if (!ours()) return;
      left--;
      if (tv && j && !j.error && !(sub && macUp && sub.base === tcBase())) viaTv = true;      // even if the Mac was faster: it reads subtitles better. Only those the Mac is reading already stay there
      if (done) return;
      if (j && (/^(gone|login)$/.test(j.code) || (!j.error && j.info && j.info.video))) use(j);
      else { if (j && (!spare || spare.error)) spare = j; if (!left) use(spare); }           // no details, or trouble: the other one may know more
    };
    viaTv = false;
    TV.helper().then(function (base) { tvUp = true; askTv().catch(noop); return prepare(base).catch(noop); }, function () { tvUp = false; }).then(function (j) { answer(j || null, true); });
    if (!tcBase()) { macUp = null; answer(null); return; }
    var asked = Date.now(), again = false, silent = function () {                             // no sign of life from the Mac: wake it, if that is possible
      if (again || !ours()) return;
      again = true; macUp = false;
      if (!asleep(asked) || !canWake()) { answer(null); return; }
      if (!done && !viaTv) busy('Waking the Mac…');
      wakeMac().then(function (up) { if (!ours()) return; if (!up || done) { answer(null); return; } busy(''); prepare(tcBase()).then(answer, function () { answer(null); }); });
    };
    prepare(tcBase()).then(function (j) { macIsUp(); if (!again) answer(j); else if (!done && ours() && j && !j.error) use(j); }, silent);
    greet().then(function (up) { if (!up) silent(); });
  }
  /* The Mac may be asleep. Only the TV's own system can send the packet that wakes it, so this needs the Homebrew Channel. */
  var waking = null, wokenAt = 0;
  function asleep(since) { return Date.now() - since > 1000; }              // a Mac that is awake but has no helper running turns the TV away at once; a sleeping one doesn't answer at all
  function canWake() { return waking || (TV.can('wake') && store.get('wake', '') && Date.now() - wokenAt > 6e5); }
  function wakeMac() {                                       // -> is it there now? Looks for 20 seconds; a Mac that is switched off is left alone for ten minutes after that
    if (!canWake()) return Promise.resolve(false);
    if (waking) return waking;
    wokenAt = Date.now();
    waking = TV.wake(store.get('wake', '')).then(function () {
      return new Promise(function (r) {
        (function look() { greet(2500).then(function (up) { if (up) { wokenAt = 0; r(true); } else if (Date.now() - wokenAt > 20000) r(false); else setTimeout(look, 700); }); })();
      });
    }).catch(function () { return false; }).then(function (up) { waking = null; return up; });
    return waking;
  }
  /* How much Lantern keeps on this TV, in bytes: its own notes and what the TV's helper has. The Mac's status page shows it. */
  var tvHas = 0;
  function askTv() { return json(TV.HELPER + '/alive' + (!tcBase() || macUp === false || macDeaf ? '?alone=1' : macUp ? '?alone=0' : ''), null, 8000).then(function (j) { tvHas = j.stored || 0; tvCan = j.can || []; }); }
  /* Night Sound in the evening is the Mac's job, if it reaches the Sonos: macOS may keep its helper from the home network. Then the TV's own has to do it. */
  var macDeaf = false, nightAsked = 0;
  function whoseNight() {
    if (!store.get('nightFrom', 0) || Date.now() - nightAsked < 18e5) return;
    nightAsked = Date.now();
    sonosAsk(tcBase()).then(function (j) { if (macDeaf === !j.found) return; macDeaf = !j.found; return askTv(); }).catch(noop);
  }
  function keeps() { var n = tvHas; for (var i = 0; i < localStorage.length; i++) { var k = localStorage.key(i); n += k.length + localStorage.getItem(k).length; } return n; }
  function macIsUp() { if (!macUp) segsFor = null; macUp = true; }                            // awake again during the film: its skip times are the better ones
  /* Is the Mac there? Tells it that somebody is here, too, which keeps it from falling asleep and a conversion from being cleared away. */
  function greet(ms) {
    if (!tcBase()) return Promise.resolve(false);
    return json(tcBase() + '/alive?tv=' + keeps() + (curFile ? '&on=1' : '') + (tcId ? '&id=' + tcId : ''), null, ms || 3000).then(function (j) {
      var back = macUp === false; macIsUp(); if (back) scheduleSync(2000);                    // what was watched in the meantime
      keepSkips(j.skips); macSays = j.trouble || []; macPuts = j.puts || null; macGone = 0; noticed('mac'); drawNote(); whoseNight();
      if (j.back && j.back !== store.get('histBack', 0)) { store.set('histBack', j.back); scheduleSync(300); }          // on the Mac an earlier day of the history was brought back
      if (j.subkey) TV.helper().then(function (base) { return json(base + '/online/key', { method: 'POST', body: JSON.stringify({ key: j.subkey }) }, 5000); }).then(function () { askTv(); toast('The TV can search for subtitles by itself now.', 5000); }).catch(noop);      // somebody pressed the button on the Mac's status page
      return j;
    }, function () { var was = macUp; macUp = false; macSays = []; macGone = macGone || Date.now(); noticed('mac', true); drawNote(); if (was) askTv().catch(noop); return null; });
  }

  /* ---- something doesn't work any more: a line at the top of the library, until it does again or somebody hides it ----
     macSays: what the Mac's helper has noticed. gone: what Lantern itself misses, and since when. */
  /* Where the Mac's watcher puts what it has converted. If the library doesn't reach that folder, those films would be missing without a word. */
  var macPuts = null;                                         // {host, folder, from}
  function lostFolder() {                                     // -> {folder, add: what to add to the library folders, '' if that isn't possible}
    var host = (/^(?:https?:\/\/)?([^\/:]+)/i.exec((getCfg().url || '').trim()) || [])[1], add = null;
    if (macPuts && macPuts.folder && host && host.toLowerCase() === String(macPuts.host).toLowerCase()) add = WebDAV.unread(macPuts.folder);
    return add === null ? null : { folder: macPuts.folder, add: add };
  }
  var macSays = [], macGone = 0;                              // macGone: since when it hasn't answered, in this run of Lantern
  function noticed(what, missing) {
    var g = store.get('gone', {});
    if (missing ? g[what] : !g[what]) return;
    if (missing) g[what] = Date.now(); else delete g[what];
    store.set('gone', g);
  }
  function troubles() {
    var g = store.get('gone', {}), hid = store.get('noteHid', {}), n = Date.now(), out = [];
    var add = function (id, title, text, since) { out.push({ id: id, title: title, text: text, since: Math.round(since / 1000) }); };
    if (scanProblem && !netTrouble && !scanning && lib.items.length) add('library', 'Library can’t be read', scanProblem + ' What you see is from the last time it worked.', g.library || 1);
    if (g.mac && n - g.mac > 864e5 && macGone && n - macGone > 6e4 && tcBase()) add('mac', 'No Mac since ' + new Date(g.mac).toLocaleDateString('en-GB', n - g.mac < 5184e5 ? { weekday: 'short' } : { day: 'numeric', month: 'short' }), 'The Mac doesn’t answer any more. Is it switched on, and is Lantern’s helper running on it? Until then the TV does what it can by itself, but new files are not prepared or converted.', g.mac);
    if (g.root && n - g.root > 6e5 && !TV.can()) add('root', 'No root on this TV', 'Lantern has lost its rights here: the Homebrew Channel doesn’t answer or no longer has root. Until then there is no reading ahead, no picture mode per show and no help from the TV itself.', g.root);
    var lost = lostFolder(), names = WebDAV.rootNames(); if (lost) out.push({ id: 'folder', title: 'Converted files aren’t read', text: 'The Mac puts converted copies into “' + lost.folder + '”, but Lantern only reads ' + (names.map(function (n) { return '“' + n + '”'; }).join(' and ') || 'the folder in its settings') +
      '. What has been converted is missing here.', since: Array.from(lost.folder + '|' + names).reduce(function (h, c) { return (h * 31 + c.charCodeAt(0)) >>> 0; }, 7) });     // hidden for as long as neither folder changes
    return out.concat(macSays).filter(function (t) { return hid[t.id] !== t.since; });
  }
  function drawNote() {
    var list = troubles(), b = $('#btn-note'), on = document.activeElement === b;
    b.textContent = list.length > 1 ? list.length + ' things need a look' : list.length ? list[0].title : '';
    b.classList.toggle('hidden', !list.length);
    if (on && !list.length) focusEl($('#s-home .tab.active'), true);
  }
  $('#btn-note').onclick = function () {
    var list = troubles(), lost = lostFolder(); if (!list.length) { drawNote(); return; }
    question(list.length > 1 ? list.length + ' things need a look' : list[0].title, list.map(function (t) { return (list.length > 1 ? t.title + ': ' : '') + t.text; }).join('\n\n'), (lost && lost.add && list.some(function (t) { return t.id === 'folder'; }) ? [{ title: 'Read “' + lost.add + '” as well', sub: 'Adds it to the library folders', go: function () {
        var c = store.get('cfg', {}); c.folders = [lost.add].concat(WebDAV.rootNames()).join(', '); store.set('cfg', c); loadCfg(); closeQuestion('note'); drawNote(); toast('Reading “' + lost.add + '” as well.', 3500); scan();
      } }] : []).concat([
      { title: 'Hide this', sub: 'Until it happens again', go: function () {
        var hid = {}; list.forEach(function (t) { hid[t.id] = t.since; });
        store.set('noteHid', Object.assign(store.get('noteHid', {}), hid)); closeQuestion('note'); drawNote();
      } },
      { title: 'Close', go: function () { closeQuestion(); } }]));
  };
  /* When Lantern is opened, or comes back to the front: is everybody there? */
  function hello() {
    var asked = Date.now(), host = (/^https?:\/\/([^\/:]+)/i.exec(tcBase()) || [])[1], tv = TV.helper().then(askTv).catch(noop);
    tv.then(function () { return TV.ready(); }).then(function (ok) { if (ok) store.set('rooted', 1); if (ok || store.get('rooted', 0)) noticed('root', !ok); drawNote(); }).catch(noop);
    if (host) greet().then(function (j) {
      if (!j) { if (asleep(asked)) TV.ready().then(wakeMac); return; }
      tv.then(function () { if (tvHas) greet(); });
      return TV.ready().then(function (ok) { return ok ? TV.addressOf(host) : ''; }).catch(noop).then(function (mac) { if (mac || j.wake) store.set('wake', mac || j.wake); });
    });
  }
  /* Whichever helper is the better one to ask about a film right now. */
  function anyHelper() { return TV.helper().catch(function () { if (!tcBase()) throw new Error('no helper'); return tcBase(); }); }
  function opened(j, ours) {
    if (j && /^(gone|login|network|server)$/.test(j.code)) { cannotOpen(j); return; }
    if (j && j.info) { curInfo = j.info; pendingEmbedded = j.subs || []; tDur = j.info.duration || tDur; if (audioWish < 0) audioWish = firstAudio(j.info); }
    checkTvAudio((curInfo && curInfo.audio) || [], function () { if (ours()) begin(j && j.url, ours); });
  }
  function begin(url, ours) {
    var list = (curInfo && curInfo.audio) || [], ok = function (a) { return !a || canPlayA(a.codec); };
    var straight = function () { pendingAudio = audioWish > 0 ? audioWish : -1; direct(url); };
    if (!triedHelper && ok(list[0]) && ok(list[audioWish])) { straight(); return; }
    /* only the Mac can convert this. Is it there? */
    var asked = Date.now();
    greet().then(function (up) {
      if (up || !ours() || !asleep(asked) || !canWake()) return up;
      busy('Waking the Mac…'); return wakeMac();
    }).then(function (up) {
      if (!ours()) return;
      if (up || able('sound')) { convert(startAt); return; }
      var on = TV.known(), i;
      tvPlays = { dts: !!(on && on.dts), truehd: !!(on && on.truehd) };                       // DTS Enabler: in stereo is better than not at all
      if (!ok(list[audioWish > 0 ? audioWish : 0])) {
        for (i = 0; i < list.length && !(ok(list[i]) && !/commentary|descri/i.test(list[i].title || '')); i++);
        if (i === list.length) { cannotOpen(null); return; }
        audioWish = i; toast('The Mac isn’t answering, so this plays with another sound track: ' + trackName(list[i]) + '.', 7000);
      }
      straight();
    });
  }
  /* The track to begin with: the language picked in the previous episode, otherwise English (the helper knows which one, and skips commentaries). */
  function firstAudio(info) {
    var w = carry.audio, same = w ? (info.audio || []).filter(function (a) { return lang2(a.lang) === lang2(w.lang) && a.title === w.title; })
      .concat((info.audio || []).filter(function (a) { return lang2(a.lang) === lang2(w.lang) && !/commentary|descri/i.test(a.title || ''); })) : [];
    if (same.length) { audioPicked = true; return info.audio.indexOf(same[0]); }
    return info.english != null ? info.english : -1;
  }
  function setSrc(url, at) {
    loaded = false; bornAt = Date.now();
    if (video.hint) video.hint({ at: at || 0, track: transcoding ? 0 : Math.max(0, audioWish), fps: curInfo && curInfo.video && curInfo.video.fps || 0, plain: dtsMode() === 'convert',        // Google TV: its player begins right there
      title: $('#osd-title').textContent, sub: $('#osd-sub').textContent, pic: ((qItem && Meta.get(qItem.id) || {}).poster || '') });
    video.src = url;
    var p = video.play(); if (p && p.catch) p.catch(noop);
  }
  /* The film comes through the TV's own helper. That reads ahead into memory, so a short break in the connection goes unnoticed. */
  var tvUp = false, through = false, noAhead = false, held = 0;      // is that helper there? is it in use? did that go wrong with this film? how many seconds it has
  function direct(url) {
    transcoding = false; tOffset = held = 0; through = tvUp && !TV.google && !noAhead && store.get('ahead', true);
    setSrc(through ? TV.HELPER + '/ahead?src=' + srcOf(curFile) : url || WebDAV.streamUrl(curFile.url), startAt);
  }

  /* Through the helper: the picture untouched, the sound converted, or just the right track picked out. */
  function convert(at) {
    var base = able('sound'), r = ++req, a = audioWish;
    if (loaded) saveNow();
    unload(); transcoding = true; startAt = lastPos = at; busy('Preparing the sound…'); tick();
    json(base + '/start?src=' + srcOf(curFile) + '&start=' + Math.floor(at) + (a >= 0 ? '&a=' + a : ''), null, 75000).then(function (j) {
      if (r !== req) { if (j.id) fetch(base + '/stop?id=' + j.id).catch(noop); return; }
      if (j.error) { cannotOpen(j); return; }
      if (j.info) { curInfo = j.info; pendingEmbedded = j.subs || []; }
      tcId = j.id; oneWay = !!j.stream; tDur = j.duration || tDur; tcMode = j.audio; tcAudio = j.audio_index;
      setSrc(j.url); tOffset = j.start || 0;
    }).catch(function () { if (r === req) cannotOpen(null); });
  }
  function cannotOpen(j) {
    var c = (j && j.code) || '', again = function () { openFile(startAt, true); };
    if (c === 'gone') { problem('This file is gone', 'It is no longer on the server. Your library is being updated.'); autoScan(0); }
    else if (c === 'login') problem('The server refused the login', 'Check the username and password in the settings.', again);
    else if (c === 'network' || c === 'server') problem(c === 'network' ? 'The server can’t be reached' : 'The server isn’t handing out this file', j.error + '.', again);
    else if (!j) problem(able('sound') === TV.HELPER ? 'The TV’s helper isn’t answering' : !tcBase() ? 'The TV can’t play the sound of this file' : 'The Mac isn’t answering', able('sound') === TV.HELPER ? 'It has to convert the sound of this file.' : !tcBase() ? 'Lantern’s helper on a Mac or PC could convert it (see the settings).' : 'It has to convert the sound of this file. It may be asleep or switched off.', again);
    else if (c === 'ffmpeg') problem('This can’t be played', 'The file may be damaged, or still being uploaded (' + String(j.error).trim().split('\n').pop().split(': ').pop() + ').', again);
    else problem('This can’t be played', String(j.error).slice(0, 220) + '.', again);
  }
  function cannotPlay() {
    var v = curInfo && curInfo.video, a = currentAudio(), c = video.error ? video.error.code : 0;
    problem('This can’t be played', !TV.google && !macUp && !tvUp && (store.get('cfg', {}) || {}).user ? 'A TV can’t log in to a server while it plays something. The helper does that: on this TV if it is rooted, or on a computer. Without one the server has to hand out its files without a login.'
      : !TV.google && !macUp ? 'The TV can’t play this file by itself, and the helper on your Mac ' + (tcBase() ? 'isn’t answering.' : 'isn’t set up (see the settings).')
      : 'The TV doesn’t accept this file' + (v ? ' (' + vcodecLabel(v) + (a ? ', ' + acodecName(a) : '') + ')' : '') + '.' + (c ? ' Error ' + c + '.' : ''), function () { triedHelper = false; openFile(startAt, true); });
  }
  function reconnect() {                                     // the connection broke off: carry on from the same spot
    var at = lastPos;
    saveNow();
    if (++drops > 3) { problem('Playback stopped', 'The connection to this file keeps breaking off.', function () { drops = 0; openFile(at, true); }); return; }
    unload(); openFile(at, true);
  }
  /* A message in the player that stays until it is answered. */
  function problem(title, text, again) {
    var at = loaded ? lastPos : startAt;
    saveNow(); req++; unload(); startAt = lastPos = at; closePanel(); endScrub(); busy(false); osd(false); clearInterval(infoTimer); $('#info').classList.add('hidden');
    msgOpen = true; retry = again || null; $('#skip').classList.add('hidden');
    $('#msg-t').textContent = title; $('#msg-x').textContent = text;
    $('#msg-k').innerHTML = (again ? '<span id="msg-again">OK: try again</span>' : '') + '<span id="msg-close">Back: close</span>';
    $('#msg').classList.remove('hidden');
  }
  function hideMsg() { msgOpen = false; retry = null; $('#msg').classList.add('hidden'); }
  function answer() { var f = retry; hideMsg(); if (f) f(); else back(); }

  function showOsd(ms) {
    if (msgOpen) return;
    osd(true); $('#osd-sleep').textContent = sleep ? 'TV off ' + (sleep.at ? 'in ' + sleepText() : sleepText().toLowerCase()) : '';
    clearTimeout(osdTimer);
    osdTimer = setTimeout(function hide() {
      if (panel.open || scrub.on || !loaded) osdTimer = setTimeout(hide, 1000);
      else if (!video.paused) osd(false);
    }, ms || 3500);
  }
  function tick() {
    if (!curFile) return;
    if (loaded && !video.seeking) lastPos = pos();
    if (said && loaded && !video.seeking && (lastPos < said.a - 5 || lastPos > said.b + 5 || (lastPos > said.b && !(cueTrack && cueTrack.activeCues && cueTrack.activeCues.length)))) endSaid();
    var d = dur(), c = pos(), p = d ? Math.min(100, c / d * 100) : 0;
    $('#bar-fill').style.width = p + '%'; $('#bar-knob').style.left = p + '%';
    $('#t-cur').textContent = fmt(c); $('#t-dur').textContent = fmt(d);
    skipCheck();
    $('#t-state').textContent = !loaded ? '' : video.paused ? '❚❚ Paused' : (transcoding ? (tcMode === 'eac3' ? 'Audio converted' : 'Via transcoder') : '');
  }
  /* every 5 seconds while something is open */
  function beat() {
    if (!curFile || msgOpen) return;
    var n = Date.now(), d = dur(), part = d ? lastPos / d : 0, e = nextEntry();
    if (++beats % 12 === 0) { greet(); if (viaTv) askTv().catch(noop); }              // also while paused: otherwise the Mac clears the stream away and the TV's helper goes home
    if (document.hidden) { stuckSince = n; return; }
    if (!loaded) { if (bornAt && n - bornAt > 60000) { bornAt = 0; failed(); } return; }
    if (video.paused || Math.abs(lastPos - stuckAt) > 0.2) { if (!video.paused) { saveNow(); good += 5; } stuckAt = lastPos; stuckSince = n; if (good >= 60) drops = 0; }
    else if (d && d - lastPos < 3 && n - stuckSince > 8000) { goOn(); return; }                 // at the very end, but the TV didn't say so
    else { good = 0; if (n - stuckSince > 30000) { stuckSince = n; reconnect(); return; } }
    windowCues(); pollSegments(); meetCast(); if (good === 60) publish(0);
    if (good && able('pictures')) {
      var ten = Math.round(lastPos / 10) || 1;
      if (!thumbed) new Image().src = thumbUrl(lastPos);                                      // from then on the helper knows its way around this file: seek pictures come quickly
      if (ten !== thumbed && able('pictures') === TV.HELPER) [10, 20, -10].forEach(function (s) { new Image().src = thumbUrl(lastPos + s, true); });      // the TV needs more than a second for one of a 4K film: the nearest are made in advance
      thumbed = ten;
    }
    if (e && (macUp ? tcBase() : tvUp) && part > 0.4 && !ahead) { ahead = 1; if (!chapterSkips() && (macUp || !knownSkips(e.file.url))) fetch(segUrl(macUp ? tcBase() : TV.HELPER, e, 0, true)).catch(noop); }        // look for the next episode's intro in good time …
    if (e && part > 0.85 && ahead < 2) { ahead = 2; warm(e.file, 0); }                                                               // … and have its link ready
  }
  setInterval(beat, 5000);

  /* Ask the helper for the link and the codec details beforehand: playback then starts at once. */
  var warmTimer = null, warmed = {};
  function warm(file, ms) {
    clearTimeout(warmTimer);
    if (!file) return;
    warmTimer = setTimeout(function () {
      if (Date.now() - (warmed[file.url] || 0) < 3e5) return;
      warmed[file.url] = Date.now();
      anyHelper().then(function (base) { return fetch(base + '/prepare?warm=1&src=' + srcOf(file)); }).catch(function () { delete warmed[file.url]; });
    }, ms);
  }

  function failed() {                                         // it didn't even start
    if (!transcoding && able('sound') && !triedHelper) { triedHelper = true; convert(startAt); }
    else cannotPlay();
  }
  video.addEventListener('timeupdate', tick);
  video.addEventListener('pause', function () { if (curFile && loaded) { tick(); showOsd(); saveNow(); askWho(500); } });
  video.addEventListener('play', function () { tick(); showWho(null); });
  video.addEventListener('waiting', function () { if (curFile && !msgOpen) $('#spinner').classList.remove('hidden'); });
  video.addEventListener('seeking', drawPics);
  video.addEventListener('seeked', function () { if (curFile) { tick(); checkFeed(); windowCues(); drawPics(); if (video.paused) askWho(700); } });
  ['playing', 'canplay', 'seeked'].forEach(function (ev) { video.addEventListener(ev, function () { if (loaded) busy(false); }); });
  video.addEventListener('loadedmetadata', function () {
    if (!curFile || loaded) return;
    loaded = true; stuckSince = Date.now(); stuckAt = -1; good = 0;
    if (transcoding) startAt = tOffset; else if (startAt > 1) video.currentTime = startAt;
    lastPos = startAt;
    renderMarks();
    applyLook();
    if (subsReady) { foreign(); redrawCues(); } else setupSubs();
    if (pendingAudio >= 0 && !transcoding) {
      var w = pendingAudio, t = video.audioTracks; pendingAudio = -1;
      if (t && t.length > w) { for (var j = 0; j < t.length; j++) t[j].enabled = (j === w); }
      else if (able('sound')) { convert(startAt); return; }                                // this TV can't switch tracks itself: let the helper pick it out
    }
    pollSegments(); applyPicture(); loadCast(); if (!sonos && TV.can('sonos')) askSonos();
    if (panel.open) renderPanel();
    renderInfo(); tick();
  });
  video.addEventListener('error', function () {
    if (!curFile || msgOpen || !video.getAttribute('src')) return;
    /* Code 2 is the network. 3 and 4 mean the TV can't make sense of the file, but it says that about a download link that has run out as well.
       So the first remedy is always a new link; only if it stops at the same place again does the file go through the helper. */
    var net = video.error && video.error.code === 2, again;
    if (through) noAhead = true;                                                               // the next attempt goes straight to the server
    if (loaded) startAt = lastPos = TV.google && video.seeking ? pos() : lastPos;              // it may have jumped since it started
    again = errAt >= 0 && Math.abs(startAt - errAt) < 15; errAt = startAt;
    if (!again || (loaded && (net || (!TV.google && (transcoding || triedHelper || !macUp))))) reconnect(); else failed();      // on Google TV 3 and 4 do mean the file
  });
  video.addEventListener('ended', function () {
    if (!curFile || !loaded) return;
    var d = dur();
    if (d > 0 && lastPos < d * 0.9 && d - lastPos > 60) { noAhead = through; reconnect(); } else goOn();              // far from the end: that wasn't the end of the film but of the connection
  });

  /* ---------- codec descriptions ---------- */
  var SUPPORTED_A = ['eac3', 'ac3', 'aac', 'mp3'];
  /* DTS and TrueHD: "auto" lets the TV play them when the homebrew app DTS Enabler is on and that sounds at least as good as the helper's Dolby 5.1 (see tv.js). */
  var DTS_MODES = { auto: 'Auto', direct: 'Direct', convert: 'Convert' }, HD_AUDIO = /^(dts|truehd|mlp)$/;
  var tvPlays = { dts: false, truehd: false };
  function dtsMode() { var m = store.get('dtsMode', 'auto'); return DTS_MODES[m] ? m : 'auto'; }
  function canPlayA(codec) { return TV.takes ? TV.takes(codec) : SUPPORTED_A.indexOf(codec) >= 0 || (HD_AUDIO.test(codec) && tvPlays[codec === 'dts' ? 'dts' : 'truehd']); }
  /* Only a file with such a sound has to wait for the TV's answer. */
  function checkTvAudio(list, cb) {
    var m = dtsMode();
    tvPlays = { dts: m === 'direct', truehd: m === 'direct' };
    if (m !== 'auto' || !list.some(function (a) { return HD_AUDIO.test(a.codec); })) { TV.output(); cb(); return; }
    TV.sound(4000).then(function (p) { tvPlays = p; cb(); });
  }
  function br(b) { return !b ? '' : (b >= 1e6 ? (b / 1e6).toFixed(1) + ' Mbps' : Math.round(b / 1000) + ' kbps'); }
  function chanLabel(n) { return { 1: 'Mono', 2: 'Stereo', 6: '5.1', 8: '7.1' }[n] || (n + ' ch'); }
  function vcodecLabel(v) {
    var n = { hevc: 'HEVC (H.265)', h264: 'H.264 (AVC)', av1: 'AV1', vp9: 'VP9', mpeg2video: 'MPEG-2', vc1: 'VC-1' }[v.codec] || (v.codec || '?').toUpperCase();
    return n + (v.profile ? ' ' + v.profile : '');
  }
  function acodecName(a) {
    var p = a.profile || '', atmos = /atmos/i.test(p);
    switch (a.codec) {
      case 'eac3': return 'Dolby Digital Plus' + (atmos ? ' Atmos' : '');
      case 'ac3': return 'Dolby Digital';
      case 'truehd': return 'Dolby TrueHD' + (atmos ? ' Atmos' : '');
      case 'dts': return p ? p : 'DTS';
      case 'aac': return 'AAC' + (p && p !== 'LC' ? ' ' + p : '');
      case 'flac': return 'FLAC'; case 'opus': return 'Opus'; case 'mp3': return 'MP3';
      default: return (a.codec || '?').toUpperCase();
    }
  }
  function directAudioIndex() {
    var t = video.audioTracks;
    if (t && t.length) for (var i = 0; i < t.length; i++) if (t[i].enabled) return i;
    return 0;
  }
  function currentAudio() {
    if (!curInfo || !curInfo.audio || !curInfo.audio.length) return null;
    var i = transcoding && tcAudio >= 0 ? tcAudio : directAudioIndex();
    return curInfo.audio[i] || curInfo.audio[0];
  }

  /* ---------- subtitles ---------- */
  var langName = Names.langName, lang2 = Names.lang2;
  var subOpts = [], subIdx = -1, subLoading = -1, subDelay = 0, subsReady = false, delayTimer = null, onlineOn = null;
  var sub = null, cueTrack = null;                            // sub: the subtitles that are on: {opt, cues: [{a, b, text}] in film time, auto: just the foreign lines, …}

  /* All lines go onto one text track of our own. Hide, take the lines away, then switch off: in any other order the TV can leave the last line standing. */
  function wipeCues() {
    if (sub) sub.cues.forEach(function (c) { c.on = false; });
    $('#pics').textContent = '';
    if (!cueTrack) return;
    cueTrack.mode = 'hidden';
    try { while (cueTrack.cues && cueTrack.cues.length) cueTrack.removeCue(cueTrack.cues[0]); } catch (e) {}
    cueTrack.mode = 'disabled'; drawDemo();
  }
  function windowCues() {                                    // the TV only gets the lines of the next few minutes, a few dozen instead of thousands
    if (!sub || !loaded) return;
    var p = pos(), shift = subDelay - tOffset, mode = sub.opt.pic ? 'hidden' : 'showing';
    if (!cueTrack) { cueTrack = video.addTextTrack('subtitles', 'Lantern', 'en'); cueTrack.oncuechange = drawPics; }
    if (cueTrack.mode !== mode) cueTrack.mode = mode;
    sub.cues.forEach(function (c, i) {
      if (c.pics && c.b + subDelay < p - 30) c.imgs = null;
      else if (c.pics && c.a + subDelay < p + 20) loadPics(c);                    // a little before they are needed
      if (c.on || c.b + subDelay < p - 30 || c.a + subDelay > p + 240) return;
      c.on = true;
      if (c.b + shift <= 0) return;
      var q = new VTTCue(Math.max(0, c.a + shift), c.b + shift, c.text);
      if (c.top) { q.snapToLines = false; q.line = 6; }
      if (c.pics) q.id = String(i);
      cueTrack.addCue(q);
    });
  }
  /* Blu-ray subtitles are pictures, made by the helper. The (hidden) text track only says when; they are shown on a layer above the film.
     Their places belong to a screen of their own size, usually 1920x1080, whatever shape the film has. */
  function loadPics(c) {
    if (c.imgs) return c.imgs;
    var k = Math.min(innerWidth / c.size[0], innerHeight / c.size[1]), x0 = (innerWidth - c.size[0] * k) / 2, y0 = (innerHeight - c.size[1] * k) / 2;
    var at = resized(c.pics.map(function (p) { return [x0 + p[1] * k, y0 + p[2] * k, p[3] * k, p[4] * k]; }), look().size / 100);
    c.imgs = c.pics.map(function (p, i) {
      var im = new Image();
      im.onerror = lostPics;
      im.style.cssText = 'left:' + at[i][0] + 'px;top:' + at[i][1] + 'px;width:' + at[i][2] + 'px;height:' + at[i][3] + 'px';
      im.src = c.by + '/subpic?job=' + c.job + '&n=' + p[0];
      return im;
    });
    return c.imgs;
  }
  /* Pictures [x, y, width, height] in another size: those at the bottom grow upwards from their lower edge, those at the top downwards, and none leaves the screen. */
  function resized(list, z) {
    if (z !== 1) [true, false].forEach(function (low) {
      var g = list.filter(function (p) { return (p[1] + p[3] / 2 > innerHeight / 2) === low; }), l = Infinity, r = 0, t = Infinity, b = 0;
      g.forEach(function (p) { l = Math.min(l, p[0]); r = Math.max(r, p[0] + p[2]); t = Math.min(t, p[1]); b = Math.max(b, p[1] + p[3]); });
      var f = Math.min(z, innerWidth * 0.96 / (r - l), innerHeight * 0.9 / (b - t)), mid = (l + r) / 2, half = (r - l) * f / 2, edge = low ? b : t;
      var to = Math.max(innerWidth * 0.02 + half, Math.min(innerWidth * 0.98 - half, mid));
      g.forEach(function (p) { p[0] = to + (p[0] - mid) * f; p[1] = edge + (p[1] - edge) * f; p[2] *= f; p[3] *= f; });
    });
    return list;
  }
  function drawPics() {
    var el = $('#pics'), act = sub && sub.opt.pic && cueTrack && !video.seeking && cueTrack.activeCues, want = [], p = video.currentTime;
    for (var i = 0; act && i < act.length; i++) {
      var c = sub.cues[+act[i].id];
      if (c && act[i].startTime < p + 1 && act[i].endTime > p - 1) want = want.concat(loadPics(c));              // just after a jump the TV still names those of the old place
    }
    [].slice.call(el.children).forEach(function (im) { if (want.indexOf(im) < 0) el.removeChild(im); });
    want.forEach(function (im) { if (im.parentNode !== el) el.appendChild(im); });
    drawDemo();
  }
  function lostPics() {                                      // the helper was started again, or has tidied up after a very long pause: ask for them anew
    var s = sub;
    if (!s || !s.opt.pic || Date.now() - (s.lost || 0) < 10000) return;
    s.lost = Date.now(); wipeCues(); s.cues = []; s.seen = {}; feed(s, pos() - 20);
  }
  function redrawCues() { wipeCues(); checkFeed(); windowCues(); }
  function dropSub() { wipeCues(); sub = null; subLoading = -1; }
  function addCues(s, list, base) {
    list.forEach(function (l) {
      var c = { a: l.a + base, b: l.b + base, text: l.text, top: l.top, pics: l.pics, size: l.size, job: l.job, by: l.by }, k = Math.round(c.a * (l.pics ? 20 : 5));
      if ([k - 1, k, k + 1].some(function (x) { return s.seen[x + c.text]; })) return;           // read before, by an earlier run
      s.seen[k + c.text] = 1; s.cues.push(c); s.high = Math.max(s.high, c.a);
    });
    if (s.auto && !isSure(s.opt) && Names.areFull(s.cues)) {
      s.opt.skip = true; dropSub(); foreign(); if (panel.open) renderPanel();                 // these translate everything, not just the foreign lines
    }
    windowCues();
  }

  /* Subtitles inside the film come in pieces, starting just before the place being watched: reading them all would take as long as downloading the film. */
  function feed(s, from) {
    s.base = near(); s.run++; s.job = ''; s.have = s.tries = 0; s.at = Date.now(); s.from = s.low = s.high = Math.max(0, Math.floor(from));
    askSubs(s, s.run);
  }
  function askSubs(s, run) {
    var ours = function () { return sub === s && s.run === run; }, again = function (ms) { setTimeout(function () { if (ours()) askSubs(s, run); }, ms); };
    json(s.base + '/subs?src=' + srcOf(curFile) + '&i=' + s.opt.index + '&from=' + s.from + '&have=' + s.have + (s.job ? '&job=' + s.job : '') + (s.opt.pic ? '&pic=1' : '') + (s.auto && isSure(s.opt) ? '&calm=1' : ''), null, 40000).then(function (j) {
      if (!ours()) return;
      if (j.error) throw new Error(j.error);
      s.job = j.job; s.have = j.next; s.tries = 0; s.low = Math.min(s.low, j.from);
      addCues(s, s.opt.pic ? j.pics.map(function (p) { return { a: p[0], b: p[1], text: '', pics: p[2], size: j.size, job: j.job, by: s.base }; }) : Names.parseSubs(j.text), j.from); subsHere();
      if (j.state === 'more') again(s.high - lastPos > 300 ? 20000 : 1000);
      else if (j.state === 'done') s.high = Infinity;
      else if (++s.broke < 4) setTimeout(function () { if (ours()) feed(s, Math.max(s.from, s.high - 5)); }, 4000);
    }).catch(function (e) {
      if (!ours()) return;
      if (++s.tries < 3) again(3000);
      else if (viaTv && macUp) { viaTv = false; feed(s, pos() - 20); }                         // the other helper may manage
      else noSubs(e);
    });
  }
  function checkFeed() {                                     // after a jump: is this part read already, or about to be?
    var s = sub, p = pos();
    if (!s || s.opt.kind !== 'embedded' || !s.run) return;
    /* foreign lines are far between, and read slowly: the last one found doesn't tell how far that has got, the time does */
    if (p < s.low - 2 || p > (s.auto && isSure(s.opt) ? Math.max(s.high, s.from + 20 + (Date.now() - s.at) / 1000) : s.high + 90)) feed(s, p - 20);
  }
  function subsHere() { if (subLoading >= 0) { subLoading = -1; if (panel.open) renderPanel(); } }
  function noSubs(e) {
    var o = sub && sub.auto && sub.opt, t = tok;
    dropSub(); said = null;
    if (o) {                                                                                  // nobody asked for these: no message, but another try later
      o.miss = (o.miss || 0) + 1; o.skip = o.miss > 3;
      setTimeout(function () { if (t === tok) foreign(); }, 60000);
    } else { subIdx = -1; toast('Subtitles: ' + (e && e.message ? e.message : e), 5000); foreign(); }
    if (panel.open) renderPanel();
  }

  /* identifies the playing title (or another episode of it) for lookups: subtitles, intro and credits. Needs the TMDB match */
  function onlineKey(entry) {
    var m = qItem && Meta.get(qItem.id), e = entry || curEntry; if (!m || !m.tmdb || !e) return null;
    var tv = qItem.kind === 'tv';
    return { tmdb: m.tmdb, kind: tv ? 'tv' : 'movie', s: tv ? e.season : 0, e: tv ? e.ep : 0,
      key: (tv ? 'tv' : 'mv') + m.tmdb + (tv ? '-' + e.season + '-' + e.ep : '') };
  }
  function onlineQ(k, lang) { return 'tmdb=' + k.tmdb + '&kind=' + k.kind + '&s=' + k.s + '&e=' + k.e + '&lang=' + lang + '&key=' + k.key + '&fname=' + encodeURIComponent(curFile.name); }
  function checkOnline(cb) {
    var base = able('subtitles'); if (!base) return cb(false);
    if (onlineOn === base) return cb(true);
    json(base + '/online/status', null, 8000).then(function (j) { onlineOn = j.enabled ? base : ''; cb(!!onlineOn); }).catch(function () { cb(false); });
  }
  function vttOrError(r) {
    if ((r.headers.get('Content-Type') || '').indexOf('json') >= 0) return r.json().then(function (j) { throw new Error(j.error === 'none_found' ? 'No online subtitles found' : j.error === 'no_key' ? 'No SubDL key in the helper' : j.error); });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return r.text();
  }

  /* What there is to choose from. The language you picked last comes first, then English, then the rest. */
  function arrange(list) {
    var fav = lang2(store.get('sublang', '')), seen = {}, rank = function (o) { var l = lang2(o.lang); return l && l === fav ? 0 : l === 'en' ? 1 : l ? 2 : 3; };
    list.forEach(function (o, i) { o.n = i; o.label = langName(o.lang) + (o.note ? ' · ' + o.note : '') + (o.forced ? ' (forced)' : '') + (o.sdh ? ' SDH' : ''); });
    list.sort(function (a, b) { return rank(a) - rank(b) || (rank(a) > 1 ? langName(a.lang).localeCompare(langName(b.lang)) : 0) || !!a.forced - !!b.forced || !!a.pic - !!b.pic || !!a.note - !!b.note || !!a.sdh - !!b.sdh || a.n - b.n; });
    list.forEach(function (o) { var k = o.label; seen[k] = (seen[k] || 0) + 1; if (seen[k] > 1) o.label += ' ' + seen[k]; });
    return list;
  }
  function setupSubs() {
    var t = tok, k = onlineKey(), list = [], tt = video.textTracks;
    subsReady = true;
    for (var i = 0; tt && i < tt.length; i++) if (tt[i] !== cueTrack) tt[i].mode = 'disabled';                     // Lantern shows the subtitles, not the TV
    pendingEmbedded.forEach(function (s) {
      if (!s.text && !s.pic) return;
      var x = Names.subInfo(s.title || '');
      list.push({ kind: 'embedded', index: s.index, pic: s.pic, lang: s.lang && s.lang !== 'und' ? s.lang : x.lang, forced: s.forced || x.forced, sdh: x.sdh, note: x.note, lines: s.lines });
    });
    (store.get('subs', {})[curFile.url] || []).forEach(function (s) { list.push(Object.assign({ kind: 'file' }, s)); });
    subOpts = arrange(list);
    var w = carry.sub, best = -1, top = 0;                                        // subtitles start off, unless this episode follows on from one where they were on
    if (w) subOpts.forEach(function (o, i) {
      var s = lang2(o.lang) === lang2(w.lang) && !!o.forced === !!w.forced ? 1 + (!!o.sdh === !!w.sdh) + (o.kind === w.kind) + ((o.note || '') === (w.note || '')) : 0;
      if (s > top) { top = s; best = i; }
    });
    if (best >= 0) selectSub(best); else { foreign(); if (panel.open) renderPanel(); }
    if (!k || !able('subtitles')) return;
    json(able('subtitles') + '/online/cached?key=' + k.key, null, 8000).then(function (j) {
      if (t !== tok) return;
      (j.langs || []).forEach(function (l) { subOpts.push({ kind: 'online', lang: l, label: langName(l) + ' (online)' }); });
      if (panel.open) renderPanel();
    }).catch(noop);
  }
  function fetchSubText(opt) {
    var base = near(), k = onlineKey();
    if (opt.kind === 'online') return k ? fetch(able('subtitles') + '/online/get?' + onlineQ(k, opt.lang) + '&auto=1').then(vttOrError) : Promise.reject(new Error('No TMDB match'));
    return (base ? fetch(base + '/sub?src=' + srcOf(opt)) : fetch(opt.url, { headers: WebDAV.authHeaders() })).then(vttOrError);
  }
  /* i: place in the list, -1 for off. `text`: what was just downloaded from the online search. */
  function selectSub(i, text) {
    var opt = subOpts[i];
    dropSub(); said = null; subIdx = opt ? i : -1;
    if (opt) { subLoading = i; if (opt.lang) store.set('sublang', opt.lang); readSub(opt, false, text); } else foreign();
    if (panel.open) renderPanel();
  }
  function readSub(opt, auto, text) {
    var s = sub = { opt: opt, auto: auto, cues: [], seen: {}, run: 0, broke: 0, low: 0, high: 0 };
    if (opt.kind === 'embedded') { feed(s, lastPos - 20); return; }
    (text != null ? Promise.resolve(text) : fetchSubText(opt)).then(function (t) {
      if (sub !== s) return;
      addCues(s, Names.parseSubs(t), 0);
      if (!s.cues.length) throw new Error('there is nothing in this file');
      subsHere(); if (!auto) fitSub(s, 0);
    }).catch(function (e) { if (sub === s) noSubs(e); });
  }

  /* Subtitles from somewhere else may have been made for another copy of the film. The Mac listens to a few places of this one and says how far they are off. */
  function fitSub(s, n) {
    if (!tcBase() || macUp === false || !curFile) return;
    if (!s.lines) s.lines = JSON.stringify({ lines: s.cues.map(function (c) { return [+c.a.toFixed(2), +c.b.toFixed(2), c.text.replace(/<[^>]*>|\s+/g, ' ').trim().length]; }) });
    json(tcBase() + '/subfit?src=' + srcOf(curFile) + '&a=' + Math.max(0, audioWish), { method: 'POST', body: s.lines }, 20000).then(function (j) {
      if (sub !== s) return;
      if (j.state === 'working') { if (n < 60) setTimeout(function () { if (sub === s) fitSub(s, n + 1); }, 2500); return; }
      if (!j.sure || (j.rate === 1 && Math.abs(j.shift) < 0.4)) return;                        // that close, nobody notices
      s.fit = j; if (s.hand) return;                                                           // moved by hand in the meantime: that counts
      subDelay = 0; useFit(s, true);
      if (n) toast('The subtitles ' + (j.rate !== 1 ? 'were made for another speed' : 'came ' + Math.abs(j.shift).toFixed(1) + ' s too ' + (j.shift > 0 ? 'early' : 'late')) + '. They fit now.', 5000);
    }).catch(noop);
  }

  function useFit(s, on) {
    s.fitOn = on;
    s.cues.forEach(function (c) { if (c.a0 == null) { c.a0 = c.a; c.b0 = c.b; } c.a = on ? c.a0 * s.fit.rate + s.fit.shift : c.a0; c.b = on ? c.b0 * s.fit.rate + s.fit.shift : c.b0; });
    redrawCues(); if (panel.open) renderPanel();
  }

  /* Without subtitles, what is said in another language is still translated, if there is a track with just that, in the language of the sound. */
  function foreignTrack() {
    var a = (curInfo && curInfo.audio && curInfo.audio[audioWish]) || currentAudio();
    return subOpts[Names.foreignSubs(subOpts, a && Names.lang(a.lang) ? lang2(a.lang) : 'en', dur() / 60)];
  }
  /* Really just the foreign lines? The number of lines tells (see Names.foreignSubs), or that the full subtitles are there as well. */
  function isSure(o) { return !!o.lines || subOpts.some(function (x) { return !x.forced && lang2(x.lang) === lang2(o.lang); }); }
  function foreign() {
    if (subIdx >= 0 || !subsReady || said) return;
    var o = store.get('foreign', true) ? foreignTrack() : null;
    if (sub && sub.opt === o) return;
    dropSub(); if (o) readSub(o, true);
  }

  /* "What did they say?": ten seconds back, with subtitles for just that bit. Pressed again it goes back further, and they stay until where it began. */
  var said = null;                                            // {a, b: from where to where in the film}
  function saidTrack() {                                      // in the language of the sound, else the one that was used last, else English
    var a = (curInfo && curInfo.audio && curInfo.audio[audioWish]) || currentAudio(), full = subOpts.filter(function (o) { return !o.forced || (o.skip && !o.miss); }), hit = null;
    [a && Names.lang(a.lang) ? lang2(a.lang) : '', lang2(store.get('sublang', '')), 'en'].some(function (l) { return l && (hit = full.filter(function (o) { return lang2(o.lang) === l; })[0]); });
    return hit || full.filter(function (o) { return !o.lang; })[0];
  }
  function whatSaid() {
    if (!loaded || !curFile || msgOpen) return;
    var t = scrub.on ? scrub.t : pos(), b = said ? said.b : t + 1, o = subIdx < 0 && saidTrack();
    endScrub(); commitSeek(t - 10); if (video.paused) togglePlay();
    if (subIdx >= 0) return;                                  // they are on anyway
    if (!o) { toast(subOpts.length ? 'There are no subtitles in that language, so this only goes back ten seconds.' : 'There are no subtitles in this file, so this only goes back ten seconds.', 4500); return; }
    if (!sub || sub.opt !== o) { dropSub(); readSub(o, false); }
    said = { a: Math.max(0, t - 10), b: b };
  }
  function endSaid() { said = null; dropSub(); foreign(); }

  /* What subtitles look like, in percent. White letters shine much brighter in an HDR film, so that brightness is remembered separately. */
  var LOOK = { size: [70, 180], light: [30, 100] };
  function inHdr() { var v = curInfo && curInfo.video; return !!v && !!((v.hdr && v.hdr !== 'SDR') || v.dv_profile); }
  function look() { var l = store.get('subLook', {}); return { size: l.size || 100, light: l[inHdr() ? 'hdr' : 'sdr'] || 100 }; }
  function applyLook() {
    var l = look(), c = Math.round(l.light * 2.55), css = $('#s-player').style;
    css.setProperty('--sub-size', l.size / 100); css.setProperty('--sub-color', 'rgb(' + [c, c, c] + ')'); css.setProperty('--sub-pics', l.light < 100 ? 'brightness(' + l.light / 100 + ')' : 'none');
    if (sub && sub.opt.pic) { sub.cues.forEach(function (x) { x.imgs = null; }); drawPics(); }
  }
  function adjustLook(what, d) {                             // d: a step up or down, 0 for the usual
    var l = store.get('subLook', {}), m = LOOK[what];
    l[what === 'size' ? 'size' : inHdr() ? 'hdr' : 'sdr'] = d ? Math.max(m[0], Math.min(m[1], look()[what] + d * 10)) : 100;
    store.set('subLook', l); applyLook(); renderPanel();
  }
  /* While the cursor is on size or brightness, a sample shows what comes out, unless there is a real line to look at. */
  var demo = false;
  function showDemo(row) { demo = !!(row && row.look); drawDemo(); }
  function drawDemo() { var a = cueTrack && cueTrack.activeCues; $('#subdemo').classList.toggle('hidden', !demo || !!(a && a.length)); }
  function adjustDelay(d) {
    subDelay = Math.round((subDelay + d) * 10) / 10; if (sub) sub.hand = true;
    renderPanel();
    clearTimeout(delayTimer); delayTimer = setTimeout(redrawCues, 300);
  }

  /* online search */
  var srch = { lang: 'en', results: [], state: '' };
  var SEARCH_LANGS = ['en', 'es', 'fr', 'de', 'it', 'pt', 'nl', 'sv', 'da', 'no', 'fi', 'pl', 'ru', 'ja', 'ko', 'zh', 'ar', 'tr'];
  function openSearch() {
    var t = tok, pref = lang2(store.get('sublang', 'en'));
    if (!onlineKey()) { toast('Online subtitles need a TMDB match for this title.', 5000); return; }
    checkOnline(function (ok) {
      if (t !== tok || !panel.open) return;
      if (!ok) { toast(macUp === false ? 'The Mac isn’t answering. To search without it, click “Let the TV search by itself” on the Mac’s status page once.' : 'Add a free SubDL API key to ~/.lantern-helper/config.json on the Mac (and keep the helper running).', 8000); return; }
      srch.lang = SEARCH_LANGS.indexOf(pref) >= 0 ? pref : 'en';
      panel.view = 'search'; panel.sel.Subtitles = 0; runSearch();
    });
  }
  function runSearch() {
    var k = onlineKey(), lang = srch.lang, t = tok, ours = function () { return t === tok && srch.lang === lang && panel.open && panel.view === 'search'; };
    srch.state = 'Searching…'; srch.results = []; renderPanel();
    json(able('subtitles') + '/online/search?' + onlineQ(k, lang), null, 40000).then(function (j) {
      if (!ours()) return;
      if (j.error) srch.state = j.error === 'no_key' ? 'No SubDL key set in the helper' : String(j.error);
      else { srch.results = j.results || []; srch.state = srch.results.length ? '' : 'No subtitles found for this language'; }
      renderPanel();
    }).catch(function () { if (ours()) { srch.state = 'Search failed'; renderPanel(); } });
  }
  function pickResult(r) {
    var k = onlineKey(), lang = srch.lang, t = tok;
    srch.state = 'Downloading…'; renderPanel();
    fetch(able('subtitles') + '/online/get?' + onlineQ(k, lang) + '&url=' + encodeURIComponent(r.url)).then(vttOrError).then(function (text) {
      if (t !== tok) return;
      var idx = -1; subOpts.forEach(function (o, i) { if (o.kind === 'online' && o.lang === lang) idx = i; });
      if (idx < 0) idx = subOpts.push({ kind: 'online', lang: lang, label: langName(lang) + ' (online)' }) - 1;
      panel.view = 'list'; panel.sel.Subtitles = idx + 1;
      selectSub(idx, text);
    }).catch(function (e) { if (t === tok && panel.open) { srch.state = 'Download failed: ' + (e && e.message ? e.message : e); renderPanel(); } });
  }

  /* ---------- audio / subtitle panel ---------- */
  function audioTitle(a) { var t = (a.title || '').trim(); return t.toLowerCase() === langName(a.lang).toLowerCase() ? '' : t; }      // many files only repeat the language here
  function trackName(a) { var l = langName(a.lang), t = audioTitle(a); return !t ? l : t.toLowerCase().indexOf(l.toLowerCase()) === 0 ? t : l + ' · ' + t; }
  function audioRows() {
    var rows = [], cur = currentAudio();
    if (curInfo && curInfo.audio && curInfo.audio.length) {
      curInfo.audio.forEach(function (a) {
        var bits = [];
        if (a.rate) bits.push((a.rate / 1000) + ' kHz');
        if (a.bitrate) bits.push(br(a.bitrate));
        if (audioTitle(a)) bits.push(audioTitle(a));
        if (!canPlayA(a.codec)) bits.push(able('sound') ? 'converted to Dolby Digital Plus' : !tcBase() ? 'TV can’t decode' : macUp === false ? 'needs the Mac' : 'converted to Dolby Digital Plus');
        rows.push({ title: langName(a.lang) + ' · ' + acodecName(a) + ' ' + chanLabel(a.channels), sub: bits.join(' · '), on: a === cur });
      });
    } else {
      var t = video.audioTracks;
      if (t && t.length) for (var i = 0; i < t.length; i++) rows.push({ title: t[i].label || langName(t[i].language) || ('Track ' + (i + 1)), sub: '', on: t[i].enabled });
    }
    return rows.concat(sonosRows());
  }
  function fmtDelay(d) { return (d > 0 ? '+' : '') + d.toFixed(1) + ' s'; }
  function subRows() {
    if (panel.view === 'search') {
      var rows = [{ kind: 'lang', title: '◀  ' + langName(srch.lang) + '  ▶', sub: 'Choose language, then pick a result', on: false }];
      srch.results.forEach(function (r) { rows.push({ kind: 'result', title: r.release || 'Subtitle', sub: (r.hi ? 'Hearing impaired · ' : '') + (r.full_season ? 'Season pack · ' : '') + (r.author || ''), on: false, r: r }); });
      if (srch.state) rows.push({ title: srch.state, sub: '', on: false, dim: true, kind: 'msg' });
      return rows;
    }
    /* what is on has its settings right below */
    var out = [{ title: 'Off', sub: '', on: subIdx < 0, pick: -1 }], f = foreignTrack(), on = store.get('foreign', true);
    if (subIdx < 0) out = out.concat({ kind: 'delay', title: 'Translate foreign lines', sub: subOpts.length && !f ? 'Not included in this file' : 'OK to switch', value: on ? 'On' : 'Off', flip: true }, f && on ? lookRows() : []);
    subOpts.forEach(function (o, i) {
      out.push({ title: o.label, sub: (subLoading === i ? 'Loading… · ' : '') + (o.kind === 'embedded' ? 'Embedded' + (o.pic ? ' · Blu-ray pictures' : '') : o.kind === 'online' ? 'Downloaded' : 'Subtitle file'), on: i === subIdx, pick: i });
      if (i === subIdx) out = out.concat(lookRows());
    });
    if (!subOpts.length) out.push({ title: 'No subtitles in this file', sub: (curInfo && curInfo.subs && curInfo.subs.some(function (s) { return !s.text && !s.pic; })) ? 'It has DVD or TV subtitles made of pictures; those can’t be shown' : '', on: false, dim: true, kind: 'msg' });
    if (able('subtitles') || (tcBase() && tvUp)) out.push({ kind: 'action', title: 'Find subtitles online…', sub: 'SubDL', on: false });
    return out;
  }
  function lookRows() {
    var l = look(), fit = sub && sub.fit && !subDelay, row = function (title, note, value, adjust) { return { kind: 'delay', title: title, sub: note, value: '◀  ' + value + '  ▶', adjust: adjust, look: title !== 'Delay' }; };
    return [row('Size', 'OK for normal', l.size + ' %', function (d) { adjustLook('size', d); }),
      row('Brightness', inHdr() ? 'In HDR films · OK for full' : 'OK for full', l.light + ' %', function (d) { adjustLook('light', d); }),
      row('Delay', !fit ? 'OK for none' : !sub.fitOn ? 'OK to fit them to the sound' : (sub.fit.rate === 1 ? 'Moved by ' + fmtDelay(sub.fit.shift) : 'Speed changed') + ' to fit the sound · OK to undo', fmtDelay(subDelay),
        function (d) { if (!d && fit) { useFit(sub, !sub.fitOn); return; } if (!d) subDelay = 0; adjustDelay(d * 0.5); })];
  }
  function panelTabs() { return ['Audio', 'Subtitles'].concat(chapters().length ? ['Chapters'] : [], cast.length ? ['Cast'] : [], TV.can('picture') ? ['TV'] : [], ['More']); }
  function panelRows() { return { Audio: audioRows, Subtitles: subRows, Chapters: chapterRows, Cast: castRows, TV: tvRows, More: moreRows }[panel.tab](); }
  function moreRows() {
    return [{ kind: 'action', title: 'What did they say?', sub: 'Ten seconds back, with subtitles for that bit (blue button)', go: function () { closePanel(); whatSaid(); } }]
      .concat(qItem && qItem.kind === 'tv' ? [{ kind: 'delay', title: 'Skip intros by itself', sub: 'In this show · OK to switch', value: autoOn() ? 'On' : 'Off', go: function () { setAuto(!autoOn()); renderPanel(); } }] : [])
      .concat({ kind: 'delay', title: 'Turn the TV off', sub: 'OK for never', value: '◀  ' + sleepText() + '  ▶', adjust: stepSleep })
      .concat(tvUp && !TV.google ? [{ kind: 'delay', title: 'Read ahead', sub: 'Bridges short breaks in the connection · from the next film on', value: store.get('ahead', true) ? 'On' : 'Off', go: function () { store.set('ahead', !store.get('ahead', true)); renderPanel(); } }] : []);
  }
  function chapterRows() {
    var cur = chapterAt(pos());
    return chapters().map(function (c, i) { return { title: (i + 1) + '. ' + c.title, sub: fmt(c.start), on: i === cur }; });
  }
  function renderPanel() {
    if (panelTabs().indexOf(panel.tab) < 0) panel.tab = 'Audio';
    if (panel.tab === 'Cast' && panel.view === 'list' && canWho() && !isFresh()) askWho(0);
    var rows = panelRows(), sel = panel.sel[panel.tab] = Math.max(0, Math.min(panel.sel[panel.tab] || 0, Math.max(0, rows.length - 1)));
    var html = '<div class="ptabs">' + panelTabs().map(function (t) { return '<span class="' + (t === panel.tab ? 'on' : '') + '">' + t + '</span>'; }).join('') + '</div><div class="plist" id="plist">';
    html += rows.map(function (r, i) {
      var cls = 'prow' + (r.on ? ' on' : '') + (r.dim ? ' dim' : '') + (r.kind ? ' k-' + r.kind : '');
      return (r.head ? '<div class="phead">' + esc(r.head) + '</div>' : '') + '<div class="' + cls + '" data-i="' + i + '">' + (r.kind === 'who' || r.kind === 'title' ? faceOf(r) : '<span class="rad"></span>') + '<div class="pt"><b>' + esc(r.title) + '</b>' + (r.sub ? '<small>' + esc(r.sub) + '</small>' : '') + '</div>' + (r.value ? '<em>' + esc(r.value) + '</em>' : '') + '</div>';
    }).join('');
    html += '</div><div class="phint">◀ ▶ tab &nbsp;·&nbsp; ▲ ▼ choose &nbsp;·&nbsp; OK select &nbsp;·&nbsp; Back ' + (panel.view !== 'list' ? 'to list' : 'close') + '</div>';
    var key = panel.tab + panel.view, was = $('#plist'), y = was && panel.key === key ? was.scrollTop : -1;
    if (panel.key !== key || panel.html !== html || !was) $('#panel').innerHTML = panel.html = html;      // only the cursor moved: the list stays as it is (and its pictures don't flicker)
    panel.key = key;
    $$('#panel .prow').forEach(function (x, i) { x.classList.toggle('sel', i === sel); });
    var s = $('#panel .prow.sel'), pl = $('#plist'), to = s ? Math.max(0, s.offsetTop - pl.clientHeight / 2) : 0;
    scrollTo_(pl, 'scrollTop', y < 0 ? to : y, true);                                          // same list: carry on from where it was
    if (y >= 0) scrollTo_(pl, 'scrollTop', to);
    showDemo(rows[sel]);
  }
  function movePanel(d) { panel.sel[panel.tab] += d; renderPanel(); }
  function openPanel() {
    panel.open = true; panel.tab = 'Audio'; panel.view = 'list'; panel.key = '';
    var a = audioRows(); panel.sel = { Audio: Math.max(0, a.map(function (r) { return r.on; }).indexOf(true)), Subtitles: subIdx + 1, Chapters: Math.max(0, chapterAt(pos())), Cast: 0, TV: 0, More: 0 };
    askPicture(); askSonos();
    $('#skip').classList.add('hidden');
    renderPanel();
    $('#info').classList.add('hidden');
    $('#panel').classList.remove('hidden');
    showOsd(60000);
  }
  function closePanel() {
    panel.open = false; panel.view = 'list'; showDemo();
    $('#panel').classList.add('hidden');
    if (loaded) { renderInfo(); showOsd(3000); }
  }
  function applyPanel() {
    var sel = panel.sel[panel.tab], rows;
    if (panel.tab === 'Audio') { var x = audioRows()[sel]; if (x && (x.eq || x.adjust)) applyTv(x); else { selectAudio(sel); renderPanel(); } return; }
    if (panel.tab === 'Chapters') { var ch = chapters()[sel]; if (ch) { closePanel(); commitSeek(ch.start); } return; }
    if (panel.tab === 'TV') { applyTv(tvRows()[sel]); return; }
    if (panel.tab === 'More') { var m = moreRows()[sel]; if (m.go) m.go(); else m.adjust(0); return; }
    if (panel.tab === 'Cast') {
      var p = panel.view === 'list' && castRows()[sel]; if (!p) return;
      if (p.kind === 'delay') { store.set('who', !store.get('who', true)); if (!store.get('who', true)) $('#who').classList.add('hidden'); renderPanel(); }
      else if (p.c) { panel.view = 'person'; panel.who = { c: p.c, d: null, sel: sel }; panel.sel.Cast = 0; renderPanel(); (function (w) { Meta.person(p.c.id).then(function (d) { w.d = d || { list: [], none: true }; if (panel.open && panel.who === w && panel.view === 'person') renderPanel(); }); })(panel.who); }
      return;
    }
    rows = subRows(); var r = rows[sel]; if (!r) return;
    if (panel.view === 'search') { if (r.kind === 'result') pickResult(r.r); return; }
    if (r.kind === 'action') openSearch();
    else if (r.adjust) r.adjust(0);
    else if (r.flip) { store.set('foreign', !store.get('foreign', true)); foreign(); renderPanel(); }
    else if (r.kind !== 'msg') { panel.sel.Subtitles = r.pick + 1; selectSub(r.pick); }
  }
  function selectAudio(i) {
    var a = curInfo && curInfo.audio && curInfo.audio[i], t = video.audioTracks;
    if (a && a === currentAudio()) return;
    if (a) { audioWish = i; audioPicked = true; }
    if (a && able('sound') && (transcoding || !canPlayA(a.codec) || !(t && t.length > i))) convert(pos());       // through the helper, on that track
    else if (t && t.length > i) { for (var j = 0; j < t.length; j++) t[j].enabled = (j === i); if (panel.open) renderPanel(); }
    else toast('This TV can’t switch audio for this file.');
    foreign();
  }

  /* ---------- who is that? ----------
     When the film is paused, the helper on the Mac compares the faces of the last few seconds with TMDB's portraits of the people who play in it, and the ones it is
     sure of appear on the picture. The Cast tab has everybody. Drawn faces belong to nobody: with cartoons the tab lists the voices, and that is all. */
  var cast = [], toon = false, met = false, seen = null, whoNo = 0, whoTimer = null, whoOff = false;      // seen: {at, list, got}; list null = still looking
  function forgetCast() { cast = []; toon = met = false; }
  function loadCast() {
    var t = tok, item = qItem, e = curEntry;
    if (cast.length || !item || !e || !Meta.enabled()) return;
    Meta.details(item).then(function () { return Meta.cast(item, e.season, e.ep); }).then(function (list) {
      if (t !== tok || !curFile) return;
      cast = list; toon = ((Meta.get(item.id) || {}).genres || []).indexOf('Animation') >= 0;
      if (panel.open) renderPanel();
      if (loaded && video.paused) askWho(0);
    });
  }
  function canWho() { return !!(able('names') && curFile && loaded && cast.length && !toon && !whoOff); }
  function whoUrl(at) { return able('names') + '/who?src=' + srcOf(curFile) + '&people=' + cast.filter(function (c) { return c.photo; }).map(function (c) { return c.id; }).join() + '&key=' + encodeURIComponent(getCfg().tmdb) + (at == null ? '' : '&t=' + at.toFixed(1)); }
  /* The first time, the helper needs a few seconds to get to know a cast. Better now than when somebody asks. */
  function meetCast() { if (!met && good >= (able('names') === TV.HELPER ? 30 : 1) && canWho() && store.get('who', true)) {      // the TV itself has enough to do at first: the read-ahead buffer is filling up
    met = true; json(whoUrl()).then(function (j) { whoOff = j.state === 'off'; }).catch(noop); } }
  /* Is what the Cast tab knows good enough? The film may be going on, so an answer that has only just come in counts, too. */
  function isFresh() { var far = seen ? Math.abs(seen.at - pos()) : 1e9; return far < 5 || (seen && (seen.list ? Date.now() - seen.got < 5000 : far < 45)); }
  function askWho(ms) {
    clearTimeout(whoTimer); showWho(null);
    whoTimer = setTimeout(function () {
      var menu = panel.open && panel.tab === 'Cast', n = whoNo, t = tok, at = pos();
      if (!canWho() || !(menu || (video.paused && store.get('who', true)))) return;
      seen = { at: at, list: null };
      json(whoUrl(at), null, 45000).then(function (j) {
        if (n !== whoNo || t !== tok) return;
        whoOff = j.state === 'off';
        showWho({ at: at, got: Date.now(), list: (j.people || []).map(function (p) { return cast.filter(function (c) { return c.id === p.id; })[0]; }).filter(Boolean) });
        if (panel.open && panel.tab === 'Cast') renderPanel();
      }, function () { if (n === whoNo) { seen = { at: at, got: Date.now(), list: [] }; if (panel.open && panel.tab === 'Cast') renderPanel(); } });
    }, ms);
  }
  function faceOf(c) { return c.photo ? '<img src="' + esc(c.photo) + '" alt="">' : '<i>' + esc(c.title.charAt(0)) + '</i>'; }
  function showWho(s) {
    var el = $('#who'), list = (s && s.list) || [];
    if (!s) whoNo++;
    seen = s;
    if (list.length && video.paused && store.get('who', true)) {
      el.innerHTML = '<small>In this scene</small>' + list.slice(0, 5).map(function (c) { return '<div>' + faceOf({ photo: c.photo, title: c.name }) + '<p><b>' + esc(c.name) + '</b><span>' + esc(c.role) + '</span></p></div>'; }).join('');
      el.classList.remove('hidden');
    } else el.classList.add('hidden');
  }
  function toList() { if (panel.view === 'person' && panel.who) panel.sel.Cast = panel.who.sel; panel.view = 'list'; renderPanel(); }
  /* One of them, chosen in the list: where do I know them from? */
  function personRows(w) {
    var row = function (x) { return { kind: 'title', title: x.title + (x.year ? ' (' + x.year + ')' : ''), sub: x.as ? 'as ' + x.as : x.kind === 'tv' ? 'Show' : 'Film', photo: x.poster.replace('/w342/', '/w92/'), value: x.had ? '✓' : '' }; };
    var k = w.d && !w.d.none && knownFrom(w.d, qItem || {}), life = w.d ? lifeText(w.d) : '', top = [{ kind: 'who', title: w.c.name, sub: [w.c.role ? 'as ' + w.c.role : '', life].filter(Boolean).join(' · '), photo: w.c.photo }];
    if (!k) return top.concat({ kind: 'msg', title: w.d ? 'TMDB didn’t answer' : 'Looking…', dim: true });
    var a = k.know.map(row), b = k.other.map(row); if (a.length) a[0].head = 'You know them from'; if (b.length) b[0].head = a.length ? 'Also known for' : 'Known for';
    return top.concat(a, b);
  }
  function castRows() {
    if (panel.view === 'person') return personRows(panel.who);
    var row = function (c) { return { kind: 'who', title: c.name, sub: c.role, photo: c.photo, c: c }; }, rows = [], now = canWho() ? seen : null;
    if (canWho()) {
      rows.push({ kind: 'delay', title: 'Names on the picture when paused', sub: 'OK to switch', value: store.get('who', true) ? 'On' : 'Off' });
      if (now && now.list) rows = rows.concat(now.list.length ? now.list.map(row) : [{ kind: 'msg', title: 'Nobody Lantern is sure of', dim: true }]);
      else rows.push({ kind: 'msg', title: 'Looking…', dim: true });
      rows[1].head = 'In this scene';
    }
    var all = cast.map(row); if (all.length) all[0].head = (toon ? 'Voices' : 'Cast') + (qItem && qItem.kind === 'tv' ? ' of this episode' : '');
    return rows.concat(all);
  }

  /* ---------- the TV's own settings (needs the Homebrew Channel, see tv.js) ----------
     A film or show can have a picture mode of its own. The TV only lets Lantern change the mode of what is on the screen (SDR, HDR or Dolby Vision), so it is set
     once the film is running and put back before the film is closed. Until that has worked, `picBefore` remembers what it was. */
  var pic = null, picTimer = null;                           // pic: what the TV said last, see TV.picture()
  function picWish() { return (qItem && store.get('picture', {})[qItem.id]) || {}; }
  function askPicture() {
    if (!TV.can('picture')) return Promise.resolve();
    TV.output().then(function () { tvTab(noop); });
    return TV.picture().then(function (p) { tvTab(function () { pic = p; }); }, function () { pic = null; });
  }
  /* Rows of the TV tab come and go as the TV and the Sonos answer. The cursor stays on the one it is on. */
  function tvTab(change) {
    var r = panel.open && tvRows()[panel.sel.TV], i;
    change();
    if (!panel.open) return;
    if (r && r.kind !== 'msg') { i = tvRows().map(function (x) { return x.title; }).indexOf(r.title); if (i >= 0) panel.sel.TV = i; }
    renderPanel();
  }
  function remember(what, key, value) { var o = store.get(what, {}); if (value) o[key] = value; else delete o[key]; store.set(what, o); }
  /* Make the TV show it like this. mode null: the way it was before Lantern changed anything. */
  function setPic(mode) {
    var p = pic, own = store.get('picBefore', {})[p.range], want = mode || own;
    if (!want || p.list.indexOf(want) < 0) return Promise.resolve();
    if (mode && !own && mode !== p.mode) remember('picBefore', p.range, p.mode);
    return (want === p.mode ? Promise.resolve() : TV.setPicture(want)).then(function () { p.mode = want; if (want === (own || want) && !mode) remember('picBefore', p.range); });
  }
  /* As soon as the film is on the screen, when the TV has switched to HDR or Dolby Vision. */
  function applyPicture() {
    var t = tok;
    clearTimeout(picTimer);
    if (!Object.keys(picWish()).length && !Object.keys(store.get('picBefore', {})).length) return;
    [400, 3000].forEach(function (ms) {                       // once more in case the TV was slow to switch
      picTimer = setTimeout(function () {
        if (t === tok) TV.ready().then(function (ok) {
          if (ok && t === tok) return askPicture().then(function () { if (pic && t === tok) return setPic(picWish()[pic.range]); });
        }).catch(noop);
      }, ms);
    });
  }
  /* A Sonos soundbar has two switches the TV knows nothing about. The Mac's helper can reach it, or else the TV's own. sonos: what it is set to, null without one.
     Night Sound can also come on by itself; the helpers see to that. The hour is remembered here, so that both have the same one. */
  var sonos = null, sonosAt = '', NIGHTS = [0, 20, 21, 22, 23, 24];
  function sonosBases() { return [macUp && tcBase() ? tcBase() : '', tvUp || TV.can('sonos') ? TV.HELPER : ''].filter(Boolean); }
  function sonosAsk(base, change) { return json(base + '/sonos', change ? { method: 'POST', body: JSON.stringify(change) } : null, 15000); }
  function askSonos(change) {
    var bases = sonosBases(), from = store.get('nightFrom', 0), got = null, by = '';
    if (sonosAt && bases.indexOf(sonosAt) > 0) bases = [sonosAt].concat(bases.filter(function (b) { return b !== sonosAt; }));
    return (function next(i) {
      if (i >= bases.length) return Promise.resolve();
      return sonosAsk(bases[i], change).then(function (j) { if (!j.found) return next(i + 1); got = j; by = bases[i]; }, function () { return next(i + 1); });
    })(0).then(function () {
      tvTab(function () { sonos = got; sonosAt = by; });
      if (sonos) sonosBases().forEach(function (b) { if (b !== sonosAt || sonos.auto !== from) sonosAsk(b, { auto: from }).catch(noop); });
    });
  }
  function nightText() { var h = store.get('nightFrom', 0); return h ? 'From ' + (h === 24 ? '0:00' : h + ':00') : 'Never'; }
  function stepNight(d) {
    var i = NIGHTS.indexOf(store.get('nightFrom', 0)), h = d ? NIGHTS[Math.max(0, Math.min(NIGHTS.length - 1, i + d))] : 0;
    setNight(h); renderPanel();
  }
  function setNight(h) {
    store.set('nightFrom', h);
    clearTimeout(nightTimer); nightTimer = setTimeout(function () { sonosBases().forEach(function (b) { sonosAsk(b, { auto: h }).catch(noop); }); if (sonos) sonos.auto = h; nightAsked = 0; if (macUp && tcBase()) whoseNight(); }, 1200);      // not for every step on the way
  }
  var nightTimer = null;
  function sonosRows() {
    if (!sonos || TV.outputName() === TV.outputName('tv_speaker')) return [];
    return [{ head: sonos.name + (sonos.room ? ', ' + sonos.room : ''), kind: 'delay', title: 'Night Sound', sub: 'Loud scenes softer, quiet ones clearer', value: sonos.night ? 'On' : 'Off', eq: 'night' },
      { kind: 'delay', title: 'Speech Enhancement', sub: 'Brings voices forward', value: sonos.speech ? 'On' : 'Off', eq: 'speech' },
      { kind: 'delay', title: 'Night Sound by itself', sub: 'Every evening until 7:00 · OK for never', value: '◀  ' + nightText() + '  ▶', adjust: stepNight }];
  }
  /* The same three away from a film, in the settings. at: which one has the cursor. */
  function openSonos(at) {
    if (!sonos) return;
    var name = sonos.name + (sonos.room ? ', ' + sonos.room : ''), again = function (i) { closeQuestion(); openSonos(i); };
    var flip = function (i, key, title, sub) {
      return { title: title + ': ' + (sonos[key] ? 'On' : 'Off'), sub: sub, go: function () {
        var c = {}; c[key] = sonos[key] ? 0 : 1; sonos[key] = !sonos[key]; again(i);
        askSonos(c).then(function () { if (!sonos) toast('The Sonos doesn’t answer.', 5000); if (asking && $('#ask-t').textContent === name) { if (sonos) again([].indexOf.call($('#ask-b').children, document.activeElement)); else closeQuestion(); } });
      } };
    };
    question(name, 'Changes are heard at once. While something is playing, the same switches are in the menu under ▲, in the Audio tab.', [
      flip(0, 'night', 'Night Sound', 'Loud scenes softer, quiet ones clearer'), flip(1, 'speech', 'Speech Enhancement', 'Brings voices forward'),
      { title: 'Night Sound by itself: ' + nightText(), sub: 'Every evening until 7:00 · OK for the next hour', go: function () { setNight(NIGHTS[(NIGHTS.indexOf(store.get('nightFrom', 0)) + 1) % NIGHTS.length]); again(2); } },
      { title: 'Done', go: function () { closeQuestion(); } }]);
    focusEl($('#ask-b').children[at > 0 ? at : 0], true);
  }
  $('#btn-sonos').onclick = function () { openSonos(0); };
  function tvRows() {
    var wish = picWish(), what = qItem && qItem.kind === 'tv' ? 'show' : 'film', rows = [];
    if (pic) {
      rows.push({ head: 'Picture in ' + TV.rangeName(pic.range) + ', for this ' + what, title: 'As set on the TV', sub: TV.pictureName(store.get('picBefore', {})[pic.range] || pic.mode), on: !wish[pic.range], mode: null });
      pic.list.forEach(function (m) { rows.push({ title: TV.pictureName(m), sub: '', on: wish[pic.range] === m, mode: m }); });
    } else rows.push({ title: 'Asking the TV…', dim: true, kind: 'msg' });
    rows.push({ head: 'Sound and screen', kind: 'delay', title: 'Sound output', sub: 'OK to switch', value: TV.outputName(), out: true });
    rows.push({ kind: 'action', title: 'Turn the screen off', sub: 'The sound goes on. Any key brings the picture back.', dark: true });
    return rows;
  }
  function applyTv(r) {
    var sorry = function (e) { toast('The TV didn’t do that (' + (e && e.message || e) + ').', 5000); };
    if (!r) return;
    if (r.dark) { closePanel(); osd(false); TV.screenOff().catch(sorry); return; }
    if (r.out) { switchOutput().catch(sorry); return; }
    if (r.adjust) { r.adjust(0); return; }
    if (r.eq) {
      var c = {}; c[r.eq] = sonos[r.eq] ? 0 : 1; sonos[r.eq] = !sonos[r.eq]; renderPanel();
      askSonos(c).then(function () { if (!sonos) toast('The Sonos doesn’t answer.', 5000); });
      return;
    }
    if (r.mode === undefined || !pic || !qItem) return;
    var all = store.get('picture', {}), mine = all[qItem.id] || {};
    if (r.mode) mine[pic.range] = r.mode; else delete mine[pic.range];
    if (Object.keys(mine).length) all[qItem.id] = mine; else delete all[qItem.id];
    store.set('picture', all); renderPanel();
    setPic(r.mode).then(function () { if (panel.open) renderPanel(); }, sorry);
  }
  /* Between the TV's own speakers and whatever else was in use last. */
  function switchOutput() {
    return TV.output().then(function (now) {
      if (now && now !== 'tv_speaker') store.set('soundOut', now);
      return TV.setOutput(now === 'tv_speaker' ? store.get('soundOut', 'external_arc') : 'tv_speaker');
    }).then(function () {
      if (panel.open) renderPanel();
      var list = (curInfo && curInfo.audio) || [], a = currentAudio(), was = a && canPlayA(a.codec);
      if (a && loaded && HD_AUDIO.test(a.codec)) checkTvAudio(list, function () {                    // DTS or TrueHD: somebody else may have to convert it now
        if (loaded && canPlayA(a.codec) !== was) { var at = lastPos; saveNow(); unload(); openFile(at); }
      });
    });
  }

  /* ---------- sleep timer ---------- */
  var SLEEPS = [0, 'end', 15, 30, 45, 60, 90, 120], sleep = null, night = false;      // sleep: {v: one of these, at: when the TV goes off, 0 = at the end of this one}; night: the last minute is running
  function setSleep(v) { sleep = v ? { v: v, at: v === 'end' ? 0 : Date.now() + v * 6e4 } : null; night = false; $('#night').classList.add('hidden'); }
  function sleepText() { return !sleep ? 'Never' : !sleep.at ? 'After this ' + (qItem && qItem.kind === 'tv' ? 'episode' : 'film') : Math.max(1, Math.ceil((sleep.at - Date.now()) / 6e4)) + ' min'; }
  function stepSleep(d) {                                      // d: a step up or down, 0 for never
    var i = SLEEPS.indexOf(sleep ? sleep.v : 0);
    setSleep(d ? SLEEPS[Math.max(0, Math.min(SLEEPS.length - 1, i + d))] : 0); renderPanel();
  }
  function stayOn() { setSleep(0); toast('The TV stays on.', 3000); }
  function lastMinute() {
    if (!sleep || !sleep.at) return;
    var left = Math.ceil((sleep.at - Date.now()) / 1000);
    if (left > 60) return;
    if (left < -20 || document.hidden) { setSleep(0); return; }                                // the TV was off in the meantime, or shows something else
    if (left > 0) { night = true; $('#night b').textContent = 'The TV turns off in ' + left + (left > 1 ? ' seconds' : ' second'); $('#night').classList.remove('hidden'); return; }
    setSleep(0); if (current === 'player') back();                                             // remembers the place
    setTimeout(function () { TV.powerOff().catch(function (e) { toast('The TV didn’t turn off (' + (e && e.message || e) + ').', 8000); }); }, 3000);      // time to tell the Mac, too
  }
  setInterval(lastMinute, 1000);
  ['click', 'wheel'].forEach(function (ev) { document.addEventListener(ev, function (e) { if (night) { e.preventDefault(); e.stopPropagation(); stayOn(); } }, { capture: true, passive: false }); });

  /* ---------- compact info card ---------- */
  var infoOn = store.get('infoOn', false), infoTimer = null;
  function toggleInfo() { infoOn = !infoOn; store.set('infoOn', infoOn); renderInfo(); }
  var liveSample = null;
  var PRIM = { bt2020: 'BT.2020', bt709: 'BT.709', smpte432: 'Display P3', smpte431: 'DCI-P3', bt470bg: 'BT.601' };
  var TRANS = { smpte2084: 'PQ', 'arib-std-b67': 'HLG', bt709: 'BT.709', 'iec61966-2-1': 'sRGB' };
  var DVCOMPAT = { 0: 'no fallback', 1: 'HDR10 compatible', 2: 'SDR compatible', 4: 'HLG compatible', 6: 'HDR10 compatible' };
  function ir(k, v) { return v == null || v === '' ? '' : '<div class="ic-r"><span>' + esc(k) + '</span><b>' + esc(v) + '</b></div>'; }
  function renderInfo() {
    var el = $('#info');
    clearInterval(infoTimer);
    if (!infoOn || panel.open || current !== 'player') { el.classList.add('hidden'); liveSample = null; return; }
    var v = curInfo && curInfo.video, a = currentAudio(), c = curInfo && curInfo.container, dec = (video.videoWidth || '?') + '×' + (video.videoHeight || '?');
    var L = '<div class="ic-h">Video</div>', R = '<div class="ic-h">Audio</div>';
    if (v) {
      L += ir('Codec', vcodecLabel(v) + ' · ' + v.bits + '-bit · ' + (v.chroma || '4:2:0'));
      L += ir('Size', v.width + '×' + v.height + (v.fps ? ' · ' + v.fps + ' fps' : ''));
      L += ir('Bitrate', v.bitrate ? br(v.bitrate) + (v.bitrate_est ? ' (est.)' : '') : '');
      var chips = '';
      if (v.dv_profile) chips += '<span class="badge dv">DOLBY VISION</span>';
      if (v.hdr !== 'SDR') chips += '<span class="badge hdr">' + v.hdr + '</span>'; else if (!v.dv_profile) chips += '<span class="badge">SDR</span>';
      L += '<div class="ic-c">' + chips + '</div>';
      var prim = PRIM[v.primaries] || v.primaries, tr = TRANS[v.transfer] || v.transfer;
      L += ir('Colour', [prim, tr].filter(Boolean).join(' · '));
      if (v.peak_nits || v.max_cll) L += ir('Brightness', [v.peak_nits ? 'peak ' + v.peak_nits + ' nits' : '', v.max_cll ? 'MaxCLL ' + v.max_cll : '', v.max_fall ? 'FALL ' + v.max_fall : ''].filter(Boolean).join(' · '));
      if (v.dv_profile) {
        var di = v.dv_info || {};
        L += ir('Dolby Vision', 'Profile ' + v.dv_profile + (di.level ? ' · level ' + di.level : '') + (di.compat != null ? ' · ' + (DVCOMPAT[di.compat] || '') : ''));
        if (v.dv_profile === 7) {
          var en = TV.known(), p7 = en && en.there != null ? en.p7 : null;
          L += p7 ? '<div class="ic-b">Played as Dolby Vision, thanks to DTS Enabler</div>'
            : '<div class="ic-w">' + (p7 == null ? 'Profile 7 may fall back to HDR10 on this TV' : 'Shown as HDR10: profile 7 needs DTS Enabler switched on') + '</div>';
        }
      }
    } else { L += ir('Decoding', dec); L += '<div class="ic-b">Start the helper for codec details</div>'; }
    if (video.facts) L += ir('Decoder', video.facts.video);                                   // Google TV
    if (a) {
      R += ir('Codec', acodecName(a));
      R += ir('Channels', chanLabel(a.channels));
      R += ir('Format', [a.rate ? (a.rate / 1000) + ' kHz' : '', a.bits ? a.bits + '-bit' : ''].filter(Boolean).join(' · '));
      R += ir('Bitrate', a.bitrate ? br(a.bitrate) : '');
      R += ir('Track', trackName(a));
      R += ir('Output', TV.outputName());
      if (transcoding && tcMode === 'eac3') R += '<div class="ic-b ic-conv">→ Dolby Digital Plus ' + chanLabel(Math.min(a.channels, 6)) + ' · ' + (a.channels > 2 ? '1 Mbps' : '384 kbps') + '</div>';
      if (video.facts) R += ir('Decoder', video.facts.audio) + ir('Goes out as', video.facts.out);
      if (curInfo && curInfo.audio) R += ir('Tracks', curInfo.audio.length + ' audio · ' + (curInfo.subs || []).length + ' subtitle' + ((curInfo.subs || []).length === 1 ? '' : 's'));
    }
    R += '<div class="ic-h">Source</div>';
    R += ir('Playback', !transcoding ? 'Direct play' + (through ? ' · read ahead' : '') : (tcMode === 'eac3' ? 'Via helper · audio converted' : 'Via helper'));
    if (c) {
      R += ir('Container', /matroska/.test(c.name) ? 'Matroska (MKV)' : /mp4|mov/.test(c.name) ? 'MP4' : c.name);
      R += ir('File', (c.size >= 1073741824 ? (c.size / 1073741824).toFixed(1) + ' GB' : Math.round(c.size / 1048576) + ' MB') + (c.bitrate ? ' · ' + br(c.bitrate) : ''));
    }
    if (curInfo && curInfo.duration) R += ir('Length', fmt(curInfo.duration));
    // live numbers
    var q = video.getVideoPlaybackQuality ? video.getVideoPlaybackQuality() : null;
    var buf = video.buffered && video.buffered.length ? video.buffered.end(video.buffered.length - 1) - video.currentTime : 0;
    if (through) json(TV.HELPER + '/ahead/state', null, 2000).then(function (j) { held = j.size ? j.held / j.size * dur() : 0; }).catch(noop);
    var bytes = (video.webkitVideoDecodedByteCount || 0) + (video.webkitAudioDecodedByteCount || 0), liveBr = '', now = Date.now();
    if (bytes && liveSample && now > liveSample.t && bytes >= liveSample.b) liveBr = br((bytes - liveSample.b) * 8 / ((now - liveSample.t) / 1000));
    liveSample = bytes ? { t: now, b: bytes } : null;
    var live = '<span>Decoding <b>' + dec + '</b></span>' + (liveBr ? '<span>Now <b>' + liveBr + '</b></span>' : '') +
      (q && q.totalVideoFrames ? '<span>Frames <b>' + q.totalVideoFrames + '</b> · dropped <b>' + q.droppedVideoFrames + '</b>' + (q.corruptedVideoFrames ? ' · bad <b>' + q.corruptedVideoFrames + '</b>' : '') + '</span>' : '') +
      '<span>Buffer <b>' + Math.max(0, Math.round(buf)) + ' s' + (through && held >= 1 ? ' + ' + Math.round(held) + ' s' : '') + '</b></span>' + (video.playbackRate && video.playbackRate !== 1 ? '<span>Speed <b>' + video.playbackRate + '×</b></span>' : '');
    el.innerHTML = '<div class="ic-cols"><div>' + L + '</div><div>' + R + '</div></div><div class="ic-live">' + live + '</div>';
    el.classList.remove('hidden');
    infoTimer = setInterval(renderInfo, 1000);
  }

  function togglePlay() { if (video.paused) { var p = video.play(); if (p && p.catch) p.catch(noop); } else video.pause(); }
  function playerKey(e) {
    var k = e.keyCode, isBack = k === KEY.BACK || k === KEY.ESC || k === KEY.BKSP;
    e.preventDefault();
    if (msgOpen) { if (isBack || k === KEY.STOP) back(); else if (k === KEY.OK || k === KEY.PLAY) answer(); return; }
    if (panel.open) {
      showOsd(60000);
      if (isBack || k === KEY.STOP || k === KEY.INFO) {
        if (panel.view !== 'list') toList(); else closePanel();
      }
      else if (k === KEY.UP) movePanel(-1);
      else if (k === KEY.DOWN) movePanel(1);
      else if (k === KEY.LEFT || k === KEY.RIGHT) {
        var dir = k === KEY.LEFT ? -1 : 1, tabs = panelTabs(), subs = panel.tab === 'Subtitles', r = panelRows()[panel.sel[panel.tab]];
        if (subs && panel.view === 'search' && panel.sel.Subtitles === 0) {
          srch.lang = SEARCH_LANGS[(SEARCH_LANGS.indexOf(srch.lang) + dir + SEARCH_LANGS.length) % SEARCH_LANGS.length]; runSearch();
        } else if (panel.view === 'person') toList();
        else if (r && r.adjust) r.adjust(dir);
        else if (panel.view !== 'search') { panel.tab = tabs[(tabs.indexOf(panel.tab) + dir + tabs.length) % tabs.length]; renderPanel(); }
      }
      else if (k === KEY.OK) applyPanel();
      else if (k === KEY.PLAY) video.play().catch(noop); else if (k === KEY.PAUSE) video.pause();
      return;
    }
    if (isBack || k === KEY.STOP) {
      if (k !== KEY.STOP && loaded) {                                // Back: hide the controls, the skip offer and the stats first, leave the video on another press
        if (scrub.on) { endScrub(); return; }
        if (skipTarget || $('#osd').classList.contains('show')) {
          if (skipTarget) { if (undo) undo = null; else offer.at = -1e9; skipCheck(); }
          clearTimeout(osdTimer); osd(false); return;
        }
        if (infoOn && !$('#info').classList.contains('hidden')) { infoOn = false; store.set('infoOn', false); renderInfo(); return; }
      }
      back(); return;
    }
    showOsd(3500);
    if (k === KEY.OK) { if (scrub.on) commitScrub(); else if (skipTarget) doSkip(); else togglePlay(); }
    else if (k === KEY.PLAY) video.play().catch(noop);
    else if (k === KEY.PAUSE) video.pause();
    else if (k === KEY.UP) openPanel();
    else if (k === KEY.DOWN || k === KEY.INFO) toggleInfo();
    else if (k === KEY.LEFT || k === KEY.RW) scrubKey(-1, e.repeat);
    else if (k === KEY.RIGHT || k === KEY.FF) scrubKey(1, e.repeat);
    else if (k === KEY.CHUP) jumpChapter(1);
    else if (k === KEY.CHDOWN) jumpChapter(-1);
    else if (k === KEY.BLUE) whatSaid();
  }
  /* the same with the pointer */
  $('#s-player').addEventListener('click', function (e) {
    var at = function (sel) { return e.target.closest(sel); }, row = at('.prow'), tab = at('.ptabs span'), bar = $('.bar').getBoundingClientRect();
    if (msgOpen) { if (at('#msg-close')) back(); else if (at('#msg')) answer(); }
    else if (at('#skip')) doSkip();
    else if (tab) { panel.tab = tab.textContent; panel.view = 'list'; renderPanel(); }
    else if (row) {
      var r = panelRows()[panel.sel[panel.tab] = +row.getAttribute('data-i')], v = at('.prow em'), b = v && v.getBoundingClientRect();
      if (v && r && r.adjust) r.adjust(e.clientX < b.left + b.width / 2 ? -1 : 1); else applyPanel();
    }
    else if (at('#panel')) return;
    else if (at('.barwrap')) { if (dur()) { endScrub(); commitSeek((e.clientX - bar.left) / bar.width * dur()); showOsd(3500); } }
    else if (panel.open) closePanel();
    else if (loaded) { togglePlay(); showOsd(3500); }
  });
  $('#panel').addEventListener('mousemove', function (e) {
    var r = e.target.closest('.prow'); if (!r || r.classList.contains('sel')) return;
    $$('.prow.sel', this).forEach(function (x) { x.classList.remove('sel'); }); r.classList.add('sel'); showDemo(panelRows()[panel.sel[panel.tab] = +r.getAttribute('data-i')]);
  });

  /* ---------- settings & scanning ---------- */
  var DEFAULT_TMDB = window.LANTERN_KEY || '';               // js/key.js, not part of the published source
  function getCfg() {
    var c = store.get('cfg', { url: '', user: '', pass: '', tmdb: '', folders: '', tc: '' });
    if (!c.tmdb) c.tmdb = DEFAULT_TMDB;
    return c;
  }
  function loadCfg() { var c = getCfg(); WebDAV.configure(c); Meta.setKey(c.tmdb); return c; }
  function openSettings() {
    var c = getCfg(); remTyped = false;
    $('#in-url').value = c.url; $('#in-user').value = c.user; $('#in-pass').value = c.pass;
    $('#in-folders').value = c.folders || ''; $('#in-tc').value = c.tc || ''; $('#in-profile').value = c.profile || '';
    $('#l-tmdb').classList.toggle('hidden', !!DEFAULT_TMDB); $('#in-tmdb').value = c.tmdb || '';
    dtsLabel(); $('#ver-tv').textContent = TV.enablerText(TV.known());
    TV.enabler().then(function (s) { $('#ver-tv').textContent = TV.enablerText(s); });
    TV.helperText().then(function (x) { $('#ver-help').textContent = x; });
    TV.helper().then(function () {                            // it can open a page for a phone; at the very first start that is what to begin with
      $('#btn-phone').classList.remove('hidden'); $('#btn-remote').classList.toggle('hidden', !getCfg().url); if (current === 'settings' && !getCfg().url && !asking && !editing() && document.activeElement === $('#in-url') && !$('#in-url').value) focusEl($('#btn-phone'), true);
    }, function () { $('#btn-phone').classList.add('hidden'); $('#btn-remote').classList.add('hidden'); });
    var sb = $('#btn-sonos'); sb.classList.toggle('hidden', !sonos);
    if (sonosBases().length) askSonos().then(function () { if (sonos || document.activeElement !== sb) sb.classList.toggle('hidden', !sonos); });
    $('.s-head h2').textContent = c.url ? 'Settings' : 'Connect your library'; $('#btn-guide').classList.toggle('hidden', !c.url);
    var ls = store.get('lastScan', 0);
    setStatus(ls ? 'Last scan: ' + new Date(ls).toLocaleString() + ' · ' + lib.items.length + ' titles' : '', '');
    setBackdrop('');
    show('settings', $('#in-url'));
  }
  /* ---------- what Lantern can do ----------
     Everything it has, and where: too much of it was only found by chance. Only what works on this TV. OK goes there, or says how to get there. */
  var guide = [];
  function guideRows() {                                       // [name, what it does, where, a function that goes there or a sentence that says how, false: not here]
    var tv = TV.can('picture'), mac = tcBase(), on = function (id) { return !$(id).classList.contains('hidden'); };
    var up = function (tab) { return 'While something is playing: press ▲' + (tab === 'Audio' ? '.' : ', then ▶ until “' + tab + '” is lit.'); }, page = function (b) { return 'Open a film or show. The button is called “' + b + '”.'; };
    var home = function (f) { return function () { for (var i = 0; i < 6 && current !== 'home'; i++) back(); var b = $('.tab[data-filter="' + f + '"]'); focusEl(b, true); b.click(); }; };
    var setting = function (id, go) { return function () { back(); focusEl($(id), true); go(); }; };
    return [
      ['On the home screen'],
      ['Coming Up', 'Says when a new episode or a film is out, also of shows you no longer have', '', openFollow],
      ['Follow something new', 'Any show or film, also one you never had', '', function () { openFollow(); $('#f-add').click(); }, Meta.enabled()],
      ['Calendar on your phone', 'The dates of everything you follow', '', function () { openFollow(); $('#f-cal').click(); }, on('#f-cal')],
      ['Search', 'Everything in your library', '', home('search')],
      ['Sort and filter', 'The line above the posters in Movies and in TV Shows', '', home(lib.items.some(function (it) { return it.kind === 'movie'; }) ? 'movie' : 'tv')],
      ['Clean up', 'Lists what you have watched, the biggest first, and deletes what you tick', '', openClean],
      ['On the page of a film or show'],
      ['Trailer', 'Plays in the TV’s YouTube app', 'Trailer', page('Trailer'), Meta.enabled()],
      ['Cast', 'OK on somebody says what else you know them from', 'Cast', 'Open a film: they are further down on its page. For a show, “Cast” is at the top right.', Meta.enabled()],
      ['Shuffle', 'Episodes in any order; your place in the show stays where it is', 'Shuffle', page('Shuffle').replace('a film or show', 'a show')],
      ['Wrong title?', 'Puts right what was taken for another film or show', 'Wrong title?', page('Wrong title?'), Meta.enabled()],
      ['Watched, or not', 'Ticks an episode or film, or takes the tick away', 'Yellow button', 'Open a film or show, go to the episode, and press the yellow button.'],
      ['Delete', 'An episode or a film, from the server. It asks first', 'Red button', 'Open a film or show, go to the episode, and press the red button.'],
      ['While something is playing'],
      ['What did they say?', 'Goes back ten seconds and shows subtitles for just that bit', 'Blue button', 'While something is playing: press the blue button.', tvUp || !!mac],
      ['Who is that?', 'The actors in the scene, with name and role', 'Pause', 'While something is playing: pause, and wait a moment.', !!able('names')],
      ['Skip intro', 'OK when the button appears; “Skip intros by itself” does it without asking', '▲ More', up('More')],
      ['Seek with pictures', 'Ten seconds with every press, faster when held', '◀ ▶', 'While something is playing: press ◀ or ▶. It jumps after a short pause, or with OK.'],
      ['Chapters', 'CH▲ and CH▼ go to the next and to the previous one', '▲ Chapters', up('Chapters') + ' It is there if the file has chapters.'],
      ['Language of the sound', 'Another one in the middle of the film', '▲ Audio', up('Audio')],
      ['Sonos', 'Night Sound, Speech Enhancement, and Night Sound every evening. While something is playing: ▲ Audio', '', setting('#btn-sonos', function () { openSonos(0); }), !!sonos && on('#btn-sonos')],
      ['Subtitles', 'From the file or from the internet; how big, how bright, and when', '▲ Subtitles', up('Subtitles')],
      ['Foreign lines', 'Translated even while subtitles are off, if the file has that', '▲ Subtitles', up('Subtitles')],
      ['Picture mode', 'For this film or show only; afterwards the TV is as it was', '▲ TV', up('TV'), tv],
      ['Sound output, screen off', 'TV speakers or soundbar; no picture, for music', '▲ TV', up('TV'), tv],
      ['Turn the TV off', 'After this episode, or after a set time', '▲ More', up('More'), tv || !!TV.google],
      ['What kind of file is it?', 'Codecs, HDR or Dolby Vision, bit rates', '▼', 'While something is playing: press ▼.'],
      ['With a phone or computer'],
      ['Your phone as a remote', 'Search, start, pause, and type into any field here with the phone’s keyboard', '', setting('#btn-remote', openRemote), on('#btn-remote')],
      ['Status page', 'What the Mac is doing, its storage, and “Go back…” for the watch history', '', function () {
        question('Status page', 'Point your phone’s camera at the code, or open this address on a computer at home:\n' + mac + '/status', [{ title: 'Done', go: function () { closeQuestion(); } }], QR.svg(mac + '/status')); }, !!mac]
    ].filter(function (r) { return r[4] !== false; });
  }
  function openGuide() {
    guide = guideRows();
    $('#g-list').innerHTML = guide.map(function (r, i) {
      return r.length < 2 ? '<h3>' + esc(r[0]) + '</h3>' : '<div class="f crow" tabindex="-1" data-i="' + i + '" data-fid="g' + i + '"><p><b>' + esc(r[0]) + '</b><small>' + esc(r[1]) + '</small></p><em class="wide' + (typeof r[3] === 'function' ? ' go">Open' : '">' + esc(r[2])) + '</em></div>';
    }).join('');
    $('#g-list').scrollTop = 0; show('guide', $('#g-list .crow'));
  }
  $('#btn-guide').onclick = openGuide;
  $('#g-list').onclick = function (e) { var r = e.target.closest('.crow'), x = r && guide[+r.getAttribute('data-i')]; if (!x) return; if (typeof x[3] === 'function') x[3](); else toast(x[3], 6000); };
  function setStatus(msg, cls) { var s = $('#set-status'); s.textContent = msg; s.className = 'status ' + (cls || ''); }

  var scanNew = '';                                           // what the last look at the server found, in words
  var scanNo = 0, scanning = false, libSig = '', scanProblem = '', scanNote = '', netTrouble = false, scanAt = 0, scanOkAt = 0;
  function whyNot(p) {
    var s = p.error.status;
    return s === 401 || s === 403 ? 'The server refused the login. Check the username and password.'
      : s === 404 ? (p.name ? 'The folder “' + p.name + '” was not found on the server.' : 'That address was not found on the server.')
      : s ? 'The server is having problems (HTTP ' + s + ').' : 'Could not reach the server. Check the address and the network.';
  }
  /* how: 'save' (new settings: ends on the home screen), 'ask' (the Rescan button), 'quiet' (by itself, in the background). -> did it work? */
  function scan(how) {
    var c = loadCfg(), me = ++scanNo, quiet = how === 'quiet', say = function (t, cls) { if (!quiet) setStatus(t, cls); };
    if (!c.url) { if (current !== 'settings') openSettings(); return Promise.resolve(false); }
    scanning = true; scanProblem = scanNote = ''; scanAt = Date.now();
    say('Connecting…');
    if (!lib.items.length && current === 'home') redrawHome();
    return WebDAV.scan(function (n) {
      if (me !== scanNo) return;
      say('Scanning… ' + n + ' video files found'); var s = $('#scan-n'); if (s) s.textContent = n + ' video files found so far';
    }).then(function (r) {
      if (me !== scanNo) return false;                        // a newer one took over
      scanning = false;
      var tops = r.problems.filter(function (p) { return p.top; }), worst = tops.filter(function (p) { return p.error.status !== 404; })[0] || tops[0];
      netTrouble = !!worst && worst.error.status !== 404 && worst.error.status !== 401 && worst.error.status !== 403;
      if (worst && (tops.length >= r.roots || worst.error.status === 401)) {
        scanProblem = whyNot(worst); say(scanProblem, 'err');
        if (!lib.items.length && current === 'home') redrawHome();
        return false;
      }
      scanOkAt = Date.now();
      scanNote = tops.map(function (p) { return ' ' + whyNot(p); }).join('');
      takeOver(r, how); if (!lib.items.length && current === 'home') redrawHome();      // still empty: it said "Reading your library" until now
      say('Found ' + r.files.length + ' files in ' + lib.items.length + ' titles.' + scanNote, 'ok');
      if (how === 'save' && scanNote) toast(scanNote.trim(), 7000);
      return true;
    }).catch(function (e) { scanning = false; scanProblem = 'Reading the library went wrong (' + (e && e.message || e) + ').'; say(scanProblem, 'err'); return false; }).then(function (ok) { if (me === scanNo) { noticed('library', !ok && !!scanProblem && !netTrouble); drawNote(); } return ok; });
  }
  function takeOver(r, how) {
    var old = store.get('files', []), oldSubs = store.get('subs', {}), files = r.files, now = {}, limit = Date.now() - 90 * 864e5;
    files.forEach(function (f) { now[f.url] = 1; });
    var subs = Names.matchSubs(files, r.subs);
    r.problems.forEach(function (p) {                          // a folder that didn't answer isn't an empty folder: keep what was in it last time
      if (p.error.status === 404) return;
      var dir = WebDAV.plain(p.url) + '/';
      old.forEach(function (f) {
        if (now[f.url] || WebDAV.plain(f.url).indexOf(dir) !== 0) return;
        now[f.url] = 1; files.push(Object.assign({}, f, { root: p.root })); if (oldSubs[f.url]) subs[f.url] = oldSubs[f.url];
      });
    });
    var sig = Names.signature(files), changed = sig !== libSig || how === 'save';
    libSig = sig; store.set('files', files); store.set('subs', subs); store.set('lastScan', Date.now());
    if (changed) {
      var first = !lib.items.length, before = lib.items;
      keepShows(); lib.items = buildLibrary(files, old); keepPast(before, lib.items); libRev++; publish(3000);
      scanNew = first || how === 'save' ? '' : newSince(before);
      if (scanNew && how === 'quiet') toast('New in your library: ' + scanNew, 7000);
      Object.keys(HIST).forEach(function (h) {                 // forget about files that have been gone for three months (the helper still remembers)
        Object.keys(HIST[h]).forEach(function (u) { var v = HIST[h][u]; if (!now[u] && (v.at || v) < limit) delete HIST[h][u]; });
        store.set(h, HIST[h]);
      });
      if (how === 'save') { stack = []; filter = 'all'; current = 'home'; applyScreen(); renderHome(); focusEl($('#s-home .card') || $('#s-home .tab.active'), true); }
      else if (current === 'home') { redrawHome(); if (first && !editing()) focusEl($('#s-home .card'), true); }
      else if (current === 'detail') { var it = findItem(detailId); if (it) renderDetail(it, focusedFid()); else back(); }
      else if (current === 'clean' && !asking) drawClean();
      else if (current === 'follow' && !asking) drawFollow();
    } else scanNew = '';
    openWanted();
    if (wanted) { wanted = ''; toast('That title is no longer in your library.', 5000); }
    fetchMetadata(); scheduleSync(1500);
  }
  /* By itself: at the start, when Lantern comes back into view, and every quarter of an hour. The network may not be there yet right after the TV was switched on. */
  function autoScan(n) {
    if (scanning || !getCfg().url) return;
    var t0 = Date.now();
    scan('quiet').then(function (ok) {
      if (ok || !netTrouble) return;
      if (n >= 4) { if (current === 'home') toast(scanProblem, 7000); return; }
      setTimeout(function () { if (scanOkAt < t0 && current !== 'player') autoScan(n + 1); }, [3, 8, 20, 60][n] * 1000);
    });
  }
  function readForm() {
    var c = { url: $('#in-url').value.trim(), user: $('#in-user').value, pass: $('#in-pass').value, tmdb: DEFAULT_TMDB ? getCfg().tmdb : $('#in-tmdb').value.trim(), folders: $('#in-folders').value.trim(), tc: $('#in-tc').value.trim(), profile: $('#in-profile').value.trim().replace(/[^A-Za-z0-9._-]/g, '') };
    if (c.url && !/^https?:\/\//i.test(c.url)) c.url = (/^(\d+\.\d+\.\d+\.\d+|localhost|[^.\/]+|[^\/]+\.local)([:\/]|$)/i.test(c.url) ? 'http://' : 'https://') + c.url;      // at home plain http, elsewhere https
    if (c.tc && !/^https?:\/\//i.test(c.tc)) c.tc = 'http://' + c.tc;
    c.tc = c.tc.replace(/\/+$/, '').replace(/^(http:\/\/[^:\/]+)$/i, '$1:8765');                 // the helper's usual port
    $('#in-url').value = c.url; $('#in-tc').value = c.tc;
    return c;
  }
  function save() {                                            // -> { ok, text: what came of it }
    var before = store.get('cfg', null);                       // keep the last working settings until the new ones prove themselves
    store.set('cfg', readForm()); onlineOn = null;
    return scan('save').then(function (ok) {
      var said = $('#set-status').textContent, bad = 'TMDB doesn’t accept this key. It has to be the short one, “API Key”. Without it there are no posters and descriptions.';
      if (ok) return (Meta.enabled() ? Meta.works() : Promise.resolve(true)).then(function (yes) { if (!yes) toast(bad, 9000); return { ok: true, text: said + (yes ? '' : ' ' + bad) }; });
      if (scanProblem) { if (before) store.set('cfg', before); else try { localStorage.removeItem('lantern.cfg'); } catch (e) {} loadCfg(); }
      return { ok: false, text: scanProblem };
    });
  }
  function hostOf(u) { return (/^(?:https?:\/\/)?(?:[^\/@]*@)?([^\/]+)/i.exec((u || '').trim()) || ['', ''])[1].toLowerCase(); }
  $('#btn-save').onclick = function () {
    var was = getCfg(), pass = $('#in-pass'), tc = $('#in-tc').value;
    if (remTyped && was.pass && pass.value === was.pass && (hostOf($('#in-url').value) !== hostOf(was.url) || (tc.trim() && hostOf(readForm().tc) !== hostOf(was.tc)))) {      // whoever has the remote can't have the password sent somewhere else
      pass.value = ''; setStatus('An address was changed on the phone. Enter the password again, then save.', 'err'); focusEl(pass); return;
    }
    save();
  };

  /* ---------- typing with a phone instead of the remote ---------- */
  var phoning = null;                                          // while the TV's helper has a page open for it: { q: the question on the screen that shows its address }
  function setup(what, more) { return json(TV.HELPER + '/setup', { method: 'POST', body: JSON.stringify(Object.assign({ do: what }, more)) }, 8000); }
  function openPhone() {
    var me = phoning = {}, val = function (id) { return $(id).value; };
    TV.helper().then(function () {
      return setup('open', { form: { url: val('#in-url'), user: val('#in-user'), folders: val('#in-folders'), profile: val('#in-profile'), tc: val('#in-tc'), pass: !!val('#in-pass'), tmdb: DEFAULT_TMDB ? null : !!val('#in-tmdb'), subdl: false } });
    }).then(function (j) {
      if (me !== phoning || current !== 'settings' || asking) return;
      if (!j.ok) { setStatus('The TV can’t open a page for the phone (' + j.error + ').', 'err'); return; }
      var at = j.ip + ':' + j.port;
      question('Fill this in with a phone', 'Point its camera at the code, or open ' + at + ' in its browser and type ' + j.code + '.\n\nPhone and TV have to be in the same network at home.', [{ title: 'Close', go: function () { closeQuestion(); } }], QR.svg('http://' + at + '/' + j.code));
      me.q = asking; watchPhone(me);
    }).catch(function () { setStatus('The TV’s helper doesn’t answer. Try again in a moment.', 'err'); });
  }
  function watchPhone(me) {
    if (me !== phoning) return;
    if (asking !== me.q) { phoning = null; setup('close').catch(noop); return; }               // the question was closed
    setup('look').then(function (j) {
      if (me !== phoning) return;
      if (j.sent && asking === me.q) { takeForm(me, j.sent); return; }
      if (!j.open) { phoning = null; if (asking === me.q) $('#ask-x').textContent = j.wrong > 9 ? 'Closed, because a wrong code was typed ten times.' : 'The page for the phone has closed. Open it again if you need it.'; return; }
      if (j.seen && !me.seen) { me.seen = true; $('#ask-x').textContent = 'The phone has the page open. Fill it in there and send it.'; }
      setTimeout(watchPhone, 1200, me);
    }, function () { setTimeout(watchPhone, 2500, me); });
  }
  function takeForm(me, f) {
    var host = hostOf, was = host($('#in-url').value), say = function (t) { if (asking === me.q) $('#ask-x').textContent = t; };
    if (f.pass || !f.user || host(f.url) !== was) $('#in-pass').value = f.pass;                 // left empty: unchanged, but never sent to another server
    $('#in-url').value = f.url.trim(); $('#in-user').value = f.user; $('#in-folders').value = f.folders; $('#in-profile').value = f.profile; $('#in-tc').value = f.tc; if (f.tmdb.trim()) $('#in-tmdb').value = f.tmdb.trim();
    me.seen = true; say('The phone has sent it. Trying…');
    (f.subdl.trim() ? json(TV.HELPER + '/online/key', { method: 'POST', body: JSON.stringify({ key: f.subdl.trim() }) }).then(function (r) { return r.ok ? '' : ' The SubDL key doesn’t look like one.'; }, noop) : Promise.resolve('')).then(function (more) {
      return save().then(function (r) {
        setup('say', { ok: r.ok, text: (r.ok ? 'It works. ' : '') + r.text + (more || '') }).catch(noop);
        if (!r.ok) { say(r.text + '\n\nCorrect it on the phone and send it again.'); setTimeout(watchPhone, 1200, me); return; }
        if (me === phoning) phoning = null;                      // the page closes by itself, once the phone has read that
        if (asking && asking === me.q) { asking = null; $('#ask').classList.add('hidden'); focusEl($('#s-home .card') || $('#s-home .tab.active'), true); }
      });
    });
  }
  $('#btn-phone').onclick = openPhone;

  /* ---------- the phone as a remote control ----------
     The TV's helper has a page for it, open only while Lantern is in front, behind a long key that is part of the code on the screen. What somebody taps on the phone comes
     here by way of the helper. The phone gets names, pictures and places in the film from here, never the address of a file or a login. */
  var rem = { no: 0, on: false, at: '', phones: false, said: '', pos: 0, when: 0, paused: true };       // at: the page's address; phones: is one looking?; the rest: what it was told last
  function remAsk(what, more, ms) { return json(TV.HELPER + '/remote', { method: 'POST', body: JSON.stringify(Object.assign({ do: what }, more)) }, ms || 8000); }
  function remGo() {                                           // open or closed, as it should be now
    var key = store.get('remote', ''), want = !!key && !document.hidden, me;
    if (want === rem.on) return;
    rem.on = want; rem.at = ''; rem.phones = false; me = ++rem.no;
    if (want) remOpen(me, key); else remAsk('off').catch(noop);
  }
  function remOpen(me, key) {
    TV.helper().then(function () { return remAsk('on', { key: key }); }).then(function (j) {
      if (me !== rem.no) return; if (!j.ok) throw new Error(j.error);
      rem.at = j.ip + ':' + j.port; rem.said = ''; remWait(me, key);
    }).catch(function () { setTimeout(function () { if (me === rem.no) remOpen(me, key); }, 20000); });
  }
  function remWait(me, key) {
    remAsk('wait', {}, 30000).then(function (j) {
      if (me !== rem.no) return;
      if (!j.ok) { remOpen(me, key); return; }                  // the helper has started anew
      rem.phones = j.phones; (j.todo || []).forEach(function (c) { try { remDo(c); } catch (e) {} });
      remWait(me, key);
    }, function () { setTimeout(function () { if (me === rem.no) remOpen(me, key); }, 3000); });
  }
  /* A text field is chosen on the TV: the phone can type into it. What is secret stays here, the phone only hears that there is something. */
  var remTyped = false;                                        // an address in the settings came from the phone
  function remField() {
    var a = document.activeElement, l, v, hide;
    if (!a || a.tagName !== 'INPUT' || !a.id || asking || current === 'player') return undefined;
    l = a.closest('label'); v = a.value; hide = a.type === 'password' || a.id === 'in-tmdb' || /:\/\/[^\/]*@/.test(v);
    return { id: a.id, label: l ? l.firstChild.textContent.trim() : a.placeholder.replace(/…$/, ''), hint: l ? a.placeholder : '', kind: a.type === 'password' ? 'pass' : a.type, secret: hide, has: hide && !!v, v: hide ? '' : v, find: a.id === 'q' || a.id === 'p-q' };
  }
  function remType(c) {
    var a = /^(q|p-q|in-[a-z]+)$/.test(c.f) && document.getElementById(c.f), all, n;
    if (!a || a.tagName !== 'INPUT' || !a.offsetParent || asking) return;
    if (typeof c.v === 'string' && a.value !== c.v) { a.value = c.v; if (a.id === 'in-url' || a.id === 'in-tc') remTyped = true; a.dispatchEvent(new Event('input', { bubbles: true })); }
    if (!c.done) return;
    a.readOnly = true; if (document.activeElement !== a) focusEl(a, true);
    if (searched(a)) return;
    all = $$('.screen:not(.hidden) input.f').filter(function (x) { return x.offsetParent; }); n = all[all.indexOf(a) + 1]; focusEl(n || $('#btn-save'));      // one field after the other, then Save
  }
  ['focusin', 'focusout'].forEach(function (x) { document.addEventListener(x, function (e) { if (e.target.tagName === 'INPUT') setTimeout(remTell, 60); }); });
  function remState() {
    if (current !== 'player' || !rem.lib) rem.lib = homeState();       // while something plays the place in it is saved every few seconds: no reason for the phone to get its list again and again
    var s = { lib: rem.no + ':' + rem.lib, title: '' }, it = current === 'player' && curFile && qItem, m = it ? Meta.get(it.id) || {} : {}, e = curEntry, nm, n, a;
    if (!it) { s.field = remField(); return s; }
    if (it.kind === 'tv') { nm = Meta.seasonNow(m.tmdb, e.season).filter(function (x) { return x.n === e.ep; })[0]; n = nextEntry(); }
    a = curInfo && curInfo.audio || [];
    return Object.assign(s, { title: dispTitle(it), sub: it.kind === 'tv' ? epNo(e, true) + (nm && nm.name ? ' · ' + nm.name : '') : String(m.year || it.year || ''), pic: artOf(m, true), dur: Math.round(dur()), pos: pos(),
      paused: video.paused, busy: !loaded, next: n ? epNo(n) : '', skip: skipTarget && !$('#skip').classList.contains('hidden') ? $('#skip').textContent.trim() : '',
      subs: subOpts.map(function (o) { return o.label; }), subOn: subIdx, auds: a.map(function (x) { return langName(x.lang) + ' · ' + acodecName(x) + ' ' + chanLabel(x.channels); }), audOn: Math.max(0, a.indexOf(currentAudio())) });
  }
  function remTell() {                                         // only what is new: the phone counts the seconds by itself
    if (!rem.at || !rem.phones) return;
    var s = remState(), p = s.pos || 0, was = rem.pos + (rem.paused ? 0 : (Date.now() - rem.when) / 1000), said;
    s.pos = 0; said = JSON.stringify(s); if (said === rem.said && Math.abs(p - was) < 1.5) return;
    rem.said = said; rem.pos = p; rem.when = Date.now(); rem.paused = !s.title || s.paused || s.busy; s.pos = Math.round(p * 10) / 10;
    remAsk('state', { state: s }).catch(function () { rem.said = ''; });
  }
  setInterval(remTell, 1000);
  function remLib() {
    var on = continuing();
    return { list: lib.items.slice().sort(byTitle).map(function (it) {
      var m = Meta.get(it.id) || {}, i = on.indexOf(it), tv = it.kind === 'tv';
      return { id: it.id, t: dispTitle(it), y: String(m.year || it.year || ''), k: it.kind, p: (m.poster || '').replace('/w342/', '/w185/'), c: Math.round(itemPct(it)), o: i + 1, n: tv && i >= 0 ? epNo(nextEp(it).ep, true) : '' };
    }) };
  }
  function remTitle(it, s) {
    var m = Meta.get(it.id) || {}, tv = it.kind === 'tv', n = tv ? nextEp(it) : null, e, prog, d, seasons = [], eps;
    if (!tv) pickVersion(it);
    e = tv ? n.ep : it.versions[it.vi || 0]; prog = tv && !n.resume ? null : progress[e.file.url];
    d = { id: it.id, t: dispTitle(it), y: String(m.year || it.year || ''), ov: m.overview || '', play: prog ? 'Resume ' + (tv ? epNo(e) + ' · ' : '') + fmt(prog.pos) : 'Play' + (tv ? ' ' + epNo(e) : ''), resume: !!prog, at: tv ? it.episodes.indexOf(e) : 0 };
    if (!tv) return Promise.resolve(d);
    it.episodes.forEach(function (x) { if (seasons.indexOf(x.season) < 0) seasons.push(x.season); });
    d.seasons = seasons; d.s = seasons.indexOf(s) >= 0 ? s : e.season; eps = it.episodes.filter(function (x) { return x.season === d.s; });
    return Promise.race([Meta.season(m.tmdb, d.s, endOf(eps[eps.length - 1])), new Promise(function (ok) { setTimeout(ok, 4000); })]).catch(noop).then(function (arr) {
      var names = {}; (arr || Meta.seasonNow(m.tmdb, d.s) || []).forEach(function (x) { names[x.n] = x.name; });
      d.eps = eps.map(function (x) { return { i: it.episodes.indexOf(x), n: x.day ? epNo(x) : numOf(x) + '. ' + (names[x.ep] || 'Episode ' + x.ep), w: watched[x.file.url] ? 1 : 0, c: Math.round(pct(x.file.url) || 0) }; });
      return d;
    });
  }
  function remOpenTitle(it) {                                  // from wherever we are to the page of a title
    if (asking) closeQuestion();
    if (current === 'player') stopPlayer();
    stack = []; current = 'home'; applyScreen(); openDetail(it.id);
  }
  function remDo(c) {
    var it = c.id && findItem(c.id), on = current === 'player' && curFile, answer = function (d) { remAsk('answer', { n: c.n, data: d }).catch(noop); };
    if (c.do === 'hello') rem.said = '';
    else if (c.do === 'lib') answer(remLib());
    else if (c.do === 'title') { if (it) remTitle(it, c.s).then(answer); else answer({ none: 1 }); }
    else if (night) stayOn();                                  // the sleep timer is about to end the evening, but somebody is still there
    else if (c.do === 'key') {
      var k = { up: KEY.UP, down: KEY.DOWN, left: KEY.LEFT, right: KEY.RIGHT, ok: KEY.OK, back: KEY.BACK, info: KEY.INFO }[c.k], e = new Event('keydown', { bubbles: true, cancelable: true });
      if (k && !(k === KEY.BACK && current === 'home' && filter === 'all')) { e.keyCode = k; (document.activeElement || document.body).dispatchEvent(e); }          // closing Lantern is left to the real remote: the phone couldn't open it again
    } else if (c.do === 'text') remType(c);
    else if (it && c.do === 'show') remOpenTitle(it);
    else if (it && c.do === 'play') {
      remOpenTitle(it);
      if (it.kind === 'tv') { var i = it.episodes[c.i] ? c.i : it.episodes.indexOf(nextEp(it).ep); play(it.episodes, i, !c.fresh, it); } else play([it.versions[it.vi || 0]], 0, !c.fresh, it);
    } else if (on) {
      if (c.do === 'stop') back();
      else if (c.do === 'pause') video.pause();
      else if (c.do === 'resume') { if (video.paused) togglePlay(); }
      else if (c.do === 'to' && c.t >= 0) { endScrub(); commitSeek(c.t); }
      else if (c.do === 'by' && c.d) { endScrub(); commitSeek(pos() + c.d); }
      else if (c.do === 'next') { if (nextEntry()) goOn(true); }
      else if (c.do === 'skip') doSkip();
      else if (c.do === 'sub') selectSub(subOpts[c.i] ? c.i : -1);
      else if (c.do === 'audio') selectAudio(c.i);
      if (current === 'player') showOsd(3500);
    }
    setTimeout(remTell, 250);
  }
  function openRemote() {
    var key = store.get('remote', ''), tries = 0;
    if (!key) { key = Array.from(crypto.getRandomValues(new Uint8Array(24)), function (x) { return 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789'.charAt(x % 62); }).join(''); store.set('remote', key); }
    remGo();
    (function show_() {
      if (current !== 'settings' || asking || store.get('remote', '') !== key) return;
      if (!rem.at) { if (++tries < 25) setTimeout(show_, 400); else setStatus('The TV’s helper doesn’t answer. Try again in a moment.', 'err'); return; }
      question('Your phone as a remote', 'Point its camera at the code, then add the page to its home screen to have it at hand.\n\nChoose a text field here, and you can type into it on the phone.\n\nIt works while Lantern is open here and the phone is in the same network at home. Whoever has the page can use it.', [
        { title: 'Switch it off', sub: 'Phones that have the page lose it', go: function () { store.set('remote', ''); remGo(); closeQuestion('btn-remote'); toast('Phones can’t get in any more.', 3000); } },
        { title: 'Done', go: function () { closeQuestion(); } }], QR.svg('http://' + rem.at + '/r/' + key));
    })();
  }
  $('#btn-remote').onclick = openRemote;
  $('#btn-tc').onclick = function () {
    var c = readForm();
    if (!c.tc) { setStatus('Enter the helper’s address first.', 'err'); return; }
    setStatus('Contacting ' + c.tc + ' …', '');
    json(c.tc + '/', null, 8000).then(function (j) {
      setStatus(j.ffmpeg ? 'The helper answers, and FFmpeg is there. Status page: ' + c.tc + '/status' : 'The helper answers, but FFmpeg is missing on that computer.', j.ffmpeg ? 'ok' : 'err');
    }).catch(function () { setStatus('Cannot reach ' + c.tc + '. Is that computer awake, the helper running, and the TV on the same network?', 'err'); });
  };
  $('#btn-cancel').onclick = function () { back(); };
  function dtsLabel() { $('#btn-dts').textContent = 'DTS / TrueHD: ' + DTS_MODES[dtsMode()]; }
  $('#btn-dts').onclick = function () {
    var k = Object.keys(DTS_MODES), m = k[(k.indexOf(dtsMode()) + 1) % k.length];
    store.set('dtsMode', m); dtsLabel();
    setStatus({ auto: 'The TV plays them itself when DTS Enabler is on. A soundbar or receiver gets Dolby 5.1 from the helper, unless DTS Enabler sends it DTS or 5.1 PCM.',
                direct: 'Never converted. Needs the DTS Enabler app on; a soundbar gets stereo unless that app sends it DTS or 5.1 PCM.',
                convert: 'The helper always converts DTS and TrueHD to Dolby Digital Plus.' }[m], '');
  };
  $('#btn-clear').onclick = function () {                       // posters, descriptions and the file list; what you have watched stays
    Meta.clear(); store.set('files', []); store.set('subs', {}); libSig = ''; lib.items = []; libRev++;
    renderHome(); scan('ask');
  };
  $('#btn-settings').onclick = openSettings; $('#btn-clean').onclick = openClean;
  $('#btn-rescan').onclick = function () {
    toast('Looking for new files…', 20000);
    scan('ask').then(function (ok) { if (ok || scanProblem) toast(ok ? 'Library up to date: ' + lib.items.length + ' titles.' + (scanNew ? ' New: ' + scanNew + '.' : '') + scanNote : scanProblem, ok && !scanNote && !scanNew ? 3500 : 7000); });
  };
  $$('#s-home .tab[data-filter]').forEach(function (t) { t.onclick = function () { setFilter(t.getAttribute('data-filter')); }; });
  $('#rows').addEventListener('click', function (e) {
    var c = e.target.closest('.card'), v = e.target.closest('[data-v]'), id = c && c.getAttribute('data-id');
    if (id === LIST) openFollow(); else if (id && !findItem(id)) askShow(id); else if (id) openDetail(id); else if (v) pickView(v);
  });

  document.addEventListener('visibilitychange', function () {
    remGo();
    if (document.hidden) { if (current === 'player' && curFile) { video.pause(); saveNow(); } sendCards(); return; }
    TV.enabler(true);
    if (current === 'player') { greet(); if (curFile) showOsd(4000); }
    else { newDay(); hello(); if (Date.now() - scanAt > 6e5) autoScan(0); }
  });
  window.addEventListener('pagehide', saveNow);
  document.addEventListener('webOSRelaunch', function (e) { launched(e.detail); });
  setInterval(function () {
    if (document.hidden || current === 'player') return;
    newDay();
    if (Date.now() - scanAt > 9e5) autoScan(0);
    hello();
  }, 300000);

  /* ---------- boot ---------- */
  (function boot() {
    var files = store.get('files', []);
    if (Array.isArray(store.get('subs', {}))) store.set('subs', {});                // left behind by version 1.0, which kept a plain list
    loadCfg();
    if (files.length) { lib.items = buildLibrary(files); libSig = Names.signature(files); }
    renderHome();
    if (!getCfg().url) { openSettings(); return; }
    focusEl($('#s-home .card') || $('#s-home .tab.active'), true);
    scheduleSync(1500);
    autoScan(0); publish(6000);
    setTimeout(hello, 1000); setTimeout(remGo, 2500); setTimeout(function () { TV.enabler(); }, 4000);
    launched((window.PalmSystem || {}).launchParams);
  })();
})();
