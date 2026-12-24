#!/usr/bin/env python3
"""Lantern's hands on the TV: pictures and sound out of a film, by means of the FFmpeg libraries that are part of webOS (there is no ffmpeg program on it).
The helper (server.py --tv) starts it and talks to it line by line; it lives in a process of its own, so that a file those libraries stumble over
can't take the helper with it. Without them (another webOS) it says so and leaves.
-> {"do": "picture", "url", "t", "w", "hdr"}     <- {"ok": true, "bytes": n} and then the JPEG
-> {"do": "quiet", "url", "from", "to"}          <- {"ok": true, "quiet": [[from, to], …]}
-> {"do": "faces", "models", "files"}            <- {"ok": true, "found": [[{"box", "quality", "print"}, …], …]}     faces in pictures
-> {"do": "scene", "models", "url", "hdr", "from", "to", "most"}      <- the same, with "at": [where in the film, …]   in the key frames of a stretch of film"""
import base64
import ctypes as C
import json
import os
import re
import sys
import tempfile

P, I, S = C.c_void_p, C.c_int, C.c_char_p
LIBS = {}


class Ratio(C.Structure): _fields_ = [('num', I), ('den', I)]


def load():
    """The major versions are what the layout of the few structures below depends on: FFmpeg 5, 32 bit."""
    if C.sizeof(P) != 4: raise OSError('not the kind of system this was made for')
    for name, v in (('avutil', 57), ('swresample', 4), ('avcodec', 59), ('avformat', 59), ('swscale', 6), ('avfilter', 8)):
        LIBS[name] = C.CDLL('/usr/lib/lib%s.so.%d' % (name, v), mode=C.RTLD_GLOBAL)
    def fn(lib, name, res, *args): f = getattr(LIBS[lib], name); f.restype = res; f.argtypes = args; globals()[name] = f
    fn('avfilter', 'avfilter_graph_alloc', P); fn('avfilter', 'avfilter_get_by_name', P, S); fn('avfilter', 'avfilter_graph_create_filter', I, P, P, S, S, P, P)
    fn('avfilter', 'avfilter_graph_parse_ptr', I, P, S, P, P, P); fn('avfilter', 'avfilter_graph_config', I, P, P); fn('avfilter', 'avfilter_inout_alloc', P)
    fn('avfilter', 'avfilter_graph_free', None, P); fn('avfilter', 'avfilter_graph_send_command', I, P, S, S, S, P, I, I); fn('avfilter', 'avfilter_link', I, P, C.c_uint, P, C.c_uint)
    fn('avfilter', 'av_buffersink_get_frame', I, P, P); fn('avfilter', 'av_buffersink_get_w', I, P); fn('avfilter', 'av_buffersink_get_h', I, P); fn('avfilter', 'av_buffersink_get_time_base', Ratio, P)
    fn('avutil', 'av_frame_alloc', P); fn('avutil', 'av_frame_unref', None, P); fn('avutil', 'av_frame_free', None, P); fn('avutil', 'av_strdup', P, S); fn('avutil', 'av_strerror', I, I, S, C.c_size_t)


def load_more():
    """What is needed to take a film apart and put it together again."""
    def fn(lib, name, res, *args): f = getattr(LIBS[lib], name); f.restype = res; f.argtypes = args; globals()[name] = f
    L = C.c_int64
    fn('avformat', 'avformat_open_input', I, P, S, P, P); fn('avformat', 'avformat_find_stream_info', I, P, P); fn('avformat', 'av_seek_frame', I, P, I, L, I); fn('avformat', 'av_read_frame', I, P, P)
    fn('avformat', 'avformat_alloc_output_context2', I, P, P, S, S); fn('avformat', 'avformat_new_stream', P, P, P); fn('avformat', 'avformat_write_header', I, P, P); fn('avformat', 'av_interleaved_write_frame', I, P, P)
    fn('avformat', 'av_write_trailer', I, P); fn('avformat', 'avio_open', I, P, S, I); fn('avformat', 'av_stream_new_side_data', P, P, I, C.c_size_t)
    fn('avcodec', 'avcodec_find_decoder', P, I); fn('avcodec', 'avcodec_find_encoder_by_name', P, S); fn('avcodec', 'avcodec_alloc_context3', P, P); fn('avcodec', 'avcodec_open2', I, P, P, P)
    fn('avcodec', 'avcodec_parameters_alloc', P); fn('avcodec', 'avcodec_parameters_copy', I, P, P); fn('avcodec', 'avcodec_parameters_to_context', I, P, P); fn('avcodec', 'avcodec_parameters_from_context', I, P, P)
    fn('avcodec', 'avcodec_send_packet', I, P, P); fn('avcodec', 'avcodec_receive_frame', I, P, P); fn('avcodec', 'avcodec_send_frame', I, P, P); fn('avcodec', 'avcodec_receive_packet', I, P, P)
    fn('avcodec', 'av_packet_alloc', P); fn('avcodec', 'av_packet_unref', None, P); fn('avcodec', 'av_packet_rescale_ts', None, P, Ratio, Ratio)
    fn('avfilter', 'av_buffersrc_add_frame', I, P, P); fn('avutil', 'av_opt_set', I, P, S, S, I); fn('avutil', 'av_get_default_channel_layout', L, I)


def ok(r, what):
    if r < 0:
        b = C.create_string_buffer(200); av_strerror(r, b, 200)
        raise RuntimeError('%s: %s' % (what, b.value.decode('utf-8', 'replace')))
    return r


def quoted(x): return "'" + x.replace('\\', '\\\\').replace(':', '\\:').replace("'", "'\\\\\\''") + "'"      # a value in a chain of filters


class Chain:
    """Filters, from a file to pictures or sound."""
    def __init__(self, text, kind=b'buffersink'):
        self.g = P(avfilter_graph_alloc()); self.sink = P(); self.f = P(av_frame_alloc())
        ok(avfilter_graph_create_filter(C.byref(self.sink), avfilter_get_by_name(kind), b'out', None, None, self.g), 'sink')
        io = P(avfilter_inout_alloc()); q = io.value                                   # {name, filter, pad, next}
        C.cast(q, C.POINTER(P))[0] = av_strdup(b'out'); C.cast(q + 4, C.POINTER(P))[0] = self.sink.value; C.cast(q + 8, C.POINTER(I))[0] = 0; C.cast(q + 12, C.POINTER(P))[0] = None
        try:
            ok(avfilter_graph_parse_ptr(self.g, text.encode() + b'[out]', C.byref(io), C.byref(P()), None), 'open')
            ok(avfilter_graph_config(self.g, None), 'set up')
        except RuntimeError: self.close(); raise

    def next(self):
        av_frame_unref(self.f)
        return av_buffersink_get_frame(self.sink, self.f) >= 0

    def close(self):
        if self.g: av_frame_free(C.byref(self.f)); avfilter_graph_free(C.byref(self.g))


class At:
    """Numbers inside FFmpeg's structures."""
    def __init__(self, p): self.p = p
    def int(self, off, v=None):
        q = C.cast(self.p + off, C.POINTER(I))
        if v is None: return q[0]
        q[0] = v
    def long(self, off, v=None):
        q = C.cast(self.p + off, C.POINTER(C.c_int64))
        if v is None: return q[0]
        q[0] = v
    def ptr(self, off): return C.cast(self.p + off, C.POINTER(P))[0]


NONE = -1 << 63
# AVPacket: pts 8, dts 16, size 28, stream 32, flags 36 · AVFormatContext: pb 16, streams' number 24, streams 28, length 48
# AVStream: index 0, time_base 12, side data 160 and its number 164, codecpar 180 · AVCodecParameters: type 0, id 4, tag 8, format 20, bits/s 24, width 48, layout 96, channels 104, rate 108


def streams(ctx):
    c = At(ctx.value); out = []
    for i in range(c.int(24)):
        st = At(C.cast(c.ptr(28), C.POINTER(P))[i]); par = At(st.ptr(180))
        if st.int(0) != i or par.int(0) not in (-1, 0, 1, 2, 3, 4): raise RuntimeError('this FFmpeg is built differently')
        out.append((st, par))
    return out


def base(st): return Ratio(st.int(12), st.int(16))


class Sound:
    """One track, decoded and made into Dolby Digital Plus."""
    def __init__(self, st, par, out):
        d = avcodec_find_decoder(par.int(4))
        if not d: raise RuntimeError('unknown sound')
        self.dec = P(avcodec_alloc_context3(d)); ok(avcodec_parameters_to_context(self.dec, par.p), 'sound'); ok(avcodec_open2(self.dec, d, None), 'sound')
        self.tb, self.out, self.f, self.chain, self.enc, self.p, self.n = base(st), out, P(av_frame_alloc()), None, None, P(av_packet_alloc()), None
        self.ch = 6 if par.int(104) > 2 else 2
        # the encoder first, because the file's head needs its description
        q = At(avcodec_parameters_alloc()); q.int(0, 1); q.int(4, 86056); q.int(20, 8); q.long(24, 1024000 if self.ch > 2 else 384000); q.long(96, 0x60F if self.ch > 2 else 3); q.int(104, self.ch); q.int(108, 48000)
        e = avcodec_find_encoder_by_name(b'eac3'); self.enc = P(avcodec_alloc_context3(e)); ok(avcodec_parameters_to_context(self.enc, q.p), 'encoder'); av_opt_set(self.enc, b'time_base', b'1/48000', 0)
        ok(avcodec_open2(self.enc, e, None), 'encoder')

    def _set_up(self):
        q = At(avcodec_parameters_alloc()); ok(avcodec_parameters_from_context(q.p, self.dec), 'sound'); rate = q.int(108); lay = q.long(96) or av_get_default_channel_layout(q.int(104))
        self.c = Chain.__new__(Chain); c = self.c; c.g = P(avfilter_graph_alloc()); c.sink = P(); c.f = P(av_frame_alloc()); self.src = P(); last = P(); f1, f2 = P(), P()
        ok(avfilter_graph_create_filter(C.byref(self.src), avfilter_get_by_name(b'abuffer'), b'in', b'time_base=%d/%d:sample_rate=%d:sample_fmt=%d:channel_layout=0x%x' % (self.tb.num, self.tb.den, rate, q.int(20), lay), None, c.g), 'abuffer')
        ok(avfilter_graph_create_filter(C.byref(f1), avfilter_get_by_name(b'aresample'), b'r', b'48000:async=1000:min_hard_comp=0.1', None, c.g), 'aresample')          # sound that is missing becomes silence
        ok(avfilter_graph_create_filter(C.byref(f2), avfilter_get_by_name(b'aformat'), b'f', b'sample_fmts=fltp:sample_rates=48000:channel_layouts=0x%x' % (0x60F if self.ch > 2 else 3), None, c.g), 'aformat')
        ok(avfilter_graph_create_filter(C.byref(last), avfilter_get_by_name(b'asetnsamples'), b'n', b'n=1536:p=1', None, c.g), 'asetnsamples')
        ok(avfilter_graph_create_filter(C.byref(c.sink), avfilter_get_by_name(b'abuffersink'), b'out', None, None, c.g), 'sink')
        for a, b in ((self.src, f1), (f1, f2), (f2, last), (last, c.sink)): ok(avfilter_link(a, 0, b, 0), 'link')
        ok(avfilter_graph_config(c.g, None), 'sound chain'); self.chain = c

    def give(self, pkt):
        """pkt: a packet of the track, or None at the end"""
        if avcodec_send_packet(self.dec, pkt) < 0 and pkt: return                       # a damaged one
        while avcodec_receive_frame(self.dec, self.f) >= 0:
            if not self.chain: self._set_up()
            if av_buffersrc_add_frame(self.src, self.f) < 0: av_frame_unref(self.f)
            self._pass()
        if not pkt and self.chain: av_buffersrc_add_frame(self.src, None); self._pass(); avcodec_send_frame(self.enc, None); self._write()

    def _pass(self):
        while self.chain.next():
            f = At(self.chain.f.value); tb = av_buffersink_get_time_base(self.chain.sink); t = f.long(104)
            f.long(104, t * tb.num * 48000 // tb.den); avcodec_send_frame(self.enc, self.chain.f); self._write()

    def _write(self):
        while avcodec_receive_packet(self.enc, self.p) >= 0: self.out(self.p)


def sound(q):
    """The film from (the key frame before) a place on: the picture as it is, one track of its sound converted. Whoever reads it sets the pace."""
    load_more(); ctx = P(); ok(avformat_open_input(C.byref(ctx), q['url'].encode(), None, None), 'open'); ok(avformat_find_stream_info(ctx, None), 'read')
    ss = streams(ctx); vi = next(i for i, (st, par) in enumerate(ss) if par.int(0) == 0 and par.int(48) > 0); tracks = [i for i, (st, par) in enumerate(ss) if par.int(0) == 1]; ai = tracks[q['track']]
    if q.get('from'): ok(av_seek_frame(ctx, -1, int(q['from'] * 1e6), 1), 'jump')
    o = P(); ok(avformat_alloc_output_context2(C.byref(o), None, b'matroska', b'pipe:1'), 'matroska'); av_opt_set(o, b'strict', b'unofficial', 0);
    vst = At(avformat_new_stream(o, None)); ast = At(avformat_new_stream(o, None))
    ok(avcodec_parameters_copy(vst.ptr(180), ss[vi][1].p), 'picture'); At(vst.ptr(180)).int(8, 0)
    for k in range(ss[vi][0].int(164)):                                                     # Dolby Vision and HDR10 are described here
        d = At(ss[vi][0].ptr(160) + 12 * k); C.memmove(av_stream_new_side_data(vst.p, d.int(8), d.int(4)), d.ptr(0), d.int(4))
    shift = [None]; pkt = P(av_packet_alloc())
    def put(p, st, tb):
        a = At(p.value); a.int(32, st.int(0)); av_packet_rescale_ts(p, tb, base(st))
        off = shift[0] * base(st).den // (base(st).num * 1000)
        if a.long(8) != NONE and a.long(8) < off: av_packet_unref(p); return              # from before that key frame: can't be shown, and would push everything else back
        for w in (8, 16):
            if a.long(w) != NONE: a.long(w, a.long(w) - off)
        ok(av_interleaved_write_frame(o, p), 'write')
    if q.get('copy'): snd = None; ok(avcodec_parameters_copy(ast.ptr(180), ss[ai][1].p), 'sound'); At(ast.ptr(180)).int(8, 0)      # a track the TV can play, only not reach
    else: snd = Sound(ss[ai][0], ss[ai][1], lambda p: put(p, ast, Ratio(1, 48000))); ok(avcodec_parameters_from_context(ast.ptr(180), snd.enc), 'sound')
    ok(avio_open(P(o.value + 16), b'pipe:1', 2), 'pipe'); vtb = base(ss[vi][0])
    while av_read_frame(ctx, pkt) >= 0:
        a = At(pkt.value); i = a.int(32)
        if shift[0] is None:
            if i != vi or not a.int(36) & 1: av_packet_unref(pkt); continue                  # it begins with a key frame
            shift[0] = a.long(8) * vtb.num * 1000 // vtb.den
            sys.stderr.write(json.dumps({'start': shift[0] / 1000}) + '\n'); sys.stderr.flush()
            left = max(At(ctx.value).long(48), int(q.get('dur', 0) * 1e6)) - shift[0] * 1000
            if left > 0: At(o.value).long(48, left)                                      # the TV's player stops after a few seconds if it isn't told how long this will go on
            ok(avformat_write_header(o, None), 'head')
        if i == vi: put(pkt, vst, vtb)
        elif i == ai: snd.give(pkt) if snd else put(pkt, ast, base(ss[ai][0]))
        av_packet_unref(pkt)
    if snd: snd.give(None)
    av_write_trailer(o)


class Film:
    """A film that stays open, for one picture after the other: the key frame at or before a place."""
    def __init__(self, url, w, hdr):
        self.key, self.hdr = (url, w, hdr), hdr in ('PQ', 'HLG', 'P5') and hdr
        self.chain, self.text = None, 'movie@film=filename=%s:seek_point=%%.3f,scale=%d:-2:in_color_matrix=%s:flags=fast_bilinear,format=%s' % (      # this FFmpeg doesn't look up by itself which matrix a film was made with
            quoted(url), w, 'bt601' if hdr == 'SD' else 'bt2020' if self.hdr else 'bt709', 'ayuv64le' if hdr == 'P5' else 'bgr48le' if self.hdr else 'bgr24')

    def picture(self, t):
        """-> the picture as an array (blue, green, red)"""
        import numpy as np
        for again in (False, True):
            if not self.chain: self.chain = Chain(self.text % max(0, t)); again = True
            else:
                r = avfilter_graph_send_command(self.chain.g, b'movie@film', b'seek', b'-1|%d|1' % int(max(0, t) * 1e6), None, 0, 0)      # 1: a key frame, never a later one
                if r < 0: self.close(); continue
            if self.chain.next(): break
            self.close()
            if again: raise RuntimeError('no picture there')
        tb = av_buffersink_get_time_base(self.chain.sink); self.at = C.cast(self.chain.f.value + 104, C.POINTER(C.c_int64))[0] * tb.num / max(1, tb.den)      # where it is in the film
        w, h, f = av_buffersink_get_w(self.chain.sink), av_buffersink_get_h(self.chain.sink), self.chain.f.value
        line = C.cast(f + 32, C.POINTER(I))[0]; data = C.string_at(C.cast(f, C.POINTER(P))[0], line * h)
        n = 4 if self.hdr == 'P5' else 3; a = np.frombuffer(data, np.uint16 if self.hdr else np.uint8).reshape(h, -1)[:, :w * n].reshape(h, w, n)
        return daylight(a, self.hdr) if self.hdr else a

    def close(self):
        if self.chain: self.chain.close()
        self.chain = None


CURVES = {}


def daylight(a, kind):
    """HDR (PQ or HLG, BT.2020) in ordinary colours. P5: Dolby Vision's own kind of colours (IPT), as they are without its metadata. a: 16 bit
    The curves are tables: with powers and logarithms for every single dot, a large picture took the TV's processor four times as long."""
    import cv2, numpy as np
    if not CURVES:
        x = np.arange(4096, dtype=np.float32) / 4095; p = x ** (1 / 78.84375)
        CURVES['PQ'] = (10000 / 203 * (np.maximum(p - .8359375, 0) / (18.8515625 - 18.6875 * p)) ** (1 / .1593017578125)).astype(np.float32)      # 1 is what a white wall has: 203 nits
        CURVES['HLG'] = np.where(x <= .5, x * x / 3, (np.exp((x - .55991073) / .17883277) + .28466892) / 12).astype(np.float32)
        CURVES['end'] = ((np.arange(65536, dtype=np.float32) / 65535) ** (1 / 2.2) * 255 + .5).astype(np.uint8)
    if kind == 'P5':
        x = cv2.transform(a[..., 1:].astype(np.float32) / 65535 - np.array([0, .5, .5], np.float32), np.array([[1, .0975689, .205226], [1, -.113877, .133217], [1, .0326151, -.676887]], np.float32))
        x = CURVES['PQ'][(np.clip(x, 0, 1) * 4095 + .5).astype(np.uint16)]
        x = np.maximum(cv2.transform(x, np.array([[.01736321, -.04725154, 1.03004253], [-.65612108, 1.78554118, -.12943749], [3.06441879, -2.16597676, .10155818]], np.float32) @ np.array([[1.04254, -.0213, -.0213], [-.0213, 1.04254, -.0213], [-.0213, -.0213, 1.04254]], np.float32)), 0)
    elif kind == 'HLG':
        x = CURVES['HLG'][a >> 4]; x = x * (1000 / 203 * np.maximum(cv2.transform(x, np.array([[.0593, .6780, .2627]], np.float32)), 1e-6) ** .2)[..., None]
    else: x = CURVES['PQ'][a >> 4]
    top = x.max(axis=2); m = top > .6; t = top[m]; low = np.ones_like(top); low[m] = (.6 + .4 * (1 - np.exp((.6 - t) / .4))) / t      # what is brighter is bent back below white
    x = cv2.transform(x * low[..., None], np.array([[1.1187, -.1006, -.0182], [-.0083, 1.1329, -.1246], [-.0728, -.5876, 1.6605]], np.float32))      # BT.2020 to BT.709, in the order blue, green, red
    return CURVES['end'][(np.clip(x, 0, 1) * 65535 + .5).astype(np.uint16)]


def jpeg(a, quality=80):
    import cv2
    return cv2.imencode('.jpg', a, [cv2.IMWRITE_JPEG_QUALITY, quality])[1].tobytes()


class Eyes:
    """OpenCV, also part of webOS, with its own two models: one finds faces, the other describes one in 128 numbers. Those of one person are alike."""
    def __init__(self, folder):
        import cv2
        cv2.setNumThreads(2); self.cv = cv2
        self.find = cv2.FaceDetectorYN_create(os.path.join(folder, 'face_detection_yunet_2022mar.onnx'), '', (320, 320), 0.8, 0.3, 50)
        self.know = cv2.FaceRecognizerSF_create(os.path.join(folder, 'face_recognition_sface_2021dec.onnx'), '')

    def look(self, a):
        h, w = a.shape[:2]; z = min(1, 640 / max(w, h)); small = self.cv.resize(a, (round(w * z), round(h * z)), interpolation=self.cv.INTER_AREA) if z < 1 else a; out = []
        self.find.setInputSize((small.shape[1], small.shape[0])); found = self.find.detect(small)[1]
        for f in sorted(found, key=lambda f: -f[3])[:6] if found is not None else []:      # a tenth of a second each: the largest will do
            q = float(f[14]); f = f.copy(); f[:14] /= z
            v = self.know.feature(self.know.alignCrop(a, f))[0]
            out.append({'box': [round(float(x), 4) for x in (f[0] / w, f[1] / h, f[2] / w, f[3] / h)], 'quality': round(q, 3), 'print': base64.b64encode(v.astype('<f4').tobytes()).decode()})
        return out


def scene(film, eyes, a, b, most):
    """The key frames between two places, the last one first: that is one picture for every shot or so."""
    at, found, t = [], [], b
    while len(at) < most:
        x = film.picture(t)
        if at and film.at >= at[-1] - .01: break                                    # no earlier one
        if film.at < a and at: break
        at.append(round(film.at, 2)); found.append(eyes.look(x)); t = film.at - .05
        if t < a: break
    return at, found


def quiet(url, a, b, detector):
    """The silences between two places, found by the same filter as on the Mac. It notes them down in the frames; the next filter writes them to a file."""
    with tempfile.TemporaryDirectory(prefix='quiet-') as d:
        note = os.path.join(d, 'n')
        c = Chain('amovie=filename=%s:seek_point=%.3f,atrim=start=%.3f:end=%.3f,%s,ametadata=mode=print:file=%s:direct=1' % (quoted(url), max(0, a), a, b, detector, quoted(note)), b'abuffersink')
        n = 0
        while c.next(): n += 1
        c.close()
        if not n: raise RuntimeError('no sound there')
        with open(note, encoding='utf-8', errors='replace') as f: s = f.read()
    out, start = [], None
    for kind, v in re.findall(r'lavfi\.silence_(start|end)(?:\.\d+)?=(-?[\d.]+)', s):
        if kind == 'start': start = float(v)
        elif start is not None: out.append([start, float(v)]); start = None
    return out


def main():
    ask, say = sys.stdin.buffer, sys.stdout.buffer; film = eyes = None; os.nice(15 if 'calm' in sys.argv else 3)      # behind the film; what takes a while also behind the pictures
    def answer(j, data=b''): say.write(json.dumps(dict(j, bytes=len(data)) if data else j).encode() + b'\n' + data); say.flush()
    try: load()
    except (OSError, AttributeError) as e: answer({'gone': str(e)[:200]}); return
    answer({'ok': True})
    for line in ask:
        try:
            q = json.loads(line)
            if q['do'] in ('picture', 'scene'):
                key = (q['url'], q.get('w', 320 if q['do'] == 'picture' else 1280), q.get('hdr') or '')
                if not film or film.key != key:
                    if film: film.close()
                    film = Film(*key)
            if q['do'] in ('faces', 'scene') and not eyes: eyes = Eyes(q['models'])
            if q['do'] == 'picture':
                x = film.picture(q['t']); answer({'ok': True, 'at': round(film.at, 3)}, jpeg(x))
            elif q['do'] == 'scene':
                at, found = scene(film, eyes, q['from'], q['to'], q.get('most', 6)); answer({'ok': True, 'at': at, 'found': found})
            elif q['do'] == 'faces':
                found = []
                for f in q['files']:
                    x = eyes.cv.imread(f); found.append(eyes.look(x) if x is not None else [])
                answer({'ok': True, 'found': found})
            elif q['do'] == 'quiet': answer({'ok': True, 'quiet': quiet(q['url'], q['from'], q['to'], q['detector'])})
            else: answer({'error': 'what?'})
        except Exception as e: answer({'error': '%s: %s' % (type(e).__name__, str(e)[:200])})


if __name__ == '__main__':
    if sys.argv[1:] == ['sound']:
        try: load(); sound(json.loads(sys.stdin.readline()))
        except (OSError, RuntimeError, AttributeError, StopIteration, IndexError) as e: sys.stderr.write(json.dumps({'error': '%s: %s' % (type(e).__name__, str(e)[:200])}) + '\n'); sys.exit(1)
    else: main()
