#!/usr/bin/env python3
"""Lantern's helper: turns an MKV on your WebDAV server into an HLS stream the TV can play.

Video is always copied untouched (4K / HDR10 / Dolby Vision preserved, and it is fast).
Audio is copied too when the TV can play it (E-AC3 incl. Atmos, AC3, AAC); only DTS / TrueHD get
converted to E-AC3 (Dolby Digital Plus), preferring an existing E-AC3 track in the file.
Requires ffmpeg + ffprobe on the machine running this.   Usage: python3 server.py [port]

With --tv it is the small helper inside the app's own folder on the TV (rooted TVs only), for when the Mac is away. There is no FFmpeg there:
light.py reads the films instead, and converting, seek pictures and looking for intros stay the Mac's job.
"""
import array, atexit, base64, collections, datetime, fcntl, hashlib, http.client, io, itertools, json, math, operator, os, pwd, queue, re, shutil, signal, socket, socketserver, ssl, struct, subprocess, sys, tempfile, threading, time, unicodedata, urllib.parse as _up, urllib.request, uuid, zipfile, zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, urljoin, quote, unquote, parse_qs

# Runs on Python 3.9 and later: install.sh prefers Homebrew's Python but falls back to the one that comes with macOS.
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
ON_TV = '--tv' in sys.argv
if ON_TV: import light, phone
DOOR = os.environ.get('LANTERN_DOOR', '')      # it runs inside Lantern's app for Google TV, see googletv/python/start.py: every address begins with this word, which only the app knows
ROOT = os.environ.get('LANTERN_TMP') or os.path.join(tempfile.gettempdir(), 'lantern-work')
SESSIONS = {}        # id -> {proc, dir, info, client, seen}
MIME = {'.m3u8': 'application/vnd.apple.mpegurl', '.m4s': 'video/iso.segment', '.mp4': 'video/mp4', '.ts': 'video/mp2t'}


SUPPORTED_AUDIO = ('eac3', 'ac3', 'aac', 'mp3')
VERSION = '1.0.1'
AGENT = 'Lantern/' + VERSION


class BadSource(Exception):
    """A request that can't be served. `code` lets the TV app tell the cases apart."""
    code, status = 'bad', 400


class NeedsMac(BadSource):
    code, status = 'mac', 501


class SourceError(BadSource):
    """The server that holds the file said no, or nothing at all."""
    def __init__(self, code, text):
        super().__init__(text); self.code, self.status = code, 502


def redact(text):
    """ffmpeg's messages quote the link it was given, and that link holds a login or a token."""
    return re.sub(r'https?://\S+', '<link>', text or '')


def safe_name(x):
    """Client-supplied names end up in cache file names: letters, digits, dot, dash, underscore only."""
    if not re.match(r'^[A-Za-z0-9._-]{1,80}$', x or '') or '..' in x:
        raise BadSource('bad name')
    return x


def check_src(src):
    u = urlparse(src)
    if u.scheme not in ('http', 'https') or not u.hostname:
        raise BadSource('only http(s) sources are allowed')
    return src


def read_bytes(path):
    with open(path, 'rb') as f:
        return f.read()


def _read_json(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path, obj):
    """All or nothing: a reader never sees a half-written file."""
    tmp = '%s.%d.tmp' % (path, threading.get_ident())
    try:
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(obj, f)
        os.replace(tmp, path)
    except OSError:                                            # the disk is full
        try: os.remove(tmp)
        except OSError: pass
        raise


PROTO = ['-protocol_whitelist', 'http,https,tcp,tls,crypto']      # ffmpeg/ffprobe may only speak these (no file:, concat:, etc.)
STEADY = PROTO + ['-reconnect', '1', '-reconnect_delay_max', '15']      # for long reads: without this a short dropout is the end of the file for ffmpeg


def cut_short(messages):
    """ffmpeg calls it a success even if the connection broke off in the middle of the file; only its messages tell."""
    return b'Error during demuxing' in messages


def _open(src, headers=None):
    """GET that follows redirects (put.io's WebDAV answers with a 302 to a direct link) and shows the login to the first host only.
    -> (final url, response, connection); nothing of the body has been read yet."""
    check_src(src)
    u = urlparse(src)
    user, pw = unquote(u.username or ''), unquote(u.password or '')
    base = u._replace(netloc=u.hostname + (':%d' % u.port if u.port else '')).geturl()
    cur, auth = base, True
    for _ in range(6):
        pu = urlparse(cur)
        conn = (http.client.HTTPSConnection(pu.hostname, pu.port or 443, timeout=30, context=ssl.create_default_context())
                if pu.scheme == 'https' else http.client.HTTPConnection(pu.hostname, pu.port or 80, timeout=30))
        h = dict(headers or {})
        if auth and user:
            h['Authorization'] = 'Basic ' + base64.b64encode(('%s:%s' % (user, pw)).encode()).decode()
        try:
            conn.request('GET', pu.path + ('?' + pu.query if pu.query else ''), headers=h)
            r = conn.getresponse()
        except (OSError, http.client.HTTPException) as e:
            conn.close(); raise SourceError('network', 'The %s could not reach %s (%s)' % ('TV' if ON_TV else 'Mac', pu.hostname, type(e).__name__))
        loc = r.getheader('Location')
        if r.status in (301, 302, 303, 307, 308) and loc:
            conn.close(); cur = urljoin(cur, loc)
            if urlparse(cur).hostname != u.hostname: auth = False
            continue
        if r.status in (404, 410) or (r.status == 200 and r.getheader('Content-Length') == '0'):      # put.io says "200, empty" for a file that was deleted
            conn.close(); raise SourceError('gone', 'This file is no longer on the server')
        if r.status in (401, 403):
            conn.close()
            if cur == base: raise SourceError('login', 'The server refused the login (HTTP %d)' % r.status)
            raise SourceError('server', 'It accepted the login but refuses the download (HTTP %d)' % r.status)      # the link it sent us to, not the password
        if r.status == 429 or r.status >= 500:
            conn.close(); raise SourceError('server', 'The server is having problems (HTTP %d)' % r.status)
        return (src if cur == base else cur), r, conn
    raise SourceError('server', 'The server keeps redirecting')


def resolve_url(src):
    """The address the file really comes from. The TV's <video> can neither log in nor follow put.io's redirect. If the server sends the file itself, the login is still in there: see handed."""
    url, _, conn = _open(src, {'Range': 'bytes=0-0'})
    conn.close()                                       # only the headers matter: a server that ignores Range would send the whole film
    return url


LINKS, INFOS, KEY_LOCKS = {}, {}, {}
CACHE_LOCK = threading.Lock()


def _key_lock(k):
    """Two requests for the same thing at the same moment: the second waits for the first one's answer instead of fetching it again."""
    with CACHE_LOCK:
        return KEY_LOCKS.setdefault(k, threading.Lock())


def resolve_cached(src, max_age=600):
    k = file_key(src)
    with _key_lock('link' + k):
        c = LINKS.get(k)
        if c and time.time() - c[0] < max_age:
            return c[1]
        u = resolve_url(src)
        LINKS[k] = (time.time(), u)
        return u


def info_for(src):
    """Codec details of a file, remembered for half an hour: the title page, the player and every thumbnail ask for them."""
    k = file_key(src)
    with _key_lock('info' + k):
        c = INFOS.get(k)
        if c and time.time() - c[0] < 1800:
            return c[1]
        try:
            info = _probe(resolve_cached(src))
        except subprocess.SubprocessError:
            try:
                info = _probe(resolve_cached(src, 0))            # the link may have run out: once more with a fresh one
            except subprocess.SubprocessError:
                raise SourceError('unreadable', 'This file can’t be read: it is damaged, incomplete or not a video')
        INFOS[k] = (time.time(), info)
        return info


TEXT_SUBS = ('subrip', 'srt', 'ass', 'ssa', 'mov_text', 'webvtt', 'text')


def _fps(r):
    try:
        n, d = r.split('/'); return round(float(n) / float(d), 3) if float(d) else 0
    except Exception:
        return 0


def _ask_light(src):
    """On the TV: the same answer as from ffprobe, or an empty one for a kind of file that light.py doesn't know. The TV may still be able to play it."""
    try: return light.probe(src)
    except light.NoLink: raise subprocess.SubprocessError('no link')
    except Exception as e:
        log('no details of this file (%s: %s)' % (type(e).__name__, e)); return {}


def _probe(src):
    if ON_TV: return _understood(_ask_light(src))
    out = subprocess.check_output(['ffprobe', '-v', 'error'] + PROTO + ['-print_format', 'json', '-show_format', '-show_streams', '-show_chapters', src], timeout=60, stderr=subprocess.DEVNULL)      # its errors quote the URL, login included
    return _understood(json.loads(out))


def _lines(s):
    """How many lines a subtitle track has, if the file tells; 0 if not. In a Blu-ray track the coming and going of a line count separately, in an MP4 the gaps do."""
    n = next((v for k, v in (s.get('tags') or {}).items() if k.upper().startswith('NUMBER_OF_FRAMES')), '')
    if str(n).isdigit(): return int(n) // (2 if s.get('codec_name') == 'hdmv_pgs_subtitle' else 1)
    n = str(s.get('nb_frames') or ''); return int(n) // 2 if n.isdigit() else 0


def _understood(j):
    j.setdefault('streams', [])
    v = next((s for s in j['streams'] if s['codec_type'] == 'video' and not (s.get('disposition') or {}).get('attached_pic')), None)
    audio = [{'index': i, 'codec': s.get('codec_name'), 'profile': s.get('profile') or '', 'channels': int(s.get('channels') or 2),
              'layout': s.get('channel_layout', ''), 'rate': int(s.get('sample_rate') or 0), 'bitrate': int(s.get('bit_rate') or 0),
              'bits': int(s.get('bits_per_raw_sample') or 0) or ({'s16': 16, 's16p': 16, 's32': 24, 's32p': 24}.get(s.get('sample_fmt', ''), 0)),
              'lang': (s.get('tags') or {}).get('language', ''), 'title': (s.get('tags') or {}).get('title', ''),
              'default': bool((s.get('disposition') or {}).get('default'))}
             for i, s in enumerate([s for s in j['streams'] if s['codec_type'] == 'audio'])]
    dv, dvinfo, hdr10plus, peak, cll, fall = 0, None, False, 0, 0, 0
    for sd in (v or {}).get('side_data_list', []):
        t = sd.get('side_data_type') or ''
        if 'dv_profile' in sd:
            dv = sd['dv_profile']
            dvinfo = {'level': sd.get('dv_level'), 'rpu': bool(sd.get('rpu_present_flag')), 'el': bool(sd.get('el_present_flag')),
                      'bl': bool(sd.get('bl_present_flag')), 'compat': sd.get('dv_bl_signal_compatibility_id')}
        if 'SMPTE2094-40' in t:
            hdr10plus = True
        if 'Mastering display' in t:
            try:
                n, d = str(sd.get('max_luminance', '0/1')).split('/'); peak = round(float(n) / float(d))
            except Exception:
                pass
        if 'Content light level' in t:
            cll, fall = sd.get('max_content', 0), sd.get('max_average', 0)
    video = None
    if v:
        ct = v.get('color_transfer', '')
        pix = v.get('pix_fmt', '')
        hdr = 'SDR'
        if ct == 'smpte2084':
            hdr = 'HDR10+' if hdr10plus else 'HDR10'
        elif ct == 'arib-std-b67':
            hdr = 'HLG'
        video = {'codec': v.get('codec_name'), 'profile': v.get('profile') or '', 'level': v.get('level'),
                 'width': v.get('width'), 'height': v.get('height'), 'fps': _fps(v.get('r_frame_rate', '0/1')),
                 'bitrate': int(v.get('bit_rate') or 0), 'pix_fmt': pix,
                 'bits': int(v.get('bits_per_raw_sample') or 0) or (12 if '12' in pix else 10 if '10' in pix else 8),
                 'chroma': '4:4:4' if '444' in pix else '4:2:2' if '422' in pix else '4:2:0',
                 'primaries': v.get('color_primaries', ''), 'transfer': ct, 'colorspace': v.get('color_space', ''),
                 'peak_nits': peak, 'max_cll': cll, 'max_fall': fall, 'dv_info': dvinfo,
                 'hdr': hdr, 'dv_profile': dv}
    subs = [{'index': i, 'codec': s.get('codec_name'), 'lang': (s.get('tags') or {}).get('language', ''),
             'title': (s.get('tags') or {}).get('title', ''), 'forced': bool((s.get('disposition') or {}).get('forced')),
             'text': s.get('codec_name') in TEXT_SUBS, 'pic': s.get('codec_name') == 'hdmv_pgs_subtitle', 'lines': _lines(s)}
            for i, s in enumerate([s for s in j['streams'] if s['codec_type'] == 'subtitle'])]
    chapters = [{'start': float(c.get('start_time') or 0), 'end': float(c.get('end_time') or 0),
                 'title': (c.get('tags') or {}).get('title') or 'Chapter %d' % (i + 1)} for i, c in enumerate(j.get('chapters', []))]
    first = audio[0] if audio else None
    f = j.get('format', {})
    if video and not video['bitrate'] and f.get('bit_rate'):
        video['bitrate'] = max(0, int(f['bit_rate']) - sum(a['bitrate'] for a in audio)); video['bitrate_est'] = True
    return {'chapters': chapters, 'subs': subs, 'duration': float(f.get('duration') or 0), 'vcodec': video and video['codec'], 'dv_profile': dv,
            'video': video, 'audio': audio, 'english': english_track(audio) if audio else None,
            'container': {'name': f.get('format_name', ''), 'size': int(f.get('size') or 0), 'bitrate': int(f.get('bit_rate') or 0)},
            'needsTc': bool(first and first['codec'] not in SUPPORTED_AUDIO)}


# ---------------------------------------------------------------- online subtitles (SubDL)
CONF_DIR = os.path.expanduser('~/.lantern-helper')
CONF_FILE = os.path.join(CONF_DIR, 'config.json')
SUB_CACHE = os.path.join(CONF_DIR, 'subs')
SUBDL_API = os.environ.get('LANTERN_SUBDL_API', 'https://api.subdl.com/api/v1/subtitles')
SUBDL_DL = os.environ.get('LANTERN_SUBDL_DL', 'https://dl.subdl.com')
SUBDL_LANG = {'en': 'EN', 'es': 'ES', 'fr': 'FR', 'de': 'DE', 'it': 'IT', 'pt': 'PT', 'nl': 'NL', 'sv': 'SV', 'da': 'DA', 'no': 'NO',
              'fi': 'FI', 'pl': 'PL', 'ru': 'RU', 'ja': 'JA', 'ko': 'KO', 'zh': 'ZH', 'ar': 'AR', 'tr': 'TR', 'he': 'HE', 'cs': 'CS', 'el': 'EL', 'hu': 'HU'}


def conf():
    os.makedirs(SUB_CACHE, exist_ok=True)
    if not os.path.exists(CONF_FILE):
        _write_json(CONF_FILE, {'subdl_api_key': ''})
        os.chmod(CONF_FILE, 0o600)
    return _read_json(CONF_FILE, {})


def http_get(url, timeout=30):
    req = urllib.request.Request(url, headers={'User-Agent': AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


TURNED_AWAY = {'subdl': False}
SHARE = {'until': 0}                                         # the TV may have the SubDL key: for ten minutes after the button on the status page was pressed, and only once


def keep_key(key):
    """On the TV: the key that came from the Mac."""
    if not re.match(r'^[\w.-]{8,200}$', key or ''): raise BadSource('not a key')
    c = conf(); c['subdl_api_key'] = key; _write_json(CONF_FILE, c); os.chmod(CONF_FILE, 0o600)
    return {'ok': True}


def subdl_search(tmdb, kind, season, episode, lang):
    key = conf().get('subdl_api_key', '')
    if not key:
        raise RuntimeError('no_key')
    q = {'api_key': key, 'tmdb_id': tmdb, 'type': 'tv' if kind == 'tv' else 'movie', 'languages': SUBDL_LANG.get(lang, lang.upper()),
         'subs_per_page': 30, 'releases': 1}
    if kind == 'tv':
        q['season_number'] = season; q['episode_number'] = episode
    try: j = json.loads(http_get(SUBDL_API + '?' + _up.urlencode(q)))
    except urllib.error.HTTPError as ex:
        if ex.code not in (401, 403): raise
        j = {'status': False, 'error': 'SubDL refused the key'}
    sorry = str(j['error']) if not j.get('status', True) and j.get('error') else ''
    TURNED_AWAY['subdl'] = bool(re.search(r'api.?key|refused the key|unauthori[sz]ed', sorry, re.I))
    if sorry: raise RuntimeError(sorry)
    out = []
    for s in j.get('subtitles', []):
        if kind == 'tv' and s.get('full_season') is False and s.get('episode') not in (None, 0, int(episode or 0)):
            continue
        out.append({'url': s.get('url', ''), 'release': s.get('release_name') or s.get('name') or '', 'lang': lang,
                    'hi': bool(s.get('hi')), 'author': s.get('author') or '', 'full_season': bool(s.get('full_season'))})
    return out


def _tokens(x):
    return set(t for t in re.split(r'[^a-z0-9]+', x.lower()) if len(t) > 1)


def rank(results, fname):
    ft = _tokens(fname)
    for r in results:
        rt = _tokens(r['release'])
        r['score'] = (len(ft & rt) / float(len(rt) or 1)) + (0 if r['hi'] else 0.3) - (0.5 if r['full_season'] else 0)
    return sorted(results, key=lambda r: -r['score'])


def _decode(b):
    if b[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return b.decode('utf-16', 'replace')
    for enc in ('utf-8-sig', 'cp1252', 'latin-1'):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode('utf-8', 'ignore')


def text_to_vtt(raw, ext):
    """A whole subtitle file (.srt / .ass / .ssa / .vtt, any common encoding) -> WebVTT."""
    if ON_TV: return light.to_vtt(_decode(raw), ext).encode('utf-8')
    with tempfile.TemporaryDirectory(prefix='sub-', dir=ROOT) as d:
        a, b = os.path.join(d, 'in' + (ext if ext in ('.srt', '.ass', '.ssa', '.vtt') else '.srt')), os.path.join(d, 'out.vtt')
        with open(a, 'wb') as f:
            f.write(_decode(raw).encode('utf-8'))
        subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y', '-sub_charenc', 'UTF-8', '-i', a, '-f', 'webvtt', b], check=True, timeout=120, stderr=subprocess.PIPE)
        return read_bytes(b)


def subdl_fetch(url, key, lang, season, episode):
    """Download a SubDL zip, pick the right subtitle inside, convert to WebVTT, cache it."""
    if not url.startswith('/') or '..' in url:
        raise BadSource('bad subtitle link')
    z = zipfile.ZipFile(io.BytesIO(http_get(SUBDL_DL + url, timeout=60)))
    names = [n for n in z.namelist() if n.lower().endswith(('.srt', '.ass', '.ssa', '.vtt'))]
    if not names:
        raise RuntimeError('no subtitle file inside the download')
    pick = names[0]
    if season and episode and len(names) > 1:
        pats = [r's0*%de0*%d\b' % (season, episode), r'\b0*%dx0*%d\b' % (season, episode), r'e0*%d\b' % episode]
        for p in pats:
            hit = [n for n in names if re.search(p, n.lower())]
            if hit:
                pick = hit[0]; break
    dst = os.path.join(SUB_CACHE, '%s.%s.vtt' % (safe_name(key), safe_name(lang)))
    vtt = text_to_vtt(z.read(pick), os.path.splitext(pick)[1].lower())
    with open(dst, 'wb') as f:
        f.write(vtt)
    return dst


def cached_langs(key):
    safe_name(key)
    if not os.path.isdir(SUB_CACHE):
        return []
    return sorted(f[len(key) + 1:-4] for f in os.listdir(SUB_CACHE) if f.startswith(key + '.') and f.endswith('.vtt'))


# ---------------------------------------------------------------- activity log, thumbnails, history sync, status page
STARTED = time.time()
EVENTS = collections.deque(maxlen=80)
THUMBS = os.path.join(os.path.expanduser('~/.lantern-helper'), 'thumbs')
SYNC_DIR = os.path.join(os.path.expanduser('~/.lantern-helper'), 'sync')
PUTIO_DIR = os.path.expanduser('~/.lantern-putio')
THUMB_SEM = threading.Semaphore(3)
SYNC_LOCK = threading.Lock()


def short_name(src):
    try:
        return _up.unquote(os.path.basename(urlparse(src).path)) or src[:60]
    except Exception:
        return 'file'


def log(text):
    sys.stderr.write('%s %s\n' % (time.strftime('%d %b %H:%M:%S'), redact(text))); sys.stderr.flush()


def event(kind, text):
    EVENTS.appendleft({'t': time.time(), 'kind': kind, 'text': text})


# --- seek thumbnails. For one small picture ffmpeg makes six requests, which take put.io a quarter of a second each, and five of them are for the same
#     places every time: the beginning of the file and its index. So ffmpeg gets the file through this helper, which remembers those places.
CHUNK = 1 << 16
FILMS = {}                                                  # id -> Film, the last few


class Film:
    def __init__(self, src):
        info = info_for(src)
        self.src, self.key, self.id, self.used, self.fails, self.chip = src, file_key(src), uuid.uuid4().hex, time.time(), 0, True
        v = info.get('video') or {}
        self.hdr, self.w, self.h = v.get('hdr', 'SDR') != 'SDR', int(v.get('width') or 0), int(v.get('height') or 0)
        self.light = ('SD' if 0 < self.h < 600 else '') if not self.hdr else 'P5' if v.get('dv_profile') == 5 else 'HLG' if 'HLG' in v['hdr'] else 'PQ'
        self.url, self.size = resolve_cached(src), info['container']['size']
        self.chunks, self.lock = collections.OrderedDict(), threading.Lock()

    def open(self, at):
        """The file from this place on, straight from the server."""
        for fresh in (False, True):
            if fresh: self.url = resolve_cached(self.src, 0)               # the link may have run out
            try:
                _, r, conn = _open(self.url, {'Range': 'bytes=%d-' % at})
            except SourceError:
                if fresh: raise
                continue
            if r.status == 206 and (r.getheader('Content-Range') or '').endswith('/%d' % self.size):
                return r, conn
            conn.close(); raise SourceError('server', 'not the file it was')

    def send(self, at, out):
        """Everything from this place on, until ffmpeg has seen enough and hangs up."""
        first, there, r, conn = at // CHUNK, -1, None, None                # there: the piece the open connection would deliver next
        try:
            while at < self.size:
                n = at // CHUNK; size = min(CHUNK, self.size - n * CHUNK)
                with self.lock:
                    b = self.chunks.get(n)
                    if b: self.chunks.move_to_end(n)
                if not b:
                    if there != n:
                        if conn: conn.close()
                        r, conn = self.open(n * CHUNK)
                    b, there = r.read(size), n + 1
                    if len(b) < size: return
                    if n - first < 160:                                    # 10 MB: enough for any index, and no point in keeping the film itself
                        with self.lock:
                            self.chunks[n] = b
                            while len(self.chunks) > (160 if ON_TV else 640): self.chunks.popitem(last=False)
                out.write(b[at - n * CHUNK:]); at = (n + 1) * CHUNK
        finally:
            if conn: conn.close()


def on_chip(film, width, before=''):
    """ffmpeg's options for decoding on the Mac's video chip, which also turns HDR into ordinary colours. -> what goes before -i, and the filters"""
    w = min(width, film.w) // 2 * 2; h = round(w * film.h / film.w / 2) * 2
    return (['-hwaccel', 'videotoolbox', '-hwaccel_output_format', 'videotoolbox_vld'],
            before + 'scale_vt=w=%d:h=%d%s,hwdownload,format=%s,format=yuv420p' % (w, h, ':color_matrix=bt709:color_primaries=bt709:color_transfer=bt709' if film.hdr else '', 'p010le' if film.hdr else 'nv12|p010le'))


def film_for(src):
    k = file_key(src)
    with _key_lock('film' + k):
        f = next((x for x in list(FILMS.values()) if x.key == k), None)
        if not f or time.time() - f.used > 7200:
            f = Film(src)
        f.used = time.time(); FILMS[f.id] = f
    for x in sorted(list(FILMS.values()), key=lambda x: x.used)[:-3]: FILMS.pop(x.id, None)
    return f


class Hands:
    """hands.py: pictures and sound out of a film by means of the FFmpeg libraries that are part of webOS. A process of its own, which goes when it hasn't been needed for a minute."""
    def __init__(self, calm=False): self.p, self.used, self.lock, self.gone, self.calm = None, 0, threading.Lock(), '', calm

    def _hear(self):
        line = self.p.stdout.readline()
        if not line: raise OSError('it went away')
        j = json.loads(line); return j, self.p.stdout.read(j['bytes']) if j.get('bytes') else b''

    def ask(self, late=30, **q):
        with self.lock:
            self.used = time.time()
            for again in (False, True):
                if self.gone: raise SourceError('hands', self.gone)
                late_ = threading.Timer(late, lambda: self.p and self.p.kill()); late_.start()
                try:
                    if not self.p or self.p.poll() is not None:
                        self.p = subprocess.Popen([sys.executable, HANDS_FILE] + ['calm'] * self.calm, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                        self.gone = self._hear()[0].get('gone', '')
                        if self.gone: log('no pictures or sound from this TV: ' + self.gone); continue
                    if not q: return {}, b''
                    self.p.stdin.write(json.dumps(q).encode() + b'\n'); self.p.stdin.flush(); j, data = self._hear()
                except (OSError, ValueError) as e:             # crashed, or stuck and stopped by the clock
                    late_.cancel(); self._end()
                    if again or time.time() - self.used > late / 2: raise SourceError('hands', 'the TV could not read this file (%s)' % type(e).__name__)
                    continue
                finally: late_.cancel(); self.used = time.time()
                if 'error' in j: raise SourceError('hands', j['error'])
                return j, data

    def _end(self):
        p, self.p = self.p, None
        if p: p.kill(); p.wait(); p.stdin.close(); p.stdout.close()

    def rest(self, idle=60):
        if self.p and time.time() - self.used > idle and self.lock.acquire(False):
            try: self._end()
            finally: self.lock.release()


HANDS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'hands.py')
SEES, HEARS = Hands(), Hands(calm=True)                      # one for pictures, which have to come at once, and one for everything that takes a while
PICS = collections.OrderedDict()                             # the TV's seek pictures: in memory only, to go easy on its flash


def film_at_home(src): f = film_for(src); return f, 'http://127.0.0.1:%d/film/%s' % (PORT, f.id)


class Turn:
    """One seek picture after the other, and only what is still wanted: a wish that a newer one has overtaken goes away empty-handed. soon: made in advance, that can wait."""
    def __init__(self): self.cond, self.newest, self.busy, self.ahead = threading.Condition(), 0, False, 0

    def __call__(self, soon, work):
        with self.cond:
            if not soon: self.newest += 1; self.ahead += 1; self.cond.notify_all()
            mine = self.newest
            try:
                while mine == self.newest and (self.busy or (soon and self.ahead)): self.cond.wait(20)
            finally:
                if not soon: self.ahead -= 1
            if mine != self.newest: self.cond.notify_all(); raise SourceError('late', 'Another picture is wanted by now')
            self.busy = True
        try: return work()
        finally:
            with self.cond: self.busy = False; self.cond.notify_all()


TURN = Turn()


def tv_thumb(src, t, soon=False):
    k = (file_key(src), t); b = PICS.get(k)
    if b: return b
    film, url = film_at_home(src)
    b = TURN(soon, lambda: PICS.get(k) or SEES.ask(do='picture', url=url, t=t, w=320, hdr=film.light)[1])
    PICS[k] = b
    while len(PICS) > 500: PICS.popitem(last=False)
    return b


def thumb(src, t, soon=False):
    """One small JPEG of the film around t seconds (cached on disk)."""
    t = max(0, int(t))
    if ON_TV: return tv_thumb(src, t, soon)
    pu = urlparse(src)
    d = os.path.join(THUMBS, hashlib.sha1(((pu.hostname or '') + pu.path).encode()).hexdigest()[:16])
    out = os.path.join(d, '%d.jpg' % t)
    if os.path.exists(out):
        return read_bytes(out)
    with THUMB_SEM:
        if not os.path.exists(out):
            film = film_for(src)
            os.makedirs(d, exist_ok=True)
            if not os.path.exists(os.path.join(d, 'path.txt')):
                with open(os.path.join(d, 'path.txt'), 'w', encoding='utf-8') as f:
                    f.write(unquote(pu.path))
            tmp = os.path.join(d, 'new-%d.jpg' % threading.get_ident())             # finished pictures only ever appear under their final name

            ff = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y']
            end = ['-q:v', '6', '-update', '1', tmp]; one_frame = ['-an', '-sn', '-dn', '-frames:v', '1', '-vf']
            jpg = one_frame + ['scale=320:-2,format=yuv420p' + (',eq=gamma=1.55:saturation=1.35:brightness=0.04' if film.hdr else '')] + end      # HDR: lifted a little, so that the preview isn't murky

            def quick():
                """The key frame before that place: that is where the TV lands when it jumps there, and a single packet is all there is to fetch and decode.
                (ffmpeg looks 0.13 s before the time it is given; without the 0.17 it would miss a key frame that is right there.)"""
                one = subprocess.Popen(ff + ['-nostdin'] + PROTO + ['-ss', '%.2f' % (t + 0.17), '-i', 'http://127.0.0.1:%d/film/%s' % (PORT, film.id), '-map', '0:V:0', '-c', 'copy', '-frames:v', '1', '-f', 'matroska', '-'],
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                try: frame = one.stdout.read()
                finally: one.stdout.close(); one.kill(); one.wait()
                if not frame: raise OSError('nothing came')
                if film.hdr and film.w and film.chip:                      # without the chip HDR stays greyish
                    chip, vf = on_chip(film, 320)
                    try:
                        subprocess.run(ff + chip + ['-f', 'matroska', '-i', '-'] + one_frame + [vf] + end, input=frame, check=True, timeout=20, stderr=subprocess.PIPE)
                        if os.path.getsize(tmp) > 0: return
                    except (subprocess.SubprocessError, OSError): film.chip = False
                subprocess.run(ff + ['-f', 'matroska', '-i', '-'] + jpg, input=frame, check=True, timeout=20, stderr=subprocess.PIPE)

            def plain():
                """An unusual file or server: exactly that frame, straight from there."""
                subprocess.run(ff + ['-nostdin'] + PROTO + ['-ss', str(t), '-i', resolve_cached(src, 0 if film.fails < 2 else 600)] + jpg, check=True, timeout=60, stderr=subprocess.PIPE)
            try:
                if film.fails < 2:
                    try:
                        quick(); os.replace(tmp, out); film.fails = 0
                        return read_bytes(out)
                    except (subprocess.SubprocessError, OSError):
                        pass
                plain(); os.replace(tmp, out)
                film.fails += 1                                     # after two of those it is done that way at once (a server that is away for a moment doesn't count)
            finally:
                if os.path.exists(tmp): os.remove(tmp)
    return read_bytes(out)


THUMB_LIMIT = 400 * 10**6


def prune_thumbs(max_bytes=THUMB_LIMIT):
    """Keep the thumbnail cache under its limit, oldest pictures first."""
    files = []
    for r, _, fs in os.walk(THUMBS):
        for f in fs:
            if f != 'path.txt':
                p = os.path.join(r, f)
                try: s = os.stat(p); files.append((s.st_mtime, s.st_size, p))
                except OSError: pass
    total = sum(x[1] for x in files)
    for _, size, p in sorted(files):
        if total <= max_bytes:
            break
        try: os.remove(p); total -= size
        except OSError: pass
    for n in os.listdir(THUMBS):                               # folders with nothing but their label left
        d = os.path.join(THUMBS, n)
        if os.path.isdir(d) and time.time() - os.path.getmtime(d) > 3600 and not [x for x in os.listdir(d) if x != 'path.txt']:
            shutil.rmtree(d, ignore_errors=True)
    for f in os.listdir(FACE_DIR) if os.path.isdir(FACE_DIR) else []:                          # actors who haven't been on for a year
        if f.endswith('.json') and time.time() - _mtime(os.path.join(FACE_DIR, f)) > 365 * 86400: os.remove(os.path.join(FACE_DIR, f))


# ---------------------------------------------------------------- who is in this scene?
# The faces in the last few seconds of the film are compared with TMDB's portraits of the people who play in it, and with nobody else's. A small program does
# the seeing (faces.swift, compiled by install.sh); what it says about a face is 128 numbers of length 1, so that the product of two of them tells how alike
# they are. Two portraits of one person: 0.90 on average, 0.70 at worst; of different people: 0.57 on average, 0.82 at most. Averages over several pictures
# do better. Tried on 30 scenes of three real episodes, once with the right cast and once with 40 people who aren't in them, these limits gave 62 names from
# the cast and 1 of the others.
FACE_DIR = os.path.join(os.path.expanduser('~/.lantern-helper'), 'faces')
FACE_TOOL = os.path.join(os.path.expanduser('~/.lantern-helper'), 'lantern-faces')
TMDB_API, TMDB_IMG = os.environ.get('LANTERN_TMDB_API', 'https://api.themoviedb.org/3'), os.environ.get('LANTERN_TMDB_IMG', 'https://image.tmdb.org/t/p')
LOOK_BACK = 8                                               # seconds of the film
MODELS = os.path.join(os.path.expanduser('~'), 'models')      # on the TV: OpenCV's two, see README
ONE_FACE, SURE, SURE_ONCE, APART, KIN = (0.55, 0.42, 0.46, 0.14, 0.3) if ON_TV else (0.84, 0.82, 0.86, 0.04, 0.7)   # the same face in two pictures of the film; like the portraits (seen twice or more, only once); this much more than anybody else in the cast; two portraits of one person


class Eyes:
    """The program that finds faces. It takes a moment to get going, so it stays for a few minutes."""
    def __init__(self): self.p, self.used, self.lock = None, 0, threading.Lock()

    def look(self, paths):
        """-> for each picture: [{'box', 'quality', 'print'}]"""
        out = []
        with self.lock:
            if ON_TV: return [[dict(f, print=_unit(_floats(f['print']))) for f in found] for found in HEARS.ask(late=90, do='faces', models=MODELS, files=paths)[0]['found']]
            for i in range(0, len(paths), 40):
                part = paths[i:i + 40]; self.used = time.time()
                if not self.p or self.p.poll() is not None:
                    self.p = subprocess.Popen([FACE_TOOL], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                late = threading.Timer(30, self.p.kill); late.start()
                try:
                    self.p.stdin.write(('\n'.join(part) + '\n').encode()); self.p.stdin.flush()
                    for _ in part:
                        j = json.loads(self.p.stdout.readline() or '{"gone": 1}')
                        if 'gone' in j: raise OSError('it went away')
                        if 'error' in j: log('faces: ' + str(j['error'])[:120])
                        out.append([dict(f, print=_unit(_floats(f['print']))) for f in j.get('faces', [])])
                except (OSError, ValueError) as e:
                    self.p.kill(); self.p.wait(); self.p = None
                    raise SourceError('server', 'the program that finds faces stopped (%s)' % type(e).__name__)
                finally: late.cancel()
        return out

    def rest(self, idle=300):
        with self.lock:
            if self.p and time.time() - self.used > idle:
                p, self.p = self.p, None
                try: p.stdin.close(); p.stdout.close(); p.wait(5)
                except (OSError, subprocess.TimeoutExpired): p.kill(); p.wait()


EYES = Eyes()
KNOWN, LEARNING = {}, {}                                    # actor -> the average of the portraits, or None without any; who is being looked up right now


def _floats(b64): b = base64.b64decode(b64); return struct.unpack('<%df' % (len(b) // 4), b)
def _alike(a, b): return sum(map(operator.mul, a, b))
def _unit(v): n = math.sqrt(_alike(v, v)) or 1; return [x / n for x in v]
def _middle(vs): return _unit([sum(c) for c in zip(*vs)])


def learn(pid, key):
    """What does this actor look like? The average of up to six portraits, as numbers; the pictures themselves aren't kept."""
    path = os.path.join(FACE_DIR, '%d.json' % pid); had = _read_json(path, {})
    if time.time() - had.get('at', 0) < (180 if had.get('print') else 7) * 86400: return had['print']
    names = [x['file_path'] for x in json.loads(http_get('%s/person/%d/images?api_key=%s' % (TMDB_API, pid, _up.quote(key)), 15)).get('profiles', []) if re.match(r'^/[\w.-]+$', x.get('file_path') or '')][:6]
    with tempfile.TemporaryDirectory(prefix='who-', dir=ROOT) as d:
        files = []
        for i, n in enumerate(names):
            files.append(os.path.join(d, '%d.jpg' % i))
            with open(files[-1], 'wb') as f: f.write(http_get('%s/h632%s' % (TMDB_IMG, n), 20))
        prints = []
        for found in EYES.look(files) if files else []:
            found.sort(key=lambda f: -f['box'][3])
            if found and (len(found) == 1 or found[0]['box'][3] > 1.6 * found[1]['box'][3]): prints.append(found[0]['print'])      # a picture of two people says nothing
    if len(prints) > 2: prints = [p for i, p in enumerate(prints) if sorted(_alike(p, q) for j, q in enumerate(prints) if j != i)[-1] > KIN]       # now and then TMDB has somebody else's
    mean = [round(x, 5) for x in _middle(prints)] if prints else None
    os.makedirs(FACE_DIR, exist_ok=True); _write_json(path, {'at': time.time(), 'print': mean, 'of': len(prints)})
    return mean


def learn_all(people, key):
    """Get to know a whole cast in the background. -> are they all known?"""
    new = [p for p in people if p not in KNOWN and p not in LEARNING]
    if new:
        def one(p):
            try: KNOWN[p] = learn(p, key)
            except Exception as e:
                log('no portraits of actor %d (%s)' % (p, type(e).__name__))
                KNOWN[p] = None; again = threading.Timer(60, KNOWN.pop, (p, None)); again.daemon = True; again.start()       # try again, but not at once
            LEARNING.pop(p, None)
        def everybody():
            with ThreadPoolExecutor(6) as pool: list(pool.map(one, new))
        for p in new: LEARNING[p] = time.time()
        threading.Thread(target=everybody, daemon=True).start()
    return not any(p in LEARNING for p in people if p not in KNOWN)


def scene(src, t):
    """The faces in the last seconds before t, twice a second. -> [(seconds before t, share of the picture's height, numbers)]"""
    if ON_TV:                                            # too slow for every picture: one for each shot of the last seconds
        film, url = film_at_home(src)
        j = HEARS.ask(late=60, do='scene', models=MODELS, url=url, hdr=film.light, w=min(1280, film.w or 1280), to=t, most=6, **{'from': max(0, t - 20)})[0]
        return [(max(0, t - at), f['box'][3], _unit(_floats(f['print']))) for at, found in zip(j['at'], j['found']) for f in found if f['box'][3] > 0.05]
    film = film_for(src); start_at = max(0, t - LOOK_BACK)
    with tempfile.TemporaryDirectory(prefix='scene-', dir=ROOT) as d:
        def grab(before, vf):
            subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y'] + PROTO + before + ['-ss', '%.2f' % start_at, '-t', '%.2f' % (t - start_at + 0.3), '-i', 'http://127.0.0.1:%d/film/%s' % (PORT, film.id),
                            '-map', '0:V:0', '-an', '-sn', '-dn', '-vf', vf, '-q:v', '3', os.path.join(d, '%03d.jpg')], check=True, timeout=45, stderr=subprocess.PIPE)
        try:
            if not (film.w and film.chip): raise OSError
            grab(*on_chip(film, 1920, 'fps=2,'))
        except (subprocess.SubprocessError, OSError):
            grab([], "fps=2,scale='min(1920,iw)':-2,format=yuv420p" + (',eq=gamma=1.55:saturation=1.35:brightness=0.04' if film.hdr else ''))
            film.chip = False                               # a kind of video the chip doesn't know
        files = sorted(os.path.join(d, n) for n in os.listdir(d))
        return [(max(0, t - start_at - i / 2), f['box'][3], f['print']) for i, found in enumerate(EYES.look(files)) for f in found if f['box'][3] > 0.05]


def recognise(faces, people):
    """-> {actor: {'score', 'times', 'ago', 'size'}}, the ones it is sure of only"""
    crowd = []                                              # everybody in these pictures, whoever they are
    for ago, size, v in sorted(faces, key=lambda f: -f[1]):
        like, g = max(((_alike(v, g['mean']), i) for i, g in enumerate(crowd) if ago not in g['ago']), default=(0, None))      # two faces in one picture are two people
        if like >= ONE_FACE:
            g = crowd[g]; g['ago'].append(ago); g['size'].append(size); g['all'].append(v); g['mean'] = _middle(g['all'])
        else: crowd.append({'ago': [ago], 'size': [size], 'all': [v], 'mean': v})
    out = {}
    for g in crowd:
        marks = sorted(((_alike(g['mean'], KNOWN[a]), a) for a in people if KNOWN.get(a)), reverse=True)
        if not marks or marks[0][0] < (SURE if len(g['ago']) > 1 else SURE_ONCE) or (len(marks) > 1 and marks[0][0] - marks[1][0] < APART): continue
        score, a = marks[0]; last = min(zip(g['ago'], g['size']))
        if a not in out or score > out[a]['score']: out[a] = {'score': round(score, 3), 'times': len(g['ago']), 'ago': round(last[0], 1), 'size': round(last[1], 3)}
    return out


def who(src, t, people, key):
    """Which of these actors (TMDB numbers) are in the scene? Without a place: only get to know them."""
    if 'names' not in can() if ON_TV else not os.path.exists(FACE_TOOL): return {'state': 'off', 'people': []}
    ready = learn_all(people, key)
    if t is None: return {'state': 'done' if ready else 'learning', 'people': []}
    faces = scene(src, t); end = time.time() + 20
    while not learn_all(people, key) and time.time() < end: time.sleep(0.1)
    found = recognise(faces, people)
    return {'state': 'done', 'faces': len(faces), 'people': [dict(v, id=a) for a, v in sorted(found.items(), key=lambda x: (x[1]['ago'] > 1, -x[1]['size'] if x[1]['ago'] <= 1 else x[1]['ago']))]}


# ---------------------------------------------------------------- intro / credits detection for files without chapters
SEG_DIR = os.path.join(os.path.expanduser('~/.lantern-helper'), 'segments')
FP_DIR = os.path.join(os.path.expanduser('~/.lantern-helper'), 'fp')
SEG_JOBS = {}                      # key -> {'name', 'urgent', 'running'}
SEG_LOST = {}                      # key -> when the result could not be written down
SEG_Q = queue.PriorityQueue()      # what is being watched right now goes before what may be watched next
SEG_N = itertools.count()
SEG_LOCK = threading.Lock()
SEG_RETRY = 6 * 3600                # a file that could not be analysed three times is left alone for this long, before that for a few minutes
SEG_SOON = float(os.environ.get('LANTERN_SOON', 600))
SEG_RULES = 6                       # goes up when the analysis gets better: every older result is then looked at once more
ITEM_SECONDS = 0.1238              # one chromaprint value covers this much audio
HAVE_FPCALC = bool(shutil.which('fpcalc'))
INTRODB = os.environ.get('LANTERN_INTRODB', 'https://api.theintrodb.org/v4/media')
ASK_AGAIN = float(os.environ.get('LANTERN_ASK_AGAIN', 86400))           # a title it didn't know is asked for again after a day
BLACK = 'scale=192:-2,blackdetect=d=0.3:pix_th=0.12:pic_th=0.96'
QUIET = 'silencedetect=n=-45dB:d=0.3'


def file_key(src):
    u = urlparse(src)
    return hashlib.sha1(((u.hostname or '') + u.path).encode()).hexdigest()[:20]


def fingerprint(src, seconds=600):
    """Chromaprint values for the first `seconds` of audio (cached on disk)."""
    os.makedirs(FP_DIR, exist_ok=True)
    p = os.path.join(FP_DIR, file_key(src) + '.json')
    have = _read_json(p, None)
    if have and have.get('fp'):
        return have['fp']
    out = subprocess.check_output(['fpcalc', '-raw', '-length', str(seconds), resolve_cached(src)], timeout=900, stderr=subprocess.DEVNULL).decode()
    fp = []
    for line in out.splitlines():
        if line.startswith('FINGERPRINT='):
            fp = [int(x) for x in line[12:].split(',') if x]
    if not fp:
        raise RuntimeError('no fingerprint')
    _write_json(p, {'fp': fp, 'path': unquote(urlparse(src).path)})
    return fp


BITS = bytes(bin(i).count('1') for i in range(65536))         # how many bits are set; int.bit_count() only exists from Python 3.10


def common_region(a, b, min_s=15, max_s=200):
    """Longest stretch of audio the two fingerprints share -> (start_s, end_s) in a's timeline, or None.
    A short part in the middle may differ, like the saxophone solo in the opening of The Simpsons."""
    if len(a) < 200 or len(b) < 200:
        return None
    idx = collections.defaultdict(list)
    for j, v in enumerate(b):
        idx[v].append(j)
    votes = collections.Counter()
    for i, v in enumerate(a):                       # identical fingerprint values vote for the time shift between the two files
        for j in idx.get(v, ()):
            votes[j - i] += 1
    best = None
    for shift, n in votes.most_common(6):
        if n < 12:
            break
        runs = []
        for i in range(max(0, -shift), min(len(a), len(b) - shift)):
            x = a[i] ^ b[i + shift]
            if BITS[x & 0xffff] + BITS[(x >> 16) & 0xffff] <= 9:
                if runs and i - runs[-1][1] <= 7: runs[-1][1] = i                        # a dropout of less than a second
                else: runs.append([i, i])
        whole = []
        for r in runs:
            if (r[1] - r[0]) * ITEM_SECONDS < 5: continue
            if whole and (r[0] - whole[-1][1]) * ITEM_SECONDS <= min(10, (r[1] - r[0]) * ITEM_SECONDS / 2, (whole[-1][1] - whole[-1][0]) * ITEM_SECONDS / 2): whole[-1][1] = r[1]
            else: whole.append(list(r))
        for r in whole:
            if r[1] - r[0] > (best[1] - best[0] if best else 0): best = tuple(r)
    if not best:
        return None
    start, end = best[0] * ITEM_SECONDS, (best[1] + 1) * ITEM_SECONDS
    return (start, end) if min_s <= end - start <= max_s else None


def consensus(hits):
    """Merge the regions found against different episodes into one (start, end, how many agree)."""
    if not hits:
        return None
    hits = sorted(hits); mid = hits[len(hits) // 2]
    agree = [h for h in hits if abs(h[0] - mid[0]) < 8 and abs(h[1] - mid[1]) < 12]
    st = sum(h[0] for h in agree) / len(agree) + 1.8        # fingerprint windows are ~2 s wide, so the match reads slightly early
    en = sum(h[1] for h in agree) / len(agree) + 0.7
    return {'start': round(st, 1), 'end': round(en, 1), 'matches': len(agree)}


def credits_start(blacks, cuts, duration, t0):
    """Where the credits begin, judging by the black gaps and hard cuts after t0."""
    lo, hi = max(duration * 0.62, t0 + 20), duration - 25                        # a real stretch of credits has to be left
    gaps = [b for b in blacks if lo <= b[0] <= hi]
    if gaps:
        i = len(gaps) - 1; bs, be = gaps[i]
        # the last gap it is, unless the picture goes on changing for minutes after it: then that was only a break between two scenes
        if duration - be < 150 or len([c for c in cuts if be < c < hi]) <= (hi - be) / 12:
            while i and bs - gaps[i - 1][1] < 15 and not [c for c in cuts if gaps[i - 1][1] < c < bs]:       # names on black, card after card: back to the first
                i -= 1; bs, be = gaps[i]
            return {'start': round(be if be - bs < 10 else bs, 1), 'end': round(duration, 1), 'how': 'black'}
    late = [c for c in cuts if lo <= c <= hi]
    if late and not [x for x in cuts if late[-1] + 6 < x < duration - 12]:       # no gap, but nothing cuts in any more: it is one long credits roll
        return {'start': round(late[-1], 1), 'end': round(duration, 1), 'how': 'cut'}
    return None


def watch(src, start, stop, look, listen=None):
    """Send a part of the file through FFmpeg's detectors (stop None: to the end) -> black pictures, hard cuts, silences; the first and last as (from, to)."""
    cmd = (['ffmpeg', '-hide_banner', '-nostats', '-nostdin', '-loglevel', 'info'] + STEADY + ['-ss', str(start)] + (['-t', str(stop - start)] if stop else [])
           + ['-i', resolve_cached(src), '-sn', '-vf', look] + (['-af', listen] if listen else ['-an']) + ['-f', 'null', '-'])
    p = None
    if sys.platform == 'darwin':
        p = subprocess.run(cmd[:3] + ['-hwaccel', 'videotoolbox'] + cmd[3:], capture_output=True, text=True, timeout=1500)
        if p.returncode != 0:
            p = None
    if p is None:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=1500)
        if p.returncode != 0:                        # not the same as "nothing found": try again another time
            raise RuntimeError('the file could not be read')
    if cut_short(p.stderr.encode()):
        raise RuntimeError('the connection broke off')
    blacks = [(start + float(x), start + float(y)) for x, y in re.findall(r'black_start:([\d.]+)\s+black_end:([\d.]+)', p.stderr)]
    cuts = [start + float(x) for x in re.findall(r'lavfi\.scd\.time:\s*([\d.]+)', p.stderr)]
    quiet = [(start + float(y) - float(d), start + float(y)) for y, d in re.findall(r'silence_end:\s*([\d.]+)\s*\|\s*silence_duration:\s*([\d.]+)', p.stderr)]
    return blacks, cuts, quiet


def find_credits(src, duration):
    """Look for the end credits in the closing minutes."""
    if duration < 240:
        return None
    t0 = max(0, duration - (720 if duration > 1800 else 420))
    blacks, cuts, _ = watch(src, t0, None, BLACK + ',scdet=t=12')
    return credits_start(blacks, cuts, duration, t0)


# --- TheIntroDB collects these times from viewers. Some are a minute off, so they only say where to look: the moment itself comes from the file.
def told(ids, duration):
    """What it knows about a title: {'intro': part, 'credits': part}; {} if nothing. It is given the number of the title, the season and the episode, nothing else.
    off: how much longer our file is than the one the times were taken from. sure: several viewers agree, and the files are equally long."""
    ask = {'tmdb_id': ids['tmdb'], 'details': 'true'}
    if ids['kind'] == 'tv': ask.update(season=ids['s'], episode=ids['e'])
    try:
        with urllib.request.urlopen(urllib.request.Request(INTRODB + '?' + _up.urlencode(ask), headers={'User-Agent': AGENT}), timeout=10) as r: j = json.loads(r.read(1 << 20))
    except urllib.error.HTTPError as ex:
        if ex.code == 404: return {}
        raise
    theirs = (j.get('group_duration_ms') or 0) / 1000; off = duration - theirs if theirs else 0; out = {}
    if abs(off) > 60: return out                                      # another cut, or two episodes in one file
    for kind in ('intro', 'credits'):
        parts = [{'start': (x.get('start_ms') or 0) / 1000, 'end': x['end_ms'] / 1000 if x.get('end_ms') else duration, 'off': off,
                  'sure': bool(theirs) and abs(off) < 3 and (x.get('confidence') or 0) >= 0.8 and (x.get('submission_count') or 0) >= 3} for x in j.get(kind) or []]
        if kind == 'intro': parts = sorted((x for x in parts if ids['kind'] == 'tv' and 8 <= x['end'] - x['start'] <= 300 and x['end'] < duration / 2), key=lambda x: x['start'] - x['end'])
        else: parts = sorted((x for x in parts if duration / 2 < x['start'] < duration - 8), key=lambda x: x['start'])
        if parts: out[kind] = parts[0]
    return out


def nearest(gaps, t, off, before, after):
    """The gap closest to a time we were told. In a file that is a little longer or shorter it may have moved by up to that much."""
    lo, hi = t + min(0, off), t + max(0, off)
    near = [g for g in gaps if g[1] >= lo - before and g[0] <= hi + after]
    return min(near, key=lambda g: max(lo - g[1], g[0] - hi, 0)) if near else None


def check_intro(part, blacks, quiet):
    """An opening ends in a moment of black and silence: go there. None if there is nothing like it near the time we were told."""
    both = [(b[0], min(b[1], q[1])) for b in blacks for q in quiet if b[1] - b[0] >= 0.4 and min(b[1], q[1]) - max(b[0], q[0]) >= 0.3]
    half = (part['end'] - part['start']) / 2                          # a gap further away than that may be the one before a short opening
    g = nearest(both, part['end'], part['off'], min(12, half), min(8, half)) or nearest(blacks, part['end'], part['off'], min(3, half), min(3, half))
    if not g:
        return None
    end = g[1] - 0.2; start = max(part['start'] + min(0, part['off']), part['start'] + end - part['end'])           # rather a little late than in the middle of the story
    return {'start': round(max(0, start), 1) if part['start'] else 0, 'end': round(end, 1), 'how': 'told'}


def check_by_ear(part, quiet):
    """The same from the sound alone, for the TV, which is too slow to look at every picture. The gap after an opening is a second or two long;
    a shorter one counts only right next to a time that is sure. Tried on 21 episodes: within a second of what the Mac finds, 20 times out of 20, and nothing where the Mac found nothing."""
    half = (part['end'] - part['start']) / 2
    g = (nearest([q for q in quiet if q[1] - q[0] >= 0.75], part['end'], part['off'], 3, 3) if part['sure'] else None) or nearest([q for q in quiet if q[1] - q[0] >= 1], part['end'], part['off'], min(12, half), min(12, half))
    if not g: return None
    end = g[1] - 0.2; start = max(part['start'] + min(0, part['off']), part['start'] + end - part['end'])
    return {'start': round(max(0, start), 1) if part['start'] else 0, 'end': round(end, 1), 'how': 'told'}


def by_ear(src, part, key):
    """In the background, on the TV: where exactly does this opening end?"""
    lo, hi = part['end'] + min(0, part['off']), part['end'] + max(0, part['off'])
    try:
        j, _ = HEARS.ask(late=90, do='quiet', url=film_at_home(src)[1], detector=QUIET, **{'from': max(0, lo - 14), 'to': hi + 12})
        found = check_by_ear(part, j['quiet'])
        _write_json(_seg_path(key), {'rules': SEG_RULES, 'intro': found or as_told(part), 'at': time.time()})
        log('%s: the intro ends at %s' % (short_name(src), fmt_t(found['end']) if found else 'an unknown place'))
    except Exception as ex:
        log('the end of an intro could not be checked: %s' % (ex if isinstance(ex, BadSource) else type(ex).__name__)); LISTENED[key] = time.time()
    finally: LISTENING.discard(key)


LISTENING, LISTENED = set(), {}                              # being listened to now; when it went wrong


def check_credits(part, blacks, duration):
    """The credits start after a black gap, or over the last scene: then the time we were told counts, if it is a sure one."""
    b = nearest(blacks, part['start'], part['off'], 3, 10)
    if b and not (part['sure'] and b[0] > part['start'] + 4): t = b[1] if b[1] - b[0] < 10 else b[0]
    elif part['sure']: t = part['start']
    else: return None
    return {'start': round(t, 1), 'end': round(duration, 1), 'how': 'told'}


def as_told(part):
    return {'start': round(part['start'], 1), 'end': round(part['end'], 1), 'how': 'told'} if part and part['sure'] else None


def _seg_path(key):
    os.makedirs(SEG_DIR, exist_ok=True)
    return os.path.join(SEG_DIR, key + '.json')


def known_skips():
    """The times found so far, for the TV to keep in case this Mac is away: {path: [intro from, to, credits from, to]}, 0 where there is none."""
    out = {}
    for n in os.listdir(SEG_DIR) if os.path.isdir(SEG_DIR) else ():
        j = _read_json(os.path.join(SEG_DIR, n), {}) if n.endswith('.json') else {}
        if not j.get('path') or not j.get('complete') or j.get('failed') or j.get('rules') != SEG_RULES: continue
        i, c = j.get('intro') or {}, j.get('credits') or {}
        out[j['path']] = [i.get('start', 0), i.get('end', 0), c.get('start', 0), c.get('end', 0)]
    return out


def skips_rev():
    """Changes whenever they do."""
    if not os.path.isdir(SEG_DIR): return ''
    at = [_mtime(os.path.join(SEG_DIR, n)) for n in os.listdir(SEG_DIR) if n.endswith('.json')]
    return '%d-%d' % (len(at), max(at) * 1000) if at else ''


SEG_STATE = {'current': None, 'recent': collections.deque(maxlen=12)}


def seg_set(**kw):
    cur = SEG_STATE['current']
    if cur is not None:
        cur.update(kw)


class Later(Exception):
    """Something that is being watched right now is waiting: the rest of this one has time."""


def give_way(key):
    with SEG_LOCK:
        if any(j['urgent'] and not j['running'] for k, j in SEG_JOBS.items() if k != key): raise Later()


def analyse(src, peers, duration, name, ids=None):
    """Find the intro (TheIntroDB, or shared theme audio) and the credits (the same, or black gap / cut). Results are written as soon as they are known."""
    key = file_key(src); t0 = time.time()
    res = _read_json(_seg_path(key), {})
    peers = peers[:4]
    res['peers'] = [file_key(p) for p in peers]; res['path'] = _up.unquote(urlparse(src).path); res.pop('complete', None); res.pop('failed', None)
    older = res.get('rules') != SEG_RULES                                 # everything is looked at again; until that is done the old times stay in use
    if older: res['rules'] = SEG_RULES; res.pop('creditsDone', None)
    trouble = None
    save = lambda: _write_json(_seg_path(key), res)
    listening = 1 + len(peers) if HAVE_FPCALC and peers else 0
    steps = listening + 1 + bool(ids)
    done = [0]
    def tick(phase, n=1):
        done[0] += n; seg_set(phase=phase, done=done[0], total=steps)
    seg_set(phase='Starting', done=0, total=steps)
    if not duration:
        duration = info_for(src).get('duration', 0)
    # --- others may have found them already: then only a few seconds of the file have to be looked at
    hint, checked = {}, False
    if ids and duration:
        seg_set(phase='Asking TheIntroDB')
        try:
            hint = told(ids, duration); res['asked'] = {'at': time.time(), 'known': bool(hint), 'n': ids['tmdb']}
        except Exception as ex:
            log('TheIntroDB gave no answer: %s' % type(ex).__name__); res['asked'] = {'at': time.time() - ASK_AGAIN + SEG_SOON, 'known': False}
        for kind, part in hint.items():
            seg_set(phase='Checking the end of the intro' if kind == 'intro' else 'Checking the start of the credits')
            t = part['end' if kind == 'intro' else 'start']; lo, hi = t + min(0, part['off']), t + max(0, part['off'])
            try:
                if kind == 'intro': found = check_intro(part, *watch(src, max(0, lo - 14), hi + 12, BLACK, QUIET)[::2])
                else: found = check_credits(part, watch(src, lo - 5, hi + 21, BLACK)[0], duration)
            except Exception as ex:
                trouble = 'a time from TheIntroDB could not be checked: %s' % (ex if isinstance(ex, (RuntimeError, BadSource)) else type(ex).__name__); continue
            if found:
                res[kind] = found; save()                              # the app can already use this
                if kind == 'intro': checked = True
                else: res['creditsDone'] = True
        tick('Asked TheIntroDB')
    # --- intro: fingerprint this episode and two neighbours (in parallel: the network is the bottleneck). Only reach for more
    #     episodes if those two don't agree, so the common case reads three files instead of five.
    res['intro'] = res.get('intro') or None
    if checked: tick('Found the intro', listening)
    elif listening and (older or not res['intro']):
        give_way(key)
        hits, fps = [], {}
        stages = [[src] + peers[:2], peers[2:]]
        with ThreadPoolExecutor(max_workers=3) as ex:
            for stage in stages:
                if not stage or (len(hits) >= 2 and fps.get(src)):
                    continue
                seg_set(phase='Listening to %d episode%s' % (len(stage), '' if len(stage) == 1 else 's'))
                futs = {ex.submit(fingerprint, p): p for p in stage}
                for f in as_completed(futs):
                    p = futs[f]
                    try:
                        fps[p] = f.result()
                    except Exception:
                        fps[p] = None
                    tick('Listened to %d of %d episodes' % (len(fps), len(peers) + 1))
                    mine = fps.get(src)
                    if mine:
                        for q_, fp in fps.items():
                            if q_ != src and fp and q_ not in [h[2] for h in hits]:
                                r = common_region(mine, fp, max_s=min(200, duration / 3) if duration else 200)      # more than that is not a theme tune but the same episode twice
                                if r:
                                    hits.append((r[0], r[1], q_))
                        c = consensus([(h[0], h[1]) for h in hits])
                        if c:
                            res['intro'] = c; save()                       # the app can already use this
        if not fps.get(src) or not any(fp for q_, fp in fps.items() if q_ != src):
            trouble = 'the sound could not be read'                        # nothing was compared, so "no intro" would be a guess
    if not res['intro']: res['intro'] = as_told(hint.get('intro'))
    save()
    # --- credits
    if not res.get('creditsDone'):
        give_way(key)
        seg_set(phase='Looking for where the credits start')
        try:
            res['credits'] = find_credits(src, duration); res['creditsDone'] = True
        except Exception as ex:
            trouble = str(ex) if isinstance(ex, (RuntimeError, BadSource)) else type(ex).__name__
    tick('Finished')
    res['fails'] = res.get('fails', 0) + 1 if trouble else 0
    if trouble: res['failed'] = True
    res['complete'] = True; res['at'] = time.time(); save()
    i, c = res.get('intro'), res.get('credits')
    summary = '%s · %s' % (('intro %s–%s' % (fmt_t(i['start']), fmt_t(i['end']))) if i else 'no intro found', ('credits from %s' % fmt_t(c['start'])) if c else 'no credits found')
    if 'told' in [x.get('how') for x in (i, c) if x]: summary += ' · TheIntroDB'
    if trouble: summary += ' · will try again later (%s)' % trouble
    event('detect', '%s — %s' % (name, summary))
    SEG_STATE['recent'].appendleft({'file': name, 'summary': summary, 'secs': round(time.time() - t0), 'at': time.time()})


def seg_worker():
    while True:
        _, _, src, peers, duration, name, key, ids = SEG_Q.get()
        with SEG_LOCK:
            job = SEG_JOBS.get(key)
            if not job or job['running']:
                continue                                # already done through a more urgent request
            job['running'] = True
        t0 = time.time()
        SEG_STATE['current'] = {'file': name, 'phase': 'Starting', 'done': 0, 'total': 1, 'started': t0}
        again = False
        try:
            analyse(src, peers, duration, name, ids)
        except Later:
            again = True
        except Exception as ex:
            why = str(ex) if isinstance(ex, BadSource) else type(ex).__name__
            log('segment analysis failed: %s' % why)
            try:
                res = _read_json(_seg_path(key), {})
                res.update(failed=True, complete=True, at=time.time(), path=unquote(urlparse(src).path))
                _write_json(_seg_path(key), res)
            except OSError: SEG_LOST[key] = time.time()  # the disk is full: without this it would begin again at once, and again
            SEG_STATE['recent'].appendleft({'file': name, 'summary': 'analysis failed (%s)' % why, 'secs': round(time.time() - t0), 'at': time.time()})
        finally:
            SEG_STATE['current'] = None
            with SEG_LOCK:
                SEG_JOBS.pop(key, None)
                if again: SEG_JOBS[key] = {'name': name, 'urgent': False, 'running': False}; SEG_Q.put((1, next(SEG_N), src, peers, duration, name, key, ids))


def fmt_t(x):
    x = int(x); return '%d:%02d' % (x // 60, x % 60)


def segments(src, peers, duration, urgent=True, ids=None):
    """What we know so far about this file's intro / credits; starts the analysis in the background if needed."""
    if ON_TV:                                            # the times others have found, the end of an intro checked by ear
        if ids and not duration: duration = info_for(src).get('duration', 0)
        try: hint = remembered('introdb %s %d' % (sorted(ids.items()), duration), ASK_AGAIN, lambda: told(ids, duration)) if ids and duration else {}
        except Exception as ex: log('TheIntroDB gave no answer: %s' % type(ex).__name__); hint = {}
        out = {'intro': as_told(hint.get('intro')), 'credits': as_told(hint.get('credits')), 'state': 'ready'}
        if not hint.get('intro') or 'pictures' not in can(): return out
        key = file_key(src); had = _read_json(_seg_path(key), {})
        if had.get('rules') == SEG_RULES and time.time() - had.get('at', 0) < 90 * 86400: return dict(out, intro=had.get('intro'))
        if time.time() - LISTENED.get(key, 0) < 600: return out
        if key not in LISTENING: LISTENING.add(key); threading.Thread(target=by_ear, args=(src, hint['intro'], key), daemon=True).start()
        return dict(out, intro=None, state='working')
    key = file_key(src)
    res = _read_json(_seg_path(key), None) or {}
    out = {'intro': res.get('intro'), 'credits': res.get('credits')}
    if time.time() - SEG_LOST.get(key, 0) < SEG_RETRY: return dict(out, state='ready')
    if res.get('complete'):
        want = set(file_key(p) for p in peers[:4])
        if res.get('failed'):
            settled = time.time() - res.get('at', 0) < (SEG_SOON if res.get('fails', 3) < 3 else SEG_RETRY)
        elif res.get('rules') != SEG_RULES:
            settled = False
        else:                                            # still no intro, but there are other episodes to compare with now: worth another go
            settled = bool(out['intro']) or not HAVE_FPCALC or not want or set(res.get('peers', [])) == want
            asked = res.get('asked') or {'at': 0}
            if ids and asked.get('n', ids['tmdb']) != ids['tmdb']: settled = False      # somebody has corrected the match
            if ids and not asked.get('known') and time.time() - asked['at'] > ASK_AGAIN: settled = False       # TheIntroDB may have heard of it by now
        if settled:
            return dict(out, state='ready')
    with SEG_LOCK:
        job = SEG_JOBS.get(key)
        if job is None or (urgent and not job['urgent'] and not job['running']):
            SEG_JOBS[key] = {'name': short_name(src), 'urgent': urgent, 'running': False}
            SEG_Q.put((0 if urgent else 1, next(SEG_N), src, peers, duration, short_name(src), key, ids))
    return dict(out, state='working')


# --- watch history shared between TVs (and kept across reinstalls): last-writer-wins per file, deletions are remembered
def _sync_path(profile):
    os.makedirs(SYNC_DIR, exist_ok=True)
    return os.path.join(SYNC_DIR, safe_name(profile) + '.json')


HIST = ('progress', 'watched', 'progDel', 'watchDel')


def _clean_hist(d):
    """Only well-formed rows: one odd value must not make every later sync fail."""
    def num(v): return isinstance(v, (int, float)) and not isinstance(v, bool)
    def row(v): return isinstance(v, dict) and num(v.get('pos')) and num(v.get('dur')) and num(v.get('at'))
    out = {}
    for sect in HIST:
        rows = d.get(sect) if isinstance(d, dict) else None
        out[sect] = {k: v for k, v in rows.items() if (row(v) if sect == 'progress' else num(v))} if isinstance(rows, dict) else {}
    # the shows and films that are followed: {number at TMDB, with an m before that of a film: {id, title, year, s, e, from, far, on, gone, at}}, see app.js
    def whole(v): return isinstance(v, int) and not isinstance(v, bool) and abs(v) < 1 << 53
    rows = d.get('shows') if isinstance(d, dict) else None
    out['shows'] = {}
    for k, v in list(rows.items())[:5000] if isinstance(rows, dict) else ():
        if not (re.match(r'^m?\d{1,12}$', str(k)) and isinstance(v, dict) and isinstance(v.get('id'), str) and isinstance(v.get('title'), str)): continue
        out['shows'][k] = dict({'id': v['id'][:200], 'title': v['title'][:200], 's': 0, 'e': 0, 'at': 0}, **{n: v[n] for n in ('year', 's', 'e', 'far', 'on', 'gone', 'at') if num(v.get(n))})
        since = v.get('from')                             # added by hand: the latest episode there was at that time
        if isinstance(since, list) and len(since) == 2 and whole(since[0]) and whole(since[1]): out['shows'][k]['from'] = since
    # matches somebody has corrected: {title in the library: {n: its number at TMDB, 0: it has none, -1: to be found as usual again, at}}
    rows = d.get('fixes') if isinstance(d, dict) else None
    out['fixes'] = {k[:300]: {'n': v['n'], 'at': v['at']} for k, v in list(rows.items())[:5000] if isinstance(v, dict) and whole(v.get('n')) and whole(v.get('at'))} if isinstance(rows, dict) else {}
    return out


def _load_sync(profile):
    return _clean_hist(_read_json(_sync_path(profile), {}))


def _merge_sync(a, b):
    out = {'progress': dict(a['progress']), 'watched': dict(a['watched']), 'progDel': dict(a['progDel']), 'watchDel': dict(a['watchDel'])}
    for k, v in b['progress'].items():
        if k not in out['progress'] or v.get('at', 0) > out['progress'][k].get('at', 0):
            out['progress'][k] = v
    for k, v in b['watched'].items():
        if v > out['watched'].get(k, 0):
            out['watched'][k] = v
    for k, v in b['progDel'].items():
        out['progDel'][k] = max(v, out['progDel'].get(k, 0))
    for k, v in b['watchDel'].items():
        out['watchDel'][k] = max(v, out['watchDel'].get(k, 0))
    for k in list(out['progress']):                       # a later deletion beats an earlier save, and vice versa
        if out['progDel'].get(k, 0) >= out['progress'][k].get('at', 0):
            del out['progress'][k]
    for k in list(out['watched']):
        if out['watchDel'].get(k, 0) >= out['watched'][k]:
            del out['watched'][k]
    shows = out['shows'] = {k: dict(v) for k, v in a['shows'].items()}
    for k, v in b['shows'].items():                       # the later choice counts, and the later episode, unless the later choice is a show that was just added by hand
        cur = shows.get(k)
        if cur is None: shows[k] = v; continue
        new, old = (v, cur) if v['at'] > cur['at'] else (cur, v)
        s, e = (new['s'], new['e']) if new['at'] > old['at'] and new['id'].startswith('t:~') else max((cur['s'], cur['e']), (v['s'], v['e']))
        shows[k] = dict(new, s=s, e=e, **({'far': old['far']} if 'far' in old and 'far' not in new else {}))
    fixes = out['fixes'] = dict(a['fixes'])
    for k, v in b['fixes'].items():
        if k not in fixes or v['at'] > fixes[k]['at']: fixes[k] = v
    return out


def sync(profile, incoming):
    with SYNC_LOCK:
        cur = _load_sync(profile)
        if incoming:
            new = _merge_sync(cur, _clean_hist(incoming))
            if new != cur: keep_day(profile); cur = new; _write_json(_sync_path(profile), cur)      # only then: the file's date is that of the last change
        return cur


# --- a copy of the watch history for every day on which it changed, so that a slip can be undone from the status page. Only on the Mac: the TV has no such page
DAYS_KEPT, DAY = 30, re.compile(r'^\d{4}-\d\d-\d\d( \d{4})?$')
DAYS_DIR = os.path.join(SYNC_DIR, 'days')


def _days(profile):
    d = os.path.join(DAYS_DIR, safe_name(profile))
    return d, sorted(f[:-5] for f in os.listdir(d) if f.endswith('.json') and DAY.match(f[:-5])) if os.path.isdir(d) else []


def keep_day(profile, now=False):
    """Before the first change on a new day: how it was until then, under the date of the last change. now: in any case, with the time as well."""
    p = _sync_path(profile)
    if ON_TV or not os.path.exists(p): return
    d, had = _days(profile); at = _mtime(p); day = time.strftime('%Y-%m-%d', time.localtime(at))
    if now: day = time.strftime('%Y-%m-%d %H%M')
    elif day in had or (had and day == time.strftime('%Y-%m-%d')): return
    try:
        os.makedirs(d, exist_ok=True); t = os.path.join(d, day + '.new'); shutil.copy2(p, t); os.replace(t, os.path.join(d, day + '.json'))
        for old in _days(profile)[1][:-DAYS_KEPT]: os.remove(os.path.join(d, old + '.json'))
    except OSError as ex: log('no copy of the watch history: %s' % type(ex).__name__)      # a full disk must not stop the history itself


def history():
    """For the status page: {profile: [{day, at, watched, begun}, …]}, the latest first."""
    out = {}
    for f in sorted(os.listdir(SYNC_DIR)) if os.path.isdir(SYNC_DIR) else ():
        if not f.endswith('.json'): continue
        if time.time() - _mtime(os.path.join(SYNC_DIR, f)) > 60 * 86400 and sum(x.endswith('.json') for x in os.listdir(SYNC_DIR)) > 1: continue      # a profile nobody uses any more
        d, days = _days(f[:-5]); rows = out[f[:-5]] = []
        for x in reversed(days):
            h = _clean_hist(_read_json(os.path.join(d, x + '.json'), {})); rows.append({'day': x, 'at': _mtime(os.path.join(d, x + '.json')), 'watched': len(h['watched']), 'begun': len(h['progress'])})
    return out


def _differences(profile, day):
    """What was different on that day, title by title: [{id, title, text, back: {what has to be merged into the history of today}}, …]"""
    d, days = _days(profile)
    if day not in days: raise BadSource('there is no copy of that day')
    then, now = _clean_hist(_read_json(os.path.join(d, day + '.json'), {})), _load_sync(profile)
    lib, inv = _read_json(LIB_FILE, {}), _read_json(os.path.join(PUTIO_DIR, 'inventory.json'), {}); there = set(inv.get('paths', [])); roots = tuple(r.rstrip('/') + '/' for r in inv.get('roots', []))
    ms = int(time.time() * 1000)                              # later than anything that is known, also if the TV's clock is a little ahead
    for h in (now, then):
        for x in [v['at'] for v in h['progress'].values()] + [v for s in ('watched', 'progDel', 'watchDel') for v in h[s].values()] + [v['at'] for s in ('shows', 'fixes') for v in h[s].values()]:
            if ms < x < ms + 864e5: ms = int(x)
    ms += 1; out, names = {}, {k: v['title'] for h in (then, now) for k, v in h['shows'].items()}
    def called(k):
        p = _up.unquote(k); r = lib.get(p); e = _episode(p)
        if r and r[1] == 'tv' and names.get(str(r[2])): return names[str(r[2])], 'S%d E%d' % (r[3], r[4])
        name = os.path.splitext(os.path.basename(p))[0]
        return (re.split(r'[ ._\-(\[]*S\d+[ ._]*E\d', name, flags=re.I)[0].replace('.', ' ') or name, 'S%d E%d' % e[1:]) if e else (name.replace('.', ' ') if ' ' not in name else name, '')
    def note(title, what, label, **back):
        g = out.setdefault(title, {'id': title, 'title': title, 'says': {}, 'back': {}})
        g['says'].setdefault(what, []).append(label)
        for sect, rows in back.items(): g['back'].setdefault(sect, {}).update(rows)
    keys = set(k for h in (then, now) for s in ('progress', 'watched') for k in h[s])
    for i, k in enumerate(sorted(keys, key=lambda k: (then['watched'].get(k) or (then['progress'].get(k) or {}).get('at') or ms, k))):      # in the order in which they were seen, those that weren't at that time last
        p = _up.unquote(k)
        if inv.get('complete') and roots and p.startswith(roots) and p not in there: continue                # deleted since: nothing to go back to
        w0, w1, p0, p1 = then['watched'].get(k), now['watched'].get(k), then['progress'].get(k), now['progress'].get(k)
        moved = bool(p0) != bool(p1) or bool(p0) and abs(p0['pos'] - p1['pos']) > 60
        if bool(w0) == bool(w1) and not moved: continue
        title, label = called(k); at = ms + i; back = {}
        if bool(w0) != bool(w1): back['watched' if w0 else 'watchDel'] = {k: at}
        if moved: back['progress' if p0 else 'progDel'] = {k: dict(p0, at=at) if p0 else at}
        what = 'stopped at' if moved and p0 else 'watched' if w0 and not w1 else 'not begun' if moved and not w0 else 'not watched' if w1 and not w0 else 'finished'
        note(title, what, (label + ' at ' if label else '') + fmt_t(p0['pos']) if what == 'stopped at' else label, **back)
    def stand(v): return 'not on the list' if v is None or v.get('gone') else 'followed' if v.get('on', 0 if v.get('far') else 1) else 'not followed'
    for k in sorted(set(then['shows']) | set(now['shows'])):
        a, b = then['shows'].get(k), now['shows'].get(k); s = stand(a)
        if s == stand(b) or a is None and not b.get('on'): continue                                      # one that came along with new files is no slip
        row = {x: y for x, y in (a or b).items() if x != 'gone'}
        note(row['title'], 'under Following: ' + s, '', shows={k: dict(row, at=ms, on=1 if s == 'followed' else 0, **({'gone': 1} if s == 'not on the list' else {}))})
    for k in sorted(set(then['fixes']) | set(now['fixes'])):
        a, b = (then['fixes'].get(k) or {'n': -1}), (now['fixes'].get(k) or {'n': -1})
        if a['n'] != b['n']: note(re.sub(r':(\d{4})$', r' (\1)', re.sub(r'^\w+:~?', '', k)), 'found on its own' if a['n'] == -1 else 'taken for another title', '', fixes={k: {'n': a['n'], 'at': ms}})
    for g in out.values():
        g['text'] = ' · '.join(what + (': ' if any(ls) else '') + ', '.join([x for x in ls if x][:6]) + (' and %d more' % (len(ls) - 6) if len(ls) > 6 else '') for what, ls in g.pop('says').items())
    return sorted(out.values(), key=lambda g: g['title'].lower())


def bring_back(profile, day, which):
    """These titles are to be as they were on that day. It is an ordinary change of today, so every TV takes it over; what is there now is kept as a copy, too."""
    if not isinstance(which, list) or not which: raise BadSource('nothing was chosen')
    with SYNC_LOCK:
        todo = [g for g in _differences(profile, day) if g['id'] in which]
        if not todo: raise BadSource('nothing of that is different any more')
        keep_day(profile, True); new = {}
        for g in todo:
            for sect, rows in g['back'].items(): new.setdefault(sect, {}).update(rows)
        _write_json(_sync_path(profile), _merge_sync(_load_sync(profile), _clean_hist(new)))
    BACK['at'] = int(time.time() * 1000)
    names = [g['title'] for g in todo]
    event('history', 'As on %s again: %s' % (time.strftime('%d %B', time.strptime(day[:10], '%Y-%m-%d')).lstrip('0'), ', '.join(names[:5]) + (' and %d more' % (len(names) - 5) if len(names) > 5 else '')))
    return {'ok': True, 'titles': len(names)}


BACK = {'at': 0}                                              # when that was done last: an open Lantern fetches its history again


# ---------------------------------------------------------------- what is coming up, as a calendar that a phone or computer can subscribe to
CAL_DIR = os.path.join(CONF_DIR, 'calendar')


def _cal_file(profile): return os.path.join(CAL_DIR, safe_name(profile) + '.json')


def _event_id(r): return r['k'] + ('-%d-%d' % (r['s'], r['e']) if 's' in r else '-' + re.sub(r'\W+', '', r['what']).lower())


def keep_calendar(profile, rows):
    """From the app, everything that is announced for what is followed: [{k: number at TMDB, title, date, s, e, name}, for a film {k, title, date, what}, …]. What is over stays for two months."""
    new, today = {}, datetime.date.today()
    for r in rows[:3000] if isinstance(rows, list) else ():
        try:
            if not re.match(r'^m?\d{1,12}$', r['k']) or not isinstance(r['title'], str): continue
            x = {'k': r['k'], 'title': r['title'][:200], 'date': datetime.datetime.strptime(r['date'], '%Y-%m-%d').strftime('%Y-%m-%d')}
            x.update({'s': int(r['s']), 'e': int(r['e']), 'name': str(r.get('name') or '')[:200]} if 's' in r else {'what': str(r['what'])[:40]})
        except (KeyError, TypeError, ValueError): continue
        new[_event_id(x)] = x
    p = _cal_file(profile); had = _read_json(p, {}).get('rows', [])
    for x in had:
        if (today - datetime.timedelta(days=60)).isoformat() <= x['date'] < today.isoformat(): new.setdefault(_event_id(x), x)
    out = sorted(new.values(), key=lambda x: (x['date'], x['title'], x.get('s', 0), x.get('e', 0)))
    if out != had: os.makedirs(CAL_DIR, exist_ok=True); _write_json(p, {'at': time.time(), 'rows': out})
    return {'ok': True, 'events': len(out)}


def _event_text(r): return ('S%d E%d' % (r['s'], r['e']) + (' · ' + r['name'] if r['name'] else '')) if 's' in r else r['what']


def calendar_ics(profile):
    j = _read_json(_cal_file(profile), {}); at = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(j.get('at', 0)))
    esc = lambda s: re.sub(r'([\\,;])', r'\\\1', s).replace('\n', ' ')
    out = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Lantern//Coming up//EN', 'CALSCALE:GREGORIAN', 'METHOD:PUBLISH', 'NAME:Lantern', 'X-WR-CALNAME:Lantern', 'REFRESH-INTERVAL;VALUE=DURATION:PT12H', 'X-PUBLISHED-TTL:PT12H']
    for r in j.get('rows', []):
        d = datetime.date.fromisoformat(r['date'])
        out += ['BEGIN:VEVENT', 'UID:%s@lantern' % _event_id(r), 'DTSTAMP:' + at, 'DTSTART;VALUE=DATE:' + d.strftime('%Y%m%d'), 'DTEND;VALUE=DATE:' + (d + datetime.timedelta(days=1)).strftime('%Y%m%d'),
                'SUMMARY:' + esc(r['title'] + (' S%d E%d' % (r['s'], r['e']) if 's' in r else ' · ' + r['what']))] + (['DESCRIPTION:' + esc(r['name'])] if r.get('name') else []) + ['TRANSP:TRANSPARENT', 'END:VEVENT']
    lines = []
    for l in out + ['END:VCALENDAR']:                           # at most 75 bytes to a line, and never half a character
        part = ''
        for c in l:
            if len((part + c).encode()) > 74: lines.append(part); part = ' '
            part += c
        lines.append(part)
    return '\r\n'.join(lines) + '\r\n'


def coming_up():
    """For the status page: the next dates in each calendar there is."""
    today, out = datetime.date.today().isoformat(), []
    for f in sorted(os.listdir(CAL_DIR)) if os.path.isdir(CAL_DIR) else ():
        rows = [r for r in _read_json(os.path.join(CAL_DIR, f), {}).get('rows', []) if r['date'] >= today]
        out.append({'profile': f[:-5], 'more': max(0, len(rows) - 7), 'next': [{'title': r['title'], 'text': _event_text(r), 'date': r['date']} for r in rows[:7]]})
    return out


# ---------------------------------------------------------------- housekeeping: forget cached data for files deleted from put.io
CLEAN_FILE = os.path.join(os.path.expanduser('~/.lantern-helper'), 'cleanup.json')
CLEAN_LOCK = threading.Lock()
KEEP_SOUND = 90 * 86400             # the sound of a deleted episode (about 50 KB) stays this long: the intro of the next new episode is recognised by it


def _mtime(p):
    try: return os.path.getmtime(p)
    except OSError: return 0


def _entry_paths():
    """(kind, key, path or None, delete-function) for every cached item that belongs to one media file."""
    out = []
    if os.path.isdir(FP_DIR):
        for f in os.listdir(FP_DIR):
            if f.endswith('.json'):
                p = os.path.join(FP_DIR, f); j = _read_json(p, {})
                out.append(('fingerprint', f[:-5], j.get('path'), p, lambda p=p: os.remove(p)))
    if os.path.isdir(SEG_DIR):
        for f in os.listdir(SEG_DIR):
            if f.endswith('.json'):
                p = os.path.join(SEG_DIR, f); j = _read_json(p, {})
                out.append(('intro/credits', f[:-5], j.get('path'), p, lambda p=p: os.remove(p)))
    if os.path.isdir(THUMBS):
        for f in os.listdir(THUMBS):
            d = os.path.join(THUMBS, f)
            if os.path.isdir(d):
                pt = os.path.join(d, 'path.txt')
                out.append(('thumbnails', f, read_bytes(pt).decode('utf-8', 'replace') if os.path.exists(pt) else None, d, lambda d=d: shutil.rmtree(d, ignore_errors=True)))
    return out


def _backfill(entries, inv):
    """Entries made before we recorded their path: recognise them by recomputing their key from the files that exist."""
    host = inv.get('host') or ''
    keys = {}
    for p in inv.get('paths', []):
        for enc in (_up.quote(p), _up.quote(p, safe="/()'!*~,[]")):
            keys[hashlib.sha1((host + enc).encode()).hexdigest()[:20]] = p
            keys[hashlib.sha1((host + enc).encode()).hexdigest()[:16]] = p
    fixed = 0
    for kind, key, path, loc, rm in entries:
        if path is None and key in keys:
            try:
                if kind == 'thumbnails':
                    with open(os.path.join(loc, 'path.txt'), 'w', encoding='utf-8') as fh:
                        fh.write(keys[key])
                else:
                    j = _read_json(loc, {}); j['path'] = keys[key]; _write_json(loc, j)
                fixed += 1
            except OSError:
                pass
    return fixed


def cleanup(force=False):
    """Remove cached data (fingerprints, intro/credits, thumbnails, watch-history rows) for files that are no longer on put.io."""
    with CLEAN_LOCK:
        now = time.time()
        inv = _read_json(os.path.join(PUTIO_DIR, 'inventory.json'), None)
        st = _read_json(CLEAN_FILE, {'missing': {}, 'removed': [], 'removedTotal': 0, 'invCount': 0})
        grace = float(conf().get('cleanup_grace_hours', 24)) * 3600
        st['graceHours'] = grace / 3600; st['last'] = now
        if not inv or not inv.get('complete') or not inv.get('paths') or now - inv.get('at', 0) > 48 * 3600:
            st['note'] = 'waiting for the put.io watcher to report which files exist'
            _write_json(CLEAN_FILE, st); return st
        existing = set(inv['paths']); roots = [r.rstrip('/') + '/' for r in inv.get('roots', [])]
        if st.get('invCount', 0) >= 10 and len(existing) < st['invCount'] * 0.5 and not force:
            if now - st.setdefault('shrunkAt', now) < max(grace, 3600):           # still that small a day later: then it is simply what is there now
                st['note'] = 'put.io listing shrank by more than half — waiting a while, in case it was incomplete'
                _write_json(CLEAN_FILE, st); return st
        st.pop('shrunkAt', None)
        st['invCount'] = len(existing); st['invAt'] = inv.get('at'); st.pop('note', None)
        entries = _entry_paths(); _backfill(entries, inv)
        entries = _entry_paths()
        gone = {}
        for kind, key, path, loc, rm in entries:
            if path and any(path.startswith(r) for r in roots) and path not in existing:
                if kind == 'fingerprint' and not force and now - _mtime(loc) < KEEP_SOUND: continue
                gone.setdefault(path, []).append((kind, rm))
        # watch history rows for those files too (only for paths under the folders the watcher manages)
        hist = {}
        if os.path.isdir(SYNC_DIR):
            for f in os.listdir(SYNC_DIR):
                if f.endswith('.json') and not f.endswith('.tmp'):
                    d = _read_json(os.path.join(SYNC_DIR, f), {})
                    for sect in ('progress', 'watched', 'progDel', 'watchDel'):
                        for k in list(d.get(sect, {})):
                            p = _up.unquote(k)
                            if any(p.startswith(r) for r in roots) and p not in existing:
                                hist.setdefault(p, []).append((f, sect, k))
        missing = st.setdefault('missing', {})
        for p in list(missing):
            if p in existing or (p not in gone and p not in hist) or not any(p.startswith(r) for r in roots):
                del missing[p]                                                  # it came back, nothing of it is left, or it is outside what we manage
        removed_now = []
        for p in set(gone) | set(hist):
            first = missing.setdefault(p, now)
            if force or now - first >= grace:
                for kind, rm in gone.get(p, []):
                    try: rm()
                    except OSError: pass
                for f, sect, k in hist.get(p, []):
                    path = os.path.join(SYNC_DIR, f)
                    with SYNC_LOCK:
                        d = _read_json(path, {})
                        d.get(sect, {}).pop(k, None)
                        _write_json(path, d)
                what = sorted(set([k for k, _ in gone.get(p, [])] + (['watch history'] if p in hist else [])))
                removed_now.append({'path': p, 'what': what, 'at': now})
                missing.pop(p, None)
        told = {r['path'] for r in st.get('removed', [])}
        removed_now = [r for r in removed_now if r['path'] not in told or r['what'] != ['watch history']]     # a TV's next sync brings the history of deleted files back: tidied up again, but not reported again
        if removed_now:
            st['removed'] = (removed_now + [r for r in st.get('removed', []) if r['path'] not in {x['path'] for x in removed_now}])[:500]; st['removedTotal'] = st.get('removedTotal', 0) + len(removed_now)
            event('cleanup', 'Removed cached data for %d file(s) deleted from put.io' % len(removed_now))
        st['pending'] = [{'path': p, 'since': t, 'hours_left': max(0, round((grace - (now - t)) / 3600, 1))} for p, t in missing.items() if p in gone or p not in told]
        _write_json(CLEAN_FILE, st)
        return st


def cleanup_loop():
    time.sleep(90)
    while True:
        for job in (cleanup, prune_thumbs):
            try:
                job()
            except Exception as ex:
                log('%s failed: %s' % (job.__name__, type(ex).__name__))
        time.sleep(1800)


# ---------------------------------------------------------------- new files, ready before anybody watches them
# The watcher on this Mac writes down which files are on put.io. One after the other they get their skip times and their seek pictures, while nobody is watching.
# Which film or episode a file is, the app says (/library); a new episode of a show it has named before is recognised by its file name.
READY_FILE, LIB_FILE = os.path.join(CONF_DIR, 'ready.json'), os.path.join(CONF_DIR, 'library.json')
READY = {'current': None, 'files': 0, 'done': 0, 'why': ''}
WATCHING = {'until': 0.0}                                   # somebody is watching a film, as far as this helper can tell
READY_EVERY = float(os.environ.get('LANTERN_READY_EVERY', 60))
EPISODE = re.compile(r'(?<![a-z])s(\d{1,4})[ ._-]{0,3}ep?[ ._]?(\d{1,4})(?!\d)|(?:^|[ ._\-\[(])(\d{1,2})x(\d{2,3})(?=[ ._\-\])]|$)', re.I)


def in_use(): WATCHING['until'] = time.time() + 150         # the app says it is there every minute


def _busy():
    """Why this isn't the moment for work that can wait; '' if it is."""
    if time.time() < WATCHING['until'] or any(s['proc'].poll() is None for s in list(SESSIONS.values())): return 'somebody is watching'
    if _read_json(os.path.join(PUTIO_DIR, 'status.json'), {}).get('state') == 'working': return 'the watcher is working'
    return ''


def learn_library(rows):
    """[[path as the app writes it, 'tv' or 'movie', TMDB number, season, episode], …]"""
    ok = lambda r: isinstance(r, list) and len(r) == 5 and isinstance(r[0], str) and r[0].startswith('/') and r[1] in ('tv', 'movie') and all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in r[2:])
    if not isinstance(rows, list) or len(rows) > 50000 or not all(map(ok, rows)): raise BadSource('unexpected data')
    new = {_up.unquote(r[0]): r for r in rows}
    if new != _read_json(LIB_FILE, {}): _write_json(LIB_FILE, new)
    return {'ok': True, 'files': len(new)}


def _fold(s):
    s = unicodedata.normalize('NFD', re.sub(r'\(\d{4}\)|\b(19|20)\d{2}\b', '', s.replace('_', ' ')).lower().replace('&', 'and'))
    return ''.join(c for c in s if c.isalnum())


def _episode(path):
    """'/Media/The Simpsons S05E09.mkv' -> ('thesimpsons', 5, 9); None if the name doesn't say."""
    *dirs, name = path.strip('/').split('/'); m = EPISODE.search(os.path.splitext(name)[0])
    if not m: return None
    title = _fold(name[:m.start()])
    for d in reversed(dirs[1:]):                            # only a number in the file name: then the folder has the title
        if not title: title = _fold(re.split(r'[ ._\-(\[]*(?<![a-z])(?:season|series|s)[ ._\-]*\d', d, flags=re.I)[0])
    return (title, int(m[1] or m[3]), int(m[2] or m[4])) if title else None


def _which(path, lib, shows):
    """The title at TMDB, for TheIntroDB. None if nobody has told yet: then the film itself has to do."""
    if path in lib: _, kind, n, s, e = lib[path]; return {'tmdb': n, 'kind': kind, 's': s, 'e': e}
    ep = _episode(path)
    return {'tmdb': shows[ep[0]], 'kind': 'tv', 's': ep[1], 'e': ep[2]} if ep and ep[0] in shows else None


def _neighbours(path, paths, lib):
    """Episodes of the same season, the nearest first: the intro is what they all have in common. Of two copies the one the app plays."""
    me = _episode(path); near = {}
    for p in sorted(paths, key=lambda p: p not in lib) if me else []:
        ep = _episode(p)
        if ep and ep[:2] == me[:2] and ep[2] != me[2]: near.setdefault(ep[2], p)
    return [near[n] for n in sorted(near, key=lambda n: (abs(n - me[2]), n))][:4]


def _address_of(path, lib, cfg):
    u = urlparse(cfg.get('webdav') or 'https://webdav.put.io')
    way = lib[path][0] if path in lib else u.path.rstrip('/') + _up.quote(path)
    login = '%s:%s@' % (_up.quote(cfg['username'], safe=''), _up.quote(cfg.get('password', ''), safe='')) if cfg.get('username') else ''
    return '%s://%s%s%s%s' % (u.scheme, login, u.hostname, ':%d' % u.port if u.port else '', way)


def _get_ready(src, ids, peers):
    """-> how many seek pictures there are now, or None if somebody began to watch in the meantime"""
    now = READY['current'] = {'file': short_name(src), 'phase': 'Skip times', 'done': 0, 'total': 0, 'started': time.time()}
    length = info_for(src).get('duration') or 0
    while segments(src, peers, length, False, ids)['state'] == 'working': stay_awake(120); time.sleep(1)
    if room(THUMBS) > THUMB_LIMIT * 0.85: return 0                                 # the oldest would have to go for them
    todo = list(range(0, max(1, int(length) - 1), 10)); now.update(phase='Seek pictures', total=len(todo)); bad = 0
    with ThreadPoolExecutor(2) as pool:
        def one(t):
            try: return bool(thumb(src, t))
            except (BadSource, OSError, subprocess.SubprocessError): return False
        for i in range(0, len(todo), 8):
            if _busy(): return None
            stay_awake(120); bad += list(pool.map(one, todo[i:i + 8])).count(False); now['done'] = min(len(todo), i + 8)
            if bad > 12: raise SourceError('server', 'no pictures')
    return len(todo) - bad


def get_ready():
    """Look for a file that isn't ready yet and see to it. -> was there one?"""
    inv = _read_json(os.path.join(PUTIO_DIR, 'inventory.json'), {}); cfg = _read_json(os.path.join(PUTIO_DIR, 'config.json'), {}); now = time.time()
    if not inv.get('complete') or not inv.get('paths') or now - inv.get('at', 0) > 48 * 3600: READY.update(files=0, why='waiting for the put.io watcher'); return False
    lib, had, told_at = _read_json(LIB_FILE, {}), _read_json(READY_FILE, {}), _mtime(LIB_FILE)
    st = {p: had.get(p) or {'first': now if had else 0} for p in inv['paths']}        # when it was first seen; 0: before all this
    shows = {_episode(p)[0]: r[2] for p, r in lib.items() if r[1] == 'tv' and _episode(p)}
    taken = {_episode(p) for p in lib} - {None}; todo = []
    for p, x in st.items():
        ids = _which(p, lib, shows); want = '%d %s' % (SEG_RULES, sorted(ids.items()) if ids else '')
        if p not in lib and _episode(p) in taken and x['first'] < told_at: x['as'] = 'twin'; continue                 # the app plays another copy of it
        if x.get('as') != want or x.get('again', now + 1) < now:
            if x.get('wait', 0) < now: todo.append((x['first'], p, ids, want))
    if st != had: _write_json(READY_FILE, st)
    READY.update(files=len(st), done=len([p for p in st if st[p].get('as')]), why=_busy() if todo else '')
    if not todo or READY['why']: return False
    _, p, ids, want = max(todo, key=lambda t: (t[0], t[1])); x = st[p]              # the newest first
    src = _address_of(p, lib, cfg); t0 = time.time()
    try:
        n = _get_ready(src, ids, [_address_of(q, lib, cfg) for q in _neighbours(p, inv['paths'], lib)])
        if n is None: return False
        seen = _read_json(_seg_path(file_key(src)), {}); x.pop('wait', None); x.pop('fails', None); first = 'as' not in x
        x.update({'as': want, 'at': time.time(), 'pics': n})
        if seen.get('failed') or (ids and not (seen.get('asked') or {}).get('known') and now - x['first'] < 14 * 86400): x['again'] = time.time() + ASK_AGAIN      # TheIntroDB gets to know a new episode within days
        else: x.pop('again', None)
        if first: event('ready', '%s is ready to watch: skip times and %d seek pictures (%d s)' % (short_name(src), n, time.time() - t0))
    except Exception as ex:
        x['fails'] = x.get('fails', 0) + 1; x['wait'] = time.time() + min(86400, 600 * 4 ** x['fails'])
        log('%s could not be made ready: %s' % (short_name(src), ex if isinstance(ex, BadSource) else type(ex).__name__))
    finally: READY['current'] = None
    _write_json(READY_FILE, st)
    return True


def ready_loop():
    time.sleep(READY_EVERY)
    while True:
        try: more = get_ready()
        except Exception as ex: log('getting new files ready failed: %s' % type(ex).__name__); more = False
        time.sleep(1 if more else READY_EVERY)


# ---------------------------------------------------------------- keeping this Mac awake while the TV is using it
AWAKE = {'until': 0.0, 'proc': None}


def stay_awake(seconds=1800):
    """Lantern checks in every few minutes while it is open; without this the Mac could fall asleep in the middle of an episode."""
    AWAKE['until'] = max(AWAKE['until'], time.time() + seconds)


def awake_loop():
    if not shutil.which('caffeinate'):                         # macOS only
        return
    while True:
        need = time.time() < AWAKE['until'] or SEG_STATE['current'] is not None
        p = AWAKE['proc']
        if need and (p is None or p.poll() is not None):
            try: AWAKE['proc'] = subprocess.Popen(['caffeinate', '-i', '-w', str(os.getpid())])
            except OSError as ex: log('this Mac may fall asleep: %s' % type(ex).__name__)
        elif not need and p is not None:
            p.terminate(); p.wait(); AWAKE['proc'] = None
        time.sleep(10)


# --- status page data
def _tail(path, n=40):
    try:
        with open(path, 'rb') as f:
            f.seek(0, 2); size = f.tell(); f.seek(max(0, size - 20000))
            return f.read().decode('utf-8', 'replace').splitlines()[-n:]
    except Exception:
        return []


def _launchd():
    out = {}
    try:
        for line in subprocess.check_output(['launchctl', 'list'], timeout=5).decode().splitlines():
            parts = line.split('\t')
            if len(parts) == 3 and parts[2].startswith('io.github.craigjduffy.lantern.'):
                out[parts[2]] = {'pid': None if parts[0] == '-' else int(parts[0]), 'exit': parts[1]}
    except Exception:
        pass
    return out


SLOW = {}


def remembered(name, seconds, fn):
    """The status page asks every 2 seconds; things that hardly change or cost a program start are looked up less often."""
    c = SLOW.get(name)
    if not c or time.time() - c[0] > seconds:
        c = SLOW[name] = (time.time(), fn())
    return c[1]


def card_address(ip):
    """The hardware address of the network card with this IP address: the TV can wake this computer with it."""
    tool = '/sbin/ifconfig'                                    # launchd starts the helper without /sbin in its PATH
    try: text = subprocess.run([tool if os.path.exists(tool) else 'ifconfig'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5).stdout.decode('utf-8', 'replace')
    except (OSError, subprocess.SubprocessError): return ''
    for part in re.split(r'\n(?=\S)', text):
        if re.search(r'\binet %s\b' % re.escape(ip), part):
            m = re.search(r'\bether ([0-9a-f:]{17})\b', part)
            return m[1] if m and m[1] != '02:00:00:00:00:00' else ''      # that is what macOS says instead of the real one to programs without the right to know
    return ''


# --- what Lantern keeps, and how much room that takes
KEPT = (('Seek pictures', THUMBS), ('Audio fingerprints', FP_DIR), ('Intro and credits times', SEG_DIR), ('Learned faces', FACE_DIR), ('Downloaded subtitles', SUB_CACHE), ('Watch history', SYNC_DIR))
TVS = {}                                                    # address of a TV -> (bytes Lantern keeps there, when it said so)


def room(*places):
    """How much of the disk these files and folders take, in bytes."""
    n = 0
    for p in places:
        for d, _, files in os.walk(p) if os.path.isdir(p) else [(os.path.dirname(p), [], [os.path.basename(p)])]:
            for f in files:
                try: n += 0 if f == '.DS_Store' else os.lstat(os.path.join(d, f)).st_blocks * 512
                except OSError: pass                        # not there, or gone in the meantime
    return n


def _kept():
    known = [p for _, p in KEPT]
    rest = [p for p in (os.path.join(CONF_DIR, n) for n in os.listdir(CONF_DIR)) if p not in known] if os.path.isdir(CONF_DIR) else []
    return [(name, room(p)) for name, p in KEPT] + [('Program, settings, logs', room(PUTIO_DIR, *rest))]


# ---------------------------------------------------------------- subtitles from elsewhere: moved until they fit what is said
# Speech is louder than what is around it. A few places of the film are listened to, until it is clear; then the lines are pushed along until they lie on the loud bits, for each of the usual speeds.
FIT_FILE, FIT_RULES = os.path.join(SUB_CACHE, 'fits.json'), 1
FIT_LOCK, FITTING = threading.Lock(), {}                       # key -> how often it has failed, or 'now'
FIT_PLACES, FIT_SECS, FIT_REACH, FIT_STEP = 12, 50, 90, 100    # places, seconds each; how far the lines may be off; steps a second
FIT_RATES = (1.0, 25 / 23.976, 23.976 / 25, 25 / 24.0, 24 / 25.0, 24 / 23.976, 23.976 / 24)
try: ones = int.bit_count                                      # from Python 3.10
except AttributeError:
    def ones(x): return bin(x).count('1')


def loudness(pcm):
    """Of every hundredth of a second, as a logarithm. pcm: 16 bit, 8000 a second"""
    a = array.array('h'); a.frombytes(pcm[:len(pcm) // 2 * 2]); n = 8000 // FIT_STEP
    return [math.log10(sum(map(operator.mul, x, x)) + 1000.0) for x in (a[i:i + n] for i in range(0, len(a) - n + 1, n))]


def is_speech(e):
    """Which of these moments are louder than usual there? -> bits, the first one lowest, twenty a second"""
    n, sums, marks, block, out = len(e), [0.0], [], 10 * FIT_STEP, 0
    for v in e: sums.append(sums[-1] + v)
    for i in range(0, n, block):
        x = sorted(e[max(0, i - block):i + 2 * block]); marks.append((x[int(len(x) * .1)], x[int(len(x) * .95)]))
    for k, i in enumerate(range(0, n, FIT_STEP // 20)):
        lo, hi = marks[i // block]; a, b = max(0, i - 6), min(n, i + 7)
        if hi - lo > .5 and (sums[b] - sums[a]) / (b - a) > (lo + hi) / 2: out |= 1 << k
    return out


def best_fit(places, lines, dur):
    """places: [(from when, loudness), …], lines: [[from, to, letters], …] -> {shift, rate, good: 0 to 1, sure}: a line belongs at its time * rate + shift"""
    n = int((dur + 2 * FIT_REACH) * 20); span = FIT_REACH * 20; top = None
    heard = [(int((t + FIT_REACH) * 20), is_speech(e), (len(e) + 4) // 5) for t, e in places]; total = sum(h[2] for h in heard); s = sum(ones(h[1]) for h in heard)
    if not s or s == total: return {'shift': 0, 'rate': 1, 'good': 0, 'sure': False}
    for rate in FIT_RATES:
        m = 0; row = []
        for a, b, c in lines:                                  # a line stays on the screen for longer than it takes to say it
            i, j = int((a * rate + FIT_REACH) * 20), int((min(b, a + .4 + c / 14.0) * rate + FIT_REACH) * 20)
            if 0 <= i < j < n: m |= ((1 << (j - i)) - 1) << i
        for k in range(-span, span + 1):
            c = t = 0
            for at, x, l in heard:
                w = (m >> (at - k)) & ((1 << l) - 1) if at >= k else 0; c += ones(w & x); t += ones(w)
            d = s * (total - s) * t * (total - t); row.append((total * c - s * t) / math.sqrt(d) if d > 0 else 0.0)
        i = max(range(len(row)), key=row.__getitem__)
        if not top or row[i] > top[0]: top = (row[i], rate, i, row)
    good, rate, i, row = top; rest = [v for j, v in enumerate(row) if abs(j - i) > 40]; mean = sum(rest) / len(rest)
    clear = (good - mean) / math.sqrt(sum((v - mean) ** 2 for v in rest) / len(rest) or 1); shift = (i - span) / 20.0
    # where a line begins it gets louder: that tells it to a few hundredths
    r, at = FIT_STEP // 4, []
    for t, e in places:
        x = [0.0]
        for v in e: x.append(x[-1] + v)
        at += [(x, int((a * rate + shift - t) * FIT_STEP), len(e)) for a, _, _ in lines if -2 < a * rate + shift - t < FIT_SECS + 2]
    def rise(d):
        v = [x[i + d + r] - 2 * x[i + d] + x[i + d - r] for x, i, l in at if r <= i + d < l - r]; return sum(v) / len(v) if v else -1e9
    shift += max(range(-60, 61, 2), key=rise) / float(FIT_STEP) - .1      # people expect a line a moment before it is said
    return {'shift': round(shift, 2), 'rate': rate, 'good': round(good, 3), 'clear': round(clear, 1), 'sure': good >= .22 and clear >= 4.7 and good > 1.7 * max(rest)}     # tried with six episodes: the lines of another one never meet two of these, the right ones all three


def _listen(src, lines, track):
    """Yields the sound of three places at a time, spread over the film, each where most is said there. If there is a middle channel, only that: it is where people talk."""
    info = info_for(src); dur, tracks = info['duration'], info['audio']; n = track if 0 <= track < len(tracks) else 0; url = resolve_cached(src); part = dur * .92 / FIT_PLACES
    if part < FIT_SECS: return                                 # under eleven minutes: too short to tell
    spots = [max((dur * .04 + part * i + (part - FIT_SECS) * x / 8 for x in range(9)), key=lambda t: sum(1 for l in lines if t < l[0] < t + FIT_SECS)) for i in (1, 10, 5, 3, 8, 7, 0, 11, 4, 2, 9, 6)]
    def one(t):
        r = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-ss', '%.2f' % t, '-t', str(FIT_SECS), '-i', url, '-map', '0:a:%d' % n, '-af', ('pan=mono|c0=FC,' if (tracks[n].get('channels') or 2) > 4 else '') + 'highpass=f=300,lowpass=f=3400',
                            '-ac', '1', '-ar', '8000', '-f', 's16le', '-'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=240)
        return t, loudness(r.stdout)
    with ThreadPoolExecutor(3) as pool:
        for i in range(0, max(6, min(FIT_PLACES, int(1e9 / FIT_SECS / ((info['container']['bitrate'] or 8e6) / 8)))), 3):      # at most a gigabyte, or what six places are
            yield [(t, e) for t, e in pool.map(one, spots[i:i + 3]) if len(e) > FIT_SECS * FIT_STEP / 2], dur


def _fit(key, src, lines, track):
    t0, got = time.time(), []
    try:
        for more, dur in _listen(src, lines, track):
            got += more
            if len(got) < 3: continue
            res = best_fit(got, lines, dur)
            if res['sure']: break
        if len(got) < 3: raise RuntimeError('too little sound')
        with FIT_LOCK:
            all_ = _read_json(FIT_FILE, {}); all_[key] = dict(res, rules=FIT_RULES, at=time.time(), heard=len(got))
            os.makedirs(SUB_CACHE, exist_ok=True); _write_json(FIT_FILE, dict(sorted(all_.items(), key=lambda x: -x[1].get('at', 0))[:400])); FITTING.pop(key, None)
        event('subtitles', '%s: %s, took %d s' % (short_name(src), 'no telling whether the subtitles fit' if not res['sure'] else 'the subtitles fit' if res['rate'] == 1 and abs(res['shift']) < .4 else
            'the subtitles were %s' % ('made for another speed' if res['rate'] != 1 else '%.1f s too %s' % (abs(res['shift']), 'early' if res['shift'] > 0 else 'late')), time.time() - t0))
    except Exception as ex:
        log('subtitles could not be fitted: %s' % type(ex).__name__)
        with FIT_LOCK: FITTING[key] = FITTING.get(key + '?', 0) + 1; FITTING[key + '?'] = FITTING[key]


def subfit(src, lines, track):
    """Asked again and again by the player until it is known. -> {state: 'working' or 'ready', shift, rate, sure}"""
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 1e6
    if not isinstance(lines, list) or not all(isinstance(l, list) and len(l) == 3 and all(map(num, l)) for l in lines): raise BadSource('unexpected data')
    if len(lines) < 40 or len(lines) > 8000 or not shutil.which('ffmpeg'): return {'state': 'ready', 'sure': False}
    key = hashlib.sha1((file_key(src) + json.dumps([lines, track])).encode()).hexdigest()[:20]
    had = _read_json(FIT_FILE, {}).get(key)
    if had and had.get('rules') == FIT_RULES: return {'state': 'ready', 'sure': had['sure'], 'shift': had['shift'], 'rate': had['rate']}
    with FIT_LOCK:
        if isinstance(FITTING.get(key), int) and FITTING[key] > 1: return {'state': 'ready', 'sure': False}
        if FITTING.get(key) != 'now': FITTING[key] = 'now'; threading.Thread(target=_fit, args=(key, src, lines, track), daemon=True).start()
    return {'state': 'working'}


# ---------------------------------------------------------------- does everything still work?
HEALTH_FILE = os.path.join(CONF_DIR, 'health.json')            # since: when each trouble was first seen; off: the watcher was stopped by hand


def troubles():
    """What somebody ought to know about, as [{id, title, text, since}]. What may pass by itself is only told after a while."""
    if ON_TV: return []
    now, old, out, since = time.time(), _read_json(HEALTH_FILE, {}), [], {}
    def add(id, title, text, patience=0):
        t = since[id] = min(old.get('since', {}).get(id, now), now)
        if now - t >= patience: out.append({'id': id, 'title': title, 'text': text, 'since': t})
    st, cfg = _read_json(os.path.join(PUTIO_DIR, 'status.json'), {}), _read_json(os.path.join(PUTIO_DIR, 'config.json'), {})
    if os.path.exists(os.path.expanduser('~/Library/LaunchAgents/io.github.craigjduffy.lantern.putio.plist')):
        runs = (remembered('launchd', 4, _launchd).get('io.github.craigjduffy.lantern.putio') or {}).get('pid')
        if not runs:
            if not old.get('off'): add('watcher', 'Watcher isn\u2019t running', 'That is the part on the Mac that converts new files on put.io with sound the TV can\u2019t play. The Mac\u2019s status page has a button to start it.', 600)
        elif st.get('state') == 'idle' and now - st.get('lastPass', now) > max(3600, 3 * float(cfg.get('interval') or 300)):
            add('stuck', 'Watcher is stuck', 'The put.io watcher on the Mac hasn\u2019t looked for new files since %s. Stopping and starting it on the Mac\u2019s status page may help.' % time.strftime('%H:%M on %d %B', time.localtime(st['lastPass'])), 900)
        if runs and st.get('token') == 'refused':
            add('token', 'put.io token refused', 'put.io no longer accepts the upload token, so files the Mac has converted can\u2019t be uploaded. Make a new token at app.put.io/oauth and put it into config.json in the folder .lantern-putio on the Mac, as oauth_token.')
        if runs and st.get('problem'):
            add('putio', 'Watcher has a problem', 'The put.io watcher on the Mac says: ' + redact(st['problem']), 300 if 'refused the login' in st['problem'] else 3600)
        state = _read_json(os.path.join(PUTIO_DIR, 'state.json'), {}); hurt = _damaged(state)
        if hurt:                                               # another file: another number, so that it is told although the last one was hidden
            first = max(hurt, key=lambda k: hurt[k].get('looked', 0)); name = os.path.splitext(short_name(first))[0]
            add('damaged ' + hashlib.sha1('|'.join(sorted(hurt)).encode()).hexdigest()[:8], 'Damaged file' if len(hurt) == 1 else '%d damaged files' % len(hurt),
                '%s seems to be damaged. %s%s You may want to get it again.' % (name, hurt[first]['bad'], '' if len(hurt) == 1 else ' The Mac\u2019s status page lists the others.'))
        lost = [short_name(k) for k, v in _problems(state).items() if not v.get('waiting') and v.get('n', 0) >= int(cfg.get('max_attempts') or 3)]
        if lost: add('failed', '%d file%s not converted' % (len(lost), 's' if len(lost) > 1 else ''), 'The Mac has given up on ' + ', '.join(lost[:3]) + (' and others' if len(lost) > 3 else '') + '. Its status page says why.')
    try: free = shutil.disk_usage(os.path.expanduser('~')).free
    except OSError: free = 1e12
    if free < 5e9: add('disk', 'Mac disk almost full', 'The Mac has only %.1f GB left, too little for converting films.' % (free / 1e9))
    if not shutil.which('ffmpeg'): add('ffmpeg', 'FFmpeg is missing', 'Without it the Mac can\u2019t convert or prepare anything. It comes back with: brew install ffmpeg')
    if TURNED_AWAY['subdl']: add('subdl', 'SubDL key refused', 'SubDL no longer accepts the key, so subtitles can\u2019t be searched for online. The key is in config.json in the folder .lantern-helper on the Mac.')
    if since != old.get('since', {}):
        try: _write_json(HEALTH_FILE, dict(old, since=since))
        except OSError: pass                                   # no room for it: still better to say so than to say nothing
    return out


def puts():
    """Where the watcher puts what it has converted. Lantern on the TV knows whether it reads that folder."""
    cfg = _read_json(os.path.join(PUTIO_DIR, 'config.json'), {})
    if not cfg.get('username') or not os.path.exists(os.path.expanduser('~/Library/LaunchAgents/io.github.craigjduffy.lantern.putio.plist')): return None
    return {'host': urlparse(cfg.get('webdav') or 'https://webdav.put.io').hostname, 'folder': str(cfg.get('dest') or 'LG').strip('/'), 'from': str(cfg.get('source') or 'Infuse').strip('/')}


def health_loop():
    """So that it is known since when, even if nobody asks."""
    while True:
        for f in os.listdir(SYNC_DIR) if os.path.isdir(SYNC_DIR) else ():
            if f.endswith('.json'):
                with SYNC_LOCK: keep_day(f[:-5])
        time.sleep(600)
        try: remembered('troubles', 60, troubles)
        except Exception as ex: log('troubles failed: %s' % type(ex).__name__)


# ---------------------------------------------------------------- a Sonos soundbar: Night Sound and Speech Enhancement
SONOS_FILE = os.path.join(CONF_DIR, 'sonos.json')              # where it is; auto: from what hour Night Sound is on (24: midnight, 0: only by hand), until MORNING; did: the evening for which it has been switched on; back: it still has to be switched off
SONOS_EQ, SONOS_LOCK, MORNING = {'night': 'NightMode', 'speech': 'DialogLevel'}, threading.RLock(), 7
SONOS_NS = 'urn:schemas-upnp-org:service:RenderingControl:1'
SONOS = {'none': 0, 'alone': 0}                                # none: when the search last found nothing; alone, on the TV: when the app said that the Mac is away, 0: it is there
AT_HOME_ONLY = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # never through a proxy


def _sonos_eq(at, name, value=None):
    do = 'GetEQ' if value is None else 'SetEQ'
    body = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body><u:%s xmlns:u="%s"><InstanceID>0</InstanceID>'
            '<EQType>%s</EQType>%s</u:%s></s:Body></s:Envelope>' % (do, SONOS_NS, name, '' if value is None else '<DesiredValue>%d</DesiredValue>' % value, do))
    with AT_HOME_ONLY.open(urllib.request.Request('http://%s/MediaRenderer/RenderingControl/Control' % at, body.encode(), {'Content-Type': 'text/xml; charset="utf-8"', 'SOAPACTION': '"%s#%s"' % (SONOS_NS, do)}), timeout=4) as r:
        m = re.search(r'<CurrentValue>(\d+)<', r.read(1 << 16).decode('utf-8', 'replace'))
    return bool(int(m[1])) if m else None


def _sonos_call():
    """All players at home, by asking who is there."""
    if 'LANTERN_SONOS' in os.environ: return [x for x in os.environ['LANTERN_SONOS'].split(',') if x]
    found = set(); s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.settimeout(0.3); s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        for i in range(3):
            s.sendto(b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 1\r\nST: urn:schemas-upnp-org:device:ZonePlayer:1\r\n\r\n', ('239.255.255.250', 1900))
            end = time.time() + 1
            while time.time() < end:
                try: d, a = s.recvfrom(2048)
                except OSError: continue
                if b'ZonePlayer' in d: found.add(a[0] + ':1400')
    except OSError: pass                                          # no network
    finally: s.close()
    return sorted(found)


def _sonos_find():
    """The one with a television on it: only that one knows Night Sound. -> {at, name, room} or None"""
    for at in _sonos_call():
        try:
            if _sonos_eq(at, SONOS_EQ['night']) is None: continue
            with AT_HOME_ONLY.open('http://%s/xml/device_description.xml' % at, timeout=4) as r: x = r.read(1 << 18).decode('utf-8', 'replace')
        except (OSError, http.client.HTTPException): continue
        get = lambda tag: html_text((re.search('<%s>([^<]*)<' % tag, x) or ['', ''])[1])
        return {'at': at, 'name': get('modelName') or 'Sonos', 'room': get('roomName')}
    return None


def html_text(s): return s.replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"').replace('&apos;', "'").replace('&amp;', '&').strip()


def sonos(change=None, by_hand=True):
    """What is it set to? change: {'night': 0 or 1, 'speech': 0 or 1, 'auto': hour}"""
    change = change or {}
    if any(k not in ('night', 'speech', 'auto') or not isinstance(v, (int, bool)) for k, v in change.items()) or change.get('auto', 0) not in (0, 20, 21, 22, 23, 24): raise BadSource('unexpected data')
    with SONOS_LOCK:
        st = _read_json(SONOS_FILE, {}); new = dict(st)
        if 'auto' in change: new['auto'] = int(change['auto'])
        if 'auto' in change and change['auto'] != st.get('auto', 0): new.pop('did', None)      # a new hour counts from tonight
        said = None
        for again in (False, True):
            if again or not new.get('at'):                              # it may have a new address
                if time.time() - SONOS['none'] < 600: break
                got = _sonos_find()
                if not got: SONOS['none'] = time.time(); break
                new.update(got)
            try:
                for k in SONOS_EQ:
                    if k in change: _sonos_eq(new['at'], SONOS_EQ[k], int(bool(change[k])))
                said = {k: _sonos_eq(new['at'], SONOS_EQ[k]) for k in SONOS_EQ}; break
            except (OSError, http.client.HTTPException): pass
        if said and 'night' in change and by_hand: new.update({'did': _evening(), 'back': True} if _late(new.get('auto', 0)) else {'back': False})      # somebody decides: at night until the morning, by day for good
        if new != st: _write_json(SONOS_FILE, new)
        return dict({'found': bool(said), 'auto': new.get('auto', 0)}, **dict(said, name=new.get('name', ''), room=new.get('room', '')) if said else {})


def _evening(now=None):
    """The evening this moment belongs to: the small hours are still part of the one before."""
    return time.strftime('%Y-%m-%d', time.localtime((now or time.time()) - MORNING * 3600))


def _late(h, now=None):
    hour = time.localtime(now or time.time()).tm_hour
    return bool(h) and (hour < MORNING or hour >= h)


def sonos_evening(now=None, may=True):
    """Night Sound by itself: once an evening, so that whoever switches it off again has the last word, and off in the morning. may: is it our turn to switch it on?"""
    with SONOS_LOCK:
        st = _read_json(SONOS_FILE, {}); day, late = _evening(now), _late(st.get('auto', 0), now)
        if late and st.get('did') != day:
            if not may: return
            was = sonos()
            if not was['found']: return
            _write_json(SONOS_FILE, dict(_read_json(SONOS_FILE, {}), back=True))      # first of all: what can't be noted down would never be switched off again
            if not was['night'] and not sonos({'night': 1}, False)['found']: return
            _write_json(SONOS_FILE, dict(_read_json(SONOS_FILE, {}), did=day, back=True))
            if not was['night']: log('Night Sound is on until %d in the morning' % MORNING); event('sonos', 'Night Sound switched on for the evening')
        elif not late and st.get('back'):
            if not sonos({'night': 0}, False)['found']: return
            _write_json(SONOS_FILE, dict(_read_json(SONOS_FILE, {}), back=False)); log('Night Sound is off again'); event('sonos', 'Night Sound switched off again')


def sonos_loop():
    while True:
        time.sleep(float(os.environ.get('LANTERN_SONOS_EVERY', 60)))
        try: sonos_evening(may=not ON_TV or time.time() - SONOS['alone'] < 6 * 3600)
        except Exception as ex: log('the Sonos could not be switched: %s' % type(ex).__name__)


def storage(work):
    """For the status page: every part of Lantern with its size, here and on the TVs. The last two hold whole films, but only for as long as they are needed."""
    now = time.time()
    return {'parts': remembered('kept', 60, _kept) + remembered('passing', 5, lambda: [('Sound conversion while playing', room(ROOT)), ('Watcher’s conversions', room(work))]),
            'thumbLimit': THUMB_LIMIT, 'tvs': [{'ip': ip, 'bytes': n, 'at': at} for ip, (n, at) in sorted(TVS.items()) if now - at < 7 * 86400]}


def _ffmpeg_version():
    if not shutil.which('ffmpeg'):
        return 'missing'
    return subprocess.run(['ffmpeg', '-version'], capture_output=True, text=True).stdout.split('\n')[0]


SERVICES = {'watcher': 'io.github.craigjduffy.lantern.putio', 'helper': 'io.github.craigjduffy.lantern.helper'}


def service_control(name, action):
    label = SERVICES.get(name)
    if not label or action not in ('stop', 'start'):
        raise BadSource('unknown service or action')
    plist = os.path.expanduser('~/Library/LaunchAgents/%s.plist' % label)
    dom = 'gui/%d' % os.getuid()
    if action == 'stop':
        cmd = ['launchctl', 'bootout', '%s/%s' % (dom, label)]
    else:
        if not os.path.exists(plist):
            raise BadSource('service not installed')
        cmd = ['launchctl', 'bootstrap', dom, plist]
    event(action, '%s %s requested from the status page' % (name, action))
    if name == 'watcher': _write_json(HEALTH_FILE, dict(_read_json(HEALTH_FILE, {}), off=action == 'stop')); SLOW.pop('troubles', None)
    if name == 'helper':
        if action == 'start':
            raise BadSource('the helper is already running')
        threading.Timer(0.5, lambda: subprocess.run(cmd, capture_output=True)).start()
        return {'ok': True}
    SLOW.pop('launchd', None)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
        end = time.time() + 10
        while action == 'stop' and label in _launchd() and time.time() < end:       # launchd says "done" a moment before the service has ended,
            time.sleep(0.2)                                                         # and the page would go on showing it as running
    except subprocess.TimeoutExpired:
        return {'ok': True, 'detail': 'still stopping'}
    finally:
        SLOW.pop('launchd', None)
    return {'ok': r.returncode == 0, 'detail': (r.stderr or '').strip()[:200]}


DISMISSED = {}                                    # path -> when it was cleared; hidden at once, the watcher records it on its next check


def _problems(state):
    """Files the watcher could not handle, without the ones cleared from the page (a newer failure of the same file shows up again)."""
    return {k: v for k, v in state.get('failed', {}).items() if not v.get('hidden') and DISMISSED.get(k, -1) < v.get('at', 0)}


def _damaged(state):
    """Files in which the watcher has found something wrong, without those somebody has cleared."""
    return {k: v for k, v in state.get('done', {}).items() if v.get('bad') and not v.get('okay') and DISMISSED.get(k, -1) < v.get('looked', 0)}


def _ask_watcher(line):
    f = os.path.join(PUTIO_DIR, 'retry.json')
    _write_json(f, _read_json(f, []) + [line])


def request_dismiss(path):
    now = time.time()
    st = _read_json(os.path.join(PUTIO_DIR, 'state.json'), {})
    for p in [path] if path else list(_problems(st)) + list(_damaged(st)):
        DISMISSED[p] = now
    _ask_watcher('dismiss:' + (path or '*'))


def request_retry(path):
    if path: DISMISSED.pop(path, None)
    else: DISMISSED.clear()
    _ask_watcher(path or '*')


def status():
    wst = _read_json(os.path.join(PUTIO_DIR, 'status.json'), {})
    state = _read_json(os.path.join(PUTIO_DIR, 'state.json'), {})
    cfg = _read_json(os.path.join(PUTIO_DIR, 'config.json'), {})
    done, failed, hurt = state.get('done', {}), _problems(state), _damaged(state)
    conv = sorted([(v.get('at', 0), k, v) for k, v in done.items() if v.get('result') == 'converted'], key=lambda x: x[:2], reverse=True)
    work = os.path.expanduser(cfg.get('work_dir', '~/Lantern-Convert'))
    try:
        free = shutil.disk_usage(work if os.path.isdir(work) else os.path.expanduser('~')).free
    except OSError:
        free = 0
    live = [{'file': v['info'].get('name', ''), 'audio': v['info'].get('audio_mode', '')} for v in list(SESSIONS.values()) if v['proc'].poll() is None]
    ld = remembered('launchd', 4, _launchd)
    cl = _read_json(CLEAN_FILE, {})
    with SEG_LOCK:
        waiting = [j['name'] for j in SEG_JOBS.values() if not j['running']]
    return {
        'now': time.time(), 'trouble': remembered('troubles', 10, troubles),
        'helper': {'uptime': time.time() - STARTED, 'port': PORT, 'ffmpeg': remembered('ffmpeg', 3600, _ffmpeg_version), 'python': sys.version.split()[0],
                   'subdl': bool(conf().get('subdl_api_key')), 'sharing': time.time() < SHARE['until'], 'transcodes': live,
                   'awakeUntil': AWAKE['until'] if AWAKE['proc'] and AWAKE['proc'].poll() is None else 0, 'launchd': ld.get('io.github.craigjduffy.lantern.helper')},
        'watcher': {'launchd': ld.get('io.github.craigjduffy.lantern.putio'), 'installed': os.path.exists(os.path.expanduser('~/Library/LaunchAgents/io.github.craigjduffy.lantern.putio.plist')), 'status': wst,
                    'source': cfg.get('source'), 'dest': cfg.get('dest'), 'interval': cfg.get('interval'),
                    'counts': {'converted': len(conv), 'compatible': sum(1 for v in done.values() if v.get('result') == 'compatible'), 'failed': len(failed)},
                    'failed': [{'path': k, 'n': v.get('n', 0), 'err': redact(v.get('err', '')), 'waiting': bool(v.get('waiting'))} for k, v in failed.items()] + [{'path': k, 'n': 0, 'err': v['bad'], 'bad': True} for k, v in hurt.items()],
                    'looked': sum(1 for v in done.values() if v.get('look')),
                    'recentConverted': [{'path': k, 'out': v.get('out', ''), 'at': a} for a, k, v in conv[:8]],
                    'freeGB': round(free / 1e9, 1), 'log': [redact(x) for x in _tail(os.path.join(PUTIO_DIR, 'sync.log'), 14)]},
        'cleanup': {'pendingCount': len(cl.get('pending', [])), 'pending': cl.get('pending', [])[:6], 'removed': cl.get('removed', [])[:4],
                    'removedTotal': cl.get('removedTotal', 0), 'graceHours': cl.get('graceHours', 24), 'invCount': cl.get('invCount', 0), 'invAt': cl.get('invAt'), 'note': cl.get('note')},
        'analysis': {'current': SEG_STATE['current'], 'queued': waiting, 'recent': list(SEG_STATE['recent']), 'fpcalc': HAVE_FPCALC},
        'ready': READY, 'coming': coming_up(), 'history': remembered('history', 20, history), 'storage': storage(work), 'events': list(EVENTS)[:30],
    }


STATUS_HTML = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Lantern · status</title>
<style>
:root{--bg:#060e11;--card:#0e1c21;--card2:#16292f;--text:#f7f4ec;--dim:#95a7a9;--acc:#ffb938;--acc2:#ffd36b;--ok:#5be39a;--warn:#f5c451;--bad:#ff7d7d}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(90% 60% at 80% -10%,#0d3a42 0%,var(--bg) 60%);color:var(--text);font:15px/1.45 -apple-system,"Helvetica Neue",Helvetica,Arial,sans-serif;min-height:100vh}
.wrap{max-width:1100px;margin:0 auto;padding:28px 20px 60px}
h1{font:600 30px "Gill Sans",-apple-system,sans-serif;color:#fff6e0;margin:0 0 4px;display:flex;align-items:center;gap:13px}h1 i{width:26px;height:26px;border-radius:50%;background:radial-gradient(circle,#fffaea 34%,#ffc34f 38%);box-shadow:0 0 18px #ffd37a80}h1 span{align-self:end;font:400 15px -apple-system,sans-serif;color:var(--dim);padding-bottom:4px}
.sub{color:var(--dim);margin-bottom:22px;font-size:13px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px}
.card{background:var(--card);border:1px solid rgba(255,255,255,.07);border-radius:14px;padding:16px 18px}
.card h2{margin:0 0 10px;font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:var(--acc2);display:flow-root}
.row{display:flex;justify-content:space-between;gap:12px;padding:5px 0;border-bottom:1px solid rgba(255,255,255,.06);font-size:14px}.row:last-child{border:0}.row span{color:var(--dim)}.row.sum{border-top:1px solid rgba(255,255,255,.22);margin-top:4px;padding-top:9px}.row.sum span{color:var(--text)}.row b{font-weight:600;text-align:right;word-break:break-word}
.pill{display:inline-block;padding:2px 9px;border-radius:99px;font-size:12px;font-weight:700}.ok{background:rgba(91,227,154,.15);color:var(--ok)}.warn{background:rgba(245,196,81,.15);color:var(--warn)}.bad{background:rgba(255,125,125,.15);color:var(--bad)}.idle{background:rgba(255,255,255,.08);color:var(--dim)}
.bar{height:8px;background:rgba(255,255,255,.1);border-radius:99px;overflow:hidden;margin:8px 0 4px}.bar i{display:block;height:100%;background:linear-gradient(90deg,var(--acc),var(--acc2));width:0;transition:width .6s}
.job{font-size:14px;word-break:break-word}.small{font-size:12px;color:var(--dim)}
.list .it{padding:8px 0;border-bottom:1px solid rgba(255,255,255,.06);font-size:13.5px;word-break:break-word}.list .it:last-child{border:0}.it small{display:block;color:var(--dim)}
button{background:var(--acc);color:#1c1200;border:0;border-radius:8px;padding:6px 12px;font-weight:700;cursor:pointer;font-size:12.5px}button.g{background:rgba(255,255,255,.1);color:var(--text)}a.btn{display:inline-block;background:rgba(255,255,255,.1);color:var(--text);border-radius:8px;padding:6px 12px;font-weight:700;font-size:12.5px;text-decoration:none}
.full{grid-column:1/-1}dialog{width:min(640px,94vw);max-height:86vh;background:var(--card);color:var(--text);border:1px solid rgba(255,255,255,.14);border-radius:16px;padding:20px 22px}dialog::backdrop{background:rgba(0,0,0,.6)}dialog h2{margin:0 0 6px;font-size:18px}dialog select{width:100%;margin:12px 0;padding:8px;border-radius:8px;background:var(--card2);color:var(--text);border:1px solid rgba(255,255,255,.14);font:inherit}dialog label{display:flex;gap:10px;align-items:flex-start;padding:8px 0;border-bottom:1px solid rgba(255,255,255,.06);font-size:14px;cursor:pointer}dialog label small{display:block;color:var(--dim)}dialog input{margin:3px 0 0;accent-color:var(--acc)}#h-list{max-height:46vh;overflow:auto}#h-foot{display:flex;gap:8px;justify-content:flex-end;margin-top:16px}button:disabled{opacity:.4;cursor:default}pre{margin:0;white-space:pre-wrap;font:12px/1.5 ui-monospace,Menlo,monospace;color:#c9ccc4;max-height:260px;overflow:auto}
</style></head><body><div class="wrap"><h1><i></i>Lantern <span>status</span></h1><div class="sub" id="upd">Loading…</div><div class="grid" id="g"></div></div>
<dialog id="hist"><h2>Watch history: go back</h2><div class="small">Choose a day, then the titles that should be as they were at that time. Everything else stays as it is now.</div><select id="h-day" onchange="hDay()"></select><div id="h-list"></div><div id="h-foot"><button class="g" onclick="$('#hist').close()">Close</button><button id="h-do" onclick="hBack()" disabled>Bring back</button></div></dialog>
<script>
const $=s=>document.querySelector(s),E=s=>String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const ago=t=>{if(!t)return'—';let s=Math.max(0,Date.now()/1000-t);return s<60?Math.round(s)+'s ago':s<3600?Math.round(s/60)+'m ago':s<86400?Math.round(s/3600)+'h ago':Math.round(s/86400)+'d ago'};
const dur=s=>{s=Math.round(s);const d=Math.floor(s/86400),h=Math.floor(s%86400/3600),m=Math.floor(s%3600/60);return(d?d+'d ':'')+(h?h+'h ':'')+m+'m'};
const name=p=>(p||'').split('/').pop();
const mb=b=>b>=1e9?(b/1e9).toFixed(1)+' GB':Math.round(b/1e6)+' MB';
const size=b=>!b?'<span>empty</span>':b<1e5?Math.ceil(b/1e3)+' KB':b<1e8?(b/1e6).toFixed(1)+' MB':mb(b);
const row=(k,v)=>'<div class="row"><span>'+E(k)+'</span><b>'+v+'</b></div>';
const pill=(t,c)=>'<span class="pill '+c+'">'+E(t)+'</span>';
function render(d){
 const h=d.helper,w=d.watcher,st=w.status||{};
 const wRun=w.launchd&&w.launchd.pid, put=wRun||w.installed, hRun=h.launchd?!!h.launchd.pid:true;
 let g=(d.trouble||[]).length?'<div class="card full" style="border-color:var(--warn)"><h2>Needs attention</h2><div class="list">'+d.trouble.map(t=>'<div class="it"><b>'+E(t.title)+'</b><small>'+E(t.text)+' · noticed '+ago(t.since)+'</small></div>').join('')+'</div></div>':'';
 g+='<div class="card"><h2>Helper (this Mac) <button class="g" style="float:right" onclick="svc(\'helper\',\'stop\')">Stop</button></h2>'+row('State',pill('running','ok'))+row('Uptime',dur(h.uptime))+row('Port',h.port)+(h.subdl?row('Subtitles without this Mac',h.sharing?pill('waiting for the TV','warn'):'<button class="g" onclick="share()">Let the TV search by itself</button>'):'')+row('ffmpeg',E(h.ffmpeg.replace('ffmpeg version ','').split(' Copyright')[0]))+row('Online subtitles',h.subdl?pill('SubDL key set','ok'):pill('no SubDL key','warn'))+row('Live transcodes',h.transcodes.length?h.transcodes.map(t=>E(t.file)+' '+pill(t.audio,'idle')).join('<br>'):'none')+row('Keeping this Mac awake',h.awakeUntil?pill('while Lantern is in use','ok'):pill('no','idle'))+row('Python',E(h.python))+'</div>';
 let job=(st.problem?'<div class="small" style="color:var(--bad);margin-bottom:6px">'+E(st.problem)+'</div>':'')+'<div class="small">Idle'+(st.lastPass?' · last check '+ago(st.lastPass):'')+(st.nextPass?' · next in '+Math.max(0,Math.round(st.nextPass-d.now))+'s':'')+'</div>';
 if(!wRun)job='<div class="small">'+(w.installed?'New files wait until it runs again.':'')+'</div>';
 else if(st.state&&st.state!=='idle'){job='<div class="job"><b>'+E(st.stage||st.state)+'</b> — '+E(st.file||'')+'</div><div class="bar"><i style="width:'+Math.max(2,st.pct||0)+'%"></i></div><div class="small">'+(st.pct!=null?Math.round(st.pct)+'%':'')+(st.detail?' · '+E(st.detail):'')+(st.started?' · started '+ago(st.started):'')+'</div>'}
 if(put)g+='<div class="card"><h2>put.io watcher'+(wRun?' <button class="g" style="float:right" onclick="svc(\'watcher\',\'stop\')">Stop</button>':w.installed?' <button style="float:right" onclick="svc(\'watcher\',\'start\')">Start</button>':'')+'</h2>'+row('Service',wRun?pill('running','ok'):pill(w.installed?'stopped':'not installed',w.installed?'bad':'warn'))+row('Watching',E(w.source||'—')+' → '+E(w.dest||'—'))+row('Converted',w.counts.converted)+row('Left in place (compatible)',w.counts.compatible)+row('Problems',w.counts.failed?pill(w.counts.failed+' failed','bad'):pill('none','ok'))+row('Looked over for damage',w.looked+' of '+(w.counts.converted+w.counts.compatible))+row('Free disk',w.freeGB+' GB')+'<div style="margin-top:10px">'+job+'</div></div>';
 const an=d.analysis||{},cu=an.current;
 let ajob='<div class="small">Idle'+(an.queued&&an.queued.length?' · '+an.queued.length+' waiting':'')+'</div>';
 if(cu){const pc=cu.total?Math.round(100*cu.done/cu.total):0;ajob='<div class="job"><b>'+E(cu.phase)+'</b> — '+E(cu.file)+'</div><div class="bar"><i style="width:'+Math.max(4,pc)+'%"></i></div><div class="small">step '+cu.done+' of '+cu.total+' · started '+ago(cu.started)+(an.queued&&an.queued.length?' · '+an.queued.length+' waiting':'')+'</div>'}
 g+='<div class="card"><h2>Skip intro / credits detection</h2>'+row('Intro detection',an.fpcalc?pill('ready','ok'):pill('needs chromaprint','warn'))+'<div style="margin:8px 0">'+ajob+'</div><div class="list">'+((an.recent||[]).length?an.recent.map(r=>'<div class="it">'+E(r.file)+'<small>'+E(r.summary)+' · took '+r.secs+'s · '+ago(r.at)+'</small></div>').join(''):'<div class="small">No analysis yet — it starts when you open a show or play an episode.</div>')+'</div></div>';
 const rd=d.ready||{},rc=rd.current;
 if(put)g+='<div class="card"><h2>Ready before you watch</h2>'+row('Files ready',rd.files?rd.done+' of '+rd.files:'—')+(rc?'<div class="job" style="margin-top:8px"><b>'+E(rc.phase)+'</b> — '+E(rc.file)+'</div><div class="bar"><i style="width:'+(rc.total?Math.max(4,Math.round(100*rc.done/rc.total)):4)+'%"></i></div><div class="small">'+(rc.total?rc.done+' of '+rc.total+' · ':'')+'started '+ago(rc.started)+'</div>':'<div class="small" style="margin-top:8px">'+(rd.why?'Paused: '+E(rd.why):'New files get their skip times and seek pictures here, before anybody opens them.')+'</div>')+'</div>';
 const so=d.storage,tvs=so.tvs,sum=so.parts.reduce((n,p)=>n+p[1],0)+tvs.reduce((n,t)=>n+t.bytes,0);
 g+='<div class="card"><h2>Storage</h2>'+so.parts.map((p,i)=>row(p[0],size(p[1])+(i?'':' <span>of '+mb(so.thumbLimit)+'</span>'))).join('')+(tvs.length?tvs.map(t=>row('On the TV'+(tvs.length>1?' '+t.ip:''),size(t.bytes)+' <span>· '+ago(t.at)+'</span>')).join(''):row('On the TV','<span>once Lantern is open there</span>'))+row('Total',size(sum)).replace('"row"','"row sum"')+'</div>';
 for(const p in d.history||{}){const r=d.history[p];g+='<div class="card"><h2>Watch history'+(p==='home'?'':' · '+E(p))+(r.length?' <button class="g" style="float:right" data-p="'+E(p)+'" onclick="hist(this.dataset.p)">Go back…</button>':'')+'</h2>'+row('Copies, one a day',r.length||'—')+(r.length?row('Latest','as of '+E(when(r[0]))):'<div class="small">The first one is made in a few minutes.</div>')+'</div>'}
 const cl=d.cleanup||{},pend=cl.pending||[],pn=cl.pendingCount||0,rem=cl.removed||[];
 if(put)g+='<div class="card"><h2>Cache cleanup <button style="float:right" class="g" onclick="cleanNow()">Clean up now</button></h2>'+row('Deleted from put.io — waiting',pn?pill(pn+' file'+(pn>1?'s':''),'warn'):pill('none','ok'))+row('Removed so far',cl.removedTotal||0)+row('Grace period',(cl.graceHours||24)+' h')+row('put.io files seen',(cl.invCount||'—')+(cl.invAt?' · '+ago(cl.invAt):''))+(cl.note?'<div class="small" style="margin-top:6px">'+E(cl.note)+'</div>':'')+(pend.length?'<div class="list" style="margin-top:8px">'+pend.map(p=>'<div class="it">'+E(name(p.path))+'<small>gone from put.io · cached data removed in '+p.hours_left+' h</small></div>').join('')+(pn>pend.length?'<div class="small" style="margin-top:6px">and '+(pn-pend.length)+' more</div>':'')+'</div>':'')+(rem.length?'<div class="list" style="margin-top:8px">'+rem.map(r=>'<div class="it">'+E(name(r.path))+'<small>removed '+E(r.what.join(', '))+' · '+ago(r.at)+'</small></div>').join('')+'</div>':'')+'</div>';
 if(put)g+='<div class="card"><h2>Recently converted</h2><div class="list">'+(w.recentConverted.length?w.recentConverted.map(c=>'<div class="it">'+E(name(c.path))+'<small>→ '+E(c.out)+' · '+ago(c.at)+'</small></div>').join(''):'<div class="small">Nothing yet.</div>')+'</div></div>';
 if(w.failed.length)g+='<div class="card full"><h2>Problems <button style="float:right" onclick="retry()">Retry all</button><button class="g" style="float:right;margin-right:8px" onclick="dismiss()">Clear all</button></h2><div class="list">'+w.failed.map(f=>'<div class="it">'+E(name(f.path))+' '+pill(f.bad?'damaged?':f.waiting?'waiting':'attempt '+f.n,'warn')+'<small>'+E(f.err)+'</small><button class="g" style="margin-top:6px" data-p="'+E(f.path)+'" onclick="retry(this.dataset.p)">Retry</button> <button class="g" style="margin-top:6px" data-p="'+E(f.path)+'" onclick="dismiss(this.dataset.p)">Clear</button></div>').join('')+'</div></div>';
 for(const c of d.coming||[]){const at=location.host+'/calendar.ics'+(c.profile==='home'?'':'?profile='+encodeURIComponent(c.profile));g+='<div class="card"><h2>Coming up'+(c.profile==='home'?'':' · '+E(c.profile))+'</h2><div class="list">'+(c.next.map(r=>'<div class="it"><b>'+E(r.title)+'</b><small>'+E(new Date(r.date+'T12:00').toLocaleDateString(undefined,{weekday:'short',day:'numeric',month:'short',year:new Date(r.date).getFullYear()===new Date().getFullYear()?undefined:'numeric'}))+' · '+E(r.text)+'</small></div>').join('')||'<div class="small">Nothing announced.</div>')+(c.more?'<div class="small" style="margin-top:6px">and '+c.more+' more</div>':'')+'</div><div style="margin-top:10px"><a class="btn" href="webcal://'+E(at)+'">Add to my calendar</a></div></div>'}
 g+='<div class="card"><h2>Recent activity</h2><div class="list">'+(d.events.length?d.events.map(e=>'<div class="it">'+E(e.text)+'<small>'+E(e.kind)+' · '+ago(e.t)+'</small></div>').join(''):'<div class="small">Nothing played yet.</div>')+'</div></div>';
 if(put)g+='<div class="card"><h2>Watcher log</h2><pre>'+E(w.log.join('\n')||'(empty)')+'</pre></div>';
 $('#g').innerHTML=g;$('#upd').textContent='Updated '+new Date().toLocaleTimeString()+' · refreshes every 2 s';
}
async function tick(){if(document.hidden)return;let d;try{d=await (await fetch('/status.json')).json()}catch(e){$('#upd').textContent='The helper is not running (or this Mac can’t be reached). Below is what it said last.';$('#g').style.opacity=.35;return}$('#g').style.opacity='';render(d)}
const when=r=>new Date(r.at*1000).toLocaleString(undefined,{weekday:'short',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})+(r.day.length>10?' (before going back)':'');
let hP='home';
async function hist(p){hP=p;const r=(await (await fetch('/history')).json())[p]||[];$('#h-day').innerHTML=r.map(x=>'<option value="'+E(x.day)+'">'+E(when(x))+' · '+x.watched+' watched, '+x.begun+' begun</option>').join('');$('#hist').showModal();hDay()}
async function hDay(){const l=$('#h-list');l.innerHTML='<div class="small">Comparing…</div>';$('#h-do').disabled=true;const r=await (await fetch('/history?profile='+encodeURIComponent(hP)+'&day='+encodeURIComponent($('#h-day').value))).json();
 l.innerHTML=!r.length?'<div class="small">Nothing was different then.</div>':'<div class="small" style="padding-bottom:4px">At that time:</div>'+r.map(g=>'<label><input type="checkbox" value="'+E(g.id)+'"><span><b>'+E(g.title)+'</b><small>'+E(g.text)+'</small></span></label>').join('');l.onchange=()=>{$('#h-do').disabled=!l.querySelector(':checked')}}
async function hBack(){const w=[...document.querySelectorAll('#h-list :checked')].map(x=>x.value);$('#h-do').disabled=true;const r=await (await fetch('/history/back',{method:'POST',body:JSON.stringify({profile:hP,day:$('#h-day').value,which:w})})).json();if(r.error){alert(r.error);return}$('#hist').close();tick()}
async function cleanNow(){if(!confirm('Remove cached data for every file that is no longer on put.io, now (skipping the grace period)?'))return;await fetch('/cleanup/run',{method:'POST',body:JSON.stringify({force:true})});tick()}
async function share(){await fetch('/subkey',{method:'POST',body:'{}'});tick()}
async function svc(n,a){if(!confirm(a==='stop'?(n==='helper'?'Stop the helper? The TV app and this page stop working until you restart it from a terminal (launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/io.github.craigjduffy.lantern.helper.plist).':'Stop the put.io watcher? It will not convert files until started again.'):'Start the '+n+'?'))return;try{await fetch('/service',{method:'POST',body:JSON.stringify({name:n,action:a})})}catch(e){}setTimeout(tick,1200);tick()}
async function dismiss(p){await fetch('/status/dismiss',{method:'POST',body:JSON.stringify(p?{path:p}:{})});tick()}
async function retry(p){await fetch('/status/retry',{method:'POST',body:JSON.stringify(p?{path:p}:{})});tick()}
tick();setInterval(tick,2000);document.addEventListener('visibilitychange',tick);
</script></body></html>"""


def sidecar_vtt(src):
    """A subtitle file that lies next to the video -> WebVTT."""
    url, r, conn = _open(src)
    try:
        raw = r.read(20 << 20)
    except (OSError, http.client.HTTPException) as e:
        raise SourceError('network', 'The subtitle file could not be read (%s)' % type(e).__name__)
    finally:
        conn.close()
    return text_to_vtt(raw, os.path.splitext(unquote(urlparse(src).path))[1].lower())


class Pgs:
    """Blu-ray subtitles are pictures. Follows the .sup file ffmpeg is writing: which pictures are on the screen, where, from when to when."""
    def __init__(self, path):
        self.path, self.at, self.size = path, 0, (1920, 1080)
        self.palettes, self.objects = {}, {}           # what has been sent so far, by number; later screens may use it again
        self.next = None                               # the screen that is being described right now
        self.on = None                                 # what is on the screen: [since, [[picture, x, y, width, height], …]]
        self.cues, self.pics = [], []                  # cues: [from, to, the same list]; pics: (width, height, where its data is in the file, palette, cut-out)
        self.lock = threading.Lock()

    def read(self):
        """Take in what has been written since the last time."""
        with self.lock:
            try:
                with open(self.path, 'rb') as f:
                    f.seek(self.at); data = f.read()
            except OSError:
                return
            p = 0
            while len(data) - p >= 13:
                size = int.from_bytes(data[p + 11:p + 13], 'big')
                if data[p:p + 2] != b'PG' or p + 13 + size > len(data):
                    break
                try: self._part(data[p + 10], int.from_bytes(data[p + 2:p + 6], 'big') / 90000, data[p + 13:p + 13 + size], self.at + p + 13)
                except (IndexError, struct.error): pass                    # a damaged part: go on with the next one
                p += 13 + size
            self.at += p

    def _part(self, kind, t, d, where):
        if kind == 0x16:                                                   # a new screen
            self._show()
            w, h, _, _, state, recolour, palette, count = struct.unpack_from('>HHBHBBBB', d)
            if state & 0xC0: self.palettes, self.objects = {}, {}          # it needs nothing from before
            if w and h: self.size = (w, h)
            items, p = [], 11
            for _ in range(count):
                n, _, flags, x, y = struct.unpack_from('>HBBHH', d, p); p += 8
                cut = None
                if flags & 0x80: cut = struct.unpack_from('>HHHH', d, p); p += 8
                items.append((n, x, y, cut))
            self.next = {'t': t, 'recolour': recolour & 0x80, 'palette': palette, 'items': items}
        elif kind == 0x14:                                                 # colours: number, Y, Cr, Cb, opacity
            colours = dict(self.palettes.get(d[0], {}))
            for i in range(2, len(d) - 4, 5): colours[d[i]] = d[i + 1:i + 5]
            self.palettes[d[0]] = colours
        elif kind == 0x15:                                                 # a picture, or another piece of it
            n = int.from_bytes(d[:2], 'big')
            if d[3] & 0x80:
                w, h = struct.unpack_from('>HH', d, 7)
                self.objects[n] = (w, h, [(where + 11, len(d) - 11)])
            elif n in self.objects: self.objects[n][2].append((where + 4, len(d) - 4))
        elif kind == 0x80:
            self._show()

    def _show(self):
        new, self.next = self.next, None
        if not new: return
        items = []
        for n, x, y, cut in new['items']:
            if n in self.objects:
                w, h, parts = self.objects[n]
                if cut: cut = (cut[0], cut[1], max(0, min(cut[2], w - cut[0])), max(0, min(cut[3], h - cut[1])))
                if w * h == 0 or w * h > 4096 * 2304 or (cut and 0 in cut[2:]): continue
                self.pics.append((w, h, parts, self.palettes.get(new['palette'], {}), cut))
                items.append([len(self.pics) - 1, x, y] + (list(cut[2:]) if cut else [w, h]))
        if self.on:
            if new['recolour'] and items and new['t'] - self.on[0] < 0.2:  # fading in or out: not every step of it
                self.on[1] = items; return
            if new['t'] > self.on[0]: self.cues.append([round(self.on[0], 3), round(new['t'], 3), self.on[1]])
        self.on = [new['t'], items] if items else None

    def png(self, n):
        w, h, parts, palette, cut = self.pics[n]
        data = b''
        with open(self.path, 'rb') as f:
            for at, size in parts:
                f.seek(at); data += f.read(size)
        px = unpack_rle(data, w, h)
        if cut:
            x, y, cw, ch = cut
            px = b''.join(px[r * w + x:r * w + x + cw] for r in range(y, y + ch)); w, h = cw, ch
        rgb, alpha = bytearray(768), bytearray(256)                        # a colour that was never described stays invisible
        kr, kg1, kg2, kb = (1.793, 0.213, 0.533, 2.112) if self.size[1] > 576 else (1.596, 0.392, 0.813, 2.017)
        for i, (y, cr, cb, a) in palette.items():
            y, cr, cb = 1.164 * (y - 16), cr - 128, cb - 128
            rgb[i * 3:i * 3 + 3] = bytes(max(0, min(255, round(v))) for v in (y + kr * cr, y - kg1 * cb - kg2 * cr, y + kb * cb)); alpha[i] = a

        def chunk(name, d): return struct.pack('>I', len(d)) + name + d + struct.pack('>I', zlib.crc32(name + d))
        rows = b''.join(b'\0' + px[i:i + w] for i in range(0, w * h, w))
        return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 3, 0, 0, 0)) + chunk(b'PLTE', bytes(rgb)) + chunk(b'tRNS', bytes(alpha)) +
                chunk(b'IDAT', zlib.compress(rows, 4)) + chunk(b'IEND', b''))


def unpack_rle(d, w, h):
    """The pixels of a Blu-ray subtitle: runs of one colour, line by line. What is missing at the end stays empty."""
    out, p, start = bytearray(), 0, 0
    try:
        while start < w * h:
            c = d[p]; p += 1
            if c: out.append(c); continue
            k = d[p]; p += 1
            if not k:                                                      # end of the line
                start += w
                if len(out) < start: out += bytes(start - len(out))
                else: del out[start:]
                continue
            n = k & 63
            if k & 64: n = n << 8 | d[p]; p += 1
            if k & 128: c = d[p]; p += 1
            if len(out) + n > start + w: n = max(0, start + w - len(out))
            out += bytes((c,)) * n
    except IndexError:
        pass
    del out[w * h:]
    return bytes(out + bytes(w * h - len(out)))


# --- embedded subtitles are spread through the whole film, so reading them all takes as long as downloading it. Start at the place being watched
#     and hand over what has been found so far; the app keeps coming back for the rest while the film plays.
SUB_JOBS = {}                      # id -> {key, from, path, proc, seen}
SUB_LOCK = threading.Lock()
CUE = re.compile(rb'(?:(\d+):)?(\d\d):(\d\d)\.(\d{3}) -->')
LINE = re.compile(r'(?:(\d+):)?(\d\d):(\d\d\.\d{3}) --> (?:(\d+):)?(\d\d):(\d\d\.\d{3})[^\n]*\n(.*?)(?:\n\n|\Z)', re.S)


def _reached(job):
    """How far into the film (seconds) this job has read or will have in a moment, going by the last subtitle it found. A calm one takes its time: at least as fast as the film plays."""
    if job['pgs']:
        job['pgs'].read()
        last = job['pgs'].cues[-1][1] if job['pgs'].cues else 0
    else:
        try:
            m = CUE.findall(read_bytes(job['path'])[-6000:])
        except OSError:
            m = None
        last = int(m[-1][0] or 0) * 3600 + int(m[-1][1]) * 60 + int(m[-1][2]) if m else 0
    return max(last, job['from'] + time.time() - job['born']) if job['calm'] else max(last, job['from']) + 60


def _pace(bitrate):
    """How fast to read, so that the film itself still gets through: six times as fast as it plays, up to about 100 Mbit/s; the first minutes at full speed, up to about 400 MB."""
    b = max(1.0, bitrate or 0)
    return '%.2f' % max(1.5, min(6, 100e6 / b)), str(int(max(30, min(180, 3.2e9 / b))))


def _new_sub_job(key, url, index, frm, pics, bitrate, calm=False):
    sid = uuid.uuid4().hex[:12]
    path = os.path.join(ROOT, 'sub-%s.%s' % (sid, 'sup' if pics else 'vtt'))
    rate, burst = ('1.50', '30') if calm else _pace(bitrate)
    if ON_TV: proc = light.SubJob(url, index, frm, path, (float(rate), float(burst)))
    else: proc = _sub_process(url, index, frm, path, pics, rate, burst)
    SUB_JOBS[sid] = {'key': key, 'from': frm, 'path': path, 'proc': proc, 'seen': time.time(), 'born': time.time(), 'calm': calm, 'pgs': Pgs(path) if pics else None}
    return sid


def _sub_process(url, index, frm, path, pics, rate, burst):
    v = re.search(r'version n?(\d+)\.(\d+)', remembered('ffmpeg', 3600, _ffmpeg_version))
    calm = ['-readrate', rate, '-readrate_initial_burst', burst] if v and (int(v[1]), int(v[2])) >= (6, 1) else []
    # -copyts: the times in the file are those of the film. Counted from the place asked for, a line that began before it would push all the others back.
    cmd = (['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y', '-copyts', '-start_at_zero'] + STEADY + calm + (['-ss', str(frm)] if frm else []) +
           ['-i', url, '-map', '0:s:%d' % index, '-flush_packets', '1'] + (['-c', 'copy', '-f', 'sup'] if pics else ['-f', 'webvtt']) + [path])
    with open(path + '.log', 'wb') as ef:
        return subprocess.Popen(cmd, stderr=ef)


def _job_code(job):
    """None while it is still reading, 0 once the whole rest of the film has been read, anything else if not."""
    rc = job['proc'].poll()
    if rc == 0:
        try: rc = 1 if cut_short(read_bytes(job['path'] + '.log')) else 0
        except OSError: pass
    return rc


def vtt_time(t):
    t = max(0, round(t * 1000)); return '%02d:%02d:%02d.%03d' % (t // 3600000, t // 60000 % 60, t // 1000 % 60, t % 1000)


def _more_text(job, have, ended):
    """What has been found since the last time, for the app: WebVTT. -> answer, is there a subtitle in it?"""
    try:
        data = read_bytes(job['path'])[have:]
        if data.endswith(b'\n') and time.time() - os.path.getmtime(job['path']) > 0.4: ended = True      # FFmpeg writes the blank line only together with the next subtitle, and that can be minutes away
    except OSError: data = b''
    if not ended: data = data[:data.rfind(b'\n\n') + 2] if b'\n\n' in data else b''   # whole subtitles only
    text, frm = '', job['from']
    for h1, m1, s1, h2, m2, s2, line in LINE.findall(data.decode('utf-8', 'replace')):
        a, b = (int(h or 0) * 3600 + int(m) * 60 + float(s) - frm for h, m, s in ((h1, m1, s1), (h2, m2, s2)))
        if b > 0: text += '%s --> %s\n%s\n\n' % (vtt_time(a), vtt_time(b), line.strip('\n'))
    return {'text': text, 'next': have + len(data)}, bool(text)


def _more_pics(job, have, ended):
    """The same for Blu-ray subtitles: [from, to, [[picture, x, y, width, height], …]] on a screen of that size. The pictures come from /subpic."""
    g = job['pgs']; g.read()
    new = g.cues[have:]; have += len(new)
    if ended and g.on: new.append([round(g.on[0], 3), round(g.on[0] + 8, 3), g.on[1]])     # the last one of the film was never taken off the screen
    new = [[round(max(0, a - job['from']), 3), round(b - job['from'], 3), p] for a, b, p in new if b > job['from']]
    return {'pics': new, 'size': g.size, 'next': have}, bool(new)


def subs_feed(src, index, frm, sid, have, pics=False, calm=False):
    """calm: nobody asked for these (they translate foreign lines while subtitles are off), so they mustn't take much of the connection."""
    key = '%s|%d%s' % (file_key(src), index, '|pics' if pics else '')
    url = resolve_cached(src) if sid not in SUB_JOBS else ''
    with SUB_LOCK:
        if sid not in SUB_JOBS:
            sid, have = None, 0
            for k, j in SUB_JOBS.items():                                                  # another run that already covers this place?
                rc = _job_code(j)
                if j['key'] == key and j['from'] <= frm and (rc == 0 or (rc is None and frm <= _reached(j))):
                    sid = k
            if not sid:
                for j in SUB_JOBS.values():
                    if j['key'] == key and j['proc'].poll() is None: j['proc'].kill()       # asked nicely, a paced ffmpeg sleeps on until its next subtitle
                sid = _new_sub_job(key, url or resolve_cached(src), index, frm, pics, (INFOS.get(file_key(src)) or (0, {'container': {}}))[1]['container'].get('bitrate'), calm)
        job = SUB_JOBS[sid]
    end = time.time() + 6
    while True:
        job['seen'] = time.time()
        rc = _job_code(job)                                                                # asked before reading, so nothing written at the last moment is missed
        answer, found = (_more_pics if job['pgs'] else _more_text)(job, have, rc is not None)
        if rc is not None or found or time.time() > end:
            break
        time.sleep(0.15)
    if rc and not have and not found:
        with SUB_LOCK: SUB_JOBS.pop(sid, None)
        raise SourceError('subs', 'These subtitles could not be read')
    return dict(answer, job=sid, state='more' if rc is None else 'done' if rc == 0 else 'broken', **{'from': job['from']})


ENGLISH = ('eng', 'en', 'english')
EXTRA = re.compile(r'commentary|director|descri|narrat|karaoke|isolated', re.I)


def english_track(audio):
    """Index of the best English track (skipping commentary / audio-description), or None."""
    cands = [a for a in audio if (a.get('lang') or '').lower() in ENGLISH and not EXTRA.search(a.get('title') or '')]
    if not cands:
        return None
    ok = [a for a in cands if a['codec'] in SUPPORTED_AUDIO]
    pool = ok or cands
    pool.sort(key=lambda a: (not a.get('default'), -a['channels'], a['index']))
    return pool[0]['index']


def pick_audio(info, force=None):
    """Return (stream index, copy?). English is preferred; never re-encode if the TV can already play a track."""
    audio = info['audio']
    if not audio:
        return 0, True
    if force is not None and 0 <= force < len(audio):
        return force, audio[force]['codec'] in SUPPORTED_AUDIO
    base = english_track(audio)
    if base is None:
        base = audio[0]['index']
    first = audio[base]
    if first['codec'] in SUPPORTED_AUDIO:
        return first['index'], True
    ready = [a for a in audio if a['codec'] in SUPPORTED_AUDIO and a['lang'] == first['lang'] and not EXTRA.search(a.get('title') or '')]
    if ready:                 # a ready-made track in the same language, E-AC3 (possibly Atmos) before the others
        return max(ready, key=lambda a: (a['codec'] == 'eac3', a['channels']))['index'], True
    return first['index'], False


def end_session(sid):
    """Stop converting and free the disk space straight away (a film can take tens of GB)."""
    s = SESSIONS.pop(sid, None)
    if not s:
        return
    def bye():
        if s['proc'].poll() is None:
            s['proc'].terminate()
            try: s['proc'].wait(10)
            except subprocess.TimeoutExpired: s['proc'].kill(); s['proc'].wait()
        shutil.rmtree(s['dir'], ignore_errors=True)
    threading.Thread(target=bye, daemon=True).start()


def tv_start(src, ss, force_audio=None):
    """On the TV the film goes through hands.py and straight into the player, nothing is kept: a jump begins a new stream. It is read through the read-ahead buffer.
    -> the stream's number, and what start() says about the film"""
    info = info_for(src); ai, copy = pick_audio(info, force_audio)
    for sid in list(SESSIONS): end_session(sid)
    sid = uuid.uuid4().hex[:16]; s = SESSIONS[sid] = {'src': src, 'track': ai, 'copy': copy, 'from': ss, 'dur': info['duration'] or 0, 'proc': None, 'dir': '', 'client': '', 'seen': time.time(), 'lock': threading.Lock()}
    first = _sound(s)                                    # the first one starts right away; it knows where the stream really begins
    s['from'] = s['start'] = first
    return sid, dict(info, start=ss, audio_index=ai, name=short_name(src), audio_mode='copy' if copy else 'eac3')


def _sound(s):
    p = subprocess.Popen([sys.executable, HANDS_FILE, 'sound'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    p.stdin.write(json.dumps({'url': 'http://127.0.0.1:%d/ahead?src=%s' % (PORT, _up.quote(s['src'], safe='')), 'track': s['track'], 'copy': s['copy'], 'from': s['from'], 'dur': s['dur']}).encode() + b'\n'); p.stdin.close()
    late = threading.Timer(40, p.kill); late.start(); j = {}
    try:
        for line in p.stderr:                            # the libraries have their say there, too
            if line.startswith(b'{'): j = json.loads(line); break
    finally: late.cancel()
    if 'start' not in j: p.kill(); p.wait(); raise SourceError('ffmpeg', j.get('error') or 'The TV could not convert the sound')
    threading.Thread(target=lambda: [None for _ in p.stderr], daemon=True).start()
    if s['proc']: s['proc'].kill(); s['proc'].wait()
    s['proc'] = p; s['fresh'] = True
    return j['start']


def start(src, ss, force_audio=None, client=''):
    info, url = info_for(src), resolve_cached(src)
    ai, copy = pick_audio(info, force_audio)
    size, length = info['container']['size'], info['duration']
    need = size * max(0, 1 - ss / length) if length else size
    for sid, s in list(SESSIONS.items()):                    # one TV plays one thing: whatever it was playing before is finished with
        if s['client'] == client: end_session(sid)
    if shutil.disk_usage(ROOT).free < need + 2e9:
        raise BadSource('The Mac needs about %.0f GB of free disk space to convert this file' % ((need + 2e9) / 1e9))
    sid = uuid.uuid4().hex[:16]
    d = os.path.join(ROOT, sid); os.makedirs(d)
    cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y'] + STEADY
    if ss > 0:
        cmd += ['-ss', str(ss), '-noaccurate_seek']          # the copied picture can only begin at a key frame: let the sound begin there too
    cmd += ['-i', url, '-map', '0:V:0', '-map', '0:a:%d?' % ai, '-sn', '-c:v', 'copy']
    if info['vcodec'] == 'hevc':
        cmd += ['-tag:v', 'dvh1' if info['dv_profile'] in (5, 8) else 'hvc1']
    if copy:
        cmd += ['-c:a', 'copy']
    else:
        ch = min(info['audio'][ai]['channels'], 6) if info['audio'] else 2
        cmd += ['-c:a', 'eac3', '-b:a', '1024k' if ch > 2 else '384k', '-ac', str(ch)]
    cmd += ['-f', 'hls', '-hls_time', '6', '-hls_playlist_type', 'event', '-hls_segment_type', 'fmp4',
            '-hls_flags', 'independent_segments', '-hls_segment_filename', os.path.join(d, 'seg%05d.m4s'), os.path.join(d, 'index.m3u8'),
            '-map', '0:V:0', '-c', 'copy', '-frames:v', '1', '-flush_packets', '1', '-f', 'framecrc', os.path.join(d, 'first.txt')]      # notes the time of the first picture
    with open(os.path.join(d, 'ffmpeg.log'), 'w') as ef:
        proc = subprocess.Popen(cmd, stderr=ef)
    info = dict(info, start=ss, audio_index=ai, name=short_name(src), audio_mode='copy' if copy else 'eac3')
    SESSIONS[sid] = {'proc': proc, 'dir': d, 'info': info, 'client': client, 'seen': time.time()}
    return sid, info


def wait_ready(s, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        over = s['proc'].poll() is not None
        try:
            if b'.m4s' in read_bytes(os.path.join(s['dir'], 'index.m3u8')):
                return True
        except OSError:
            pass
        if over:
            return False
        time.sleep(0.1)
    return False


def true_start(s, ss):
    """Film time at which the converted stream really begins: the key frame before the spot that was asked for, often several seconds earlier."""
    unit = 0.001
    try:
        for line in read_bytes(os.path.join(s['dir'], 'first.txt')).decode().splitlines():
            if line.startswith('#tb 0:'):
                n, d = line.split(':')[1].split('/'); unit = int(n) / int(d)
            elif line and line[0] != '#':
                return max(0, round(ss + int(line.split(',')[2]) * unit, 3))
    except (OSError, ValueError, IndexError, ZeroDivisionError):
        pass
    return ss


def from_the_top(s, playlist):
    """While a conversion is still running the TV takes it for a live broadcast and starts three parts before the newest one, skipping the
    beginning (it ignores #EXT-X-START). So for its first look show it no more than three parts; a few seconds later it gets all there is."""
    s.setdefault('first', time.time())
    if b'#EXT-X-ENDLIST' not in playlist and time.time() - s['first'] < 4:
        head = playlist.split(b'.m4s\n')
        if len(head) > 4: playlist = b'.m4s\n'.join(head[:3]) + b'.m4s\n'
    return playlist.replace(b'#EXTM3U', b'#EXTM3U\n#EXT-X-START:TIME-OFFSET=0,PRECISE=YES', 1)


def trim_log():
    """The service's log is one ever-growing file; keep the last part of it."""
    try:
        if os.fstat(2).st_size > 2 << 20 and fcntl.fcntl(2, fcntl.F_GETFL) & os.O_APPEND:
            path = os.path.join(CONF_DIR, 'helper.log')
            if os.path.samestat(os.stat(path), os.fstat(2)):
                keep = read_bytes(path)[-200000:]
                os.ftruncate(2, 0); os.write(2, keep)
    except OSError:
        pass


def sweep():
    """Clear away what an app that was switched off mid-film left behind."""
    while True:
        time.sleep(float(os.environ.get('LANTERN_SWEEP_EVERY', 60)))
        try: _sweep(time.time())
        except Exception as ex: log('clearing up failed: %s' % type(ex).__name__)


def _sweep(now):
    a = AHEAD['film']
    if a and not a.open and now - a.left > 60: a.close(); AHEAD.update(key=None, film=None)      # nobody is watching this any more
    if ON_TV and not DOOR and ((now - LAST['asked'] > 1800 and not AHEAD['film']) or _my_file() != BORN):
        log('nobody has asked for anything for half an hour' if _my_file() == BORN else 'Lantern has been updated or removed')
        os.kill(os.getpid(), signal.SIGTERM); return
    if not DOOR and not os.path.exists(os.__file__) and not SESSIONS and SEG_STATE['current'] is None:
        log('this Python has been removed or replaced; starting again with the current one')
        os.kill(os.getpid(), signal.SIGTERM); return            # launchd starts it again, see start-python.sh
    for sid, s in list(SESSIONS.items()):
        if now - s['seen'] > 1800:                        # the app checks in every minute, also while paused
            end_session(sid)
    with SUB_LOCK:
        for k, j in list(SUB_JOBS.items()):
            idle = now - j['seen']
            if j['proc'].poll() is None and idle > 90:
                j['proc'].kill()
            elif idle > 3 * 3600:
                SUB_JOBS.pop(k)
                for p in (j['path'], j['path'] + '.log'):
                    try: os.remove(p)
                    except OSError: pass
    trim_log()
    EYES.rest()


def _my_file():
    try: s = os.stat(os.path.abspath(__file__)); return s.st_ino, s.st_mtime, s.st_size, s.st_ctime      # packages give every file the same date, and its number is often used again
    except OSError: return None


BORN, LAST = _my_file(), {'asked': time.time()}
AHEAD = {'key': None, 'film': None}
AHEAD_LOCK = threading.Lock()
AHEAD_MB = int(os.environ.get('LANTERN_AHEAD_MB', 128))


def spare_memory():
    """How many MB the read-ahead may take: half of what is left when the TV itself has 300 MB to spare."""
    try: free = int(re.search(r'MemAvailable:\s*(\d+)', read_bytes('/proc/meminfo').decode())[1]) // 1024
    except (OSError, TypeError): free = 1000
    return max(0, min(AHEAD_MB, (free - 300) // 2))


def ahead_for(src):
    k = file_key(src)
    with AHEAD_LOCK:
        a = AHEAD['film']
        if a and AHEAD['key'] == k and not a.stop and not a.error: return a
        if a: a.close()
        most = spare_memory()
        if most < 24: AHEAD.update(key=None, film=None); raise SourceError('memory', 'Not enough memory for this at the moment')
        a = light.Ahead(lambda fresh: resolve_cached(src, 0 if fresh else 600), (most << 20) // light.Ahead.PIECE); AHEAD.update(key=k, film=a)
        return a


CANDO = {}


def can():
    """What the TV's helper can do besides the everyday things. The app asks the Mac first, if it is there. Found out in the background: until then it is nothing."""
    if 'thread' not in CANDO: CANDO['thread'] = threading.Thread(target=_can, daemon=True); CANDO['thread'].start()
    return CANDO.get('list', []) + (['subtitles'] if conf().get('subdl_api_key') else [])


def _can():
    def look():
        if DOOR or _no_hands(): return []
        whole = [os.path.isfile(os.path.join(MODELS, n)) and os.path.getsize(os.path.join(MODELS, n)) == size for n, size in (('face_detection_yunet_2022mar.onnx', 345478), ('face_recognition_sface_2021dec.onnx', 38696353))]
        return ['pictures', 'sound'] + (['names'] if all(whole) else [])
    CANDO['list'] = look()


def _no_hands():
    try: SEES.ask()
    except SourceError: return True


AT_HOME = ('/', '/alive', '/setup', '/remote', '/sonos', '/thumb', '/who', '/start', '/stop', '/sound', '/online/key', '/prepare', '/ahead', '/pass', '/ahead/state', '/probe', '/subs', '/subpic', '/sub', '/sync', '/segments', '/online/status', '/online/cached', '/online/search', '/online/get')      # what the helper on the TV can do


def settle_in():
    """The helper on the TV is started by the app, as root and through a service that waits for its last word. Listening already, it says so and carries on by itself:
    on its own, as an ordinary user, with its messages in a file."""
    who = next((x for x in pwd.getpwall() if x.pw_name == 'developer'), None) or next((x for x in pwd.getpwall() if x.pw_name == 'nobody'), None)
    for d in (os.path.expanduser('~'), CONF_DIR, ROOT):
        os.makedirs(d, exist_ok=True)
        if who and os.getuid() == 0: os.chown(d, who.pw_uid, who.pw_gid)
    out = os.open(os.path.join(CONF_DIR, 'helper.log'), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    if who and os.getuid() == 0:
        for d, _, names in os.walk(CONF_DIR):
            for n in names: os.chown(os.path.join(d, n), who.pw_uid, who.pw_gid, follow_symlinks=False)
    sys.stdout.write('ready\n'); sys.stdout.flush()
    if os.fork(): os._exit(0)
    os.setsid()
    for fd, to in ((0, os.open(os.devnull, os.O_RDONLY)), (1, out), (2, out)): os.dup2(to, fd)
    if who and os.getuid() == 0: os.setgroups([]); os.setgid(who.pw_gid); os.setuid(who.pw_uid)
    os.umask(0o077)


def quit_children():
    """Leave nothing running behind: ask nicely, and after two seconds don't ask any more."""
    for j in list(SUB_JOBS.values()): j['proc'].kill()             # these only read
    if EYES.p: EYES.p.kill()
    live = [x['proc'] for x in list(SESSIONS.values()) + [AWAKE] if x['proc'] is not None and x['proc'].poll() is None]
    for p in live: p.terminate()
    end = time.time() + 2
    for p in live:
        try: p.wait(max(0.05, end - time.time()))
        except subprocess.TimeoutExpired: p.kill()


def leave(*a):
    """The last thing the helper does. On the TV not in the usual way: LG has a library in every program (libsystrim) that waits for a thread of its own at the end,
    and in a program that carries on by itself (see settle_in) that thread doesn't exist, so now and then it crashed on its way out."""
    if not ON_TV: sys.exit(0)                                      # atexit does the rest
    try: quit_children()
    finally: os._exit(0)


STREAM_FILE = re.compile(r'^(index\.m3u8|init\.mp4|seg\d+\.m4s)$')         # everything else in a session's folder stays private


class Params(dict):
    def __missing__(self, k):
        raise BadSource('missing "%s"' % k)


class H(BaseHTTPRequestHandler):
    def _own_page(self):
        """Is this the status page itself asking (or a tool such as curl, which sends no Origin)?"""
        o = self.headers.get('Origin')
        return o is None or (o.startswith('http') and urlparse(o).netloc == self.headers.get('Host'))

    def _welcome(self):
        """The TV app is a local page (Origin file:// or null). An ordinary website open in some browser on this network has no business here,
        nor does one that points its own domain name at this address."""
        h = (self.headers.get('Host') or '').lower()
        name = re.sub(r':\d+$', '', h)
        if '.' in name and not re.search(r'^[\d.]+$|\.(local|lan|home|internal|localdomain|home\.arpa)$', name):
            return False
        o = self.headers.get('Origin') or ''
        return not re.match(r'^https?://', o) or self._own_page() or o in os.environ.get('LANTERN_ALLOW_ORIGIN', '').split(',')

    def _cors(self):
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Headers', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')

    def _send(self, code, kind, data, cors=True, cache=None):
        self.send_response(code)
        if cors: self._cors()
        self.send_header('Content-Type', kind); self.send_header('Content-Length', str(len(data)))
        if cache: self.send_header('Cache-Control', cache)
        self.end_headers(); self.wfile.write(data)

    def _json(self, code, obj, cors=True):
        self._send(code, 'application/json', json.dumps(obj).encode(), cors)

    def _nothing(self, code):
        self.send_response(code); self._cors(); self.send_header('Content-Length', '0'); self.end_headers()

    def _guard(self, handler):
        if DOOR:
            if not self.path.startswith('/%s/' % DOOR): return self._nothing(404)
            self.path = self.path[len(DOOR) + 1:]
        u = urlparse(self.path)
        try:
            if not self._welcome():
                return self._json(403, {'error': 'not allowed from here'}, False)
            if ON_TV:
                LAST['asked'] = time.time()
                if not (u.path in AT_HOME or u.path.startswith('/film/')) or u.path in ('/thumb', '/start', '/sound') and 'pictures' not in can(): raise NeedsMac('Only the helper on the Mac can do this')
            handler(u, Params((k, v[0]) for k, v in parse_qs(u.query).items()))
        except (BrokenPipeError, ConnectionResetError):
            pass                                                   # the TV hung up
        except BadSource as e:
            self._json(e.status, {'error': str(e), 'code': e.code})
        except Exception as e:
            log('error on %s: %s' % (u.path, type(e).__name__))
            self._json(500, {'error': 'helper error (%s)' % type(e).__name__, 'code': 'helper'})

    def do_OPTIONS(self):
        self._nothing(204 if self._welcome() else 403)

    def do_POST(self):
        self._guard(self._post)

    def do_GET(self):
        self._guard(self._get)

    def _post(self, u, q):
        n = int(self.headers.get('Content-Length') or 0)
        if n > 8 << 20:
            raise BadSource('too much data')
        body = json.loads(self.rfile.read(n) or b'{}') if n else {}
        if not isinstance(body, dict):
            raise BadSource('unexpected data')
        if u.path == '/sync':
            stay_awake()
            return self._json(200, sync(q.get('profile', 'home'), body))
        if u.path == '/subfit' and not ON_TV: return self._json(200, subfit(check_src(q['src']), body.get('lines'), int(q.get('a', 0))))
        if u.path == '/calendar': return self._json(200, keep_calendar(q.get('profile', 'home'), body.get('rows')))
        if u.path == '/sonos': return self._json(200, sonos(body))
        if u.path == '/setup' and ON_TV: return self._json(200, phone.ask(body.get('do'), body))
        if u.path == '/remote' and ON_TV: return self._json(200, phone.remote(body.get('do'), body))
        if u.path == '/online/key' and ON_TV: return self._json(200, keep_key(body.get('key')))
        if u.path == '/library' and not ON_TV:
            return self._json(200, learn_library(body.get('files')))
        # the rest are the status page's buttons
        if not self._own_page():
            return self._json(403, {'error': 'only from the status page'}, False)
        if u.path == '/cleanup/run':
            return self._json(200, cleanup(force=bool(body.get('force'))), False)
        if u.path == '/history/back': return self._json(200, bring_back(body.get('profile') or 'home', str(body.get('day')), body.get('which')), False)
        if u.path == '/subkey':
            SHARE['until'] = time.time() + 600
            return self._json(200, {'ok': True}, False)
        if u.path == '/service':
            return self._json(200, service_control(body.get('name'), body.get('action')), False)
        if u.path == '/status/dismiss':
            request_dismiss(body.get('path'))
            event('dismiss', 'Cleared ' + (short_name(body['path']) if body.get('path') else 'all problems') + ' from the status page')
            return self._json(200, {'ok': True}, False)
        if u.path == '/status/retry':
            request_retry(body.get('path'))
            event('retry', 'Retry requested for ' + (short_name(body['path']) if body.get('path') else 'all failed files'))
            return self._json(200, {'ok': True}, False)
        self._nothing(404)

    def _get(self, u, q):
        p = u.path
        if p.startswith('/s/'):                                    # the converted stream
            _, _, sid, name = p.split('/', 3)
            s = SESSIONS.get(sid)
            f = os.path.join(s['dir'], name) if s and STREAM_FILE.match(name) else ''
            if not f or not os.path.isfile(f):
                return self._nothing(404)
            s['seen'] = time.time()
            data = read_bytes(f)
            if name == 'index.m3u8': data = from_the_top(s, data)
            return self._send(200, MIME.get(os.path.splitext(f)[1], 'application/octet-stream'), data, cache='no-cache')
        if p.startswith('/film/'):                                 # for this helper's own ffmpeg only, see Film
            f = FILMS.get(p[6:]) if self.client_address[0] == '127.0.0.1' else None
            m = re.match(r'bytes=(\d+)-', self.headers.get('Range') or ''); at = int(m[1]) if m else 0
            if not f or at >= f.size:
                return self._nothing(416 if f else 404)
            self.send_response(206 if m else 200)
            self.send_header('Content-Type', 'application/octet-stream'); self.send_header('Accept-Ranges', 'bytes')
            if m: self.send_header('Content-Range', 'bytes %d-%d/%d' % (at, f.size - 1, f.size))
            self.send_header('Content-Length', str(f.size - at)); self.end_headers()
            try: f.send(at, self.wfile)
            except (BadSource, OSError, http.client.HTTPException): pass          # ffmpeg notices by itself that something is missing
            return
        if p == '/ahead' and ON_TV:                                # the film itself, for the TV's player
            return self._ahead(check_src(q['src']))
        if p == '/pass': return self._pass(check_src(q['src']))
        if p == '/ahead/state':
            a = AHEAD['film']
            return self._json(200, {'held': a.held() if a else 0, 'most': (a.most - a.BEHIND) * a.PIECE if a else 0, 'size': a.size if a else 0, 'open': a.open if a else 0})
        if p == '/prepare':                                        # one call: where to fetch it from, and does the TV need the audio fixed?
            src, warm = check_src(q['src']), 'warm' in q           # warm: the app only expects to play this soon
            if 'fresh' in q: LINKS.pop(file_key(src), None)
            url = resolve_cached(src); info = info_for(src); url = resolve_cached(src)
            if not warm:
                stay_awake(); in_use()
                event('play', short_name(src) + (' — audio will be converted' if info['needsTc'] else ' — direct play'))
            return self._json(200, {'url': self._handed(src, url), 'needsTc': info['needsTc'], 'subs': info['subs'], 'info': info})
        if p == '/sound': return self._sound(q['id'])
        if p == '/start' and ON_TV:
            src = check_src(q['src']); sid, info = tv_start(src, max(0, int(float(q.get('start', 0)))), int(q['a']) if 'a' in q else None); s = SESSIONS[sid]
            return self._json(200, {'id': sid, 'url': 'http://127.0.0.1:%d/sound?id=%s' % (PORT, sid), 'duration': info['duration'], 'start': s['start'], 'audio': info['audio_mode'], 'audio_index': info['audio_index'], 'subs': info['subs'], 'stream': True,
                                    'info': {k: info[k] for k in ('video', 'audio', 'container', 'subs', 'duration', 'chapters', 'english')}})
        if p == '/start':
            src = check_src(q['src']); ss = max(0, int(float(q.get('start', 0)))); stay_awake()
            for last in (False, True):
                t0 = time.time()
                sid, info = start(src, ss, int(q['a']) if 'a' in q else None, self.client_address[0])
                s = SESSIONS.get(sid)
                if not last: event('transcode', short_name(src) + ' — ' + ('audio copied' if info['audio_mode'] == 'copy' else 'audio converted to E-AC3') + (' from %s' % fmt_t(ss) if ss else ''))
                up = s and wait_ready(s)
                if sid not in SESSIONS: raise BadSource('overtaken by a newer request')
                if up: break
                try: why = redact(read_bytes(os.path.join(s['dir'], 'ffmpeg.log')).decode('utf-8', 'replace')[-300:])
                except OSError: why = 'no message'
                end_session(sid)
                resolve_cached(src, 0)                             # says so if the real trouble is the server or a deleted file; otherwise the link may just have run out
                if last or time.time() - t0 > 15:
                    return self._json(500, {'error': 'ffmpeg failed: ' + why, 'code': 'ffmpeg'})
            s['seen'] = time.time()
            return self._json(200, {'url': 'http://%s/s/%s/index.m3u8' % (self.headers.get('Host'), sid), 'id': sid,
                                    'duration': info['duration'], 'start': true_start(s, ss), 'audio': info['audio_mode'], 'audio_index': info['audio_index'], 'subs': info['subs'],
                                    'info': {k: info[k] for k in ('video', 'audio', 'container', 'subs', 'duration', 'chapters', 'english')}})
        if p == '/stop':
            end_session(q.get('id', ''))
            return self._json(200, {'ok': True})
        if p == '/alive' and ON_TV:
            if 'alone' in q: SONOS['alone'] = time.time() if q['alone'] == '1' else 0
            new = _my_file() != BORN                               # the app was updated since: make room for its new helper
            if new: threading.Timer(0.1, os.kill, (os.getpid(), signal.SIGTERM)).start()
            return self._json(503 if new else 200, {'ok': not new, 'tv': True, 'version': VERSION, 'stored': room(CONF_DIR, ROOT), 'can': can()})
        if p == '/alive':                                          # Lantern is open on a TV (and still using this conversion, if it names one)
            stay_awake()
            if 'on' in q: in_use()                                 # with a film open
            s = SESSIONS.get(q.get('id', ''))
            if s: s['seen'] = time.time()
            if re.match(r'^[0-9]{1,12}$', q.get('tv', '')): TVS[self.client_address[0]] = (int(q['tv']), time.time())
            here = self.connection.getsockname()[0]; out = {'ok': bool(s) or not q.get('id'), 'wake': remembered('wake' + here, 3600, lambda: card_address(here))}
            if 'tv' in q: out.update(trouble=remembered('troubles', 60, troubles), skips=remembered('skips', 20, skips_rev), back=BACK['at'], puts=remembered('puts', 60, puts))
            if 'tv' in q and time.time() < SHARE['until']:
                SHARE['until'] = 0; out['subkey'] = conf().get('subdl_api_key', ''); event('sync', 'The TV has the SubDL key now and can search for subtitles by itself')
            return self._json(200, out)
        if p == '/thumb':
            return self._send(200, 'image/jpeg', thumb(check_src(q['src']), float(q.get('t', 0)), 'soon' in q), cache='max-age=86400')
        if p == '/who':                                            # which actors are in this scene?
            return self._json(200, who(check_src(q['src']), float(q['t']) if 't' in q else None, [int(x) for x in q['people'].split(',') if x][:60], q['key']))
        if p == '/subs':                                           # an embedded track, piece by piece
            return self._json(200, subs_feed(check_src(q['src']), int(q['i']), max(0, int(float(q.get('from', 0)))), q.get('job', ''), max(0, int(q.get('have', 0))), 'pic' in q, 'calm' in q))
        if p == '/subpic':                                         # one picture of a Blu-ray subtitle
            job, n = SUB_JOBS.get(q['job']), int(q['n'])
            if not job or not job['pgs'] or not 0 <= n < len(job['pgs'].pics):
                return self._nothing(404)
            job['seen'] = time.time()
            return self._send(200, 'image/png', job['pgs'].png(n), cache='max-age=86400')
        if p == '/sub':                                            # a subtitle file next to the video, as WebVTT
            return self._send(200, 'text/vtt; charset=utf-8', sidecar_vtt(check_src(q['src'])))
        if p == '/sync':
            return self._json(200, sync(q.get('profile', 'home'), None))
        if p == '/segments':
            src = check_src(q['src'])
            peers = [check_src(x) for x in q.get('peers', '').split('|') if x][:6]
            ids = {'tmdb': int(q['tmdb']), 'kind': 'tv' if q.get('kind') == 'tv' else 'movie', 's': int(q.get('s', 0)), 'e': int(q.get('e', 0))} if q.get('tmdb') else None
            return self._json(200, dict(segments(src, peers, float(q.get('dur', 0)), 'later' not in q, ids), tools={'fpcalc': HAVE_FPCALC}))
        if p == '/segments/known':
            return self._json(200, {'rev': skips_rev(), 'by': known_skips()})
        if p == '/sonos':
            return self._json(200, sonos())
        if p == '/online/status':
            return self._json(200, {'enabled': bool(conf().get('subdl_api_key'))})
        if p == '/online/cached':
            return self._json(200, {'langs': cached_langs(q['key'])})
        if p in ('/online/search', '/online/get'):
            return self._online(p, q)
        if p == '/status':
            return self._send(200, 'text/html; charset=utf-8', STATUS_HTML.encode(), False)
        if p == '/calendar.ics': return self._send(200, 'text/calendar; charset=utf-8', calendar_ics(q.get('profile', 'home')).encode('utf-8'), cache='no-cache')
        if p == '/history': return self._json(200, history() if 'day' not in q else [{k: g[k] for k in ('id', 'title', 'text')} for g in _differences(q.get('profile', 'home'), q['day'])], False)
        if p == '/status.json':
            return self._json(200, status(), False)
        if p == '/probe':
            return self._json(200, info_for(check_src(q['src'])))
        if p == '/':
            return self._json(200, {'lantern-helper': True, 'ffmpeg': bool(shutil.which('ffmpeg')), 'version': VERSION})
        self._nothing(404)

    def _ahead(self, src):
        a = ahead_for(src); size = a.length(); m = re.match(r'bytes=(\d*)-(\d*)$', self.headers.get('Range') or '')
        if not size: raise a.error if isinstance(a.error, BadSource) else SourceError('network', 'The TV could not read this file')
        at, end = 0, size - 1
        if m and m[1]: at, end = int(m[1]), min(end, int(m[2] or end))
        elif m and m[2]: at = max(0, size - int(m[2]))
        if at > end: return self._nothing(416)
        first = at // a.PIECE; d = b'' if self.command == 'HEAD' else a.read(at, self, 0)
        if d is None: a.leave(self); raise a.error if isinstance(a.error, BadSource) else SourceError('network', 'The TV could not read this file')      # an error the player understands; if the line is only cut, it tries again and again for half a minute
        self.send_response(206 if m else 200)
        self.send_header('Content-Type', 'video/mp4' if re.search(r'\.(mp4|m4v|mov)$', urlparse(src).path, re.I) else 'video/x-matroska'); self.send_header('Accept-Ranges', 'bytes')
        if m: self.send_header('Content-Range', 'bytes %d-%d/%d' % (at, end, size))
        self.send_header('Content-Length', str(end + 1 - at)); self.end_headers()
        if self.command == 'HEAD': return
        self.connection.settimeout(None)                           # paused: the TV takes nothing for as long as it likes
        with a.cond: a.open += 1
        try:
            while at <= end:
                if d is None: break                                # it isn't coming any more: hanging up tells the TV
                part = d[:end + 1 - at]
                if not part: break
                self.wfile.write(part); at += len(part); LAST['asked'] = time.time()
                if at <= end: d = a.read(at, self, at // a.PIECE - first)
        finally:
            with a.cond: a.open -= 1; a.left = time.time()
            self.close_connection = True; a.leave(self)

    def _handed(self, src, url):
        """The address for the TV's player: this helper's own if the server wants a login for the file."""
        return 'http://%s/pass?src=%s' % (self.headers.get('Host') or '127.0.0.1:%d' % PORT, quote(src, safe='')) if urlparse(url).username else url

    def _pass(self, src):
        """Hands a film through as it is, with the login the player can't send. Nothing is read ahead."""
        m = re.match(r'bytes=(\d*)-(\d*)$', self.headers.get('Range') or ''); m = m if m and (m[1] or m[2]) else None
        _, r, conn = _open(src, {'Range': m[0]} if m else {})
        try:
            if r.status == 416: return self._nothing(416)
            part = re.match(r'bytes (\d+)-(\d+)/(\d+)', r.getheader('Content-Range') or ''); n = int(r.getheader('Content-Length') or 0)
            at, end = (int(part[1]), int(part[2])) if r.status == 206 and part else (0, n - 1)
            self.send_response(206 if part else 200)
            self.send_header('Content-Type', 'video/mp4' if re.search(r'\.(mp4|m4v|mov)$', urlparse(src).path, re.I) else 'video/x-matroska'); self.send_header('Accept-Ranges', 'bytes')
            if part: self.send_header('Content-Range', part[0])
            if n: self.send_header('Content-Length', str(end + 1 - at))
            else: self.close_connection = True
            self.end_headers()
            if self.command == 'HEAD': return
            self.connection.settimeout(None); tries = 0            # paused: the TV takes nothing for as long as it likes
            while at <= end or not n:
                try: d = r.read1(1 << 18)
                except (OSError, http.client.HTTPException): d = b''
                if d: self.wfile.write(d); at += len(d); tries = 0; LAST['asked'] = time.time(); continue
                if not n or tries > 3: break
                conn.close(); tries += 1                           # it hung up, after a long pause for instance: go on from here
                _, r, conn = _open(src, {'Range': 'bytes=%d-%d' % (at, end)})
                if r.status != 206: break
        finally:
            conn.close()
            if self.command != 'HEAD': self.close_connection = True

    def gone(self):
        """Has the player hung up?"""
        try: return not self.connection.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT)
        except BlockingIOError: return False
        except OSError: return True

    def _sound(self, sid):
        """The converted film as one stream without a length. If the player asks again, it begins again."""
        s = SESSIONS.get(sid)
        if not s: return self._nothing(404)
        s['seen'] = time.time()
        self.send_response(200); self.send_header('Content-Type', 'video/x-matroska'); self.send_header('Connection', 'close'); self.end_headers(); self.close_connection = True
        if self.command == 'HEAD': return
        with s['lock']:
            if not s.get('fresh'): _sound(s)
            s['fresh'] = False; p = s['proc']
        self.connection.settimeout(None)                           # paused: the TV takes nothing for as long as it likes
        try:
            while True:
                d = p.stdout.read1(1 << 16)
                if not d: break
                self.wfile.write(d); s['seen'] = LAST['asked'] = time.time()
        finally: p.kill()

    def _online(self, p, q):
        lang = safe_name(q.get('lang', 'en')); season, episode = int(q.get('s') or 0), int(q.get('e') or 0)
        try:
            if p == '/online/search':
                found = subdl_search(q['tmdb'], q['kind'], season, episode, lang)
                return self._json(200, {'results': rank(found, q.get('fname', ''))[:12]})
            key = safe_name(q['key'])                              # /online/get: one chosen result, or (auto) the best one, as WebVTT
            if 'url' in q:
                path = subdl_fetch(q['url'], key, lang, season, episode)
            elif q.get('auto') and lang in cached_langs(key):
                path = os.path.join(SUB_CACHE, '%s.%s.vtt' % (key, lang))
            else:
                found = rank(subdl_search(q['tmdb'], q['kind'], season, episode, lang), q.get('fname', ''))
                if not found:
                    return self._json(200, {'error': 'none_found'})
                path = subdl_fetch(found[0]['url'], key, lang, season, episode)
        except RuntimeError as ex:
            return self._json(200, {'error': str(ex)})
        except (OSError, zipfile.BadZipFile, ValueError) as ex:    # SubDL unreachable, or something other than a subtitle came back
            return self._json(200, {'error': 'SubDL did not answer properly (%s)' % type(ex).__name__})
        return self._send(200, 'text/vtt; charset=utf-8', read_bytes(path))

    def log_message(self, fmt, *a):
        pass


class Server(ThreadingHTTPServer):
    request_queue_size = 64
    daemon_threads = True

    def server_bind(self):
        """The standard version also looks up this Mac's own network name, which nothing here needs and which can take half a minute."""
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = 'lantern', self.server_address[1]

    def handle_error(self, request, client_address):
        """Somebody hung up in the middle: nothing to fill the log with."""
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError, socket.timeout)): super().handle_error(request, client_address)


def listen():
    if not ON_TV: return Server(('0.0.0.0', PORT), H)
    for wait in (0.3, 0.7, 1, 1, None):                            # the one of the previous version may be about to leave
        try: return Server(('127.0.0.1', PORT), H)                 # nobody else at home has any business here
        except OSError:
            if wait is None: raise
            time.sleep(wait)


def main():
    if not ON_TV and not shutil.which('ffmpeg'):
        sys.exit('ffmpeg not found. Install it first (macOS: brew install ffmpeg).')
    server = listen()                                              # first of all: if another copy is running, leave its files alone
    if ON_TV and not DOOR: settle_in()
    for d in (CONF_DIR, ROOT, THUMBS):
        os.makedirs(d, exist_ok=True)
    for n in os.listdir(ROOT):                                     # leftovers from a previous run
        p = os.path.join(ROOT, n)
        shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else os.remove(p)
    atexit.register(quit_children)
    if not DOOR: signal.signal(signal.SIGTERM, leave)             # there the app sees to that
    for job in (sweep, sonos_loop) if ON_TV else (seg_worker, cleanup_loop, sweep, awake_loop, ready_loop, health_loop, sonos_loop):
        threading.Thread(target=job, daemon=True).start()
    log('Lantern helper %s listening on port %d (Python %s)' % (VERSION, PORT, sys.version.split()[0]))
    server.serve_forever()


if __name__ == '__main__': main()
