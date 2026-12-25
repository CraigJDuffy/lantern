"""The helper as part of the app for Google TV: it runs inside another program and answers only to whoever knows its word.   python3 tests/test_door.py"""
import json, os, re, shutil, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request
S = os.path.dirname(os.path.abspath(__file__)); R = os.path.dirname(S)
ok = bad = 0
def t(what, yes, got=''):
    global ok, bad
    if yes: ok += 1
    else: bad += 1; print('FAIL', what, '  got:', str(got)[:300])
def free():
    with socket.socket() as s: s.bind(('127.0.0.1', 0)); return s.getsockname()[1]
PORT, WORD = free(), 'a1b2c3d4e5f60718293a4b5c6d7e8f90'
home = tempfile.mkdtemp(prefix='door'); env = {k: v for k, v in os.environ.items() if not k.startswith('LANTERN')}
env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=os.path.join(R, 'transcoder'))
p = subprocess.Popen([os.environ.get('PY', sys.executable), '-c', "import sys; sys.path.insert(0, %r); import start; start.main(%d, %r, %r, %r)" % (os.path.join(R, 'googletv/python'), PORT, home, home + '/cache', WORD)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
def web(path, data=None, head=None):
    r = urllib.request.Request('http://127.0.0.1:%d%s' % (PORT, path), json.dumps(data).encode() if data is not None else None, head or {})
    try: x = urllib.request.urlopen(r, timeout=8); return x.status, x.read().decode()
    except urllib.error.HTTPError as e: return e.code, e.read().decode()
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e: return 0, type(e).__name__
try:
    for _ in range(50):
        if web('/%s/alive' % WORD)[0] == 200: break
        time.sleep(0.2)
    s, x = web('/%s/alive' % WORD); t('it answers whoever knows the word', s == 200 and json.loads(x)['ok'], (s, x))
    for path in ('/alive', '/', '/%s' % WORD, '/%s/alive' % WORD[:-1], '/%s/alive' % ('0' * 32), '/%sx/alive' % WORD, '/status', '/%s/../alive' % WORD[:5]):
        s, x = web(path); t('and nobody else: ' + path, s == 404 and WORD not in x, (s, x))
    s, x = web('/setup', {'do': 'open', 'form': {}}); t('nor for a request that changes something', s == 404, (s, x))
    s, x = web('/%s/setup' % WORD, {'do': 'look'}); t('with the word that works', s == 200, (s, x))
    s, x = web('/%s/alive' % WORD, head={'Origin': 'https://example.org'}); t('not for a website, not even with the word', s == 403, (s, x))
    t('it runs on', p.poll() is None, p.poll())
    t('its files are where the app says', os.path.isdir(home + '/.lantern-helper'), os.listdir(home))
finally:
    p.kill(); p.wait(); shutil.rmtree(home, ignore_errors=True)
print('door: %d passed, %d failed' % (ok, bad)); sys.exit(1 if bad else 0)
