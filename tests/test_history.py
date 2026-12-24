"""The daily copies of the watch history and the way back to one, against a helper of its own.   python3 tests/test_history.py"""
import json, os, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__)); PY = os.environ.get('PY') or sys.executable
SRC = os.path.join(HERE, '..', 'transcoder')
PORT = int(os.environ.get('PORT') or [x.bind(('127.0.0.1', 0)) or x.getsockname()[1] for x in [socket.socket()]][0]); home = tempfile.mkdtemp(prefix='hist'); conf = os.path.join(home, '.lantern-helper'); sync = os.path.join(conf, 'sync'); os.makedirs(sync)
ok = bad = 0
def t(name, cond, got=''):
    global ok, bad
    if cond: ok += 1
    else: bad += 1; print('FAIL', name, ' got:', json.dumps(got)[:300])
def ask(path, body=None, **head):
    try:
        with urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:%d%s' % (PORT, path), json.dumps(body).encode() if body is not None else None, head), timeout=10) as r: return json.load(r)
    except urllib.error.HTTPError as e: return {'status': e.code, **json.loads(e.read() or b'{}')}
DAY = 864e5; now = int(time.time() * 1000); old = now - 3 * DAY
E = lambda n, s=5: '/Infuse/The%%20Show/Season%%20%d/The.Show.S%02dE%02d.mkv' % (s, s, n)
first = {'progress': {E(3): {'pos': 1390, 'dur': 3000, 'at': old}}, 'watched': {E(1): old - 9000, E(2): old - 5000, '/Infuse/Old.Film.2001.mkv': old, '/Infuse/Gone.S01E01.mkv': old}, 'progDel': {}, 'watchDel': {},
         'shows': {'7': {'id': 't:theshow', 'title': 'The Show', 's': 5, 'e': 3, 'at': 0}, '8': {'id': 't:~8', 'title': 'Another', 's': 0, 'e': 0, 'on': 1, 'at': 5}}, 'fixes': {'m:x:1': {'n': 4, 'at': 5}}}
f = os.path.join(sync, 'home.json'); json.dump(first, open(f, 'w')); os.utime(f, (old / 1000, old / 1000))
json.dump({'/Infuse/The Show/Season 5/The.Show.S05E%02d.mkv' % n: ['x', 'tv', 7, 5, n] for n in (1, 2, 3, 4)}, open(os.path.join(conf, 'library.json'), 'w'))
os.makedirs(os.path.join(home, '.lantern-putio')); json.dump({'at': time.time(), 'complete': True, 'roots': ['/Infuse', '/LG'], 'host': 'x', 'paths': ['/Infuse/The Show/Season 5/The.Show.S05E%02d.mkv' % n for n in (1, 2, 3, 4)] + ['/Infuse/Old.Film.2001.mkv']}, open(os.path.join(home, '.lantern-putio', 'inventory.json'), 'w'))
env = dict(os.environ, HOME=home, LANTERN_TMP=os.path.join(home, 'tmp'), LANTERN_SONOS='', PYTHONDONTWRITEBYTECODE='1')
p = subprocess.Popen([PY, os.path.join(SRC, 'server.py'), str(PORT)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for i in range(60):
        try: ask('/alive'); break
        except OSError: time.sleep(.2)
    time.sleep(.5); h = ask('/history'); day = time.strftime('%Y-%m-%d', time.localtime(old / 1000))
    t('a copy of the last day is made at the start', [r['day'] for r in h.get('home', [])] == [day] and h['home'][0]['watched'] == 4 and h['home'][0]['begun'] == 1 and abs(h['home'][0]['at'] - old / 1000) < 2, h)
    t('nothing is different yet', ask('/history?day=' + day) == [], ask('/history?day=' + day))
    # what happens on the TV today: an episode is ticked by mistake, one more is seen, a show is taken off, another is added, a match corrected; one file is deleted
    a = ask('/sync?profile=home', {'progress': {E(4): {'pos': 100, 'dur': 3000, 'at': now + 5000}}, 'watched': {E(3): now + 1000}, 'progDel': {E(3): now + 1000}, 'watchDel': {E(1): now + 900, '/Infuse/Gone.S01E01.mkv': now},
            'shows': {'8': {'id': 't:~8', 'title': 'Another', 's': 0, 'e': 0, 'gone': 1, 'at': now}, '9': {'id': 't:~9', 'title': 'New one', 's': 0, 'e': 0, 'on': 1, 'at': now}, '7': dict(first['shows']['7'], on=0, at=now)}, 'fixes': {'m:x:1': {'n': 6, 'at': now}}})
    t('the TV’s changes count', E(3) in a['watched'] and E(3) not in a['progress'] and E(1) not in a['watched'], a)
    d = {g['id']: g['text'] for g in ask('/history?day=' + day)}
    t('the show and its episodes', d.get('The Show') == 'watched: S5 E1 · stopped at: S5 E3 at 23:10 · not begun: S5 E4 · under Following: followed', d)
    t('taken off, added', d.get('Another') == 'under Following: followed' and d.get('New one') == 'under Following: not on the list', d); t('the corrected match', d.get('x:1') == 'taken for another title', d)
    t('deleted files are left out, unchanged ones too', not [k for k in d if 'Gone' in k or 'Film' in k], d)
    t('a strange page may not', ask('/history/back', {'day': day, 'which': ['Another']}, Origin='http://evil.example').get('status') == 403)
    t('nor without a choice, nor to a day without a copy', ask('/history/back', {'day': day, 'which': []}).get('status') == 400 and ask('/history/back', {'day': '../../x', 'which': ['Another']}).get('status') == 400 and ask('/history?day=2001-01-01').get('status') == 400)
    r = ask('/history/back', {'day': day, 'which': ['The Show', 'Another']}); t('two titles go back', r.get('titles') == 2, r)
    b = ask('/sync?profile=home', {'progress': a['progress'], 'watched': a['watched'], 'progDel': a['progDel'], 'watchDel': a['watchDel'], 'shows': a['shows'], 'fixes': a['fixes']})      # the TV comes with what it still believes
    t('the place is back', b['progress'].get(E(3), {}).get('pos') == 1390 and E(3) not in b['watched'], b); t('and the tick', E(1) in b['watched'] and E(2) in b['watched'], b['watched']); t('what was begun since is not begun', E(4) not in b['progress'], b['progress'])
    t('followed again', b['shows']['8'].get('on') == 1 and 'gone' not in b['shows']['8'] and b['shows']['7'].get('on') == 1, b['shows']); t('the rest stays', b['shows']['9'].get('on') == 1 and b['fixes']['m:x:1']['n'] == 6, b)
    t('an open Lantern is told', ask('/alive?tv=1').get('back', 0) >= now, ask('/alive?tv=1'))
    h = ask('/history')['home']; t('what was there before is kept, too', len(h) == 2 and h[0]['day'][:10] == time.strftime('%Y-%m-%d') and len(h[0]['day']) == 15, h)
    d = {g['id']: g['text'] for g in ask('/history?day=' + h[0]['day'].replace(' ', '%20'))}; t('so that this can be undone', d.get('The Show', '').count('not watched: S5 E1') and 'Another' in d and 'New one' not in d, d)
    t('it is among the latest events', any(e['kind'] == 'history' and 'The Show' in e['text'] for e in ask('/status.json')['events']), ask('/status.json')['events'][:2])
    c = {**b, 'watched': dict(b['watched'], **{E(5): now + 99000})}; before = os.path.getmtime(f); time.sleep(1.1); ask('/sync?profile=home', b); t('an unchanged history is not written again', os.path.getmtime(f) == before)
    for i in range(40): g = os.path.join(sync, 'days', 'home', '2020-01-%02d.json' % (i + 1)) if i < 31 else os.path.join(sync, 'days', 'home', '2020-02-%02d.json' % (i - 30)); json.dump(first, open(g, 'w'))
    os.utime(f, (old / 1000 + 86400, old / 1000 + 86400)); ask('/sync?profile=home', c); time.sleep(.2); days = sorted(os.listdir(os.path.join(sync, 'days', 'home')))
    t('thirty are kept, the latest ones', len(days) == 30 and days[-1][:10] == time.strftime('%Y-%m-%d') and time.strftime('%Y-%m-%d', time.localtime(old / 1000 + 86400)) + '.json' in days, days[-4:])
finally: p.terminate(); p.wait()
print('history: %d passed, %d failed' % (ok, bad)); sys.exit(1 if bad else 0)
