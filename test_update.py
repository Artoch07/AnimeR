"""Autocomprobación sin red: python test_update.py"""
import update as U

assert U.ver("v1.10.0") > U.ver("1.9.9") and U.ver("1.0.0") == U.ver("v1.0.0")
for bad in ("http://github.com/x", "https://evil.com/Artoch07/AnimeR/releases/download/x", "https://github.com/otro/repo/releases/download/x"):
    try:
        U._get(bad)
        raise SystemExit(f"FALLO: aceptó {bad}")
    except ValueError:
        pass
print("OK")
