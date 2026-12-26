"""«Descargar vídeos»: vídeo o MP3 de YouTube y otras webs con el yt-dlp oficial, que se instala aparte y solo si el usuario acepta.

Hace lo mismo que la app «Descargar YouTube» (Descargador.cs): mismos argumentos, avisos y casos raros. No pasa por el filtro
de AnimeR, porque admite cualquier web; por eso es otro programa, con otra carpeta, y solo va a los enlaces que se le pegan."""
import html
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

from PyQt6.QtCore import QEvent, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QFont
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar,
                             QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

import config
import update

WIN = sys.platform == "win32"
REPO = "https://github.com/yt-dlp/yt-dlp/releases/download/"
ASSET, MB = ("yt-dlp.exe", 24) if WIN else ("yt-dlp_macos", 38)
# H.264 + AAC: el MP4 se abre en cualquier tele, móvil o reproductor
VIDEO = (("360p", ["-S", "res:360,vcodec:h264,acodec:m4a"]), ("480p", ["-S", "res:480,vcodec:h264,acodec:m4a"]),
         ("720p (ocupa menos)", ["-S", "res:720,vcodec:h264,acodec:m4a"]), ("1080p (recomendado)", ["-S", "res:1080,vcodec:h264,acodec:m4a"]),
         ("Máxima, hasta 4K (puede no abrir en todos lados)", []))
AUDIO = (("128 kbps (ocupa menos)", "128K"), ("192 kbps", "192K"), ("320 kbps (máxima)", "320K"))
# error de yt-dlp -> qué significa; vale el primero que encaje
REASONS = (
    (r"getaddrinfo|nodename nor servname|timed out|WinError 100[56]|connection (was |has been )?(refused|reset|aborted)|unreachable", "No hay conexión, o esa web no responde. Comprueba internet y repite."),
    (r"Unsupported URL", "Esa página no tiene un vídeo que se pueda bajar, o la web no está admitida."),
    (r"Private video|video is private", "Es privado."),
    (r"members-only|join this channel", "Es solo para miembros del canal."),
    (r"confirm your age|age.restricted", "Tiene límite de edad y pide iniciar sesión."),
    (r"not a bot|429|rate.limit", "La web está frenando las descargas. Espera un rato y repite."),
    (r"No space left|Errno 28", "No queda sitio en el disco."),
    (r"video (is |has been )?(unavailable|not available|removed)|HTTP Error 404", "El vídeo no existe, lo han quitado o no está disponible en tu país."),
    (r"log ?in|sign in|cookies", "Pide iniciar sesión, y esta app no puede."),
)
REDO = " Si quieres otra calidad, borra o cambia de nombre el archivo que tienes y vuelve a descargar."


def engine():
    return config.DIR / "yt-dlp" / ASSET


def out_dir():
    return config.DOWNLOADS.with_name("AnimeR_YouTube")  # aparte de los animes: aquella carpeta tiene tope y borrado automático


def install():
    """El yt-dlp de la última versión oficial; solo se queda si su SHA-256 es el que publica esa misma versión."""
    base = REPO + update._fetch("https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest").json()["tag_name"] + "/"
    sums = {name: sha for sha, name in (line.split() for line in update._fetch(base + "SHA2-256SUMS").text.splitlines() if line.strip())}
    exe = engine()
    exe.parent.mkdir(parents=True, exist_ok=True)
    new = exe.with_suffix(".new")
    try:
        if update._get(base + ASSET, new, REPO) != sums.get(ASSET):
            raise ValueError("La suma SHA-256 de yt-dlp no coincide: descarga descartada")
        new.chmod(0o755)
        os.replace(new, exe)
    finally:
        new.unlink(missing_ok=True)


def why(error):
    return next((t for rx, t in REASONS if re.search(rx, error, re.I)), "Pulsa Actualizar y repite. Si sigue igual, el motivo está en la línea ERROR de arriba.")


def seconds(s):
    """«90», «1:20» o «1:02:30» -> segundos; -1 = vacío, -2 = no es un tiempo."""
    s = s.strip()
    if not s:
        return -1
    if not re.fullmatch(r"[0-9]{1,4}(:[0-9]{1,2}){0,2}", s):
        return -2
    t = 0
    for part in s.split(":"):
        t = t * 60 + int(part)
    return t


def clean_link(t):
    """El enlace reconstruido (comillas y demás, escapadas), o None si no es http(s)."""
    u = QUrl(t)
    return bytes(u.toEncoded()).decode() if u.isValid() and u.scheme() in ("http", "https") and u.host() else None


def is_list(link, ticked):
    return ticked or QUrl(link).path() == "/playlist"  # el enlace de la lista en sí es siempre la lista entera


def no_x264(ffmpeg):
    """El ffmpeg que instala AnimeR (LGPL) no trae libx264: un trozo saldría en MPEG-4 antiguo y borroso, sin avisar. Se le pide su otro H.264."""
    out = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, timeout=30, **({"creationflags": subprocess.CREATE_NO_WINDOW} if WIN else {})).stdout
    # shortcut: calidad fija 23 (parecida a la de libx264) y solo para MP4; un trozo de una web que dé .webm sin separar sonido fallaría
    return ["--downloader-args", "ffmpeg_o:-c:v libopenh264 -rc_mode off -qmin 23 -qmax 23"] if b" libx264 " not in out and b" libopenh264 " in out else []


def arguments(link, *, audio, q, playlist, subs, start, end, dest, ffmpeg, proxy=""):
    a, b = seconds(start), seconds(end)
    cut, name = [], ""
    if a >= 0 or b >= 0:
        # sin fotogramas clave forzados, el corte de un vídeo empieza segundos antes o después; recodifica, así que tarda más
        cut = ["--download-sections", f"*{max(a, 0)}-{'inf' if b < 0 else b}", *([] if audio else ["--force-keyframes-at-cuts", *no_x264(ffmpeg)])]
        # nombre propio: si no, chocaría con el vídeo entero ya bajado
        name = f" ({'inicio' if a < 0 else start.strip().replace(':', '.')} a {'final' if b < 0 else end.strip().replace(':', '.')})"
    return [*(["-x", "--audio-format", "mp3", "--audio-quality", AUDIO[q][1]] if audio else ["-f", "bv*+ba/b", *VIDEO[q][1], "--merge-output-format", "mp4"]),
            # una lista va a su subcarpeta, numerada; los valores por defecto evitan «NA\NA - título» en un vídeo suelto con la casilla marcada
            *(["--yes-playlist", "-o", "%(playlist_title|.)s/%(playlist_index&{:03d} - |)s%(title)s" + name + ".%(ext)s"] if is_list(link, playlist)
              else ["--no-playlist", "-o", "%(title)s" + name + ".%(ext)s"]),
            *cut,
            # primero los reales y, si no hay, los automáticos (la original solo mete estos). no-keep-subs: sin .vtt sueltos junto al MP4
            *(["--write-subs", "--compat-options", "no-keep-subs", "--write-auto-subs", "--sub-langs", "es,en", "--embed-subs"] if subs and not audio else []),
            # ni archivos de configuración ni plugins (son código); y un título malicioso no puede dar rutas raras
            "--ignore-config", "--no-plugin-dirs", "--windows-filenames", "--trim-filenames", "150", "--newline",
            "--embed-thumbnail", "--convert-thumbnails", "jpg", "--embed-metadata", "--ffmpeg-location", ffmpeg,
            "-P", str(dest), "-P", f"temp:{dest / '.a-medias'}",
            "--encoding", "utf-8",  # si no, los títulos en japonés salen en blanco en el registro
            *(["--proxy", proxy] if proxy else []), "--", link]


class Links(QPlainTextEdit):
    enter = pyqtSignal()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not e.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier):
            return self.enter.emit()
        super().keyPressEvent(e)


class Panel(QScrollArea):
    line, ended = pyqtSignal(str), pyqtSignal(int)
    changed = pyqtSignal()  # yt-dlp se está instalando, se ha instalado o se ha borrado: lo miran el menú y Ajustes

    def __init__(self, win):
        super().__init__()
        self.win = win  # la ventana: ajustes, trabajos en segundo plano e instalación de ffmpeg
        self.proc, self.after, self.temp, self.installing = None, None, None, False
        self.cancelled = self.closing = False
        self.pending, self.failed, self.total, self.info, self.last_error, self.errors, self.already = [], [], 0, "", "", 0, 0
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        self.setWidget(body)
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 4, 0)

        def row(*ws, stretch=None):
            h = QHBoxLayout()
            for w in ws:
                h.addWidget(w, int(w is stretch))
            if stretch is None:
                h.addStretch(1)
            return h

        def button(text, fn, tip=""):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda: fn())
            return b
        head = QLabel("Pega uno o varios enlaces (YouTube, TikTok, Instagram, X…), uno por línea, y pulsa Descargar o Enter. "
                      f"Se guarda en {os.path.join(out_dir().parent.name, out_dir().name)}.")
        head.setToolTip(html.escape(str(out_dir())))
        head.setWordWrap(True)
        self.links = Links()
        self.links.setPlaceholderText("https://…")
        self.links.setAccessibleName("Enlaces para descargar")
        self.links.setFixedHeight(62)
        self.links.enter.connect(self.start)
        self.go = button("Descargar", self.start)
        self.go.setObjectName("primary")
        self.cancel_btn = button("Cancelar", self.cancel, "Para la descarga y borra lo que esté a medias")
        self.cancel_btn.setEnabled(False)
        st = win.st
        self.audio, self.playlist, self.subs = QCheckBox("Solo audio (MP3)"), QCheckBox("Lista de reproducción completa"), QCheckBox("Subtítulos (español/inglés)")
        for box, key in ((self.audio, "ytdl_audio"), (self.playlist, "ytdl_list"), (self.subs, "ytdl_subs")):
            box.setChecked(st[key])
            box.toggled.connect(lambda on, key=key: self.win.st.update({key: on}))
        self.quality = QComboBox()
        self.quality.setAccessibleName("Calidad de la descarga")
        self.quality.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.quality.activated.connect(lambda i: self.win.st.update({"ytdl_aq" if self.audio.isChecked() else "ytdl_vq": i}))
        self.audio.toggled.connect(self.fill_quality)
        self.start_at, self.end_at = QLineEdit(), QLineEdit()
        for box, name, empty in ((self.start_at, "Desde", "inicio"), (self.end_at, "Hasta", "final")):
            box.setFixedWidth(76)
            box.setPlaceholderText(empty)
            box.setAccessibleName(name)
            box.returnPressed.connect(self.start)
        hint = QLabel("como 1:20 o 1:02:30")
        hint.setObjectName("head")
        hint.setWordWrap(True)
        self.opts = QWidget()
        o = QVBoxLayout(self.opts)
        o.setContentsMargins(0, 0, 0, 0)
        o.addLayout(row(self.audio, self.quality, stretch=self.quality))
        o.addWidget(self.playlist)
        o.addWidget(self.subs)
        o.addLayout(row(QLabel("Desde"), self.start_at, QLabel("Hasta"), self.end_at, hint, stretch=hint))
        self.state = QLabel()
        self.state.setObjectName("head")
        self.bar = QProgressBar()
        self.bar.setFixedHeight(8)
        self.bar.setTextVisible(False)
        self.bar.setAccessibleName("Progreso de la descarga")
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setAccessibleName("Registro de la descarga")
        self.log.setMinimumHeight(90)
        self.log.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)  # ocupa lo que sobre, sin obligar a desplazarse
        self.log.setFont(QFont("Consolas" if WIN else "Menlo", 9))
        self.log.setStyleSheet("font-family:Consolas,Menlo,monospace;font-size:12px")  # el tema pone su letra a todo
        self.update_btn = button("Actualizar", self.update_engine, "Pone yt-dlp al día: es lo primero que hay que probar si las descargas fallan")
        v.addWidget(head)
        v.addWidget(self.links)
        v.addLayout(row(self.go, self.cancel_btn))
        v.addWidget(self.opts)
        v.addWidget(self.state)
        v.addWidget(self.bar)
        v.addWidget(self.log, 1)
        v.addLayout(row(button("Abrir carpeta", self.open_folder), self.update_btn))
        self.fill_quality()
        self.line.connect(self.append)
        self.ended.connect(self.finished)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        body = self.widget()
        body.setMinimumHeight(body.layout().minimumHeightForWidth(self.viewport().width()))  # con los textos ya partidos en líneas

    def event(self, e):
        # escribiendo o con el foco aquí, las teclas sueltas (Espacio, N, F…) son de este panel y no del reproductor
        if e.type() == QEvent.Type.ShortcutOverride and e.key() not in (Qt.Key.Key_Escape, Qt.Key.Key_F1) and not e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            e.accept()
            return True
        return super().event(e)

    def fill_quality(self, *_):
        audio = self.audio.isChecked()
        names = [n for n, _ in (AUDIO if audio else VIDEO)]
        self.quality.clear()
        self.quality.addItems(names)
        i = self.win.st["ytdl_aq" if audio else "ytdl_vq"]
        self.quality.setCurrentIndex(i if 0 <= i < len(names) else 2 if audio else 3)
        self.subs.setEnabled(not audio)  # los subtítulos solo caben en un MP4

    def dest(self):
        return out_dir() / ("mp3" if self.audio.isChecked() else "video")

    def open_folder(self):
        self.dest().mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.dest())))

    def busy(self):
        return bool(self.proc or self.installing)

    def add_link(self, link):
        if self.busy():
            return self.win.status.showMessage("Hay una descarga en curso: espera a que termine para añadir otro enlace", 6000)
        have = self.links.toPlainText().split()
        if link not in have:
            self.links.setPlainText("\n".join([*have, link]))

    # --- motor ---
    def need_engine(self, then):
        """Ejecuta `then` con yt-dlp instalado; si falta, pregunta. Sin un sí no se baja nada."""
        if engine().is_file():
            return then()
        if self.installing:
            return self.win.status.showMessage("«Descargar vídeos» se está descargando: espera a que termine", 6000)
        if not self.offer():
            return self.append("Sin yt-dlp no se puede descargar. No se ha instalado nada.")
        self.lock(True)
        self.installing = True
        self.append("Instalando yt-dlp…")
        self.changed.emit()

        def done(_):
            self.installing = False
            self.append("✔ yt-dlp instalado.")
            self.lock(False)
            self.changed.emit()
            then()

        def bad(msg):
            self.installing = False
            text = f"No se pudo instalar yt-dlp. {why(msg) if why(msg) == REASONS[0][1] else msg}"
            self.append(f"✖ {text}")
            self.lock(False)
            self.changed.emit()
            self.warn(text)  # este panel puede no estar a la vista
        self.win.run(install, done, bad=bad)

    def offer(self):
        """Explica qué es y pregunta: True = descargarlo."""
        box = QMessageBox(QMessageBox.Icon.Information, "Descargar vídeos", "Guarda en tu ordenador vídeos o solo su audio (MP3) de YouTube, TikTok, Instagram, X y otras webs, pegando el enlace.",
                          parent=QApplication.activeWindow() or self.win)
        box.setInformativeText(f"Funciona con yt-dlp, un programa gratuito y aparte de AnimeR. Se descarga su versión oficial de github.com/yt-dlp/yt-dlp (unos {MB} MB) y se comprueba antes de usarla.\n\n"
                               + ("" if shutil.which("ffmpeg") else "La primera vez que lo uses te pedirá también ffmpeg (unos 80 MB).\n\n")
                               + "Al terminar aparece «Descargar vídeos» en el menú principal. Puedes borrarlo cuando quieras desde Ajustes.")
        yes = box.addButton("Descargar", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(yes)
        box.exec()
        return box.clickedButton() is yes

    def remove_engine(self):
        try:
            shutil.rmtree(engine().parent)
        finally:
            self.changed.emit()

    def update_engine(self):
        if self.busy():
            return
        self.log.clear()
        self.cancelled = False  # una descarga cancelada antes no debe hacer que esto diga «Cancelado»
        self.state.clear()

        def then():
            self.temp = None
            proxy = self.win.st["proxy"]
            self.launch(["-U", "--ignore-config", "--no-plugin-dirs", "--encoding", "utf-8", *(["--proxy", proxy] if proxy else [])],
                        lambda code: (self.append("\n✔ yt-dlp al día." if code == 0 else "\nLee el mensaje de arriba."), self.lock(False)))
        self.need_engine(then)

    # --- descargar ---
    def start(self):
        if self.busy():
            return
        if self.win.installing:
            return self.append("Se está instalando ffmpeg: espera a que termine y vuelve a pulsar Descargar.")
        links = []
        for t in self.links.toPlainText().split():
            link = clean_link(t)
            if not link:
                return self.warn(f"Esto no es un enlace válido:\n{t}")
            links.append(link)
        if not links:
            return self.warn("Pega al menos un enlace.")
        a, b = seconds(self.start_at.text()), seconds(self.end_at.text())
        if -2 in (a, b):
            return self.warn("Escribe el tiempo como 1:20 (minutos:segundos) o 1:02:30 (horas:minutos:segundos).")
        if a >= 0 and 0 <= b <= a:
            return self.warn("«Hasta» tiene que ser después de «Desde».")
        self.log.clear()
        self.need_engine(lambda: self.need_ffmpeg(lambda: self.begin(links)))

    def warn(self, text):
        box = QMessageBox(QMessageBox.Icon.Warning, "Descargar vídeos", text, parent=QApplication.activeWindow() or self.win)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.exec()

    def need_ffmpeg(self, then):
        """El MP3, unir vídeo y audio y la miniatura necesitan ffmpeg."""
        if shutil.which("ffmpeg"):
            return then()
        if not WIN:  # la app de Mac lo lleva dentro; esto solo pasa desde código
            return self.append("Falta ffmpeg (hace falta para el MP3, para unir vídeo y audio y para la miniatura).")
        self.append("Falta ffmpeg (hace falta para el MP3, para unir vídeo y audio y para la miniatura).")
        self.win.offer_ffmpeg(then)

    def begin(self, links):
        if self.busy():
            return
        self.pending, self.total, self.failed, self.cancelled = links, len(links), [], False
        self.next()

    def next(self):
        if self.cancelled or not self.pending:
            if not self.cancelled and self.total > 1 and self.failed:
                self.append(f"\n=== Fallaron {len(self.failed)} de {self.total} enlaces:\n" + "\n".join(self.failed))
            return self.idle()
        link = self.pending.pop(0)
        n = self.total - len(self.pending)
        self.info = f"Enlace {n} de {self.total}" if self.total > 1 else ""
        self.state.setText(self.info)
        if self.info:
            self.append(("\n" if n > 1 else "") + f"=== {self.info}: {link}")
        self.bar.setValue(0)
        self.last_error, self.errors, self.already = "", 0, 0
        dest = self.dest()
        self.temp = dest / ".a-medias"  # solo nuestro: cancelar lo borra entero. A «video» o «mp3» solo llega lo terminado
        audio = self.audio.isChecked()
        self.launch(arguments(link, audio=audio, q=self.quality.currentIndex(), playlist=self.playlist.isChecked(), subs=self.subs.isChecked(),
                              start=self.start_at.text(), end=self.end_at.text(), dest=dest, ffmpeg=shutil.which("ffmpeg"), proxy=self.win.st["proxy"]),
                    lambda code: (self.append("\n" + self.outcome(code, link)), self.next()))

    def outcome(self, code, link):
        whole = is_list(link, self.playlist.isChecked())
        if code == 0:
            return ("✔ Listo." if not self.already else "✔ Ya lo tenías: no se ha vuelto a bajar." + REDO if not whole
                    else f"✔ Listo. Ya tenías {self.already} y no se han vuelto a bajar." + REDO)
        reason = why(self.last_error)
        self.failed.append(f"{link}\n   {reason}")
        return (f"✖ La lista no se bajó entera (errores: {self.errors}). El último: " if whole and self.errors else "✖ No se pudo bajar. ") + reason

    def lock(self, on):
        """Durante una descarga las opciones no cambian."""
        for w in (self.go, self.update_btn, self.opts):
            w.setEnabled(not on)
        self.links.setReadOnly(on)
        self.cancel_btn.setEnabled(on and bool(self.proc))

    def idle(self):
        if self.temp:
            try:
                self.temp.rmdir()  # si una descarga fallida dejó algo se conserva: yt-dlp sigue desde ahí
            except OSError:
                pass
        self.state.clear()
        self.lock(False)

    # --- proceso ---
    def launch(self, args, after):
        out_dir().mkdir(parents=True, exist_ok=True)
        self.after = after
        try:
            # PYINSTALLER_RESET_ENVIRONMENT: yt-dlp.exe también es de PyInstaller y, si no, usaría la carpeta temporal de AnimeR
            p = subprocess.Popen([str(engine()), *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=out_dir(),
                                 env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
                                 **({"creationflags": subprocess.CREATE_NO_WINDOW} if WIN else {"start_new_session": True}))
        except OSError as e:
            self.append(f"No se pudo abrir yt-dlp: {e}\nQuítalo en Ajustes y vuelve a descargar para instalarlo de nuevo.")
            self.pending = []
            return self.idle()
        self.proc = p
        self.lock(True)

        def read():
            for raw in p.stdout:
                self.line.emit(raw.decode("utf-8", "replace").rstrip("\r\n"))
            self.ended.emit(p.wait())
        threading.Thread(target=read, daemon=True).start()

    def finished(self, code):
        if self.closing:
            return
        self.proc = None
        if self.cancelled:
            self.append("\n✖ Cancelado.")
            self.delete_partials()
            return self.idle()
        if code == 0:
            self.bar.setValue(100)
        self.after(code)

    def append(self, line):
        if self.closing or "JavaScript runtime" in line:
            return
        if m := re.match(r"\[download\]\s+([\d.]+)%", line):  # el progreso mueve la barra en vez de llenar el registro
            return self.bar.setValue(int(min(100, float(m[1]))))
        if m := re.match(r"\[download\] Downloading (?:item|video) (\d+) of (\d+)", line):
            self.state.setText(" · ".join(x for x in (self.info, f"Vídeo {m[1]} de {m[2]}") if x))
            self.bar.setValue(0)
        if line.startswith("ERROR:"):
            self.last_error = line
            self.errors += 1
        # las mismas palabras sobre .a-medias son un trozo que se retoma, no un vídeo que ya tenías
        if line.endswith("has already been downloaded") and ".a-medias" not in line:
            self.already += 1
        self.log.appendPlainText(line)

    def cancel(self):
        self.cancelled = True
        self.pending = []
        self.kill()

    def kill(self):
        """yt-dlp abre ffmpeg: se mata el árbol entero."""
        if not self.proc:
            return
        try:
            if WIN:
                subprocess.run([os.path.join(os.environ["SystemRoot"], "System32", "taskkill.exe"), "/T", "/F", "/PID", str(self.proc.pid)],
                               capture_output=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
            else:
                os.killpg(self.proc.pid, signal.SIGKILL)
        except (OSError, subprocess.TimeoutExpired):
            pass  # ya había terminado

    def delete_partials(self):
        for _ in range(10):  # lo que se acaba de matar puede retener sus archivos un momento
            if not self.temp or not self.temp.exists():
                return
            shutil.rmtree(self.temp, ignore_errors=True)
            if self.temp.exists():
                time.sleep(.2)

    def can_close(self):
        """AnimeR se va a cerrar: False si hay una descarga y el usuario prefiere seguir."""
        if not self.proc:
            return True
        if QMessageBox.question(self, "Descargar vídeos", "Hay una descarga en curso. ¿Cancelarla y salir?") != QMessageBox.StandardButton.Yes:
            return False
        if self.proc:  # pudo terminar mientras se preguntaba
            self.closing = True
            self.cancel()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                pass
            self.delete_partials()
        return True
