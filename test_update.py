"""Autocomprobación sin red: python test_update.py"""
import update as U

assert U.ver("v1.10.0") > U.ver("1.9.9") and U.ver("1.0.0") == U.ver("v1.0.0")
for bad in ("http://github.com/x", "https://evil.com/Artoch07/AnimeR/releases/download/x", "https://github.com/otro/repo/releases/download/x"):
    try:
        U._get(bad)
        raise SystemExit(f"FALLO: aceptó {bad}")
    except ValueError:
        pass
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
