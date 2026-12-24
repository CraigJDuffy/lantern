/* TMDB metadata lookup with a persistent cache. */
var Meta = (function () {
  var key = '';
  var IMG = 'https://image.tmdb.org/t/p/', DAY = 864e5;
  var cache = load('lantern.meta');
  var seasons = load('lantern.seasons');
  var timers = {}, asking = {};

  function load(k) { try { return JSON.parse(localStorage.getItem(k) || '{}') || {}; } catch (e) { return {}; } }
  function persist(k, obj, max) {
    clearTimeout(timers[k]);
    timers[k] = setTimeout(function () {
      var s = JSON.stringify(obj), keys = Object.keys(obj);
      var drop = function (part) { keys.splice(0, Math.ceil(keys.length * part)).forEach(function (x) { delete obj[x]; }); s = JSON.stringify(obj); };      // oldest first
      while (s.length > max && keys.length > 40) drop(0.1);
      try { localStorage.setItem(k, s); } catch (e) { drop(0.5); try { localStorage.setItem(k, s); } catch (e2) {} }
    }, 800);
  }
  function saveMeta() { persist('lantern.meta', cache, 2000000); }

  function setKey(k) { key = (k || '').trim(); }
  function enabled() { return !!key; }
  function get(id) { return cache[id] || null; }
  /* Matches somebody has corrected: {id: {n: the right number at TMDB, 0: it has none, -1: to be found as usual again, at: when}}. What is kept of such a title is marked with hand: 1. */
  var fixes = {};
  function setFixes(f) { fixes = f; }
  function fixOf(id) { var f = fixes[id]; return f && f.n >= 0 ? f : null; }
  /* Does this title still have to be looked up? "Not found" is worth another try after a week: TMDB gets new titles every day. */
  function missing(id, tag) { var m = cache[id], f = fixOf(id); return !m || (f ? (m.tmdb || 0) !== f.n : !!m.hand || (tag && tag.tmdb ? !m.none && m.tmdb !== +tag.tmdb : false) || (!!m.none && Date.now() - (m.at || 0) > 7 * DAY)); }
  function clear() { cache = {}; seasons = {}; try { localStorage.removeItem('lantern.meta'); localStorage.removeItem('lantern.seasons'); } catch (e) {} }

  /* the same question asked twice at the same moment goes out once */
  function once(what, fn) {
    if (!asking[what]) {
      var end = function (x) { delete asking[what]; return x; };
      asking[what] = fn().then(end, function (e) { end(); throw e; });
    }
    return asking[what];
  }
  function api(path, params) {
    var q = 'api_key=' + encodeURIComponent(key) + '&language=en-US';
    Object.keys(params || {}).forEach(function (k) { if (params[k]) q += '&' + k + '=' + encodeURIComponent(params[k]); });
    return fetch('https://api.themoviedb.org/3' + path + '?' + q).then(function (r) {
      if (!r.ok) throw new Error('TMDB ' + r.status);
      return r.json();
    });
  }
  function img(path, size) { return path ? IMG + size + path : ''; }

  function plain(s) { return String(s || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/&/g, 'and').replace(/[^\p{L}\p{N}]+/gu, ''); }
  /* TMDB's numbers for the genres of films and shows */
  var GENRES = { 28: 'Action', 12: 'Adventure', 16: 'Animation', 35: 'Comedy', 80: 'Crime', 99: 'Documentary', 18: 'Drama', 10751: 'Family', 14: 'Fantasy', 36: 'History', 27: 'Horror', 10402: 'Music', 9648: 'Mystery',
    10749: 'Romance', 878: 'Science Fiction', 10770: 'TV Movie', 53: 'Thriller', 10752: 'War', 37: 'Western', 10759: 'Action & Adventure', 10762: 'Kids', 10763: 'News', 10764: 'Reality', 10765: 'Sci-Fi & Fantasy',
    10766: 'Soap', 10767: 'Talk', 10768: 'War & Politics' };
  function yearOf(r) { return parseInt((r.release_date || r.first_air_date || '').slice(0, 4), 10) || 0; }
  /* TMDB's own order is not enough: an exact title and the right year count for more, and a film thousands of people rated beats a namesake nobody knows. */
  function best(list, item) {
    var want = plain(item.title), top = null, high = -Infinity;
    (list || []).slice(0, 10).forEach(function (r, i) {
      var y = yearOf(r), s = Math.log(1 + (r.vote_count || 0)) / 3 - i * 0.5;
      if (called(r, want)) s += 10;
      if (item.year && y) s += y === item.year ? 6 : Math.abs(y - item.year) === 1 ? 4 : -3;
      if (s > high) { high = s; top = r; }
    });
    return top;
  }
  /* Plex and Jellyfin write into the name which title it is: then there is nothing to search for. -> null without such a number */
  function tagged(item) {
    var kind = item.kind === 'tv' ? 'tv' : 'movie', by = item.tag && (item.tag.imdb ? ['imdb_id', item.tag.imdb] : ['tvdb_id', item.tag.tvdb]);
    if (!item.tag) return Promise.resolve(null);
    return (item.tag.tmdb ? api('/' + kind + '/' + item.tag.tmdb) : api('/find/' + by[1], { external_source: by[0] }).then(function (r) { return (r[kind + '_results'] || [])[0] || null; })).catch(function (e) { if (/ 404$/.test(e.message)) return null; throw e; });
  }
  /* "Space 1999", "The Legend of 1900", "2001 - A Space Odyssey": the year may be part of the name. -> the title that is called that, or null */
  function whole(item) {
    var t = item.lead ? item.year + ' ' + item.title : item.title + ' ' + item.year;
    return item.year ? search({ kind: item.kind, title: t }, false).then(function (r) { return r && called(r, t) ? r : null; }) : Promise.resolve(null);
  }
  /* "Life on Mars UK": the country only tells it from another show of that name. -> the show from there, or null */
  function abroad(item) {
    var m = item.kind === 'tv' && /^(.+?) \(?(UK|USA?|AU|NZ|CA)\)?$/i.exec(item.title), land = m && { UK: 'GB', USA: 'US' }[m[2].toUpperCase()] || (m && m[2].toUpperCase());
    return m ? api('/search/tv', { query: m[1] }).then(function (r) { return best((r.results || []).filter(function (x) { return (x.origin_country || []).indexOf(land) >= 0; }), { title: m[1], year: item.year }); }) : Promise.resolve(null);
  }
  function called(r, t) { return [r.title, r.name, r.original_title, r.original_name].some(function (n) { return n && plain(n) === plain(t); }); }
  function search(item, withYear) {
    var isTv = item.kind === 'tv', p = { query: item.title };
    if (withYear && item.year) p[isTv ? 'first_air_date_year' : 'year'] = item.year;
    return api(isTv ? '/search/tv' : '/search/movie', p).then(function (r) { return best(r.results, item); });
  }

  function entry(d, item, genres) {                            // what is kept about a title; d: from a search, or its own page
    return { tmdb: d.id, title: d.title || d.name || item.title, year: yearOf(d) || item.year || '', overview: d.overview || '', rating: d.vote_average ? Math.round(d.vote_average * 10) / 10 : 0,
      poster: img(d.poster_path, 'w342'), backdrop: img(d.backdrop_path, 'w1280'), genres: genres.filter(Boolean) };
  }
  /* For choosing by hand: what TMDB finds for these words, or without any, what is popular just now. kind: 'movie', 'tv' or 'any'. With a year at the end of the words those of that year come first. */
  function find(kind, words) {
    var ask = function (k, p) {
      return api((words ? '/search/' : '/trending/') + (k !== 'any' ? k : words ? 'multi' : 'all') + (words ? '' : '/week'), p).then(function (r) {
        return (r.results || []).map(function (x) { x.kind = k === 'any' ? x.media_type : k; return x; }).filter(function (x) { return x.id && (x.title || x.name) && (x.kind === 'tv' || x.kind === 'movie') && !x.adult && !x.softcore; });
      });
    };
    var y = /^(.+?)[\s,]*\(?((?:19|20)\d\d)\)?$/.exec(words), of = function (k) { var p = { query: y[1] }; p[k === 'tv' ? 'first_air_date_year' : 'year'] = y[2]; return ask(k, p); };
    var mixed = function () { return Promise.all([ask('tv'), ask('movie')]).then(function (a) { var l = []; a[0].forEach(function (d, i) { l.push(d); if (a[1][i]) l.push(a[1][i]); }); return l; }); };      // what is popular: shows and films in turn
    return Promise.all([!y ? [] : kind !== 'any' ? of(kind) : Promise.all([of('movie'), of('tv')]).then(function (a) {
      var worth = function (d) { return (called(d, y[1]) ? 1e6 : 0) + (d.vote_count || 0); }; return a[0].concat(a[1]).sort(function (c, d) { return worth(d) - worth(c); });
    }), kind === 'any' && !words ? mixed() : ask(kind, { query: words })]).then(function (a) {
      var had = {}; return a[0].concat(a[1]).filter(function (d) { return !had[d.kind + d.id] && (had[d.kind + d.id] = 1); }).map(function (d) {
        return Object.assign(entry(d, { title: '', year: '' }, (d.genre_ids || []).map(function (n) { return GENRES[n]; })), { kind: d.kind, land: (d.origin_country || []).join(', ') });
      });
    });
  }
  function works() { return api('/configuration').then(function () { return true; }, function (e) { return !/ 401$/.test(e.message); }); }      // is this key accepted? Without an answer: yes
  /* item: {id, kind:'movie'|'tv', title, year} */
  function lookup(item) {
    if (!missing(item.id, item.tag) || !key) return Promise.resolve(get(item.id));
    var f = fixOf(item.id);
    return once('t' + item.id + (f ? ' ' + f.n : ''), function () {
      return (f ? (f.n ? api((item.kind === 'tv' ? '/tv/' : '/movie/') + f.n) : Promise.resolve(null)) : tagged(item).then(function (hit) { return hit || search(item, true); }).then(function (hit) {
        return hit && (!item.year || item.tag || called(hit, item.title)) ? hit : whole(item).then(function (w) { return w || hit || (item.year ? search(item, false) : null); }).then(function (w) { return w || abroad(item); });
      })).then(function (hit) {
        var m = hit ? entry(hit, item, hit.genres ? hit.genres.map(function (g) { return g.name; }) : (hit.genre_ids || []).map(function (n) { return GENRES[n]; })) : { none: true, at: Date.now() };
        if (fixOf(item.id) !== f) return get(item.id);         // corrected (once more) in the meantime
        if (f) m.hand = 1;
        cache[item.id] = m;
        saveMeta();
        return m;
      });
    }).catch(function () { return get(item.id); });
  }

  /* genres, runtime, tagline, cast; asked again once a month (ratings, new seasons). -> true if there is something new to show */
  function details(item) {
    var m = cache[item.id];
    if (!m || m.none || !key || (Date.now() - (m.detailedAt || 0) < 30 * DAY && m.trailer != null)) return Promise.resolve(false);
    return once('d' + item.id, function () {
      return api('/' + (item.kind === 'tv' ? 'tv' : 'movie') + '/' + m.tmdb, { append_to_response: 'credits,videos' }).then(function (d) {
        var before = JSON.stringify([m.genres, m.runtime, m.tagline, m.cast, m.seasons, m.rating, m.overview, m.trailer]);
        m.genres = (d.genres || []).map(function (g) { return g.name; });
        m.runtime = item.kind === 'tv' ? ((d.episode_run_time && d.episode_run_time[0]) || 0) : (d.runtime || 0);
        m.tagline = d.tagline || '';
        m.cast = ((d.credits && d.credits.cast) || []).slice(0, 5).map(function (c) { return c.name; });
        m.seasons = d.number_of_seasons || 0; m.trailer = trailerOf(d);
        if (item.kind === 'tv') onAir(m, d);
        if (d.vote_average) m.rating = Math.round(d.vote_average * 10) / 10;
        if (d.overview) m.overview = d.overview;
        delete m.detailed; m.detailedAt = Date.now();
        saveMeta();
        return JSON.stringify([m.genres, m.runtime, m.tagline, m.cast, m.seasons, m.rating, m.overview, m.trailer]) !== before;
      });
    }).catch(function () { return false; });
  }
  /* The best trailer: its address at YouTube, '' if there is none. Of a show there is one for every season, so the latest counts. */
  function trailerOf(d) {
    var worth = function (v) { return (/^trailer$/i.test(v.type) ? 4 : 0) + (v.official ? 2 : 0) + (/trailer/i.test(v.name) ? 1 : 0); };
    var l = ((d.videos || {}).results || []).filter(function (v) { return v.site === 'YouTube' && /^(trailer|teaser)$/i.test(v.type) && /^[\w-]{6,20}$/.test(v.key || ''); });
    l.sort(function (a, b) { return worth(b) - worth(a) || (a.published_at < b.published_at ? 1 : -1); });
    return l.length ? l[0].key : '';
  }

  /* When does this show go on? m.soon: the next episode, m.last: the latest one, both {s, e, name, date: "2026-12-30"} or null; m.over: there won't be any more.
     Asked once a day, for a finished show once a month, and again as soon as the day has come on which the next episode was expected. -> true if there is something new to show */
  function onAir(m, d) {
    var ep = function (x) { return x && x.air_date ? { s: x.season_number, e: x.episode_number, name: x.name || '', date: x.air_date } : null; }, before = JSON.stringify([m.soon, m.last]);
    if (d.number_of_seasons) m.seasons = d.number_of_seasons;
    m.soon = ep(d.next_episode_to_air); m.last = ep(d.last_episode_to_air); m.over = /^cancell?ed$|^ended$/i.test(d.status || ''); m.airAt = Date.now();
    return JSON.stringify([m.soon, m.last]) !== before;
  }
  function due(m) {
    var t = new Date().setHours(0, 0, 0, 0), p = m.soon && m.soon.date.split('-');
    return !!p && (m.airAt || 0) < t && new Date(+p[0], p[1] - 1, +p[2]) <= t;
  }
  function airing(item) {                                      // of the films only those on the list, they have item.tmdb
    var m = cache[item.id];
    if (!m || m.none || !key || (item.kind !== 'tv' && !item.tmdb) || Date.now() - (m.airAt || 0) < (m.over ? 30 : 1) * DAY && !due(m)) return Promise.resolve(false);
    return once('a' + item.id, function () { return page(item.kind, m.tmdb).then(function (d) { var news = (item.kind === 'tv' ? onAir : onSale)(m, d); m.trailer = trailerOf(d); saveMeta(); return news; }); }).catch(function () { return false; });
  }
  /* Daily shows, whose files have a date: which season and episode was on that day? m.days = { date: [season, episode], or when TMDB last didn't know } */
  function dayOf(id, date) { var m = cache[id], d = m && m.days && m.days[date]; return Array.isArray(d) ? d : null; }
  function findDays(ids, dates) {                              // -> is something known now that wasn't?
    var all = ids.map(function (id) { return cache[id]; }).filter(function (m) { return m && m.tmdb; }), m = all[0], found = {}, by = {};
    dates = !m ? [] : dates.filter(function (d) { var x = (m.days || {})[d]; return !x || (!Array.isArray(x) && Date.now() - x > (Date.now() - new Date(d) < 14 * DAY ? 0.5 : 30) * DAY); });
    if (!dates.length || !key) return Promise.resolve(false);
    return api('/tv/' + m.tmdb).then(function (show) {
      dates.forEach(function (d) {
        var s = (show.seasons || []).filter(function (s) { return s.season_number > 0 && s.air_date && s.air_date <= d; }).sort(function (a, b) { return a.air_date < b.air_date ? 1 : -1; })[0];
        if (s) (by[s.season_number] = by[s.season_number] || []).push(d);
      });
      return Object.keys(by).reduce(function (before, n) {
        return before.then(function () { return api('/tv/' + m.tmdb + '/season/' + n); }).then(function (r) {
          (r.episodes || []).forEach(function (e) { if (by[n].indexOf(e.air_date) >= 0 && !found[e.air_date]) found[e.air_date] = [+n, e.episode_number]; });
        });
      }, Promise.resolve());
    }).then(function () {
      all.forEach(function (x) { x.days = x.days || {}; dates.forEach(function (d) { x.days[d] = found[d] || Date.now(); }); });
      saveMeta(); return Object.keys(found).length > 0;
    }).catch(function () { return false; });
  }

  /* The episodes that have been announced, from the next one to the end of its season: [{s, e, name, date}] */
  function announced(item) {
    var m = cache[item.id], from = m && m.soon; if (!from) return Promise.resolve([]);
    if (m.plan && m.plan.from === from.date && Date.now() - m.plan.at < 3 * DAY) return Promise.resolve(m.plan.eps);
    return once('n' + item.id, function () {
      return api('/tv/' + m.tmdb + '/season/' + from.s).then(function (d) {
        var eps = (d.episodes || []).filter(function (e) { return e.air_date && e.air_date >= from.date; }).map(function (e) { return { s: from.s, e: e.episode_number, name: e.name || '', date: e.air_date }; });
        m.plan = { at: Date.now(), from: from.date, eps: eps.length ? eps : [from] }; saveMeta(); return m.plan.eps;
      });
    }).catch(function () { return [from]; });
  }
  function page(kind, n) { return kind === 'tv' ? api('/tv/' + n, { append_to_response: 'videos' }) : api('/movie/' + n, { append_to_response: 'release_dates,videos' }); }

  /* When can a film be seen, and where? m.dates = { cinema, digital, disc, tv }, each "2027-01-01" or missing: in the country the TV is set to, else in the USA, else wherever it is first.
     m.over: it has been out for months, so a look once a month is enough. */
  var LAND = ((/-([a-z]{2})\b/i.exec(navigator.language || '') || [])[1] || 'US').toUpperCase();
  function onSale(m, d) {
    var by = {}, before = JSON.stringify(m.dates), out = {}, home;
    ((d.release_dates || {}).results || []).forEach(function (r) { by[r.iso_3166_1] = r.release_dates || []; });
    var first = function (land, type) { return (by[land] || []).filter(function (x) { return x.type === type && x.release_date; }).map(function (x) { return x.release_date.slice(0, 10); }).sort()[0]; };
    var any = function (type) { return first(LAND, type) || first('US', type) || Object.keys(by).map(function (l) { return first(l, type); }).filter(Boolean).sort()[0]; };
    out = { cinema: first(LAND, 3) || first(LAND, 2) || first('US', 3) || d.release_date || any(3), digital: any(4), disc: any(5), tv: any(6) };      // 3: in cinemas, 2: in a few of them
    Object.keys(out).forEach(function (k) { if (!out[k]) delete out[k]; });
    home = [out.digital, out.disc, out.tv].filter(Boolean).sort()[0];
    m.dates = out; m.airAt = Date.now(); m.over = !!home && Date.now() - new Date(home) > 60 * DAY;
    return JSON.stringify(m.dates) !== before;
  }

  /* A title on the list of followed ones that isn't in the library, and unknown here, too (just added, or after "Clear cache"): only its number is known. item: {id, kind, tmdb, title, year} -> true if it had to be asked for */
  function recall(item) {
    if (!key || (cache[item.id] || {}).tmdb) return Promise.resolve(false);
    return once('r' + item.kind + item.tmdb, function () {
      return page(item.kind, item.tmdb).then(function (d) {
        var m = cache[item.id] = entry(d, item, (d.genres || []).map(function (g) { return g.name; }));
        m.trailer = trailerOf(d); if (d.runtime) m.runtime = d.runtime;
        (item.kind === 'tv' ? onAir : onSale)(m, d); saveMeta(); return true;
      });
    }).catch(function () { return false; });
  }
  /* Every show that was ever looked up here -> [{id, tmdb, title, year, s: the highest season whose episodes were on screen}] */
  function shows() {
    var top = {};
    Object.keys(seasons).forEach(function (k) { var p = k.split(':'); top[p[0]] = Math.max(top[p[0]] || 0, +p[1] || 0); });
    return Object.keys(cache).filter(function (k) { return k.indexOf('t:') === 0 && cache[k].tmdb; }).map(function (k) { var m = cache[k]; return { id: k, tmdb: m.tmdb, title: m.title, year: m.year, s: top[m.tmdb] || 0 }; });
  }

  /* Who plays in it? For an episode the regulars and that episode's guests, for a whole show everybody, with n: in how many episodes. -> [{id, name, role, photo, n}] */
  var casts = {};
  function roleOf(s) { return String(s || '').replace(/\s*\((voice|uncredited|voice, uncredited)\)/gi, '').trim(); }
  function cast(item, s, e) {
    var m = cache[item.id], base = m && !m.none ? (item.kind === 'tv' ? '/tv/' : '/movie/') + m.tmdb : '', one = item.kind === 'tv' && e ? base + '/season/' + s + '/episode/' + e : base;
    if (!base || !key) return Promise.resolve([]);
    if (casts[one]) return Promise.resolve(casts[one]);
    var ask = function (path) {
      return api(path + (item.kind === 'tv' && !e ? '/aggregate_credits' : '/credits')).then(function (d) {
        var had = {};
        return (d.cast || []).concat(d.guest_stars || []).filter(function (c) { return c.id && c.name && !had[c.id] && (had[c.id] = 1); }).slice(0, 60).map(function (c) {
          var roles = (c.roles || []).slice().sort(function (a, b) { return b.episode_count - a.episode_count; }).map(function (r) { return roleOf(r.character); }).filter(Boolean).slice(0, 3).join(', ');
          return { id: c.id, name: c.name, role: roles || roleOf(c.character), photo: img(c.profile_path, 'w185'), n: c.total_episode_count || 0 };
        });
      });
    };
    return once('c' + one, function () {
      return ask(one).catch(function (e) { if (one === base) throw e; return []; }).then(function (l) { return l.length || one === base ? l : ask(base); }).then(function (l) { return (casts[one] = l); });
    }).catch(function () { return []; });
  }

  /* One of them -> { name, photo, born: "1995-12-27", died, place, list }, null if TMDB didn't answer. list: what else they are in, what most people know first:
     [{ kind, tmdb, title, year, date, as: the role, poster, overview, rating, … }]. As themselves on a talk show doesn't count, a guest in one episode counts little. */
  var people = {};
  function person(id) {
    if (!key) return Promise.resolve(null);
    if (people[id]) return Promise.resolve(people[id]);
    return once('p' + id, function () {
      return api('/person/' + id, { append_to_response: 'combined_credits' }).then(function (d) {
        var by = {}, list = [];
        ((d.combined_credits || {}).cast || []).forEach(function (c) {
          var role = roleOf(c.character), k = c.media_type + c.id, e = by[k], talk = (c.genre_ids || []).some(function (g) { return g === 10767 || g === 10763; });
          if (!c.id || !(c.title || c.name) || c.adult || c.softcore || talk || /^(self|himself|herself|themsel(f|ves))\b/i.test(role)) return;
          if (!e) { e = by[k] = Object.assign(entry(c, { title: '', year: '' }, []), { kind: c.media_type === 'tv' ? 'tv' : 'movie', date: c.release_date || c.first_air_date || '', roles: [], n: 0, place: 99, votes: c.vote_count || 0 }); list.push(e); }
          if (role && e.roles.indexOf(role) < 0) e.roles.push(role);
          e.n += c.episode_count || 0; if (c.order < e.place) e.place = c.order;
        });
        list.forEach(function (e) { e.as = e.roles.slice(0, 2).join(' / '); e.worth = e.votes * (e.kind === 'tv' ? Math.min(1, e.n / 8) : 1 / (1 + e.place / 6)); });
        list.sort(function (a, b) { return b.worth - a.worth; });
        return (people[id] = { name: d.name || '', photo: img(d.profile_path, 'w185'), born: d.birthday || '', died: d.deathday || '', place: d.place_of_birth || '', list: list });
      });
    }).catch(function () { return null; });
  }
  /* The trailer of a title that isn't in the library -> its address at YouTube or '' */
  function trailer(kind, n) { return api('/' + (kind === 'tv' ? 'tv' : 'movie') + '/' + n + '/videos').then(function (d) { return trailerOf({ videos: d }); }); }

  /* Episode names, pictures, descriptions. What is known is there at once (seasonNow); it is refreshed weekly, or sooner if an episode is missing. */
  function seasonNow(tmdbId, n) { var s = seasons[tmdbId + ':' + n]; return !s ? [] : Array.isArray(s) ? s : s.eps; }
  function season(tmdbId, n, need) {
    var k = tmdbId + ':' + n, have = seasonNow(tmdbId, n), age = Date.now() - ((seasons[k] && seasons[k].at) || 0);
    var lacks = need && !have.some(function (e) { return e.n === need && e.name; });
    if (!key || !tmdbId || age < (lacks ? DAY / 4 : 7 * DAY)) return Promise.resolve(have);
    return once('s' + k, function () {
      return api('/tv/' + tmdbId + '/season/' + n).then(function (r) {
        var eps = (r.episodes || []).map(function (e) {
          return { n: e.episode_number, name: e.name, overview: e.overview, still: img(e.still_path, 'w300'), runtime: e.runtime || 0 };
        });
        delete seasons[k]; seasons[k] = { at: Date.now(), eps: eps };        // to the end of the line: the oldest go first when space runs out
        persist('lantern.seasons', seasons, 900000);
        return eps;
      });
    }).catch(function () { return have; });
  }

  return { setKey: setKey, setFixes: setFixes, fixOf: fixOf, find: find, works: works, enabled: enabled, get: get, missing: missing, lookup: lookup, details: details, airing: airing, dayOf: dayOf, findDays: findDays, announced: announced, recall: recall, shows: shows, cast: cast, person: person, trailer: trailer, season: season, seasonNow: seasonNow, clear: clear };
})();
