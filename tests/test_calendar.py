"""The calendar of the helper on a computer.   python3 tests/test_calendar.py   Starts a helper of its own with an empty home folder."""
import datetime, json, os, re, shutil, signal, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request
S = os.path.dirname(os.path.abspath(__file__)); R = os.path.dirname(S)
def free():
    with socket.socket() as s: s.bind(('127.0.0.1', 0)); return s.getsockname()[1]
PORT = free()
ok = bad = 0
def t(what, yes, got=''):
    global ok, bad
    if yes: ok += 1
    else: bad += 1; print('FAIL', what, '  got:', str(got)[:400])
home = tempfile.mkdtemp(prefix='cal'); env = dict(os.environ, HOME=home, PYTHONDONTWRITEBYTECODE='1', PATH='/opt/homebrew/bin:/usr/bin:/bin')
for n in ('LANTERN',): env.update({n + '_TMP': home + '/tmp', n + '_SONOS': '127.0.0.1:1'})
p = subprocess.Popen([os.environ.get('PY', sys.executable), os.path.join(R, 'transcoder/server.py'), str(PORT)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
def web(path, data=None, head=None):
    r = urllib.request.Request('http://127.0.0.1:%d%s' % (PORT, path), json.dumps(data).encode() if data is not None else None, head or {})
    try: x = urllib.request.urlopen(r, timeout=8); return x.status, x.read().decode(), dict(x.headers)
    except urllib.error.HTTPError as e: return e.code, e.read().decode(), dict(e.headers)
day = lambda n: (datetime.date.today() + datetime.timedelta(days=n)).isoformat()
def events(text):
    text = text.replace('\r\n ', ''); return [dict((l.split(':', 1)[0].split(';')[0], l.split(':', 1)[1]) for l in e.split('\r\n') if ':' in l) for e in re.findall(r'BEGIN:VEVENT\r\n(.*?)END:VEVENT', text, re.S)]
try:
    for _ in range(50):
        try: urllib.request.urlopen('http://127.0.0.1:%d/' % PORT, timeout=2); break
        except OSError: time.sleep(0.2)
    s, x, h = web('/calendar.ics'); t('empty at first, but a calendar', s == 200 and x.startswith('BEGIN:VCALENDAR\r\n') and x.endswith('END:VCALENDAR\r\n') and h['Content-Type'].startswith('text/calendar') and not events(x), x)
    rows = [{'k': '1', 'title': 'Weekly, "Show"; one', 'date': day(3), 's': 2, 'e': 5, 'name': 'A\\B, c; d'}, {'k': '1', 'title': 'Weekly, "Show"; one', 'date': day(10), 's': 2, 'e': 6, 'name': ''}, {'k': 'm7', 'title': 'Ein sehr langer Filmtitel mit Umlauten äöüß ' * 4, 'date': day(20), 'what': 'In cinemas'}, {'k': 'm7', 'title': 'F', 'date': day(90), 'what': 'Digital release'}, {'k': '9', 'title': 'Yesterday', 'date': day(-1), 's': 1, 'e': 1, 'name': 'x'}]
    odd = [{'k': 'x', 'title': 'a', 'date': day(1), 's': 1, 'e': 1}, {'k': '5', 'title': 'a', 'date': '2026-13-45', 's': 1, 'e': 1}, {'k': '5', 'title': 'a', 'date': day(1)}, 7, None, {'k': '5', 'title': None, 'date': day(1), 's': 1, 'e': 1}, {'k': '5', 'title': 'a', 'date': day(1), 's': 'x', 'e': 1}]
    s, x, h = web('/calendar', {'rows': rows + odd}); t('take it, without what is odd', s == 200 and json.loads(x) == {'ok': True, 'events': 5}, x)
    s, x, h = web('/calendar.ics'); e = events(x); t('five events in order', [v['UID'] for v in e] == ['9-1-1@lantern', '1-2-5@lantern', '1-2-6@lantern', 'm7-incinemas@lantern', 'm7-digitalrelease@lantern'], [v.get('UID') for v in e])
    t('whole days', e[1]['DTSTART'] == day(3).replace('-', '') and e[1]['DTEND'] == day(4).replace('-', ''), e[1]); t('marks before commas and the like', e[1]['SUMMARY'] == 'Weekly\\, "Show"\\; one S2 E5' and e[1]['DESCRIPTION'] == 'A\\\\B\\, c\\; d', e[1]); t('no empty description', 'DESCRIPTION' not in e[2], e[2])
    t('long lines are folded, none too long, no character broken', all(len(l.encode()) <= 75 for l in x.split('\r\n')) and e[3]['SUMMARY'].endswith('äöüß  · In cinemas'), e[3])
    s, y, h = web('/calendar.ics'); t('the same again: nothing changes', y == x); web('/calendar', {'rows': rows}); t('the same sent again: nothing changes either', web('/calendar.ics')[1] == x)
    s, x, h = web('/calendar', {'rows': rows[1:3]}); e = events(web('/calendar.ics')[1]); t('no longer followed: gone; what is over stays', [v['UID'] for v in e] == ['9-1-1@lantern', '1-2-6@lantern', 'm7-incinemas@lantern'], [v['UID'] for v in e])
    web('/calendar?profile=kids', {'rows': rows[:1]}); t('each profile has its own', len(events(web('/calendar.ics?profile=kids')[1])) == 1 and len(events(web('/calendar.ics')[1])) == 3); t('no way to other files', web('/calendar.ics?profile=../x')[0] == 400 and web('/calendar?profile=a/b', {'rows': []})[0] == 400)
    j = json.loads(web('/status.json')[1])['coming']; t('on the status page', [c['profile'] for c in j] == ['home', 'kids'] and j[0]['next'][0] == {'title': rows[1]['title'], 'text': 'S2 E6', 'date': day(10)} and j[1]['next'][0]['text'] == 'S2 E5 · A\\B, c; d', j)
    t('other websites can’t read it', web('/calendar.ics', head={'Origin': 'https://evil.example'})[0] == 403 and web('/calendar', {'rows': []}, {'Origin': 'https://evil.example'})[0] == 403)
    web('/calendar', {'rows': []}); t('nothing followed', [v['UID'] for v in events(web('/calendar.ics')[1])] == ['9-1-1@lantern']); t('rubbish', web('/calendar', {'rows': 'x'})[0] == 200)
    f = os.path.join(next(os.path.join(home, d) for d in os.listdir(home) if d.endswith('-helper')), 'calendar/home.json'); j = json.load(open(f)); j['rows'][0]['date'] = day(-61); json.dump(j, open(f, 'w')); web('/calendar', {'rows': rows[:1]}); t('after two months it is gone', [v['UID'] for v in events(web('/calendar.ics')[1])] == ['1-2-5@lantern'])
finally:
    p.send_signal(signal.SIGTERM); p.wait(10); shutil.rmtree(home, ignore_errors=True)
print('calendar: %d passed, %d failed' % (ok, bad))
