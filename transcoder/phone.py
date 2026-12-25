"""Two pages for a phone, opened by the TV's helper when the app asks for it, over plain http inside the home network, like a server at home usually is.
Filling in Lantern's settings: for ten minutes, behind a code that is shown on the TV, and never with the password or the keys that are already set.
The phone as a remote control: while Lantern is in front and has it switched on, behind a long key that is part of the page's address."""
import hmac, html, json, os, re, socket, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, OPEN, TRIES = int(os.environ.get('LANTERN_PHONE_PORT', 8767)), 600, 10
REMOTE, HERE = int(os.environ.get('LANTERN_REMOTE_PORT', 8768)), os.path.dirname(os.path.abspath(__file__))
SHOWN, SECRET = ('url', 'user', 'folders', 'profile', 'tc'), ('pass', 'tmdb', 'subdl')
NOW = {'door': None, 'remote': None}
LOCK = threading.Lock()


def my_address():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try: s.connect(('192.0.2.1', 9)); return s.getsockname()[0]      # sends nothing: only asks which way it would go
    finally: s.close()


class Web(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); self.socket.bind(self.server_address); self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = 'lantern', self.server_address[1]

    def handle_error(self, request, client_address): pass


class Door:
    def __init__(self, form):
        self.form = {k: str(form.get(k) or '')[:500] for k in SHOWN}
        self.has = {k: form.get(k) for k in SECRET}                  # True: there is one already; None: isn't asked for
        self.code = '%04d' % (int.from_bytes(os.urandom(4), 'big') % 10000)
        self.until, self.wrong, self.seen, self.n, self.sent, self.say, self.ok, self.shut = time.time() + OPEN, 0, False, 0, None, '', False, False
        self.web = Web(('0.0.0.0', PORT), Page); self.web.door, self.web.timeout = self, 0.5
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while not self.shut and time.time() < self.until: self.web.handle_request()
        self.shut = True; self.web.server_close()


def ask(do, body):
    """What the app wants: 'open' (with what is set already), 'look' (has somebody sent something?), 'say' (did it work?), 'close'."""
    with LOCK:
        d = NOW['door']
        if do == 'open':
            if d: d.shut = True; _gone(d)
            try: d = NOW['door'] = Door(body.get('form') or {}); return {'ok': True, 'ip': my_address(), 'port': PORT, 'code': d.code, 'secs': OPEN}
            except OSError as e:
                if NOW['door']: NOW['door'].shut = True
                return {'ok': False, 'error': type(e).__name__}
        if not d: return {'ok': False, 'open': False}
        if do == 'say': d.say, d.ok = str(body.get('text') or '')[:400], bool(body.get('ok')); d.until = time.time() + 20 if d.ok else max(d.until, time.time() + 300)
        if do == 'close': d.shut = True
        sent, d.sent = d.sent, None                                  # handed over once: there may be a password in it
        return {'ok': True, 'open': not d.shut, 'seen': d.seen, 'n': d.n, 'sent': sent, 'wrong': d.wrong}


def _gone(d):
    for _ in range(30):
        if d.web.socket.fileno() < 0: return
        time.sleep(0.05)


class Page(BaseHTTPRequestHandler):
    timeout, images = 20, ''

    def log_message(self, *a): pass

    def out(self, code, data, kind='text/html; charset=utf-8'):
        data = data if isinstance(data, bytes) else data.encode('utf-8'); self.send_response(code)
        for k, v in (('Content-Type', kind), ('Content-Length', str(len(data))), ('Cache-Control', 'no-store'), ('Referrer-Policy', 'no-referrer'), ('X-Content-Type-Options', 'nosniff'),
                     ('Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'" + self.images)): self.send_header(k, v)
        self.end_headers(); self.wfile.write(data)

    def door(self):
        """The door if the right code was given; otherwise it has answered already."""
        d, m = self.server.door, re.match(r'^/(\d{4})(/state)?$', self.path)
        if not re.match(r'^[\d.]+(:\d+)?$', self.headers.get('Host') or ''): self.out(403, WHERE % ''); return None      # a website that points its own name at this address
        if m and m[1] == d.code and not d.shut: d.seen = True; return d
        if m:
            with LOCK: d.wrong += 1; d.shut = d.shut or d.wrong >= TRIES
        self.out(404 if m or self.path != '/' else 200, WHERE % ('That isn’t the code on the TV.' if m else ''))

    def do_GET(self):
        d = self.door()
        if not d: return
        if self.path.endswith('/state'): return self.out(200, json.dumps({'n': d.n, 'say': d.say, 'ok': d.ok}), 'application/json')
        had = lambda k: 'unchanged' if d.has[k] else ''
        f = lambda k, label, hint='', kind='text', ph='': '<label>%s%s<input name="%s" type="%s" value="%s" placeholder="%s" autocapitalize="none" autocorrect="off" autocomplete="off" spellcheck="false"></label>' % (
            label, ' <i>%s</i>' % hint if hint else '', k, kind, html.escape(d.form.get(k, ''), True), html.escape(ph, True))
        self.out(200, FORM % (f('url', 'WebDAV address', '', 'url', 'https://…'), f('user', 'Username'), f('pass', 'Password', '', 'password', had('pass')), f('folders', 'Library folders', 'optional, separated by commas', ph='Movies, TV'),
            (f('tmdb', 'TMDB API key', 'free at themoviedb.org, for posters and descriptions', ph=had('tmdb')) if d.has['tmdb'] is not None else '') + f('subdl', 'SubDL API key', 'free at subdl.com, for finding subtitles', ph=had('subdl')) +
            f('tc', 'Helper address', 'only with Lantern’s helper on a Mac or PC', 'url', 'http://192.168.1.20:8765') + f('profile', 'Sync profile', 'for a history shared by several TVs', ph='home')))

    def do_POST(self):
        d = self.door()
        if not d: return
        try: form = json.loads(self.rfile.read(min(int(self.headers.get('Content-Length') or 0), 20000))); form = {k: str(form.get(k) or '')[:500] for k in SHOWN + SECRET}
        except (ValueError, AttributeError): return self.out(400, '{}', 'application/json')
        with LOCK: d.n += 1; d.sent, d.say, d.ok = form, '', False
        d.form = {k: form[k] for k in SHOWN}
        self.out(200, json.dumps({'n': d.n}), 'application/json')


# ---------------------------------------------------------------- the phone as a remote control
# Phone -> this helper -> the app, and back. The app waits here for something to do; the phone waits here for something to change. All that the phone gets to see is what the
# app sends: names, pictures, places in the film; never the address of a file, never a login. The one exception: a text field that is chosen on the TV can be typed
# here, and the phone sees what is in it, unless it is a password or a key; then it only hears that there is one.
WISHES = ('lib', 'title', 'play', 'show', 'pause', 'resume', 'to', 'by', 'next', 'skip', 'sub', 'audio', 'stop', 'key', 'text')


class Remote:
    def __init__(self, key):
        self.key, self.shut, self.cond = key, False, threading.Condition()
        self.state, self.rev, self.at = {}, 1, time.time()
        self.todo, self.answers, self.n, self.waits = [], {}, 0, 0
        self.app, self.phone = time.time(), 0                        # when either of them was last here
        self.web = Web(('0.0.0.0', REMOTE), Control); self.web.remote, self.web.timeout = self, 0.5
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while not self.shut and time.time() - self.app < 60: self.web.handle_request()      # the app waits for 20 s at a time: it is gone if it hasn't been here for a minute
        self.shut = True; self.web.server_close()
        with self.cond: self.cond.notify_all()


def remote(do, body):
    """What the app wants: 'on' (with the key), 'wait' (for something to do), 'state' (what there is to see now), 'answer' (to what the phone asked), 'off'."""
    with LOCK:
        r = NOW['remote']
        if do == 'on':
            key = str(body.get('key') or '')
            if not re.match(r'^[A-Za-z0-9]{20,40}$', key): return {'ok': False, 'error': 'key'}
            if not r or r.shut or r.key != key:
                if r: r.shut = True; _gone(r)
                try: r = NOW['remote'] = Remote(key)
                except OSError as e: NOW['remote'] = None; return {'ok': False, 'error': type(e).__name__}
            r.app = time.time(); return {'ok': True, 'ip': my_address(), 'port': REMOTE}
    if not r or r.shut: return {'ok': False}
    with r.cond:
        r.app = time.time()
        if do == 'off': r.shut = True
        if do == 'state' and isinstance(body.get('state'), dict): r.state, r.at, r.rev = body['state'], time.time(), r.rev + 1
        if do == 'answer' and body.get('n') in r.answers: r.answers[body['n']] = body.get('data') or {}
        r.waits += do == 'wait'; mine, todo = r.waits, []; r.cond.notify_all()
        if do == 'wait':
            r.cond.wait_for(lambda: r.todo or r.shut or r.waits != mine, 20); r.app = time.time()
            if r.waits == mine: todo, r.todo = r.todo, []              # otherwise the app has begun anew, and this is an old one
        return {'ok': not r.shut, 'todo': todo, 'phones': time.time() - r.phone < 45}


class Control(Page):
    images = "; img-src 'self' https://image.tmdb.org"

    def remote(self):
        """The remote if the key is right; otherwise it has answered already."""
        r, m = self.server.remote, re.match(r'^/r/([A-Za-z0-9]{20,40})(/state|/do|/?)(?:\?n=(\d{1,9}))?$', self.path)
        if not re.match(r'^[\d.]+(:\d+)?$', self.headers.get('Host') or ''): self.out(403, ''); return None, '', 0      # a website that points its own name at this address
        if not m or not hmac.compare_digest(m[1], r.key): self.out(404, CLOSED); return None, '', 0
        if r.shut: self.out(503, CLOSED); return None, '', 0
        return r, m[2], int(m[3] or 0)

    def do_GET(self):
        if self.path == '/icon.png':
            for d in ('..', '.'):                                    # next to this folder, or, in the app for Google TV, in it
                try:
                    with open(os.path.join(HERE, d, 'lantern-icon-large.png'), 'rb') as f: return self.out(200, f.read(), 'image/png')
                except OSError: pass
            return self.out(404, '')
        r, what, n = self.remote()
        if not r: return
        if what in ('', '/'):
            with open(os.path.join(HERE, 'remote.html'), 'rb') as f: return self.out(200, f.read())
        if what != '/state': return self.out(404, '')
        with r.cond:
            if time.time() - r.phone > 45: r.todo.append({'do': 'hello'}); r.cond.notify_all()      # the app only says what it is doing while somebody is looking
            r.phone = time.time(); r.cond.wait_for(lambda: r.shut or (r.rev != n and r.state), 20); r.phone = time.time()
            if r.shut or not r.state: return self.out(503, '{}', 'application/json')
            now = dict(r.state, n=r.rev, age=round(time.time() - r.at, 1))
        self.out(200, json.dumps(now), 'application/json')

    def do_POST(self):
        r, what, _ = self.remote()
        if not r: return
        try: w = json.loads(self.rfile.read(min(int(self.headers.get('Content-Length') or 0), 4000)))
        except ValueError: w = None
        if what != '/do' or not isinstance(w, dict) or w.get('do') not in WISHES: return self.out(400, '{}', 'application/json')
        asks = w['do'] in ('lib', 'title'); answer = {}
        with r.cond:
            r.phone = time.time(); r.n += 1; n = r.n
            if len(r.todo) > 30: return self.out(503, '{}', 'application/json')
            r.todo.append({**{k: v for k, v in w.items() if k in ('do', 'k', 'id', 's', 'i', 't', 'd', 'fresh', 'f', 'v', 'done') and (isinstance(v, (bool, int, float)) or isinstance(v, str) and len(v) <= (500 if k == 'v' else 299))}, 'n': n})
            if asks: r.answers[n] = None
            r.cond.notify_all()
            if asks: r.cond.wait_for(lambda: r.shut or r.answers[n] is not None, 10); answer = r.answers.pop(n)
        self.out(200 if answer is not None else 503, json.dumps(answer or {}), 'application/json')


HEAD = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>Lantern</title>
<style>:root{color-scheme:dark}*{box-sizing:border-box}body{margin:0;padding:1.6rem 1.2rem 4rem;font:17px/1.45 -apple-system,system-ui,sans-serif;color:#f7f4ec;background:#060e11 radial-gradient(90%% 22rem at 70%% 0,#0d3a42,#060e11) no-repeat}
main{max-width:32rem;margin:auto}h1{margin:0 0 .3rem;font-size:1.7rem}p{margin:.2rem 0 1.2rem;color:#95a7a9}label{display:block;margin:0 0 1rem;font-weight:600}i{font-style:normal;font-weight:400;font-size:.85rem;color:#95a7a9}
input{display:block;width:100%%;margin-top:.35rem;padding:.75rem .8rem;font:inherit;font-weight:400;color:inherit;background:#16292f;border:1px solid #29434b;border-radius:.6rem}input:focus{outline:2px solid #ffb938;border-color:transparent}
button{width:100%%;padding:.9rem;font:inherit;font-weight:700;color:#1c1200;background:#ffb938;border:0;border-radius:.6rem}summary{margin:0 0 1rem;color:#ffd36b}#say{min-height:3rem;margin:1rem 0 0;color:#ffd36b;white-space:pre-line}#say.good{color:#7ed9a0}#say.bad{color:#ff9d8a}</style><main>'''
CLOSED = HEAD + '''<h1>Lantern</h1><p>This page no longer belongs to the TV. Point the camera at a new code: in Lantern’s settings, “Phone remote…”.</p></main></html>''' % ()
WHERE = HEAD + '''<h1>Lantern</h1><p id="say" class="bad">%s</p><p>Type the four digits that the TV shows.</p>
<form onsubmit="location='/'+this.c.value.trim();return false"><input name="c" inputmode="numeric" maxlength="4" autocomplete="off" autofocus><br><button>Continue</button></form></main></html>'''
FORM = HEAD + '''<h1>Set up Lantern</h1><p>What you send goes straight to the TV in your home, nowhere else.</p>
<form>%s%s%s%s<details><summary>More</summary>%s</details><button>Send to the TV</button><p id="say" role="status"></p></form></main>
<script>
const f = document.forms[0], out = document.getElementById('say'), page = location.pathname; let n = 0;
function say(t, c) { out.textContent = t; out.className = c || ''; if (t) out.scrollIntoView({ block: 'nearest' }); }
async function look(mine, bad) {
  if (mine !== n) return;
  try { const s = await (await fetch(page + '/state')).json(); if (mine !== n) return; if (s.n === n && s.say) { say(s.say, s.ok ? 'good' : 'bad'); f.lastElementChild.previousElementSibling.disabled = false; return; } bad = 0; }
  catch (e) { if (++bad > 4) { say('The TV doesn’t answer any more. Is the page with the code still open there?', 'bad'); f.lastElementChild.previousElementSibling.disabled = false; return; } }
  setTimeout(look, 1000, mine, bad);
}
f.onsubmit = async function (e) {
  e.preventDefault(); if (!f.url.value.trim()) { say('The address is missing.', 'bad'); f.url.focus(); return; }
  if (document.activeElement) document.activeElement.blur(); say('Sending…');
  try { const r = await fetch(page, { method: 'POST', body: JSON.stringify(Object.fromEntries(new FormData(f))) }); if (!r.ok) throw 0; n = (await r.json()).n; f.pass.value = ''; f.pass.placeholder = 'unchanged'; f.lastElementChild.previousElementSibling.disabled = true; say('The TV has it and is trying it…'); look(n, 0); }
  catch (e) { say('The TV doesn’t answer. Is the page with the code still open there?', 'bad'); }
};
</script></html>'''
