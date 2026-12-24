/* What file names mean.   node tests/names.js   (tests/run.sh runs everything) */
if (typeof require === 'function') { globalThis.print = console.log; (0, eval)(require('fs').readFileSync(require('path').join(__dirname, '../js/names.js'), 'utf8')); }
else load('js/names.js');
var ok = 0, bad = 0;
function eq(name, got, want) { if (JSON.stringify(got) === JSON.stringify(want)) ok++; else { bad++; print('  FAIL ' + name + '\n       got  ' + JSON.stringify(got) + '\n       want ' + JSON.stringify(want)); } }
function p(path, alone) { var a = path.split('/'), n = a.pop(), r = Names.parse({ name: n, rel: a }, alone); return r.kind === 'tv' ? [r.title, r.season, r.ep] : [r.title, r.year]; }
[ // path, expected, alone in its folder
  ['The.Simpsons.S05E03.1080p.BluRay.x265.mkv', ['The Simpsons', 5, 3]], ['House of the Dragon - S03E01 - Title.mkv', ['House of the Dragon', 3, 1]], ['Show S01 - E05.mkv', ['Show', 1, 5]], ['Show.S01.EP05.mkv', ['Show', 1, 5]],
  ['Show Season 3 Episode 5.mkv', ['Show', 3, 5]], ['Show/Season 2/Episode 7.mkv', ['Show', 2, 7]], ['Show/Season 2/E07.mkv', ['Show', 2, 7]], ['Show 1x05 Title.mkv', ['Show', 1, 5]], ['Show/Season 1/S01E01 - Pilot.mkv', ['Show', 1, 1]],
  ['Show/Specials/Show S00E02.mkv', ['Show', 0, 2]], ['Show/Specials/Episode 2.mkv', ['Show', 0, 2]], ['Show/S00E00 Unaired.mkv', ['Show', 0, 0]], ['Show.S01E01E02.mkv', ['Show', 1, 1]], ['Daily.S2023E105.mkv', ['Daily', 2023, 105]],
  ['1923.S01E01.2160p.mkv', ['1923', 1, 1]], ['1923/Season 1/1923.S01E01.mkv', ['1923', 1, 1]], ['1883.S01.1080p/1883.S01E02.mkv', ['1883', 1, 2]], ['24.S01E01.mkv', ['24', 1, 1]], ['The Bear (2022)/Season 03/The.Bear.S03E01.mkv', ['The Bear', 3, 1]],
  ['[Group] Frieren - 05 (1080p) [ABCD].mkv', ['Frieren', 1, 5]], ['Breaking.Bad.S01.Complete.1080p/S01E04.mkv', ['Breaking Bad', 1, 4]], ['Doctor.Who.2005.S01E01.mkv', ['Doctor Who', 1, 1]],
  ['Wall-E 4K.mkv', ['Wall-E', 0]], ['WALL-E.2008.2160p.mkv', ['WALL-E', 2008]], ['1917.2019.1080p.mkv', ['1917', 2019]], ['2012.2009.1080p.mkv', ['2012', 2009]], ['Blade.Runner.2049.2160p.mkv', ['Blade Runner 2049', 0]], ['Blade.Runner.2049.2017.2160p.mkv', ['Blade Runner 2049', 2017]],
  ['A.Complete.Unknown.2024.2160p.WEB-DL.mkv', ['A Complete Unknown', 2024]], ['A Complete Unknown (2024)/A Complete Unknown (2024).mkv', ['A Complete Unknown', 2024]], ['2001.A.Space.Odyssey.1968.UHD.mkv', ['2001 A Space Odyssey', 1968]],
  ['Heat (1995) [2017 Remaster].mkv', ['Heat', 1995]], ['The.Matrix.1999.2160p.UHD/mtrx-4k.mkv', ['The Matrix', 1999], true], ['The.Matrix.1999.2160p.UHD/other film.mkv', ['Other Film', 1999]], ['Movies 2020/Something.mkv', ['Something', 2020], true],
  ["Ocean's 11 (2001)/file.mkv", ["Ocean's 11", 2001], true], ['Ocean\'s Eleven.mkv', ["Ocean's Eleven", 0]], ['Movie.Title.HDRip.XviD.avi', ['Movie Title', 0]], ['Movie Title Extended Cut.mkv', ['Movie Title', 0]], ['Charlotte\'s Web 1973.mkv', ["Charlotte's Web", 1973]], ['Title.WEB.H264-GRP.mkv', ['Title', 0]],
  ['Брат.2.2000.mkv', ['Брат 2', 2000]], ['Amélie (2001).mkv', ['Amélie', 2001]], ['E.T. the Extra-Terrestrial (1982).mkv', ['E T the Extra-Terrestrial', 1982]], ['Se7en.1995.mkv', ['Se7en', 1995]], ['Apollo 13 (1995).mkv', ['Apollo 13', 1995]]
].forEach(function (t) { eq(t[0], p(t[0], t[2]), t[1]); });
eq('keys: accents', Names.normKey('Amélie'), Names.normKey('Amelie')); eq('keys: year titles differ', Names.normKey('1923') !== Names.normKey('1883') && Names.normKey('1923') !== '', true); eq('keys: other alphabets differ', Names.normKey('Брат') !== Names.normKey('Сталкер') && Names.normKey('Брат') !== '', true); eq('keys: & and year', Names.normKey('Law & Order (1990)'), 'lawandorder');
function fl(n) { return Names.flags(n).map(function (x) { return x[0]; }).join(','); }
eq('flags', [fl('X.2160p.DV.HDR10+.TrueHD.Atmos'), fl('X.HDRip.x264'), fl('X_4k_hdr'), fl('X.1080p.DTS-HD.MA'), fl('X.DVDRip'), fl('X.HDR10P.DDP5.1'), fl('Hundred.HDR.2160p')], ['4K,DOLBY VISION,HDR10+,ATMOS', '', '4K,HDR10', '1080p,DTS', '', 'HDR10+,DD+', '4K,HDR10']);
// subtitles
function v(path) { var a = path.split('/'), n = a.pop(); return { name: n, rel: a, url: path, root: 0 }; }
var files = ['R/Show.S01E01.1080p.mkv', 'R/Show.S01E02.1080p.mkv', 'Film (2020)/Film.2020.mkv', 'M/One.mkv', 'M/One Two.mkv', 'It (2017)/It.2017.mkv'].map(v);
var subs = ['R/Subs/Show.S01E01.1080p/10_fre,Français (Canada).srt', 'R/Subs/Show.S01E01.1080p/2_English.srt', 'R/Subs/Show.S01E02.1080p/3_eng,SDH.srt', 'R/Subs/Show.S01E02.1080p/4_spa,Español.srt', 'R/Show.S01E01.1080p.en.forced.srt', 'R/Show.s01e02.de.srt', 'Film (2020)/Subs/English.srt', 'Film (2020)/Subs/nl.srt', 'M/One.en.srt', 'M/One Two.en.hi.srt', 'M/other.srt', 'It (2017)/It.2017.srt', 'It (2017)/subs/2_ita.srt'].map(v);
var m = Names.matchSubs(files, subs), s = function (f) { return (m[f] || []).map(function (x) { return x.lang + (x.forced ? '+F' : '') + (x.sdh ? '+H' : '') + (x.note ? '(' + x.note + ')' : ''); }).join(' '); };
eq('subs', files.map(function (f) { return s(f.url); }), ['fre(Canada) eng eng+F', 'eng+H spa ger', 'eng dut', 'eng', 'eng+H', ' ita']);
eq('languages', [Names.langName('fra'), Names.langName('pt-BR'), Names.langName(''), Names.langName('xx'), Names.lang2('ger'), Names.lang2('eng')], ['French', 'Portuguese', 'Unknown', 'XX', 'de', 'en']);
var a = [{ url: 'a', mtime: 1, size: 1 }], b = [{ url: 'b', mtime: 1, size: 1 }]; eq('signature sees a rename', Names.signature(a) !== Names.signature(b), true);
// reading subtitle files
function ps(t) { return Names.parseSubs(t).map(function (c) { return [c.a, c.b, c.text, !!c.top]; }); }
eq('srt: Windows line ends, BOM, a text that is only a number', ps('\uFEFF1\r\n00:00:01,000 --> 00:00:02,500\r\n42\r\n\r\n2\r\n00:01:03,040 --> 00:01:04,000\r\nTwo\r\nlines\r\n'), [[1, 2.5, '42', false], [63.04, 64, 'Two\nlines', false]]);
eq('srt: no blank line between two', ps('1\n00:00:01,000 --> 00:00:02,000\nOne\n2\n00:00:03,000 --> 00:00:04,000\nTwo'), [[1, 2, 'One', false], [3, 4, 'Two', false]]);
eq('srt: blank line inside a text', ps('1\n00:00:01,000 --> 00:00:02,000\nOne\n\nmore\n\n2\n00:00:03,000 --> 00:00:04,000\nTwo\n\n\n'), [[1, 2, 'One\n\nmore', false], [3, 4, 'Two', false]]);
eq('vtt: header, voice, settings, no hours', ps('WEBVTT\n\nNOTE x\n\n00:01.000 --> 00:02.000 align:start line:0\n<v Bob>Hi <i>there</i></v>\n\n01:00:00.500 --> 01:00:01.000\nLater'), [[1, 2, 'Hi <i>there</i>', false], [3600.5, 3601, 'Later', false]]);
eq('codes: position, line break, colour, less-than', ps('1\n00:00:01,000 --> 00:00:02,000\n{\\an8}<font color="#ffff00">Up\\Nthere</font>\n\n2\n00:00:03,0 --> 00:00:04,50\n1 < 2 & {\\i1}so{\\i0}\n'), [[1, 2, 'Up\nthere', true], [3, 4.5, '1 &lt; 2 & so', false]]);
eq('empty and backwards ones are left out', ps('1\n00:00:01,000 --> 00:00:02,000\n\n2\n00:00:05,000 --> 00:00:04,000\nX\n\n3\n00:00:06,000 --> 00:00:07,000\nY\n'), [[6, 7, 'Y', false]]);
eq('not a subtitle file', [ps(''), ps('<html>nothing here</html>')], [[], []]);
var big = [], pad = function (n) { return (n < 10 ? '0' : '') + n; }; for (var i = 0; i < 6000; i++) big.push((i + 1) + '\n' + pad(Math.floor(i / 1200)) + ':' + pad(Math.floor(i / 20) % 60) + ':' + pad(i * 3 % 60) + ',000 --> ' + pad(Math.floor(i / 1200)) + ':' + pad(Math.floor(i / 20) % 60) + ':' + pad(i * 3 % 60) + ',900\n<i>Line ' + i + '</i> with some text\n');
var tm = Date.now(), n6 = Names.parseSubs(big.join('\n')).length; tm = Date.now() - tm; eq('6000 lines', n6, 6000); eq('and quickly', tm < 400, true); print('   6000 subtitle lines read in ' + tm + ' ms');
eq('fold', [Names.fold('Amélie'), Names.fold('ÉTÉ')].map(function (x) { return x.toLowerCase(); }), ['amelie', 'ete']);
eq('signature: order does not matter', Names.signature(a.concat(b)) === Names.signature(b.concat(a)), true);
/* ---- foreign lines ---- */
var F = function (list, heard, min) { return Names.foreignSubs(list, heard || 'en', min === undefined ? 40 : min); };
var full = { lang: 'eng', lines: 700 }, few = { lang: 'eng', forced: true, lines: 20 };
eq('foreign: the forced track in the language of the sound', F([full, { lang: 'por', forced: true, lines: 23 }, few]), 2);
eq('foreign: another language only (a real file: English sound, forced Portuguese)', F([full, { lang: 'por', forced: true, lines: 23 }]), -1);
eq('foreign: and with Portuguese sound', F([full, { lang: 'por', forced: true, lines: 23 }], 'pt'), 1);
eq('foreign: two-letter codes and regions', F([{ lang: 'en-US', forced: true, lines: 9 }]), 0);
eq('foreign: nothing forced', F([full, { lang: 'eng', sdh: true, lines: 740 }]), -1);
eq('foreign: no tracks at all', F([]), -1);
eq('foreign: full subtitles labelled forced, next to others', F([{ lang: 'eng', sdh: true, lines: 743 }, { lang: 'eng', forced: true, lines: 700 }]), -1);
eq('foreign: full subtitles labelled forced, the only ones', F([{ lang: 'eng', forced: true, lines: 700 }]), -1);
eq('foreign: a film mostly in another language', F([{ lang: 'eng', lines: 1500 }, { lang: 'eng', forced: true, lines: 900 }], 'en', 153), 1);
eq('foreign: the same without the full ones', F([{ lang: 'eng', forced: true, lines: 900 }], 'en', 153), 0);
eq('foreign: numbers not known', F([{ lang: 'eng' }, { lang: 'eng', forced: true }]), 1);
eq('foreign: length not known', [F([{ lang: 'eng', forced: true, lines: 30 }], 'en', 0), F([{ lang: 'eng', forced: true, lines: 900 }], 'en', 0)], [0, -1]);
eq('foreign: text before pictures, known language before unknown', [F([{ lang: 'eng', forced: true, pic: true, lines: 20 }, few]), F([{ lang: '', forced: true }, few]), F([{ lang: '', forced: true }, full])], [1, 1, 0]);
eq('foreign: set aside, or from the online search', F([{ lang: 'eng', forced: true, skip: true }, { lang: 'en', forced: true, kind: 'online' }]), -1);
var row = function (n, gap, from) { var o = []; for (var i = 0; i < n; i++) o.push({ a: (from || 0) + i * gap, b: (from || 0) + i * gap + 2 }); return o; };
eq('full after all? few lines, a talk of two minutes, five minutes without a break, spread out', [Names.areFull(row(10, 3)), Names.areFull(row(40, 3)), Names.areFull(row(100, 3)), Names.areFull(row(100, 30)), Names.areFull([])], [false, false, true, false, false]);
eq('full after all? read in two places', Names.areFull(row(30, 3).concat(row(30, 3, 2400))), false);
var I = function (s, w) { var x = Names.subInfo(s, w); return [x.lang, x.forced, x.sdh]; };
eq('labels', [I('Portuguese (Brazil) [Forced]'), I('English (Foreign Parts Only)'), I('Non-English Parts'), I('English [SDH]'), I('.en.forced'), I('.en.foreign'), I('English')],
  [['por', true, false], ['eng', true, false], ['eng', true, false], ['eng', false, true], ['eng', true, false], ['eng', true, false], ['eng', false, false]]);
eq('a film called Foreign is no label', [I('A.Foreign.Affair.en', true)[1], I('The.Foreigner.2017.en', true)[1], I('Foreign.2014.en', true)[1]], [false, false, false]);
/* ---- one file with several episodes ---- */
var T2 = function (n) { var r = Names.parse({ name: n, rel: [] }); return [r.title, r.season, r.ep, r.till || 0]; };
[['Show.S01E01E02.1080p.mkv', 2], ['Show.S01E01-E02.mkv', 2], ['Show S01E01-02 Title.mkv', 2], ['Show.S01E01.E02.720p.mkv', 2], ['Show - S01E01 - E02 - Title.mkv', 2], ['Show 1x01-02.mkv', 2], ['Show.1x01x02.mkv', 2], ['Show.S01E01E02E03.mkv', 3], ['Show.S01E01-E03.mkv', 3], ['Show.S01E01-EP02.mkv', 2], ['Show.S01E01&E02.mkv', 2], ['Show S01E01 + E02.mkv', 2],
  ['Show.S01E01.1080p.mkv', 0], ['Show.S01E01-1080p.mkv', 0], ['Show.S01E01-10bit.mkv', 0], ['Show.S01E01 - 12 Angry Men.mkv', 0], ['Show.S01E01-24.mkv', 0], ['Show.S01E01.02.mkv', 0], ['Show.S01E01.Eleven.mkv', 0], ['Show.S01E01-E01.mkv', 0], ['Show.S01E01.x265.mkv', 0], ['Show.S01E01x264.mkv', 0], ['Show.S01E01.E720.mkv', 0], ['Show.S01E01 2 Fast.mkv', 0]
].forEach(function (x) { eq('several episodes: ' + x[0], T2(x[0]), ['Show', 1, 1, x[1]]); });
eq('several: later numbers', [T2('The.Simpsons.S05E21E22.mkv'), T2('X.S10E99-E100.mkv')], [['The Simpsons', 5, 21, 22], ['X', 10, 99, 100]]);
print('names: ' + ok + ' passed, ' + bad + ' failed');
if (bad && typeof process === 'object') process.exitCode = 1;
