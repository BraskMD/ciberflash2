import struct, zlib
def chunks(d, pos):
    out = bytearray()
    while pos + 2 <= len(d):
        n = struct.unpack_from("<H", d, pos)[0]; pos += 2
        if n == 0: break
        out += d[pos:pos+n]; pos += n
    return bytes(out), pos
def leer_dat(d):
    pitch, w, h = struct.unpack_from("<HHH", d, 2)
    info = {"ver": d[1], "pitch": pitch, "w": w, "h": h, "flag": d[24]}
    if d[1] == 5:
        z, pos = chunks(d, 26); info["raw"] = zlib.decompress(z)
    elif d[1] == 3:
        n = struct.unpack_from("<H", d, 25)[0]; info["pal"] = [d[27+4*i:31+4*i] for i in range(n)]
        z, pos = chunks(d, 27 + 4*n + 1); info["raw"] = zlib.decompress(z)
    return info
