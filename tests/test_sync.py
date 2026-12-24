"""The history that several TVs share.   python3 tests/test_sync.py   Starts a helper of its own on a free port, with an empty home folder."""
import atexit, json, os, shutil, socket, subprocess, sys, tempfile, time, urllib.request
with socket.socket() as s: s.bind(('127.0.0.1', 0)); PORT = s.getsockname()[1]
HOME = tempfile.mkdtemp(); server = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'transcoder', 'server.py')
helper = subprocess.Popen([sys.executable, server, str(PORT)], env=dict(os.environ, HOME=HOME), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
atexit.register(shutil.rmtree, HOME, True); atexit.register(helper.wait); atexit.register(helper.terminate)
for _ in range(100):
    try: urllib.request.urlopen('http://127.0.0.1:%d/alive' % PORT, timeout=2).close(); break
    except OSError: time.sleep(.1)
B = 'http://127.0.0.1:%d/sync?profile=test' % PORT; ok = bad = 0
def go(d=None):
    with urllib.request.urlopen(urllib.request.Request(B, json.dumps(d).encode() if d is not None else None), timeout=10) as r: return json.load(r)
def t(n, c, got=''):
    global ok, bad
    if c: ok += 1
    else: bad += 1; print('FAIL', n, got)
E0 = {'progress': {}, 'watched': {}, 'progDel': {}, 'watchDel': {}}
r = go(dict(E0, fixes={'m:a:1': {'n': 5, 'at': 100}, 'm:b:2': {'n': 0, 'at': 100}, 'x': {'n': 'no', 'at': 1}, 'y': 7, 'z': {'n': True, 'at': 5}, 'w': {'n': 1e300, 'at': 2}}, shows={'7': {'id': 't:~7', 'title': 'Seven', 's': 0, 'e': 0, 'on': 1, 'at': 50, 'from': [2, 3]}, '8': {'id': 't:8', 'title': 'Eight', 'at': 50, 'from': ['a', 1]}, '9': {'id': 't:9', 'title': 'Nine', 'at': 1, 'from': [1]}}))
t('only sensible corrections', r['fixes'] == {'m:a:1': {'n': 5, 'at': 100}, 'm:b:2': {'n': 0, 'at': 100}}, r['fixes'])
t('from is kept', r['shows']['7'].get('from') == [2, 3] and 'from' not in r['shows']['8'] and 'from' not in r['shows']['9'], r['shows'])
r = go(dict(E0, fixes={'m:a:1': {'n': 6, 'at': 90}, 'm:b:2': {'n': -1, 'at': 110}}, shows={'7': {'id': 't:~7', 'title': 'Seven', 'gone': 1, 'at': 60}}))
t('the later choice counts', r['fixes'] == {'m:a:1': {'n': 5, 'at': 100}, 'm:b:2': {'n': -1, 'at': 110}}, r['fixes']); t('taken off by the other TV', r['shows']['7'].get('gone') == 1 and 'on' not in r['shows']['7'], r['shows']['7'])
r = go(dict(E0, shows={'20': {'id': 't:x', 'title': 'X', 's': 1, 'e': 3, 'at': 10}, '21': {'id': 't:~21', 'title': 'Y', 's': 0, 'e': 0, 'on': 1, 'at': 10, 'from': [4, 1]}}))
r = go(dict(E0, shows={'20': {'id': 't:~20', 'title': 'X', 's': 0, 'e': 0, 'gone': 1, 'at': 20}, '21': {'id': 't:y', 'title': 'Y', 's': 4, 'e': 2, 'on': 1, 'at': 10, 'from': [4, 1]}}))
t('a wrong match leaves no episodes behind', [r['shows']['20'][k] for k in ('id', 's', 'e', 'gone')] == ['t:~20', 0, 0, 1], r['shows']['20']); t('files of a show added by hand count', [r['shows']['21'][k] for k in ('s', 'e')] == [4, 2], r['shows']['21'])
r = go(dict(E0, shows={'20': {'id': 't:x', 'title': 'X', 's': 1, 'e': 3, 'at': 10}})); t('nor through another TV', r['shows']['20']['s'] == 0 and r['shows']['20'].get('gone') == 1, r['shows']['20'])
r = go(dict(E0)); t('an older app without them loses nothing', len(r['fixes']) == 2 and len(r['shows']) == 5, r)
r = go(dict(E0, fixes=[1, 2], shows='x')); t('nonsense does no harm', len(r['fixes']) == 2 and len(r['shows']) == 5, r)
r = go(dict(E0, shows={'m55': {'id': 'm:~55', 'title': 'A Film', 'year': 2027, 's': 0, 'e': 0, 'on': 1, 'at': 30}, 'm': {'id': 'm:~1', 'title': 'No number', 'at': 1}, 'x9': {'id': 'x:9', 'title': 'Other letter', 'at': 1}, 'm-3': {'id': 'm:~3', 'title': 'Minus', 'at': 1}}))
t('films are followed under a number of their own', r['shows'].get('m55', {}).get('on') == 1 and r['shows']['m55']['id'] == 'm:~55' and not [k for k in ('m', 'x9', 'm-3') if k in r['shows']], sorted(r['shows']))
r = go(dict(E0, shows={'55': {'id': 't:~55', 'title': 'A show with the same number', 's': 1, 'e': 2, 'at': 31}, 'm55': {'id': 'm:~55', 'title': 'A Film', 'gone': 1, 'at': 40}}))
t('a show and a film with the same number are two things', r['shows']['m55'].get('gone') == 1 and 'on' not in r['shows']['m55'] and r['shows']['55']['title'].startswith('A show') and 'gone' not in r['shows']['55'], [r['shows'].get('55'), r['shows'].get('m55')])
print('sync: %d passed, %d failed' % (ok, bad)); sys.exit(1 if bad else 0)
