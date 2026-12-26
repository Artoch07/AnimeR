"""Autoactualización desde GitHub Releases: el mismo repo sirve a Windows (.exe) y macOS (.app en .zip)."""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import config
import sources as S

VERSION = "1.2.8"  # lo sube release.bat; es la única copia
REPO = "Artoch07/AnimeR"
ASSET = {"win32": "AnimeR-windows.exe", "darwin": "AnimeR-macos.zip"}.get(sys.platform)
PREFIX = f"https://github.com/{REPO}/releases/download/"
MAX_BYTES = 400 * 2**20
HEAD = {"User-Agent": f"AnimeR/{VERSION}"}
HOSTS = ["github.com", "githubusercontent.com"]  # GitHub guarda los archivos en su propio almacén y redirige a él
FROZEN = getattr(sys, "frozen", False)
HERE = Path(__file__).resolve().parent


def ver(tag):
    return tuple(int(x) for x in tag.lstrip("v").split("."))


def _fetch(url, stream=False):
    """Solo HTTPS y solo GitHub, también en cada redirección."""
    return S.fetch({"allowlist": HOSTS, "proxy": config.load_settings()["proxy"]}, url, stream=stream, headers=HEAD)


def check():
    """None si ya estás al día; si no, {version, notes, url, sha}. Solo acepta binarios de nuestro repo."""
    j = _fetch(f"https://api.github.com/repos/{REPO}/releases/latest").json()
    if ver(j["tag_name"]) <= ver(VERSION):
        return None
    urls = {a["name"]: a["browser_download_url"] for a in j.get("assets", [])}
    info = {"version": j["tag_name"].lstrip("v"), "notes": (j.get("body") or "")[:1500], "url": urls.get(ASSET, ""), "sha": urls.get(f"{ASSET}.sha256", "")}
    if FROZEN and not (info["url"].startswith(PREFIX) and info["sha"].startswith(PREFIX)):
        return None  # release sin binario para este sistema
    return info


def _get(url, dest, prefix=PREFIX):
    if not url.startswith(prefix):
        raise ValueError("Origen de actualización no permitido")
    h, n = hashlib.sha256(), 0
    with _fetch(url, stream=True) as r, open(dest, "wb") as f:
        for chunk in r.iter_content(1 << 20):
            n += len(chunk)
            if n > MAX_BYTES:
                raise ValueError("Descarga demasiado grande")
            h.update(chunk)
            f.write(chunk)
    return h.hexdigest()


def stage(info):
    """Descarga y verifica (SHA-256). Devuelve la ruta preparada, o None si se actualizó con git (modo código fuente)."""
    if not FROZEN:
        if not (HERE / ".git").exists():
            raise RuntimeError("Instalación desde código sin git: descarga la nueva versión desde GitHub")
        out = subprocess.run(["git", "-C", str(HERE), "pull", "--ff-only"], capture_output=True, text=True, timeout=120)
        if out.returncode:
            raise RuntimeError(out.stderr.strip() or "git pull falló")
        return None
    want = _fetch(info["sha"]).text.split()[0].lower() if info["sha"].startswith(PREFIX) else ""
    dest = Path(sys.executable).with_suffix(".new") if sys.platform == "win32" else Path(tempfile.mkdtemp(prefix="animer-")) / ASSET
    try:
        if _get(info["url"], dest) != want:
            raise ValueError("La suma SHA-256 no coincide: actualización descartada")
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return dest


def apply(staged):
    """Cambia el binario por el nuevo y lo lanza. Llamar con la ventana ya cerrada; después, salir."""
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}  # el hijo no debe reutilizar la carpeta temporal del padre
    if sys.platform == "win32":
        exe = Path(sys.executable)
        old = exe.with_suffix(".old")
        old.unlink(missing_ok=True)
        os.replace(exe, old)  # Windows permite renombrar un .exe en ejecución, no sobrescribirlo
        try:
            os.replace(staged, exe)
        except OSError:
            os.replace(old, exe)  # sin el nuevo, que no te quedes sin programa
            raise
        subprocess.Popen([str(exe)], env=env, close_fds=True, creationflags=0x00000008 | 0x00000200)
    else:
        app = Path(sys.executable).parents[2]  # AnimeR.app/Contents/MacOS/AnimeR
        if app.suffix != ".app":
            raise RuntimeError("No se encontró AnimeR.app")
        new = staged.parent / "new"
        subprocess.run(["ditto", "-x", "-k", str(staged), str(new)], check=True)
        # No se borra la app vieja hasta tener la nueva en su sitio; si su carpeta no es escribible (p. ej. App Translocation al
        # abrirla desde Descargas) se instala en ~/Applications. Siempre se reabre alguna y el motivo queda en update.log.
        sh = ('exec >"$4" 2>&1; while kill -0 "$1" 2>/dev/null; do sleep 0.3; done\n'
              'xattr -dr com.apple.quarantine "$2/AnimeR.app"\n'
              'swap() { rm -rf "$1.old"; if [ -e "$1" ]; then mv "$1" "$1.old" || return 1; fi; '
              'mv "$2/AnimeR.app" "$1" || { [ -e "$1.old" ] && mv "$1.old" "$1"; return 1; }; rm -rf "$1.old"; }\n'
              'if swap "$3" "$2"; then open "$3"\n'
              'else mkdir -p "$HOME/Applications" && swap "$HOME/Applications/AnimeR.app" "$2" && open "$HOME/Applications/AnimeR.app" || open "$3"; fi\n')
        log = Path.home() / ".zeroweb_player" / "update.log"
        log.parent.mkdir(exist_ok=True)
        subprocess.Popen(["sh", "-c", sh, "sh", str(os.getpid()), str(new), str(app), str(log)], env=env, start_new_session=True)


def cleanup():
    """Borra el .exe viejo y la descarga sobrante de actualizaciones anteriores."""
    if FROZEN and sys.platform == "win32":
        for ext in (".old", ".new"):
            try:
                Path(sys.executable).with_suffix(ext).unlink(missing_ok=True)
            except OSError:  # otra ventana lo está usando: se borrará en otro arranque
                pass
