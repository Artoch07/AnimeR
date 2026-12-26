"""Autocomprobación sin red: python test_sources.py"""
# un flujo que solo existe en HLS no se ofrece (la app pasa al siguiente servidor)
import sources as _S0
for _proto, _want in (("m3u8_native", []), ("https", [("auto", "https://x/v")])):
    _ep = {}
    _S0._yt_fill({}, _ep, {"url": "https://x/v", "protocol": _proto})
    assert _ep["qualities"] == _want, (_proto, _ep)

# anilist_id: solo nombre exacto (inglés, romaji o sinónimo); un parecido no vale, juntaría temporadas distintas
from unittest.mock import patch as _patch
_media = [{"id": 2, "synonyms": ["Frieren S2"], "title": {"romaji": "Sousou no Frieren 2nd Season", "english": "Frieren Season 2"}}]
with _patch("sources.fetch") as _f:
    _f.return_value.json.return_value = {"data": {"Page": {"media": _media}}}
    import sources as _S
    assert _S.anilist_id({}, "frieren season 2") == 2
    assert _S.anilist_id({}, "Frieren S2") == 2
    assert _S.anilist_id({}, "Sousou no Frieren") == 0

import os
import sys
from pathlib import Path
import sources as S

A = ["mp4upload.com", "youtube.com"]
S.check_url("https://mp4upload.com/x", A)
S.check_url("https://a4.mp4upload.com/a.mp4", A)
for bad in ("http://mp4upload.com/x", "https://evilmp4upload.com/x", "https://mp4upload.com.evil.com/x", "https://mp4upload.com@evil.com/x", "file:///etc/passwd", "https://archive.org/details/x"):
    try:
        S.check_url(bad, A)
        raise SystemExit(f"FALLO: permitió {bad}")
    except S.Blocked:
        pass
assert sorted(["ep10", "ep2", "ep1"], key=S.natural_key) == ["ep1", "ep2", "ep10"]
pg = S._Page()
pg.feed(open("ejemplo.html", encoding="utf-8").read())
ep = {}
S._html_fill(ep, pg, "https://192.168.1.5:8000/ep1.html")
assert ep["qualities"][0][1] == "https://ip-otro-pc:8000/serie/ep01.mp4", ep
assert pg.tabs == ["1080p (Original)", "720p (Ligero)"] and pg.links == [], (pg.tabs, pg.links)
ad = S._Page()
ad.feed('<video src="https://ads.x/a.mp4"></video><div class="marco-video"><div><video src="v.mp4"></video></div></div><source src="https://ads.x/b.mp4">')
assert ad.videos == ["v.mp4"], ad.videos
dl = S._Page()
dl.feed('<a href="/d/ep1.mkv">1080p</a><a href="https://ads.x/z.mp4">ad</a><a href="/lista">x</a>')
e2 = {}
S._html_fill(e2, dl, "https://h.com/ep")
assert e2["qualities"] == [("1080p", "https://h.com/d/ep1.mkv")] and e2["dl"], e2
em = S._Page()
em.feed('<div id="player"><iframe src="https://www.mp4upload.com/embed-x.html?autostart=true"></iframe></div><iframe src="https://ads.x/f"></iframe>')
assert em.embeds == ["https://www.mp4upload.com/embed-x.html?autostart=true"], em.embeds
wp = S._Page()
wp.feed(open("ejemplo_watch.html", encoding="utf-8").read())
w = {}
S._html_fill(w, wp, "https://h.com/watch/x/ep-1")
assert w["qualities"] == [("Subtitulado · MP4Upload", "https://www.mp4upload.com/embed-abc.html"), ("Latino (doblado) · MP4Upload", "https://www.mp4upload.com/embed-def.html")] and not w["dl"], w
assert wp.eps == [("Episodio 1", "/watch/x/ep-1"), ("Episodio 2", "/watch/x/ep-2")], wp.eps
fm = S._Page()
fm.feed('<form action="/auth/login" method="POST"><input name="username" type="text"></form><form action="/filter"><input name="keyword" type="text"></form>')
assert fm.search == ("/filter", "keyword"), fm.search
_t = S._text
S._text = lambda st, url, params=None: '{"@type":"ListItem","position":1,"url":"https:\\/\\/h.com\\/anime\\/x","name":"Tiger \\u0026 Bunny"},{"@type":"ListItem","position":2,"url":"https://evil.com/a","name":"No"},{"@type":"ListItem","position":1,"name":"Inicio","item":"https://h.com/home"}'
r = S.search({}, "https://h.com/filter", "keyword", "x")
assert r == [{"title": "Tiger & Bunny", "qualities": None, "subs": [], "open": "https://h.com/anime/x"}] and r.search == ("https://h.com/filter", "keyword")
_a = S.alt_titles
S.alt_titles = lambda st, q: ["Ore dake Level Up na Ken", "Solo Leveling"]
S._text = lambda st, url, params=None: ('{"@type":"ListItem","position":1,"url":"https://h.com/anime/solo","name":"Solo"}' if params["keyword"] == "Ore dake Level Up na Ken" else "")
r = S.search({}, "https://h.com/filter", "keyword", "leveling")  # «leveling» no da nada, el nombre alternativo sí
assert [e["open"] for e in r] == ["https://h.com/anime/solo"] and r.search == ("https://h.com/filter", "keyword"), r
S.alt_titles = _a
S._text = _t
# --- allowlist: sufijos públicos y DNS ---
assert S.valid_domain("youtube.com") and S.valid_domain("192.168.1.5") and not any(S.valid_domain(d) for d in ("com", "ba", "co.uk", "x_y.com", "a b.com"))
try:
    S.check_url("https://evil.com/x", ["com"])
    raise SystemExit("FALLO: 'com' en la allowlist dejó pasar todo")
except S.Blocked:
    pass
_g = S.socket.getaddrinfo
S.socket.getaddrinfo = lambda h, p: [(2, 1, 6, "", ("127.0.0.1", 0))]
try:
    S._check_dns("https://youtube.com/x", "")
    raise SystemExit("FALLO: dejó pasar un dominio que resuelve a 127.0.0.1")
except S.Blocked:
    pass
S._check_dns("https://192.168.1.5/x", "")  # IP literal autorizada por la allowlist
S.socket.getaddrinfo = _g
# --- sin ffprobe no se baja nada ---
with _patch.object(S.shutil, "which", return_value=None), _patch.object(S, "fetch") as _f:
    for _call in (lambda: S.save({}, {}), lambda: S.download({}, "https://x/a.mp4", "nada")):
        try:
            _call()
        except S.Blocked as e:
            assert "ffprobe" in str(e)
        else:
            raise SystemExit("FALLO: descargó sin ffprobe")
    assert not _f.called, "FALLO: pidió datos sin ffprobe"

# --- instalar ffmpeg: solo si la suma coincide ---
import hashlib as _hl
import io as _io
import zipfile as _zf
import tempfile
from pathlib import Path
import sources as S
_b = _io.BytesIO()
with _zf.ZipFile(_b, "w") as _z:
    for _n in ("p/bin/ffmpeg.exe", "p/bin/ffprobe.exe", "p/bin/ffplay.exe", "p/bin/a.dll", "p/LICENSE.txt", "p/doc/x.html"):
        _z.writestr(_n, "x")


class _Zip:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def iter_content(self, n):
        return [_b.getvalue()]


with tempfile.TemporaryDirectory() as _d, _patch.object(S.config, "DIR", Path(_d)), _patch.object(S, "fetch", return_value=_Zip()):
    try:
        S.install_ffmpeg({})
    except S.Blocked:
        assert not list(Path(_d).iterdir()), "FALLO: quedaron restos"
    else:
        raise SystemExit("FALLO: aceptó un ffmpeg con otra suma")
    with _patch.object(S, "FFMPEG_SHA", _hl.sha256(_b.getvalue()).hexdigest()):
        S.install_ffmpeg({})
    assert sorted(p.name for p in (Path(_d) / "ffmpeg").iterdir()) == ["LICENSE.txt", "a.dll", "ffmpeg.exe", "ffprobe.exe"], "FALLO: contenido de ffmpeg"

# --- verificación de vídeo (ffprobe) ---
import os, shutil, subprocess, tempfile
# descarga cortada: el trozo se queda y la siguiente pide solo lo que falta
def resume_check():
    import config
    from pathlib import Path
    class R:
        def __init__(self, data, code, headers):
            self.data, self.status_code, self.headers, self.url = data, code, headers, "https://h.com/v.mp4"
        def iter_content(self, n):
            yield self.data
        def close(self):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *a):
            pass
    whole = b"\0\0\0\x18ftypmp42" + b"x" * 100
    asked = []
    def fake(st, url, headers=None, **k):
        asked.append((headers or {}).get("Range"))
        if headers:
            have = int(headers["Range"][6:-1])
            return R(whole[have:], 206, {"Content-Range": f"bytes {have}-{len(whole) - 1}/{len(whole)}"})
        return R(whole[:40], 200, {"Content-Length": str(len(whole))})
    old = S.fetch, S.verify_media, config.DOWNLOADS
    S.fetch, S.verify_media, config.DOWNLOADS = fake, lambda *a: None, Path(tempfile.mkdtemp())
    st, stem = {"max_file_gb": 1, "max_total_gb": 1, "allowlist": []}, config.DOWNLOADS / "ep"
    try:
        try:
            S.download(st, "https://h.com/v.mp4", stem)
            raise AssertionError("debió fallar")
        except S.Blocked:
            pass
        assert S.part_files(stem)[0].stat().st_size == 40
        out = S.download(st, "https://h.com/v.mp4", stem)
        assert Path(out).read_bytes() == whole and asked == [None, "bytes=40-"] and not any(p.exists() for p in S.part_files(stem))
    finally:
        S.fetch, S.verify_media, config.DOWNLOADS = old


resume_check()


def fallback_check():
    real = S.prepare
    def fake(st, ep, i=0, pref=None):
        ep["qualities"] = [("A", "u"), ("B", "v")]
        if i == 0 or ep.get("all"):
            raise ValueError("404")
        return "ok"
    S.prepare = fake
    try:
        assert S._prepare_any({}, {}) == "ok"
        try:
            S._prepare_any({}, {"all": True})
            raise AssertionError("debió fallar")
        except ValueError as e:
            assert "A: 404" in str(e) and "B: 404" in str(e)
    finally:
        S.prepare = real


fallback_check()


def mega_check():
    import base64, config, json
    from pathlib import Path
    from Cryptodome.Cipher import AES
    key = bytes(range(32))
    aes = bytes(a ^ b for a, b in zip(key[:16], key[16:]))
    whole = b"\0\0\0\x18ftypmp42" + bytes(range(256)) * 3
    enc = AES.new(aes, AES.MODE_CTR, nonce=b"", initial_value=int.from_bytes(key[16:24], "big") << 64).encrypt(whole)
    attrs = b"MEGA" + json.dumps({"n": "v.mp4"}).encode()
    at = AES.new(aes, AES.MODE_CBC, bytes(16)).encrypt(attrs + bytes(-len(attrs) % 16))
    b64 = lambda b: base64.urlsafe_b64encode(b).decode().rstrip("=")
    class R:
        def __init__(self, data=b"", code=200, headers={}, body=None):
            self.data, self.status_code, self.headers, self.body, self.url = data, code, headers, body, "https://x.userstorage.mega.co.nz/dl/abc"
        def iter_content(self, n):
            yield self.data
        def json(self):
            return self.body
        def close(self):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *a):
            pass
    cut = [True]
    def fake(st, url, headers=None, json=None, **k):
        if json:
            return R(body=[{"g": "https://x.userstorage.mega.co.nz/dl/abc", "at": b64(at)}])
        if headers:
            have = int(headers["Range"][6:-1])
            return R(enc[have:], 206, {"Content-Range": f"bytes {have}-{len(enc) - 1}/{len(enc)}"})
        return R(enc[:37] if cut else enc, 200, {"Content-Length": str(len(enc))})  # 37: corte que no cae en bloque
    old = S.fetch, S.verify_media, config.DOWNLOADS
    S.fetch, S.verify_media, config.DOWNLOADS = fake, lambda *a: None, Path(tempfile.mkdtemp())
    st, stem, link = {"max_file_gb": 1, "max_total_gb": 1, "allowlist": []}, config.DOWNLOADS / "ep", "https://mega.nz/file/AbCd#" + b64(key)
    try:
        try:
            S.mega_download(st, link, stem)
            raise AssertionError("debió cortarse")
        except S.Blocked:
            pass
        cut.clear()
        assert Path(S.mega_download(st, link, stem)).read_bytes() == whole
        page = type("P", (), {"videos": [], "tabs": [], "files": [], "dls": [], "text": 'downloads:{DUB:[{server:"Mega",url:"https://mega.nz/file/d#k"}],SUB:[{server:"1Fichier",url:"u"},{server:"Mega",url:"https://mega.nz/file/s#k"}]}},uses:'})()
        ep = {}
        S._html_fill(ep, page, "https://animeav1.com/media/x/1")
        assert ep["mega"] == [("DUB", "https://mega.nz/file/d#k"), ("SUB", "https://mega.nz/file/s#k")], ep["mega"]
    finally:
        S.fetch, S.verify_media, config.DOWNLOADS = old


mega_check()


def hls_check():
    import config
    from pathlib import Path
    ident = "a" * 32
    listing = '#EXTM3U\n#EXT-X-MAP:URI="https://player.zilla-networks.com/segs/x/init.html"\n#EXTINF:1,\nhttps://player.zilla-networks.com/segs/x/0.html\n#EXTINF:1,\nhttps://player.zilla-networks.com/segs/x/1.html\n'
    class R:
        def __init__(self, data):
            import io
            buf = io.BytesIO(data)
            self.raw = type("Raw", (), {"read": lambda _, n, decode_content=True: buf.read(n)})()
        def __enter__(self):
            return self
        def __exit__(self, *a):
            pass
    broken, asked = [True], []
    def fake(st, url, headers=None, **k):
        assert headers == {"Sec-Fetch-Site": "same-origin"}
        name = url.rsplit("/", 1)[1]
        asked.append(name)
        if name == "1.html" and broken:
            raise S.requests.ConnectionError("corte")
        return R(listing.encode() if name == ident else name.encode())
    old = S.fetch, S.verify_media, config.DOWNLOADS, S.mega_download, S._remux
    S.fetch, S.verify_media, config.DOWNLOADS = fake, lambda *a: None, Path(tempfile.mkdtemp())
    st, stem = {"max_file_gb": 1, "max_total_gb": 1, "allowlist": [], "pref_q": ""}, config.DOWNLOADS / "ep"
    ep = {"hls": [("SUB", f"https://player.zilla-networks.com/play/{ident}")], "mega": [("SUB", "https://mega.nz/file/a#b")]}
    def no_mega(*a, **k):
        raise S.Blocked("Mega no entrega el archivo")
    S.mega_download, S._remux = no_mega, lambda p: None
    try:
        try:
            S._fallback(st, ep, stem, None, None, [])
            raise AssertionError("debió cortarse")
        except S.requests.ConnectionError:
            pass
        broken.clear(); asked.clear()
        out = S._fallback(st, ep, stem, None, None, [])
        assert Path(out).read_bytes() == b"init.html0.html1.html" and asked == [ident, "1.html"], asked
        assert [a[0] for a in S.alternatives(st, ep)] == ["Mega", "HLS"]
    finally:
        S.fetch, S.verify_media, config.DOWNLOADS, S.mega_download, S._remux = old


hls_check()
if shutil.which("ffmpeg") and shutil.which("ffprobe"):
    d = tempfile.mkdtemp()
    ok = os.path.join(d, "ok.mp4")
    subprocess.run(["ffmpeg", "-v", "quiet", "-f", "lavfi", "-i", "testsrc=duration=1:size=64x64:rate=5", ok], check=True)
    S.verify_media(ok, ".mp4")
    fake = os.path.join(d, "fake.mp4")
    open(fake, "wb").write(b"\x00\x00\x00\x20ftypisom" + os.urandom(2000))  # firma válida, contenido basura
    try:
        S.verify_media(fake, ".mp4")
        raise SystemExit("FALLO: ffprobe aceptó un archivo falso con firma válida")
    except S.Blocked:
        pass
    shutil.rmtree(d)
# --- JSON locales manipulados ---
import config
assert config.load_history.__call__() is not None
import bookmarks as B
root = B._clean({"name": "", "folders": [{"name": "a", "folders": [], "items": [{"title": "t", "url": "https://h/x"}, {"title": "m", "url": "http://h/y"}]}]})
assert B.find(root, "https://h/x")[0] == ("a",) and not B.find(root, "http://h/y")
B.new_folder(root, ("a",), "b"); B.add(root, ("a", "b"), "t", "https://h/x")
assert B.find(root, "https://h/x")[0] == ("a", "b") and len(B.folder(root, ("a",))["items"]) == 0
blob = 'x embeds:{SUB:[{server:"Voe",url:"https://voe.sx/e/a"},{server:"HLS",url:"https://zilla.net/p/1"}],DUB:[{server:"MP4Upload",url:"https://www.mp4upload.com/embed-b.html"}]},downloads:{}'
assert S._embeds_blob(blob) == [("Doblado · MP4Upload", "https://www.mp4upload.com/embed-b.html")]  # Voe: yt-dlp no lo resuelve
assert S._embeds_blob(blob.replace("embed-b", "embed-undef")) == [] and S._embed("https://www.mp4upload.com/undef") is None
assert [e["title"] for e in S._media_eps('href="/media/x/2" href="/media/x/10" href="/media/x/2"', "https://h.com/media/x")] == ["Episodio 2", "Episodio 10"]
assert [e["html"][-2:] for e in S._media_eps('href="/media/x/2" episodes:[{id:9,number:1},{id:8,number:2},{id:7,number:2.5},{id:6,number:51}],relations:[{number:99}]', "https://h.com/media/x")] == ["/1", "/2", "51"], "más de 50 episodios"
# Saltar intro: opening elegido por duración del vídeo, id de MAL anclado a la serie, portada y nombre sin «Episodio N»
data = {"results": [{"interval": {"startTime": 58.7, "endTime": 148.7}, "episodeLength": 1470},
                    {"interval": {"startTime": 3.2, "endTime": 93.2}, "episodeLength": 1559.9}, {"interval": None}]}
assert S._pick_op(data, 1560) == (3.2, 93.2) and S._pick_op(data, 1470.5) == (58.7, 148.7)
assert S._pick_op(data, 1300) is None and S._pick_op([], 1560) is None
from unittest import mock
page = 'genres:[{slug:"aventura",malId:2}],slug:"sousou-no-frieren",malId:52991'
with mock.patch.object(S, "_text", return_value=page), mock.patch.object(S, "fetch") as f:
    f.return_value.json.return_value = data
    assert S.op_times({}, "https://animeav1.com/media/sousou-no-frieren/1", 1560) == {"op": (3.2, 93.2), "ed": None, "recap": None}
    f.return_value.json.return_value = {"results": [{"skipType": k, "interval": {"startTime": a, "endTime": a + 60}, "episodeLength": 1560}
                                                    for k, a in (("recap", 0), ("op", 90), ("ed", 1400))] + [None]}
    assert S.op_times({}, "https://animeav1.com/media/sousou-no-frieren/1", 1560) == {"op": (90.0, 150.0), "ed": (1400.0, 1460.0), "recap": (0.0, 60.0)}
    assert f.call_args.args[1] == "https://api.aniskip.com/v2/skip-times/52991/1"
    assert S.op_times({}, "https://animeav1.com/media/sousou-no-frieren", 1560) is None
html_ = '<title>Ver Tempal Episodio 1 Sub Español - AnimeAV1</title><img alt="backdrop" src="https://c/1.jpg"><img alt="Tempal Poster" src="https://c/2.jpg">'
with mock.patch.object(S, "_text", return_value=html_):
    pp = S._parse({}, "https://animeav1.com/media/tempal/1")
    assert pp.show == "Tempal" and pp.cover == "https://c/2.jpg", (pp.show, pp.cover)

# Archive.org ya no está: lo que quede de antes lo dice, en vez de fallar sin más
for old in ("https://archive.org/details/x", "ia:algo"):
    try:
        S.load({"allowlist": ["archive.org"], "search_site": "https://animeav1.com/"}, old)
        raise SystemExit(f"FALLO: abrió {old}")
    except S.Blocked as e:
        assert "Archive.org ya no está" in str(e)
for ep in ({"title": "x", "ia": "x", "qualities": None, "subs": []}, {"title": "x", "ia": "x/1", "qualities": [["MPEG4", "https://archive.org/download/x/1.mp4"]], "subs": []}):
    try:
        S.prepare({"allowlist": ["archive.org"]}, ep)
        raise SystemExit("FALLO: resolvió un pendiente de Archive.org")
    except S.Blocked as e:
        assert "Archive.org ya no está" in str(e)

# YouTube: número de episodio, orden y canales
for t, n in (("TOUGEN ANKI: Nikko (S2) EP 12 | MULTI-SUB", 12), ("Umamusume S1:E2 • Let Me", 2), ("Yu-Gi-Oh! GX 1x04 (Anhelo", 4), ("Remi | capítulo 3 -El", 3), ("Season 1, Episode 7", 7),
             ("Full Episode 01 | x", 1), ("X EP3", 3), ("X EP1-3 | FULL", 1), ("KILL BLUE (2026) Opening", None), ("Cinderella 2025", None)):
    assert S.ep_number(t) == n, (t, S.ep_number(t))
v = lambda i, t, d=1400: {"id": i, "title": t, "duration": d, "thumbnails": [{"url": f"https://i.ytimg.com/vi/{i}/hqdefault.jpg?caduca=1"}]}
ORO = next(iter(S.YT_CHANNELS))
yt_list = {"channel_id": ORO, "title": "Serie", "entries": [v("c", "S EP 3"), v("x", "Avance EP 4", 40), v("b", "S EP 2"), v("p", "[Vídeo privado]", None), v("a", "S EP 1"), v("e", "Especial")]}
full = {"channel_id": ORO, "title": "S EP 1", "subtitles": {"en": [{"ext": "vtt", "url": "https://www.youtube.com/en"}], "es-ES": [{"ext": "vtt", "url": "https://www.youtube.com/es"}]}, "formats": [
    {"format_id": "137", "protocol": "https", "url": "V1080", "height": 1080, "vcodec": "avc1.6", "acodec": "none", "ext": "mp4", "tbr": 1},
    {"format_id": "399", "protocol": "https", "url": "AV1", "height": 1080, "vcodec": "av01", "acodec": "none", "ext": "mp4", "tbr": 9},
    {"format_id": "4k", "protocol": "https", "url": "V4K", "height": 2160, "vcodec": "avc1", "acodec": "none", "ext": "mp4"},
    {"format_id": "270", "protocol": "m3u8_native", "url": "HLS", "height": 1080, "vcodec": "avc1", "acodec": "none", "ext": "mp4"},
    {"format_id": "136", "protocol": "https", "url": "https://r.googlevideo.com/720", "height": 720, "vcodec": "avc1", "acodec": "none", "ext": "mp4"},
    {"format_id": "140-es", "protocol": "https", "url": "Aes", "vcodec": "none", "acodec": "mp4a", "ext": "m4a", "language": "es-419", "language_preference": -1},
    {"format_id": "140", "protocol": "https", "url": "Aja", "vcodec": "none", "acodec": "mp4a", "ext": "m4a", "language": "ja", "language_preference": 10}]}
with mock.patch.object(S, "_ydl") as y, mock.patch.object(S, "fetch") as fetch_:
    ex = y.return_value.__enter__.return_value.extract_info
    ex.side_effect = lambda url, download: full if "watch" in url else yt_list
    st = {"allowlist": ["youtube.com", "youtu.be", "googlevideo.com"], "proxy": ""}
    eps = S.load(st, "https://www.youtube.com/watch?v=b&list=PL1")
    assert [e["html"][-1] for e in eps] == ["a", "b", "c", "e"], eps  # en orden; ni avances ni privados
    assert eps[0]["show"] == "Serie" and eps[0]["series_url"] == "https://www.youtube.com/playlist?list=PL1" and eps[0]["cover"] == "https://i.ytimg.com/vi/a/mqdefault.jpg"
    assert all(k.get("geo_bypass") is False and "cookiesfrombrowser" not in k for _, k in y.call_args_list)
    assert S.prepare(st, eps[0], 0, "720p") == "https://r.googlevideo.com/720" and eps[0]["qualities"][0] == ("1080p", "V1080") and len(eps[0]["qualities"]) == 2
    assert eps[0]["audio"] == "Aja" and eps[0]["subs"] == [("es-ES", "https://www.youtube.com/es")] and eps[0]["lang"] == "subtítulos en español"
    no = S.requests.HTTPError("403")
    fetch_.reset_mock()
    fetch_.side_effect = [no, no, mock.Mock()]
    S.prepare(st, eps[0], 0, "720p")
    assert fetch_.call_count == 3 and fetch_.call_args.args[1] == "Aja", "una dirección que YouTube no sirve se cambia por otra"
    fetch_.side_effect = no
    try:
        S.prepare(st, eps[0], 0, "720p")
        raise SystemExit("FALLO: reproduce un vídeo sin sonido")
    except ValueError as e:
        assert "ahora mismo" in str(e) and fetch_.call_count == 7
    fetch_.side_effect = None
    del full["subtitles"]["es-ES"]  # sin subtítulos en español: el doblaje
    S.prepare(st, eps[0], 0, "720p")
    assert eps[0]["audio"] == "Aes" and not eps[0]["subs"] and eps[0]["lang"] == "audio en español"
    try:
        S.save(st, eps[0])
        raise SystemExit("FALLO: descargó de YouTube")
    except S.Blocked:
        pass
    full["channel_id"] = "UCotro"
    try:
        S.prepare(st, eps[0])
        raise SystemExit("FALLO: vio un canal que no es oficial")
    except S.Blocked:
        pass
    ex.side_effect = RuntimeError("ERROR: [youtube] x: The uploader has not made this video available in your country\nYou might want to use a VPN")
    try:
        S.load(st, "https://youtu.be/abc")
        raise SystemExit("FALLO: abrió un vídeo bloqueado")
    except ValueError as e:
        assert str(e) == "El canal no ofrece este vídeo en tu país"
    ex.side_effect = lambda url, download: {"channel_id": ORO}
    S._yt(st, "https://youtu.be/abc", flat=False)
    assert not y.call_args.kwargs["extractor_args"], "con lang=es YouTube niega algunos vídeos"
    S._yt(st, "https://www.youtube.com/playlist?list=x")
    assert y.call_args.kwargs["extractor_args"]["youtubetab"] == {"lang": ["es"]}
    ex.side_effect = RuntimeError("ERROR: [youtube] x: El vídeo no está disponible. El usuario lo ha bloqueado en tu país")
    try:
        S.load(st, "https://youtu.be/abc")
        raise SystemExit("FALLO: abrió un vídeo bloqueado")
    except ValueError as e:
        assert str(e) == "El canal no ofrece este vídeo en tu país"

    def sin_buscador(url, download):
        if "search" in url:
            raise RuntimeError("This channel does not have a search tab")
        return {"channel_id": ORO, "entries": []}
    ex.side_effect = sin_buscador
    try:
        S.load(st, "yt:nada")
    except ValueError as e:
        assert str(e).startswith("Sin resultados"), e
    ex.side_effect = lambda url, download: {"channel_id": ORO, "entries": [{"id": "1", "title": "Capitán Édward"}, {"id": "2", "title": "Otra"}, {"id": "3", "title": "Edward Dublado"}]} if "playlists" in url else {"channel_id": ORO, "entries": [v("z", "Edward completo"), v("y", "Edward clip", 30)]}
    r = S.load(st, "yt:EDWARD")
    assert [e["open"] for e in r][::len(S.YT_CHANNELS)] == ["https://www.youtube.com/playlist?list=1", "https://www.youtube.com/watch?v=z"] and r.search == ("yt:", ""), r
# lo último de los canales: serie y episodio del título, sin avances ni portugués; un canal caído no tumba a los demás
for t, want in (("TOUGEN ANKI: Nikko (S2) EP 12 | MULTI-SUB [#ItsAnime]", ("TOUGEN ANKI: Nikko (S2)", "Episodio 12")), ("【BINGE WATCH】KILL BLUE | FULL EPISODES MARATHON | SUB", ("KILL BLUE", "Completo")),
                ("Yu-Gi-Oh! GX 3x51 (El Regreso) LAS dub", ("Yu-Gi-Oh! GX", "Episodio 51")), ("Super Agente COBRA | Capítulo 02 - El Zygoba", ("Super Agente COBRA", "Episodio 2")), ("Especial", ("Especial", ""))):
    assert S._yt_name(t) == want, (t, S._yt_name(t))
c1, c2, c3 = S.YT_CHANNELS


def canal(st, url, **k):
    if c2 in url:
        raise ValueError("YouTube está limitando las peticiones")
    vids = [v("n", "X EP 3"), v("t", "X | Tráiler oficial"), v("b", "X EP 2 Dub BR"), v("s", "X EP 9", 40), v("o", "X EP 1")] if c1 in url else []
    return {"entries": [{**e, "timestamp": 1_700_000_000} for e in vids]}


rss = "<entry><yt:videoId>n</yt:videoId><title>a</title><published>2023-11-01T00:00:00+00:00</published></entry>"
with mock.patch.object(S, "_yt", canal), mock.patch.object(S, "_text", return_value=rss):
    good, bad = S.yt_latest({})
assert [e["url"][-1] for e in good[c1]] == ["n", "o"] and good[c3] == [] and list(bad) == [c2], (good, bad)
assert good[c1][0]["ts"] == 1698796800 and good[c1][1]["ts"] == 1698796800, "el día exacto, del RSS; y uno más viejo nunca queda por delante"
with mock.patch.object(S, "_yt", canal), mock.patch.object(S, "_text", side_effect=OSError):
    assert S.yt_latest({})[0][c1][0]["ts"] == 1_700_000_000, "sin RSS vale la fecha aproximada"
with mock.patch.object(S, "_ydl") as y:
    y.return_value.__enter__.return_value.extract_info.side_effect = RuntimeError("ERROR: HTTP Error 429: Too Many Requests")
    try:
        S._yt({}, "https://www.youtube.com/channel/x/videos")
        raise SystemExit("FALLO")
    except ValueError as e:
        assert "limitando" in str(e)

# ficha: los datos de la serie, no los de las relacionadas; y lo que falta no se inventa
page = ('data:{media:{id:1,title:"S",genres:[{id:1,name:"Acción",slug:"accion"},{id:2,name:"Drama",slug:"drama"}],synopsis:"Dice \\"score:1\\" y ya",poster:null,status:2,runtime:null,'
        'startDate:"2023-09-29",score:9.24,votes:9,slug:"s",malId:1,relations:[{startDate:"1999-01-01",score:1,status:0,slug:"otra"}]')
assert S._sheet(page, "https://animeav1.com/media/s") == {"synopsis": 'Dice "score:1" y ya', "genres": ["Acción", "Drama"], "year": "2023", "score": 9.24, "status": "En emisión"}, S._sheet(page, "https://animeav1.com/media/s")
assert S._sheet('data:{media:{id:1,genres:[],synopsis:null,status:7,startDate:null,score:null,slug:"s"', "https://animeav1.com/media/s") == {"genres": [], "score": 0, "status": ""}
assert S._sheet("otra web", "https://animeav1.com/media/s") == {} == S._sheet(page, "https://x.com/anime/s")
media = lambda **k: {"synonyms": ["Tougen Anki Season 2"], "title": {"romaji": "R", "english": None}, "startDate": {"year": 2026}, "genres": ["Action"], "averageScore": 72, "status": "FINISHED",
                     "description": "Uno &amp; dos.<br><br>\n<i>Tres</i> (Source: X)", "coverImage": {"extraLarge": "https://s4.anilist.co/x.png"}, **k}
with mock.patch.object(S, "fetch") as f:
    f.return_value.json.return_value = {"data": {"Page": {"media": [media()]}}}
    i = S.anilist_info({}, "TOUGEN ANKI | 2026 • Season 2 (Nikko) • 12 Episodes")
    assert i["synopsis"].startswith("Uno & dos.") and "<" not in i["synopsis"] and "Source" not in i["synopsis"] and i["genres"] == ["Acción"] and i["score"] == 7.2 and i["status"] == "Finalizado", i
    assert S.anilist_info({}, "TOUGEN ANKI | 2025 • Season 1") == {} == S.anilist_info({}, "TOUGEN ANKI | 2025 • Season 2"), "otra temporada u otro año no valen"
assert not S.is_yt("https://youtube.com.evil.com/watch?v=1") and not S.is_yt(None) and S.is_yt("https://m.youtube.com/watch?v=1")

# nombres de carpeta y archivo sacados de una web
import library
for raw, safe in (("CON", "_CON"), ("nul.txt", "_nul.txt"), ("Con amor", "Con amor"), ("a" * 59 + " . b", "a" * 59), ("..", "x"), ("../../x", "_.._x"), ("C:\\x", "C_x")):
    assert library._safe(raw) == safe, (raw, library._safe(raw))

# un ffprobe.exe en la carpeta actual no se ejecuta
import shutil, tempfile
if sys.platform == "win32":
    here, d = os.getcwd(), tempfile.mkdtemp()
    Path(d, "ffprobe.exe").write_bytes(b"MZ")
    os.chdir(d)
    found = shutil.which("ffprobe")
    os.chdir(here)
    assert not found or Path(found).resolve().parent != Path(d).resolve(), found

print("OK")
