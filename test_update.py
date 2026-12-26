"""Autocomprobación sin red: python test_update.py"""
import update as U

assert U.ver("v1.10.0") > U.ver("1.9.9") and U.ver("1.0.0") == U.ver("v1.0.0")
for bad in ("http://github.com/x", "https://evil.com/Artoch07/AnimeR/releases/download/x", "https://github.com/otro/repo/releases/download/x"):
    try:
        U._get(bad, "no-se-crea")
        raise SystemExit(f"FALLO: aceptó {bad}")
    except ValueError:
        pass
# el actualizador: HTTPS y solo GitHub también en las redirecciones; un archivo cambiado se tira y el programa no se toca
import hashlib
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch
import sources as S


def web(pages):
    """requests de mentira: {url: bytes, o str = redirección}."""
    def request(self, method, url, **k):
        asked.append(url)
        body = pages[url]
        r = MagicMock(is_redirect=isinstance(body, str), headers={"Location": body} if isinstance(body, str) else {}, url=url)
        r.__enter__.return_value = r
        r.iter_content.side_effect = lambda n: iter([body])
        r.text = body.decode("latin-1") if isinstance(body, bytes) else ""
        return r
    return patch("requests.Session.request", request)


good, tmp, real = b"MZ nuevo", Path(tempfile.mkdtemp()), (__import__("sys").executable, U.FROZEN)
__import__("sys").executable, U.FROZEN, __import__("sys").platform = str(tmp / "AnimeR.exe"), True, "win32"  # también en el Mac de GitHub
(tmp / "AnimeR.exe").write_bytes(b"MZ actual")
info = {"url": U.PREFIX + "v9/" + U.ASSET, "sha": U.PREFIX + "v9/" + U.ASSET + ".sha256"}
store, digest = "https://objects.githubusercontent.com/a", (hashlib.sha256(good).hexdigest() + " *x").encode()
with patch.object(S, "_check_dns"):
    for name, pages, ok in (("bueno", {info["url"]: store, store: good, info["sha"]: digest}, True),
                            ("manipulado", {info["url"]: store, store: b"MZ malo", info["sha"]: digest}, False),
                            ("redirigido fuera", {info["url"]: "https://evil.com/a", "https://evil.com/a": good, info["sha"]: digest}, False),
                            ("sin cifrar", {info["url"]: "http://github.com/a", "http://github.com/a": good, info["sha"]: digest}, False)):
        asked = []
        with web(pages):
            try:
                got = U.stage(info).read_bytes()
            except (S.Blocked, ValueError):
                got = None
        assert got == (good if ok else None), name
        assert not any("evil" in u or u.startswith("http:") for u in asked), asked
        assert (tmp / "AnimeR.new").exists() == ok and (tmp / "AnimeR.exe").read_bytes() == b"MZ actual", name
        (tmp / "AnimeR.new").unlink(missing_ok=True)
__import__("sys").executable, U.FROZEN = real
# limpieza: borra los sobrantes y, si uno está ocupado, arranca igual
import sys, tempfile
from pathlib import Path
d = Path(tempfile.mkdtemp())
exe, U.FROZEN, sys.platform = sys.executable, True, "win32"
sys.executable = str(d / "AnimeR.exe")
(d / "AnimeR.new").write_bytes(b"x")
(d / "AnimeR.old").mkdir()  # no se puede borrar con unlink: hace de archivo ocupado
U.cleanup()
assert not (d / "AnimeR.new").exists()
sys.executable = exe
print("OK")
