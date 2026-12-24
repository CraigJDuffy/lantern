/* What a file or folder name says: title, year, season, episode, picture and sound format, subtitle language. And what a subtitle file holds.
   Touches neither the page nor the network, so it can be tested on its own. */
var Names = (function () {
  'use strict';

  /* Words that end a title. The second list also occurs in real titles ("A Complete Unknown"), so it only counts when there is no year or episode number to go by. */
  var TECH = '2160p|1080[pi]|720p|576p|480p|4k|uhd|blu-?ray|bd(?=[ ._\\-]*\\d{3,4}p)|bd-?remux|b[dr]-?rip|dvd-?rip|hd-?rip|web-?dl|web-?rip|web(?=[ ._\\-](?:h\\.?26|x26))|hdtv|hdr10\\+?|hdr|dovi|hevc|x26[45]|h[ .]?26[45]|av1|10bit|atmos|truehd|dts|ddp?\\d|dd\\+|e?ac3|aac\\d?';
  var WEAK = 'dv|dolby|remux|complete|proper|repack|extended|unrated|remastered|imax|multi|dvd';
  var STOP = new RegExp('[ ._\\-\\[(](?:' + TECH + ')(?![a-z])', 'i'), STOP_ANY = new RegExp('[ ._\\-\\[(](?:' + TECH + '|' + WEAK + ')(?![a-z])', 'i');

  var WORDS = ['one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve'], NUM = '\\d{1,4}|' + WORDS.join('|');
  var SEASON = '(?:seasons?|series|staffel|saison|temporada|stagione|seizoen|sesong|s[äa]song|s[æa]son|kausi|sezon)';
  var EPISODE = '(?:[ée]pisode|epis[óo]dio|ep|folge|cap[íi]tulo|aflevering|avsnitt|afsnit|odcinek|jakso)';
  var EP = [
    /(?<![a-z])s(\d{1,4})[ ._\-]{0,3}ep?[ ._]?(\d{1,4})(?!\d)/i,                                          // S01E05, S01 - E05, S01.EP05
    new RegExp('(?<![a-z])' + SEASON + '[ ._\\-]*(' + NUM + ')[ ._\\-,]*(?:' + EPISODE + '|e)[ ._\\-]*(\\d{1,3})(?!\\d)', 'i'),        // Season 1 Episode 5
    new RegExp('(?<![a-z])' + SEASON + '[ ._]*(\\d{1,4})[ ._]*-[ ._]*(?!\\d\\.\\d(?!\\d))(\\d{1,3})(?=$|[ ._\\-\\])])', 'i'),          // Series 1 - 05. Title
    /(?:^|[ ._\-\[(])(\d{1,2})x(\d{2,3})(?=[ ._\-\])x]|$)/i,                                              // 1x05
    /[^ ._\-\[(][ ._\-\[(]+(\d{1,2})x(\d)(?=[ ._\-\])]|$)/i                                             // 1x5, but not at the very beginning ("4x4")
  ];
  var EP_ONLY = new RegExp('(?:^|[ ._\\-\\[(])(?:e(\\d{1,3})|' + EPISODE + '[ ._\\-]{0,3}(\\d{1,3}))(?=$|[ ._\\-\\])]|v\\d)', 'i');       // E05, Episode 5 (the season comes from the folder)
  var EP_DASH = /^(.*?\p{L}.*?)[ ._]+-[ ._]+(\d{1,4})(?:v\d)?(?=$|[ ._]+-[ ._]|[ ._]*[\[(])/u;            // Title - 05 - Name, [Group] Title - 05 [1080p]
  var EP_GROUP = /^(.*[^\d\s._\-])[ ._]+(\d{2,3})(?:v\d)?(?=[ ._]*(?:[\[(]|$))/;                         // [Group] Title 05 [1080p]
  var EP_PART = /(?:^|[ ._\-]+)part[ ._\-]*(\d{1,2})(?=$|[ ._\-])/i;                                     // Title - Part 01 - Name
  var SEASON_DIR = new RegExp('^(?:' + SEASON + '|s)[ ._\\-]{0,3}(' + NUM + ')$|^(\\d{1,2})[.ªº]?(?:st|nd|rd|th)?[ ._\\-]*' + SEASON + '$|^(?:specials?|extras)$', 'i');
  var SEASON_IN = new RegExp('[ ._\\-\\[(]*(?<![a-z0-9\'’])(?:' + SEASON + '[ ._\\-]*(' + NUM + ')|s(\\d{1,2})|(\\d{1,2})(?:st|nd|rd|th)[ ._\\-]+season)(?![a-z0-9])', 'i');
  var GENERIC = /^(tv|tv ?shows?|series|shows|television|movies?|films?|anime|media|video|videos|library|downloads?|documentar(?:y|ies)|cartoons?|4k|uhd|hd|1080p)$/i;
  var EDITION = /[ ._\-\[(]+(?:the )?(?:(?:final|director(?:['’ ]?s)?|extended|theatrical|special|ultimate|collector(?:['’ ]?s)?|unrated|uncut|international|anniversary|remastered|restored|deluxe|limited|rogue|assembly|\d{1,3}(?:st|nd|rd|th)) )+(?:cut|edition|version)$/i;
  var ORDER = /^(?:0\d{1,2}[ ._\-]+|\d{1,2}[ ._]+-[ ._]+|\d{1,2}\. +)(?=.*\p{L})/u;                      // "02 Aliens (1986)", "7 - Diamonds Are Forever (1971)"
  var NOTHING = /^(?:movie|film|video|main|feature|main feature|full movie|title t?\d+)$/i;
  var TAG = /[ ._]*[\[{(]\s*(tmdb|imdb|tvdb)(?:id)?\s*[-=:]\s*(tt\d+|\d+)\s*[\]})]/i;                   // "{tmdb-27205}", "[imdbid-tt1375666]": how Plex and Jellyfin say which title it is

  /* Daily shows go by the date: "The Daily Show 2026.12.23 Guest", "Newsnight 23-12-2026", "Street 20261223" */
  var DAYS = [/(?:^|[ ._\-\[(])((?:19|20)\d\d)([ ._\-])(0[1-9]|1[0-2])\2(0[1-9]|[12]\d|3[01])(?=$|[ ._\-\])])/, /(?:^|[ ._\-\[(])(0[1-9]|[12]\d|3[01])([ ._\-])(0[1-9]|1[0-2])\2((?:19|20)\d\d)(?=$|[ ._\-\])])/, /(?:^|[ ._\-\[(])(20\d\d)()(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?=$|[ ._\-\])])/];
  /* -> "season" 2026, "episode" 1223, and the date; in the folder of a season (first) the name may begin with it */
  function dayIn(base, first) {
    for (var i = 0; i < DAYS.length; i++) {
      var m = DAYS[i].exec(base), y = m && +m[i === 1 ? 4 : 1], d = m && m[i === 1 ? 1 : 4];
      if (m && (/\p{L}/u.test(base.slice(0, m.index)) || (first && !m.index)) && y <= new Date().getFullYear() + 1) return { index: m.index, season: y, ep: +m[3] * 100 + +d, date: y + '-' + m[3] + '-' + d };
    }
    return null;
  }

  function clean(s) { return s.replace(/[._]+/g, ' ').replace(/\s+/g, ' ').replace(/[\s\-(\[]+$/, '').replace(/^[\s\-]+/, ''); }
  function noExt(n) { return n.replace(/\.[^.]+$/, ''); }
  /* without the signature of whoever made the file: "[Group] Title", "www.site.org - Title". ("[REC]" is a film.) */
  function bare(s) {
    var t = s.replace(/^[\[( ]*www\.[^\s\])]+ *[\])]*[ ._]*-*[ ._]*/i, '').replace(/^(?:\[[^\]]*\][ ._\-]*)+/, '');
    return /^\[rec\]/i.test(s) || !/\p{L}/u.test(t) ? s : t;
  }
  function num(s) { return s ? +s || WORDS.indexOf(s.toLowerCase()) + 1 : 0; }
  /* the season a folder or a title speaks of, null if it doesn't; "Specials" is season 0 */
  function seasonOf(n) { var m = SEASON_DIR.exec(n) || SEASON_IN.exec(n); return m ? num(m[1] || m[2] || m[3]) : null; }

  /* What two spellings of the same title have in common. Letters of every alphabet count; a year is ignored unless it is the whole title ("1923"). */
  function fold(x) { return x.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/&/g, 'and').replace(/[^\p{L}\p{N}]+/gu, ''); }
  function normKey(t) { return fold(t.replace(/\(\d{4}\)|\b(19|20)\d{2}\b/g, '')) || fold(t); }

  /* The year in a name: one in brackets if there is one, else the last. Never the very first word ("1917 (2019)"), nor one that is yet to come ("Blade Runner 2049"). */
  function year(s) {
    var re = /([ ._\-(\[])((?:19|20)\d{2})(?=([ ._\-)\]]|$))/g, m, hit = null, max = new Date().getFullYear() + 1;
    while ((m = re.exec(s))) {
      if (m.index === 0 || +m[2] > max) continue;
      var inBrackets = /[(\[]/.test(m[1]) && /[)\]]/.test(m[3]);
      if (!hit || inBrackets || !hit.sure) hit = { index: m.index, value: +m[2], sure: inBrackets };
    }
    return hit;
  }
  /* everything before the first marker; '' if the name starts with one */
  function head(s, marks) {
    var cut = s.length;
    marks.forEach(function (m) { if (m && m.index < cut) cut = m.index; });
    return clean(s.slice(0, cut));
  }
  function folderTitle(n) {
    n = bare(n.replace(TAG, '')); var y = year(n), s = SEASON_IN.exec(n);
    return edition(head(n, [y, s, (y || s ? STOP : STOP_ANY).exec(n)]));
  }
  function edition(t) { var s = t.replace(EDITION, ''); return s && !/^the$/i.test(s) ? s : t; }                                            // "Blade Runner The Final Cut" is Blade Runner

  function flags(name) {
    var l = name.toLowerCase(), f = [], has = function (re) { return re.test(l); };
    if (has(/2160p|(^|[^a-z0-9])(4k|uhd)([^a-z0-9]|$)/)) f.push(['4K', 'k4']); else if (has(/1080[pi]/)) f.push(['1080p', '']);
    if (has(/dolby[ ._\-]?vision|dovi|(^|[^a-z0-9])dv([^a-z0-9]|$)/)) f.push(['DOLBY VISION', 'dv']);
    if (has(/hdr10(\+|plus|p(?![a-z0-9]))/)) f.push(['HDR10+', 'hdr']); else if (has(/(^|[^a-z])hdr(10)?(?![a-z0-9])/)) f.push(['HDR10', 'hdr']);
    if (has(/atmos/)) f.push(['ATMOS', 'atmos']);
    else if (has(/true[ ._\-]?hd/)) f.push(['TRUEHD', '']);
    else if (has(/(^|[^a-z])dts/)) f.push(['DTS', '']);
    else if (has(/ddp|dd\+|(^|[^a-z])e-?ac-?3/)) f.push(['DD+', '']);
    return f;
  }

  /* What follows the number: "E02", "-E02", "-02", "-S01E02", "-1x02" -> the last episode in this file, 0 if there is only one */
  function lastOf(rest, ep, season) {
    rest = rest.replace(new RegExp('([\\-&+ ._])(?:s0*' + season + '[ ._]?e|0*' + season + 'x)(?=\\d)', 'gi'), '$1e');      // the season said again is no news
    var re = /^[ ._]?[\-&+]?[ ._]?e(?:p[ ._]?)?(\d{1,4})(?!\d)|^[\-x](\d{2,3})(?=[ ._\-\])]|$)/i, last = ep, m, n;
    while ((m = re.exec(rest)) && (n = +(m[1] || m[2])) > last && n <= last + 4) { last = n; rest = rest.slice(m[0].length); }
    return last > ep ? last : 0;
  }
  /* near: how many videos are in the same folder, if that is known. The place it gives is the one in bare(name). */
  function episodeOf(name, near) {
    var base = bare(name), group = base !== name && name.charAt(0) === '[', m, y, s, i;
    for (i = 0; i < EP.length; i++) if ((m = EP[i].exec(base))) return { index: i === 4 ? m.index + 1 : m.index, season: num(m[1]), ep: +m[2], till: lastOf(base.slice(m.index + m[0].length), +m[2], num(m[1])) };
    if ((m = dayIn(base))) return m;
    m = EP_DASH.exec(base); y = year(base);
    if (m && ((y && y.index > m[1].length) || /^(?:19|20)\d\d$/.test(m[2]) || !(group || /^0/.test(m[2]) || (m[2].length > 1 && (near > 2 || /^[ ._]+-/.test(base.slice(m[0].length))))))) m = null;      // "Harry Potter - 01 - … (2001)" is a film
    if (!m && group && (m = EP_GROUP.exec(base)) && !/^0/.test(m[2]) && !(near > 2)) m = null;
    if (m) { s = SEASON_IN.exec(m[1]); return { index: s ? s.index : m[1].length, season: s ? num(s[1] || s[2] || s[3]) : null, ep: +m[2] }; }
    if ((m = EP_ONLY.exec(base))) return { index: m.index, season: null, ep: +(m[1] || m[2]) };
    if ((m = EP_PART.exec(base)) && (/^0/.test(m[1]) || (!m.index && !y))) return { index: m.index, season: null, ep: +m[1], part: !m.index };      // "The Godfather Part 2" is a film
    return null;
  }
  /* In the folder of a season a number is enough: "01 - Pilot", "Show 01", "1. Pilot", "101 Pilot" */
  function bareNumber(base, season) {
    var m = /^(\d{1,3})(?=$|[ ._\-\])])/.exec(base) || /[ ._]-[ ._]*(\d{1,3})(?=$|[ ._]*[\-\[(])/.exec(base) || /[ ._](\d{2,3})(?=$|[ ._]*[\-\[(])/.exec(base) || /[ ._](0\d{1,2})(?=[ ._])/.exec(base), n = m && +m[1];
    return m && { index: m.index, season: season, ep: season && m[1].length === 3 && Math.floor(n / 100) === season ? n % 100 : n };
  }

  /* f: {name, rel: folder names from the library root}; near: how many videos there are in its folder, or true if it is the only one */
  function parse(f, near) {
    var alone = near === true || near === 1, tag = TAG.exec(f.name) || TAG.exec(f.rel.slice(-3).reverse().join(' ')), raw = noExt(f.name).replace(TAG, ''), i, n, first;
    raw = raw.replace(/^(star[ ._\-]*wars[ ._\-]*episode[ ._\-]*)([1-9])(?!\d)/i, function (m, a, b) { return a + ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX'][b - 1]; });      // the one series of films that has episodes
    var base = bare(raw), parent = f.rel.length ? f.rel[f.rel.length - 1].trim() : '', inSeason = seasonOf(parent), ep = episodeOf(raw, near === true ? 1 : +near || 0) || (inSeason !== null ? dayIn(base, true) || bareNumber(base, inSeason) : null);
    if (ep && ep.part && !f.rel.length) ep = null;
    if (!ep) {
      first = /^(?:[(\[]((?:19|20)\d\d)[)\]][ ._\-]*|((?:19|20)\d\d)[ ._]+-[ ._]+)(?=\P{N}*\p{L})/u.exec(base);                       // "1995 - Heat", "(1995) Heat"
      if (first && !year(base.slice(first[0].length))) base = base.slice(first[0].length); else { first = null; if (year(base)) base = base.replace(/^.*?\p{L}.*?[ ._]-[ ._]+(?=\d{1,3}[ ._]+-[ ._])/u, ''); base = base.replace(ORDER, ''); }
    }
    var yr = year(ep && ep.date ? base.slice(0, ep.index) : base), title = head(base, [ep, yr, (yr || ep || first ? STOP : STOP_ANY).exec(base)]);
    var info = { file: f, flags: flags(f.name + ' ' + f.rel.join(' ')), year: yr ? yr.value : first ? +(first[1] || first[2]) : 0 };
    if (tag) info[tag[1].toLowerCase()] = tag[2];
    if (first) info.lead = 1;                                  // the year came first

    var folder = null;
    for (i = f.rel.length - 1; i >= 0 && !folder; i--) {
      n = f.rel[i].trim();
      if (SEASON_DIR.test(n) || GENERIC.test(n)) continue;
      var ft = folderTitle(n);
      if (ft && !GENERIC.test(ft)) folder = { title: ft, year: (year(n) || {}).value || 0, own: i === f.rel.length - 1 };
    }
    if (ep) {
      info.kind = 'tv'; info.ep = ep.ep; info.season = ep.season; if (ep.till) info.till = ep.till; if (ep.date) info.date = ep.date;
      if (info.season === null) {
        info.season = 1;
        for (i = f.rel.length - 1; i >= 0; i--) if ((n = seasonOf(f.rel[i].trim())) !== null) { info.season = n; break; }
      }
      info.title = title && !/^\d+$/.test(title) ? title : (folder && folder.title) || title || 'Unknown';
      if (!info.year && folder && folder.year && normKey(folder.title) === normKey(info.title)) info.year = folder.year;      // "Doctor Who (2005)/Season 1/Doctor Who S01E01"
    } else {
      info.kind = 'movie';
      title = edition(title);
      if (folder && (!title || NOTHING.test(title) || (alone && folder.own && folder.year && !info.year))) { title = folder.title; info.year = folder.year; }      // "The Matrix (1999)/mtrx-4k.mkv"
      info.title = title || 'Unknown';
      if (!info.year) info.year = (year(parent) || {}).value || 0;
    }
    if (info.title === info.title.toLowerCase()) info.title = info.title.replace(/(^|\s)([a-z])/g, function (m, a, b) { return a + b.toUpperCase(); });
    return info;
  }

  /* ---- languages: code used in files, two-letter code, English name, other spellings ---- */
  var LANGS = [
    'eng en English', 'fre fr French fra français francais', 'ger de German deu deutsch', 'spa es Spanish español espanol castellano latino', 'ita it Italian italiano',
    'por pt Portuguese português portugues brazilian', 'dut nl Dutch nld nederlands', 'swe sv Swedish svenska', 'nor no Norwegian nob nb norsk', 'dan da Danish dansk',
    'fin fi Finnish suomi', 'pol pl Polish polski', 'rus ru Russian русский', 'jpn ja Japanese 日本語', 'kor ko Korean 한국어', 'chi zh Chinese zho chs cht 中文 简体中文 繁體中文',
    'ara ar Arabic العربية', 'tur tr Turkish türkçe turkce', 'heb he Hebrew עברית', 'hin hi Hindi हिन्दी', 'cze cs Czech ces čeština cestina', 'gre el Greek ell ελληνικά',
    'hun hu Hungarian magyar', 'rum ro Romanian ron română romana', 'ukr uk Ukrainian українська', 'bul bg Bulgarian български', 'hrv hr Croatian hrvatski', 'srp sr Serbian srpski',
    'slv sl Slovenian slovenščina', 'slo sk Slovak slk slovenčina', 'est et Estonian eesti', 'lav lv Latvian latviešu', 'lit lt Lithuanian lietuvių', 'ice is Icelandic isl íslenska',
    'ind id Indonesian indonesia', 'may ms Malay msa melayu', 'tha th Thai ไทย', 'vie vi Vietnamese việt', 'per fa Persian fas فارسی', 'cat ca Catalan català', 'baq eu Basque eus euskara',
    'glg gl Galician galego', 'tam ta Tamil', 'tel te Telugu', 'ben bn Bengali', 'mal ml Malayalam', 'kan kn Kannada', 'fil tl Filipino tagalog'
  ].map(function (l) { return l.split(' '); });
  var BY_WORD = {};
  LANGS.forEach(function (l) { l.forEach(function (w) { BY_WORD[w.toLowerCase()] = l; }); });
  function lang(word) { return BY_WORD[String(word || '').toLowerCase().replace(/[-_].*$/, '')] || null; }
  function langName(code) { if (!code || /^(und|unk|mis|zxx)$/i.test(code)) return 'Unknown'; var l = lang(code); return l ? l[2] : code.length <= 3 ? code.toUpperCase() : code; }
  function lang2(code) { var l = lang(code); return l ? l[1] : String(code || '').toLowerCase().slice(0, 2); }

  /* "10_fre,Français (Canada)" -> {lang:'fre', forced:false, sdh:false, note:'Canada'}. `whole`: this is a full file name rather than what follows the video's name,
     so only its last words can be a language ("It.2017.srt" is not Italian). */
  function subInfo(s, whole) {
    s = s.replace(/^\d+[_ .\-]+/, '');
    var words = s.split(/[^\p{L}\p{M}]+/u).filter(Boolean), code = '', rest = [];
    (whole ? words.slice(-3) : words).forEach(function (w) {
      var l = lang(w);
      if (l && !code) code = l[0];
      else if (!/^(forced|sdh|cc|subs?|srt|for|the|hearing|impaired)$/i.test(w) && !(l && l[0] === code) && !(code && /^hi$/i.test(w))) rest.push(w);
    });
    return { lang: code, forced: /(^|[^a-z])forced([^a-z]|$)/i.test(s) || (!whole && /(^|[^a-z])(foreign|non[ ._\-]?english)([^a-z]|$)/i.test(s)), sdh: /(^|[^a-z])(sdh|cc|hearing)([^a-z]|$)/i.test(s) || (code !== 'hin' && /[^a-z]hi([^a-z]|$)/i.test(s)), note: whole ? '' : rest.join(' ').slice(0, 30) };
  }

  /* Somebody watches without subtitles: which track translates just the lines in a foreign language? -> its place in the list, -1 if there is none.
     `heard`: the language of the sound. Some files call their full subtitles "forced": those have about as many lines as the others, or far too many for that. */
  function foreignSubs(list, heard, minutes) {
    var ours = function (o) { return !o.lang || lang2(o.lang) === heard; }, best = -1, top = 0, all = 0;
    list.forEach(function (o) { if (!o.forced && ours(o)) all = Math.max(all, o.lines || 0); });
    list.forEach(function (o, i) {
      if (!o.forced || o.skip || o.kind === 'online' || !ours(o) || (o.lines && o.lines > (all ? all * 0.85 : (minutes || 100) * 7))) return;
      var s = 1 + (o.lang ? 4 : 0) + (o.pic ? 0 : 2) + (o.sdh ? 0 : 1);
      if (s > top) { top = s; best = i; }
    });
    return best;
  }
  /* The same for a file that doesn't say how many lines a track has: are these the full subtitles after all? The first minutes tell. */
  function areFull(cues) {
    var a = Infinity, b = 0;
    cues.forEach(function (c) { a = Math.min(a, c.a); b = Math.max(b, c.b); });
    return cues.length > 40 && cues.length / (b - a) * 60 > 8;
  }

  /* ---- which video does each subtitle file belong to? -> { video url: [{url, lang, forced, sdh, note}] }
     Handles files next to the video, in a Subs folder, and in Subs/<name of the video>/. ---- */
  var SUBDIR = /^(subs?|subtitles?|subtitulos|sous[ ._\-]?titres|untertitel|legendas?)$/i;
  function matchSubs(files, subs) {
    var dirs = {}, out = {};
    var epKey = function (n) { var e = episodeOf(n); return e && e.season !== null ? e.season + 'x' + e.ep : ''; };
    files.forEach(function (f) { var k = (f.root || 0) + '|' + f.rel.join('/'); (dirs[k] = dirs[k] || []).push({ url: f.url, base: noExt(f.name).toLowerCase(), ep: epKey(noExt(f.name)) }); });
    subs.forEach(function (s) {
      var at = -1, base = noExt(s.name), low = base.toLowerCase(), hit = null, tail = base, whole = false;
      s.rel.forEach(function (d, i) { if (SUBDIR.test(d.trim())) at = i; });
      var vids = dirs[(s.root || 0) + '|' + (at < 0 ? s.rel : s.rel.slice(0, at)).join('/')] || [], own = at >= 0 ? s.rel[at + 1] : '';
      var pick = function (test) { var l = vids.filter(test); return l.length === 1 ? l[0] : null; };
      if (own) hit = pick(function (v) { return v.base === own.toLowerCase(); }) || (epKey(own) && pick(function (v) { return v.ep === epKey(own); }));
      if (!hit) {
        vids.forEach(function (v) { if ((low === v.base || (low.indexOf(v.base) === 0 && /[. _\-,\[(]/.test(low.charAt(v.base.length)))) && (!hit || v.base.length > hit.base.length)) hit = v; });
        if (hit) tail = base.slice(hit.base.length);
      }
      if (!hit && epKey(base)) { hit = pick(function (v) { return v.ep === epKey(base); }); whole = true; }
      if (!hit && vids.length === 1 && !(vids[0].ep && epKey(base) && epKey(base) !== vids[0].ep)) { hit = vids[0]; whole = at < 0; }
      if (hit) (out[hit.url] = out[hit.url] || []).push(Object.assign({ url: s.url }, subInfo(tail, whole)));
    });
    return out;
  }

  /* SubRip or WebVTT text -> [{a, b, text, top}], times in seconds. Goes by the time lines alone, so missing numbers or blank lines don't matter. */
  function parseSubs(t) {
    var re = /(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})[ \t]*-->[ \t]*(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})[^\n]*(?:\n|$)/g, marks = [], m, out = [];
    var sec = function (i) { return (+m[i] || 0) * 3600 + +m[i + 1] * 60 + +m[i + 2] + +(m[i + 3] + '00').slice(0, 3) / 1000; };
    t = t.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n');
    while ((m = re.exec(t))) marks.push({ a: sec(1), b: sec(5), at: m.index, from: re.lastIndex });
    marks.forEach(function (c, i) {
      var x = t.slice(c.from, i + 1 < marks.length ? marks[i + 1].at : t.length), y = x;
      if (i + 1 < marks.length) { y = x.replace(/\n[ \t]*\n[ \t]*[^\n]*\n?$/, ''); if (y === x) y = x.replace(/(^|\n)[ \t]*\d+[ \t]*\n?$/, ''); }      // the number of the next one
      var text = y.replace(/\{\\[^}]*\}/g, '').replace(/\\[Nn]/g, '\n').replace(/\\h/g, ' ').replace(/<(?!\/?[ibu]>)[^<>\n]*>/gi, '').replace(/<(?!\/?[ibu]>)/gi, '&lt;').trim();
      if (text && c.b > c.a) out.push({ a: c.a, b: c.b, text: text, top: /\{[^}]*\\an[789]/.test(y) });
    });
    return out;
  }

  /* changes when any file is added, removed, renamed or replaced; the order of the list doesn't matter */
  function signature(files) {
    var sum = 0;
    files.forEach(function (f) { var h = 5381, s = f.url + '|' + f.mtime + '|' + f.size + '|' + (f.root || 0); for (var i = 0; i < s.length; i++) h = (h * 33 ^ s.charCodeAt(i)) >>> 0; sum = (sum + h) >>> 0; });
    return files.length + ':' + sum;
  }

  return { parse: parse, normKey: normKey, fold: fold, flags: flags, langName: langName, lang2: lang2, lang: lang, subInfo: subInfo, foreignSubs: foreignSubs, areFull: areFull, matchSubs: matchSubs, parseSubs: parseSubs, signature: signature };
})();
