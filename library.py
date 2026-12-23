"""Biblioteca de descargas: índice {clave: {show, title, path, sha256, size}} en ~/.zeroweb_player/downloads.json.
El índice no se fía de sí mismo: solo se usan rutas dentro de la carpeta de descargas y con el hash guardado."""
import hashlib
import json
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
    try:
        s = p.stat()
        sig = (str(p), s.st_mtime_ns, s.st_size)
        if _cache.get("sig") == sig:  # el índice se vuelve a leer solo si ha cambiado
            return dict(_cache["data"])
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    ok = ("show", "title", "path", "sha256")
    data = {k: {**v, "size": v["size"] if isinstance(v.get("size"), int) else 0} for k, v in raw.items() if isinstance(v, dict) and all(isinstance(v.get(f), str) for f in ok)} if isinstance(raw, dict) else {}
    _cache.update(sig=sig, data=data)
    return dict(data)


def _save(d):
    config.DIR.mkdir(exist_ok=True)
    _index().write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


def key(ep):
    return ep.get("key") or ep.get("html") or ep.get("page") or ep.get("ia")


def _safe(s):
    return re.sub(r"[^\w\-. ()]+", "_", s).strip(" .")[:60] or "x"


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
    d = _load()
    d[key(ep)] = {"show": ep.get("show") or "sin_serie", "title": ep["title"], "path": str(path), "sha256": digest,
                  "size": Path(path).stat().st_size}
    _save(d)


def forget(k):
    """Quita la entrada del índice y devuelve la ruta del archivo (borrarlo es cosa del llamador)."""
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
    try:
        data = json.loads((config.DIR / "pending.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [e for e in (data if isinstance(data, list) else []) if isinstance(e, dict) and isinstance(e.get("title"), str)
            and isinstance(key(e), str) and isinstance(e.get("subs"), list) and isinstance(e.get("show") or "", str)
            and (e.get("qualities") is None or isinstance(e["qualities"], list))]


def save_pending(eps):
    p = config.DIR / "pending.json"
    if not eps:
        return p.unlink(missing_ok=True)
    config.DIR.mkdir(exist_ok=True)
    # las direcciones de vídeo caducan: si el episodio se puede volver a resolver desde su página, no se guardan
    p.write_text(json.dumps([{**e, "qualities": None, "subs": []} if e.get("html") or e.get("page") else e for e in eps], ensure_ascii=False), encoding="utf-8")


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
