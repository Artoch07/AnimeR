"""Extracción de metadatos (sin HTML/JS): páginas leídas como texto y yt-dlp (solo metadatos).

Un episodio es un dict: {title, qualities: [(etiqueta, url)] | None, subs: [(lang, url)], html: página del episodio | page: embed}
`qualities=None` significa "aún sin resolver" (se resuelve al reproducir).
"""
import base64
import hashlib
import json
import ipaddress
import os
import re
from datetime import datetime
import shutil
import socket
import subprocess
import sys
import time
import unicodedata
import zipfile
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, quote, urljoin, urlparse

import requests

import config
import library

UA = "AnimeR/1.0"
PROXY = None  # FilterProxy local (lo crea la app): si existe, TODO el tráfico de red pasa por él
EMBED_HOSTS = ("mp4upload.com",)  # reproductores incrustados que yt-dlp sabe resolver
# Canales oficiales que se pueden ver desde España, comprobado el 25-12-2026 (Muse Asia y Ani-One solo emiten para Asia)
YT_CHANNELS = {"UCsj_CYajUSQ2ca8bYCMan9g": "It's Anime (REMOW)", "UCNRxWnRbaspGUlVQYvHf8gQ": "Yu-Gi-Oh! Español Oficial", "UCQNS2WJVOY7fkv2hDJtaw2Q": "TMS Anime Latino"}
RETIRED = "Archive.org ya no está en AnimeR. Lo que descargaste de ahí sigue en «Descargas»."
os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"  # Windows buscaría ffmpeg y ffprobe primero en la carpeta actual: valdría un .exe ajeno
# extensión permitida -> (offset, firma) que debe tener el archivo descargado
MAX_SECONDS = 4 * 3600   # tiempo máximo por descarga
FFORMAT = {".mp4": "mov", ".m4v": "mov", ".mov": "mov", ".mkv": "matroska", ".webm": "matroska", ".avi": "avi", ".ogv": "ogg"}
MAGIC = {".mp4": (4, b"ftyp"), ".m4v": (4, b"ftyp"), ".mov": (4, b"ftyp"), ".mkv": (0, b"\x1a\x45\xdf\xa3"),
         ".webm": (0, b"\x1a\x45\xdf\xa3"), ".avi": (0, b"RIFF"), ".ogv": (0, b"OggS")}


class Blocked(Exception):
    pass


class Limit(Blocked):
    """Se superaría un límite de descarga ("file" o "total"); la app ofrece subirlo. Formato: tipo|GB necesarios|texto."""

    def __init__(self, kind, need_bytes, text):
        super().__init__(f"{kind}|{-(-need_bytes >> 30)}|{text}")


_mark_web = library.mark_web


def valid_domain(d):
    """Dominio razonable para la allowlist: IP, o nombre con ≥2 etiquetas que no sea un sufijo público (com, co.uk…)."""
    try:
        ipaddress.ip_address(d)
        return True
    except ValueError:
        pass
    parts = d.split(".")
    if len(parts) < 2 or not all(re.fullmatch(r"[a-z0-9-]{1,63}", x) for x in parts) or not parts[-1].isalpha():
        return False
    return not (len(parts) == 2 and len(parts[1]) == 2 and parts[0] in {"co", "com", "net", "org", "gov", "edu", "ac", "or", "ne"})


def check_url(url, allow):
    """Solo https y solo hosts de la allowlist (dominio exacto o subdominio)."""
    allow = [d for d in allow if valid_domain(d)]
    u = urlparse(url)
    h = (u.hostname or "").lower()
    if h == "archive.org" or h.endswith(".archive.org"):  # un marcador, un pendiente o una dirección de cuando era una fuente
        raise Blocked(RETIRED)
    if u.scheme != "https" or not any(h == d or h.endswith("." + d) for d in allow):
        raise Blocked(f"URL bloqueada por la allowlist/HTTPS: {url[:80]}")


def _is_lan(url):
    try:
        return ipaddress.ip_address(urlparse(url).hostname).is_private
    except ValueError:
        return False


def _check_dns(url, proxy):
    """Un nombre de dominio no puede resolver a una IP privada/local (DNS rebinding)."""
    host = urlparse(url).hostname
    if proxy or _is_lan(url):  # con proxy resuelve el proxy; las IP literales las autoriza la allowlist a propósito
        return
    # shortcut: se comprueba justo antes de conectar, pero requests vuelve a resolver; una carrera de rebinding sigue siendo posible
    for info in socket.getaddrinfo(host, None):
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            raise Blocked(f"{host} resuelve a una IP privada/local ({ip})")


def fetch(st, url, stream=False, params=None, referer=None, headers=None, json=None):
    """GET que revalida la allowlist (y el DNS) en CADA redirección (requests no lo haría)."""
    s = requests.Session()
    s.trust_env = False  # ignora proxies/variables de entorno ajenos
    for _ in range(6):
        check_url(url, st["allowlist"])
        _check_dns(url, st["proxy"] or PROXY)  # con el proxy local, la comprobación (y el fijado de IP) la hace él
        if PROXY:
            PROXY.allow_url(url)  # esta URL ya pasó la allowlist: su puerto (p. ej. :183) queda autorizado
            s.proxies = {"https": PROXY.url}
        else:
            # shortcut: las IP privadas van directas (sin proxy); los hostnames locales no se detectan
            s.proxies = {"http": st["proxy"], "https": st["proxy"]} if st["proxy"] and not _is_lan(url) else {}
        r = s.request("POST" if json else "GET", url, params=params, json=json, stream=stream, timeout=20, allow_redirects=False, headers={"User-Agent": UA, **({"Referer": referer} if referer else {}), **(headers or {})})
        if r.is_redirect:
            url = requests.compat.urljoin(url, r.headers["Location"])
            r.close()
            params = None
            continue
        r.raise_for_status()
        return r
    raise Blocked("Demasiadas redirecciones")


def natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


# ---------------- yt-dlp (solo metadatos) ----------------
def _ydl(st, **extra):
    from yt_dlp import YoutubeDL  # import perezoso: los tests no lo necesitan
    return YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True, "cachedir": False,
                      "proxy": PROXY.url if PROXY else st["proxy"] or None, **extra})


def _yt_fill(st, ep, info):
    q, seen = [], set()
    for f in sorted(info.get("formats") or [], key=lambda f: -(f.get("height") or 0)):
        h = f.get("height")
        if f.get("vcodec") != "none" and f.get("acodec") != "none" and f.get("protocol") in ("https", "http") and h not in seen:
            seen.add(h)
            q.append((f"{h}p" if h else f.get("format_id", "?"), f["url"]))
    if not q and info.get("url") and info.get("protocol", "https") in ("https", "http"):  # un m3u8 no pasa la pasarela: mejor probar otro servidor
        q = [("auto", info["url"])]
    ep["qualities"] = q
    ep["subs"] = [(lang, next((x["url"] for x in v if x.get("ext") in ("vtt", "srt")), None))
                  for lang, v in (info.get("subtitles") or {}).items()]
    ep["subs"] = [s for s in ep["subs"] if s[1]]


# ---------------- YouTube: solo canales oficiales. Aquí solo se ve; bajarlos es cosa de descargas_yt.py ----------------
def is_yt(url):
    h = urlparse(url or "").hostname or ""
    return h == "youtu.be" or h == "youtube.com" or h.endswith(".youtube.com")


def _yt(st, url, flat=True, **extra):
    """Ni cuentas, ni cookies, ni rodeos: lo que el canal no ofrece en este país no se ve."""
    with _ydl(st, geo_bypass=False, extract_flat="in_playlist" if flat else False,
              # títulos en español solo en los listados: con lang=es YouTube niega algunos vídeos sueltos que sin él sí da
              **{"extractor_args": {"youtubetab": {"lang": ["es"]}, "youtube": {"lang": ["es"]}} if flat else {}, **extra}) as y:
        try:
            info = y.extract_info(url, download=False)
        except Exception as e:
            if re.search("available in your country|en tu país", str(e)):  # responde en el idioma pedido, o en inglés
                raise ValueError("El canal no ofrece este vídeo en tu país") from None
            if re.search("HTTP Error 429|Too Many Requests|not a bot", str(e)):
                raise ValueError("YouTube está limitando las peticiones. Prueba dentro de un rato") from None
            raise ValueError("YouTube no lo entrega: " + re.sub(r"\x1b\[[\d;]*m|^ERROR: |\[[\w:]+\] ", "", str(e))[:200]) from None
    if info is None:
        raise ValueError("YouTube no ha devuelto nada")
    if info.get("channel_id") not in YT_CHANNELS:
        raise Blocked("En YouTube solo se abren los canales oficiales de anime: " + ", ".join(YT_CHANNELS.values()))
    return info


def _yt_cover(e):
    """Miniatura del vídeo (o del primero de la lista), sin bandas negras ni parámetros que caducan."""
    return next((t["url"].rsplit("/", 1)[0] + "/mqdefault.jpg" for t in e.get("thumbnails") or [] if t["url"].startswith("https://i.ytimg.com/vi/")), "")


def _plain(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.casefold()) if not unicodedata.combining(c))


_YT_SKIP = re.compile(r"portugu|dublado|\bbr\b|\bopenings?\b|trailer|teaser|\btalks\b")  # sobre el título sin tildes ni mayúsculas


def yt_search(st, query):
    """Las listas (series) de los canales oficiales cuyo título contiene lo escrito y, después, vídeos sueltos. Sin texto, todas las listas."""
    words, lists, videos, errors = _plain(query).split(), [], [], []

    def ask(cid, path):
        try:
            return list(_yt(st, f"https://www.youtube.com/channel/{cid}/{path}").get("entries") or [])
        except Exception as e:
            if path == "playlists":  # sin buscador en ese canal quedan sus listas
                errors.append(e)
            return []
    with ThreadPoolExecutor(6) as ex:
        found = [(ex.submit(ask, c, "playlists"), ex.submit(ask, c, f"search?query={quote(query)}") if words else None) for c in YT_CHANNELS]
    hit = lambda e: e and all(w in _plain(e.get("title") or "") for w in words)
    item = lambda e, url: {"title": e["title"], "qualities": None, "subs": [], "open": url, "cover": _yt_cover(e)}
    for a, b in found:
        lists += [item(e, f"https://www.youtube.com/playlist?list={e['id']}") for e in a.result() if hit(e) and not _YT_SKIP.search(_plain(e["title"]))]
        videos += [item(e, f"https://www.youtube.com/watch?v={e['id']}") for e in (b.result() if b else []) if hit(e) and (e.get("duration") or 0) >= YT_MIN]
    if not lists + videos:
        raise errors[0] if len(errors) == len(YT_CHANNELS) else ValueError(f"Sin resultados en los canales oficiales de YouTube para «{query}»")
    res = Eps(lists + videos[:20])
    res.search = ("yt:", "")
    return res


YT_MIN = 150  # segundos: por debajo son avances y clips
_EP = re.compile(r"(?:\bS\d+\s*:?\s*E|\bepisod[eio]+|\bEP|\bE|\bcap[ií]tulo|\bchapter|\b\d{1,2}x)[\s.:#]*(\d{1,4})\b", re.I)


def ep_number(title):
    return int(m[1]) if (m := _EP.search(title)) else None


def _yt_name(title):
    """(serie, episodio) de un vídeo suelto: «KILL BLUE (2026) EP 3 | SUB» -> («KILL BLUE (2026)», «Episodio 3»)."""
    t = re.sub(r"【[^】]*】|\[[^\]]*\]|^\s*binge watch\s*:?", "", title, flags=re.I)
    m = _EP.search(t)
    show = (t[:m.start()] if m else re.split(r"\s[|•]\s", t)[0]).strip(" |•:-–(") or title
    return show, f"Episodio {int(m[1])}" if m else "Completo" if re.search(r"complet|full episodes|marathon", t, re.I) else ""


def yt_latest(st):
    """Lo último de cada canal oficial: ({canal: vídeos}, {canal: motivo del fallo}). La lista del canal ya viene sin lo que no se ve en este país (el RSS no);
    solo da fechas aproximadas, así que el día exacto sale del RSS si responde."""
    def ask(cid):
        info = _yt(st, f"https://www.youtube.com/channel/{cid}/videos", playlistend=30, extractor_args={"youtubetab": {"lang": ["es"], "approximate_date": [""]}})
        try:
            days = dict(re.findall(r"<yt:videoId>([\w-]+)</yt:videoId>.*?<published>([^<]+)</published>", _text(st, f"https://www.youtube.com/feeds/videos.xml?playlist_id=UULF{cid[2:]}"), re.S))
        except Exception:
            days = {}
        out, ts = [], time.time()
        for e in info.get("entries") or []:
            if not e or (e.get("duration") or 0) < YT_MIN or _YT_SKIP.search(_plain(e["title"])):
                continue
            show, label = _yt_name(e["title"])
            ts = min(ts, datetime.fromisoformat(days[e["id"]]).timestamp() if e["id"] in days else e.get("timestamp") or 0)  # el canal ya va de nuevo a viejo
            out.append({"title": e["title"], "show": show, "label": label, "url": f"https://www.youtube.com/watch?v={e['id']}", "cover": _yt_cover(e), "ts": ts})
        return out
    good, bad = {}, {}
    with ThreadPoolExecutor(3) as ex:
        for cid, job in [(c, ex.submit(ask, c)) for c in YT_CHANNELS]:
            try:
                good[cid] = job.result()
            except Exception as e:
                bad[cid] = str(e)
    return good, bad


def _yt_eps(entries, info, url):
    """Episodios en orden. Si cada vídeo tiene su número, manda el número; si se repiten (varias temporadas), el orden del canal, del primero al último."""
    base = {"show": info.get("title") or "YouTube", "series_url": url, "qualities": None, "subs": []}
    vids = [e for e in entries if e and (e.get("duration") or 0) >= YT_MIN]  # los privados y borrados no tienen duración
    eps = [(ep_number(e["title"]),
            {**base, "title": e["title"], "html": f"https://www.youtube.com/watch?v={e['id']}", "cover": _yt_cover(e)}) for e in vids]
    nums = [n for n, _ in eps if n is not None]
    if nums and len(set(nums)) == len(nums):
        return [e for _, e in sorted((x for x in eps if x[0] is not None), key=lambda x: x[0])] + [e for n, e in eps if n is None]
    if sum(a > b for a, b in zip(nums, nums[1:])) > len(nums) / 2:
        eps.reverse()
    return [e for _, e in eps]


def yt_load(st, url):
    """Una lista de un canal oficial = una serie; un vídeo suelto = una serie de un episodio."""
    u = urlparse(url)
    q = parse_qs(u.query)
    vid = u.path.strip("/") if u.hostname == "youtu.be" else q.get("v", [""])[0]
    if q.get("list"):
        url = f"https://www.youtube.com/playlist?list={quote(q['list'][0])}"
    elif vid:
        url = f"https://www.youtube.com/watch?v={quote(vid)}"
    else:
        return yt_search(st, "")
    info = _yt(st, url)
    eps = Eps(_yt_eps(info["entries"] if "entries" in info else [info], info, url))
    if not eps:
        raise ValueError("Esa lista de YouTube no tiene episodios completos")
    eps.info = {"synopsis": info.get("description") or ""}
    if "entries" in info:  # antes de abrirla: si el canal no la da en este país, mejor decirlo ya
        try:
            _yt(st, eps[0]["html"], flat=False)
        except ValueError:
            if len(eps) == 1:
                raise
            _yt(st, eps[-1]["html"], flat=False)
    return eps


def _yt_play(st, ep):
    """A ratos YouTube da direcciones que luego no sirve (403) y VLC pondría el vídeo mudo: se comprueba antes, con la misma petición que hará él."""
    for _ in range(4):
        _yt_formats(st, ep)
        if not ep["audio"]:
            return
        try:
            fetch(st, ep["audio"], stream=True, headers={"Range": "bytes=0-10485759"}).close()
            return
        except requests.HTTPError:
            pass  # otra dirección; con tope, para no insistir sin fin
    raise ValueError("YouTube no deja reproducir este vídeo ahora mismo. Prueba dentro de un rato o míralo en youtube.com")


def _yt_formats(st, ep):
    """Rellena vídeo (uno por resolución), audio y subtítulos: YouTube los manda por separado y VLC los junta."""
    info = _yt(st, ep["html"], flat=False)
    fm = [f for f in info.get("formats") or [] if f.get("protocol") == "https" and f.get("url")]
    best = {}
    for f in fm:
        h = f.get("height") or 0
        if f.get("vcodec") != "none" and 0 < h <= 1080 and f.get("ext") == "mp4":  # H.264 antes que AV1: lo descodifica cualquier PC
            k = (f["vcodec"].startswith("avc1"), f.get("tbr") or 0)
            if h not in best or k > best[h][0]:
                best[h] = (k, f["url"])
    subs = {k: next((x["url"] for x in v if x.get("ext") == "vtt"), None) for k, v in (info.get("subtitles") or {}).items()}
    sub = next((k for k in ("es-ES", "es", "es-419", "es-MX", *subs) if k.startswith("es") and subs.get(k)), None)
    sounds = [f for f in fm if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")]
    spanish = any((f.get("language") or "").startswith("es") for f in sounds)
    # con subtítulos en español, la voz original; sin ellos, el doblaje español si lo hay
    sounds.sort(key=lambda f: (not sub and (f.get("language") or "").startswith("es"), f.get("language_preference") or -1, f.get("ext") == "m4a", "drc" not in f["format_id"], f.get("abr") or 0))
    ep["qualities"] = [(f"{h}p", best[h][1]) for h in sorted(best, reverse=True)]
    ep["audio"] = sounds[-1]["url"] if sounds else None
    if not sub and not spanish and subs.get("en"):
        sub = "en"
    ep["subs"] = [(sub, subs[sub])] if sub else []
    ep["lang"] = "subtítulos en español" if sub and sub != "en" else "audio en español" if spanish else "subtítulos en inglés" if sub else ""


# ---------------- Páginas HTML propias (solo se leen las URLs de <video>/<source> y enlaces) ----------------
class _Page(HTMLParser):
    """Parser estándar: no ejecuta JS ni descarga recursos; solo anota src de vídeo, pestañas y enlaces."""

    def __init__(self):
        super().__init__()
        self.videos, self.tabs, self.links, self.files, self.embeds = [], [], [], [], []
        self.dls, self.eps = [], []  # filas de la tabla de descargas (servidor, idioma, href) y enlaces a episodios
        self._cells, self._cell, self._rowhref = None, None, None
        self.search, self.show, self._form = None, "", None
        self.poster = ""
        self.cover, self.series_url = "", ""  # portada (og:image) y ficha de la serie  # buscador GET (acción, campo) y nombre de la serie
        self._tab, self._href, self._text = False, None, ""
        self._depth = 0  # >0 mientras estamos dentro de <div class="marco-video">: fuera de ahí se ignoran los <video> (anuncios)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "div" and (self._depth or "marco-video" in (a.get("class") or "").split()):
            self._depth += 1
        if tag == "iframe" and (urlparse(a.get("src") or "").hostname or "").endswith(EMBED_HOSTS):  # iframes de anuncios (otros hosts) se ignoran
            self.embeds.append(a["src"])
        if tag == "meta" and a.get("property") == "og:image" and (a.get("content") or "").startswith("https://"):
            self.cover = a["content"]
        if tag == "img" and not self.poster and (a.get("alt") or "").endswith("Poster") and (a.get("src") or "").startswith("https://"):
            self.poster = a["src"]
        if tag == "form":
            self._form = a.get("action") if (a.get("method") or "get").lower() == "get" else None
        elif tag == "input" and self._form is not None and not self.search and a.get("name") and (a.get("type") or "text") in ("text", "search"):
            self.search = (self._form, a["name"])
        if tag == "tr":
            self._cells, self._rowhref = [], None
        elif tag == "td" and self._cells is not None:
            self._cell = ""
        if tag == "a" and self._cells is not None and a.get("href"):
            self._rowhref = a["href"]
        if tag == "a" and "af-ob-num" in (a.get("class") or "").split() and a.get("href"):
            self.eps.append((a.get("title") or "", a["href"]))
        if tag in ("video", "source") and a.get("src") and self._depth:
            self.videos.append(a["src"])
        elif tag == "a" and a.get("href") and not a["href"].startswith("#"):
            self._href, self._text = a["href"], ""
        elif tag == "button" and "tab" in (a.get("class") or "").split():
            self._tab = True

    def handle_data(self, data):
        if self._cell is not None:
            self._cell += data
        if self._tab and data.strip():
            self.tabs.append(data.strip())
            self._tab = False
        if self._href is not None:
            self._text += data

    def handle_endtag(self, tag):
        if tag == "form":
            self._form = None
        if tag == "td" and self._cell is not None:
            self._cells.append(self._cell.strip())
            self._cell = None
        elif tag == "tr" and self._cells is not None:
            if len(self._cells) >= 3 and self._rowhref:
                self.dls.append((self._cells[0], self._cells[2], self._rowhref))
            self._cells = None
        if tag == "div" and self._depth:
            self._depth -= 1
        if tag == "a" and self._href is not None:
            if os.path.splitext(urlparse(self._href).path)[1].lower() in MAGIC:  # enlace de descarga directa de vídeo
                self.files.append((self._text.strip(), self._href))
            else:
                self.links.append((self._text.strip(), self._href))
            self._href = None


def _text(st, url, params=None, cap=2_000_000):
    """Descarga como mucho `cap` bytes de una página (una respuesta enorme no puede agotar la memoria)."""
    with fetch(st, url, stream=True, params=params) as r:
        parts, n = [], 0
        for chunk in r.iter_content(1 << 16):
            parts.append(chunk)
            n += len(chunk)
            if n >= cap:
                break
    return b"".join(parts)[:cap].decode("utf-8", "replace")


def _parse(st, url):
    p, text = _Page(), _text(st, url)
    p.feed(text)
    p.text = text
    p.cover = p.cover or p.poster
    m = re.search(r'"@type":"TVSeries"[^}]*?"name":"([^"]+)"', text) or re.search(r"<title>(.*?)</title>", text, re.S)
    p.show = (json.loads(f'"{m.group(1)}"') if m and m.re.pattern.startswith('"@') else m.group(1).strip()) if m else ""
    if urlparse(url).path.startswith("/media/"):
        p.show = re.sub(r"^Ver\s+|\s+Episodio\s+\d+.*$|\s+Online\b.*$", "", p.show)  # "Ver X Online Sub Español en HD - AnimeAV1" -> "X"
    m = re.search(r'"@type":"TVSeries"[^}]*?"url":"([^"]+)"', text)
    if m:
        u = m.group(1).replace("\\/", "/")
        p.series_url = u if urlparse(u).hostname == urlparse(url).hostname else ""
    if p.search:
        p.search = (urljoin(url, p.search[0] or url), p.search[1])
    return p


class Eps(list):
    """Lista de episodios + el buscador (acción, campo) que tenga la página, si lo tiene, y los datos de la serie para su ficha."""
    search = None
    info = {}


def _sheet(text, url):
    """Datos de la serie que ya trae su página de AnimeAV1: resumen, géneros, año, nota y estado. Lo que falte, no sale."""
    m = re.match(r"/media/([\w-]+)", urlparse(url).path)
    a = text.find("data:{media:{")
    b = text.find(f'slug:"{m[1]}"', a) if m and a >= 0 else -1  # más abajo vienen las series relacionadas, con los mismos campos
    if b < 0:
        return {}
    seg, out = text[a:b], {}
    if s := re.search(r'synopsis:("(?:[^"\\]|\\.)*")', seg):
        seg = seg.replace(s[0], "")
        try:
            out["synopsis"] = json.loads(s[1]).strip()
        except ValueError:
            pass
    if g := re.search(r"genres:\[(.*?)\]", seg, re.S):
        out["genres"] = re.findall(r'name:"([^"\\]+)"', g[1])
    for key, pattern in (("year", r'startDate:"(\d{4})'), ("score", r"score:(\d+(?:\.\d+)?)"), ("status", r"status:(\d)")):
        if v := re.search(pattern, seg):
            out[key] = v[1]
    out["status"] = {"0": "Finalizado", "2": "En emisión"}.get(out.get("status"), "")
    out["score"] = float(out.get("score") or 0)
    return out


def _search_one(st, action, field, query):
    """Usa el buscador GET de la página; lee solo el JSON-LD (ItemList) de los resultados."""
    host = urlparse(action).hostname
    html = _text(st, action, params={field: query})
    found = re.findall(r'"@type":"ListItem","position":\d+,"url":"([^"]+)","name":"([^"]+)"', html)
    res = Eps({"title": json.loads(f'"{n}"'), "qualities": None, "subs": [], "open": u.replace("\\/", "/")}
              for u, n in found if urlparse(u.replace("\\/", "/")).hostname == host)
    if not res:  # sin JSON-LD (animeav1 y similares): enlaces /media/<serie> o /anime/<serie> con su título
        links = {}
        for h, t in re.findall(r'<a [^>]*href="(/(?:media|anime)/[\w-]+)"[^>]*>(.*?)</a>', html, re.S):
            t = re.sub(r"^Ver\s+", "", re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", t))).strip())
            if t and h not in links:
                links[h] = t
        covers = {h.group(1): i.group(1) for art in re.findall(r"<article.*?</article>", html, re.S)
                  if (h := re.search(r'href="(/(?:media|anime)/[\w-]+)"', art)) and (i := re.search(r'<img [^>]*src="(https://[^"]+)"', art))}
        res = Eps({"title": t, "qualities": None, "subs": [], "open": urljoin(action, h), "cover": covers.get(h, "")} for h, t in links.items())
    if not res:
        raise ValueError(f"Sin resultados para «{query}»")
    res.search = (action, field)
    return res


def alt_titles(st, query):
    """Otros nombres (romaji, inglés) de la serie que mejor encaja en AniList: «solo leveling» -> «Ore dake Level Up na Ken»."""
    gql = "query($s:String){Page(perPage:1){media(search:$s,type:ANIME,sort:SEARCH_MATCH){title{romaji english}}}}"
    try:
        m = fetch(st, "https://graphql.anilist.co", json={"query": gql, "variables": {"s": query}}).json()["data"]["Page"]["media"][0]["title"]
    except Exception:  # shortcut: sin AniList (red, allowlist, sin coincidencia) se busca solo por lo escrito
        return []
    return [t for t in dict.fromkeys(m.values()) if t and t.lower() != query.lower()]


def anilist_id(st, name):
    """ID de AniList de la serie que se llama exactamente así (romaji, inglés o sinónimo); 0 si no hay ninguna. Sirve para saber que «Overgeared» y «Tempal» son el mismo anime."""
    gql = "query($s:String){Page(perPage:5){media(search:$s,type:ANIME,sort:SEARCH_MATCH){id synonyms title{romaji english}}}}"
    norm = lambda t: re.sub(r"[\W_]+", "", (t or "").casefold())
    found = fetch(st, "https://graphql.anilist.co", json={"query": gql, "variables": {"s": name}}).json()["data"]["Page"]["media"]
    return next((m["id"] for m in found if norm(name) in map(norm, [*m["title"].values(), *(m.get("synonyms") or [])])), 0)


_GENRES = {"Action": "Acción", "Adventure": "Aventura", "Comedy": "Comedia", "Fantasy": "Fantasía", "Horror": "Terror", "Mahou Shoujo": "Magical girl", "Music": "Música",
           "Mystery": "Misterio", "Psychological": "Psicológico", "Sci-Fi": "Ciencia ficción", "Slice of Life": "Recuentos de la vida", "Sports": "Deportes",
           "Supernatural": "Sobrenatural", "Thriller": "Suspenso"}


def anilist_info(st, title):
    """Datos para la ficha cuando la web no los da (YouTube). Solo si el nombre, la temporada y el año cuadran: mejor nada que los de otra serie."""
    norm = lambda t: re.sub(r"[\W_]+", "", (t or "").casefold())
    season = re.search(r"\b(?:season|temporada)\s*(\d+)", title, re.I)
    name = re.split(r"\s*[|•]\s*|\b(?:season|temporada)\b", re.sub(r"\[[^\]]*\]|\([^)]*\)|【[^】]*】", "", title), flags=re.I)[0].strip(" -:")
    if season and int(season[1]) > 1:
        name += f" Season {season[1]}"
    year = re.search(r"\b(?:19|20)\d\d\b", title.replace(name, ""))
    gql = ("query($s:String){Page(perPage:5){media(search:$s,type:ANIME,sort:SEARCH_MATCH){synonyms title{romaji english} startDate{year} genres averageScore status "
           "description(asHtml:false) coverImage{extraLarge}}}}")
    found = fetch(st, "https://graphql.anilist.co", json={"query": gql, "variables": {"s": name}}).json()["data"]["Page"]["media"]
    m = next((m for m in found if norm(name) in map(norm, [*m["title"].values(), *(m.get("synonyms") or [])]) and (not year or m["startDate"]["year"] == int(year[0]))), None)
    if not m:
        return {}
    text = re.sub(r"\n\s*\n\s*", "\n\n", unescape(re.sub(r"<[^>]+>", "", m.get("description") or "")))
    return {"title": m["title"].get("english") or m["title"].get("romaji") or "", "synopsis": re.sub(r"\s*\((?:Source|Fuente):[^)]*\)", "", text).strip(), "genres": [_GENRES.get(g, g) for g in m.get("genres") or []],
            "year": str(m["startDate"]["year"] or ""), "score": (m.get("averageScore") or 0) / 10, "cover": (m.get("coverImage") or {}).get("extraLarge") or "",
            "status": {"FINISHED": "Finalizado", "RELEASING": "En emisión", "NOT_YET_RELEASED": "Próximamente", "HIATUS": "En pausa", "CANCELLED": "Cancelado"}.get(m.get("status"), "")}


def next_season(st, name, series_url):
    """(título, ficha) de la continuación de la serie en la misma web, según las relaciones de AniList; None si no hay o no está."""
    gql = ("query($s:String){Page(perPage:5){media(search:$s,type:ANIME,sort:SEARCH_MATCH){synonyms title{romaji english}"
           "relations{edges{relationType node{format status title{romaji english}}}}}}}")
    norm = lambda t: re.sub(r"[\W_]+", "", (t or "").casefold().replace("×", "x").replace("(tv)", ""))  # así lo escriben las webs
    found = fetch(st, "https://graphql.anilist.co", json={"query": gql, "variables": {"s": name}}).json()["data"]["Page"]["media"]
    this = next((m for m in found if norm(name) in map(norm, [*m["title"].values(), *(m.get("synonyms") or [])])), None)
    after = [e["node"] for e in this["relations"]["edges"] if e["relationType"] == "SEQUEL" and e["node"]["status"] != "NOT_YET_RELEASED"] if this else []
    u = urlparse(series_url)
    for node in sorted(after, key=lambda n: n["format"] not in ("TV", "TV_SHORT", "ONA")):  # antes la serie que la película
        titles = [t for t in node["title"].values() if t]
        for title in titles:
            try:
                results = site_search(st, f"{u.scheme}://{u.netloc}/", title)
            except ValueError:
                continue
            if hit := next((r for r in results if norm(r["title"]) in map(norm, titles)), None):  # solo nombre exacto: mejor nada que otra serie
                return hit["title"], hit["open"]


def aired(st, ids):
    """{id de AniList: episodios ya emitidos} de las series que siguen en emisión (una sola petición)."""
    gql = "query($i:[Int]){Page(perPage:50){media(id_in:$i,type:ANIME,status:RELEASING){id nextAiringEpisode{episode}}}}"
    found = fetch(st, "https://graphql.anilist.co", json={"query": gql, "variables": {"i": ids}}).json()["data"]["Page"]["media"]
    return {m["id"]: m["nextAiringEpisode"]["episode"] - 1 for m in found if m.get("nextAiringEpisode")}


def schedule(st):
    """La página /horario de AnimeAV1: series en emisión con su último episodio subido y cuándo se subió."""
    found = re.findall(r'\{id:(\d+),title:("(?:[^"\\]|\\.)*"),synopsis:.*?slug:"([\w-]+)",startDate:.*?latestEpisode:(?:null|\{id:\d+,number:([\d.]+),createdAt:"([^"]+)"\})',
                       _text(st, "https://animeav1.com/horario"), re.S)
    out = [{"title": json.loads(t), "slug": slug, "cover": f"https://cdn.animeav1.com/covers/{i}.jpg", "n": int(float(n)), "ts": datetime.fromisoformat(c).timestamp()} for i, t, slug, n, c in found if n]
    if not out:
        raise ValueError("No se pudo leer el horario")
    return out


def catalog(st, page=1, search="", genre="", order=""):
    """Una página (20 series) de /catalogo de AnimeAV1: (series, total de páginas)."""
    params = {k: v for k, v in (("page", page), ("search", search), ("genre", genre), ("order", order)) if v}
    text = _text(st, "https://animeav1.com/catalogo", params)
    s = r'"(?:[^"\\]|\\.)*"'
    found = re.findall(rf'\{{id:"(\d+)",title:({s}),synopsis:(?:({s})|null),categoryId:[^,]+,slug:"([\w-]+)"', text)
    pages = re.search(r"totalPages:(\d+)", text)
    if not pages:
        raise ValueError("No se pudo leer el catálogo")
    return [{"title": json.loads(t), "synopsis": json.loads(d) if d else "", "url": f"https://animeav1.com/media/{slug}",
             "cover": f"https://cdn.animeav1.com/covers/{i}.jpg"} for i, t, d, slug in found], int(pages[1])


def search(st, action, field, query):
    """Busca lo escrito y, además, los otros nombres de la serie (español/inglés/romaji); une los resultados sin repetir."""
    if action == "yt:":
        return yt_search(st, query)
    res = Eps()
    err = None
    for i, q in enumerate([query, *alt_titles(st, query)]):
        try:
            found = _search_one(st, action, field, q)
        except ValueError as e:  # sin resultados con ese nombre
            err = e
            continue
        except Exception:
            if i == 0:
                raise
            continue
        res += [e for e in found if e["open"] not in {x["open"] for x in res}]
    if not res:
        raise err
    res.search = (action, field)
    return res


def _embed(href):
    """Enlace de descarga de MP4Upload (/<id>) -> URL del embed que yt-dlp resuelve; otros servidores: None."""
    u = urlparse(href)
    if (u.hostname or "").endswith("mp4upload.com") and re.fullmatch(r"/\w+", u.path) and u.path != "/undef":
        return f"https://www.mp4upload.com/embed-{u.path[1:]}.html"


def _media_eps(text, url):
    """Webs tipo /media/<serie>/<n> (animeav1): los episodios son enlaces numerados; se leen como texto, sin JavaScript."""
    m = re.match(r"(/media/[\w-]+)(?:/\d+)?/?$", urlparse(url).path)
    if not m:
        return []
    nums = {int(n) for n in re.findall(re.escape(m.group(1)) + r'/(\d+)"', text)}
    if full := re.search(r"episodes:\[(\{id:\d+,number:.*?)\]", text, re.S):  # la página solo enlaza 50; la lista entera va en sus datos
        nums |= {int(n) for n in re.findall(r"number:(\d+)\b(?!\.)", full[1])}
    nums = sorted(nums)
    return [{"title": f"Episodio {n}", "qualities": None, "subs": [], "html": urljoin(url, f"{m.group(1)}/{n}")} for n in nums]


def _embeds_blob(text):
    """Bloque embeds:{SUB:[{server:"X",url:"..."}],DUB:[...]} de la página -> [(etiqueta, url)] de los reproductores que yt-dlp resuelve."""
    LANG = {"SUB": "Subtitulado", "DUB": "Doblado"}
    m = re.search(r"embeds:\{(.*?)\},downloads:", text, re.S)
    out = [(f"{LANG.get(lang, lang)} · {srv}", u) for lang, blk in re.findall(r"(\w+):\[(.*?)\]", m.group(1) if m else "", re.S)
            for srv, u in re.findall(r'server:"([^"]+)",url:"([^"]+)"', blk) if (urlparse(u).hostname or "").endswith(EMBED_HOSTS) and "undef" not in u]  # el sitio publica embed-undef si la subida falló
    return out


def _html_fill(ep, p, base):
    srcs = [urljoin(base, v) for v in p.videos]
    labels = p.tabs if len(p.tabs) == len(srcs) else [os.path.basename(urlparse(v).path) or "video" for v in srcs]
    q = list(zip(labels, srcs))
    host = urlparse(base).hostname  # las descargas solo del mismo host que la página (los anuncios apuntan fuera)
    q += [(t or os.path.basename(urlparse(h).path), urljoin(base, h)) for t, h in p.files if urlparse(urljoin(base, h)).hostname == host]
    LANG = {"SUB": "Subtitulado", "LAT": "Latino (doblado)"}
    emb = list(dict.fromkeys((f"{LANG.get(lang, lang)} · {srv}", e) for srv, lang, h in p.dls if (e := _embed(h))))  # la página repite la tabla
    emb = list(dict.fromkeys(emb + _embeds_blob(getattr(p, "text", ""))))
    block = re.search(r"downloads:\{(.*?)\}\},uses:", getattr(p, "text", ""), re.S)
    ep["mega"] = re.findall(r'(\w+):\[[^\]]*?server:"Mega",url:"([^"]+)"', block[1] + "}" if block else "")
    blob = re.search(r"embeds:\{(.*?)\},downloads:", getattr(p, "text", ""), re.S)
    ep["hls"] = [(lang, u) for lang, blk in re.findall(r"(\w+):\[(.*?)\]", blob[1] if blob else "", re.S)
                 for u in re.findall(r'server:"HLS",url:"([^"]+)"', blk)]
    ep["qualities"], ep["subs"], ep["dl"] = q + emb, [], not srcs and not emb  # sin <video> ni embed: hay que descargar


def _html_eps(p, url):
    host = urlparse(url).hostname
    if urlparse(url).path.startswith("/anime/"):  # ficha de la serie: sus enlaces /watch/ son los episodios
        seen = sorted({urljoin(url, h) for _, h in p.links if "/watch/" in h and urlparse(urljoin(url, h)).hostname == host}, key=natural_key)
        if seen:
            return [{"title": "Episodio " + u.rsplit("-", 1)[-1], "qualities": None, "subs": [], "html": u} for u in seen]
    if eps := _media_eps(getattr(p, "text", ""), url):
        return eps
    if p.eps:  # página de episodio con lista de "otros episodios": cada uno se resuelve al reproducir
        return [{"title": t or h, "qualities": None, "subs": [], "html": urljoin(url, h)}
                for t, h in p.eps if urlparse(urljoin(url, h)).hostname == host]
    if p.embeds:  # página con reproductor incrustado: yt-dlp resuelve el embed al reproducir
        return [{"title": url, "qualities": None, "subs": [], "page": p.embeds[0]}]
    if p.videos or p.files or any(_embed(h) for _, _, h in p.dls):  # página de episodio
        ep = {"title": url, "qualities": None, "subs": [], "html": url}
        _html_fill(ep, p, url)
        return [ep]
    if p.search:  # portada/catálogo con buscador: se navega buscando, no con cientos de enlaces
        return []
    seen, eps = set(), []  # página de lista: cada enlace real es un episodio
    for text, href in p.links:
        full = urljoin(url, href)
        if urlparse(full).hostname == urlparse(url).hostname and full not in seen:  # solo enlaces del mismo host
            seen.add(full)
            eps.append({"title": text or full, "qualities": None, "subs": [], "html": full})
    return eps


def html_load(st, url):
    p = _parse(st, url)
    eps = Eps(_html_eps(p, url))
    eps.search = p.search
    eps.info = _sheet(p.text, url)
    series = p.series_url or (url if urlparse(url).path.startswith(("/anime/", "/media/")) else "")
    for e in eps:
        e.update(show=p.show, series_url=series, cover=p.cover)
    return eps


def probe_res(url):
    """Resolución real (ffprobe sobre la URL local de la pasarela o un archivo): '1920×1080', o '' si no se puede."""
    ff = shutil.which("ffprobe")
    if not ff:
        return ""
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        out = subprocess.run([ff, "-v", "error", "-protocol_whitelist", "file,http,tcp", "-select_streams", "v:0",
                              "-show_entries", "stream=width,height", "-of", "csv=p=0", url],
                             capture_output=True, text=True, timeout=30, creationflags=flags).stdout.strip()
        w, h = out.split(",")[:2]
        return f"{int(w)}×{int(h)}"
    except (subprocess.TimeoutExpired, ValueError):
        return ""


def series_info(st, url):
    """Portada (og:image) de una ficha, para guardarla en marcadores."""
    return {"cover": _parse(st, url).cover}


def _pick_op(data, length, kinds=("op", "mixed-op")):
    """De la respuesta de AniSkip, (inicio, fin) en segundos del tramo pedido (el opening) medido sobre un vídeo de esta misma duración; None si no hay."""
    best, diff = None, 5
    for x in (data.get("results") or []) if isinstance(data, dict) else []:
        try:
            if x.get("skipType", "op") not in kinds:
                continue
            a, b, d = float(x["interval"]["startTime"]), float(x["interval"]["endTime"]), abs(float(x["episodeLength"]) - length)
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if d <= diff and 0 <= a < b <= length:
            best, diff = (a, b), d
    return best


def op_times(st, url, length):
    """Opening, créditos y resumen ({"op", "ed", "recap"}) de un episodio /media/<serie>/<n>: el id de MyAnimeList sale de la propia página y los tiempos, de AniSkip."""
    m = re.match(r"/media/([\w-]+)/(\d+)/?$", urlparse(url or "").path)
    if not m:
        return None
    mal = re.search(rf'slug:"{re.escape(m[1])}",malId:(\d+)', _text(st, url))  # anclado al slug: los géneros también llevan malId
    if not mal:
        return None
    r = fetch(st, f"https://api.aniskip.com/v2/skip-times/{mal[1]}/{m[2]}", params={"types[]": ["op", "mixed-op", "ed", "mixed-ed", "recap"], "episodeLength": 0})
    data = r.json()
    return {k: _pick_op(data, length, kinds) for k, kinds in (("op", ("op", "mixed-op")), ("ed", ("ed", "mixed-ed")), ("recap", ("recap",)))}


def fetch_image(st, url, cap=2_000_000):
    """Bytes de una imagen (solo hosts de la allowlist, tope 2 MB) para la miniatura."""
    with fetch(st, url, stream=True) as r:
        data = r.raw.read(cap + 1, decode_content=True)
    if len(data) > cap:
        raise Blocked("Imagen demasiado grande")
    return data


# Windows: ffmpeg no va en el .exe (pesaría el doble); se instala aparte si hace falta. BtbN, LGPL, versión fija.
# Las compilaciones de fin de mes se conservan unos dos años; para cambiar de versión, cambiar URL y suma (checksums.sha256).
FFMPEG_URL = "https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-11-30-12-45/ffmpeg-n9.1-7-gb19b76de55-win64-lgpl-shared-9.1.zip"
FFMPEG_SHA = "6a8af335105d39a89a4314b03d913e5e2d37a54301ba3c88e9d4a02b04fdced7"


def install_ffmpeg(st):
    """Descarga ffmpeg a la carpeta de datos de la app; solo se queda si la suma coincide."""
    dest = config.DIR / "ffmpeg"
    new = dest.with_name("ffmpeg.new")
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir(parents=True)
    try:
        pack, h, n = new / "pack.zip", hashlib.sha256(), 0
        with fetch({**st, "allowlist": ["github.com", "githubusercontent.com"]}, FFMPEG_URL, stream=True) as r, open(pack, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                n += len(chunk)
                if n > 200 << 20:
                    raise Blocked("ffmpeg: descarga demasiado grande")
                h.update(chunk)
                f.write(chunk)
        if h.hexdigest() != FFMPEG_SHA:
            raise Blocked("ffmpeg: la descarga no coincide con la suma esperada")
        with zipfile.ZipFile(pack) as z:
            for item in z.namelist():
                name = item.rsplit("/", 1)[-1]
                if name and (("/bin/" in item and name != "ffplay.exe") or name == "LICENSE.txt"):
                    (new / name).write_bytes(z.read(item))
        pack.unlink()
        shutil.rmtree(dest, ignore_errors=True)
        new.rename(dest)  # o entero o nada
    finally:
        shutil.rmtree(new, ignore_errors=True)


def need_ffprobe():
    """Sin ffprobe la descarga no se puede verificar: se avisa antes de bajar nada, no al final."""
    ff = shutil.which("ffprobe")
    if not ff:
        raise Blocked("Falta ffprobe (instala ffmpeg) para verificar el archivo descargado")
    return ff


def verify_media(path, ext):
    """Comprobación fuerte: ffprobe fuerza el demuxer del formato esperado, sin protocolos de red, y exige un flujo de vídeo con duración."""
    ff = need_ffprobe()
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        r = subprocess.run([ff, "-v", "error", "-protocol_whitelist", "file", "-f", FFORMAT[ext], "-print_format", "json",
                            "-show_format", "-show_streams", "-i", str(path)], capture_output=True, text=True, timeout=60, creationflags=flags)
        info = json.loads(r.stdout or "{}")
    except (subprocess.TimeoutExpired, ValueError):
        raise Blocked("ffprobe no pudo verificar el archivo")
    streams = info.get("streams") or []
    if r.returncode or not any(x.get("codec_type") == "video" for x in streams) or float((info.get("format") or {}).get("duration") or 0) <= 0:
        raise Blocked("El archivo descargado no es un vídeo válido (ffprobe)")


def _room(st, size):
    used, cap = library.total(), st["max_total_gb"] << 30
    if used + size > cap:
        raise Limit("total", used + size, f"Con este archivo la carpeta de descargas pasaría de {used / 2**30:.1f} GB y superaría el límite total de {st['max_total_gb']} GB")
    if size and shutil.disk_usage(config.DOWNLOADS).free < size + (1 << 30):
        raise Blocked("Poco espacio en disco")
    return used, cap


def part_files(stem):
    """El trozo ya descargado y el tamaño que debe tener el archivo entero."""
    return stem.with_name(stem.name + ".part"), stem.with_name(stem.name + ".part.size")


def download(st, url, dest=None, referer=None, stop=None, on_bytes=None, mega=None):
    try:
        return _download(st, url, dest, referer, stop, on_bytes, mega)
    except Exception:
        if not dest:  # descarga en cuarentena: nadie la va a reanudar, no se deja el trozo
            for p in part_files(config.DOWNLOADS / hashlib.sha1(url.encode()).hexdigest()[:16]):
                p.unlink(missing_ok=True)
        raise


def _download(st, url, dest=None, referer=None, stop=None, on_bytes=None, mega=None):
    """Descarga con extensión permitida, tope de tamaño/tiempo/espacio, firma y verificación con ffprobe.
    Sin `dest` va a la cuarentena (nombre por hash); con `dest` (ruta sin extensión) a la biblioteca."""
    need_ffprobe()
    config.DOWNLOADS.mkdir(parents=True, exist_ok=True)
    stem = Path(dest) if dest else config.DOWNLOADS / hashlib.sha1(url.encode()).hexdigest()[:16]
    stem.parent.mkdir(parents=True, exist_ok=True)
    part, meta = part_files(stem)
    try:
        have, want = part.stat().st_size, int(meta.read_text())
    except (OSError, ValueError):
        have, want = 0, 0
    r = None
    if 0 < have < want:  # quedó a medias: se pide solo lo que falta
        try:
            r = fetch(st, url, stream=True, referer=referer, headers={"Range": f"bytes={have}-"})
        except requests.HTTPError:
            pass
        # otro archivo (otro servidor) o un servidor que no sabe reanudar: se empieza de cero
        if r is not None and not (r.status_code == 206 and r.headers.get("Content-Range", "").startswith(f"bytes {have}-") and r.headers["Content-Range"].endswith(f"/{want}")):
            r.close()
            r = None
    if r is None:
        have = 0
        r = fetch(st, url, stream=True, referer=referer)
    with r:
        name = urlparse(r.url).path
        m = re.search(r'filename="?([^";]+)', r.headers.get("Content-Disposition", ""))
        ext = mega[0] if mega else os.path.splitext(name)[1].lower() or (os.path.splitext(m.group(1))[1].lower() if m else "")
        if ext not in MAGIC:
            raise Blocked(f"Tipo de archivo no permitido: {ext or '(sin extensión)'}")
        final = stem.with_name(stem.name + ext)
        if final.exists():  # ya descargado: se revalida igualmente
            verify_media(final, ext)
            return str(final)
        size = want if have else int(r.headers.get("Content-Length") or 0)
        fcap = st["max_file_gb"] << 30
        if size > fcap:
            raise Limit("file", size, f"El archivo pesa {size / 2**30:.1f} GB y el límite por archivo es {st['max_file_gb']} GB")
        used, cap = _room(st, size)
        meta.write_text(str(size))
        plain = mega[1](have) if mega else None  # Mega manda el archivo cifrado: se descifra según llega
        n, t0 = have, time.monotonic()
        with open(part, "ab" if have else "wb") as f:  # si algo falla el trozo se queda, para seguir luego
            for chunk in r.iter_content(1 << 20):
                n += len(chunk)
                if n > fcap:
                    raise Limit("file", n, f"El archivo supera el límite por archivo de {st['max_file_gb']} GB")
                if used + n > cap:
                    raise Limit("total", used + n, f"Se ha alcanzado el límite total de {st['max_total_gb']} GB")
                if time.monotonic() - t0 > MAX_SECONDS:
                    raise Blocked("Descarga demasiado lenta (>4 h)")
                if stop and stop():
                    raise Blocked("Cancelado")
                if on_bytes:
                    on_bytes(n, size)
                f.write(plain(chunk) if plain else chunk)
        if size and n < size:
            raise Blocked("La descarga se cortó")
    try:
        off, sig = MAGIC[ext]
        with open(part, "rb") as f:
            if f.read(16)[off:off + len(sig)] != sig:
                raise Blocked("El archivo descargado no es un vídeo válido")
        verify_media(part, ext)
    except Blocked:  # entero pero inservible: no se reanuda
        part.unlink(missing_ok=True)
        meta.unlink(missing_ok=True)
        raise
    part.replace(final)
    meta.unlink(missing_ok=True)
    _mark_web(final, r.url, referer)
    return str(final)


# ---------------- API pública ----------------
def site_search(st, site, query):
    """Busca en el buscador de la web (formulario GET de su portada)."""
    check_url(site, st["allowlist"])
    p = _parse(st, site)
    if not p.search:
        raise ValueError("Esa web no tiene buscador; pega la dirección de una serie")
    return search(st, *p.search, query)


def load(st, text):
    """URL de una serie -> episodios; texto libre -> búsqueda en la última web, o en YouTube con «yt:»."""
    text = text.strip()
    if text.lower().startswith("yt:"):
        return yt_search(st, text[3:].strip())
    if text.lower().startswith("ia:"):
        raise Blocked(RETIRED)
    if not text.startswith("http"):  # como ani-cli: escribir un nombre busca en tu web habitual
        return site_search(st, st.get("search_site") or config.DEFAULTS["search_site"], text)
    check_url(text, st["allowlist"])
    u = urlparse(text)
    if is_yt(text):
        return yt_load(st, text)
    if (u.hostname or "").endswith(EMBED_HOSTS):  # embeds de reproductores: yt-dlp los resuelve al reproducir
        return [{"title": text, "qualities": None, "subs": [], "page": text}]
    return html_load(st, text)


def prepare(st, ep, qidx=0, pref=None):
    """Resuelve el episodio (si hace falta) y devuelve la URL final validada del flujo."""
    if is_yt(ep.get("html")):  # siempre de nuevo: sus direcciones caducan
        _yt_play(st, ep)
    elif ep["qualities"] is None:
        if ep.get("html"):
            _html_fill(ep, _parse(st, ep["html"]), ep["html"])
        elif not ep.get("page"):  # pendiente antiguo de Archive.org
            raise Blocked(RETIRED)
        else:
            check_url(ep["page"], st["allowlist"])
            with _ydl(st) as y:
                _yt_fill(st, ep, y.extract_info(ep["page"], download=False))
    if not ep["qualities"]:
        raise ValueError("No se encontró un flujo de vídeo reproducible")
    if pref and qidx == 0:  # la última opción (idioma · servidor) que eligió el usuario, si este episodio la tiene
        qidx = next((i for i, (label, _) in enumerate(ep["qualities"]) if label == pref), 0)
    ep["qsel"] = qidx = min(qidx, len(ep["qualities"]) - 1)
    url = ep["qualities"][qidx][1]
    check_url(url, st["allowlist"])
    if (urlparse(url).hostname or "").endswith(EMBED_HOSTS):  # embed: yt-dlp lo resuelve al vídeo directo
        embed = url
        with _ydl(st) as y:
            info = {}
            _yt_fill(st, info, y.extract_info(embed, download=False))
        if not info["qualities"]:
            raise ValueError("No se pudo resolver el reproductor incrustado")
        url = info["qualities"][0][1]
        ep["referer"] = f"https://{urlparse(embed).hostname}/"  # el CDN suele exigirlo; VLC y la descarga lo envían
        check_url(url, st["allowlist"])
        redirects = True
    elif ep.get("dl"):
        return download(st, url)
    else:
        redirects = ep.get("html") and not is_yt(ep["html"])
    if redirects:  # resolver redirecciones revalidando allowlist y DNS: VLC solo recibe la URL final ya validada
        with fetch(st, url, stream=True, referer=ep.get("referer")) as r:
            url = r.url
    return url


def resolve(st, ep, qidx=0, pref=None):
    """Archivo local verificado (mismo hash) si existe; si no, el flujo remoto."""
    e = None if ep.get("online") else library.get(ep)  # "online": elegiste un reproductor aunque lo tengas descargado
    if e:
        if library.verify(e):
            return e["path"]
        library.forget(library.key(ep))  # alterado: se descarta y se vuelve al flujo remoto
        if ep.get("key"):
            raise Blocked("El archivo local ha cambiado desde que se descargó")
    return prepare(st, ep, qidx, pref)


def _prepare_any(st, ep):
    """Como el reproductor: si un servidor no responde se prueban los demás. Solo al resolver: cambiar a mitad de bajada perdería lo bajado."""
    errors = []
    i = 0
    while True:
        try:
            return prepare(st, ep, i)
        except Exception as e:
            qs = ep.get("qualities") or []
            if not qs:
                raise
            errors.append(f"{qs[min(i, len(qs) - 1)][0]}: {e}")
            i += 1
            if i >= len(qs):
                raise ValueError("Ningún servidor funcionó\n" + "\n".join(errors)) from None


def _mega_cipher(key, offset):
    """Descifrador AES-CTR de un archivo público de Mega, colocado en el byte `offset` (para reanudar)."""
    from Cryptodome.Cipher import AES
    aes = bytes(a ^ b for a, b in zip(key[:16], key[16:]))
    c = AES.new(aes, AES.MODE_CTR, nonce=b"", initial_value=(int.from_bytes(key[16:24], "big") << 64) + offset // 16)
    c.decrypt(bytes(offset % 16))
    return c.decrypt


def mega_download(st, url, dest, stop=None, on_bytes=None):
    """Enlace público https://mega.nz/file/<id>#<clave>, por la API oficial de Mega (HTTPS y allowlist como todo)."""
    from Cryptodome.Cipher import AES
    b64 = lambda s: base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
    m = re.fullmatch(r"https://mega\.nz/file/([\w-]+)#([\w-]{43})", url)
    if not m:
        raise Blocked("Enlace de Mega no reconocido")
    key = b64(m[2])
    info = fetch(st, "https://g.api.mega.co.nz/cs", json=[{"a": "g", "g": 1, "ssl": 2, "p": m[1]}]).json()
    info = info[0] if isinstance(info, list) else info
    if not isinstance(info, dict) or "g" not in info:
        raise Blocked(f"Mega no entrega el archivo (código {info if isinstance(info, int) else info.get('e')})")
    aes = bytes(a ^ b for a, b in zip(key[:16], key[16:]))
    attrs = AES.new(aes, AES.MODE_CBC, bytes(16)).decrypt(b64(info["at"]))
    if not attrs.startswith(b"MEGA{"):
        raise Blocked("La clave de Mega no abre el archivo")
    ext = os.path.splitext(json.loads(attrs[4:].rstrip(b"\0"))["n"])[1].lower()
    try:
        # shortcut: no se comprueba el MAC de Mega; la firma del vídeo y ffprobe detectan un archivo roto
        return download(st, info["g"], dest, None, stop, on_bytes, mega=(ext, lambda off: _mega_cipher(key, off)))
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 509:
            raise Blocked("Mega: has gastado la descarga gratis por ahora, prueba dentro de unas horas") from None
        raise


def _remux(path):
    """Los trozos pegados se ven, pero VLC no sabe cuánto duran: se reempaquetan (sin recomprimir)."""
    ff = shutil.which("ffmpeg")
    if not ff:  # shortcut: sin ffmpeg no hay duración en VLC; ya se exige ffprobe, que viene con él
        return
    out = path.with_name(path.name + ".mp4")
    try:
        r = subprocess.run([ff, "-v", "error", "-y", "-protocol_whitelist", "file", "-f", "mp4", "-i", str(path), "-c", "copy", "-movflags", "+faststart", str(out)],
                           capture_output=True, timeout=600, creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        if r.returncode:
            raise Blocked("No se pudo preparar el vídeo HLS")
        out.replace(path)
    finally:
        out.unlink(missing_ok=True)


def hls_download(st, url, dest, stop=None, on_bytes=None):
    """El reproductor HLS de AnimeAV1: los trozos (MP4 fragmentado) se piden en orden y se pegan en un .mp4."""
    m = re.fullmatch(r"https://player\.zilla-networks\.com/play/([0-9a-f]{32})", url)
    if not m:
        raise Blocked("Enlace HLS no reconocido")
    own = {"Sec-Fetch-Site": "same-origin"}  # el servidor solo responde a peticiones de su propio reproductor

    def get(u):
        with fetch(st, u, stream=True, headers=own) as r:
            data = r.raw.read((64 << 20) + 1, decode_content=True)
        if len(data) > 64 << 20:
            raise Blocked("Trozo HLS demasiado grande")
        return data

    text = get(f"https://player.zilla-networks.com/m3u8/{m[1]}").decode("utf-8", "replace")
    init = re.search(r'#EXT-X-MAP:URI="([^"]+)"', text)
    urls = [x.strip() for x in text.splitlines() if x.strip() and not x.startswith("#")]
    if not init or not urls or "#EXT-X-KEY" in text or "#EXT-X-BYTERANGE" in text:
        raise Blocked("Lista HLS no compatible")
    urls = [urljoin(url, u) for u in [init[1], *urls]]
    config.DOWNLOADS.mkdir(parents=True, exist_ok=True)
    stem = Path(dest)
    stem.parent.mkdir(parents=True, exist_ok=True)
    part, meta = part_files(stem)
    try:  # para reanudar: cuántos trozos y bytes hay ya
        tag, ident, done, n = meta.read_text().split()
        done, n = int(done), int(n)
        if tag != "hls" or ident != m[1] or part.stat().st_size < n:
            done = n = 0
    except (OSError, ValueError):
        done = n = 0
    fcap, t0, size = st["max_file_gb"] << 30, time.monotonic(), 0
    used, cap = _room(st, n)
    if shutil.disk_usage(config.DOWNLOADS).free < 3 << 30:  # no se sabe cuánto pesará, y al final se reempaqueta
        raise Blocked("Poco espacio en disco")
    with open(part, "r+b" if done else "wb") as f:
        f.truncate(n)
        f.seek(n)
        for i in range(done, len(urls)):
            if stop and stop():
                raise Blocked("Cancelado")
            if time.monotonic() - t0 > MAX_SECONDS:
                raise Blocked("Descarga demasiado lenta (>4 h)")
            data = get(urls[i])
            n += len(data)
            if n > fcap:
                raise Limit("file", n, f"El archivo supera el límite por archivo de {st['max_file_gb']} GB")
            if used + n > cap:
                raise Limit("total", used + n, f"Se ha alcanzado el límite total de {st['max_total_gb']} GB")
            f.write(data)
            f.flush()
            meta.write_text(f"hls {m[1]} {i + 1} {n}")
            size = n * len(urls) // (i + 1)  # HLS no dice cuánto pesa: se calcula por lo que va saliendo
            if on_bytes:
                on_bytes(n, size)
    try:
        _remux(part)
        verify_media(part, ".mp4")
    except Blocked:
        part.unlink(missing_ok=True)
        meta.unlink(missing_ok=True)
        raise
    final = stem.with_name(stem.name + ".mp4")
    part.replace(final)
    meta.unlink(missing_ok=True)
    _mark_web(final, url, None)
    return str(final)


def alternatives(st, ep):
    """[(servidor, idioma, url)] de las descargas de reserva: Mega primero y HLS después, en tu idioma."""
    dub = st.get("pref_q", "").startswith(("Doblado", "Latino"))
    return [(kind, lang, u) for kind, key in (("Mega", "mega"), ("HLS", "hls"))
            for lang, u in sorted(ep.get(key) or [], key=lambda q: (q[0] == "DUB") != dub)]


def engine_name(alt):
    return f"{'Doblado' if alt[1] == 'DUB' else 'Subtitulado'} · {alt[0]}"


def engines(st, ep):
    """(servidores, reservas) con los que se puede ver o descargar el episodio; no toca el que se le pasa."""
    ep = dict(ep)
    if ep["qualities"] is None and ep.get("html"):
        _html_fill(ep, _parse(st, ep["html"]), ep["html"])
    return ep, [q for q, _ in ep["qualities"] or []] + [engine_name(a) for a in alternatives(st, ep)]


def _fallback(st, ep, dest, stop, on_bytes, errors):
    if ep.get("via"):  # elegido a mano
        kind, lang, url = ep["via"]
        options = [(kind, lang, url)]
    else:
        alts = alternatives(st, ep)
        options = [next(a for a in alts if a[0] == k) for k in dict.fromkeys(a[0] for a in alts)]  # uno por servidor
        part, meta = part_files(dest)
        if meta.exists() and meta.read_text().startswith("hls "):  # lo empezado por HLS sigue por HLS
            options.sort(key=lambda a: a[0] != "HLS")
    for kind, _, url in options:
        try:
            return (mega_download if kind == "Mega" else hls_download)(st, url, dest, stop, on_bytes)
        except Limit:
            raise
        except Exception as e:
            part = part_files(dest)[0]
            # cancelado o cortado a medias: no se pasa al siguiente, que pisaría lo ya bajado
            if (stop and stop()) or (part.exists() and part.stat().st_size):
                raise
            errors.append(f"{kind}: {e}")
    raise ValueError("\n".join(errors))


def save(st, ep, qidx=0, stop=None, on_bytes=None):
    """Descarga el episodio a la biblioteca; devuelve (ruta, sha256)."""
    if is_yt(ep.get("html") or ep.get("page")):
        raise Blocked("Los vídeos de YouTube se bajan desde «Descargar vídeos»")
    need_ffprobe()  # fuera del try: ningún otro servidor lo arregla
    dest = library.dest(ep)
    qidx = None
    if name := ep.get("engine"):  # elegido al descargar: ese o ninguno
        filled, names = engines(st, ep)
        if name not in names:
            raise ValueError(f"Este episodio no tiene «{name}». Disponibles: {', '.join(names) or 'ninguno'}")
        ep.update(filled)
        if via := next((a for a in alternatives(st, ep) if engine_name(a) == name), None):
            out = _fallback(st, {**ep, "via": list(via)}, dest, stop, on_bytes, [])
            return out, library.sha256(out)
        qidx = names.index(name)
    try:
        if ep.get("via"):
            if ep.get("html"):
                _html_fill(ep, _parse(st, ep["html"]), ep["html"])
            out = _fallback(st, ep, dest, stop, on_bytes, [])
            return out, library.sha256(out)
        out = _prepare_any(st, ep) if qidx is None else prepare(st, ep, qidx)
    except Exception as e:  # ningún servidor de vídeo: quedan las descargas de reserva
        if ep.get("via") or qidx is not None or not alternatives(st, ep):
            raise
        out = _fallback(st, ep, dest, stop, on_bytes, [str(e)])
        return out, library.sha256(out)
    if not out.startswith("https://"):  # enlace de descarga directa: ya está en cuarentena, solo se mueve
        dest.parent.mkdir(parents=True, exist_ok=True)
        final = dest.with_name(dest.name + Path(out).suffix)
        os.replace(out, final)
        out = str(final)
    else:
        out = download(st, out, dest, ep.get("referer"), stop, on_bytes)
    return out, library.sha256(out)
