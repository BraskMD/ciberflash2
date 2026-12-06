# -*- coding: utf-8 -*-
"""Lector de SWF: etiquetas, matrices y formas (DefineShape 1-4)."""
import struct, zlib

class Bits(object):
    def __init__(s, d, p=0): s.d = d; s.p = p; s.b = 0
    def align(s):
        if s.b: s.b = 0; s.p += 1
    def u(s, n):
        v = 0
        for _ in range(n):
            v = (v << 1) | ((s.d[s.p] >> (7 - s.b)) & 1); s.b += 1
            if s.b == 8: s.b = 0; s.p += 1
        return v
    def sg(s, n):
        if n == 0: return 0
        v = s.u(n)
        return v - (1 << n) if v >> (n - 1) else v
    def u8(s): s.align(); v = s.d[s.p]; s.p += 1; return v
    def u16(s): s.align(); v = struct.unpack_from("<H", s.d, s.p)[0]; s.p += 2; return v
    def s16(s): s.align(); v = struct.unpack_from("<h", s.d, s.p)[0]; s.p += 2; return v
    def u32(s): s.align(); v = struct.unpack_from("<I", s.d, s.p)[0]; s.p += 4; return v
    def cstr(s):
        s.align(); e = s.d.index(b"\0", s.p); v = s.d[s.p:e].decode("utf-8", "replace"); s.p = e + 1; return v

def rect(r):
    n = r.u(5); xmin = r.sg(n); xmax = r.sg(n); ymin = r.sg(n); ymax = r.sg(n); r.align(); return (xmin, ymin, xmax, ymax)

def matrix(r):
    r.align(); a = d = 1.0; b = c = 0.0
    if r.u(1): n = r.u(5); a = r.sg(n) / 65536.0; d = r.sg(n) / 65536.0
    if r.u(1): n = r.u(5); b = r.sg(n) / 65536.0; c = r.sg(n) / 65536.0
    n = r.u(5); tx = r.sg(n); ty = r.sg(n); r.align()
    return {"a": a, "b": b, "c": c, "d": d, "tx": tx, "ty": ty}

def cxform(r, alpha):
    r.align(); has_add = r.u(1); has_mul = r.u(1); n = r.u(4)
    m = [256, 256, 256, 256]; a = [0, 0, 0, 0]
    if has_mul:
        v = [r.sg(n) for _ in range(4 if alpha else 3)]; m = v + ([] if alpha else [256])
    if has_add:
        v = [r.sg(n) for _ in range(4 if alpha else 3)]; a = v + ([] if alpha else [0])
    r.align(); return {"mul": m, "add": a}

def read_rgb(r, alpha): return (r.u8(), r.u8(), r.u8(), r.u8() if alpha else 255)

def gradient(r, alpha, shape4):
    r.align()
    if shape4: v = r.u8(); spread = v >> 6; interp = (v >> 4) & 3; n = v & 15
    else: spread = interp = 0; n = r.u8()
    return {"spread": spread, "interp": interp, "stops": [(r.u8(), read_rgb(r, alpha)) for _ in range(n)]}

def fill_styles(r, alpha, ext, shape4):
    n = r.u8()
    if n == 0xFF and ext: n = r.u16()
    out = []
    for _ in range(n):
        t = r.u8(); f = {"type": t}
        if t == 0x00: f["color"] = read_rgb(r, alpha)
        elif t in (0x10, 0x12, 0x13):
            f["matrix"] = matrix(r); f["grad"] = gradient(r, alpha, shape4)
            if t == 0x13: f["focal"] = r.s16() / 256.0
        elif 0x40 <= t <= 0x43: f["bitmap"] = r.u16(); f["matrix"] = matrix(r)
        else: raise ValueError("relleno desconocido 0x%02x" % t)
        out.append(f)
    return out

def line_styles(r, alpha, ext, shape4):
    n = r.u8()
    if n == 0xFF and ext: n = r.u16()
    out = []
    for _ in range(n):
        if not shape4:
            w = r.u16(); out.append({"w": w, "color": read_rgb(r, alpha)}); continue
        w = r.u16(); b = r.u8(); b2 = r.u8()
        startcap = b >> 6; join = (b >> 4) & 3; hasfill = (b >> 3) & 1; endcap = b2 & 3
        if join == 2: r.u16()
        ls = {"w": w, "join": join, "startcap": startcap, "endcap": endcap}
        if hasfill:
            t = r.u8(); f = {"type": t}
            if t == 0x00: f["color"] = read_rgb(r, True)
            elif t in (0x10, 0x12, 0x13):
                f["matrix"] = matrix(r); f["grad"] = gradient(r, True, True)
                if t == 0x13: f["focal"] = r.s16() / 256.0
            elif 0x40 <= t <= 0x43: f["bitmap"] = r.u16(); f["matrix"] = matrix(r)
            ls["fill"] = f
            if "color" in f: ls["color"] = f["color"]
        else: ls["color"] = read_rgb(r, True)
        out.append(ls)
    return out

def shape(code, d):
    """{id,bounds,fills,lines,edges:[(x0,y0,cx,cy,x1,y1,fill0,fill1,line)]}; indices de estilo ya globales (1..n)."""
    r = Bits(d, 0); sid = r.u16(); bounds = rect(r)
    shape4 = code == 83; alpha = code in (32, 83); ext = code != 2
    if shape4: rect(r); r.u8()
    fills = fill_styles(r, alpha, ext, shape4); lines = line_styles(r, alpha, ext, shape4)
    nf = r.u(4); nl = r.u(4)
    fb = lb = 0; cf0 = cf1 = cl = 0; g0 = g1 = gl = 0; x = y = 0; edges = []
    allf = list(fills); alll = list(lines)
    while True:
        if r.u(1) == 0:
            fl = r.u(5)
            if fl == 0: break
            if fl & 1: n = r.u(5); x = r.sg(n); y = r.sg(n)
            if fl & 2: cf0 = r.u(nf)
            if fl & 4: cf1 = r.u(nf)
            if fl & 8: cl = r.u(nl)
            if fl & 16:
                r.align()
                nfs = fill_styles(r, alpha, ext, shape4); nls = line_styles(r, alpha, ext, shape4)
                fb = len(allf); lb = len(alll); allf += nfs; alll += nls
                nf = r.u(4); nl = r.u(4)
            g0 = (cf0 + fb) if cf0 else 0; g1 = (cf1 + fb) if cf1 else 0; gl = (cl + lb) if cl else 0
        elif r.u(1):
            n = r.u(4) + 2
            if r.u(1): dx = r.sg(n); dy = r.sg(n)
            elif r.u(1): dx = 0; dy = r.sg(n)
            else: dx = r.sg(n); dy = 0
            edges.append((x, y, None, None, x + dx, y + dy, g0, g1, gl)); x += dx; y += dy
        else:
            n = r.u(4) + 2
            cx = x + r.sg(n); cy = y + r.sg(n); ax = cx + r.sg(n); ay = cy + r.sg(n)
            edges.append((x, y, cx, cy, ax, ay, g0, g1, gl)); x = ax; y = ay
    return {"id": sid, "bounds": bounds, "fills": allf, "lines": alll, "edges": edges}

def tags(data, start=0, end=None):
    pos = start; end = len(data) if end is None else end
    while pos < end:
        h = struct.unpack_from("<H", data, pos)[0]; pos += 2; code = h >> 6; ln = h & 0x3F
        if ln == 0x3F: ln = struct.unpack_from("<I", data, pos)[0]; pos += 4
        yield code, pos, ln
        pos += ln
        if code == 0: break

def load_swf(path):
    raw = open(path, "rb").read(); sig = raw[:3]
    if sig == b"CWS": body = zlib.decompress(raw[8:])
    elif sig == b"FWS": body = raw[8:]
    else: raise ValueError("Formato SWF no soportado (%r). Los SWF con compresion LZMA (ZWS) no estan soportados." % sig)
    r = Bits(body, 0); rect(r); p = r.p
    fps = struct.unpack_from("<H", body, p)[0] / 256.0; nframes = struct.unpack_from("<H", body, p + 2)[0]
    return raw[3], body, p + 4, fps, nframes
