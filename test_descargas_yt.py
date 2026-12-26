"""«Descargar vídeos» sin red ni yt-dlp real: python test_descargas_yt.py. Usa un HOME temporal."""
import hashlib
import os
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

home = tempfile.mkdtemp(prefix="animer-test-")
os.environ["HOME"] = os.environ["USERPROFILE"] = home
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

import app as A
import config
import descargas_yt as D
import sources as S

assert str(config.DIR).startswith(home) and str(D.out_dir()).startswith(home) and D.out_dir() != config.DOWNLOADS

# --- los mismos argumentos que Descargador.cs (copiados de allí), más --encoding, los subtítulos reales y, si hay, --proxy ---
tail = '--ignore-config --no-plugin-dirs --windows-filenames --trim-filenames 150 --newline --embed-thumbnail --convert-thumbnails jpg --embed-metadata --ffmpeg-location "FF" -P "D" -P "temp:T" --encoding utf-8 '
base = dict(audio=False, q=3, playlist=False, subs=False, start="", end="", dest=Path("D"), ffmpeg="FF")
L = "https://www.youtube.com/watch?v=a&list=b"
for change, link, want in (
    ({}, L, '-f "bv*+ba/b" -S "res:1080,vcodec:h264,acodec:m4a" --merge-output-format mp4 --no-playlist -o "%(title)s.%(ext)s" '),
    ({"q": 4, "subs": True}, L, '-f "bv*+ba/b" --merge-output-format mp4 --no-playlist -o "%(title)s.%(ext)s" --write-subs --compat-options no-keep-subs --write-auto-subs --sub-langs "es,en" --embed-subs '),
    ({"audio": True, "q": 2, "subs": True, "playlist": True}, L, '-x --audio-format mp3 --audio-quality 320K --yes-playlist -o "%(playlist_title|.)s/%(playlist_index&{:03d} - |)s%(title)s.%(ext)s" '),
    ({"q": 0, "start": "1:20", "end": "1:02:30"}, L, '-f "bv*+ba/b" -S "res:360,vcodec:h264,acodec:m4a" --merge-output-format mp4 --no-playlist -o "%(title)s (1.20 a 1.02.30).%(ext)s" --download-sections "*80-3750" --force-keyframes-at-cuts '),
    ({"audio": True, "q": 0, "start": "90"}, L, '-x --audio-format mp3 --audio-quality 128K --no-playlist -o "%(title)s (90 a final).%(ext)s" --download-sections "*90-inf" '),
    ({"audio": True, "q": 1, "end": "0:30"}, "https://youtube.com/playlist?list=b", '-x --audio-format mp3 --audio-quality 192K --yes-playlist -o "%(playlist_title|.)s/%(playlist_index&{:03d} - |)s%(title)s (inicio a 0.30).%(ext)s" --download-sections "*0-30" '),
    ({"proxy": "socks5://h:1"}, L, None)):
    with patch.object(D.subprocess, "run", return_value=MagicMock(stdout=b" V....D libx264  \n V....D libopenh264  ")):
        got = D.arguments(link, **{**base, **change})
    if want is None:
        assert got[-4:] == ["--proxy", "socks5://h:1", "--", link]
        continue
    assert got == [x.replace("temp:T", "temp:" + str(Path("D") / ".a-medias")) for x in shlex.split(want + tail)] + ["--", link], (got, want)

for encoders, extra in ((b" V....D libopenh264  ", True), (b" V....D h264_mf  ", False)):  # el ffmpeg LGPL: un trozo, en H.264 y no en MPEG-4 antiguo
    with patch.object(D.subprocess, "run", return_value=MagicMock(stdout=encoders)):
        assert any("libopenh264" in x for x in D.arguments(L, **{**base, "end": "10"})) == extra
        assert not any("libopenh264" in x for x in D.arguments(L, **{**base, "end": "10", "audio": True, "q": 0}))
assert [D.seconds(x) for x in ("", " 90 ", "1:20", "1:02:30", "a", "1:2:3:4", "-5", "١:٢٠")] == [-1, 90, 80, 3750, -2, -2, -2, -2]
assert D.clean_link('https://x.com/a"--exec=calc') == "https://x.com/a%22--exec=calc" and D.clean_link(L) == L
assert not any(D.clean_link(x) for x in ("hola", "--exec", "file:///c:/x", "ftp://x.com/a", "https://", "javascript:1"))
assert D.why("ERROR: [youtube] a: Private video. Sign in if you've been granted access") == "Es privado."
assert "conexión" in D.why("ERROR: <urlopen error [Errno 11001] getaddrinfo failed>") and "Actualizar" in D.why("ERROR: otra cosa")

# --- instalar el motor: solo GitHub y solo si la suma coincide ---
rel, exe = D.REPO + "2026.01.01/", b"MZ motor"
for name, sums, ok in (("bueno", f"{'0' * 64}  otro\n{hashlib.sha256(exe).hexdigest()}  {D.ASSET}\n", True),
                       ("manipulado", f"{'0' * 64}  {D.ASSET}\n", False), ("sin suma", f"{'0' * 64}  otro\n", False)):
    pages = {"https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest": {"tag_name": "2026.01.01"}, rel + "SHA2-256SUMS": sums, rel + D.ASSET: exe}

    def request(self, method, url, **k):
        r = MagicMock(is_redirect=False, url=url, text=pages[url])
        r.__enter__.return_value = r
        r.json.return_value = pages[url]
        r.iter_content.side_effect = lambda n: iter([pages[url]])
        return r
    D.engine().unlink(missing_ok=True)
    with patch("requests.Session.request", request), patch.object(S, "_check_dns"):
        try:
            D.install()
        except ValueError:
            pass
    assert D.engine().is_file() == ok and not D.engine().with_suffix(".new").exists(), name
try:
    D.update._get("https://github.com/otro/yt-dlp/releases/download/1/yt-dlp.exe", "no-se-crea", D.REPO)
    raise SystemExit("FALLO: bajó de otro repositorio")
except ValueError:
    pass
D.engine().unlink(missing_ok=True)

# --- la ventana, con un yt-dlp de mentira ---
fake = Path(home) / "fake.py"
fake.write_text(r'''
import subprocess, sys, time
from pathlib import Path
link, out = sys.argv[-1], lambda s: print(s, flush=True)
sys.stdout.reconfigure(encoding="utf-8")
if "-U" in sys.argv: out("yt-dlp is up to date"); sys.exit(0)
dest = Path(sys.argv[sys.argv.index("-P") + 1]); temp = dest / ".a-medias"; temp.mkdir(parents=True, exist_ok=True)
print("WARNING: No supported JavaScript runtime", file=sys.stderr)
if "privado" in link: out("ERROR: [x] Private video"); sys.exit(1)
if "/playlist" in link:
    out("[download] Downloading item 2 of 3"); out("[download] a has already been downloaded"); sys.exit(0)
if "tengo" in link: out(r"[download] C:\v\日本語.mp4 has already been downloaded"); sys.exit(0)
if "retoma" in link: out(f"[download] {temp / 'x.f1.mp4'} has already been downloaded")
if "largo" in link:
    (temp / "x.part").write_text("x")
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    out(f"hijo {child.pid}"); out("[download]  45.3% of 10MiB"); time.sleep(60)
(dest / "日本語.mp4").write_text("x"); out("[download] 100% of 1MiB")
''', encoding="utf-8")
A.Player.init_vlc = lambda self: setattr(self, "player", MagicMock())
config.save_settings({**config.DEFAULTS, "check_updates": False})
qt = QApplication(sys.argv)
w = A.Player()
w.timer.stop()
w.offer_pending = lambda: None
w.show()
p, ran, asks, answer = w.ytdl, [], [], [QMessageBox.StandardButton.No]
w.run = lambda fn, ok, *a, bad=None: ran.append((fn, ok, bad))
QMessageBox.question = lambda *a: (asks.append(a[2]), answer[0])[1]
p.warn = lambda text: asks.append(text)
D.shutil.which = lambda n: "FF" if n == "ffmpeg" else None
popen = subprocess.Popen


class Fake(popen):
    def __init__(self, cmd, **k):
        if cmd[0] == str(D.engine()):
            assert k["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
            cmd = [sys.executable, str(fake), *cmd[1:]]
        super().__init__(cmd, **k)


subprocess.Popen = Fake


def wait(until, s=15):
    t = time.time()
    while time.time() - t < s:
        qt.processEvents()
        if until():
            return True
        time.sleep(.01)
    raise SystemExit("FALLO: no terminó\n" + p.log.toPlainText())


def go(*links):
    p.links.setPlainText("\n".join(links))
    p.start()
    wait(lambda: not p.busy())
    return p.log.toPlainText()


w.show_ytdl()
assert w.stage.currentWidget() is p and w.sec_dl.isChecked()
for text, a, b, say in (("", "", "", "al menos un enlace"), ("hola", "", "", "enlace válido"), (L, "x", "", "1:20"), (L, "2:00", "1:00", "después")):
    p.links.setPlainText(text), p.start_at.setText(a), p.end_at.setText(b)
    p.start()
    assert say in asks[-1], asks
p.start_at.clear(), p.end_at.clear()

# sin descargar no está en el menú; Ajustes explica qué es y sin un sí no se baja nada
w.stage.setCurrentWidget(w.home)
assert w.sec_dl.isHidden()
d = A.SettingsDialog(w.st, w)
shown, press = [], ["Cancelar"]


def box_exec(box):
    shown.append(box.text() + box.informativeText())
    next(b for b in box.buttons() if b.text() == press[0]).click()


with patch.object(QMessageBox, "exec", box_exec):
    d.engine_btn.click()
    assert not ran and d.engine_btn.isEnabled() and "github.com/yt-dlp/yt-dlp" in shown[0] and f"{D.MB} MB" in shown[0]
    press[0] = "Descargar"
    d.engine_btn.click()
assert ran[0][0] is D.install and not d.engine_btn.isEnabled() and w.sec_dl.isHidden()
assert not A.SettingsDialog(w.st, w).engine_btn.isEnabled(), "otra ventana de Ajustes tampoco lo pide dos veces"
D.engine().parent.mkdir(parents=True, exist_ok=True)
D.engine().write_bytes(b"MZ")
ran[0][1](None)
assert not w.sec_dl.isHidden() and d.engine_btn.isEnabled() and d.engine_btn.text().startswith("Borrar")

# borrarlo pregunta dos veces; con un «No» en cualquiera sigue ahí
w.show_ytdl()
for replies, left in ((["No"], True), (["Yes", "No"], True), (["Yes", "Yes"], False)):
    asks.clear()
    replies = [QMessageBox.StandardButton[r] for r in replies]
    with patch.object(QMessageBox, "question", lambda *a: (asks.append(a[2]), replies.pop(0))[1]):
        d.engine_btn.click()
    assert not replies and D.engine().exists() is left and w.sec_dl.isHidden() is not left
assert w.stage.currentWidget() is w.home and d.engine_btn.text().startswith("Descargar")

# si falta al usarlo, se ofrece otra vez; con un sí se instala y sigue solo
ran.clear(), w.show_ytdl()
yes = [False]
p.offer = lambda: yes[0]
assert "No se ha instalado nada" in go(L) and not ran
yes[0] = True
answer[0] = QMessageBox.StandardButton.Yes
p.start()
assert ran[0][0] is D.install and p.busy() and not p.go.isEnabled()
ran[0][2]("ValueError: la suma no coincide")
assert "la suma no coincide" in p.log.toPlainText() and p.go.isEnabled() and not p.busy()
p.start()
D.engine().parent.mkdir(parents=True, exist_ok=True)
D.engine().write_bytes(b"MZ")
ran[-1][1](None)
wait(lambda: not p.busy())
assert "✔ Listo." in p.log.toPlainText() and "JavaScript" not in p.log.toPlainText() and p.bar.value() == 100
assert (D.out_dir() / "video" / "日本語.mp4").exists() and not (D.out_dir() / "video" / ".a-medias").exists()

assert "Ya lo tenías" in go("https://x.com/tengo") and "日本語" in p.log.toPlainText()
assert "✔ Listo." in go("https://x.com/retoma") and "Ya lo" not in p.log.toPlainText(), "un trozo retomado no es un vídeo que ya tenías"
assert "Ya tenías 1 y no se han" in go("https://youtube.com/playlist?list=b")
text = go("https://x.com/1", "https://x.com/privado", "https://x.com/3")
assert "=== Enlace 3 de 3" in text and text.rstrip().endswith("=== Fallaron 1 de 3 enlaces:\nhttps://x.com/privado\n   Es privado.")
p.audio.setChecked(True)
go("https://x.com/1")
assert (D.out_dir() / "mp3" / "日本語.mp4").exists() and not p.subs.isEnabled() and p.quality.currentText().startswith("320")
p.audio.setChecked(False)

# falta ffmpeg: se ofrece, y al instalarse sigue con la descarga
D.shutil.which = lambda n: None
if D.WIN:
    p.links.setPlainText("https://x.com/1")
    p.start()
    assert "ffmpeg" in asks[-1] and ran[-1][0] is S.install_ffmpeg and w.installing
    D.shutil.which = lambda n: "FF"
    ran[-1][1](None)
    wait(lambda: not p.busy())
    assert "✔ Listo." in p.log.toPlainText() and not w.installing
D.shutil.which = lambda n: "FF"


def alive(pid):
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"] if D.WIN else ["ps", "-p", str(pid)], capture_output=True).stdout
    return str(pid).encode() in out


def long():
    p.links.setPlainText("https://x.com/largo\nhttps://x.com/2")
    p.start()
    wait(lambda: p.bar.value() == 45)
    return int(p.log.toPlainText().split("hijo ")[1].split()[0]), p.temp


# cancelar: mata también a los hijos, borra lo que está a medias y no sigue con los demás
pid, temp = long()
assert alive(pid) and not p.opts.isEnabled() and p.cancel_btn.isEnabled() and p.state.text() == "Enlace 1 de 2"
p.add_link("https://x.com/otro")
assert "otro" not in p.links.toPlainText()
p.cancel()
wait(lambda: not p.busy())
assert not alive(pid) and not temp.exists() and "✖ Cancelado." in p.log.toPlainText() and "Enlace 2" not in p.log.toPlainText() and p.opts.isEnabled()
p.update_engine()
wait(lambda: not p.busy())
assert "✔ yt-dlp al día." in p.log.toPlainText() and "Cancelado" not in p.log.toPlainText()

# las teclas sueltas no llegan al reproductor mientras se usa el panel
w.activateWindow()
p.playlist.setFocus()
w.player.reset_mock()
before = p.playlist.isChecked()
QTest.keyClick(p.playlist, Qt.Key.Key_Space)
assert p.playlist.isChecked() is not before and w.stage.currentWidget() is p
p.links.clear()
QTest.keyClicks(p.links, "nf")
assert p.links.toPlainText() == "nf"
p.links.clear()

# Ajustes puede quitarlo, y no mientras se usa
QMessageBox.information = lambda *a: asks.append(a[2])
pid, temp = long()
d = A.SettingsDialog(w.st, w)
d.engine_btn.click()
assert D.engine().exists() and "en curso" in asks[-1]

# cerrar a mitad: pregunta; con «No» sigue abierta (y no se aplica una actualización), con «Sí» no deja nada
answer[0] = QMessageBox.StandardButton.No
with patch.object(A.update, "apply") as apply:
    w.update_apply("x")
    assert w.isVisible() and alive(pid) and not apply.called and not w.closing
answer[0] = QMessageBox.StandardButton.Yes
w.st["ytdl_vq"] = 1
assert w.close() and not alive(pid) and not temp.exists()
st = config.load_settings()
assert st["ytdl_vq"] == 1 and st["ytdl_list"] is not before, "recuerda las opciones"
p.proc = None
d.engine_btn.click()
assert not D.engine().exists()
print("OK")
