"""Ajustes y estado de reanudación en JSON ligero (~/.zeroweb_player/)."""
import json
import sys
from pathlib import Path

DIR = Path.home() / ".zeroweb_player"
SETTINGS_FILE = DIR / "settings.json"
RESUME_FILE = DIR / "resume.json"
HISTORY_FILE = DIR / "history.json"  # {sitio: {serie: {"url": último episodio, "eps": {url: {"title", "seen"}}}}}
DOWNLOADS = Path.home() / ("Vídeos" if sys.platform == "darwin" else "Videos") / "AnimeR_animes"  # episodios descargados, a la vista del usuario
_OLD = [Path.home() / "Videos" / n for n in ("ZeroWebPlayer", "AnimeR_animes")]  # carpetas de versiones anteriores


def _migrate():
    """Versiones anteriores guardaban en otra carpeta: se mueve y se corrigen las rutas del índice."""
    old = next((o for o in _OLD if o != DOWNLOADS and o.is_dir()), None)
    if not old or DOWNLOADS.exists():
        return
    try:
        DOWNLOADS.parent.mkdir(exist_ok=True)
        old.rename(DOWNLOADS)
        idx = DIR / "downloads.json"
        if idx.is_file():
            d = json.loads(idx.read_text(encoding="utf-8"))
            for e in d.values():
                if isinstance(e, dict) and isinstance(e.get("path"), str) and e["path"].startswith(str(old)):
                    e["path"] = str(DOWNLOADS) + e["path"][len(str(old)):]
            idx.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    except (OSError, ValueError):  # carpeta en uso: se intentará en el próximo arranque
        pass


_migrate()

DEFAULTS = {
    "proxy": "",  # p.ej. http://127.0.0.1:8080 o socks5://127.0.0.1:9050
    "allowlist": ["archive.org", "youtube.com", "youtu.be", "googlevideo.com", "mp4upload.com", "voe.sx", "s4.anilist.co", "graphql.anilist.co", "animeav1.com", "api.aniskip.com"],
    "search_site": "https://animeav1.com/",  # web con buscador usada por última vez: escribir un nombre busca ahí
    "ephemeral": False,
    "autoplay": True,
    "check_updates": True,  # avisar al arrancar si hay versión nueva en GitHub
    "dl_enabled": False,   # descargar por adelantado los próximos episodios (sin activar: solo streaming)
    "dl_ahead": 1,         # episodios a descargar de golpe (episodio actual + siguientes), máximo 10
    "del_episode": False,  # borrar el archivo al terminar el episodio
    "del_series": False,   # borrar los archivos de la serie al terminar su último episodio
    "max_total_gb": 15,    # tope de la carpeta de descargas
    "max_file_gb": 4,      # tope por archivo
    "geometry": "",        # tamaño/posición de la ventana (se recuerda)
    "volume": 80,
    "sched_ts": 0.0,       # hora de subida del episodio más reciente ya mirado (no repetir avisos)
    "clear_voices": False, # realza las voces y recoge los graves
    "snow": True,          # nieve en la portada y el catálogo, solo en Navidad (ver snow.py)
    "color": "Rojo",       # color de la app (ver COLORS en app.py)
    "pref_q": "",          # última opción idioma · servidor elegida (se prefiere en los siguientes episodios)
}


def _read(path, default):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default  # un JSON de otro tipo se ignora


def load_settings():
    st = {**DEFAULTS, **_read(SETTINGS_FILE, {})}
    for k, v in DEFAULTS.items():  # un valor de tipo equivocado vuelve al por defecto
        if not isinstance(st[k], type(v)) or (isinstance(v, list) and not all(isinstance(i, str) for i in st[k])):
            st[k] = v
    st["allowlist"] = list(dict.fromkeys(st["allowlist"] + ["animeav1.com", "graphql.anilist.co", "api.aniskip.com", "mega.co.nz", "zilla-networks.com"]))  # AnimeAV1, la búsqueda por otros nombres y «Saltar intro» siempre disponibles (también con ajustes antiguos)
    st["dl_ahead"] = min(max(st["dl_ahead"], 1), 10)
    return st


def save_settings(st):
    DIR.mkdir(exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(st, indent=2), encoding="utf-8")


def load_resume():
    r = _read(RESUME_FILE, {})
    return r if isinstance(r.get("source"), str) and isinstance(r.get("index"), int) and isinstance(r.get("ms"), int) else {}


def save_resume(source, index, ms):
    DIR.mkdir(exist_ok=True)
    RESUME_FILE.write_text(json.dumps({"source": source, "index": index, "ms": ms}), encoding="utf-8")


def clear_resume():
    RESUME_FILE.unlink(missing_ok=True)


def load_history():
    """Solo se conserva lo que tiene la forma esperada {sitio: {serie: {url, eps: {url: {title, seen}}}}}."""
    out = {}
    for host, shows in _read(HISTORY_FILE, {}).items():
        for show, sh in (shows.items() if isinstance(shows, dict) else ()):
            if not (isinstance(sh, dict) and isinstance(sh.get("url"), str) and isinstance(sh.get("eps"), dict)):
                continue
            eps = {u: e for u, e in sh["eps"].items() if isinstance(e, dict) and isinstance(e.get("title"), str) and isinstance(e.get("seen"), bool) and isinstance(e.get("ms", 0), int)}
            if eps:
                out.setdefault(host, {})[show] = {"url": sh["url"], "eps": eps, **{k: sh[k] for k in ("series", "cover") if isinstance(sh.get(k), str)}, **({"ts": sh["ts"]} if isinstance(sh.get("ts"), (int, float)) else {}), **({"aid": sh["aid"]} if type(sh.get("aid")) is int else {})}
    return out


def save_history(h):
    DIR.mkdir(exist_ok=True)
    HISTORY_FILE.write_text(json.dumps(h, ensure_ascii=False), encoding="utf-8")
