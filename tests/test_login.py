"""A film from a server that wants a login, handed through by the helper.   python3 tests/test_login.py   Starts a stand-in server and a helper of its own; needs ffmpeg."""
import atexit, base64, hashlib, http.client, http.server, json, os, re, shutil, socket, subprocess, sys, tempfile, threading, time, urllib.parse as up, urllib.request as ur
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); PY = sys.executable; good = bad = 0; home = tempfile.mkdtemp(); atexit.register(shutil.rmtree, home, True); f = os.path.join(home, 'film.mkv')
subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=s=256x144:d=20', '-f', 'lavfi', '-i', 'sine=d=20', '-c:v', 'mpeg4', '-c:a', 'aac', f], check=True)
with open(f, 'rb') as x: DATA = x.read()
DATA = DATA + bytes(range(256)) * 4000                                       # longer than what the stand-in sends in one go
AUTH = 'Basic ' + base64.b64encode(b'demo:p@ss word').decode(); SEEN = []


def t(what, ok, more=''):
    global good, bad
    if ok: good += 1
    else: bad += 1; print('FAILED:', what, more)


class Stub(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        SEEN.append((self.path, self.headers.get('Range'), bool(self.headers.get('Authorization'))))
        link = self.path.startswith('/link/')
        if not link and self.headers.get('Authorization') != AUTH: self.send_response(401); self.send_header('WWW-Authenticate', 'Basic realm="x"'); self.send_header('Content-Length', '0'); self.end_headers(); return
        if 'missing' in self.path: self.send_response(404); self.send_header('Content-Length', '0'); self.end_headers(); return
        if 'moved' in self.path and not link: self.send_response(302); self.send_header('Location', 'http://localhost:%d/link/moved.mkv' % self.server.server_port); self.send_header('Content-Length', '0'); self.end_headers(); return
        m = re.match(r'bytes=(\d*)-(\d*)$', self.headers.get('Range') or ''); a, b = 0, len(DATA) - 1
        if m and m[1]: a, b = int(m[1]), min(b, int(m[2] or b))
        elif m and m[2]: a = len(DATA) - int(m[2])
        if a > b: self.send_response(416); self.send_header('Content-Length', '0'); self.end_headers(); return
        self.send_response(206 if m else 200)
        if m: self.send_header('Content-Range', 'bytes %d-%d/%d' % (a, b, len(DATA)))
        self.send_header('Content-Length', str(b + 1 - a)); self.end_headers()
        d = DATA[a:b + 1]
        try: self.wfile.write(d[:300000] if 'cut' in self.path else d)
        except OSError: pass
        self.close_connection = True


stub = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Stub); threading.Thread(target=stub.serve_forever, daemon=True).start(); SP = stub.server_port
with socket.socket() as s: s.bind(('127.0.0.1', 0)); PORT = s.getsockname()[1]
env = dict(os.environ, HOME=home, LANTERN_TMP=os.path.join(home, 'tmp'), LANTERN_SONOS='127.0.0.1:9', PYTHONDONTWRITEBYTECODE='1'); os.makedirs(env['LANTERN_TMP'])
helper = subprocess.Popen([PY, os.path.join(ROOT, 'transcoder/server.py'), str(PORT)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def ask(path, rng=None, method='GET', host=None):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=30); h = {'Range': rng} if rng else {}
    if host: h['Host'] = host
    c.request(method, path, headers=h); r = c.getresponse(); d = r.read(); c.close(); return r.status, dict((k.lower(), v) for k, v in r.getheaders()), d


try:
    for _ in range(60):
        try: ask('/alive'); break
        except OSError: time.sleep(.1)
    src = lambda name, login='demo:p%40ss%20word@': 'http://%s127.0.0.1:%d/%s' % (login, SP, name); P = lambda *a: '/pass?src=' + up.quote(src(*a), safe=''); sha = lambda b: hashlib.sha1(b).hexdigest(); N = len(DATA)
    s, h, d = ask(P('a film.mkv'.replace(' ', '%20'))); t('the whole film', s == 200 and d == DATA and h['content-length'] == str(N) and h['content-type'] == 'video/x-matroska' and h['accept-ranges'] == 'bytes', (s, h, len(d)))
    s, h, d = ask(P('film.mp4'), 'bytes=1000-'); t('from the middle', s == 206 and d == DATA[1000:] and h['content-range'] == 'bytes 1000-%d/%d' % (N - 1, N) and h['content-type'] == 'video/mp4', (s, h, len(d)))
    s, h, d = ask(P('film.mkv'), 'bytes=500-1499'); t('a piece', s == 206 and d == DATA[500:1500] and h['content-length'] == '1000', (s, h, len(d)))
    s, h, d = ask(P('film.mkv'), 'bytes=-100'); t('the end', s == 206 and d == DATA[-100:], (s, h, len(d)))
    s, h, d = ask(P('film.mkv'), 'bytes=%d-' % (N + 5)); t('behind the end: 416', s == 416, s)
    s, h, d = ask(P('cut.mkv')); t('the server hangs up again and again: complete all the same', s == 200 and d == DATA, (s, len(d), N)); t('it went on where it stopped', [x[1] for x in SEEN if 'cut' in x[0]][:3] == [None, 'bytes=300000-%d' % (N - 1), 'bytes=600000-%d' % (N - 1)], [x for x in SEEN if 'cut' in x[0]][:4])
    s, h, d = ask(P('film.mkv', 'demo:wrong@')); t('wrong login: says so', s >= 400 and json.loads(d)['code'] == 'login', (s, d[:200]))
    s, h, d = ask(P('missing.mkv')); t('a file that is gone: says so', s >= 400 and json.loads(d)['code'] == 'gone', (s, d[:200]))
    s, h, d = ask('/pass?src=' + up.quote('file:///etc/hosts', safe='')); t('no files of this computer', s >= 400 and b'127.0.0.1' not in d, (s, d[:200]))
    s, h, d = ask('/prepare?src=' + up.quote(src('film.mkv'), safe=''), host='127.0.0.1:%d' % PORT); j = json.loads(d); t('with a login: the address is the helper’s own', s == 200 and j.get('url') == 'http://127.0.0.1:%d/pass?src=%s' % (PORT, up.quote(src('film.mkv'), safe='')), (s, d[:300]))
    if s == 200: r = ur.urlopen(ur.Request(j['url'], headers={'Range': 'bytes=0-9'})); t('and it works', r.status == 206 and r.read() == DATA[:10])
    s, h, d = ask('/prepare?src=' + up.quote(src('open.mkv', ''), safe='')); t('without a login where one is needed: says so', s >= 400 and json.loads(d)['code'] == 'login', (s, d[:200]))
    s, h, d = ask('/prepare?src=' + up.quote(src('moved.mkv'), safe='')); j = json.loads(d); t('a server that sends us on: its link, as before', s == 200 and j.get('url') == 'http://localhost:%d/link/moved.mkv' % SP, (s, d[:300])); t('and the login stays with the first server', not any(x[2] for x in SEEN if x[0].startswith('/link/')))
finally: helper.terminate(); helper.wait()
print('login: %d passed, %d failed' % (good, bad)); sys.exit(bool(bad))
