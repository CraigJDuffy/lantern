/* What only the TV itself can tell or do, over webOS's message bus ("luna"). In a browser, or on a TV that refuses, the answer is simply "no idea". */
var TV = (function () {
  'use strict';
  var EXEC = 'luna://org.webosbrew.hbchannel.service/exec', SETTINGS = 'luna://com.webos.settingsservice/',
    ENABLER = 'luna://io.github.josippapez.dtsenabler.service/status', SCREEN_OFF = 'luna://com.webos.service.tvpower/power/turnOffScreen',
    POWER_OFF = 'luna://com.webos.service.tvpower/power/powerOff', CONTENTS = 'luna://com.webos.applicationManager/setContents', LAUNCH = 'luna://com.webos.applicationManager/launch', APPS = 'luna://com.webos.applicationManager/listApps', APP = 'io.github.craigjduffy.lantern';

  /* One question, one answer. Rejects when nobody answers in time, the service doesn't exist, or it refuses. */
  function ask(uri, params, ms) {
    return new Promise(function (yes, no) {
      if (!window.PalmServiceBridge) { no(new Error('not on a TV')); return; }
      var b = new PalmServiceBridge(), t = setTimeout(function () { end(no, new Error('no answer')); }, ms || 3000);
      function end(f, x) { if (!b) return; b = null; clearTimeout(t); f(x); }                       // held on to until then: a bridge nobody holds may never answer
      b.onservicecallback = function (m) {
        var j = null; try { j = JSON.parse(m); } catch (e) {}
        if (!j || j.returnValue === false || j.errorCode) end(no, new Error((j && (j.errorText || 'error ' + j.errorCode)) || 'unreadable answer')); else end(yes, j);
      };
      try { b.call(uri, JSON.stringify(params || {})); } catch (e) { end(no, e); }
    });
  }

  /* What an app may not ask itself goes through the Homebrew Channel, which runs commands as root. They are all fixed ones of Lantern's own. */
  var works = false;
  function root(cmd, ms) { return ask(EXEC, { command: cmd }, (ms || 5000) + 1500).then(function (j) { works = true; return j.stdoutString || ''; }); }
  function quote(s) { return "'" + String(s).replace(/'/g, "'\\''") + "'"; }
  function luna(uri, params, ms) {
    ms = ms || 5000;
    return root('luna-send -n 1 -w ' + ms + ' ' + quote(uri) + ' ' + quote(JSON.stringify(params || {})), ms).then(function (text) {
      var j = null, e; try { j = JSON.parse(/^\{.*\}\s*$/m.exec(text)[0]); } catch (x) {}                 // luna-send may print complaints of its own first
      if (j && j.returnValue !== false) return j;
      e = new Error((j && j.errorText) || 'no answer'); e.said = !!j; throw e;                       // said: it is that service's own answer
    });
  }
  /* Is there such a way on this TV? */
  function ready() { return works ? Promise.resolve(true) : root('true').then(function () { return true; }, function () { return false; }); }

  /* Where the sound goes: "tv_speaker", "external_arc" … or "" */
  var out = '';
  function output(ms) {
    return ask(SETTINGS + 'getSystemSettings', { category: 'sound', keys: ['soundOutput'] }, ms || 1500)
      .then(function (j) { out = (j.settings && j.settings.soundOutput) || ''; return out; }, function () { return out; });
  }
  function setOutput(v) { return luna(SETTINGS + 'setSystemSettings', { category: 'sound', settings: { soundOutput: v } }).then(function () { out = v; }); }
  var OUT = { tv_speaker: 'TV speakers', external_arc: 'HDMI ARC / eARC', external_optical: 'Optical', external_speaker: 'Optical', tv_external_speaker: 'TV speakers + optical', headphone: 'Headphones',
    lineout: 'Line out', bt_soundbar: 'Bluetooth', tv_speaker_headphone: 'TV speakers + headphones', soundbar: 'Soundbar' };
  function outputName(v) { v = v || out; return OUT[v] || v.replace(/_/g, ' '); }

  /* DTS Enabler is a homebrew app that gives the TV back DTS and TrueHD, and Dolby Vision profile 7. What of it is on right now?
     there: true, false (not installed) or null (it can't be asked). full: a soundbar or receiver gets more than stereo out of it.
     Its answer takes a few seconds, so it is asked for ahead of time and remembered. */
  var state = null, asking = null;
  function understood(j) {
    var dts = j.dtsActive !== undefined ? j.dtsActive : j.active, hd = j.truehdActive !== undefined ? j.truehdActive : j.c1TrueHdReady;
    return { there: true, dts: !!dts, truehd: !!hd, p7: !!j.p7DolbyVision && !j.dvHdr10Requested, soon: !!j.bootPending,
      full: { dts: !!(j.multichToReceiver || j.passthroughToReceiver), truehd: !!j.multichToReceiver } };
  }
  function enabler(fresh) {
    if (!fresh && state && Date.now() - state.at < (state.soon ? 20000 : 6e5)) return Promise.resolve(state);
    if (!asking) asking = luna(ENABLER, {}, 20000).then(understood, function (e) {
      return { there: e.said && /not exist|not found|unknown service|not running/i.test(e.message) ? false : null, why: e.message };
    }).then(function (s) { s.at = Date.now(); state = s; asking = null; return s; });
    return asking;
  }

  /* Which of these two sounds the TV should play by itself. Decoded sound reaches a soundbar or receiver in stereo only, unless DTS Enabler is set
     to send 5.1 or the DTS itself; the helper's Dolby 5.1 is better then. */
  function plays(s, to) {
    var own = to === 'tv_speaker';
    if (!s || s.there == null) return { dts: own, truehd: own };                                     // can't tell: take it that it is on
    if (!s.there) return { dts: false, truehd: false };
    return { dts: s.dts && (own || s.full.dts), truehd: s.truehd && (own || s.full.truehd) };
  }
  /* The same for right now, waiting no longer than this for DTS Enabler. Its last answer will do, however old: a visit to that app makes Lantern ask again. */
  function sound(ms) {
    var late = new Promise(function (r) { setTimeout(function () { r(state); }, ms); });
    var known = asking || (state && !state.soon ? Promise.resolve(state) : enabler());
    return Promise.all([output(ms), Promise.race([known, late])]).then(function (x) { return plays(x[1], x[0]); });
  }
  /* One line for the settings page. */
  function enablerText(s) {
    if (!s || s.there == null) return '';
    if (!s.there) return 'DTS Enabler: not installed';
    var on = [s.dts ? 'DTS' : '', s.truehd ? 'TrueHD' : '', s.p7 ? 'Dolby Vision profile 7' : ''].filter(Boolean);
    return 'DTS Enabler: ' + (on.length ? 'on (' + on.join(', ') + ')' : s.soon ? 'starting…' : 'off');
  }

  /* The picture mode. The TV keeps one for each kind of picture (SDR, HDR, Dolby Vision) and only lets you change the one that is on the screen right now.
     -> { range: 'sdr', 'hdr' or 'dolbyHdr', mode: 'cinema', list: [what there is to choose from] } */
  function picture() {
    return Promise.all([luna(SETTINGS + 'getSystemSettings', { category: 'picture', keys: ['pictureMode'] }), luna(SETTINGS + 'getSystemSettingValues', { category: 'picture', key: 'pictureMode' })]).then(function (x) {
      return { range: (x[0].dimension || {}).dynamicRange || 'sdr', mode: x[0].settings.pictureMode,
        list: ((x[1].values || {}).arrayExt || []).filter(function (v) { return v.visible && v.active && !/game/i.test(v.value); }).map(function (v) { return v.value; }) };
    });
  }
  function setPicture(mode) { return luna(SETTINGS + 'setSystemSettings', { category: 'picture', settings: { pictureMode: mode } }); }
  var PIC = { personalized: 'Personalised', vivid: 'Vivid', normal: 'Standard', standard: 'Standard', eco: 'Auto power save', cinema: 'Cinema', cinemabright: 'Cinema Home', sports: 'Sports',
    filmmaker: 'Filmmaker', expert1: 'Expert, bright room', expert2: 'Expert, dark room', photo: 'Photo' };
  function pictureName(m) { return PIC[m.replace(/^(dolbyHdr|technicolorHdr|hdr|hlg)/, '').toLowerCase()] || m; }
  function rangeName(r) { return { sdr: 'SDR', hdr: 'HDR', dolbyHdr: 'Dolby Vision' }[r] || r; }

  /* A trailer, in the TV's own YouTube app or, if that isn't there, in a homebrew one that stands in for it. Those say so themselves: "dialAppName". */
  var tube = 'youtube.leanback.v4';
  function trailer(key) {
    if (!window.PalmServiceBridge) { window.open('https://www.youtube.com/watch?v=' + key); return Promise.resolve(); }
    function open() {
      var p = { id: tube, params: { contentTarget: 'https://www.youtube.com/tv?v=' + key } };
      return ask(LAUNCH, p, 6000).catch(function () { return luna(LAUNCH, p); });
    }
    return open().catch(function (e) {
      return luna(APPS, { properties: ['id', 'dialAppName'] }).then(function (j) {
        var other = (j.apps || []).filter(function (a) { return a.dialAppName === 'YouTube' && a.id !== tube; })[0]; if (!other) throw e;
        tube = other.id; return open();
      });
    });
  }
  function screenOff() { return luna(SCREEN_OFF, { standbyMode: 'active' }); }
  function powerOff() { return luna(POWER_OFF, { reason: 'remoteKey' }); }

  /* Titles for the TV's home screen. webOS keeps a list for every app; a home screen that shows them as cards opens the app with the card's `contentTarget`. */
  function cards(list) {
    var p = { launchPointId: APP + '_default', contents: list };
    return ask(CONTENTS, p, 4000).catch(function () { return luna(CONTENTS, p); });
  }

  /* Wakes a computer: a packet with its network address sixteen times over, to everybody at home. */
  function wake(mac) {
    mac = String(mac).replace(/[^0-9a-f]/gi, '');
    if (mac.length !== 12) return Promise.reject(new Error('no address'));
    return root("python3 -c \"import socket; s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1); " +
      "[s.sendto(b'\\xff' * 6 + bytes.fromhex('" + mac + "') * 16, ('255.255.255.255', 9)) for i in range(3)]; print('sent')\"").then(function (t) { if (!/sent/.test(t)) throw new Error('not sent'); });
  }

  /* The hardware address of a computer at home that has just answered: the TV's own network code knows it. -> '' if not */
  function addressOf(host) {
    return root("python3 -c \"import socket; ip = socket.gethostbyname('" + String(host).replace(/[^\w.-]/g, '') + "'); print(next((x.split()[3] for x in open('/proc/net/arp') if x.split()[0] == ip), ''))\"").then(function (t) {
      var m = /\b[0-9a-f]{2}(:[0-9a-f]{2}){5}\b/i.exec(t); return m && !/^00(:00)+$/.test(m[0]) ? m[0].toLowerCase() : '';
    });
  }

  /* The TV's own small helper (helper/server.py in Lantern's folder): it finds the download link of a film, reads its details and its subtitles, so that watching doesn't need the Mac.
     Started when it is needed; it ends by itself half an hour after the last question. */
  var HELPER = 'http://127.0.0.1:8766', HOME = '/media/developer/lantern', starting = null, dead = 0, failures = 0, why = '';
  function folder() { return /^file:/.test(location.href) ? decodeURIComponent(location.pathname).replace(/\/[^\/]*$/, '') : '/media/developer/apps/usr/palm/applications/io.github.craigjduffy.lantern'; }
  function up() {
    return new Promise(function (yes, no) {
      var t = setTimeout(function () { no(new Error('no answer')); }, 3000);
      fetch(HELPER + '/alive').then(function (r) { clearTimeout(t); if (r.ok) yes(HELPER); else no(new Error('HTTP ' + r.status)); }, function (e) { clearTimeout(t); no(e); });
    });
  }
  /* What counts is whether it can be heard: the TV's answer to the start command can get lost, and the command fails if there is one already that was only slow to answer. */
  function start() {
    var said, end = Date.now() + 17000;                       // said: nothing yet, '' when the command went well, else what was wrong
    root('HOME=' + HOME + ' LANTERN_TMP=' + HOME + '/tmp python3 -BEs ' + quote(folder() + '/helper/server.py') + ' 8766 --tv', 15000)
      .then(function () { said = ''; end = Date.now() + 5000; }, function (e) { said = String(e.message || e).trim().split('\n').pop().slice(0, 90) || 'error'; });
    return new Promise(function (yes, no) {
      (function look() {
        var last = !!said || Date.now() > end;
        up().then(yes, function () { if (last) no(new Error(said || 'no answer')); else setTimeout(look, 250); });
      })();
    });
  }
  function helper() {                                        // -> its address, once it answers. A TV on which it can't be started isn't asked again for a while
    if (starting) return starting;
    if (dead && Date.now() - dead < (failures > 1 ? 6e5 : 3e4)) return Promise.reject(new Error(why));
    var mine = starting = up().catch(start).then(function (x) { dead = failures = 0; return x; }, function (e) { dead = Date.now(); failures++; why = e.message; throw e; });
    function over() { if (starting === mine) starting = null; }
    mine.then(over, over);
    return mine;
  }
  /* One line for the settings page; none on a TV without the Homebrew Channel. */
  function helperText() {
    return helper().then(function () { return 'TV helper: on'; }, function (e) { return ready().then(function (ok) { return ok ? 'TV helper: doesn’t start (' + e.message + ')' : ''; }); });
  }

  return { HELPER: HELPER, helper: helper, helperText: helperText, addressOf: addressOf, ask: ask, ready: ready, can: function () { return works; }, output: output, setOutput: setOutput, outputName: outputName, enabler: enabler, known: function () { return state; }, plays: plays, sound: sound,
    enablerText: enablerText, picture: picture, setPicture: setPicture, pictureName: pictureName, rangeName: rangeName, trailer: trailer, screenOff: screenOff, powerOff: powerOff, cards: cards, APP: APP, wake: wake };
})();
