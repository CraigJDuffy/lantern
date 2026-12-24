/* Minimal WebDAV client: PROPFIND listing + recursive video scan, and deleting single files. */
var WebDAV = (function () {
  var cfg = { url: '', user: '', pass: '' };
  var VIDEO = /\.(mkv|mp4|m4v|mov|ts|m2ts|avi|webm)$/i;
  var SUBS = /\.(srt|vtt|ass|ssa)$/i;
  var SKIP = /^(\.|@eaDir|#recycle|lost\+found|(samples?|extras?|featurettes?|trailers?|interviews?|behind the scenes|deleted scenes)$)/i;
  var EXTRAS = /^extras$/i, EPISODE = /s\d{1,2}[ ._\-]?e\d/i;                   // "Extras" is also a show: in a folder of that name only episodes count
  var PROMO = /(^|[ ._\-\[(])sample([ ._\-\])]|$)|[ ._\-]trailer$/i;      // "…-sample.mkv", "…-trailer.mkv": only skipped when they are small
  var MAX_DEPTH = 6, AT_ONCE = 5;

  function configure(c) { cfg = c; }

  function base() {
    var u = (cfg.url || '').trim();
    return /\/$/.test(u) ? u : u + '/';
  }

  function authHeaders() {
    if (!cfg.user) return {};
    return { Authorization: 'Basic ' + btoa(unescape(encodeURIComponent(cfg.user + ':' + (cfg.pass || '')))) };
  }

  function plain(p) { p = p.replace(/\/+$/, ''); try { return decodeURIComponent(p); } catch (e) { return p; } }
  function fail(msg, status) { var e = new Error(msg); e.status = status || 0; return e; }

  /* One folder. Gives up after 20 s; a hiccup (no answer, or the server is busy) gets one more try. */
  function propfind(url, again) {
    var ctl = new AbortController(), timer = setTimeout(function () { ctl.abort(); }, 20000);
    var headers = Object.assign({ Depth: '1', 'Content-Type': 'application/xml' }, authHeaders());
    var body = '<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop>' +
      '<d:resourcetype/><d:getcontentlength/><d:getlastmodified/></d:prop></d:propfind>';
    return fetch(url, { method: 'PROPFIND', headers: headers, body: body, signal: ctl.signal }).then(function (r) {
      if (r.status === 401 || r.status === 403) throw fail('Wrong username or password (' + r.status + ')', r.status);
      if (r.status === 404) throw fail('Folder not found (404)', 404);
      if (r.status !== 207 && !r.ok) throw fail('Server answered HTTP ' + r.status, r.status);
      return r.text();
    }).then(function (xml) { clearTimeout(timer); return parse(xml, url); }, function (e) {
      clearTimeout(timer);
      if (again === false || (e.status && e.status < 500 && e.status !== 429)) throw e;
      return new Promise(function (ok) { setTimeout(ok, 1200); }).then(function () { return propfind(url, false); });
    });
  }

  function text(node, ns, tag) {
    var n = node.getElementsByTagNameNS(ns, tag)[0];
    return n ? n.textContent : '';
  }

  function parse(xml, url) {
    var doc = new DOMParser().parseFromString(xml, 'application/xml');
    var res = doc.getElementsByTagNameNS('DAV:', 'response');
    var self = plain(new URL(url).pathname);
    var out = [];
    for (var i = 0; i < res.length; i++) {
      var r = res[i], abs;
      try { abs = new URL(text(r, 'DAV:', 'href'), url); } catch (e) { continue; }      // one odd address must not cost the whole folder
      var path = plain(abs.pathname);
      if (path === self) continue;
      out.push({
        name: path.split('/').pop(), url: abs.href, dir: r.getElementsByTagNameNS('DAV:', 'collection').length > 0,
        size: parseInt(text(r, 'DAV:', 'getcontentlength'), 10) || 0,
        mtime: Date.parse(text(r, 'DAV:', 'getlastmodified')) || 0
      });
    }
    return out;
  }

  /* Library roots: optional comma/newline-separated sub-folders under the WebDAV URL. */
  function rootNames() { return String(cfg.folders || '').split(/[\n,;]+/).map(function (s) { return s.trim().replace(/^\/+|\/+$/g, ''); }).filter(Boolean); }
  /* Does the library reach this folder (counted from the top of the server)? null: yes. Otherwise the name to add to the folders for that, '' if it lies outside of the address. */
  function unread(folder) {
    var low = function (p) { return ('/' + p + '/').replace(/\/+/g, '/').toLowerCase(); }, names = rootNames(), want = low(folder), top;
    try { top = low(plain(new URL(base()).pathname)); } catch (e) { return null; }
    if ((names.length ? names : ['']).some(function (n) { return want.indexOf(low(top + '/' + n)) === 0; })) return null;
    return want.indexOf(top) === 0 && want !== top ? folder.replace(/^\/+|\/+$/g, '').slice(top.length - 1) : '';
  }
  function roots() {
    var list = rootNames();
    if (!list.length) return [base()];
    return list.map(function (f) { return base() + f.split('/').map(encodeURIComponent).join('/') + '/'; });
  }

  /* Collect all video and subtitle files, several folders at a time. `rel` = folder names between the library root and the file.
     A folder that can't be listed doesn't spoil the rest: it is reported in `problems` ({url, name, root, top, error}). */
  function scan(onProgress) {
    var files = [], subs = [], problems = [], names = rootNames(), active = 0;
    var todo = roots().map(function (r, i) { return { url: r, rel: [], ri: i, name: names[i] || '' }; });
    return new Promise(function (resolve) {
      function next() {
        while (active < AT_ONCE && todo.length) list(todo.shift());
        if (!active) resolve();
      }
      function list(d) {
        active++;
        propfind(d.url).then(function (entries) {
          entries.forEach(function (e) {
            if (e.dir) { if ((!SKIP.test(e.name) || EXTRAS.test(e.name)) && d.rel.length < MAX_DEPTH) todo.push({ url: e.url, rel: d.rel.concat(e.name), ri: d.ri, name: e.name }); }
            else if (d.rel.some(function (n) { return EXTRAS.test(n); }) && !EPISODE.test(e.name)) return;
            else if (SUBS.test(e.name)) subs.push({ name: e.name, url: e.url, rel: d.rel, root: d.ri });
            else if (VIDEO.test(e.name) && !(PROMO.test(e.name.replace(/\.[^.]+$/, '')) && e.size < 400e6)) {
              files.push({ name: e.name, url: e.url, size: e.size, mtime: e.mtime, rel: d.rel, root: d.ri });
            }
          });
        }).catch(function (e) { problems.push({ url: d.url, name: d.name, root: d.ri, top: !d.rel.length, error: e }); }).then(function () {
          active--; if (onProgress) onProgress(files.length); next();
        });
      }
      next();
    }).then(function () {
      var order = function (a, b) { return a.root - b.root || (a.url < b.url ? -1 : a.url > b.url ? 1 : 0); };      // folders answer in any order; the result shouldn't depend on it
      return { files: files.sort(order), subs: subs.sort(order), problems: problems, roots: roots().length };
    });
  }

  /* Delete one file; fine as well if it is gone already. Never a folder: those take everything in them along, seen or not. */
  function remove(url) {
    var name = plain(new URL(url).pathname), ctl = new AbortController(), timer = setTimeout(function () { ctl.abort(); }, 30000);
    if (/\/$/.test(url) || !(VIDEO.test(name) || SUBS.test(name))) return Promise.reject(fail('Not a video or subtitle file'));
    return fetch(url, { method: 'DELETE', headers: authHeaders(), signal: ctl.signal }).then(function (r) {
      clearTimeout(timer);
      if (r.status !== 404 && r.status !== 410 && (!r.ok || r.status === 207)) throw fail(r.status === 401 || r.status === 403 ? 'the server doesn’t allow it (HTTP ' + r.status + ')' : 'the server answered HTTP ' + r.status, r.status);
    }, function () { clearTimeout(timer); throw fail('no answer from the server'); });
  }

  /* <video> cannot send an Authorization header, so credentials ride in the URL. */
  function streamUrl(url) {
    if (!cfg.user) return url;
    var u = new URL(url);
    u.username = cfg.user;
    u.password = cfg.pass || '';
    return u.href;
  }

  return { configure: configure, scan: scan, remove: remove, streamUrl: streamUrl, authHeaders: authHeaders, plain: plain, rootNames: rootNames, unread: unread };
})();
