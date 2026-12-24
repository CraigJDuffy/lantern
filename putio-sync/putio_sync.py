#!/usr/bin/env python3
"""Watch a put.io WebDAV folder, fix TV-incompatible files with ffmpeg, upload the results to another folder.

  Incoming/  --(download)-->  ffmpeg (video copied, DTS/TrueHD audio -> E-AC3)  --(upload)-->  Converted/
TV-compatible files stay in Incoming/; Lantern reads both folders and prefers the converted version of a title.

Originals are never modified or deleted. Files the TV can already play are left where they are (set "compatible": "copy" to duplicate them into LG).
Config: ~/.lantern-putio/config.json     State: ~/.lantern-putio/state.json
Usage:  putio_sync.py            run forever (polls every `interval` seconds)
        putio_sync.py --once     one pass, then exit
        putio_sync.py --selftest check login, listing and upload permission
"""
import base64, concurrent.futures, fcntl, hashlib, http.client, json, os, re, shutil, signal, ssl, subprocess, sys, time
import urllib.parse, urllib.request, xml.etree.ElementTree as ET

# Runs on Python 3.9 and later: install.sh prefers Homebrew's Python but falls back to the one that comes with macOS.
CONF_DIR = os.path.expanduser('~/.lantern-putio')
CONF = os.path.join(CONF_DIR, 'config.json')
STATE = os.path.join(CONF_DIR, 'state.json')
STATUS = os.path.join(CONF_DIR, 'status.json')
RETRY = os.path.join(CONF_DIR, 'retry.json')
INVENTORY = os.path.join(CONF_DIR, 'inventory.json')
VIDEO = ('.mkv', '.mp4', '.m4v', '.mov', '.ts', '.m2ts', '.avi', '.webm')
SUPPORTED_AUDIO = ('eac3', 'ac3', 'aac', 'mp3')
DEFAULTS = {'webdav': 'https://webdav.put.io', 'username': '', 'password': '', 'source': 'Incoming', 'dest': 'Converted',
            'oauth_token': '', 'api': 'https://api.put.io', 'upload_api': 'https://upload.put.io',
            'interval': 300, 'work_dir': '~/Lantern-Convert', 'convert_all': False, 'compatible': 'skip', 'max_attempts': 3}
WAIT = float(os.environ.get('LANTERN_WAIT', 3))          # seconds before trying a broken connection again (more after each miss)
CHUNK = int(os.environ.get('LANTERN_CHUNK', 32 << 20))   # uploads go in pieces of this size
NET = (OSError, http.client.HTTPException)            # everything a connection can throw


class Trouble(Exception):
    """The connection or put.io can't manage it right now. The file itself may be fine, so this is not a failed attempt."""


class Refused(Trouble):
    """The login or the token is not accepted (any more)."""


class NoSpace(Exception):
    """This Mac is too full for this file; it waits until there is room."""


class Gone(Exception):
    """The file was deleted, renamed or replaced since the folder was listed."""


class Stopped(BaseException):
    """We were asked to finish. Raised wherever the program happens to be, so a stop never has to wait for a download."""


def log(*a):
    sys.stdout.write(time.strftime('%Y-%m-%d %H:%M:%S ') + ' '.join(str(x) for x in a) + '\n'); sys.stdout.flush()


def write_json(path, obj, **kw):
    """All or nothing: a reader never sees a half-written file."""
    with open(path + '.tmp', 'w') as f:
        json.dump(obj, f, **kw)
    os.replace(path + '.tmp', path)


def read_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


ST = {'state': 'idle', 'pid': os.getpid()}
_last_write = [0.0]


def set_status(force=False, **kw):
    """Live status for the helper's status page. Cheap: written at most ~1.5x per second unless forced."""
    ST.update(kw)
    now = time.time()
    if force or now - _last_write[0] > 0.7:
        _last_write[0] = now
        try: write_json(STATUS, ST)
        except OSError: pass


def load_cfg():
    if not os.path.exists(CONF):
        os.makedirs(CONF_DIR, exist_ok=True)
        write_json(CONF, DEFAULTS, indent=2); os.chmod(CONF, 0o600)
        sys.exit('Created %s - fill in username/password, then run again.' % CONF)
    with open(CONF) as f:
        cfg = dict(DEFAULTS, **json.load(f))
    if not cfg['username'] or not cfg['password']:
        sys.exit('Set "username" and "password" in %s' % CONF)
    cfg['work_dir'] = os.path.expanduser(cfg['work_dir'])
    return cfg


def config_now():
    try:
        with open(CONF, 'rb') as f: return f.read()
    except OSError: return b''


def config_changed(old):
    """Has somebody put something new into config.json? Not before it can be read: an editor may still be busy with it."""
    raw = config_now()
    if raw == old: return False
    try: j = json.loads(raw); return bool(j['username'] and j['password'])
    except (ValueError, KeyError, TypeError): return False


def load_state():
    st = read_json(STATE, {})
    return {'done': st.get('done') or {}, 'failed': st.get('failed') or {}}


def save_state(st):
    write_json(STATE, st, indent=1)


def check(status, what='put.io'):
    """HTTP answers that say something about the server rather than about the file."""
    if status in (401, 403): raise Refused('%s refused the login (HTTP %d) - check config.json' % (what, status))
    if status == 429 or status >= 500: raise Trouble('%s is having problems (HTTP %d)' % (what, status))


class Dav:
    """put.io's WebDAV side: listing and downloading."""
    def __init__(self, cfg):
        u = urllib.parse.urlparse(cfg['webdav'])
        self.scheme, self.host, self.port = u.scheme, u.hostname, u.port or (443 if u.scheme == 'https' else 80)
        self.prefix = u.path.rstrip('/')
        self.auth = 'Basic ' + base64.b64encode(('%s:%s' % (cfg['username'], cfg['password'])).encode()).decode()

    def conn(self, scheme, host, port, timeout=60):
        if scheme == 'https':
            return http.client.HTTPSConnection(host, port, timeout=timeout, context=ssl.create_default_context())
        return http.client.HTTPConnection(host, port, timeout=timeout)

    def q(self, path):
        return self.prefix + urllib.parse.quote(path)

    def list(self, path, must=False):
        """What is in a folder. A folder that isn't there counts as empty, unless it `must` be there."""
        c = self.conn(self.scheme, self.host, self.port)
        try:
            c.request('PROPFIND', self.q(path.rstrip('/') + '/'), headers={'Authorization': self.auth, 'Depth': '1', 'Content-Type': 'application/xml'})
            r = c.getresponse(); data = r.read()
        except NET as ex:
            raise Trouble('put.io can\'t be reached (%s)' % type(ex).__name__)
        finally:
            c.close()
        check(r.status)
        if r.status == 404 and not must: return []
        if r.status == 404: raise Trouble('there is no folder "%s" on put.io' % path.strip('/'))
        if r.status not in (200, 207): raise Trouble('put.io could not list %s (HTTP %d)' % (path, r.status))
        try: tree = ET.fromstring(data)
        except ET.ParseError: raise Trouble('put.io sent an unreadable folder listing')
        ns = {'d': 'DAV:'}; out = []
        for resp in tree.findall('d:response', ns):
            href = urllib.parse.unquote(urllib.parse.urlparse(resp.findtext('d:href', default='', namespaces=ns)).path)
            if self.prefix and href.startswith(self.prefix): href = href[len(self.prefix):]
            if href.rstrip('/') == path.rstrip('/'): continue
            out.append({'path': href.rstrip('/'), 'dir': resp.find('.//d:resourcetype/d:collection', ns) is not None,
                        'size': int(resp.findtext('.//d:getcontentlength', default='0', namespaces=ns) or 0),
                        'mtime': resp.findtext('.//d:getlastmodified', default='', namespaces=ns)})
        return out

    def walk(self, path, depth=0, must=False):
        for e in self.list(path, must):
            if e['dir']:
                if depth < 6 and not os.path.basename(e['path']).startswith('.'): yield from self.walk(e['path'], depth + 1)
            elif e['path'].lower().endswith(VIDEO):
                yield e

    def alive(self):
        try: self.list('/'); return True
        except Trouble: return False

    def open_get(self, path, offset=0):
        """GET with manual redirects: the login is NOT forwarded to other hosts, e.g. a CDN. -> response, connection, final url, does it need the login"""
        scheme, host, port, target, auth = self.scheme, self.host, self.port, self.q(path), True
        for _ in range(6):
            h = {}
            if auth: h['Authorization'] = self.auth
            if offset: h['Range'] = 'bytes=%d-' % offset
            c = self.conn(scheme, host, port)
            try:
                c.request('GET', target, headers=h); r = c.getresponse()
            except NET as ex:
                c.close(); raise Trouble('put.io can\'t be reached (%s)' % type(ex).__name__)
            if r.status in (301, 302, 303, 307, 308) and r.getheader('Location'):
                loc = urllib.parse.urlparse(urllib.parse.urljoin('%s://%s:%s%s' % (scheme, host, port, target), r.getheader('Location')))
                c.close()
                if loc.hostname != self.host: auth = False
                scheme, host, port = loc.scheme, loc.hostname, loc.port or (443 if loc.scheme == 'https' else 80)
                target = loc.path + ('?' + loc.query if loc.query else '')
                continue
            if r.status in (200, 206) and r.getheader('Content-Length') != '0':
                return r, c, '%s://%s:%s%s' % (scheme, host, port, target), auth
            c.close()
            if r.status in (200, 404, 410): raise Gone()                 # put.io answers "200, empty" for a file that isn't there any more
            check(r.status)
            raise Trouble('put.io would not send the file (HTTP %d)' % r.status)
        raise Trouble('put.io keeps redirecting')

    def sample(self, path, n):
        """Can the first n bytes of this file really be fetched?"""
        r, c, _, _ = self.open_get(path)
        try:
            while n > 0:
                b = r.read(min(n, 1 << 20)); n -= len(b)
                if not b: raise Trouble('put.io breaks off the connection')
        except NET as ex:
            raise Trouble('put.io breaks off the connection (%s)' % type(ex).__name__)
        finally:
            c.close()


class PutioApi:
    """put.io's own API - used for uploads, because put.io's WebDAV does not accept them."""
    def __init__(self, cfg):
        self.token = cfg['oauth_token']; self.api = cfg['api'].rstrip('/'); self.up = cfg['upload_api'].rstrip('/')
        self.ids = {'': 0}

    def send(self, method, url, headers, body=None):
        u = urllib.parse.urlparse(url); port = u.port or (443 if u.scheme == 'https' else 80)
        c = (http.client.HTTPSConnection(u.hostname, port, timeout=120, context=ssl.create_default_context()) if u.scheme == 'https'
             else http.client.HTTPConnection(u.hostname, port, timeout=120))
        try:
            c.request(method, u.path + ('?' + u.query if u.query else ''), body=body, headers=headers)
            r = c.getresponse(); return r, r.read()
        except NET as ex:
            raise Trouble('put.io can\'t be reached (%s)' % type(ex).__name__)
        finally:
            c.close()

    def call(self, method, path, params=None):
        q = urllib.parse.urlencode(dict(params or {}, oauth_token=self.token)); url = self.api + '/v2' + path
        if method == 'GET': r, data = self.send('GET', url + '?' + q, {})
        else: r, data = self.send(method, url, {'Content-Type': 'application/x-www-form-urlencoded'}, q)
        check(r.status, 'put.io (oauth_token)')
        try: return r.status, json.loads(data or b'{}')
        except ValueError: return r.status, {}

    def token_state(self):
        """Is the token still good? -> 'ok', 'refused', or '' if there is no telling right now"""
        try: return 'ok' if self.call('GET', '/account/info')[0] == 200 else ''
        except Refused: return 'refused'
        except Trouble: return ''

    def folder_id(self, path):
        """Find or create a folder path like 'Converted/Show/Season 1' and return its id."""
        cur = ''
        for part in [p for p in path.split('/') if p]:
            nxt = cur + '/' + part
            if nxt not in self.ids:
                st, j = self.call('GET', '/files/list', {'parent_id': self.ids[cur]})
                found = next((f for f in j.get('files', []) if f.get('file_type') == 'FOLDER' and f['name'].lower() == part.lower()), None)
                if found: self.ids[nxt] = found['id']
                else:
                    st, j = self.call('POST', '/files/create-folder', {'name': part, 'parent_id': self.ids[cur]})
                    if 'file' not in j: raise RuntimeError('create-folder %s failed (HTTP %d)' % (nxt, st))
                    self.ids[nxt] = j['file']['id']
            cur = nxt
        return self.ids[cur]

    def offset(self, loc, auth):
        """How much of an upload put.io has; None if it doesn't know that upload (any more)."""
        r, _ = self.send('HEAD', loc, auth)
        if r.status in (403, 404, 410): return None
        if r.status not in (200, 204) or not (r.getheader('Upload-Offset') or '').isdigit(): raise Trouble('HTTP %d' % r.status)
        return int(r.getheader('Upload-Offset'))

    def upload(self, local, dest_path, progress=None, note=None):
        """Resumable (tus) upload: put.io's one-shot endpoint drops big files, this one carries on where it stopped.
        `note` is a small file that remembers the address of an unfinished upload, so that works across a restart too."""
        size = os.path.getsize(local); name = os.path.basename(dest_path)
        auth = {'Authorization': 'Bearer ' + self.token, 'Tus-Resumable': '1.0.0'}
        old = read_json(note, {}) if note else {}
        loc = old.get('loc') if old.get('size') == size and old.get('to') == dest_path else None
        at = self.offset(loc, auth) if loc else None
        if at is None:
            self.ids = {'': 0}                                          # folders may have been moved or deleted since the last upload
            b64 = lambda v: base64.b64encode(str(v).encode()).decode()
            r, _ = self.send('POST', self.up + '/files/', dict(auth, **{'Upload-Length': str(size), 'Content-Length': '0',
                             'Upload-Metadata': 'name %s,parent_id %s' % (b64(name), b64(self.folder_id(os.path.dirname(dest_path))))}))
            check(r.status, 'put.io (upload)')
            if r.status != 201 or not r.getheader('Location'): raise RuntimeError('upload could not start (HTTP %d)' % r.status)
            loc, at = urllib.parse.urljoin(self.up + '/files/', r.getheader('Location')), 0
            if note: write_json(note, {'loc': loc, 'size': size, 'to': dest_path})
        elif at:
            log('carrying on with the unfinished upload at %.1f GB' % (at / 1e9))
        fails, fid = 0, None
        with open(local, 'rb') as f:
            while at < size:
                f.seek(at); data = f.read(CHUNK)
                try:
                    r, _ = self.send('PATCH', loc, dict(auth, **{'Upload-Offset': str(at), 'Content-Type': 'application/offset+octet-stream', 'Content-Length': str(len(data))}), data)
                    if r.status not in (200, 204): raise Trouble('HTTP %d' % r.status)
                    at = int(r.getheader('Upload-Offset') or at + len(data)); fid = r.getheader('Putio-File-Id'); fails = 0
                    if progress: progress(at, size)
                except Trouble as ex:
                    fails += 1
                    if fails > 8: raise Trouble('the upload keeps breaking off (%s)' % ex)
                    time.sleep(min(60, WAIT * fails))
                    try: have = self.offset(loc, auth)                  # ask put.io how much it really has
                    except Trouble: continue
                    if have is None:
                        if note and os.path.exists(note): os.remove(note)
                        raise Trouble('put.io dropped the unfinished upload, it has to start over')
                    if have > at: fails = 0
                    at = have
        if note and os.path.exists(note): os.remove(note)
        return fid

    def delete(self, file_id):
        return self.call('POST', '/files/delete', {'file_ids': file_id})[0]


def media_probe(src, headers=None):
    cmd = ['ffprobe', '-v', 'error', '-print_format', 'json', '-show_format', '-show_streams']
    if headers: cmd += ['-headers', headers]
    j = json.loads(subprocess.check_output(cmd + [src], timeout=180, stderr=subprocess.DEVNULL))      # stderr would echo the address (it holds a token)
    of = lambda kind: [s for s in j.get('streams', []) if s.get('codec_type') == kind]
    return {'duration': float(j.get('format', {}).get('duration') or 0),
            'audio': [{'codec': s.get('codec_name'), 'channels': int(s.get('channels') or 2), 'lang': (s.get('tags') or {}).get('language', '').lower(),
                       'title': (s.get('tags') or {}).get('title', ''), 'default': bool((s.get('disposition') or {}).get('default'))} for s in of('audio')],
            'subs': [s.get('codec_name') for s in of('subtitle')],
            'vcodec': next((s.get('codec_name') for s in of('video')), None)}


ENGLISH = ('eng', 'en', 'english')
EXTRA = re.compile(r'commentary|director|descri|narrat|karaoke|isolated', re.I)            # the same rules as in the helper (server.py)


def plays(a):
    return a['codec'] in SUPPORTED_AUDIO


def main_track(audio):
    """Index of the track Lantern starts with: English if there is one (never a commentary), otherwise the first; in a format the TV plays, if there is a choice."""
    main = [i for i, a in enumerate(audio) if not EXTRA.search(a['title'])]
    eng = [i for i in main if audio[i]['lang'] in ENGLISH]
    if eng: return min([i for i in eng if plays(audio[i])] or eng, key=lambda i: (not audio[i]['default'], -audio[i]['channels'], i))
    ready = [i for i in main if plays(audio[i]) and audio[i]['lang'] == audio[0]['lang']]
    return max(ready, key=lambda i: (audio[i]['codec'] == 'eac3', audio[i]['channels'], -i)) if ready and not plays(audio[0]) else 0


def needs_fix(info):
    """The TV by itself plays the first track, Lantern starts with the main one: if either needs the helper, a converted copy is worth having."""
    audio = info['audio']
    return bool(audio) and not (plays(audio[0]) and plays(audio[main_track(audio)]))


SUB_COPY = ('subrip', 'srt', 'ass', 'ssa', 'webvtt', 'hdmv_pgs_subtitle', 'dvd_subtitle', 'dvb_subtitle')      # what an .mkv can hold as it is


def build_cmd(src, dst, info):
    """Copy everything the TV can play; convert unsupported audio to E-AC3; drop what would break playback."""
    audio = info['audio']; first = main_track(audio) if audio else 0
    plan = []                                   # (input audio index, 'copy' | channels); the main track goes first, because that is the one the TV plays
    for i in sorted(range(len(audio)), key=lambda i: (i != first, i)):
        a = audio[i]; twin = not EXTRA.search(a['title']) and any(plays(b) and b['lang'] == a['lang'] and not EXTRA.search(b['title']) for b in audio)
        if plays(a): plan.append((i, 'copy'))
        elif i == first or not twin: plan.append((i, min(a['channels'], 6)))      # left out: what is there in the same language and playable (a commentary doesn't count)
    subs = [(i, 'srt' if c in ('mov_text', 'text') else 'copy') for i, c in enumerate(info['subs']) if c in SUB_COPY or c in ('mov_text', 'text')]
    cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y', '-progress', 'pipe:1', '-nostats', '-i', src, '-map', '0:V:0']      # V: not a cover picture
    for i, _ in plan: cmd += ['-map', '0:a:%d' % i]
    for i, _ in subs: cmd += ['-map', '0:s:%d' % i]
    cmd += ['-c:v', 'copy']
    for j, (i, mode) in enumerate(plan):
        if mode == 'copy': cmd += ['-c:a:%d' % j, 'copy']
        else: cmd += ['-c:a:%d' % j, 'eac3', '-b:a:%d' % j, '1024k' if mode > 2 else '384k', '-ac:a:%d' % j, str(mode)]
        cmd += ['-disposition:a:%d' % j, 'default' if j == 0 else '0']
    for j, (i, mode) in enumerate(subs): cmd += ['-c:s:%d' % j, mode]
    return cmd + [dst]


CHILD = {'ffmpeg': None, 'awake': None}


def keep_awake(on):
    """A Mac that falls asleep in the middle of a 16 GB file is no help."""
    p = CHILD['awake']; running = p is not None and p.poll() is None
    if on and not running and shutil.which('caffeinate'):
        CHILD['awake'] = subprocess.Popen(['caffeinate', '-i', '-w', str(os.getpid())])
    elif not on and running:
        p.terminate(); p.wait()


def work_files(cfg, key, sig):
    """This file's own names in the work folder. They follow from its path, size and date, so leftovers are recognised after a restart
    and never mixed up with another file: download, conversion in progress, finished conversion, unfinished upload."""
    h = os.path.join(cfg['work_dir'], hashlib.sha1((key + '|' + sig).encode()).hexdigest()[:12])
    return h + '.src', h + '.tmp.mkv', h + '.out.mkv', h + '.up.json'


def tidy(cfg, keep):
    """Remove leftovers of files that are finished with, given up on or gone (and those an older version left behind)."""
    for n in os.listdir(cfg['work_dir']):
        if (re.match(r'^[0-9a-f]{12}\.(src|tmp\.mkv|out\.mkv|up\.json)(\.tmp)?$', n) and n[:12] not in keep) or re.match(r'^(in|out)\.(sig|mkv|mp4|m4v|mov|ts|m2ts|avi|webm)$', n):
            os.remove(os.path.join(cfg['work_dir'], n))


def sig_of(e): return '%s|%s' % (e['size'], e['mtime'])


# --- is a file damaged? Only samples are taken, a few megabytes of it: enough to notice before somebody sits down to watch
LOOK = 1                                                        # goes up when this learns something new: every file is then looked at once more


def reader(src, headers=None):
    """-> function(position, length) for a file here or an address"""
    def read(at, n):
        if '://' not in src:
            with open(src, 'rb') as f: f.seek(at); return f.read(n)
        with urllib.request.urlopen(urllib.request.Request(src, headers=dict(headers or {}, Range='bytes=%d-%d' % (at, at + n - 1))), timeout=30) as r: return r.read(n)
    return read


def cut_short(read, size):
    """Does the file end before its own head says so? -> how many bytes are missing"""
    head = read(0, 4096); at = 0
    if head[:4] == b'\x1a\x45\xdf\xa3':                         # Matroska: everything is in one big part, which says how long it is
        i = head.find(b'\x18\x53\x80\x67') + 4
        if i < 4 or not head[i]: return 0
        n = 9 - head[i].bit_length(); size_of = int.from_bytes(head[i:i + n], 'big') & ((1 << 7 * n) - 1)
        return 0 if size_of == (1 << 7 * n) - 1 else max(0, i + n + size_of - size)
    if head[4:8] != b'ftyp': return 0
    for _ in range(100):                                        # MP4: one part after the other
        if at + 8 > size: break
        h = read(at, 16); n = int.from_bytes(h[:4], 'big')
        if n == 1: n = int.from_bytes(h[8:16], 'big')
        if n < 8: return 0
        at += n
    return max(0, at - size)


def holes(read, size, n=60):
    """Places with nothing but zeros: pieces that never arrived."""
    if size < 50e6: return []
    spots = [int(size * (i + .5) / n) for i in range(n)]
    with concurrent.futures.ThreadPoolExecutor(4) as pool: found = list(pool.map(lambda at: read(at, 1 << 16), spots))
    return [at for at, b in zip(spots, found) if len(b) > 4096 and not b.strip(b'\0')]


def play_some(src, headers, at, sound, secs=3):
    """-> (pictures, seconds of sound, is there anything to hear) that come out of three seconds of the film, or None if that takes too long"""
    cmd = ['ffmpeg', '-nostdin', '-v', 'error'] + (['-headers', headers] if headers else []) + ['-ss', '%.1f' % at, '-t', str(secs), '-i', src]
    if sound: cmd += ['-map', '0:a:0', '-ac', '1', '-ar', '8000', '-f', 's16le', 'pipe:1']
    try: r = subprocess.run(cmd + ['-map', '0:v:0', '-f', 'null', '-progress', 'pipe:2', '-'], capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    except subprocess.TimeoutExpired: return None
    n = re.findall(rb'^frame=\s*(\d+)', r.stderr, re.M)          # the rest of what it says may hold the address: never shown
    return int(n[-1]) if n else 0, len(r.stdout) / 16000.0, any(r.stdout)


def look_over(src, headers, info, size):
    """-> what is wrong with this file, in words; '' if nothing was found; None if it couldn't be found out"""
    dur = info['duration']; clock = lambda s: '%d:%02d:%02d' % (s // 3600, s // 60 % 60, s % 60) if s >= 3600 else '%d:%02d' % (s // 60, s % 60)
    def some(ats):                                               # neighbours are the same spot
        ats = [clock(a) for i, a in enumerate(ats) if not i or a - ats[i - 1] > 60]; last = 'later' if len(ats) > 3 else ats.pop()
        return ' and '.join(filter(None, [', '.join(ats[:3]), last]))
    if dur < 30 or not info['vcodec']: return ''
    read = reader(src, dict([headers.strip().split(': ', 1)]) if headers else None)
    lost = cut_short(read, size)
    if lost > max(1 << 20, size * .002): return 'The end is missing, about %s of it.' % clock(max(1, dur * lost / (size + lost)))
    empty = holes(read, size)
    if empty: return 'Parts of it are missing, at about %s.' % some([dur * a / size for a in empty])
    sound = bool(info['audio']); spots = [dur * x for x in (.02, .17, .33, .5, .66, .83, .97)]
    with concurrent.futures.ThreadPoolExecutor(3) as pool: got = list(zip(spots, pool.map(lambda a: play_some(src, headers, a, sound), spots)))
    if sum(g is None for _, g in got) > 2: return None
    got = [(a, g) for a, g in got if g]; usual = sorted(g[0] for _, g in got)[len(got) // 2]; heard = sorted(g[1] for _, g in got)[len(got) // 2]
    if usual < 5: return 'No picture comes out of it.'
    def again(a, bad):                                           # one odd spot may be a coincidence: a little later as well?
        g = play_some(src, headers, a + 4, sound); return g is not None and bad(g)
    if sound and heard < 1 or sound and not any(g[2] for _, g in got): return 'It has no sound.'
    odd = lambda g: g[0] < usual / 2 or sound and g[1] < heard / 2
    gaps = [a for a, g in got if odd(g) and again(a, odd)]
    return 'It breaks off at about %s.' % some(gaps) if gaps else ''


def looked(d, found, rel):
    """Remembers in this file's record what look_over has said."""
    if found is None: d['looks'] = d.get('looks', 0) + 1; return
    d['look'] = LOOK; d.pop('looks', None); d.pop('okay', None)
    if found: d['bad'], d['looked'] = found, time.time(); log('DAMAGED?', rel, '-', found)
    else: d.pop('bad', None)


def look_back(dav, st, files, src, budget=100):
    """Files from before there was this check, or that couldn't be looked at: a few each time, when there is nothing else to do."""
    t0 = time.time()
    for e in files:
        d = st['done'].get(e['path'])
        if not d or d.get('sig') != sig_of(e) or d.get('look') == LOOK or d.get('looks', 0) > 2: continue
        if time.time() - t0 > budget: break
        rel = e['path'][len(src):].lstrip('/'); set_status(True, state='working', stage='Looking for damage', file=rel, pct=None, detail='', started=time.time())
        try:
            r, c, final, authed = dav.open_get(e['path']); c.close(); h = ('Authorization: %s\r\n' % dav.auth) if authed else None
            looked(d, look_over(final, h, media_probe(final, h), e['size']), rel)
        except Gone: continue
        except Exception as ex: d['looks'] = d.get('looks', 0) + 1; log('could not be looked over:', rel, '(%s)' % type(ex).__name__)
        save_state(st)


def pending(cfg, st, e):
    d, f = st['done'].get(e['path']), st['failed'].get(e['path'], {})
    if d and d.get('sig') == sig_of(e): return False
    return f.get('n', 0) < cfg['max_attempts'] or f.get('sig', sig_of(e)) != sig_of(e)          # a replaced file gets a fresh chance


def send_up(api, local, path, note=None):
    def prog(sent, total):
        set_status(pct=sent * 100.0 / max(1, total), detail='%.1f / %.1f GB' % (sent / 1e9, total / 1e9))
    set_status(True, stage='Uploading', pct=0, detail='')
    log('uploading to', path, '(%.1f GB)' % (os.path.getsize(local) / 1e9))
    api.upload(local, path, prog, note)


def make_room(cfg, files, need):
    """Is there room for this file? Leftovers of other files go first if there isn't."""
    have = lambda: shutil.disk_usage(cfg['work_dir']).free + sum(os.path.getsize(p) for p in files[:3] if os.path.exists(p))
    if have() < need: tidy(cfg, [os.path.basename(files[0])[:12]])
    if have() < need: raise NoSpace('waiting for disk space: about %.0f GB needed, %.0f GB free' % (need / 1e9, shutil.disk_usage(cfg['work_dir']).free / 1e9))


def convert(cfg, src, tmp, out, info):
    errf = os.path.join(cfg['work_dir'], 'ffmpeg.err')
    with open(errf, 'w') as ef:
        p = CHILD['ffmpeg'] = subprocess.Popen(build_cmd(src, tmp, info), stdout=subprocess.PIPE, stderr=ef, text=True)
        for line in p.stdout:                                  # out_time_us=... lines
            if line.startswith('out_time_us=') and info['duration']:
                try: set_status(pct=min(99, int(line.split('=')[1]) / 1e6 * 100.0 / info['duration']))
                except ValueError: pass
        p.wait()
    with open(errf, errors='replace') as ef: err = ef.read()[-500:].strip()
    if 'No space left' in err: os.remove(tmp); raise NoSpace('waiting for disk space: the Mac filled up during the conversion')
    if p.returncode != 0: raise RuntimeError('ffmpeg failed: ' + (err or 'code %d' % p.returncode))
    got = media_probe(tmp)['duration']
    if info['duration'] and got < info['duration'] * 0.9: raise RuntimeError('the converted file is too short (%d of %d min) - the original may be damaged' % (got / 60, info['duration'] / 60))
    os.replace(tmp, out)


def process(dav, api, cfg, st, e, rel, results):
    key, sig = e['path'], sig_of(e)
    out_path = '/%s/%s.mkv' % (cfg['dest'].strip('/'), os.path.splitext(rel)[0])
    src, tmp, out, note = files = work_files(cfg, key, sig)
    def done(result, **kw):
        st['done'][key] = dict({'sig': sig, 'result': result, 'at': time.time()}, **kw)
    if key not in st['done'] and results.get(out_path, 0) > e['size'] * 0.1:              # an upload only appears once it is complete
        log('already converted earlier:', rel); return done('converted', out=out_path)
    set_status(True, state='working', stage='Checking', file=rel, pct=None, detail='', started=time.time())
    if not os.path.exists(out):                                     # otherwise only the upload is missing
        r, c, final, authed = dav.open_get(key); c.close()          # follow the redirect for probing
        try:
            info = media_probe(final, ('Authorization: %s\r\n' % dav.auth) if authed else None)
        except subprocess.TimeoutExpired:
            raise Trouble('put.io is too slow at the moment')
        except (subprocess.CalledProcessError, ValueError):         # never include the address: it carries a login token
            dav.sample(key, min(4 << 20, e['size']))                # is it the connection? then this raises Trouble instead
            raise RuntimeError('ffprobe could not read this file (corrupt, unfinished or unsupported)')
        if not cfg['convert_all'] and not needs_fix(info):
            if cfg.get('compatible') == 'copy' and api:             # optional: duplicate into dest via download + upload
                keep_awake(True); copy_path = '/%s/%s' % (cfg['dest'].strip('/'), rel)
                make_room(cfg, files, e['size'] * 1.05)
                download(dav, key, src, e['size']); send_up(api, src, copy_path, note); os.remove(src)
                return done('copied', out=copy_path)
            log('leaving in place (TV-compatible):', rel, '[%s]' % ','.join(str(a['codec']) for a in info['audio']))
            done('compatible'); set_status(True, stage='Looking for damage')
            try: looked(st['done'][key], look_over(final, ('Authorization: %s\r\n' % dav.auth) if authed else None, info, e['size']), rel)
            except (OSError, ValueError, http.client.HTTPException) as ex: looked(st['done'][key], None, rel)
            return
        if not api: raise Trouble('files need converting, but there is no oauth_token in config.json to upload them with')
        keep_awake(True)
        make_room(cfg, files, e['size'] * 2.1)
        have = os.path.getsize(src) if os.path.exists(src) else 0
        if have < e['size']: log('resuming the download of' if have else 'downloading', rel, '(%.1f GB)' % (e['size'] / 1e9))
        set_status(True, stage='Downloading', pct=0, detail='')
        download(dav, key, src, e['size'])
        try: found = look_over(src, None, info, e['size'])           # here on the disk it takes only a moment
        except (OSError, ValueError): found = None
        log('converting', rel, '[%s]' % ','.join(str(a['codec']) for a in info['audio']))
        set_status(True, stage='Converting audio', pct=0, detail='')
        convert(cfg, src, tmp, out, info)
        os.remove(src)
    else:
        found = None
        log('converted already, only the upload is missing:', rel)
    keep_awake(True)
    if not any(x['path'] == key for x in dav.list(os.path.dirname(key))):    # deleted while it was being converted (with Lantern's Delete button, for instance)?
        try: dav.open_get(key)[1].close()                                    # make sure
        except Gone: os.remove(out); raise                                   # then it shouldn't come back as a converted copy
    send_up(api, out, out_path, note)
    os.remove(out)
    done('converted', out=out_path); looked(st['done'][key], found, rel)
    log('done:', out_path)


def download(dav, path, dest, size):
    fails = 0
    while True:
        have = start = os.path.getsize(dest) if os.path.exists(dest) else 0
        if have == size: return
        try:
            r, c, _, _ = dav.open_get(path, have if have < size else 0)
            try:
                if r.status == 200: have = start = 0                     # from the beginning (asked for, or the server ignored Range)
                total = (r.getheader('Content-Range') or '').split('/')[-1] if r.status == 206 else r.getheader('Content-Length')
                if (total or '').isdigit() and int(total) != size: raise Gone()                  # not the file that was listed
                t0 = time.time()
                with open(dest, 'ab' if have else 'wb') as f:
                    while have < size:
                        try: b = r.read(1 << 20)
                        except NET as ex: raise Trouble(type(ex).__name__)
                        if not b: raise Trouble('closed early')
                        try: f.write(b)
                        except OSError: raise NoSpace('waiting for disk space: the Mac filled up during the download')
                        have += len(b)
                        set_status(pct=have * 100.0 / max(1, size), detail='%.1f / %.1f GB · %.0f MB/s' % (have / 1e9, size / 1e9, (have - start) / max(0.001, time.time() - t0) / 1e6))
            finally:
                c.close()
        except Trouble as ex:
            fails = 1 if have - start >= 1 << 20 else fails + 1          # it did get further: start counting again
            if fails > 8: raise Trouble('the download keeps breaking off (%s)' % ex)
            log('download interrupted at %.1f GB (%s), carrying on' % (have / 1e9, ex)); time.sleep(WAIT * fails)


def apply_retries(st, attempts=3):
    """Requests from the status page. -> True if there is something to try again."""
    if not os.path.exists(RETRY): return False
    req = read_json(RETRY, []); os.remove(RETRY)
    again = [p for p in req if not p.startswith('dismiss:')]
    for t in [p[8:] for p in req if p.startswith('dismiss:')]:           # hide from the status page, and do not try this file again
        for k, v in st['failed'].items():
            if t == '*' or k == t: v['hidden'] = True; v['n'] = max(v.get('n', 0), attempts)
        for k, v in st['done'].items():
            if v.get('bad') and (t == '*' or k == t): v['okay'] = True      # it plays well enough
        log('cleared from the list of problems:', 'everything' if t == '*' else os.path.basename(t))
    for p in again:
        if p == '*': st['failed'].clear()
        else: st['failed'].pop(p, None)
        for k, v in st['done'].items():
            if v.get('bad') and (p == '*' or k == p): v.pop('look', None)      # to be looked at once more
        log('trying again:', 'all failed files' if p == '*' else os.path.basename(p))
    save_state(st)
    return bool(again)


def one_pass(dav, api, cfg, st):
    """-> (something still in the way, or '', and whether to start over right away)"""
    apply_retries(st, cfg['max_attempts'])
    top = {os.path.basename(e['path']).lower(): e['path'] for e in dav.list('/') if e['dir']}      # 'incoming' == 'Incoming'
    src, dest = (top.get(cfg[k].strip('/').lower(), '/' + cfg[k].strip('/')) for k in ('source', 'dest'))
    cfg['dest'] = dest
    files = list(dav.walk(src, must=True)); results = {e['path']: e['size'] for e in dav.walk(dest)}
    seen = set(e['path'] for e in files)
    for part in ('done', 'failed'):                                      # deleted from put.io: forget our record too
        for k in [k for k in st[part] if k.startswith(src + '/') and k not in seen]: del st[part][k]
    save_state(st)
    write_json(INVENTORY, {'at': time.time(), 'complete': True, 'roots': [src, dest], 'host': dav.host, 'paths': sorted(seen | set(results))})      # lets the helper drop cached data of deleted files
    os.makedirs(cfg['work_dir'], exist_ok=True)
    tidy(cfg, [os.path.basename(work_files(cfg, e['path'], sig_of(e))[0])[:12] for e in files if pending(cfg, st, e)])
    problem, again = '', False
    for e in files:
        again = apply_retries(st, cfg['max_attempts']) or again
        if not pending(cfg, st, e): continue
        rel = e['path'][len(src):].lstrip('/')
        f = st['failed'].get(e['path'], {}); f = f if f.get('sig', sig_of(e)) == sig_of(e) else {}
        def note(ex, **kw): st['failed'][e['path']] = dict({'n': f.get('n', 0), 'tries': f.get('tries', 0), 'err': str(ex), 'at': time.time(), 'sig': sig_of(e)}, **kw)
        try:
            process(dav, api, cfg, st, e, rel, results)
            st['failed'].pop(e['path'], None)
        except Gone:
            log('deleted or changed in the meantime:', rel); again = again or not f.get('gone'); note('deleted or changed on put.io', waiting=True, gone=True)
        except NoSpace as ex:
            log('waiting:', rel, '-', ex); note(ex, waiting=True); problem = str(ex)
        except Trouble as ex:
            if not dav.alive() or not api: raise                         # put.io as a whole is out of reach: no file is to blame, try again later
            if f.get('tries', 0) < 4:
                log('not now:', rel, '-', ex); note(ex, tries=f.get('tries', 0) + 1, waiting=True)
            else:
                log('FAILED:', rel, '-', ex); note(ex, tries=0, n=f.get('n', 0) + 1)
        except Exception as ex:
            log('FAILED (%d/%d):' % (f.get('n', 0) + 1, cfg['max_attempts']), rel, '-', ex); note(ex, n=f.get('n', 0) + 1)
        save_state(st)
    if not problem and not again and shutil.which('ffmpeg'): look_back(dav, st, files, src)
    return problem, again


def trim_log():
    """The service's log is one ever-growing file; keep the last part of it."""
    path = os.path.join(CONF_DIR, 'sync.log')
    try:
        if os.fstat(1).st_size > 2 << 20 and fcntl.fcntl(1, fcntl.F_GETFL) & os.O_APPEND and os.path.samestat(os.stat(path), os.fstat(1)):
            with open(path, 'rb') as f: f.seek(-200000, 2); keep = f.read()
            os.ftruncate(1, 0); os.write(1, keep)
    except OSError:
        pass


def selftest(dav, api, cfg):
    log('Listing', cfg['source'], '...')
    log('OK - %d video file(s) found' % len(list(dav.walk('/' + cfg['source'].strip('/'), must=True))))
    if not api:
        log('NO oauth_token in config - converted files cannot be uploaded.')
    else:
        tmp = os.path.join(CONF_DIR, 'selftest.txt')
        with open(tmp, 'w') as f: f.write('lantern selftest\n')
        fid = api.upload(tmp, '/%s/.lantern-selftest.txt' % cfg['dest'].strip('/')); os.remove(tmp)
        log('OK - API upload to', cfg['dest'], 'works (file id %s)' % fid)
        if fid: log('cleanup delete ->', api.delete(fid))
    for t in ('ffmpeg', 'ffprobe'):
        log(t, 'found' if shutil.which(t) else 'MISSING (brew install ffmpeg)')


def run(cfg):
    dav = Dav(cfg); api = PutioApi(cfg) if cfg['oauth_token'] and 'YOUR_' not in cfg['oauth_token'] else None
    if '--selftest' in sys.argv: return selftest(dav, api, cfg)
    if not shutil.which('ffmpeg'): sys.exit('ffmpeg not found (brew install ffmpeg)')
    st = load_state(); every = max(30, int(cfg['interval'])); born, token_at = config_now(), 0
    set_status(True, state='idle', stage='', file='', pct=None, detail='', problem='', started=time.time(), token='' if api else 'missing')
    log('watching', cfg['webdav'] + '/' + cfg['source'], '->', cfg['dest'], '(Python %s)' % sys.version.split()[0])
    told, told_at = '', 0
    while True:
        problem, wait = '', every
        if api and time.time() >= token_at:                                           # once a day is enough; a token that is refused is looked at every hour
            good = api.token_state() or ST['token']
            if good == 'refused' != ST['token']: log('put.io refuses the oauth_token: converted files can\'t be uploaded until there is a new one in config.json')
            set_status(True, token=good); token_at = time.time() + (86400 if good == 'ok' else 3600)
        try:
            problem, again = one_pass(dav, api, cfg, st)
            told = ''
            if again: wait = 0
        except Trouble as ex:
            problem, wait = str(ex), min(every, 60)
            if isinstance(ex, Refused): token_at = 0
            if problem != told or time.time() - told_at > 1800: log('stopped for now:', ex); told, told_at = problem, time.time()      # not every minute of a long outage
        except Exception as ex:
            problem = 'unexpected error (%s)' % type(ex).__name__; log('pass failed:', type(ex).__name__, ex)
        keep_awake(False); trim_log()
        set_status(True, state='idle', stage='', file='', pct=None, detail='', problem=problem, lastPass=time.time(), nextPass=time.time() + wait)
        if '--once' in sys.argv: break
        if not os.path.exists(os.__file__): log('this Python has been removed or replaced; starting again with the current one'); break      # launchd starts it again
        end = time.time() + wait
        while time.time() < end and not os.path.exists(RETRY) and not config_changed(born): time.sleep(1)          # a click on the status page is answered at once
        if config_changed(born): log('config.json has changed; starting again with it'); break


def main():
    def stop(*a):
        signal.signal(signal.SIGTERM, signal.SIG_IGN); raise Stopped()
    signal.signal(signal.SIGTERM, stop)
    try:
        run(load_cfg())
    except Stopped:
        log('stopped; unfinished work carries on next time')
        set_status(True, state='stopped', stage='', file='', pct=None, detail='', nextPass=None)
    finally:
        p = CHILD['ffmpeg']
        if p is not None and p.poll() is None:
            p.terminate()
            try: p.wait(5)
            except subprocess.TimeoutExpired: p.kill()


if __name__ == '__main__':
    main()
