"""Details and subtitles of MKV and MP4 files without FFmpeg, by fetching only the few places of the file that matter.

The helper on the TV itself uses this, because there is no FFmpeg there. probe() answers like ffprobe, as far as server.py needs it.
SubJob stands in for an FFmpeg process that writes one subtitle track into a file.
"""
import base64, http.client, os, re, ssl, struct, threading, time, zlib
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import unquote, urlparse


class Broken(Exception):
    """This isn't a file we can read."""


class NoLink(Broken):
    """The server refuses, or the connection to it keeps breaking off."""


class Remote:
    """A file on a web server, read piece by piece. The connection stays open, because a new one takes put.io a quarter of a second."""
    def __init__(self, url, piece=1 << 18, wait=20, tries=4):
        u = urlparse(url); self.wait, self.tries = wait, tries
        self.https, self.host, self.port = u.scheme == 'https', u.hostname, u.port
        self.path = (u.path or '/') + ('?' + u.query if u.query else '')
        self.head = {'Authorization': 'Basic ' + base64.b64encode(('%s:%s' % (unquote(u.username), unquote(u.password or ''))).encode()).decode()} if u.username else {}
        self.piece, self.size, self.conn, self.kept, self.asked, self.got = piece, 0, None, [], 0, 0

    def _connect(self):
        if self.https: return http.client.HTTPSConnection(self.host, self.port or 443, timeout=self.wait, context=ssl.create_default_context())
        return http.client.HTTPConnection(self.host, self.port or 80, timeout=self.wait)

    def open(self, at, n=0):
        """-> the answer from this place on, n bytes long or up to the end"""
        for k in range(self.tries):
            try:
                if not self.conn: self.conn = self._connect()
                self.asked += 1
                self.conn.request('GET', self.path, headers=dict(self.head, Range='bytes=%d-%s' % (at, at + n - 1 if n else '')))
                r = self.conn.getresponse()
            except (OSError, http.client.HTTPException):
                self.close()
                if k == self.tries - 1: raise NoLink('no connection')
                time.sleep(0.2 * k * k); continue
            if r.status == 206 or (r.status == 200 and not at):
                m = re.search(r'/(\d+)$', r.getheader('Content-Range') or '')
                self.size = int(m[1]) if m else int(r.getheader('Content-Length') or 0) or self.size
                return r
            self.close()
            if r.status == 416: raise EOFError
            if r.status < 500 or k == self.tries - 1: raise NoLink('HTTP %d' % r.status)
            time.sleep(0.5 * k + 0.2)

    def fetch(self, at, n):
        for k in range(3):
            r = self.open(at, n)
            try:
                d = r.read(n)
                if len(d) < n and at + len(d) < self.size: raise OSError('broken off')        # http.client doesn't mind
                if r.status == 200 or not r.isclosed(): self.close()       # there is more in the pipe than was wanted
                self.got += len(d)
                return d
            except (OSError, http.client.HTTPException):
                self.close()
        raise NoLink('the connection keeps breaking off')

    def read(self, at, n):
        """n bytes from this place on, fewer at the end of the file. Whatever comes with it is remembered for the next question."""
        for a, d in self.kept:
            if a <= at and at + n <= a + len(d): return d[at - a:at - a + n]
        if self.size and at >= self.size: return b''
        d = self.fetch(at, max(n, self.piece))
        self.kept = [(at, d)] + self.kept[:7]
        return d[:n]

    def close(self):
        if self.conn: self.conn.close()
        self.conn = None


class Ahead:
    """The film that is playing, read ahead into this TV's memory: a break in the connection then goes unnoticed for a while. The TV itself keeps only a few seconds.
    One thread goes ahead of the place the film is at. What the player looks up in between (the index at the end of the file) is fetched on the side."""
    PIECE, BEHIND, TAIL, STEP = 1 << 19, 20, 16, 1 << 16

    def __init__(self, link, most, patience=90, short=15):
        """link(fresh) -> the address the file really comes from; most: how many pieces may be kept; for how many seconds without a connection it keeps trying:
        patience, only short once there is nothing left to show, and a few if it never had one"""
        self.link, self.most, self.patience, self.short = link, most, patience, short
        self.part, self.thirst = (-1, b''), 0               # the piece that is on its way, as far as it has come; since when the film has been waiting for one
        self.have, self.aside, self.cond, self.side = {}, [], threading.Condition(), threading.Lock()
        self.at = self.next = self.size = self.run = 0      # the piece the film is at, the one to be fetched next; run: how many it has taken in a row
        self.stop, self.error, self.main, self.old, self.taken, self.open, self.left, self.far = False, None, None, None, 0.0, 0, time.time(), None      # main: who reads the film; old: who did before the last jump
        threading.Thread(target=self._go, daemon=True).start()

    def _full(self): return (self.size and self.next * self.PIECE >= self.size) or self.next - self.at >= min(self.most - self.BEHIND, 4 + 4 * self.run)      # not far ahead of somebody who only has a look

    def _go(self):
        f = r = None; n = -1; bad, fresh, d = 0, False, bytearray()       # bad: since when nothing has been coming
        while not self.stop:
            with self.cond:
                if self._full(): bad = 0; self.cond.wait(5); continue
                want = self.next
            try:
                if n != want: r, n, d = None, want, bytearray()
                if r is None:
                    if f: f.close()
                    f = Remote(self.link(fresh), wait=6, tries=1); r = f.open(want * self.PIECE + len(d)); fresh = False
                    with self.cond: self.size = f.size; self.cond.notify_all()
                if not f.size: raise OSError('no size')
                full = min(self.PIECE, f.size - want * self.PIECE)
                while len(d) < full and self.next == want and not self.stop:
                    b = r.read(min(self.STEP, full - len(d)))
                    if not b: raise OSError('broken off')
                    bad = 0
                    with self.cond:                          # a slow line: what is here can be shown already
                        d += b; self.part = (want, d)
                        if self.thirst: self.cond.notify_all()
                if len(d) < full: continue                   # somebody has jumped
            except Exception as e:                           # no connection, no answer, or the link has run out
                old, r, bad = fresh, None, bad or time.time(); fresh = str(e).startswith('HTTP')
                if self.size and want * self.PIECE >= self.size: continue
                now = time.time(); dry = self.thirst and now - max(self.thirst, bad) > (self.short if self.size and not (old and fresh) else min(4, self.short))      # refused although the link is new: no use waiting
                if dry or now - bad > self.patience or getattr(e, 'code', '') in ('gone', 'login'):
                    with self.cond: self.error = e; self.cond.notify_all()
                    return
                if not fresh or old: time.sleep(1)           # a link that has run out: ask for a new one at once
                continue
            n = want + 1
            with self.cond:
                self.have[want] = bytes(d); d = bytearray(); self.part = (-1, b'')
                if self.next == want:                        # else somebody has jumped in the meantime
                    while self.next in self.have: self.next += 1
                for k in [k for k in self.have if not self.at - self.BEHIND <= k < self.at + self.most]: del self.have[k]
                self.cond.notify_all()
        if f: f.close()

    def _wait(self, there, secs=1e9):
        """Until it is there, or never will be."""
        end = time.time() + secs
        while not (there() or self.stop or self.error) and time.time() < end: self.thirst = self.thirst or time.time(); self.cond.wait(1)
        self.thirst = 0

    def length(self, secs=30):
        with self.cond: self._wait(lambda: self.size, secs)
        return self.size

    def read(self, at, who, run):
        """-> what is there from this place on (never more than the rest of a piece), or None if nothing is coming. who asks, and how many pieces has it had in a row before this one?"""
        i, off = divmod(at, self.PIECE)
        def here(): return memoryview(self.have[i])[off:] if i in self.have else bytes(self.part[1][off:]) if self.part[0] == i and len(self.part[1]) > off else None
        def gone(): return bool(getattr(who, 'gone', None)) and who.gone()
        with self.cond:
            end = time.time() + 3
            while self.old is who and self.main not in (who, None) and here() is None and time.time() < end and not (self.stop or self.error):      # the film has jumped, this is the connection from before:
                if gone(): return None                                                                                                             # the TV is about to hang up. It must not pull the buffer back
                self.cond.wait(.2)
            mine = run == 0 or self.main in (who, None) or time.time() - self.taken > 10
            if not mine and here() is not None: return here()
            near = self.at - self.BEHIND <= i <= self.next + 2; index = at > self.size - min(self.TAIL * self.PIECE, self.size // 20) and run < self.TAIL
            if mine and (near or not index):      # the newest one is where the film goes on; an older one that is still there gets its pieces on the side
                if i not in self.have and not self.next <= i <= self.next + 2: self.next = i
                if not near: self.run = 1
                elif i != self.at or not self.run: self.run += 1
                if self.main is not who: self.old, self.main = self.main, who
                self.at, self.taken = i, time.time(); self.cond.notify_all()
                if here() is None: self._wait(lambda: here() is not None)
                self.taken = time.time()
                return here()
        with self.side:
            for k, d in self.aside:
                if k == i: return memoryview(d)[off:]
            begin, fresh = time.time(), False
            while not self.stop:
                try:
                    self.far = self.far or Remote(self.link(fresh), wait=6, tries=1); d = self.far.fetch(i * self.PIECE, self.PIECE)
                    self.aside = [(i, d)] + self.aside[:5]
                    return memoryview(d)[off:]
                except Exception as e:
                    old, self.far = fresh, None; fresh = str(e).startswith('HTTP')
                    if time.time() - begin > (min(4, self.short) if old and fresh else self.short): return None
                    if not fresh or old: time.sleep(1)

    def leave(self, who):
        """This one has hung up. If it only had a look, whoever was there before goes on."""
        with self.cond:
            if self.main is who: self.main = None
            if self.old is who: self.old = None
            self.cond.notify_all()

    def held(self):
        """how much of what is to come is here already, in bytes"""
        with self.cond: return max(0, min(self.next * self.PIECE, self.size) - self.at * self.PIECE) if self.at in self.have else 0

    def close(self):
        self.stop = True
        with self.cond: self.have.clear(); self.cond.notify_all()
        if self.far: self.far.close()


def u(b): return int.from_bytes(b, 'big')


class Bits:
    def __init__(self, b): self.v, self.left = u(b), len(b) * 8

    def u(self, n):
        self.left -= n
        if self.left < 0: raise EOFError
        return self.v >> self.left & (1 << n) - 1

    def ue(self):
        n = 0
        while not self.u(1): n += 1
        return (1 << n) - 1 + self.u(n)

    def se(self): k = self.ue(); return (k + 1) // 2 if k & 1 else -(k // 2)


# ---------------------------------------------------------------- what the codecs say about themselves
TRANSFER = {1: 'bt709', 4: 'bt470m', 5: 'bt470bg', 6: 'smpte170m', 7: 'smpte240m', 8: 'linear', 13: 'iec61966-2-1', 14: 'bt2020-10', 15: 'bt2020-12', 16: 'smpte2084', 18: 'arib-std-b67'}
PRIMARIES = {1: 'bt709', 4: 'bt470m', 5: 'bt470bg', 6: 'smpte170m', 7: 'smpte240m', 9: 'bt2020', 11: 'smpte431', 12: 'smpte432'}
MATRIX = {0: 'gbr', 1: 'bt709', 4: 'fcc', 5: 'bt470bg', 6: 'smpte170m', 7: 'smpte240m', 9: 'bt2020nc', 10: 'bt2020c', 14: 'ictcp'}
HEVC = {1: 'Main', 2: 'Main 10', 3: 'Main Still Picture', 4: 'Rext'}
AVC = {66: 'Baseline', 77: 'Main', 88: 'Extended', 100: 'High', 110: 'High 10', 122: 'High 4:2:2', 244: 'High 4:4:4 Predictive'}


def plain(nal):
    """A NAL unit without the bytes that only keep it from looking like a start code."""
    return nal.replace(b'\0\0\3', b'\0\0')


def hevc_colours(sps):
    """(primaries, transfer, matrix) from a sequence parameter set, or None. They come near the very end of it."""
    b = Bits(plain(sps)); b.u(16); b.u(4); layers = b.u(3); b.u(1); b.u(96)
    there = [(b.u(1), b.u(1)) for _ in range(layers)]
    if layers: b.u(2 * (8 - layers))
    for profile, level in there: b.u(88 * profile + 8 * level)
    b.ue()
    if b.ue() == 3: b.u(1)
    b.ue(); b.ue()
    if b.u(1): b.ue(), b.ue(), b.ue(), b.ue()
    b.ue(); b.ue(); poc = b.ue() + 4
    for _ in range(layers + 1 if b.u(1) else 1): b.ue(), b.ue(), b.ue()
    for _ in range(6): b.ue()
    if b.u(1) and b.u(1):                                                  # scaling lists
        for size in range(4):
            for _ in range(0, 6, 3 if size == 3 else 1):
                if not b.u(1): b.ue(); continue
                if size > 1: b.se()
                for _ in range(min(64, 1 << (4 + 2 * size))): b.se()
    b.u(2)
    if b.u(1): b.u(8); b.ue(); b.ue(); b.u(1)
    sets = []
    for i in range(b.ue()):                                                # which pictures refer to which
        if i and b.u(1):
            sign = b.u(1); step = (b.ue() + 1) * (-1 if sign else 1); new = []
            for d in sets[-1] + [0]:
                if b.u(1) or b.u(1): new.append(d + step)
            new = [d for d in new if d]
            sets.append(sorted((d for d in new if d < 0), reverse=True) + sorted(d for d in new if d > 0)); continue
        less, more, at, new = b.ue(), b.ue(), 0, []
        for _ in range(less): at -= b.ue() + 1; b.u(1); new.append(at)
        at = 0
        for _ in range(more): at += b.ue() + 1; b.u(1); new.append(at)
        sets.append(new)
    if b.u(1):
        for _ in range(b.ue()): b.u(poc); b.u(1)
    b.u(2)
    if not b.u(1): return None
    if b.u(1) and b.u(8) == 255: b.u(32)
    if b.u(1): b.u(1)
    if not b.u(1): return None
    b.u(4)
    return (b.u(8), b.u(8), b.u(8)) if b.u(1) else None


def video_facts(codec, private):
    """Profile, level, depth and colours from the decoder's configuration record."""
    s = {}
    try:
        if codec == 'hevc':
            s = {'profile': HEVC.get(private[1] & 31, ''), 'level': private[12], 'bits': (private[17] & 7) + 8, 'chroma': private[16] & 3}
            p = 23
            for _ in range(private[22]):
                kind, n = private[p] & 63, u(private[p + 1:p + 3]); p += 3
                for _ in range(n):
                    size = u(private[p:p + 2]); p += 2
                    if kind == 33 and 'colours' not in s: s['colours'] = hevc_colours(private[p:p + size])
                    p += size
        elif codec == 'h264':
            s = {'profile': AVC.get(private[1], ''), 'level': private[3], 'bits': 8, 'chroma': 1}
            if private[1] == 66 and private[2] & 0x40: s['profile'] = 'Constrained Baseline'
            p = 6
            for k in range(2):
                for _ in range(private[5] & 31 if not k else private[p - 1]): p += 2 + u(private[p:p + 2])
                p += not k
            if private[1] in (100, 110, 122, 244) and len(private) >= p + 3: s['chroma'], s['bits'] = private[p] & 3, (private[p + 1] & 7) + 8
        elif codec == 'av1':
            s = {'profile': {0: 'Main', 1: 'High', 2: 'Professional'}.get(private[1] >> 5, ''), 'level': private[1] & 31, 'bits': (12 if private[2] & 0x20 else 10) if private[2] & 0x40 else 8, 'chroma': 1}
    except (IndexError, EOFError): pass
    return s


def pix_fmt(s): return 'yuv4%sp%s' % ({2: '22', 3: '44'}.get(s.get('chroma'), '20'), '%dle' % s['bits'] if s.get('bits', 8) > 8 else '')


def dolby_vision(d):
    """The record that goes with a Dolby Vision track."""
    if len(d) < 5: return []
    v = u(d[2:5])
    return [{'side_data_type': 'DOVI configuration record', 'dv_profile': v >> 17, 'dv_level': v >> 11 & 63, 'rpu_present_flag': v >> 10 & 1,
             'el_present_flag': v >> 9 & 1, 'bl_present_flag': v >> 8 & 1, 'dv_bl_signal_compatibility_id': v >> 4 & 15}]


def hdr10plus(frame, size=4):
    """Does this HEVC picture come with HDR10+ data? That is a message in front of the picture itself."""
    p = 0
    while p + size + 2 < len(frame):
        n = u(frame[p:p + size]); kind = frame[p + size] >> 1 & 63
        if kind < 32: return False                                         # the picture
        if kind == 39 and b'\xb5\0\x3c\0\1\4' in plain(frame[p + size:p + size + n]): return True
        p += size + n
    return False


AC3_RATES = (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384, 448, 512, 576, 640)
ACMOD = (2, 1, 2, 3, 3, 4, 4, 5)


def eac3_atmos(d):
    """Does this frame of Dolby Digital Plus carry Atmos? Only its last optional field tells, so all the others have to be read first."""
    b = Bits(d[2:]); kind = b.u(2); b.u(14); rate = b.u(2); blocks = b.u(2) if rate != 3 else (b.u(2), 3)[1]
    mode, lfe = b.u(3), b.u(1); b.u(5); b.u(5)
    if b.u(1): b.u(8)
    if not mode:
        b.u(5)
        if b.u(1): b.u(8)
    if kind == 1 and b.u(1): b.u(16)
    if b.u(1):                                                             # how to mix it
        if mode > 2: b.u(2)
        if mode & 1 and mode > 2: b.u(6)
        if mode & 4: b.u(6)
        if lfe and b.u(1): b.u(5)
        if not kind:
            for _ in range(1 if mode else 2):
                if b.u(1): b.u(6)
            if b.u(1): b.u(6)
            how = b.u(2)
            if how == 1: b.u(5)
            elif how == 2: b.u(12)
            elif how == 3: b.u(8 * (b.u(5) + 2))
            for _ in range(0 if mode > 1 else 1 if mode else 2):
                if b.u(1): b.u(14)
            if b.u(1):
                if not blocks: b.u(5)
                else:
                    for _ in range((1, 2, 3, 6)[blocks]):
                        if b.u(1): b.u(5)
    if b.u(1):                                                             # about the programme
        b.u(5)
        if mode == 2: b.u(4)
        if mode >= 6: b.u(2)
        for _ in range(1 if mode else 2):
            if b.u(1): b.u(8)
        if rate < 3: b.u(1)
    if not kind and blocks != 3: b.u(1)
    if kind == 2 and (blocks == 3 or b.u(1)): b.u(6)
    return bool(b.u(1) and b.u(6) >= 0 and b.u(8) & 1)


def sound_facts(codec, d):
    """What only the sound itself tells, from its first frame: bit rate, Atmos, the kind of DTS."""
    s = {}
    try:
        if codec in ('eac3', 'ac3') and d[:2] == b'\x0b\x77':
            if d[5] >> 3 > 10:
                size, rate, atmos, p = 0, 0, False, 0
                while d[p:p + 2] == b'\x0b\x77' and (not p or d[p + 2] >> 6 == 1):       # one frame, and those that add channels to it
                    n = ((u(d[p + 2:p + 4]) & 0x7ff) + 1) * 2; size += n; atmos = atmos or eac3_atmos(d[p:p + 200]); p += n
                rate = (48000, 44100, 32000, 24000)[d[4] >> 6]; blocks = (1, 2, 3, 6)[d[4] >> 4 & 3]
                s['bit_rate'] = size * 8 * rate // (blocks * 256)
                if atmos: s['profile'] = 'Dolby Digital Plus + Dolby Atmos'
            else: s['bit_rate'] = AC3_RATES[(d[4] & 63) >> 1] * 1000
        elif codec == 'truehd':
            p = d.find(b'\xf8\x72\x6f\xba')
            if p >= 4 and d[p + 13] >> 7: s['profile'] = 'Dolby TrueHD + Dolby Atmos'
        elif codec == 'dts':
            core = d[:4] == b'\x7f\xfe\x80\x01'; more = b'\x64\x58\x20\x25' in d
            if b'\x41\xa2\x95\x47' in d: s['profile'] = 'DTS-HD MA + DTS:X' if b'\x02\0\x08\x50' in d else 'DTS-HD MA'
            elif b'\x0a\x80\x19\x21' in d: s['profile'] = 'DTS Express'
            elif more and (b'\x65\x5e\x31\x5e' in d or b'\x47\0\x4a\x03' in d or b'\x1d\x95\xf2\x62' in d): s['profile'] = 'DTS-HD HRA'
            elif core: s['profile'] = 'DTS'
            if core and 'HD' not in s.get('profile', ''):
                kbps = {15: 768, 16: 960, 17: 1024, 18: 1152, 19: 1280, 20: 1344, 21: 1408, 22: 1411, 23: 1472, 24: 1536}.get(u(d[8:10]) >> 5 & 31)
                if kbps: s['bit_rate'] = kbps * 1000
        elif codec == 'mp3' and d[0] == 0xff and d[1] >> 5 == 7:
            s['bit_rate'] = ((0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0) if d[1] & 8 else (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0))[d[2] >> 4] * 1000
    except (IndexError, EOFError): pass
    return s


def aac_facts(private):
    k = private[0] >> 3 if private else 2
    return {'profile': {1: 'Main', 2: 'LC', 5: 'HE-AAC', 29: 'HE-AACv2', 42: 'xHE-AAC'}.get(k, '')}


def layout(codec, n): return {1: 'mono', 2: 'stereo', 6: '5.1(side)' if codec in ('ac3', 'eac3', 'dts') else '5.1', 8: '7.1'}.get(n, '')


# ---------------------------------------------------------------- MKV
V = {'V_MPEGH/ISO/HEVC': 'hevc', 'V_MPEG4/ISO/AVC': 'h264', 'V_AV1': 'av1', 'V_VP9': 'vp9', 'V_VP8': 'vp8', 'V_MPEG2': 'mpeg2video', 'V_MPEG1': 'mpeg1video',
     'V_MPEG4/ISO/ASP': 'mpeg4', 'V_MPEG4/ISO/SP': 'mpeg4', 'V_MS/VFW/FOURCC': 'vc1'}
A = {'A_EAC3': 'eac3', 'A_AC3': 'ac3', 'A_DTS': 'dts', 'A_TRUEHD': 'truehd', 'A_MLP': 'mlp', 'A_AAC': 'aac', 'A_MPEG/L3': 'mp3', 'A_MPEG/L2': 'mp2', 'A_FLAC': 'flac', 'A_OPUS': 'opus',
     'A_VORBIS': 'vorbis', 'A_ALAC': 'alac', 'A_PCM/INT/LIT': 'pcm_s16le', 'A_PCM/INT/BIG': 'pcm_s16be', 'A_PCM/FLOAT/IEEE': 'pcm_f32le'}
S = {'S_TEXT/UTF8': 'subrip', 'S_TEXT/ASCII': 'subrip', 'S_TEXT/ASS': 'ass', 'S_TEXT/SSA': 'ass', 'S_ASS': 'ass', 'S_SSA': 'ass', 'S_TEXT/WEBVTT': 'webvtt', 'D_WEBVTT/SUBTITLES': 'webvtt', 'D_WEBVTT/CAPTIONS': 'webvtt', 'S_HDMV/PGS': 'hdmv_pgs_subtitle',
     'S_VOBSUB': 'dvd_subtitle', 'S_DVBSUB': 'dvb_subtitle', 'S_HDMV/TEXTST': 'hdmv_text_subtitle'}
CLUSTER, SEEKHEAD, CUES, TRACKS, INFO, CHAPTERS, TAGS = 0x1F43B675, 0x114D9B74, 0x1C53BB6B, 0x1654AE6B, 0x1549A966, 0x1043A770, 0x1254C367


def name_of(codec, table):
    for k in (codec, codec.split('/')[0]):
        if k in table: return table[k]
    return codec.lower()


def vint(b, p, whole=False):
    """A number of variable length. -> number (None: 'unknown'), the place behind it"""
    n = 9 - b[p].bit_length()
    if n > 8 or p + n > len(b): raise IndexError
    v = u(b[p:p + n])
    if whole: return v, p + n
    v &= (1 << 7 * n) - 1
    return (None if v == (1 << 7 * n) - 1 else v), p + n


def parts(b, p=0, end=None):
    """(what, its content) for everything in this piece"""
    end = len(b) if end is None else end
    while p < end:
        try: k, q = vint(b, p, True); n, q = vint(b, q)
        except IndexError: return
        if n is None: return
        yield k, b[q:min(q + n, end)]
        p = q + n


def flt(b): return struct.unpack('>f' if len(b) == 4 else '>d', b)[0] if len(b) in (4, 8) else 0.0
def txt(b): return b.split(b'\0')[0].decode('utf-8', 'replace')


class Mkv:
    def __init__(self, f):
        self.f = f
        k, n, p = self.header(0)
        if k != 0x1A45DFA3 or n is None: raise Broken('not an MKV')
        k, n, self.base = self.header(p + n)
        if k != 0x18538067: raise Broken('not an MKV')
        self.at, self.first, p = {}, None, self.base
        while not f.size or p < f.size:                                    # everything in front of the film itself; the rest is in the table of contents
            try: k, n, q = self.header(p)
            except IndexError: break
            if k == CLUSTER: self.first = p; break
            if k == SEEKHEAD: self.contents(f.read(q, n))
            else: self.at[k] = p
            if n is None: break
            p = q + n
        if SEEKHEAD in self.at and self.at[SEEKHEAD] != self.base:         # there can be a second one at the end
            try: k, n, q = self.header(self.at[SEEKHEAD]); self.contents(f.read(q, n) if k == SEEKHEAD and n < 1 << 20 else b'')
            except (IndexError, EOFError): pass
        if TRACKS not in self.at: raise Broken('no tracks')
        self.scale, self.duration = 1000000, 0.0
        for k, d in parts(self.body(INFO)):
            if k == 0x2AD7B1: self.scale = u(d)
            if k == 0x4489: self.duration = flt(d)
        self.duration *= self.scale / 1e9
        self.tracks = [t for t in (self.track(d) for k, d in parts(self.body(TRACKS)) if k == 0xAE) if t['type'] in (1, 2, 17) and t['codec']]

    def header(self, p):
        b = self.f.read(p, 12)
        k, q = vint(b, 0, True); n, q = vint(b, q)
        return k, n, p + q

    def body(self, what, most=64 << 20):
        try:
            k, n, q = self.header(self.at[what])
            return self.f.read(q, n) if k == what and n and n <= most else b''
        except (KeyError, IndexError, EOFError): return b''

    def contents(self, d):
        for k, s in parts(d):
            if k == 0x4DBB:
                x = dict(parts(s))
                if 0x53AB in x and 0x53AC in x: self.at.setdefault(u(x[0x53AB]), self.base + u(x[0x53AC]))

    @staticmethod
    def track(d):
        x = {}; maps = []; packed = None
        for k, v in parts(d):
            if k == 0x41E4: maps.append(dict(parts(v)))
            x[k] = v
        for k, v in parts(x.get(0x6D80, b'')):                             # is it compressed?
            c = dict(parts(v)).get(0x5034)
            if c is not None: c = dict(parts(c)); packed = (u(c.get(0x4254, b'\0')), c.get(0x4255, b''))
        n = lambda k, z=0: u(x[k]) if k in x else z
        lang = txt(x.get(0x22B59C, b'eng')) or 'eng'
        if lang == 'und': lang = txt(x.get(0x22B59D, b''))
        return {'num': n(0xD7), 'uid': n(0x73C5), 'type': n(0x83), 'codec': txt(x.get(0x86, b'')), 'private': x.get(0x63A2, b''), 'title': txt(x.get(0x536E, b'')), 'lang': lang,
                'default': n(0x88, 1), 'forced': n(0x55AA), 'step': n(0x23E383), 'video': dict(parts(x.get(0xE0, b''))), 'audio': dict(parts(x.get(0xE1, b''))), 'maps': maps, 'packed': packed}

    def unpack(self, t, d):
        if t['packed']:
            if t['packed'][0] == 0:
                try: return zlib.decompress(d)
                except zlib.error: return b''
            if t['packed'][0] == 3: return t['packed'][1] + d
        return d

    def rates(self):
        """Average bit rate and number of frames per track, which most programs that make such files write into them."""
        out = {}
        for k, d in parts(self.body(TAGS, 8 << 20)):
            if k != 0x7373: continue
            uid, x = 0, {}
            for k2, v in parts(d):
                if k2 == 0x63C0: uid = u(dict(parts(v)).get(0x63C5, b'\0'))
                if k2 == 0x67C8: s = dict(parts(v)); x[txt(s.get(0x45A3, b''))] = txt(s.get(0x4487, b''))
            for name, key in (('BPS', 'bps'), ('NUMBER_OF_FRAMES', 'frames')):
                v = x.get(name) or x.get(name + '-eng') or ''
                if uid and v.isdigit(): out.setdefault(uid, {})[key] = int(v)
        return out

    def chapters(self):
        out = []
        for k, e in parts(self.body(CHAPTERS, 8 << 20)):
            if k != 0x45B9: continue
            for k2, c in parts(e):
                x = dict(parts(c)) if k2 == 0xB6 else {}
                if 0x91 in x and not u(x.get(0x98, b'\0')) and (not out or u(x[0x91]) > out[-1][0]):
                    out.append((u(x[0x91]), u(x[0x92]) if 0x92 in x else 0, txt(dict(parts(x.get(0x80, b''))).get(0x85, b''))))
            if out: break
        end = int(self.duration * 1e9)
        return [{'start_time': a / 1e9, 'end_time': (b if b > a else out[i + 1][0] if i + 1 < len(out) else max(a, end)) / 1e9, 'tags': {'title': t}} for i, (a, b, t) in enumerate(out)]

    def frames(self, wanted, most=4 << 20):
        """The first frame of each of these tracks, as far as that is needed: {number: data}"""
        out, p, stop = {}, self.first, (self.first or 0) + most
        while p is not None and p < stop and len(out) < len(wanted):
            try:
                k, n, q = self.header(p)
                if k in (CLUSTER, 0xA0): p = q; continue                    # look inside
                if k in (0xA3, 0xA1):
                    b = self.f.read(q, 8); num, x = vint(b, 0)
                    if num in wanted and num not in out: out[num] = self.f.read(q + x + 3, min(n - x - 3, 65536))
                if n is None: break
                p = q + n
            except (IndexError, EOFError): break
        return out

    def probe(self):
        rates, first = self.rates(), self.frames({t['num'] for t in self.tracks if (t['type'] == 2 and name_of(t['codec'], A) in ('eac3', 'ac3', 'truehd', 'dts', 'mp3')) or (t['type'] == 1 and 'HEVC' in t['codec'])})
        streams = []
        for t in self.tracks:
            s = {'codec_type': {1: 'video', 2: 'audio', 17: 'subtitle'}[t['type']], 'tags': {'language': t['lang'], 'title': t['title']}, 'disposition': {'default': t['default'], 'forced': t['forced']}}
            head = self.unpack(t, first[t['num']]) if t['num'] in first else b''
            if t['type'] == 1:
                v = t['video']; s['codec_name'] = name_of(t['codec'], V); x = video_facts(s['codec_name'], t['private'])
                if t['codec'] == 'V_MS/VFW/FOURCC': cc = t['private'][16:20].upper(); s['codec_name'] = 'vc1' if cc in (b'WVC1', b'WMVA') else 'h264' if cc in (b'H264', b'AVC1') else 'mpeg4'
                c = dict(parts(v.get(0x55B0, b''))); col = [u(c[k]) if k in c else 2 for k in (0x55BB, 0x55BA, 0x55B1)]
                if col[1] == 2 and x.get('colours'): col = x['colours']
                s.update(profile=x.get('profile', ''), level=x.get('level'), width=u(v.get(0xB0, b'')), height=u(v.get(0xBA, b'')), pix_fmt=pix_fmt(x), bits_per_raw_sample=x.get('bits', 0),
                         r_frame_rate='1000000000/%d' % t['step'] if t['step'] else '0/1', side_data_list=[], color_primaries=PRIMARIES.get(col[0], ''), color_transfer=TRANSFER.get(col[1], ''), color_space=MATRIX.get(col[2], ''))
                for m in t['maps']:
                    if m.get(0x41E7) in (b'dvcC', b'dvvC', b'dvwC'): s['side_data_list'] += dolby_vision(m.get(0x41ED, b''))
                lum = dict(parts(c.get(0x55D0, b'')))
                if 0x55D9 in lum: s['side_data_list'].append({'side_data_type': 'Mastering display metadata', 'max_luminance': '%d/1' % round(flt(lum[0x55D9]))})
                if 0x55BC in c: s['side_data_list'].append({'side_data_type': 'Content light level metadata', 'max_content': u(c[0x55BC]), 'max_average': u(c.get(0x55BD, b'\0'))})
                if head and len(t['private']) > 21 and hdr10plus(head, (t['private'][21] & 3) + 1): s['side_data_list'].append({'side_data_type': 'HDR Dynamic Metadata SMPTE2094-40 (HDR10+)'})
                if 'bps' in rates.get(t['uid'], {}): s['bit_rate'] = rates[t['uid']]['bps']
            elif t['type'] == 2:
                a = t['audio']; s['codec_name'] = codec = name_of(t['codec'], A); n = u(a.get(0x9F, b'\1')); bits = u(a.get(0x6264, b''))
                if codec.startswith('pcm_s16') and bits > 16: s['codec_name'] = codec.replace('16', str(bits))
                if t['codec'] == 'A_MS/ACM': s['codec_name'] = codec = {0x2000: 'ac3', 0x2001: 'dts', 0x55: 'mp3', 1: 'pcm_s16le', 0xff: 'aac'}.get(int.from_bytes(t['private'][:2], 'little'), 'acm')
                s.update(channels=n, channel_layout=layout(codec, n), sample_rate=round(flt(a.get(0x78B5, a.get(0xB5, b''))) or 8000), bits_per_raw_sample=bits if codec in ('flac', 'truehd', 'alac', 'pcm_s16le') else 0)
                if codec == 'aac': s.update(aac_facts(t['private']))
                s.update(sound_facts(codec, head))
                if codec.startswith('pcm'): s['bit_rate'] = s['sample_rate'] * n * bits
                if not s.get('bit_rate') and 'bps' in rates.get(t['uid'], {}): s['bit_rate'] = rates[t['uid']]['bps']
            else:
                s['codec_name'] = name_of(t['codec'], S)
                if 'frames' in rates.get(t['uid'], {}): s['tags']['NUMBER_OF_FRAMES'] = str(rates[t['uid']]['frames'])
            streams.append(s)
        return {'streams': streams, 'chapters': self.chapters(), 'format': fmt('matroska,webm', self.duration, self.f.size)}

    # --- subtitles
    def cues(self, num=None):
        """[time, place of the cluster, place inside it (None: not told), duration], for one track or for all"""
        out = []
        for k, d in parts(self.body(CUES)):
            if k != 0xBB: continue
            t, spots = 0, []
            for k2, v in parts(d):
                if k2 == 0xB3: t = u(v)
                if k2 == 0xB7: spots.append(dict(parts(v)))
            for s in spots:
                if 0xF1 in s and (num is None or u(s.get(0xF7, b'\0')) == num):
                    out.append((t * self.scale / 1e9, self.base + u(s[0xF1]), u(s[0xF0]) if 0xF0 in s else None, u(s[0xB2]) * self.scale / 1e9 if 0xB2 in s else 0))
        return sorted(out, key=lambda c: c[0])

    def group(self, t, b):
        """One subtitle (the content of a BlockGroup). -> data or None, duration, time within the cluster"""
        x = dict(parts(b))
        try: num, p = vint(x[0xA1], 0)
        except (KeyError, IndexError): return None, 0, 0
        if num != t['num']: return None, 0, 0
        return self.unpack(t, x[0xA1][p + 3:]), u(x.get(0x9B, b'\0')) * self.scale / 1e9, struct.unpack('>h', x[0xA1][p:p + 2])[0] * self.scale / 1e9


def fmt(name, duration, size): return {'format_name': name, 'duration': duration, 'size': size, 'bit_rate': int(size * 8 / duration) if duration else 0}


# ---------------------------------------------------------------- MP4
def boxes(b, p=0, end=None):
    end = len(b) if end is None else end
    while p + 8 <= end:
        n, k, h = u(b[p:p + 4]), b[p + 4:p + 8], 8
        if n == 1: n, h = u(b[p + 8:p + 16]), 16
        if not n: n = end - p
        if n < h: return
        yield k, b[p + h:min(p + n, end)]
        p += n


def inside(b, *path):
    for k in path:
        b = next((d for n, d in boxes(b) if n == k), None)
        if b is None: return b''
    return b


MP4 = {b'hvc1': 'hevc', b'hev1': 'hevc', b'dvh1': 'hevc', b'dvhe': 'hevc', b'avc1': 'h264', b'avc3': 'h264', b'dva1': 'h264', b'dvav': 'h264', b'av01': 'av1', b'dav1': 'av1', b'vp09': 'vp9', b'mp4v': 'mpeg4', b'vc-1': 'vc1',
       b'mp4a': 'aac', b'ec-3': 'eac3', b'ac-3': 'ac3', b'mlpa': 'truehd', b'dtsc': 'dts', b'dtsh': 'dts', b'dtsl': 'dts', b'dtse': 'dts', b'dtsx': 'dts', b'fLaC': 'flac', b'Opus': 'opus', b'alac': 'alac', b'.mp3': 'mp3',
       b'tx3g': 'mov_text', b'text': 'text', b'wvtt': 'webvtt', b'stpp': 'ttml', b'c608': 'eia_608', b'mp4s': 'dvd_subtitle'}


def elementary(b):
    """What an 'mp4a' track really is, and its decoder's settings: (kind, settings)."""
    p, kind = 4, 0
    try:
        while p < len(b):
            tag, n, p = b[p], 0, p + 1
            while True:
                n = n << 7 | b[p] & 127; p += 1
                if not b[p - 1] & 128: break
            if tag == 3: f = b[p + 2]; p += 3 + 2 * (f >> 7) + 2 * (f >> 5 & 1); continue
            if tag == 4: kind = b[p]; p += 13; continue
            if tag == 5: return kind, b[p:p + n]
            p += n
    except IndexError: pass
    return kind, b''


class Mp4:
    def __init__(self, f):
        self.f, p, self.moov = f, 0, b''
        first = f.read(0, 16)
        if first[4:8] not in (b'ftyp', b'moov', b'mdat', b'free', b'skip', b'wide', b'styp'): raise Broken('not an MP4')
        while not f.size or p < f.size:                                    # the table of contents can come after the film
            b = f.read(p, 16)
            if len(b) < 8: break
            n = u(b[:4]) if u(b[:4]) != 1 else u(b[8:16])
            if b[4:8] == b'moov':
                if n > 128 << 20: raise Broken('too big')
                self.moov = f.read(p, n)[16 if u(b[:4]) == 1 else 8:]; break
            if n < 8: break
            p += n
        if not self.moov: raise Broken('no table of contents')
        m = inside(self.moov, b'mvhd'); long = m[:1] == b'\1'
        self.scale = u(m[20:24] if long else m[12:16]) or 1000; self.duration = u(m[24:32] if long else m[16:20]) / self.scale
        self.tracks = [t for t in (self.track(d) for k, d in boxes(self.moov) if k == b'trak') if t]

    def track(self, d):
        mdia = inside(d, b'mdia'); md = inside(mdia, b'mdhd'); long = md[:1] == b'\1'; kind = inside(mdia, b'hdlr')[8:12]; stbl = inside(mdia, b'minf', b'stbl')
        if not md or not stbl: return None
        lang = u(md[32:34] if long else md[20:22]); tk = inside(d, b'tkhd')
        t = {'id': u(tk[20:24] if tk[:1] == b'\1' else tk[12:16]), 'enabled': u(tk[1:4]) & 1, 'kind': kind, 'scale': u(md[20:24] if long else md[12:16]) or 1000, 'duration': u(md[24:32] if long else md[16:20]),
             'lang': ''.join(chr((lang >> s & 31) + 96) for s in (10, 5, 0)) if 0x400 <= lang < 0x7fff else 'und', 'stbl': stbl, 'title': txt(inside(d, b'udta', b'name')), 'chap': [], 'shift': 0.0}
        ref = inside(d, b'tref', b'chap'); t['chap'] = [u(ref[i:i + 4]) for i in range(0, len(ref), 4)]
        ed = inside(d, b'edts', b'elst')
        if ed:                                                             # it begins later, or its first moments are cut off
            wide = ed[0] == 1; step = 20 if wide else 12; e = [(u(ed[i:i + (8 if wide else 4)]), int.from_bytes(ed[i + step // 2 - (2 if not wide else 2):i + step - 4], 'big', signed=True)) for i in range(8, 8 + step * u(ed[4:8]), step)]
            wait = 0
            for n, at in e:
                if at == -1: wait += n
                else: t['shift'] = wait / self.scale - at / t['scale']; break
        entry = next(boxes(inside(stbl, b'stsd')[8:]), None)
        if not entry: return None
        t['tag'], t['entry'] = entry; t['codec'] = MP4.get(entry[0], entry[0].decode('latin-1').strip().lower())
        return t

    def samples(self, t, most=0):
        """(time, duration, place, size) of every piece of this track"""
        s = t['stbl']; stts, stsz, stsc = inside(s, b'stts'), inside(s, b'stsz'), inside(s, b'stsc'); co, wide = inside(s, b'stco'), 4
        if not co: co, wide = inside(s, b'co64'), 8
        n = u(stsz[8:12]); same = u(stsz[4:8]); n = min(n, most) if most else n
        size = [same] * n if same else list(struct.unpack('>%dI' % n, stsz[12:12 + 4 * n]))
        chunks = struct.unpack('>%d%s' % (u(co[4:8]), 'I' if wide == 4 else 'Q'), co[8:8 + wide * u(co[4:8])])
        rule = [struct.unpack('>III', stsc[8 + 12 * i:20 + 12 * i]) for i in range(u(stsc[4:8]))]
        times, now = [], 0
        for i in range(u(stts[4:8])):
            k, d = struct.unpack('>II', stts[8 + 8 * i:16 + 8 * i])
            for _ in range(min(k, n - len(times))): times.append((now, d)); now += d
            if len(times) >= n: break
        out, i, r = [], 0, 0
        for c, at in enumerate(chunks, 1):
            while r + 1 < len(rule) and rule[r + 1][0] <= c: r += 1
            for _ in range(rule[r][1] if rule else 0):
                if i >= n or i >= len(times): return out
                out.append((times[i][0] / t['scale'] + t['shift'], times[i][1] / t['scale'], at, size[i])); at += size[i]; i += 1
        return out

    def rate(self, t):
        z = inside(t['stbl'], b'stsz'); n = u(z[8:12]); same = u(z[4:8])
        total = same * n if same else sum(struct.unpack('>%dI' % n, z[12:12 + 4 * n]))
        return int(total * 8 / (t['duration'] / t['scale'])) if t['duration'] else 0

    def chapters(self):
        names = {i for t in self.tracks for i in t['chap']}; c = inside(self.moov, b'udta', b'chpl'); out = []
        for t in self.tracks:
            if t['id'] in names and t['kind'] in (b'text', b'sbtl'):
                for a, d, at, n in self.samples(t, 500): b = self.f.read(at, n); out.append((a, a + d, b[2:2 + u(b[:2])].decode('utf-8', 'replace')))
                break
        if not out and c:
            p = 9 if c[0] == 1 else 8
            for _ in range(c[p - 1]):
                n = c[p + 8]; out.append((u(c[p:p + 8]) / 1e7, 0, c[p + 9:p + 9 + n].decode('utf-8', 'replace'))); p += 9 + n
        return [{'start_time': a, 'end_time': b if b > a else out[i + 1][0] if i + 1 < len(out) else max(a, self.duration), 'tags': {'title': t}} for i, (a, b, t) in enumerate(out)]

    def probe(self):
        streams = []; names = {i for t in self.tracks for i in t['chap']}
        for t in self.tracks:
            if t['id'] in names: continue
            e, s = t['entry'], {'codec_name': t['codec'], 'tags': {'language': t['lang'], 'title': t['title']}, 'disposition': {'default': t['enabled'], 'forced': 0}}
            if t['kind'] == b'vide':
                more = {k: d for k, d in boxes(e[78:])}; x = video_facts(t['codec'], more.get(b'hvcC') or more.get(b'avcC') or more.get(b'av1C') or b''); c = more.get(b'colr', b''); col = (2, 2, 2)
                if c[:4] in (b'nclx', b'nclc'): col = (u(c[4:6]), u(c[6:8]), u(c[8:10]))
                if col[1] == 2 and x.get('colours'): col = x['colours']
                z = inside(t['stbl'], b'stsz'); n = u(z[8:12]); side = []
                for k in (b'dvcC', b'dvvC', b'dvwC'): side += dolby_vision(more.get(k, b''))
                if b'mdcv' in more: side.append({'side_data_type': 'Mastering display metadata', 'max_luminance': '%d/10000' % u(more[b'mdcv'][16:20])})
                if b'clli' in more: side.append({'side_data_type': 'Content light level metadata', 'max_content': u(more[b'clli'][:2]), 'max_average': u(more[b'clli'][2:4])})
                if t['codec'] == 'hevc':
                    got = self.samples(t, 1)
                    if got and hdr10plus(self.f.read(got[0][2], min(got[0][3], 65536))): side.append({'side_data_type': 'HDR Dynamic Metadata SMPTE2094-40 (HDR10+)'})
                stts = inside(t['stbl'], b'stts'); usual = max((struct.unpack('>II', stts[8 + 8 * i:16 + 8 * i]) for i in range(min(u(stts[4:8]), 5000))), default=(0, 0))[1]
                s.update(codec_type='video', width=u(e[24:26]), height=u(e[26:28]), profile=x.get('profile', ''), level=x.get('level'), pix_fmt=pix_fmt(x), bits_per_raw_sample=x.get('bits', 0), bit_rate=self.rate(t),
                         r_frame_rate='%d/%d' % (t['scale'], usual) if usual else '0/1', color_primaries=PRIMARIES.get(col[0], ''), color_transfer=TRANSFER.get(col[1], ''), color_space=MATRIX.get(col[2], ''), side_data_list=side)
                if n <= 1: s['disposition']['attached_pic'] = 1
            elif t['kind'] == b'soun':
                ver = u(e[8:10]); more = {k: d for k, d in boxes(e[28 + {1: 16, 2: 36}.get(ver, 0):])}; n, hz = u(e[16:18]), u(e[24:26])
                s.update(codec_type='audio', bit_rate=self.rate(t), bits_per_raw_sample=u(e[18:20]) if t['codec'] in ('alac', 'flac') else 0)
                if t['codec'] == 'aac':
                    kind, more_ = elementary(more.get(b'esds') or inside(more.get(b'wave', b''), b'esds')); s['codec_name'] = t['codec'] = {0x69: 'mp3', 0x6b: 'mp3', 0xa5: 'ac3', 0xa6: 'eac3', 0xa9: 'dts'}.get(kind, 'aac')
                    if t['codec'] == 'aac': s.update(aac_facts(more_))
                if t['codec'] == 'eac3' and b'dec3' in more:
                    d = more[b'dec3']; b = Bits(d); b.u(13); k = b.u(3) + 1; lfe = mode = 0
                    for i in range(k):
                        b.u(2 + 5 + 1 + 1 + 3); m, l = b.u(3), b.u(1); b.u(3); dep = b.u(4); b.u(9 if dep else 1)
                        if not i: mode, lfe = m, l
                    n = ACMOD[mode] + lfe
                    if b.left >= 16 and b.u(8) & 1: s['profile'] = 'Dolby Digital Plus + Dolby Atmos'
                if t['codec'] == 'ac3' and b'dac3' in more: v = u(more[b'dac3'][:3]); n = ACMOD[v >> 11 & 7] + (v >> 10 & 1)
                if t['codec'] in ('dts', 'truehd'):
                    got = self.samples(t, 1)
                    if got: s.update({k: v for k, v in sound_facts(t['codec'], self.f.read(got[0][2], min(got[0][3], 65536))).items() if k == 'profile'})
                s.update(channels=n, channel_layout=layout(s['codec_name'], n), sample_rate=hz or t['scale'])
            elif t['kind'] in (b'sbtl', b'subt', b'text', b'clcp', b'subp'): s['codec_type'] = 'subtitle'; s['disposition']['forced'] = 1 if t['tag'] == b'tx3g' and u(e[8:12]) & 0x80000000 else 0; s['nb_frames'] = str(u(inside(t['stbl'], b'stsz')[8:12]))
            else: continue
            streams.append(s)
        return {'streams': streams, 'chapters': self.chapters(), 'format': fmt('mov,mp4,m4a,3gp,3g2,mj2', self.duration, self.f.size)}


def read_film(f):
    for kind in (Mkv, Mp4):
        try: return kind(f)
        except NoLink: raise
        except (Broken, IndexError, EOFError, struct.error) as e: why = e
    raise Broken(str(why))


def probe(url):
    f = Remote(url)
    try: return read_film(f).probe()
    finally: f.close()


# ---------------------------------------------------------------- subtitles
def ass_line(x):
    """One line of an .ass file (without what stands in front of its text) as plain text with <i>, <b>, <u>."""
    if re.search(r'\\p[1-9]', x): return ''                                # a drawing
    top = '{\\an8}' if re.search(r'\\an[789]', x) else ''
    x = re.sub(r'\{[^}]*\}', lambda m: ''.join('<%s%s>' % ('' if v != '0' else '/', k) for k, v in re.findall(r'\\([ibu])(\d+)(?=[\\}])', m[0])), x)
    return top + x.replace('\\N', '\n').replace('\\n', '\n').replace('\\h', ' ')


def tx3g(d):
    """One subtitle of an MP4: its text, and behind it which letters are italic, bold or underlined."""
    n = u(d[:2]); s = d[2:2 + n]; s = s.decode('utf-16' if s[:2] in (b'\xfe\xff', b'\xff\xfe') else 'utf-8', 'replace')
    for k, c in boxes(d[2 + n:]):
        if k != b'styl': continue
        for i in range(u(c[:2]) - 1, -1, -1):                              # from the last one, so that the earlier places stay right
            a, b, _, face = struct.unpack('>HHHB', c[2 + 12 * i:9 + 12 * i])
            for bit, tag in ((2, 'i'), (1, 'b'), (4, 'u')):
                if face & bit and a < b <= len(s): s = s[:a] + '<%s>' % tag + s[a:b] + '</%s>' % tag + s[b:]; b += 3
    return s


def stamp(t): t = max(0, round(t * 1000)); return '%02d:%02d:%02d.%03d' % (t // 3600000, t // 60000 % 60, t // 1000 % 60, t % 1000)


def to_vtt(text, ext):
    """A whole subtitle file as something the app understands."""
    if ext not in ('.ass', '.ssa'): return text if text.lstrip('\ufeff').startswith('WEBVTT') else 'WEBVTT\n\n' + text.lstrip('\ufeff')
    out, order, on = [], None, False
    for line in text.splitlines():
        k, _, v = line.partition(':')
        if line.startswith('['): on = line.strip().lower() == '[events]'
        elif on and k.strip() == 'Format': order = [x.strip().lower() for x in v.split(',')]
        elif on and k.strip() == 'Dialogue' and order:
            x = dict(zip(order, v.split(',', len(order) - 1))); t = []
            for n in ('start', 'end'):
                m = re.match(r'\s*(\d+):(\d+):(\d+)[.:](\d+)', x.get(n, ''))
                if m: t.append(int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) + float('0.' + m[4]))
            s = ass_line(x.get('text', ''))
            if len(t) == 2 and s.strip(): out.append((t[0], t[1], s))
    return 'WEBVTT\n\n' + ''.join('%s --> %s\n%s\n\n' % (stamp(a), stamp(b), s.strip()) for a, b, s in sorted(out, key=lambda x: x[0]))


class Flow:
    """A long read, piece after piece."""
    def __init__(self, f, at): self.f, self.at, self.buf, self.r = f, at, b'', None

    def more(self, n):
        fails = 0
        while len(self.buf) < n:
            try:
                if not self.r: self.r = self.f.open(self.at + len(self.buf))
                d = self.r.read(1 << 16)
            except (OSError, http.client.HTTPException): d = None
            if d: self.buf += d; fails = 0; continue
            self.r = None; self.f.close()
            if self.at + len(self.buf) >= self.f.size: return False
            fails += 1
            if fails > 3: raise NoLink('the connection keeps breaking off')
            time.sleep(fails)
        return True

    def take(self, n):
        if not self.more(n): raise EOFError
        d = self.buf[:n]; self.buf = self.buf[n:]; self.at += n
        return d

    def skip(self, n):
        while n > 0:
            if not self.buf and not self.more(1): raise EOFError
            k = min(n, len(self.buf)); self.buf = self.buf[k:]; self.at += k; n -= k


class SubJob:
    """Writes one subtitle track into a file, from a place in the film on, with the times of the film: as WebVTT, or as .sup if it consists of pictures. Behaves like the FFmpeg process that does this on the Mac."""
    AT_ONCE = 4

    def __init__(self, url, index, frm, path, pace=(4, 90), start=True):
        self.url, self.index, self.frm, self.path, self.pace, self.rc, self.stop, self.n, self.how = url, index, frm, path, pace, None, False, 0, ''
        self.out = open(path, 'wb')
        self.thread = threading.Thread(target=self.run, daemon=True)
        if start: self.thread.start()

    def poll(self): return self.rc
    def kill(self): self.stop = True
    terminate = kill
    def wait(self, timeout=None): self.thread.join(timeout); return self.rc

    def run(self):
        f = Remote(self.url)
        try:
            film = read_film(f)
            if isinstance(film, Mkv): self.mkv(f, film)
            else: self.mp4(f, film)
            self.rc = 1 if self.stop else 0
        except Exception:                                                  # whatever it was: the app is told that it broke off
            self.rc = 1
        finally:
            self.out.close(); f.close()

    def text(self, a, b, s):
        s = re.sub(r'\n\s*\n+', '\n', s.replace('\r', '')).strip()
        if not s or b <= self.frm: return
        if not self.n: self.out.write(b'WEBVTT\n\n')
        self.out.write(('%s --> %s\n%s\n\n' % (stamp(a), stamp(b), s)).encode()); self.out.flush(); self.n += 1

    def pictures(self, t, d):
        t = round(t * 90000); p = 0
        while p + 3 <= len(d):
            n = 3 + u(d[p + 1:p + 3]); self.out.write(b'PG' + struct.pack('>II', t, 0) + d[p:p + n]); p += n
        self.out.flush(); self.n += 1

    def parallel(self, work, jobs, rest):
        """work(connection, job) for all jobs, a few at a time; -> their results, in order. The first ones as fast as possible, the others without hurry."""
        spare = [Remote(self.url, 1 << 13) for _ in range(self.AT_ONCE)]; lock = threading.Lock()

        def one(k_job):
            k, job = k_job
            if self.stop: return None
            if k > rest: time.sleep(0.15)
            with lock: r = spare.pop()
            try: return work(r, job)
            finally:
                with lock: spare.append(r)
        try:
            with ThreadPoolExecutor(self.AT_ONCE) as pool:
                try:
                    for x in pool.map(one, enumerate(jobs)):
                        if self.stop: return
                        yield x
                except BaseException: self.stop = True; raise
        finally:
            for r in spare: r.close()

    # --- MKV
    def mkv(self, f, film):
        t = [x for x in film.tracks if x['type'] == 17][self.index]; kind = name_of(t['codec'], S)
        cues = film.cues(t['num']); count = film.rates().get(t['uid'], {}).get('frames', 0)
        show = (lambda a, b, d: self.pictures(a, d)) if kind == 'hdmv_pgs_subtitle' else (lambda a, b, d: self.text(a, b, self.line('D_WEBVTT' if t['codec'].startswith('D_') else kind, d)))
        if cues and all(c[2] is not None for c in cues) and len(cues) >= count: self.by_index(film, t, cues, show)
        else: self.by_reading(f, film, t, show)

    @staticmethod
    def line(kind, d):
        s = d.decode('utf-8', 'replace').rstrip('\0')
        if kind == 'D_WEBVTT': return s.split('\n', 2)[-1]                  # its name and its settings come first
        return ass_line(s.split(',', 8)[-1]) if kind == 'ass' else s

    def by_index(self, film, t, cues, show):
        """The index says where each single subtitle is: fetch just those."""
        self.how = 'index'
        # which one is still on the screen at the start isn't known before it has been read, so begin a little earlier
        k = next((i for i, c in enumerate(cues) if c[0] >= self.frm - 12), len(cues)); cues = cues[k:]; usual = [None]

        def work(r, c):
            """-> time, end, data. Where the cluster's content begins depends on how its length was written: the subtitle itself shows which guess is right."""
            at = c[1] + 5 + c[2]; b = r.fetch(at, 1 << 13)
            for h in ([usual[0]] if usual[0] is not None else []) + list(range(8)):
                try:
                    k, q = vint(b, h, True); n, q = vint(b, q)
                    if k not in (0xA0, 0xA3) or not n or n > 32 << 20: continue
                    if vint(b, q if k == 0xA3 else vint(b, vint(b, q, True)[1])[1])[0] != t['num']: continue
                    whole = b if len(b) >= q + n else b + r.fetch(at + len(b), q + n - len(b))
                    if k == 0xA3:
                        num, p = vint(whole, q)
                        if num != t['num']: continue
                        d, dur = film.unpack(t, whole[p + 3:q + n]), c[3]
                    else:
                        d, dur, _ = film.group(t, whole[q:q + n])
                        if d is None: continue
                    usual[0] = h
                    return c[0], c[0] + (dur or c[3] or 4), d
                except IndexError: continue
            return None
        for x in self.parallel(work, cues, 120):
            if x: show(*x)

    def by_reading(self, f, film, t, show):
        """No index: read the film from there on, at a calm pace, and pick the subtitles out."""
        self.how = 'reading'
        spots = [c for c in film.cues() if c[0] <= self.frm - 3]; s = Flow(f, spots[-1][1] if spots and self.frm else film.first); began, now = time.time(), 0.0
        while not self.stop:
            try:
                d = s.take(1); n = 9 - d[0].bit_length(); k = u(d + (s.take(n - 1) if n > 1 else b''))
                d = s.take(1); m = 9 - d[0].bit_length(); size = u(d + (s.take(m - 1) if m > 1 else b'')) & (1 << 7 * m) - 1
            except EOFError: return
            if k == CLUSTER: continue
            if k == 0xE7:
                now = u(s.take(size)) * film.scale / 1e9
                ahead = (now - self.frm - self.pace[1]) / self.pace[0] - (time.time() - began)     # so many times as fast as it plays, after some minutes at full speed
                while ahead > 0 and not self.stop: time.sleep(min(ahead, 0.5)); ahead -= 0.5
            elif k in (0xA0, 0xA3) and size < 32 << 20:
                s.more(min(size, 24)); head = s.buf[:min(size, 24)]
                try: num = vint(head, 0)[0] if k == 0xA3 else t['num'] if size < 65536 or t['packed'] or head[0] != 0xA1 else vint(head, vint(head, 1)[1])[0]
                except IndexError: num = None
                if num != t['num']: s.skip(size); continue
                b = s.take(size)
                if k == 0xA3: p = vint(b, 0)[1]; d, dur, at = film.unpack(t, b[p + 3:]), 0, struct.unpack('>h', b[p:p + 2])[0] * film.scale / 1e9
                else: d, dur, at = film.group(t, b)
                if d is not None and now + at >= self.frm - 12: show(now + at, now + at + (dur or 4), d)
            elif size == (1 << 7 * m) - 1: return
            else: s.skip(size)

    # --- MP4
    def mp4(self, f, film):
        self.how = 'index'
        names = {i for t in film.tracks for i in t['chap']}
        t = [x for x in film.tracks if x['kind'] in (b'sbtl', b'subt', b'text', b'clcp', b'subp') and x['id'] not in names][self.index]
        jobs = [x for x in film.samples(t) if x[3] > 2 and x[0] + x[1] > self.frm]

        def work(r, x): return x[0], x[0] + x[1], r.fetch(x[2], x[3])
        for a, b, d in (x for x in self.parallel(work, jobs, 120) if x):
            if t['codec'] == 'webvtt': s = '\n'.join(inside(c, b'payl').decode('utf-8', 'replace') for k, c in boxes(d) if k == b'vttc')
            else: s = tx3g(d)
            self.text(a, b, s)
