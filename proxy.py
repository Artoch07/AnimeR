"""Proxy local de filtrado (solo CONNECT/HTTPS) por el que pasa TODO el tráfico de la app: VLC, requests y yt-dlp.

Cada conexión se valida contra la allowlist (cada vez que el cliente abre una: también las redirecciones de VLC y de
yt-dlp), solo en el puerto 443 o en un (host, puerto) autorizado a mano por la app, y el DNS se resuelve aquí y se
FIJA: se conecta a la IP ya comprobada (no pública = bloqueado), lo que cierra el DNS rebinding. Solo escucha en
127.0.0.1 y exige una clave aleatoria (Proxy-Authorization), así que otro programa del equipo no puede usarlo.
Si el usuario configura un proxy externo (HTTP o SOCKS), este proxy encadena por él."""
import base64
import collections
import hmac
import ipaddress
import re
import secrets
import select
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

import sources as S

HEAD_MAX, IDLE, MAX_CONN = 8192, 120, 48


class FilterProxy:
    def __init__(self, allow_fn, upstream_fn=lambda: ""):
        self.allow, self.upstream = allow_fn, upstream_fn
        self.token = secrets.token_urlsafe(18)
        self.extra, self.blocked, self.lock = set(), collections.deque(maxlen=50), threading.Lock()
        self.count = 0  # bloqueos totales
        self.slots = threading.BoundedSemaphore(MAX_CONN)
        self.srv = socket.create_server(("127.0.0.1", 0))
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    @property
    def url(self):
        return f"http://zw:{self.token}@127.0.0.1:{self.port}"

    def allow_url(self, url):
        """La app ya validó esta URL: autoriza su (host, puerto) aunque no sea el 443 (p. ej. CDN en :183)."""
        u = urlparse(url)
        with self.lock:
            self.extra.add(((u.hostname or "").lower(), u.port or 443))

    def close(self):
        self.srv.close()

    # ---- servidor ----
    def _serve(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            if not self.slots.acquire(blocking=False):
                c.close()
                continue
            threading.Thread(target=self._handle, args=(c,), daemon=True).start()

    def _block(self, target, why):
        self.count += 1
        self.blocked.append((time.strftime("%H:%M:%S"), target, why))

    def _handle(self, c):
        up, target = None, "?"
        try:
            c.settimeout(15)
            head = b""
            while b"\r\n\r\n" not in head:
                chunk = c.recv(2048)
                if not chunk or len(head) > HEAD_MAX:
                    return
                head += chunk
            lines = head.split(b"\r\n\r\n", 1)[0].decode("latin-1").split("\r\n")
            parts = lines[0].split(" ")
            hdr = {k.strip().lower(): v.strip() for k, _, v in (l.partition(":") for l in lines[1:])}
            want = "Basic " + base64.b64encode(f"zw:{self.token}".encode()).decode()
            if not hmac.compare_digest(hdr.get("proxy-authorization", "").encode(), want.encode()):
                return self._reply(c, "407 Proxy Authentication Required", 'Proxy-Authenticate: Basic realm="zw"\r\n')
            if len(parts) != 3 or parts[0] != "CONNECT":  # nada de HTTP en claro ni otros métodos
                self._block(lines[0][:80], "solo se admite CONNECT (HTTPS)")
                return self._reply(c, "405 Method Not Allowed")
            target = parts[1]
            host, _, port = target.rpartition(":")
            host, port = host.strip("[]").lower().rstrip("."), int(port)
            ip = self._check(host, port)
            up = self._connect(host, port, ip)
            c.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            c.settimeout(None)
            self._relay(c, up)
        except S.Blocked as e:
            self._block(target, str(e))
            self._reply(c, "403 Forbidden")
        except (OSError, ValueError, ImportError):  # incluye fallos del proxy externo
            self._reply(c, "502 Bad Gateway")
        finally:
            for s in (c, up):
                try:
                    s and s.close()
                except OSError:
                    pass
            self.slots.release()

    @staticmethod
    def _reply(c, status, extra=""):
        try:
            c.sendall(f"HTTP/1.1 {status}\r\n{extra}Content-Length: 0\r\nConnection: close\r\n\r\n".encode())
        except OSError:
            pass

    def _check(self, host, port):
        """Valida host/puerto y devuelve la IP ya comprobada (None si el proxy externo resuelve)."""
        allow = self.allow()
        with self.lock:
            known = (host, port) in self.extra  # la app ya la validó con su propia lista (la descarga de ffmpeg y el actualizador llevan la suya)
        if not known:
            S.check_url(f"https://{host}/", allow)
            if port != 443:
                raise S.Blocked(f"puerto {port} no autorizado para {host}")
        try:
            return str(ipaddress.ip_address(host))  # IP literal: la allowlist la autoriza a propósito (red local)
        except ValueError:
            pass
        if self.upstream():
            return None
        ips = [i[4][0] for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
        bad = [i for i in ips if not ipaddress.ip_address(i.split("%")[0]).is_global]
        if bad or not ips:
            raise S.Blocked(f"{host} resuelve a una IP no pública ({bad[0] if bad else 'ninguna'})")
        return ips[0]

    def _connect(self, host, port, ip):
        up_url = self.upstream()
        if not up_url:
            return socket.create_connection((ip, port), timeout=15)  # a la IP ya comprobada, no al nombre
        u = urlparse(up_url)
        if u.scheme.startswith("socks"):
            import socks
            s = socks.socksocket()
            s.set_proxy(socks.SOCKS4 if u.scheme.startswith("socks4") else socks.SOCKS5, u.hostname, u.port or 1080,
                        rdns=True, username=u.username, password=u.password)
            s.settimeout(15)
            s.connect((host, port))
            return s
        s = socket.create_connection((u.hostname, u.port or 8080), timeout=15)
        auth = f"Proxy-Authorization: Basic {base64.b64encode(f'{u.username}:{u.password}'.encode()).decode()}\r\n" if u.username else ""
        s.sendall(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n{auth}\r\n".encode())
        resp = b""
        while b"\r\n\r\n" not in resp and len(resp) < HEAD_MAX:
            chunk = s.recv(1024)
            if not chunk:
                break
            resp += chunk
        if b" 200" not in resp.split(b"\r\n", 1)[0]:
            s.close()
            raise OSError("el proxy externo rechazó la conexión")
        return s

    @staticmethod
    def _relay(a, b):
        socks_ = [a, b]
        last = time.monotonic()
        while time.monotonic() - last < IDLE:
            r, _, x = select.select(socks_, [], socks_, 5)
            if x:
                return
            for s in r:
                data = s.recv(65536)
                if not data:
                    return
                (b if s is a else a).sendall(data)
                last = time.monotonic()


def _is_media(head, sub):
    """¿Empieza como lo que pedimos? Una lista HLS/DASH disfrazada haría que VLC se conectase él solo, por fuera del filtro."""
    if sub:
        t = head.removeprefix(b"\xef\xbb\xbf").lstrip()
        return t.startswith(b"WEBVTT") or t[:1].isdigit()
    return any(head[off:off + len(sig)] == sig for off, sig in S.MAGIC.values())


class _Pieces:
    """YouTube frena las peticiones de un archivo entero: se le pide por trozos seguidos y VLC lo recibe como uno solo."""
    SIZE = 10 << 20

    def __init__(self, st, url, rng):
        m = re.fullmatch(r"bytes=(\d+)-(\d*)", (rng or "bytes=0-").replace(" ", ""))
        if not m:
            raise S.Blocked("Rango no reconocido")
        self.st, self.url, self.at = st, url, int(m[1])
        self.r = self._get(int(m[2]) if m[2] else None)
        total = int(self.r.headers["Content-Range"].rsplit("/", 1)[1])
        self.end = min(int(m[2]), total - 1) if m[2] else total - 1
        self.status_code = 206 if rng else 200
        self.headers = {"Content-Length": str(self.end - self.at + 1), "Accept-Ranges": "bytes", **({"Content-Range": f"bytes {self.at}-{self.end}/{total}"} if rng else {})}

    def _get(self, end):
        last = self.at + self.SIZE - 1
        r = S.fetch(self.st, self.url, stream=True, headers={"Range": f"bytes={self.at}-{last if end is None else min(last, end)}"})
        if r.status_code != 206:
            r.close()
            raise S.Blocked("El servidor no admite trozos")
        return r

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.r.close()

    def iter_content(self, n):
        while True:
            start = self.at
            for chunk in self.r.iter_content(n):
                self.at += len(chunk)
                yield chunk
            self.r.close()
            if self.at > self.end or self.at == start:  # entero, o un trozo vacío: no insistir sin fin
                return
            self.r = self._get(self.end)


class MediaGateway:
    """VLC solo habla HTTP en claro con 127.0.0.1: este servidor pide el vídeo/subtítulo por él (con S.fetch: allowlist,
    DNS, Referer, redirecciones revalidadas y Range para poder saltar) y se lo reenvía. VLC nunca abre una conexión a
    internet ni sigue redirecciones por su cuenta (su opción --http-proxy no cubre HTTPS)."""

    def __init__(self, st_fn):
        gw = self
        self.st_fn, self.routes, self.token = st_fn, {}, secrets.token_urlsafe(18)

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_HEAD(self):
                self.serve(False)

            def do_GET(self):
                self.serve(True)

            def serve(self, body):
                parts = unquote(self.path.split("?")[0]).split("/")
                route = gw.routes.get(parts[3]) if len(parts) >= 4 and parts[1] == "m" and hmac.compare_digest(parts[2], gw.token) else None
                if not route:
                    return self.fail(404)
                rng = self.headers.get("Range")
                try:
                    if (urlparse(route[0]).hostname or "").endswith(".googlevideo.com"):
                        r = _Pieces(gw.st_fn(), route[0], rng)
                    else:
                        r = S.fetch(gw.st_fn(), route[0], stream=True, referer=route[1], headers={"Range": rng} if rng else None)
                except Exception as e:  # Blocked, HTTPError, red…
                    r = getattr(e, "response", None)
                    if r is not None and r.status_code == 416:  # VLC mira justo al final del archivo: con un 502 daba el vídeo por terminado al reanudar
                        return self.fail(416, r.headers.get("Content-Range"))
                    return self.fail(502)
                with r:
                    chunks, head = r.iter_content(1 << 16), b""
                    if not rng or rng.replace(" ", "").startswith("bytes=0-"):  # es por aquí por donde VLC decide qué es
                        try:
                            for c in chunks:
                                head += c
                                if len(head) >= 64:
                                    break
                        except Exception:
                            return self.fail(502)
                        if not _is_media(head, route[2]):
                            return self.fail(502)
                    self.send_response(r.status_code)
                    if not route[2]:  # el tipo que diga el servidor no elige el demuxer de VLC
                        self.send_header("Content-Type", "application/octet-stream")
                    for h in ("Content-Length", "Content-Range", "Accept-Ranges"):
                        if h in r.headers:
                            self.send_header(h, r.headers[h])
                    self.send_header("Connection", "close")
                    self.end_headers()
                    if body:
                        try:
                            self.wfile.write(head)
                            for chunk in chunks:
                                self.wfile.write(chunk)
                        except (OSError, S.Blocked):  # VLC cerró (saltó a otra posición) o se cortó: volverá a pedir desde ahí
                            pass
                self.close_connection = True

            def fail(self, code, rng=None):
                self.send_response(code)
                if rng:
                    self.send_header("Content-Range", rng)
                self.send_header("Content-Length", "0")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def register(self, url, referer=None, sub=False):
        """URL ya validada por la app -> URL local para VLC (se conserva el nombre/extensión del archivo)."""
        rid = secrets.token_urlsafe(8)
        if len(self.routes) > 64:
            self.routes.pop(next(iter(self.routes)))
        self.routes[rid] = (url, referer, sub)
        name = (urlparse(url).path.rsplit("/", 1)[-1] or "media").replace("/", "_")
        return f"http://127.0.0.1:{self.srv.server_address[1]}/m/{self.token}/{rid}/{name}"

    def close(self):
        self.srv.shutdown()
