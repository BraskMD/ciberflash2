# -*- coding: utf-8 -*-
import struct, zlib, io

def _premul(c, a): return (c * a) // 255      # el .dat de Animate usa floor (verificado)

def decode_lossless(code, d, has_alpha_tag=None):
    """DefineBitsLossless (20) / Lossless2 (36) -> (id, w, h, filas ARGB premultiplicado)."""
    cid, fmt, w, h = struct.unpack_from("<HBHH", d, 0)
    p = 7; alpha = code == 36
    if fmt == 3:
        n = d[p] + 1; p += 1
        raw = zlib.decompress(d[p:])
        step = 4 if alpha else 3; tabla = []
        for i in range(n):
            e = raw[i*step:(i+1)*step]
            if alpha: r, g, b, a = e; tabla.append(bytes((a, _premul(r, a), _premul(g, a), _premul(b, a))))
            else: r, g, b = e; tabla.append(bytes((255, r, g, b)))
        base = n * step; stride = (w + 3) & ~3; filas = []
        for y in range(h):
            idx = raw[base + y*stride: base + y*stride + w]
            filas.append(b"".join(tabla[i] if i < n else b"\0\0\0\0" for i in idx))
        return cid, w, h, filas
    if fmt == 5:
        raw = zlib.decompress(d[p:]); filas = []
        for y in range(h):
            row = raw[y*w*4:(y+1)*w*4]
            filas.append(bytes(row) if alpha else b"".join(b"\xff" + row[i+1:i+4] for i in range(0, len(row), 4)))
        return cid, w, h, filas
    if fmt == 4:
        raw = zlib.decompress(d[p:]); stride = ((w * 2) + 3) & ~3; filas = []
        for y in range(h):
            row = raw[y*stride:y*stride + w*2]; out = bytearray()
            for i in range(0, w*2, 2):
                v = (row[i] << 8) | row[i+1]
                out += bytes((255, ((v >> 10) & 31) * 255 // 31, ((v >> 5) & 31) * 255 // 31, (v & 31) * 255 // 31))
            filas.append(bytes(out))
        return cid, w, h, filas
    raise ValueError("formato lossless %d no soportado" % fmt)

def jpeg_clean(data):
    if data[:4] == b"\xff\xd9\xff\xd8": data = data[4:]
    return data

def jpeg_size(data):
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF: i += 1; continue
        m = data[i+1]
        if m in (0xC0, 0xC1, 0xC2): h, w = struct.unpack_from(">HH", data, i+5); return w, h
        if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7: i += 2; continue
        i += 2 + struct.unpack_from(">H", data, i+2)[0]
    raise ValueError("JPEG sin cabecera SOF")

def decode_jpeg3(code, d):
    """DefineBitsJPEG3/4: JPEG + canal alfa zlib. Necesita Pillow."""
    from PIL import Image
    cid, alpha_off = struct.unpack_from("<HI", d, 0); p = 6
    if code == 90: p += 4
    jpg = jpeg_clean(d[p:p+alpha_off]); alpha = zlib.decompress(d[p+alpha_off:])
    im = Image.open(io.BytesIO(jpg)).convert("RGB"); w, h = im.size; px = im.tobytes()
    if len(alpha) < w*h: alpha = alpha + b"\xff" * (w*h - len(alpha))
    filas = []
    for y in range(h):
        out = bytearray()
        for x in range(w):
            a = alpha[y*w+x]; i = (y*w+x)*3
            out += bytes((a, _premul(px[i], a), _premul(px[i+1], a), _premul(px[i+2], a)))
        filas.append(bytes(out))
    return cid, w, h, filas

def _chunks(z, size=2048):
    out = bytearray()
    for i in range(0, len(z), size):
        piece = z[i:i+size]; out += struct.pack("<H", len(piece)) + piece
    return bytes(out) + b"\0\0"

def dat_truecolor(w, h, filas):
    """Formato interno de Animate (bin/*.dat) para bitmaps de color completo (verificado leyendo 675 .dat reales)."""
    head = b"\x03\x05" + struct.pack("<HHH", w * 4, w, h) + b"\0\0\0\0" + struct.pack("<I", w*20) + b"\0\0\0\0" + struct.pack("<I", h*20)
    return head + b"\x01\x01" + _chunks(zlib.compress(b"".join(filas), 6))

def dat_jpeg(data): return data
