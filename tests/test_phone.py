"""The page for setting Lantern up with a phone.   python3 tests/test_phone.py   Starts a helper of its own with an empty home folder."""
import json, os, re, shutil, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request
S = os.path.dirname(os.path.abspath(__file__)); R = os.path.dirname(S)
ok = bad = 0
def t(what, yes, got=''):
    global ok, bad
    if yes: ok += 1
    else: bad += 1; print('FAIL', what, '  got:', str(got)[:300])
def free():
    with socket.socket() as s: s.bind(('127.0.0.1', 0)); return s.getsockname()[1]
PORT, PHONE = free(), free()
home = tempfile.mkdtemp(prefix='phone'); env = dict(os.environ, HOME=home, PYTHONDONTWRITEBYTECODE='1')
for n in ('LANTERN',): env.update({n + '_TMP': home + '/tmp', n + '_PHONE_PORT': str(PHONE), n + '_SONOS': '127.0.0.1:1'})
py = os.environ.get('PY', sys.executable)
subprocess.run([py, os.path.join(R, 'transcoder/server.py'), str(PORT), '--tv'], env=env, stdout=subprocess.PIPE, timeout=20)
def ask(do, **more):
    r = urllib.request.Request('http://127.0.0.1:%d/setup' % PORT, json.dumps(dict(more, do=do)).encode()); return json.load(urllib.request.urlopen(r, timeout=8))
def web(path, data=None, host=None, method=None):
    r = urllib.request.Request('http://127.0.0.1:%d%s' % (PHONE, path), json.dumps(data).encode() if data is not None else None, {'Host': host} if host else {})
    try: x = urllib.request.urlopen(r, timeout=8); return x.status, x.read().decode(), dict(x.headers)
    except urllib.error.HTTPError as e: return e.code, e.read().decode(), dict(e.headers)
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e: return 0, type(e).__name__, {}
try:
    for _ in range(40):
        try: urllib.request.urlopen('http://127.0.0.1:%d/alive' % PORT, timeout=2); break
        except OSError: time.sleep(0.2)
    t('closed until the app asks', web('/')[0] == 0, web('/')); t('nothing to look at yet', ask('look') == {'ok': False, 'open': False})
    form = {'url': 'https://dav.example.org/a"b<c>', 'user': 'jo & co', 'folders': 'Movies, TV', 'profile': '', 'tc': '', 'pass': True, 'tmdb': False, 'subdl': False}
    j = ask('open', form=form); t('open', j['ok'] and re.match(r'^\d{4}$', j['code']) and j['port'] == PHONE and re.match(r'^\d+\.\d+\.\d+\.\d+$', j['ip']) and not j['ip'].startswith('127.'), j); code = j['code']
    s, x, h = web('/'); t('the first page asks for the code', s == 200 and 'four digits' in x and 'dav.example' not in x and code not in x, (s, x[-300:])); t('no script from elsewhere, nothing kept', "default-src 'none'" in h.get('Content-Security-Policy', '') and h.get('Cache-Control') == 'no-store', h)
    t('nobody has seen the form', ask('look')['seen'] is False)
    s, x, h = web('/' + code); t('with it: the form', s == 200 and 'value="https://dav.example.org/a&quot;b&lt;c&gt;"' in x and 'value="jo &amp; co"' in x and 'value="Movies, TV"' in x, x[-1500:]); t('the password isn’t in it, only that there is one', re.search(r'name="pass" type="password" value="" placeholder="unchanged"', x), re.findall('name="pass"[^>]*', x)); t('all fields', all('name="%s"' % k in x for k in ('url', 'user', 'pass', 'folders', 'profile', 'tc', 'tmdb', 'subdl')))
    j = ask('look'); t('the app hears that a phone is there', j['seen'] and j['open'] and j['n'] == 0 and j['sent'] is None, j)
    s, x, h = web('/' + code, {'url': 'http://nas/x', 'user': 'u', 'pass': 'p@ss "w"', 'folders': '', 'profile': 'home', 'tc': '', 'tmdb': 'k', 'subdl': '', 'more': 'no'}); t('send it', s == 200 and json.loads(x) == {'n': 1}, (s, x))
    j = ask('look'); t('the app gets it', j['n'] == 1 and j['sent'] == {'url': 'http://nas/x', 'user': 'u', 'pass': 'p@ss "w"', 'folders': '', 'profile': 'home', 'tc': '', 'tmdb': 'k', 'subdl': ''}, j); j = ask('look'); t('once', j['sent'] is None and j['n'] == 1, j)
    t('no word yet', json.loads(web('/%s/state' % code)[1]) == {'n': 1, 'say': '', 'ok': False}); ask('say', ok=False, text='Wrong password.'); t('the phone hears what went wrong', json.loads(web('/%s/state' % code)[1]) == {'n': 1, 'say': 'Wrong password.', 'ok': False})
    x = web('/' + code)[1]; t('the form has what was sent, without the password', 'value="http://nas/x"' in x and 'p@ss' not in x); web('/' + code, {'url': 'http://nas/y'}); t('again: the old word is gone', json.loads(web('/%s/state' % code)[1]) == {'n': 2, 'say': '', 'ok': False}); t('missing fields are empty', ask('look')['sent']['user'] == '')
    t('rubbish', web('/' + code, [1])[0] == 400 and ask('look')['n'] == 2); t('a website with a name of its own', web('/' + code, host='evil.example:%d' % PHONE)[0] == 403); t('an address is fine', web('/' + code, host='192.168.1.20:8767')[0] == 200)
    wrong = '%04d' % ((int(code) + 1) % 10000); t('no picture for the tab: not a wrong code', web('/favicon.ico')[0] == 404 and ask('look')['wrong'] == 0)
    for i in range(9): s, x, h = web('/' + wrong)
    t('a wrong code', s == 404 and 'isn’t the code' in x and ask('look') == dict(ok=True, open=True, seen=True, n=2, sent=None, wrong=9), (s, ask('look'))); web('/' + wrong + '/state'); time.sleep(1.2); t('ten of them close it', web('/' + code)[0] == 0 and ask('look')['open'] is False, web('/' + code)[:2])
    a = ask('open', form={}); b = ask('open', form={'tmdb': None}); t('opened twice: only the second code counts', a['ok'] and b['ok'] and web('/' + b['code'])[0] == 200 and (a['code'] == b['code'] or web('/' + a['code'])[0] == 404), (a, b)); t('a key that is built in isn’t asked for', 'name="tmdb"' not in web('/' + b['code'])[1])
    ask('say', ok=True, text='It works.'); t('it works, and the phone can still read that', json.loads(web('/%s/state' % b['code'])[1])['ok'] is True); ask('close'); time.sleep(1.2); t('closed', web('/')[0] == 0)
    try: urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:%d/setup' % PORT, b'{"do":"open"}', {'Origin': 'https://evil.example'}), timeout=5); t('no website can open it', False)
    except urllib.error.HTTPError as e: t('no website can open it', e.code == 403, e.code)
finally:
    p = subprocess.run(['pgrep', '-f', 'server.py %d --tv' % PORT], stdout=subprocess.PIPE, text=True).stdout.split()
    for x in p: os.kill(int(x), 15)
    time.sleep(0.6); shutil.rmtree(home, ignore_errors=True)
print('phone: %d passed, %d failed' % (ok, bad))
