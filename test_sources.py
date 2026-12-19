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

import sources as S

A = ["archive.org", "youtube.com"]
S.check_url("https://archive.org/details/x", A)
S.check_url("https://ia800.us.archive.org/a.mp4", A)
for bad in ("http://archive.org/x", "https://evilarchive.org/x", "https://archive.org.evil.com/x", "file:///etc/passwd"):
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
assert S.valid_domain("archive.org") and S.valid_domain("192.168.1.5") and not any(S.valid_domain(d) for d in ("com", "ba", "co.uk", "x_y.com", "a b.com"))
try:
    S.check_url("https://evil.com/x", ["com"])
    raise SystemExit("FALLO: 'com' en la allowlist dejó pasar todo")
except S.Blocked:
    pass
_g = S.socket.getaddrinfo
S.socket.getaddrinfo = lambda h, p: [(2, 1, 6, "", ("127.0.0.1", 0))]
try:
    S._check_dns("https://archive.org/x", "")
    raise SystemExit("FALLO: dejó pasar un dominio que resuelve a 127.0.0.1")
except S.Blocked:
    pass
S._check_dns("https://192.168.1.5/x", "")  # IP literal autorizada por la allowlist
S.socket.getaddrinfo = _g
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
assert S._embeds_blob(blob) == [("Doblado · MP4Upload", "https://www.mp4upload.com/embed-b.html"), ("Subtitulado · Voe", "https://voe.sx/e/a")]
assert [e["title"] for e in S._media_eps('href="/media/x/2" href="/media/x/10" href="/media/x/2"', "https://h.com/media/x")] == ["Episodio 2", "Episodio 10"]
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

print("OK")
