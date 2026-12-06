# -*- coding: utf-8 -*-
"""SWF/SSF -> FLA (XFL empaquetado). Formas, sprites, bitmaps y linea de tiempo principal."""
import os, sys, struct, zlib, time, zipfile, collections
from xml.sax.saxutils import escape
import swfparse as S
import bitmaps as B

BLEND = {2: "layer", 3: "multiply", 4: "screen", 5: "lighten", 6: "darken", 7: "difference", 8: "add", 9: "subtract",
         10: "invert", 11: "alpha", 12: "erase", 13: "overlay", 14: "hardlight"}
def q(s): return escape(str(s), {'"': "&quot;"})
def num(x):
    s = "%.12g" % x
    return "0" if s == "-0" else s
def col(c): return "#%02X%02X%02X" % (c[0], c[1], c[2])

# ---------------------------------------------------------------- colocacion de objetos
def skip_filters(r):
    n = r.u8()
    for _ in range(n):
        f = r.u8()
        if f == 0: r.p += 23
        elif f == 1: r.p += 9
        elif f == 2: r.p += 15
        elif f == 3: r.p += 27
        elif f in (4, 7): k = r.u8(); r.p += 5 * k + 19
        elif f == 5: mx = r.u8(); my = r.u8(); r.p += 8 + 4 * mx * my + 4 + 1
        elif f == 6: r.p += 80
        else: raise ValueError("filtro %d" % f)

def parse_place(code, d):
    r = S.Bits(d, 0)
    o = {"move": False, "char": None, "matrix": None, "cx": None, "name": None, "clip": None, "blend": None, "filters": False}
    if code == 4:
        o["char"] = r.u16(); o["depth"] = r.u16(); o["matrix"] = S.matrix(r)
        if r.p < len(d): o["cx"] = S.cxform(r, False)
        return o
    fl = r.u8(); fl2 = r.u8() if code == 70 else 0
    o["depth"] = r.u16(); o["move"] = bool(fl & 1)
    if code == 70 and (fl2 & 0x08 or (fl2 & 0x10 and fl & 2)): r.cstr()
    if fl & 2: o["char"] = r.u16()
    if fl & 4: o["matrix"] = S.matrix(r)
    if fl & 8: o["cx"] = S.cxform(r, True)
    if fl & 0x10: r.u16()
    if fl & 0x20: o["name"] = r.cstr()
    if fl & 0x40: o["clip"] = r.u16()
    if code == 70:
        if fl2 & 1: skip_filters(r); o["filters"] = True
        if fl2 & 2: o["blend"] = r.u8()
    return o

IDENT = {"a": 1.0, "b": 0.0, "c": 0.0, "d": 1.0, "tx": 0, "ty": 0}
def timeline(body, tag_iter):
    """-> (fotogramas, estadisticas). Fotograma = {'labels': [...], 'objs': {profundidad: estado}}"""
    frames = []; disp = {}; labels = []; stats = collections.Counter()
    for code, p, l in tag_iter:
        d = body[p:p+l]
        if code in (4, 26, 70):
            o = parse_place(code, d); dp = o["depth"]; cur = disp.get(dp)
            if o["char"] is not None:
                keep = cur is not None and o["move"]
                disp[dp] = {"char": o["char"], "matrix": o["matrix"] or (cur["matrix"] if keep else IDENT),
                            "cx": o["cx"] if o["cx"] is not None else (cur["cx"] if keep else None),
                            "name": o["name"] if o["name"] is not None else (cur["name"] if keep else None),
                            "blend": o["blend"] if o["blend"] is not None else (cur["blend"] if keep else None)}
            elif cur is not None:
                new = dict(cur)
                for k in ("matrix", "cx", "name", "blend"):
                    if o[k] is not None: new[k] = o[k]
                disp[dp] = new
            if o["filters"]: stats["filtros_omitidos"] += 1
            if o["clip"] is not None: stats["mascaras_omitidas"] += 1
        elif code == 28: disp.pop(struct.unpack_from("<H", d, 0)[0], None)
        elif code == 5: disp.pop(struct.unpack_from("<HH", d, 0)[1], None)
        elif code == 43: labels.append(d[:d.index(b"\0")].decode("utf-8", "replace"))
        elif code == 1: frames.append({"labels": labels, "objs": dict(disp)}); labels = []
    return frames, stats

# ---------------------------------------------------------------- XML de matrices y color
def matrix_xml(m, ind):
    a = []
    if abs(m["a"] - 1) > 1e-12: a.append('a="%s"' % num(m["a"]))
    if abs(m["b"]) > 1e-12: a.append('b="%s"' % num(m["b"]))
    if abs(m["c"]) > 1e-12: a.append('c="%s"' % num(m["c"]))
    if abs(m["d"] - 1) > 1e-12: a.append('d="%s"' % num(m["d"]))
    if m["tx"]: a.append('tx="%s"' % num(m["tx"] / 20.0))
    if m["ty"]: a.append('ty="%s"' % num(m["ty"] / 20.0))
    return ind + "<matrix>\n" + ind + "  <Matrix %s/>\n" % " ".join(a) + ind + "</matrix>\n"

def color_xml(cx, ind):
    mul, add = cx["mul"], cx["add"]; a = []
    for nm, i in (("alpha", 3), ("red", 0), ("green", 1), ("blue", 2)):
        if mul[i] != 256: a.append('%sMultiplier="%s"' % (nm, num(mul[i] / 256.0)))
    for nm, i in (("alpha", 3), ("red", 0), ("green", 1), ("blue", 2)):
        if add[i]: a.append('%sOffset="%s"' % (nm, num(add[i])))
    if not a: return ""
    return ind + "<color>\n" + ind + "  <Color %s/>\n" % " ".join(a) + ind + "</color>\n"

# ---------------------------------------------------------------- formas
def fill_xml(i, f, bitmaps):
    t = f["type"]; P = "                    "
    if t == 0:
        c = f["color"]; al = "" if c[3] == 255 else ' alpha="%s"' % num(c[3] / 255.0)
        return P + '<FillStyle index="%d">\n' % i + P + '  <SolidColor color="%s"%s/>\n' % (col(c), al) + P + "</FillStyle>\n"
    if 0x40 <= t <= 0x43:
        if f["bitmap"] not in bitmaps:
            return P + '<FillStyle index="%d">\n' % i + P + '  <SolidColor color="#808080"/>\n' + P + "</FillStyle>\n"
        clip = ' bitmapIsClipped="true"' if t in (0x41, 0x43) else ""
        return (P + '<FillStyle index="%d">\n' % i + P + '  <BitmapFill bitmapPath="Images/Image %d"%s>\n' % (f["bitmap"], clip)
                + matrix_xml(f["matrix"], P + "    ") + P + "  </BitmapFill>\n" + P + "</FillStyle>\n")
    g = f["grad"]; tag = "LinearGradient" if t == 0x10 else "RadialGradient"; at = ""
    if g["spread"] == 1: at += ' spreadMethod="reflect"'
    elif g["spread"] == 2: at += ' spreadMethod="repeat"'
    if g["interp"] == 1: at += ' interpolationMethod="linearRGB"'
    if t == 0x13 and abs(f.get("focal", 0)) > 1e-9: at += ' focalPointRatio="%s"' % num(f["focal"])
    s = P + '<FillStyle index="%d">\n' % i + P + "  <%s%s>\n" % (tag, at) + matrix_xml(f["matrix"], P + "    ")
    for ratio, c in g["stops"]:
        al = "" if c[3] == 255 else ' alpha="%s"' % num(c[3] / 255.0)
        s += P + '    <GradientEntry ratio="%s" color="%s"%s/>\n' % (num(ratio / 255.0), col(c), al)
    return s + P + "  </%s>\n" % tag + P + "</FillStyle>\n"

def stroke_xml(i, ls):
    c = ls.get("color")
    if c is None:
        st = ls.get("fill", {}).get("grad", {}).get("stops"); c = st[0][1] if st else (0, 0, 0, 255)
    al = "" if c[3] == 255 else ' alpha="%s"' % num(c[3] / 255.0)
    P = "                    "
    return (P + '<StrokeStyle index="%d">\n' % i + P + '  <SolidStroke scaleMode="normal" weight="%s">\n' % num(max(ls["w"], 1) / 20.0)
            + P + "    <fill>\n" + P + '      <SolidColor color="%s"%s/>\n' % (col(c), al) + P + "    </fill>\n" + P + "  </SolidStroke>\n" + P + "</StrokeStyle>\n")

def shape_symbol(sid, sh, bitmaps, itemid, now):
    fills = "".join(fill_xml(i, f, bitmaps) for i, f in enumerate(sh["fills"], 1))
    strokes = "".join(stroke_xml(i, l) for i, l in enumerate(sh["lines"], 1))
    edges = ""
    for (x0, y0, cx, cy, x1, y1, f0, f1, ln) in sh["edges"]:
        at = ""
        if f0: at += ' fillStyle0="%d"' % f0
        if f1: at += ' fillStyle1="%d"' % f1
        if ln: at += ' strokeStyle="%d"' % ln
        seg = "!%d %d|%d %d" % (x0, y0, x1, y1) if cx is None else "!%d %d[%d %d %d %d" % (x0, y0, cx, cy, x1, y1)
        edges += '                    <Edge%s edges="%s"/>\n' % (at, seg)
    return ('<DOMSymbolItem xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns="http://ns.adobe.com/xfl/2008/" name="Shapes/Shape %d" itemID="%s" symbolType="graphic" lastModified="%d">\n'
            '  <timeline>\n    <DOMTimeline name="Shape %d">\n      <layers>\n        <DOMLayer name="Shape Sublayer 1" color="#4F80FF">\n          <frames>\n'
            '            <DOMFrame index="0" keyMode="8704">\n              <elements>\n                <DOMShape isFloating="true">\n' % (sid, itemid, now, sid)
            + ("                  <fills>\n" + fills + "                  </fills>\n" if fills else "")
            + ("                  <strokes>\n" + strokes + "                  </strokes>\n" if strokes else "")
            + "                  <edges>\n" + edges + "                  </edges>\n"
            + "                </DOMShape>\n              </elements>\n            </DOMFrame>\n          </frames>\n        </DOMLayer>\n      </layers>\n    </DOMTimeline>\n  </timeline>\n</DOMSymbolItem>\n")

# ---------------------------------------------------------------- capas y fotogramas
def key(o):
    m = o["matrix"]; cx = o["cx"]
    return (o["char"], (m["a"], m["b"], m["c"], m["d"], m["tx"], m["ty"]), (tuple(cx["mul"]), tuple(cx["add"])) if cx else None, o["name"], o["blend"])

def _vacio(ind0, i, dur):
    return ind0 + '    <DOMFrame index="%d"%s keyMode="8704">\n%s      <elements/>\n%s    </DOMFrame>\n' % (i, ' duration="%d"' % dur if dur > 1 else "", ind0, ind0)

def layers_xml(frames, kinds, miss, ind0="        "):
    n = len(frames); out = []
    lab = [(i, f["labels"]) for i, f in enumerate(frames) if f["labels"]]
    if lab:
        s = ind0 + '<DOMLayer name="Labels Layer" color="#4F80FF">\n' + ind0 + "  <frames>\n"; pos = 0
        for i, ls in lab:
            if i > pos: s += _vacio(ind0, pos, i - pos)
            s += ind0 + '    <DOMFrame index="%d" name="%s" labelType="name" keyMode="8704">\n%s      <elements/>\n%s    </DOMFrame>\n' % (i, q(ls[0]), ind0, ind0)
            pos = i + 1
        if pos < n: s += _vacio(ind0, pos, n - pos)
        out.append(s + ind0 + "  </frames>\n" + ind0 + "</DOMLayer>\n")
    for dp in sorted({d for f in frames for d in f["objs"]}, reverse=True):
        states = [f["objs"].get(dp) for f in frames]
        ks = [key(s) if s and kinds.get(s["char"]) else None for s in states]
        for s in states:
            if s and not kinds.get(s["char"]): miss[s["char"]] += 1
        if all(k is None for k in ks): continue
        s = ind0 + '<DOMLayer name="Layer %d" color="#4F80FF">\n' % dp + ind0 + "  <frames>\n"; i = 0
        while i < n:
            j = i + 1
            while j < n and ks[j] == ks[i]: j += 1
            if ks[i] is None: s += _vacio(ind0, i, j - i)
            else:
                o = states[i]; kind = kinds[o["char"]]; I = ind0 + "          "
                at = 'libraryItemName="%s"' % (("Sprites/Sprite %d" if kind == "sprite" else "Shapes/Shape %d") % o["char"])
                if kind == "shape": at += ' symbolType="graphic" loop="single frame"'
                if o["name"] and kind == "sprite": at += ' name="%s"' % q(o["name"])
                if o["blend"] in BLEND and kind == "sprite": at += ' blendMode="%s"' % BLEND[o["blend"]]
                s += (ind0 + '    <DOMFrame index="%d"%s keyMode="8704">\n%s      <elements>\n%s        <DOMSymbolInstance %s>\n' % (i, ' duration="%d"' % (j - i) if j - i > 1 else "", ind0, ind0, at)
                      + matrix_xml(o["matrix"], I) + I + "<transformationPoint>\n" + I + "  <Point/>\n" + I + "</transformationPoint>\n"
                      + (color_xml(o["cx"], I) if o["cx"] else "") + ind0 + "        </DOMSymbolInstance>\n" + ind0 + "      </elements>\n" + ind0 + "    </DOMFrame>\n")
            i = j
        out.append(s + ind0 + "  </frames>\n" + ind0 + "</DOMLayer>\n")
    if not out:
        out.append(ind0 + '<DOMLayer name="Layer 1" color="#4F80FF">\n' + ind0 + "  <frames>\n" + _vacio(ind0, 0, n) + ind0 + "  </frames>\n" + ind0 + "</DOMLayer>\n")
    return "".join(out)

def sprite_symbol(sid, frames, kinds, link, itemid, now, miss):
    lk = ""
    if link: lk = ' linkageExportForAS="true" linkageExportForRS="true" linkageIdentifier="%s" linkageClassName="%s"' % (q(link), q(link))
    return ('<DOMSymbolItem xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns="http://ns.adobe.com/xfl/2008/" name="Sprites/Sprite %d" itemID="%s"%s lastModified="%d">\n'
            '  <timeline>\n    <DOMTimeline name="Sprite %d">\n      <layers>\n' % (sid, itemid, lk, now, sid)
            + layers_xml(frames, kinds, miss) + "      </layers>\n    </DOMTimeline>\n  </timeline>\n</DOMSymbolItem>\n")

# ---------------------------------------------------------------- documento y empaquetado
ROOT_TMPL = ('<DOMDocument xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns="http://ns.adobe.com/xfl/2008/" backgroundColor="%s" gridColor="#C0C0C0" guidesColor="#000000" '
             'width="%d" height="%d" frameRate="%s" currentTimeline="1" xflVersion="23.0" creatorInfo="Adobe Animate" platform="Windows" versionInfo="Saved by Animate Windows 24.0 build 19" '
             'majorVersion="24" buildNumber="19" gridSpacingX="18" gridSpacingY="18" gridSnapAccuracy="Can be distant" guidesSnapAccuracy="Can be distant" guidesSnapTo="false" guidesVisible="false" '
             'snapAlignBorderSpacing="18" snapAlignHorizontalSpacing="10" snapAlignVerticalSpacing="10" objectsSnapTo="false" vanishingPoint3DX="%d" vanishingPoint3DY="%d" useCarbonLineSpacing="true" '
             'nextSceneIdentifier="2" playOptionsPlayLoop="false" playOptionsPlayPages="false" playOptionsPlayFrameActions="false" filetypeGUID="DD0DDBBF-5BEF-45B2-9F24-A3048D2A676F" fileGUID="%s">\n')

def leer_zip_flojo(path):
    """Lee un .fla aunque su directorio central este mal formado (como tu piccolo.fla)."""
    d = open(path, "rb").read(); pos = 0; out = {}
    while d[pos:pos+4] == b"PK\x03\x04":
        ver, fl, met, tm, dt, crc, cs, us, nl, el = struct.unpack_from("<HHHHHIIIHH", d, pos + 4)
        nombre = d[pos+30:pos+30+nl].decode("utf-8", "replace").replace("\\", "/"); ini = pos + 30 + nl + el
        datos = d[ini:ini+cs]; pos = ini + cs
        if nombre.endswith("/"): continue
        out[nombre] = datos if met == 0 else zlib.decompress(datos, -15)
    return out

def exportar(swf_path, destino, nombre=None, ref_fla=None, carpeta_xfl=False, log=print):
    import uuid
    t0 = time.time(); now = int(t0)
    nombre = nombre or os.path.splitext(os.path.basename(swf_path))[0]
    ver, body, ini, fps, nfr = S.load_swf(swf_path)
    xmin, ymin, xmax, ymax = S.rect(S.Bits(body, 0)); W = (xmax - xmin) // 20; H = (ymax - ymin) // 20
    top = list(S.tags(body, ini))
    bitmaps = {}; shapes = {}; sprites = {}; link = {}; bg = (51, 51, 51); skipped = collections.Counter(); err = []
    for code, p, l in top:
        d = body[p:p+l]
        if code in (20, 36):
            try: cid, w, h, filas = B.decode_lossless(code, d); bitmaps[cid] = ("lossless", w, h, filas)
            except Exception as e: err.append("bitmap %d: %s" % (struct.unpack_from("<H", d, 0)[0], e))
        elif code in (35, 90):
            try: cid, w, h, filas = B.decode_jpeg3(code, d); bitmaps[cid] = ("lossless", w, h, filas)
            except ImportError: skipped["bitmaps JPEG con alfa (instala Pillow: pip install pillow)"] += 1
            except Exception as e: err.append("bitmap %d: %s" % (struct.unpack_from("<H", d, 0)[0], e))
        elif code == 21:
            cid = struct.unpack_from("<H", d, 0)[0]; j = B.jpeg_clean(d[2:]); w, h = B.jpeg_size(j); bitmaps[cid] = ("jpeg", w, h, j)
        elif code == 6: skipped["bitmaps JPEG antiguos (DefineBits)"] += 1
        elif code in (2, 22, 32, 83):
            try: s = S.shape(code, d); shapes[s["id"]] = s
            except Exception as e: err.append("forma %d: %s" % (struct.unpack_from("<H", d, 0)[0], e))
        elif code == 39: sprites[struct.unpack_from("<H", d, 0)[0]] = (p + 4, p + l)
        elif code == 76:
            n = struct.unpack_from("<H", d, 0)[0]; q2 = 2
            for _ in range(n):
                i = struct.unpack_from("<H", d, q2)[0]; q2 += 2; e = d.index(b"\0", q2); link[i] = d[q2:e].decode("utf-8", "replace"); q2 = e + 1
        elif code == 9: bg = (d[0], d[1], d[2])
        elif code in (46, 84): skipped["morphs"] += 1
        elif code in (11, 33, 37): skipped["textos"] += 1
        elif code in (10, 48, 75, 91): skipped["fuentes"] += 1
        elif code == 14: skipped["sonidos (se importan aparte)"] += 1
        elif code in (7, 34): skipped["botones"] += 1
    kinds = {i: "shape" for i in shapes}; kinds.update({i: "sprite" for i in sprites})
    log("Leidos: %d bitmaps, %d formas, %d sprites" % (len(bitmaps), len(shapes), len(sprites)))
    counter = [0x400]
    def new_id():
        counter[0] += 1; return "%08x-%08x" % (now & 0xFFFFFFFF, counter[0])
    files = {}; miss = collections.Counter(); stats = collections.Counter(); media = []; includes = []
    for cid in sorted(bitmaps):
        kind, w, h, data = bitmaps[cid]; dat = "M %d %d.dat" % (cid, now)
        files["bin/" + dat] = B.dat_truecolor(w, h, data) if kind == "lossless" else B.dat_jpeg(data)
        lk = ""
        if cid in link: lk = ' linkageExportForAS="true" linkageExportForRS="true" linkageIdentifier="%s" linkageClassName="%s"' % (q(link[cid]), q(link[cid]))
        jp = kind == "jpeg"
        media.append('          <DOMBitmapItem name="Images/Image %d" itemID="%s"%s sourceLastImported="%d" useImportedJPEGData="%s" compressionType="%s" originalCompressionType="%s" quality="50" href="Images/Image %d" bitmapDataHRef="%s" frameRight="%d" frameBottom="%d"/>\n'
                     % (cid, new_id(), lk, now, "true" if jp else "false", "photo" if jp else "lossless", "photo" if jp else "lossless", cid, dat, w * 20, h * 20))
    for sid in sorted(shapes):
        it = new_id(); files["LIBRARY/Shapes/Shape %d.xml" % sid] = shape_symbol(sid, shapes[sid], bitmaps, it, now).encode("utf-8")
        includes.append('          <Include href="Shapes/Shape %d.xml" itemIcon="1" loadImmediate="false" itemID="%s" lastModified="%d"/>\n' % (sid, it, now))
    for sid in sorted(sprites):
        a, b = sprites[sid]; frames, st = timeline(body, S.tags(body, a + 4, b)); stats.update(st)
        if not frames: frames = [{"labels": [], "objs": {}}]
        it = new_id(); files["LIBRARY/Sprites/Sprite %d.xml" % sid] = sprite_symbol(sid, frames, kinds, link.get(sid), it, now, miss).encode("utf-8")
        includes.append('          <Include href="Sprites/Sprite %d.xml" itemIcon="1" loadImmediate="false" itemID="%s" lastModified="%d"/>\n' % (sid, it, now))
    mframes, st = timeline(body, iter(top)); stats.update(st)
    if not mframes: mframes = [{"labels": [], "objs": {}}]
    doc = (ROOT_TMPL % ("#%02X%02X%02X" % bg, W, H, num(fps), W // 2, H // 2, uuid.uuid4().hex.upper())
           + '     <folders>\n          <DOMFolderItem name="Images" itemID="%s" isExpanded="true"/>\n          <DOMFolderItem name="Shapes" itemID="%s"/>\n          <DOMFolderItem name="Sprites" itemID="%s"/>\n     </folders>\n' % (new_id(), new_id(), new_id())
           + "     <media>\n" + "".join(media) + "     </media>\n     <symbols>\n" + "".join(includes) + "     </symbols>\n"
           + '     <timelines>\n          <DOMTimeline name="Page 1">\n               <layers>\n' + layers_xml(mframes, kinds, miss, "                    ")
           + "               </layers>\n          </DOMTimeline>\n     </timelines>\n     <scripts/>\n     <PrinterSettings/>\n     <publishHistory/>\n</DOMDocument>")
    files["DOMDocument.xml"] = doc.encode("utf-8"); files["%s.xfl" % nombre] = b"PROXY-CS5"
    if ref_fla:
        try:
            ref = leer_zip_flojo(ref_fla); base_ref = os.path.splitext(os.path.basename(ref_fla))[0]
            for nm in ("PublishSettings.xml", "MobileSettings.xml", "META-INF/metadata.xml"):
                if nm in ref: files[nm] = ref[nm].replace(base_ref.encode(), nombre.encode())
        except Exception as e: log("Aviso: no pude leer la plantilla de ajustes (%s)" % e)
    os.makedirs(destino, exist_ok=True)
    fla = os.path.join(destino, nombre + ".fla")
    with zipfile.ZipFile(fla, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), b"application/vnd.adobe.xfl", zipfile.ZIP_STORED)
        for nm in sorted(files): z.writestr(nm, files[nm], zipfile.ZIP_DEFLATED)
    if carpeta_xfl:
        for nm, dat in files.items():
            p = os.path.join(destino, nombre + "_xfl", nm); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "wb").write(dat)
    return {"fla": fla, "tam": os.path.getsize(fla), "seg": round(time.time() - t0, 1), "bitmaps": len(bitmaps), "formas": len(shapes), "sprites": len(sprites),
            "omitido": dict(skipped), "errores": err, "sin_soporte_en_capas": dict(miss), "stats": dict(stats), "frames_principal": len(mframes)}

if __name__ == "__main__":
    import json
    a = sys.argv[1:]
    print(json.dumps(exportar(a[0], a[1], ref_fla=a[2] if len(a) > 2 else None, carpeta_xfl=True), indent=1, ensure_ascii=False))
