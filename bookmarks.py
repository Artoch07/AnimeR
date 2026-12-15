"""Marcadores: árbol de carpetas con series (solo título, enlace y portada) en ~/.zeroweb_player/bookmarks.json.
Una serie vive en una sola carpeta (la URL es la clave). Nada de episodios."""
import json

import config

DEFAULT = ("Guardados", "Vistos")


def _node(name):
    return {"name": name, "folders": [], "items": []}


def _name(s):
    return s.replace("/", "-").strip()[:60]


def _clean(n):
    out = _node(_name(n["name"]))
    for f in n.get("folders") or []:
        if isinstance(f, dict) and isinstance(f.get("name"), str) and _name(f["name"]) and all(_name(f["name"]) != x["name"] for x in out["folders"]):
            out["folders"].append(_clean(f))
    for it in n.get("items") or []:
        if isinstance(it, dict) and isinstance(it.get("title"), str) and isinstance(it.get("url"), str) and it["url"].startswith("https://"):
            c = it.get("cover")
            out["items"].append({"title": it["title"][:200], "url": it["url"], "cover": c if isinstance(c, str) and c.startswith("https://") else ""})
    return out


def load():
    try:
        raw = json.loads((config.DIR / "bookmarks.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = None
    if not isinstance(raw, dict):  # primera vez (o archivo roto): carpetas por defecto
        raw = {"folders": [_node(n) for n in DEFAULT]}
    return _clean({"name": "", "folders": raw.get("folders"), "items": []})


def save(root):
    config.DIR.mkdir(exist_ok=True)
    (config.DIR / "bookmarks.json").write_text(json.dumps(root, ensure_ascii=False), encoding="utf-8")


def folder(root, path):
    n = root
    for name in path:
        n = next((f for f in n["folders"] if f["name"] == name), None)
        if n is None:
            return None
    return n


def paths(root, prefix=()):
    for f in root["folders"]:
        yield prefix + (f["name"],)
        yield from paths(f, prefix + (f["name"],))


def find(root, url):
    """(ruta de la carpeta, item) de una serie, o None."""
    for p in [()] + list(paths(root)):
        for it in folder(root, p)["items"]:
            if it["url"] == url:
                return p, it


def remove(root, url):
    hit = find(root, url)
    if hit:
        folder(root, hit[0])["items"].remove(hit[1])


def add(root, path, title, url, cover=""):
    """Añade (o mueve, si ya estaba) la serie a la carpeta."""
    remove(root, url)
    folder(root, path)["items"].append({"title": title[:200], "url": url, "cover": cover})


def new_folder(root, parent, name):
    name, p = _name(name), folder(root, parent)
    if not name or p is None or any(f["name"] == name for f in p["folders"]):
        return False
    p["folders"].append(_node(name))
    return True


def rename(root, path, name):
    name, f = _name(name), folder(root, path)
    sibs = folder(root, path[:-1])["folders"]
    if not name or f is None or any(x["name"] == name for x in sibs if x is not f):
        return False
    f["name"] = name
    return True


def delete(root, path):
    folder(root, path[:-1])["folders"].remove(folder(root, path))
