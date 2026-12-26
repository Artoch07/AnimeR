"""Biblioteca de descargas: índice {clave: {show, title, path, sha256, size}} en ~/.zeroweb_player/downloads.json.
El índice no se fía de sí mismo: solo se usan rutas dentro de la carpeta de descargas y con el hash guardado."""
import hashlib
import re
import shutil
import sys
from pathlib import Path

import config


def _index():
    return config.DIR / "downloads.json"


_cache = {}


def _load():
    p = _index()
    with config.lock:
        try:
            s = p.stat()
        except FileNotFoundError:
            return {}
        sig = (str(p), s.st_mtime_ns, s.st_size)
        if _cache.get("sig") == sig:  # el índice se vuelve a leer solo si ha cambiado
            return dict(_cache["data"])
        raw = config.read_json(p, {})
        ok = ("show", "title", "path", "sha256")
        data = {k: {**v, "size": v["size"] if isinstance(v.get("size"), int) else 0} for k, v in raw.items() if isinstance(v, dict) and all(isinstance(v.get(f), str) for f in ok)}
        _cache.update(sig=sig, data=data)
        return dict(data)


def _save(d):
    config.write_json(_index(), d)


def key(ep):
    return ep.get("key") or ep.get("html") or ep.get("page") or ep.get("ia")  # «ia»: pendientes de cuando Archive.org era una fuente


def _safe(s):
    s = re.sub(r"[^\w\-. ()]+", "_", s).strip(" .")[:60].rstrip(" .") or "x"
    return "_" + s if re.match(r"(con|prn|aux|nul|com\d|lpt\d) *(\.|$)", s, re.I) else s  # para Windows son aparatos, no carpetas


def dest(ep):
    """Ruta (sin extensión) donde guardar el episodio: descargas/<serie>/<título>-<hash corto>."""
    p = config.DOWNLOADS / _safe(ep.get("show") or "sin_serie") / f"{_safe(ep['title'])}-{hashlib.sha1(key(ep).encode()).hexdigest()[:6]}"
    old = get(ep)  # al volver a descargar no se pisa el que ya tienes (puede estar sonando) hasta que el nuevo termine
    return p.with_name(p.name + "-2") if old and Path(old["path"]).stem == p.name else p


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _inside(path):
    try:
        return Path(path).resolve().is_relative_to(config.DOWNLOADS.resolve())
    except OSError:
        return False


def entries():
    return {k: v for k, v in _load().items() if _inside(v["path"]) and Path(v["path"]).is_file()}


def get(ep):
    """Entrada de un episodio (O(1): no recorre toda la biblioteca)."""
    e = _load().get(key(ep) or "")
    return e if e and _inside(e["path"]) and Path(e["path"]).is_file() else None


def verify(entry):
    """True si el archivo sigue siendo el que se descargó (mismo hash)."""
    return sha256(entry["path"]) == entry["sha256"]


def add(ep, path, digest):
    with config.lock:  # leer y guardar van juntos: mover archivos fuera corre en otro hilo
        d = _load()
        d[key(ep)] = {"show": ep.get("show") or "sin_serie", "title": ep["title"], "path": str(path), "sha256": digest,
                      "size": Path(path).stat().st_size}
        _save(d)


def forget(k):
    """Quita la entrada del índice y devuelve la ruta del archivo (borrarlo es cosa del llamador)."""
    with config.lock:
        d = _load()
        e = d.pop(k, None)
        _save(d)
    return e["path"] if e and _inside(e["path"]) else None


def total():
    return sum(Path(v["path"]).stat().st_size for v in entries().values())


def mark_web(path, url, referer=None):
    """Marca de origen de Windows (Mark of the Web): Explorer/SmartScreen avisarán al abrir el archivo fuera de la app."""
    if sys.platform == "win32":
        try:
            with open(f"{path}:Zone.Identifier", "w") as f:
                f.write(f"[ZoneTransfer]\r\nZoneId=3\r\nHostUrl={url}\r\n" + (f"ReferrerUrl={referer}\r\n" if referer else ""))
        except OSError:  # sistemas de archivos sin flujos alternativos (FAT/exFAT)
            pass


def load_pending():
    """Episodios cuya descarga no terminó (solo los que tienen forma de episodio)."""
    return [e for e in config.read_json(config.DIR / "pending.json", []) if isinstance(e, dict) and isinstance(e.get("title"), str)
            and isinstance(key(e), str) and isinstance(e.get("subs"), list) and isinstance(e.get("show") or "", str)
            and (e.get("qualities") is None or isinstance(e["qualities"], list))]


def save_pending(eps):
    p = config.DIR / "pending.json"
    if not eps:
        return p.unlink(missing_ok=True)
    # las direcciones de vídeo caducan: si el episodio se puede volver a resolver desde su página, no se guardan
    config.write_json(p, [{**e, "qualities": None, "subs": []} if e.get("html") or e.get("page") else e for e in eps])


def move_out(k, dest_dir):
    """Saca un episodio de la biblioteca a otra carpeta (<dest>/<serie>/archivo) y deja de gestionarlo. Devuelve la nueva ruta."""
    e = entries().get(k)
    if not e:
        raise FileNotFoundError("El archivo ya no está en la biblioteca")
    src = Path(e["path"])
    folder = Path(dest_dir) / _safe(e["show"])
    folder.mkdir(parents=True, exist_ok=True)
    target, n = folder / src.name, 1
    while target.exists():  # nunca se pisa nada
        target, n = folder / f"{src.stem} ({n}){src.suffix}", n + 1
    shutil.move(str(src), str(target))  # si falla (p. ej. VLC lo tiene abierto) no se toca el índice
    forget(k)
    try:
        with open(f"{target}:Zone.Identifier") if sys.platform == "win32" else open(target, "rb"):
            pass
    except OSError:
        mark_web(target, "about:internet")  # copiar entre discos pierde la marca: se vuelve a poner
    try:
        src.parent.rmdir()
    except OSError:
        pass
    return str(target)
