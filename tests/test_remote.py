"""The phone as a remote control: this script plays both the app and the phone.   python3 tests/test_remote.py   Starts a helper of its own with an empty home folder."""
import concurrent.futures as cf, json, os, re, shutil, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request
S = os.path.dirname(os.path.abspath(__file__)); R = os.path.dirname(S)
ok = bad = 0
def t(what, yes, got=''):
    global ok, bad
    if yes: ok += 1
    else: bad += 1; print('FAIL', what, '  got:', str(got)[:300])
def free():
    with socket.socket() as s: s.bind(('127.0.0.1', 0)); return s.getsockname()[1]
PORT, REMOTE, PHONE = free(), free(), free(); KEY = 'Abcdefghijklmnopqrstuv12'; home = tempfile.mkdtemp(prefix='remote'); env = dict(os.environ, HOME=home, PYTHONDONTWRITEBYTECODE='1')
for n in ('LANTERN',): env.update({n + '_TMP': home + '/tmp', n + '_REMOTE_PORT': str(REMOTE), n + '_PHONE_PORT': str(PHONE), n + '_SONOS': '127.0.0.1:1'})
py = os.environ.get('PY', sys.executable); subprocess.run([py, os.path.join(R, 'transcoder/server.py'), str(PORT), '--tv'], env=env, stdout=subprocess.PIPE, timeout=20)
def app(do, wait=30, **more): return json.load(urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:%d/remote' % PORT, json.dumps(dict(more, do=do)).encode()), timeout=wait))
def web(path, data=None, host=None, wait=30):
    r = urllib.request.Request('http://127.0.0.1:%d%s' % (REMOTE, path), (data if isinstance(data, bytes) else json.dumps(data).encode()) if data is not None else None, {'Host': host} if host else {})
    try: x = urllib.request.urlopen(r, timeout=wait); return x.status, x.read(), dict(x.headers)
    except urllib.error.HTTPError as e: return e.code, e.read(), dict(e.headers)
    except (urllib.error.URLError, ConnectionError, TimeoutError, socket.timeout) as e: return 0, type(e).__name__, {}
J = lambda r: json.loads(r[1]) if r[1] else None; pool = cf.ThreadPoolExecutor(8); P = '/r/' + KEY
try:
    for _ in range(40):
        try: urllib.request.urlopen('http://127.0.0.1:%d/alive' % PORT, timeout=2); break
        except OSError: time.sleep(.2)
    t('closed until the app opens it', web(P)[0] == 0); t('nothing to wait for', app('wait') == {'ok': False}); t('a short or odd key is no key', not app('on', key='abc')['ok'] and not app('on', key=KEY + '/x')['ok'] and not app('on')['ok'])
    j = app('on', key=KEY); t('open', j['ok'] and j['port'] == REMOTE and re.match(r'^\d+(\.\d+){3}$', j['ip']) and not j['ip'].startswith('127.'), j)
    s, x, h = web(P); t('the page', s == 200 and b'id="now"' in x and b'<script>' in x, (s, x[:80])); t('nothing from elsewhere but pictures', "default-src 'none'" in h['Content-Security-Policy'] and 'img-src \'self\' https://image.tmdb.org' in h['Content-Security-Policy'] and h['Cache-Control'] == 'no-store' and h['Referrer-Policy'] == 'no-referrer', h); t('the key isn’t in it', KEY.encode() not in x)
    for path in ('/', '/r/', '/r/' + KEY[:-1], '/r/' + KEY[:-1] + 'x', '/r/' + KEY + 'x', '/r/' + 'x' * 24 + '/state', '/remote.html', '/server.py', P + '/../../server.py', P + '/x', '/%72/' + KEY):
        r = web(path); t('not found: ' + path, r[0] == 404 and b'id="now"' not in r[1], r[0])
    t('not without the key: do', web('/r/' + 'x' * 24 + '/do', {'do': 'pause'})[0] == 404); t('a name that points here is turned away', web(P, host='evil.example')[0] == 403 and web(P + '/do', {'do': 'pause'}, host='evil.example')[0] == 403)
    t('the picture for the home screen', web('/icon.png')[0] in (200, 404))
    w = pool.submit(app, 'wait'); time.sleep(.4); first = pool.submit(web, P + '/state?n=0'); j = w.result(5); t('the app hears that a phone looks', j['todo'] == [{'do': 'hello'}] and j['phones'] and j['ok'], j)
    app('state', state={'title': 'Film', 'pos': 61, 'dur': 5400, 'paused': False, 'lib': 'a'}); r = first.result(5); j = J(r); t('the phone gets the state as soon as there is one', r[0] == 200 and j['title'] == 'Film' and j['pos'] == 61 and j['age'] < 1 and j['n'] > 0, j); n = j['n']
    t0 = time.time(); nxt = pool.submit(web, P + '/state?n=%d' % n); time.sleep(1); t('then it waits', not nxt.done()); app('state', state={'title': 'Film', 'pos': 62, 'dur': 5400, 'paused': True, 'lib': 'a'}); j = J(nxt.result(5)); t('until something changes', j['paused'] is True and j['n'] == n + 1 and time.time() - t0 < 3, j)
    t('a new page gets it at once', J(web(P + '/state?n=0', wait=3))['pos'] == 62)
    w = pool.submit(app, 'wait'); time.sleep(.3); t0 = time.time(); r = web(P + '/do', {'do': 'pause', 'evil': [1, 2], 'k': {'a': 1}, 'id': 'x' * 400}); j = w.result(5); t('a tap arrives at once, without what doesn’t belong there', r[0] == 200 and time.time() - t0 < 1 and [{k: v for k, v in c.items() if k != 'n'} for c in j['todo']] == [{'do': 'pause'}], j)
    web(P + '/do', {'do': 'by', 'd': 30}); web(P + '/do', {'do': 'to', 't': 12.5}); j = app('wait'); t('taps in between are kept, in order', [(c['do'], c.get('d', c.get('t'))) for c in j['todo']] == [('by', 30), ('to', 12.5)], j)
    web(P + '/do', {'do': 'text', 'f': 'in-url', 'v': 'u' * 450, 'done': True}); web(P + '/do', {'do': 'text', 'f': 'q', 'v': 'x' * 501}); j = app('wait')['todo']; t('typed on the phone: up to 500 signs', j[0].get('v') == 'u' * 450 and j[0]['f'] == 'in-url' and j[0]['done'] is True and 'v' not in j[1], j)
    q = pool.submit(web, P + '/do', {'do': 'title', 'id': 't:x', 's': 2}); c = app('wait')['todo'][0]; t('a question', c['do'] == 'title' and c['id'] == 't:x' and c['s'] == 2, c); app('answer', n=c['n'], data={'id': 't:x', 'eps': [{'n': 'Ä'}]}); r = q.result(5); t('and its answer', r[0] == 200 and J(r)['eps'][0]['n'] == 'Ä', r)
    t('an answer nobody asked for', app('answer', n=9999, data={})['ok'])
    for odd in (b'', b'x', b'[]', b'{"do":"delete"}', b'{"do":5}', b'{"do":["pause"]}'): r = web(P + '/do', odd); t('turned away: %s' % odd, r[0] == 400, r[0])
    a = pool.submit(app, 'wait'); time.sleep(.3); b = pool.submit(app, 'wait'); t('the older one gives way', a.result(3) == {'ok': True, 'todo': [], 'phones': True}); web(P + '/do', {'do': 'skip'}); t('the newer one gets it', b.result(3)['todo'][0]['do'] == 'skip')
    try: urllib.request.urlopen('http://%s:%d/alive' % (app('on', key=KEY)['ip'], PORT), timeout=3); t('the helper itself stays closed to the network', False)
    except OSError: t('the helper itself stays closed to the network', True)
    new = KEY[::-1]; j = app('on', key=new); t('another key', j['ok'] and web(P)[0] == 404 and web('/r/' + new)[0] == 200, j)
    late = pool.submit(web, '/r/' + new + '/state?n=0'); t('a phone at the new page', app('wait')['todo'] == [{'do': 'hello'}]); w = pool.submit(app, 'wait'); time.sleep(.3); t('switched off', app('off')['ok'] is False and w.result(3)['ok'] is False); t('a phone that waits hears it', late.result(5)[0] == 503); time.sleep(1.2); t('and the door is shut', web('/r/' + new)[0] == 0 and app('wait') == {'ok': False})
    t('open again', app('on', key=new)['ok'] and web('/r/' + new)[0] == 200); app('off')
finally:
    p = subprocess.run(['pgrep', '-f', 'server.py %d --tv' % PORT], stdout=subprocess.PIPE).stdout.split()
    for x in p: os.kill(int(x), 15)
    shutil.rmtree(home, ignore_errors=True)
print('remotetest: %d fine, %d wrong (Python %s)' % (ok, bad, subprocess.run([py, '-V'], stdout=subprocess.PIPE).stdout.decode().split()[-1]), flush=True); os._exit(bool(bad))
