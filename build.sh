#!/bin/sh
# Builds <app id>_<version>_all.ipk without LG's tools; any Python 3 will do. The id and the version number live in appinfo.json only.
cd "$(dirname "$0")" && exec python3 - <<'PY'
import gzip, io, json, os, re, tarfile

info = json.load(open('appinfo.json', encoding='utf-8')); ID, V = info['id'], info['version']
APP, OUT = './usr/palm/applications/' + ID, '%s_%s_all.ipk' % (ID, V)

def files():                                                    # what goes into the app: (name in there, bytes)
    names = ['appinfo.json', 'index.html'] + [os.path.join(d, n) for d in ('css', 'js') for n in sorted(os.listdir(d)) if not n.startswith('.')] + sorted(n for n in os.listdir('.') if n.endswith('.png'))
    for n in names: yield n, open(n, 'rb').read()
    for n in ('server.py', 'light.py', 'hands.py', 'phone.py', 'remote.html'): yield 'helper/' + n, open('transcoder/' + n, 'rb').read()      # the TV's own helper, for rooted TVs

def pack(entries):                                              # a .tar.gz that is the same every time: no dates, no names of users
    raw = io.BytesIO(); seen = set()
    with tarfile.open(fileobj=raw, mode='w', format=tarfile.USTAR_FORMAT) as t:
        for name, data in entries:
            parts = name.split('/')
            for i in range(2, len(parts)):
                d = '/'.join(parts[:i])
                if d in seen: continue
                seen.add(d); x = tarfile.TarInfo(d); x.type, x.mode = tarfile.DIRTYPE, 0o755; t.addfile(x)
            x = tarfile.TarInfo(name); x.size, x.mode = len(data), 0o644; t.addfile(x, io.BytesIO(data))
    z = io.BytesIO()
    with gzip.GzipFile(fileobj=z, mode='wb', filename='', mtime=0, compresslevel=9) as g: g.write(raw.getvalue())
    return z.getvalue()

app = dict(files()); page = app['index.html'].decode()
app['index.html'] = re.sub(r'>Lantern [0-9.]*<', '>Lantern %s<' % V, page).encode()       # shown at the bottom of the settings page
size = sum(map(len, app.values())) // 1024 + 1
control = 'Package: %s\nVersion: %s\nSection: misc\nPriority: optional\nArchitecture: all\nInstalled-Size: %d\nMaintainer: Lantern <lantern@example.com>\nDescription: Lantern\nwebOS-Package-Format-Version: 2\nwebOS-Packager-Version: 1.12.4\n' % (ID, V, size)
data = [(APP + '/' + n, d) for n, d in app.items()] + [('./usr/palm/packages/%s/packageinfo.json' % ID, json.dumps({'app': ID, 'id': ID, 'loc_name': info['title'], 'version': V}).encode())]
ipk = b'!<arch>\n'                                              # a GNU-style ar archive of three files
for n, d in (('debian-binary', b'2.0\n'), ('control.tar.gz', pack([('./control', control.encode())])), ('data.tar.gz', pack(data))):
    ipk += (n + '/').ljust(16).encode() + b'0'.ljust(12) + b'0'.ljust(6) + b'0'.ljust(6) + b'100644'.ljust(8) + str(len(d)).ljust(10).encode() + b'`\n' + d + b'\n' * (len(d) % 2)
open(OUT, 'wb').write(ipk); print('built', OUT)
PY
