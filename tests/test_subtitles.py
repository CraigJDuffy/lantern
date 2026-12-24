"""Subtitles that fit themselves: made-up speech (bursts of noise) in a made-up film, against a helper of its own.   python3 tests/test_subtitles.py"""
import array, functools, http.server, json, os, random, shutil, socket, subprocess, sys, tempfile, threading, time, urllib.error, urllib.parse, urllib.request, wave
HERE = os.path.dirname(os.path.abspath(__file__)); PY = os.environ.get('PY') or sys.executable
SRC = os.path.join(HERE, '..', 'transcoder')
PORT = int(os.environ.get('PORT') or [x.bind(('127.0.0.1', 0)) or x.getsockname()[1] for x in [socket.socket()]][0]); home = tempfile.mkdtemp(prefix='subfit'); web = os.path.join(home, 'web'); os.makedirs(web); ok = bad = 0
def t(name, cond, got=''):
    global ok, bad
    if cond: ok += 1
    else: bad += 1; print('FAIL', name, ' got:', json.dumps(got)[:300])
if not shutil.which('ffmpeg'): print('skipped: ffmpeg is missing'); sys.exit(0)
R = random.Random(5); RATE, MINUTES = 8000, 24
def talk(r):
    out, at = [], 20.0
    while at < MINUTES * 60 - 10: d = r.uniform(.8, 4); out.append([at, at + d + r.uniform(0, 1), int(d * 14)]); at += d + (r.uniform(.2, 2.5) if r.random() < .75 else r.uniform(4, 25))
    return out
lines = talk(R); noise = [array.array('h', [int(R.gauss(0, s)) for _ in range(RATE)]) for s in (250, 330, 2600, 3400)]; pcm = array.array('h')
for i in range(MINUTES * 60): pcm.extend(noise[i % 2])
for a, b, n in lines:
    for x in range(int(a * RATE), int((a + n / 14) * RATE)):
        if (x // 900) % 5: pcm[x] = noise[2 + (x // 7000) % 2][x % RATE]
w = wave.open(os.path.join(home, 'x.wav'), 'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(pcm.tobytes()); w.close()
subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', os.path.join(home, 'x.wav'), '-f', 'lavfi', '-i', 'color=c=gray:s=64x36:r=2:d=%d' % (MINUTES * 60), '-map', '1:v', '-map', '0:a', '-c:v', 'mpeg4', '-c:a', 'ac3', '-ar', '48000', '-ac', '2', os.path.join(web, 'Film.mkv')], check=True)
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def copyfile(self, a, b):
        try: super().copyfile(a, b)
        except OSError: pass
    def do_GET(self):                                          # just enough of byte ranges for jumping
        f = os.path.join(web, os.path.basename(urllib.parse.urlparse(self.path).path)); r = self.headers.get('Range')
        if not os.path.exists(f): self.send_error(404); return
        size = os.path.getsize(f); a = int(r[6:].split('-')[0]) if r else 0; b = int(r[6:].split('-')[1] or size - 1) if r else size - 1; b = min(b, size - 1)
        self.send_response(206 if r else 200); self.send_header('Accept-Ranges', 'bytes'); self.send_header('Content-Length', str(b - a + 1)); self.send_header('Content-Range', 'bytes %d-%d/%d' % (a, b, size)); self.end_headers()
        with open(f, 'rb') as h:
            h.seek(a)
            try: self.wfile.write(h.read(b - a + 1))
            except OSError: pass
srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Quiet); threading.Thread(target=srv.serve_forever, daemon=True).start(); film = 'http://127.0.0.1:%d/Film.mkv' % srv.server_address[1]
def ask(body, src=film, wait=60):
    end = time.time() + wait
    while True:
        try:
            with urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:%d/subfit?a=0&src=%s' % (PORT, urllib.parse.quote(src, safe='')), json.dumps(body).encode()), timeout=20) as r: j = json.load(r)
        except urllib.error.HTTPError as e: return {'status': e.code}
        if j.get('state') != 'working' or time.time() > end: return j
        time.sleep(.3)
move = lambda off, rate=1.0, l=lines: {'lines': [[round((a - off) / rate, 2), round((b - off) / rate, 2), n] for a, b, n in l]}
env = dict(os.environ, HOME=home, LANTERN_TMP=os.path.join(home, 'tmp'), LANTERN_SONOS='', PYTHONDONTWRITEBYTECODE='1'); p = subprocess.Popen([PY, os.path.join(SRC, 'server.py'), str(PORT)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for i in range(60):
        try: urllib.request.urlopen('http://127.0.0.1:%d/alive' % PORT, timeout=2); break
        except OSError: time.sleep(.2)
    for off, rate in ((0, 1.0), (4.2, 1.0), (-38.5, 1.0), (1.0, 25 / 23.976)):
        r = ask(move(off, rate)); t('moved by %s, speed %.3f' % (off, rate), r.get('sure') and abs(r['shift'] - off) < .35 and abs(r['rate'] - rate) < 1e-6, r)
    r = ask(move(0, 1, talk(random.Random(99)))); t('the lines of another film fit nowhere', r.get('state') == 'ready' and not r['sure'], r)
    t0 = time.time(); r = ask(move(4.2)); t('known the second time', r.get('sure') and time.time() - t0 < 1, r)
    t('too few lines to tell', ask({'lines': move(0)['lines'][:12]}) == {'state': 'ready', 'sure': False})
    r = ask(move(3), film.replace('Film', 'Gone')); t('a film that is gone: no answer, but an end', r.get('state') == 'ready' and not r['sure'], r)
    for odd in ({}, {'lines': 'x'}, {'lines': [[1, 2]] * 50}, {'lines': [[1, 2, 'x']] * 50}, {'lines': [[1, 2, True]] * 50}, {'lines': [[1e9, 2, 3]] * 50}): t('odd data is turned away', ask(odd).get('status') == 400, odd if len(str(odd)) < 60 else str(odd)[:60])
    t('only http', ask(move(0), 'file:///etc/hosts').get('status') == 400)
finally: p.terminate(); srv.shutdown()
shutil.rmtree(home, ignore_errors=True); print('subfittest: %d fine, %d wrong (Python %s)' % (ok, bad, subprocess.run([PY, '-V'], capture_output=True, text=True).stdout.split()[-1])); sys.exit(bool(bad))
