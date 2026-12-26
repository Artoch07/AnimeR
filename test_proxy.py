"""Autocomprobación del proxy de filtrado (solo red local, sin internet): python test_proxy.py"""
import base64
import socket
import threading
from urllib.parse import urlparse

import proxy as P
import sources as S


def serve(handler):
    srv = socket.create_server(("127.0.0.1", 0))

    def loop():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=handler, args=(c,), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
    return srv.getsockname()[1]


def echo(c):
    while d := c.recv(1024):
        c.sendall(d.upper())


def socks5(c):  # SOCKS5 mínimo sin autenticación, para probar el encadenado
    c.recv(3)
    c.sendall(b"\x05\x00")
    h = c.recv(4)
    host = c.recv(c.recv(1)[0]).decode() if h[3] == 3 else socket.inet_ntoa(c.recv(4))
    port = int.from_bytes(c.recv(2), "big")
    u = socket.create_connection((host if host != "localhost" else "127.0.0.1", port))
    c.sendall(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")
    threading.Thread(target=lambda: [u.sendall(d) for d in iter(lambda: c.recv(1024), b"")], daemon=True).start()
    for d in iter(lambda: u.recv(1024), b""):
        c.sendall(d)


def connect(px, target, auth=True, method="CONNECT"):
    s = socket.create_connection(("127.0.0.1", px.port), timeout=5)
    a = f"Proxy-Authorization: Basic {base64.b64encode(f'zw:{px.token}'.encode()).decode()}\r\n" if auth else ""
    s.sendall(f"{method} {target} HTTP/1.1\r\nHost: {target}\r\n{a}\r\n".encode())
    return s, s.recv(1024).split(b"\r\n")[0].decode()


up, allow = [""], ["127.0.0.1", "youtube.com"]
px = P.FilterProxy(lambda: allow, lambda: up[0])
eport = serve(echo)

# 1. puerto no autorizado -> 403; autorizado -> túnel que funciona
assert connect(px, f"127.0.0.1:{eport}")[1].endswith("403 Forbidden")
px.allow_url(f"https://127.0.0.1:{eport}/x")
s, st = connect(px, f"127.0.0.1:{eport}")
assert st.endswith("200 Connection Established"), st
s.sendall(b"hola")
assert s.recv(10) == b"HOLA"
# 2. dominio fuera de la allowlist, sin clave, método distinto de CONNECT, sufijo público
assert connect(px, "evil.com:443")[1].endswith("403 Forbidden")
assert connect(px, "youtube.com:443", auth=False)[1].endswith("407 Proxy Authentication Required")
assert connect(px, "youtube.com:443", method="GET")[1].endswith("405 Method Not Allowed")
assert connect(px, "youtube.com:22")[1].endswith("403 Forbidden")  # puerto no autorizado
# 3. DNS rebinding: un nombre permitido que resuelve a una IP privada
g = socket.getaddrinfo
socket.getaddrinfo = lambda h, *a, **k: [(2, 1, 6, "", ("10.0.0.5", 443))] if h == "youtube.com" else g(h, *a, **k)
assert connect(px, "youtube.com:443")[1].endswith("403 Forbidden")
socket.getaddrinfo = g
# 4. cabecera enorme -> se cierra sin respuesta de túnel
s = socket.create_connection(("127.0.0.1", px.port), timeout=5)
s.sendall(b"CONNECT x:443 HTTP/1.1\r\n" + b"A: " + b"a" * 20000)
try:
    assert s.recv(100) == b""
except ConnectionResetError:
    pass
# 5. encadenado por un proxy SOCKS5 externo
up[0] = f"socks5://127.0.0.1:{serve(socks5)}"
s, st = connect(px, f"127.0.0.1:{eport}")
assert st.endswith("200 Connection Established"), st
s.sendall(b"socks")
assert s.recv(10) == b"SOCKS"
assert px.count >= 5 and all(len(b) == 3 for b in px.blocked)
# 6. pasarela de medios: Range, ruta/clave inválidas y métodos
import http.client


V = b"\x1a\x45\xdf\xa3456789"  # diez bytes que empiezan como un .mkv


class Fake:
    def __init__(self, rng):
        self.status_code, self.headers = (206, {"Content-Type": "video/mp4", "Content-Range": "bytes 2-5/10", "Content-Length": "4"}) if rng else (200, {"Content-Type": "video/mp4", "Content-Length": "10"})
        self.data = V[2:6] if rng else V

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def iter_content(self, n):
        yield self.data


seen = {}
S.fetch = lambda st, url, stream=False, params=None, referer=None, headers=None: (seen.update(url=url, ref=referer, h=headers), Fake(headers))[1]
gw = P.MediaGateway(lambda: {})
u = urlparse(gw.register("https://cdn.example/a/video.mp4", "https://ref/"))
assert u.path.endswith("/video.mp4") and u.hostname == "127.0.0.1"
c = http.client.HTTPConnection(u.hostname, u.port)
c.request("GET", u.path)
r = c.getresponse()
assert r.status == 200 and r.read() == V and seen["ref"] == "https://ref/" and seen["url"] == "https://cdn.example/a/video.mp4"
c = http.client.HTTPConnection(u.hostname, u.port)
c.request("GET", u.path, headers={"Range": "bytes=2-5"})
r = c.getresponse()
assert r.status == 206 and r.read() == V[2:6] and seen["h"] == {"Range": "bytes=2-5"}
for bad in (u.path.replace("/m/", "/x/"), u.path.replace(gw.token, "mala"), "/m/" + gw.token + "/nada/video.mp4"):
    c = http.client.HTTPConnection(u.hostname, u.port)
    c.request("GET", bad)
    assert c.getresponse().status == 404, bad
c = http.client.HTTPConnection(u.hostname, u.port)
c.request("POST", u.path)
assert c.getresponse().status == 501
# la pasarela solo entrega a VLC vídeo o subtítulos: una lista HLS/DASH le haría conectarse por fuera del filtro
def _check_gateway():
    import urllib.error
    import urllib.request
    from unittest.mock import MagicMock, patch
    import proxy
    gw = proxy.MediaGateway(lambda: {})
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    mp4 = b"\0\0\0\x18ftypisom" + b"x" * 200
    cases = [(b"#EXTM3U\nhttp://192.168.1.1/a.ts\n", False, None), (b"<?xml version='1.0'?><MPD/>", False, None),
             (mp4, False, mp4), (b"WEBVTT\n\nhola", True, b"WEBVTT\n\nhola"), (b"1\n00:00 --> 00:01\nhola", True, b"1\n00:00 --> 00:01\nhola"),
             (b"#EXTM3U\n", True, None)]
    for body, sub, want in cases:
        r = MagicMock(status_code=200, headers={"Content-Length": str(len(body))})
        r.__enter__.return_value = r
        r.iter_content.side_effect = lambda n, b=body: iter([b[:5], b[5:]])
        with patch("sources.fetch", return_value=r):
            try:
                got = op.open(gw.register("https://x.test/v", sub=sub), timeout=5).read()
            except urllib.error.HTTPError as e:
                assert e.code == 502, e.code
                got = None
        assert got == want, (body[:30], sub, got)
    end = proxy.S.requests.HTTPError(response=MagicMock(status_code=416, headers={"Content-Range": "bytes */9"}))
    for error, code in ((end, 416), (OSError(), 502)):  # un 502 al mirar el final del archivo cortaba el vídeo al reanudar
        with patch("sources.fetch", side_effect=error):
            try:
                op.open(gw.register("https://x.test/v"), timeout=5)
                raise SystemExit("FALLO")
            except urllib.error.HTTPError as e:
                assert e.code == code and (code != 416 or e.headers["Content-Range"] == "bytes */9"), e.code
    gw.close()


_check_gateway()


# YouTube frena los archivos enteros: la pasarela pide trozos y VLC recibe uno solo, también si salta a mitad
def _check_pieces():
    import urllib.request
    from unittest.mock import MagicMock, patch
    import proxy
    data, asked = b"\0\0\0\x18ftypisom" + bytes(range(256)) * 10, []

    def fetch(st, url, stream=False, headers=None):
        a, b = map(int, headers["Range"][6:].split("-"))
        asked.append((a, b))
        r = MagicMock(status_code=206, headers={"Content-Range": f"bytes {a}-{min(b, len(data) - 1)}/{len(data)}"})
        r.iter_content.side_effect = lambda n: iter([data[a:b + 1]])
        return r
    gw, op = proxy.MediaGateway(lambda: {}), urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with patch("sources.fetch", fetch), patch.object(proxy._Pieces, "SIZE", 1000):
        url = gw.register("https://rr1.googlevideo.com/videoplayback")
        assert op.open(url, timeout=5).read() == data and asked == [(0, 999), (1000, 1999), (2000, 2571)], asked
        r = op.open(urllib.request.Request(url, headers={"Range": "bytes=1500-"}), timeout=5)
        assert r.status == 206 and r.headers["Content-Range"] == f"bytes 1500-{len(data) - 1}/{len(data)}" and r.read() == data[1500:]
    gw.close()


_check_pieces()

# lo que la app valida con su propia lista (descargar ffmpeg, actualizarse) pasa por el filtro; lo demás de ese dominio, no
up[0], allow[:] = "", ["youtube.com"]
px.extra.clear()
assert connect(px, "127.0.0.1:443")[1].endswith("403 Forbidden")
px.allow_url(f"https://127.0.0.1:{eport}/x")
assert connect(px, f"127.0.0.1:{eport}")[1].endswith("200 Connection Established")

print("OK")
