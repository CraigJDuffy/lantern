/* Lantern for Google TV: what only the TV itself can tell or do. This takes the place of the LG version's js/tv.js, and the rest of Lantern finds the same things in it.
   `LanternTV` is the app around this page (see app/src/main/java). What it has to say arrives in LanternNews(), the buttons of the remote in LanternKey(). */
var TV = (function () {
  'use strict';
  var N = window.LanternTV, HELPER = N.home();
  function no() { return Promise.reject(new Error('this TV doesn’t let apps do that')); }

  /* The helper is part of the app here (transcoder/server.py, in a process of its own): it finds the download link of a film, reads its details and its subtitles, and has the pages for the phone. */
  var starting = null;
  function up() {
    return new Promise(function (yes, not) {
      var t = setTimeout(function () { not(new Error('no answer')); }, 3000);
      fetch(HELPER + '/alive').then(function (r) { clearTimeout(t); if (r.ok) yes(HELPER); else not(new Error('HTTP ' + r.status)); }, function (e) { clearTimeout(t); not(e); });
    });
  }
  function start() {
    var end = Date.now() + 60000;
    N.helper();
    return new Promise(function (yes, not) {
      (function look() { up().then(yes, function (e) { if (Date.now() > end) not(e); else setTimeout(look, 250); }); })();
    });
  }
  function helper() {
    if (starting) return starting;
    var mine = starting = up().catch(start), over = function () { if (starting === mine) starting = null; };
    mine.then(over, over);
    return mine;
  }
  function helperText() { return helper().then(function () { return 'TV helper: on'; }, function (e) { return 'TV helper: doesn’t start (' + e.message + ')'; }); }

  /* What this TV and whatever is connected to it can show and play, as Android sees it: { picture: ['Dolby Vision', …], sound: ['Dolby Digital Plus', …], out: 'tv_speaker', name: 'HDMI eARC' } */
  function facts() { try { return JSON.parse(N.facts()); } catch (e) { return { picture: [], sound: [], out: '', name: '' }; } }
  function output() { return Promise.resolve(facts().out); }
  function outputName(v) { return v === 'tv_speaker' ? 'TV speakers' : facts().name; }
  function factsText() {
    var f = facts(); return 'This TV: ' + (f.picture.join(', ') || 'SDR') + (f.sound.length ? ' · passes on ' + f.sound.join(', ') : '')
      + (f.box && !f.rate ? ' · Films judder less with “Match content frame rate: Non-seamless”, in this box’s settings under Display & Sound' : '');
  }

  /* Android's player takes nearly every sound. What the TV or the receiver can't decode, Lantern decodes itself. */
  var SOUNDS = /^(eac3|ac3|aac|mp3|mp2|dts|truehd|mlp|flac|opus|vorbis|alac|pcm.*)$/;
  function takes(codec) { return SOUNDS.test(codec); }

  function trailer(key) { return N.trailer(key) ? Promise.resolve() : Promise.reject(new Error('no YouTube app')); }
  function powerOff() { N.leave(); return Promise.resolve(); }        // an app can't switch a Google TV off. It goes away, and the TV's own timer does the rest
  function cards(list, more) { N.cards(JSON.stringify(more || [])); return Promise.resolve(); }
  function wake(mac) { mac = String(mac).replace(/[^0-9a-f]/gi, ''); return mac.length === 12 && N.wake(mac) ? Promise.resolve() : Promise.reject(new Error('not sent')); }

  /* A box doesn't notice when somebody switches the TV off. It would go on with one episode after the other, all night long, and tick them off. So after three hours without a button Lantern asks first (see words.txt).
     since: when somebody last chose something to play, which may have been on the phone */
  var touched = Date.now();
  document.addEventListener('keydown', function () { touched = Date.now(); }, true);
  function alone(since) { return !!facts().box && Date.now() - Math.max(touched, since || 0) > 3 * 36e5; }

  window.webOS = { platformBack: function () { N.leave(); } };
  window.PalmSystem = { launchParams: N.wanted() };                    // opened with a card on the home screen? See launched() in app.js

  return { google: true, HELPER: HELPER, helper: helper, helperText: helperText, addressOf: function () { return Promise.resolve(''); }, ready: function () { return Promise.resolve(false); }, can: function (what) { return /^(skips|wake|sonos)$/.test(what); },
    output: output, setOutput: no, outputName: outputName, enabler: function () { return Promise.resolve(null); }, known: function () { return null; }, enablerText: factsText, takes: takes,
    sound: function () { return Promise.resolve({ dts: true, truehd: true }); }, picture: no, setPicture: no, pictureName: String, rangeName: String, trailer: trailer, screenOff: no, powerOff: powerOff, cards: cards, APP: '', wake: wake, alone: alone };
})();

/* ---------- the film ----------
   It isn't played by this page but by Android's own player, on a layer behind it: only that has Dolby Vision, HDR10+, Atmos and every track of an MKV. This element stands in for the page's <video>
   and behaves like one, as far as Lantern needs it. */
(function () {
  'use strict';
  var N = window.LanternTV, old = document.getElementById('video'), v = document.createElement('div'), box = document.createElement('div');
  v.id = 'video'; box.id = 'cues'; old.parentNode.replaceChild(v, old); v.parentNode.insertBefore(box, v.nextSibling);
  var s = { no: 0 }, paused = true, track = null, hint = {};
  function clear() { s = { no: s.no + 1, open: false, first: false, pos: 0, at: 0, runs: false, dur: NaN, buf: 0, w: 0, h: 0, to: -1, over: false, err: null, audio: [], on: -1, shown: 0, dropped: 0, more: {} }; }
  clear();
  function place() { return s.to >= 0 ? s.to : s.pos + (s.runs ? (performance.now() - s.at) / 1000 : 0); }
  function say(type) { v.dispatchEvent(new Event(type)); }
  function soon(type) { var no = s.no; setTimeout(function () { if (no === s.no) say(type); }, 0); }
  function prop(name, get, set) { Object.defineProperty(v, name, { get: get, set: set || function () {} }); }

  /* before a new film: where it is to begin, with which sound track, how many pictures a second it has and what it is called */
  v.hint = function (h) { hint = h || {}; };
  function open() {
    clear(); s.pos = hint.at || 0; look();
    v.classList.add('dark');                                           // until there is a picture
    var u = v.getAttribute('src'), m = /^http:\/\/127\.0\.0\.1:\d+\/pass\?src=(.+)$/.exec(u);
    N.open(s.no, m ? decodeURIComponent(m[1]) : u, JSON.stringify(hint));       // a server with a login: the helper offers to log in there, but this player can do that itself
  }
  prop('src', function () { return v.getAttribute('src') || ''; }, function (u) { v.setAttribute('src', u); open(); });
  v.load = function () { if (v.getAttribute('src')) { open(); return; } clear(); paused = true; look(); N.close(); };
  v.play = function () { if (paused) { paused = false; soon('play'); } N.play(); return Promise.resolve(); };
  v.pause = function () { if (!paused) { paused = true; soon('pause'); } if (s.runs) { s.pos = place(); s.runs = false; } N.pause(); };
  prop('paused', function () { return paused; });
  prop('currentTime', place, function (t) {
    if (!v.getAttribute('src')) return;
    t = Math.max(0, s.dur > 0 ? Math.min(t, s.dur) : t);
    if (s.first && Math.abs(t - s.pos) < 1) return;                    // it has begun there already
    s.to = t; s.over = false; soon('seeking'); look(); N.seek(Math.round(t * 1000));
  });
  prop('seeking', function () { return s.to >= 0; });
  prop('ended', function () { return s.over; });
  prop('duration', function () { return s.dur; });
  prop('videoWidth', function () { return s.w; }); prop('videoHeight', function () { return s.h; });
  prop('error', function () { return s.err; });
  prop('playbackRate', function () { return 1; });
  prop('seekable', function () { return { length: s.open && s.dur > 0 ? 1 : 0, start: function () { return 0; }, end: function () { return s.dur; } }; });
  prop('buffered', function () { return { length: s.open ? 1 : 0, start: function () { return 0; }, end: function () { return Math.max(s.buf, place()); } }; });
  prop('audioTracks', function () { return s.audio; });
  prop('textTracks', function () { return []; });
  prop('facts', function () { return s.more; });                       // for the stats: which decoder, and what goes to the speakers
  v.getVideoPlaybackQuality = function () { return { totalVideoFrames: s.shown, droppedVideoFrames: s.dropped, corruptedVideoFrames: 0 }; };

  function sounds(list, on) {
    s.on = on;
    s.audio = list.map(function (a, i) {
      return Object.defineProperty({ language: a.lang, label: a.label }, 'enabled', { get: function () { return s.on === i; }, set: function (yes) { if (yes && s.on !== i) { s.on = i; N.audio(i); } } });
    });
  }
  /* News of the player. Every one says where the film is and whether it is moving; what belongs to a film that isn't open any more is dropped. */
  function news(n) {
    if (n.no !== s.no) return;
    var what = n.what;
    if (n.dur > 0) s.dur = n.dur;
    if (n.w) { s.w = n.w; s.h = n.h; }
    if (n.buf != null) s.buf = n.buf;
    if (n.shown != null) { s.shown = n.shown; s.dropped = n.dropped; }
    if (n.more) s.more = n.more;
    if (n.audio) sounds(n.audio, n.on);
    if (n.pos != null && (s.to < 0 || what === 'jumped')) { s.pos = n.pos; s.at = performance.now(); s.runs = !!n.runs && !paused; if (what === 'jumped') s.to = -1; }
    if (what === 'meta' && !s.open) { s.open = s.first = true; say('loadedmetadata'); s.first = false; say('canplay'); }
    else if (what === 'jumped') { say('seeked'); say('timeupdate'); }
    else if (what === 'first') v.classList.remove('dark');
    else if (what === 'time') say('timeupdate');
    else if (what === 'wait') say('waiting');
    else if (what === 'go') { say('canplay'); if (n.runs) say('playing'); }
    else if (what === 'paused' && paused !== n.paused) { paused = n.paused; if (paused) s.runs = false; say(paused ? 'pause' : 'play'); }          // by the TV: another app wants to be heard, or somebody said "pause"
    else if (what === 'end') { s.runs = false; s.over = true; say('timeupdate'); say('ended'); }
    else if (what === 'error') { s.runs = false; s.err = { code: n.code, message: n.text }; say('error'); }
    look();
  }

  /* ---- the lines of the subtitles ---- */
  function Lines() { var mode = 'disabled'; this.cues = []; this.activeCues = []; this.oncuechange = null; Object.defineProperty(this, 'mode', { get: function () { return mode; }, set: function (m) { if (m !== mode) { mode = m; later(); } } }); }
  Lines.prototype.addCue = function (c) { this.cues.push(c); later(); };
  Lines.prototype.removeCue = function (c) { var i = this.cues.indexOf(c); if (i >= 0) this.cues.splice(i, 1); later(); };
  v.addTextTrack = function () { track = new Lines(); return track; };
  var timer = null, asked = false, drawn = '';
  function later() { if (asked) return; asked = true; Promise.resolve().then(function () { asked = false; look(); }); }
  function look() {                                                    // which are on right now, and when does that change?
    clearTimeout(timer);
    if (!track) return;
    var t = place(), on = [], next = Infinity, was = track.activeCues;
    if (track.mode !== 'disabled' && s.open) track.cues.forEach(function (c) {
      if (c.startTime <= t && t < c.endTime) { on.push(c); next = Math.min(next, c.endTime); } else if (c.startTime > t) next = Math.min(next, c.startTime);
    });
    on.sort(function (a, b) { return a.startTime - b.startTime; });
    track.activeCues = on;
    if (on.length !== was.length || on.some(function (c, i) { return c !== was[i]; })) { if (track.oncuechange) track.oncuechange(); }
    draw(track.mode === 'showing' ? on : []);
    if (s.runs && next < Infinity) timer = setTimeout(look, Math.max(15, Math.min(2000, (next - t) * 1000)));
  }
  function draw(list) {
    var sig = list.map(function (c) { return c.startTime + c.text; }).join('\n');
    if (sig === drawn) return;
    drawn = sig; box.textContent = '';
    list.forEach(function (c) {
      var p = document.createElement('p'), x = document.createElement('span');
      if (!c.snapToLines) p.className = 'top';
      x.appendChild(c.getCueAsHTML()); p.appendChild(x); box.appendChild(p);
    });
  }

  /* While the player is on the screen the page is made of glass. */
  var screen_ = document.getElementById('s-player'), glass = function () { var on = !screen_.classList.contains('hidden'); document.documentElement.classList.toggle('film', on); N.watching(on); };
  new MutationObserver(glass).observe(screen_, { attributes: true, attributeFilter: ['class'] }); glass();

  /* ---- the keyboard on the screen ---- */
  var up = false, shift = 0;
  function lift() {                                                    // the field that is being filled in must not be behind it
    var a = document.activeElement, scr = a && a.closest && a.closest('.screen'), y;
    document.querySelectorAll('.screen').forEach(function (x) { if (x !== scr || !up) x.style.transform = ''; });
    if (!up || !scr || a.tagName !== 'INPUT') { shift = 0; return; }
    y = a.getBoundingClientRect().bottom + shift; shift = Math.max(0, y - innerHeight * 0.5);
    scr.style.transform = shift ? 'translateY(' + -shift + 'px)' : '';
  }
  var typing = false;
  function tell() { var a = document.activeElement, on = !!a && a.tagName === 'INPUT' && !a.readOnly; if (on !== typing) { typing = on; N.typing(on); } lift(); }
  ['focusin', 'focusout'].forEach(function (x) { document.addEventListener(x, function () { setTimeout(tell, 0); }); });
  new MutationObserver(tell).observe(document.body, { subtree: true, attributes: true, attributeFilter: ['readonly'] });
  document.querySelectorAll('input').forEach(function (i) { i.setAttribute('enterkeyhint', /^(q|p-q)$/.test(i.id) ? 'search' : 'done'); i.setAttribute('autocapitalize', 'none'); i.setAttribute('spellcheck', 'false'); });

  window.LanternNews = function (what, x) {
    if (what === 'film') news(x);
    else if (what === 'keyboard') { up = !!x; document.dispatchEvent(new CustomEvent('keyboardStateChange', { detail: { visibility: up } })); lift(); }
    else if (what === 'wanted') document.dispatchEvent(new CustomEvent('webOSRelaunch', { detail: x }));
  };

  /* ---------- the remote ----------
     Android's key codes, as the ones Lantern knows from the LG. Remotes for Google TV often have neither coloured buttons nor CH▲ and CH▼. So OK can be held down as well: on an episode for what can be
     done with it, during a film for "What did they say?". */
  var KEYS = { 19: 38, 20: 40, 21: 37, 22: 39, 23: 13, 66: 13, 160: 13, 96: 13, 4: 461, 111: 461, 97: 461, 126: 415, 127: 19, 86: 413, 90: 417, 89: 412, 87: 33, 88: 34, 166: 33, 167: 34, 92: 33, 93: 34,
    183: 403, 184: 404, 185: 405, 186: 406, 165: 457, 82: 93 };
  function press(k, again) {
    var e = new Event('keydown', { bubbles: true, cancelable: true }); e.keyCode = k; Object.defineProperty(e, 'repeat', { value: !!again });
    (document.activeElement || document.body).dispatchEvent(e);
  }
  function hidden(id) { return document.getElementById(id).classList.contains('hidden'); }
  function held() {                                                    // what it means to hold OK here; 0: nothing
    if (!hidden('night')) return 0;
    if (!hidden('s-player')) return hidden('panel') && hidden('msg') && hidden('scrub') ? 406 : 0;
    var a = document.activeElement; return hidden('ask') && a && a.classList && a.classList.contains('epc') ? 93 : 0;
  }
  var wait = null;                                                     // OK is down, and it isn't clear yet how it is meant
  /* A button that is held down says so twenty times a second. That is more than a small box can draw, and it would go on moving long after the button was let go: so what comes too early doesn't count. */
  var busy = false;
  function move(k, again) { if (again && busy) return; busy = true; press(k, again); requestAnimationFrame(function () { setTimeout(function () { busy = false; }, 0); }); }
  window.LanternKey = function (code, down, again) {
    var k = KEYS[code], h;
    if (code === 85 || code === 79) { if (down && !again) press(!hidden('s-player') && !paused ? 19 : 415); return; }           // one button for both
    if (!k) return;
    if (k !== 13) { if (wait) { clearTimeout(wait); wait = null; } if (down) move(k, again); return; }
    if (!down) { if (wait) { clearTimeout(wait); wait = null; press(13); } return; }
    if (again) return;
    h = held(); if (!h) { press(13); return; }
    clearTimeout(wait); wait = setTimeout(function () { wait = null; press(h); }, 550);
  };
})();
