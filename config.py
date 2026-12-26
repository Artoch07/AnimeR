"""Ajustes y estado de reanudación en JSON ligero (~/.zeroweb_player/)."""
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

DIR = Path.home() / ".zeroweb_player"
SETTINGS_FILE = DIR / "settings.json"
RESUME_FILE = DIR / "resume.json"
HISTORY_FILE = DIR / "history.json"  # {sitio: {serie: {"url": último episodio, "eps": {url: {"title", "seen"}}}}}
DOWNLOADS = Path.home() / ("Vídeos" if sys.platform == "darwin" else "Videos") / "AnimeR_animes"  # episodios descargados, a la vista del usuario
_OLD = [Path.home() / "Videos" / n for n in ("ZeroWebPlayer", "AnimeR_animes")]  # carpetas de versiones anteriores

lock = threading.RLock()  # la ventana y los hilos de descarga usan los mismos archivos
damaged = []  # copias apartadas de archivos dañados: la ventana avisa al abrir


def _retry(fn):
    """Windows no deja leer ni sustituir un archivo que otro programa (antivirus, copia de seguridad) tiene abierto: se insiste un momento."""
    for wait in (.02, .05, .1, .2):
        try:
            return fn()
        except PermissionError:
            time.sleep(wait)
    return fn()


def write_json(path, data, indent=None):
    """Guarda en un temporal y lo pone en su sitio al final: un corte a media escritura deja el archivo anterior, nunca uno a medias."""
    text = json.dumps(data, ensure_ascii=False, indent=indent)
    path.parent.mkdir(exist_ok=True)
    with lock:
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
        try:
            with open(fd, "w", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            _retry(lambda: os.replace(tmp, path))
        except BaseException:
            os.unlink(tmp)
            raise


def read_json(path, default):
    """El contenido, o `default` si no existe. Uno dañado (o de otro tipo) se aparta con otro nombre: el siguiente guardado no lo pisa."""
    with lock:
        try:
            data = json.loads(_retry(path.read_bytes).decode("utf-8"))
            if isinstance(data, type(default)):
                return data
        except FileNotFoundError:
            return default
        except ValueError:
            pass
        keep = path.with_name(f"{path.stem}.roto-{time.strftime('%Y%m%d-%H%M%S')}{path.suffix}")
        _retry(lambda: os.replace(path, keep))
        damaged.append(keep)
        return default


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
            d = read_json(idx, {})
            for e in d.values():
                if isinstance(e, dict) and isinstance(e.get("path"), str) and e["path"].startswith(str(old)):
                    e["path"] = str(DOWNLOADS) + e["path"][len(str(old)):]
            write_json(idx, d)
    except (OSError, ValueError):  # carpeta en uso: se intentará en el próximo arranque
        pass


_migrate()

DEFAULTS = {
    "proxy": "",  # p.ej. http://127.0.0.1:8080 o socks5://127.0.0.1:9050
    "allowlist": ["youtube.com", "youtu.be", "googlevideo.com", "i.ytimg.com", "mp4upload.com", "voe.sx", "s4.anilist.co", "graphql.anilist.co", "animeav1.com", "api.aniskip.com"],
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
    "pref_yt": "",         # ídem para YouTube, que solo tiene resoluciones
    "ytdl_audio": False, "ytdl_list": False, "ytdl_subs": False, "ytdl_vq": 3, "ytdl_aq": 2,  # opciones de «Descargar vídeos» (descargas_yt.py)
    "pref_q": "",          # última opción idioma · servidor elegida (se prefiere en los siguientes episodios)
}


def load_settings():
    st = {**DEFAULTS, **read_json(SETTINGS_FILE, {})}
    for k, v in DEFAULTS.items():  # un valor de tipo equivocado vuelve al por defecto
        if not isinstance(st[k], type(v)) or (isinstance(v, list) and not all(isinstance(i, str) for i in st[k])):
            st[k] = v
    st["allowlist"] = list(dict.fromkeys(st["allowlist"] + ["animeav1.com", "graphql.anilist.co", "api.aniskip.com", "mega.co.nz", "zilla-networks.com", "youtube.com", "googlevideo.com", "i.ytimg.com"]))  # AnimeAV1, YouTube, la búsqueda por otros nombres y «Saltar intro» siempre disponibles (también con ajustes antiguos)
    st["allowlist"] = [d for d in st["allowlist"] if not (d == "archive.org" or d.endswith(".archive.org"))]  # ya no es una fuente
    st["dl_ahead"] = min(max(st["dl_ahead"], 1), 10)
    return st


def save_settings(st):
    write_json(SETTINGS_FILE, st, indent=2)


def load_resume():
    r = read_json(RESUME_FILE, {})
    return r if isinstance(r.get("source"), str) and isinstance(r.get("index"), int) and isinstance(r.get("ms"), int) else {}


def save_resume(source, index, ms):
    write_json(RESUME_FILE, {"source": source, "index": index, "ms": ms})


def clear_resume():
    RESUME_FILE.unlink(missing_ok=True)


def load_history():
    """Solo se conserva lo que tiene la forma esperada {sitio: {serie: {url, eps: {url: {title, seen}}}}}."""
    out = {}
    for host, shows in read_json(HISTORY_FILE, {}).items():
        for show, sh in (shows.items() if isinstance(shows, dict) else ()):
            if not (isinstance(sh, dict) and isinstance(sh.get("url"), str) and isinstance(sh.get("eps"), dict)):
                continue
            eps = {u: e for u, e in sh["eps"].items() if isinstance(e, dict) and isinstance(e.get("title"), str) and isinstance(e.get("seen"), bool) and isinstance(e.get("ms", 0), int)}
            if eps:
                out.setdefault(host, {})[show] = {"url": sh["url"], "eps": eps, **{k: sh[k] for k in ("series", "cover") if isinstance(sh.get(k), str)}, **({"ts": sh["ts"]} if isinstance(sh.get("ts"), (int, float)) else {}), **({"aid": sh["aid"]} if type(sh.get("aid")) is int else {})}
    return out


def save_history(h):
    write_json(HISTORY_FILE, h)
