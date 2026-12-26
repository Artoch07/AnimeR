"""Regresiones de la ventana (sin red ni VLC real). Usa un HOME temporal: no toca ajustes, historial ni descargas reales."""
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

home = tempfile.mkdtemp(prefix="animer-test-")
os.environ["HOME"] = os.environ["USERPROFILE"] = home
os.environ["QT_QPA_PLATFORM"] = "offscreen"

import vlc
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import app as A
import bookmarks as bm_mod
import config
import library as lib
import sources as S
import update

config.DIR = Path(home) / "datos"  # por si config.DIR es una ruta fija: las pruebas nunca tocan datos reales
config.SETTINGS_FILE, config.RESUME_FILE, config.HISTORY_FILE = (config.DIR / n for n in ("settings.json", "resume.json", "history.json"))
config.DOWNLOADS = Path(home) / "Videos" / "AnimeR_animes"
assert str(config.DIR).startswith(home) and str(config.DOWNLOADS).startswith(home)
update.cleanup = lambda: None
A.Player.init_vlc = lambda self: setattr(self, "player", MagicMock())
config.save_settings({**config.DEFAULTS, "check_updates": False})
qt = QApplication(sys.argv)
w = A.Player()
w.timer.stop()
calls, bads = [], []
w.run = lambda fn, ok, *a, bad=None: (calls.append((fn, a)), bads.append(bad))
for m, v in {"get_position": 0.5, "get_time": 0, "get_length": 0, "video_get_spu_count": 0}.items():
    getattr(w.player, m).return_value = v
eps = lambda: [{"title": f"Ep {n}", "show": "X", "html": f"https://animeav1.com/media/x/{n}", "qualities": None, "subs": []} for n in range(1, 8)]
failed = []


def check(name, ok):
    print("ok  " if ok else "FAIL", name)
    ok or failed.append(name)


# autoplay: VLC sigue en Ended mientras se resuelve el siguiente
w.eps = eps()
w.play(0)
w.loading = False  # el 1 ya cargó y ha terminado
w.player.get_state.return_value = vlc.State.Ended
for _ in range(5):
    w.tick()
check("autoplay avanza un solo episodio", w.i == 1)
w.player.get_state.return_value = vlc.State.Paused

# si ningún servidor resuelve, no se queda "cargando" para siempre
w.play(0)
bads[-1]("sin servidores")
check("un fallo total libera loading", not w.loading)
w.play(1)

# posición guardada de una serie que ya está en el historial
w.source = "https://animeav1.com/media/x"
config.save_resume(w.source, 1, 123000)
seeks = []
real_play, w.play = w.play, lambda i, qidx=0, seek=0, failed={}: seeks.append((i, seek))
w.loaded(S.Eps(eps()))
check("se reanuda en el minuto guardado", seeks == [(1, 123000)])
w.play = real_play

# buscar otra serie mientras se ve una
w.eps = eps()
w.play(2)
w.loaded(S.Eps([{"title": f"Serie {n}", "open": f"https://animeav1.com/media/s{n}", "qualities": None, "subs": []} for n in range(5)]))
calls.clear()
w.player.get_state.return_value = vlc.State.Ended
w.tick()
check("autoplay no abre un resultado de búsqueda", not calls)
w.player.get_state.return_value = vlc.State.Playing
w.player.get_position.return_value = 0.95
w.st["del_series"], w.eps, w.cur_seen = True, [], False
try:
    w.tick()
    check("tick con la lista vacía no revienta", True)
except IndexError:
    check("tick con la lista vacía no revienta", False)
w.st["del_series"] = False
w.player.get_state.return_value = vlc.State.Paused

# un clic = una sola carga
w.eps = eps()
w.fill_list()
w.loading = False
w.show()
qt.processEvents()
calls.clear()
pos = w.list.visualItemRect(w.list.item(3)).center()
QTest.mouseClick(w.list.viewport(), Qt.MouseButton.LeftButton, pos=pos)
qt.processEvents()
QTest.mouseDClick(w.list.viewport(), Qt.MouseButton.LeftButton, pos=pos)
QTest.mouseRelease(w.list.viewport(), Qt.MouseButton.LeftButton, pos=pos)
qt.processEvents()
check("doble clic no resuelve dos veces", sum(fn is S.resolve for fn, _ in calls) == 1)

# cola de descargas tras cancelar
w.dlq, w.dl_busy = [], False
a, b = eps()[:2]
w.enqueue(a)
w.dl_cancel()
w.enqueue(b)
w.dl_fail("Blocked: Cancelado")
check("la cola sigue tras cancelar", w.dl_busy and w.dl_cur is b)
check("la descarga no comparte el dict con el reproductor", all(a_[1] is not b for fn, a_ in calls if fn is S.save))

# reproducir descargas no debe pisar la posición de la serie web
f = config.DOWNLOADS / "X" / "a.mp4"
f.parent.mkdir(parents=True)
f.write_bytes(b"x")
lib.add(a, f, "0")
config.save_resume("https://animeav1.com/media/x", 1, 123000)
w.fill_dl()
w.dl_open(w.dltree.topLevelItem(0))
w.loading = False
w.save_resume()
check("ver una descarga no pisa la reanudación", config.load_resume().get("ms") == 123000)

lib._save({})  # sin descargas sueltas en la portada
# continuar viendo: una tarjeta por serie, y cada serie recuerda su minuto
w.hist = {"animeav1.com": {
    "A": {"url": "https://animeav1.com/media/a/2", "series": "https://animeav1.com/media/a", "cover": "", "ts": 2,
          "eps": {"https://animeav1.com/media/a/2": {"title": "Ep 2", "seen": False, "ms": 777000}}},
    "A Episodio 1": {"url": "https://animeav1.com/media/a/1", "series": "https://animeav1.com/media/a/1", "cover": "", "ts": 1,
                     "eps": {"https://animeav1.com/media/a/1": {"title": "Ep 1", "seen": False}}}}}
w.fill_home()
check("una tarjeta por serie", w.home.count() == 1 and w.home.item(0).text() == "A\nEpisodio 2")
w.home_open(w.home.item(0))
check("la tarjeta abre la serie", w.url.text() == "https://animeav1.com/media/a")
seeks = []
real_play, w.play = w.play, lambda i, qidx=0, seek=0, failed={}: seeks.append((i, seek))
w.loaded(S.Eps([{"title": f"Ep {n}", "show": "A", "html": f"https://animeav1.com/media/a/{n}", "qualities": None, "subs": []} for n in (1, 2, 3)]))
check("la tarjeta sigue en su minuto", seeks == [(1, 777000)])
w.play = real_play

# saltar intro: visible solo alrededor del opening, y el clic va a su final
w.isActiveWindow = lambda: True
w.cur, w.loading = {"op": (100.0, 190.0)}, False
w.player.get_state.return_value = vlc.State.Playing
for t, want in ((50, False), (99, True), (108, True), (125, False)):
    w.player.get_time.return_value = t * 1000
    w.skip_tick()
    check(f"saltar intro en t={t}s: {'visible' if want else 'oculto'}", w.skip.isVisible() == want)
w.player.get_time.return_value = 101000
w.skip_intro()
check("saltar intro va al final del opening", w.player.set_time.call_args.args == (190000,))
w.cur = {"op": (153.0, 243.0)}
w.player.get_time.return_value = 10000
w.player.set_time.reset_mock()
w.skip_intro()
check("I antes de un prólogo no se come la historia", w.player.set_time.call_args.args == (95000,))
w.cur = None
w.skip_tick()
w.player.get_state.return_value = vlc.State.Paused
w.player.get_time.return_value = 0

# resumen y créditos finales
w.cur, w.loading = {"recap": (0.0, 60.0), "op": (100.0, 190.0), "ed": (1300.0, 1390.0)}, False
w.player.get_state.return_value = vlc.State.Playing
w.player.get_length.return_value = 1_440_000
w.player.get_time.return_value = 5000
w.skip_tick()
check("botón de saltar resumen", w.skip.isVisible() and w.skip.text().startswith("Saltar resumen"))
w.skip_intro()
check("saltar resumen va a su final", w.player.set_time.call_args.args == (60000,))
w.on_list, real_on_list = (lambda: True), w.on_list
w.eps, w.i = eps(), 0
for t, want in ((1200, False), (1310, True)):
    w.player.get_time.return_value = t * 1000
    check(f"siguiente episodio al empezar los créditos (t={t})", w.near_end() == want)
w.on_list = real_on_list
w.cur = None
w.skip_tick()

# accesibilidad: todo tiene nombre para un lector de pantalla y se puede hacer con teclado
from PyQt6.QtWidgets import QAbstractButton, QAbstractSlider, QComboBox, QLineEdit, QScrollBar
unnamed = [c for c in w.findChildren((QAbstractButton, QAbstractSlider, QComboBox, QLineEdit))
           if not isinstance(c, QScrollBar) and not c.accessibleName() and not (isinstance(c, QAbstractButton) and c.text().strip())
           and not c.objectName().startswith("qt_")]
check(f"controles con nombre {[type(c).__name__ for c in unnamed]}", not unnamed)
check("los atajos de la ayuda son los que hay", all(what in w.keys_text() for _, _, what, _ in w.keys))
w.activateWindow()
w.setFocus()
for key, mod, index in ((Qt.Key.Key_Plus, Qt.KeyboardModifier.NoModifier, 2), (Qt.Key.Key_Plus, Qt.KeyboardModifier.KeypadModifier, 3),
                        (Qt.Key.Key_Minus, Qt.KeyboardModifier.NoModifier, 2), (Qt.Key.Key_Minus, Qt.KeyboardModifier.KeypadModifier, 1)):
    QTest.keyClick(w, key, mod)
    check(f"velocidad por teclado ({key.name}, {mod.name})", w.speed.currentIndex() == index)
QTest.keyClick(w, Qt.Key.Key_L, Qt.KeyboardModifier.ControlModifier)
check("Ctrl+L va al buscador", w.url.hasFocus())
QTest.keyClick(w.url, Qt.Key.Key_Escape)
check("Esc sale del buscador", not w.url.hasFocus())
w.st.update(clear_voices=False)
w.apply_voices()
check("sin ajustes no se toca nada", w.player.set_equalizer.call_args.args == (None,))
w.st.update(clear_voices=True)
w.apply_voices()
check("voces claras", w.player.set_equalizer.call_args.args[0] is not None)
w.st.update(clear_voices=False)

# portada: el logo pausa y enseña tus series sin controles; otra pulsación vuelve al vídeo
w.cur = eps()[0]
w.stage.setCurrentWidget(w.video)
w.player.set_pause.reset_mock()
w.go_home()
check("el logo abre la portada en pausa", w.stage.currentWidget() is w.home and w.player.set_pause.call_args.args == (1,))
check("la portada no enseña controles", not w.ctrl.isVisible())
w.go_home()
w.go_home()
w.player.play.reset_mock(); w.player.pause.reset_mock(); w.hold = False
w.toggle()
check("Espacio en la portada no reproduce a escondidas", not w.player.play.called and not w.player.pause.called)
check("el logo vuelve al vídeo con controles", w.stage.currentWidget() is w.video and w.ctrl.isVisible())
w.cur = None

# un anime = una entrada, aunque venga de dos webs con nombres distintos
def show(url, ts, aid):
    return {"url": url + "/1", "series": url, "cover": "c", "ts": ts, "aid": aid, "eps": {url + "/1": {"title": "Ep 1", "seen": False}}}
w.hist = {"a.com": {"Overgeared": show("https://a.com/anime/o", 1, 212888), "Otra": show("https://a.com/anime/z", 0, 0)},
          "b.com": {"Tempal": show("https://b.com/media/t", 3, 212888),
                    "Tempal Episodio 1 Sub": {k: v for k, v in show("https://b.com/media/t", 2, 0).items() if k != "aid"}}}
w.aid_asked.add("Tempal")
w.fill_home()
w.fill_tree()
check("portada: una tarjeta por anime", [w.home.item(n).text() for n in range(w.home.count())] == ["Tempal\nEpisodio 1", "Otra\nEpisodio 1"])
names = [w.tree.topLevelItem(h).child(n).text(0).split("  ")[0] for h in range(w.tree.topLevelItemCount()) for n in range(w.tree.topLevelItem(h).childCount())]
check("recientes: una entrada por anime", sorted(names) == ["Otra", "Tempal"])
t_item = next(i for i in w.tree.findItems("Tempal", Qt.MatchFlag.MatchStartsWith | Qt.MatchFlag.MatchRecursive))
t_item.setSelected(True)
w.tree_delete()
check("borrar un anime borra también sus repetidos", w.hist == {"a.com": {"Otra": w.hist["a.com"]["Otra"]}})

# flechas = ±10 s, también justo después de escribir en el buscador o de abrir desde Recientes
w.show()
w.activateWindow()
w.player.get_time.return_value = 60000
for name, box in (("el buscador", w.url), ("Recientes", w.tree)):
    w.tabs.setCurrentWidget(w.tree)
    w.eps = eps()
    box.setFocus()
    qt.processEvents()
    w.play(0)
    qt.processEvents()
    for key, want in ((Qt.Key.Key_Right, 70000), (Qt.Key.Key_Left, 50000)):
        w.player.set_time.reset_mock()
        QTest.keyClick(QApplication.focusWidget() or w, key)
        check(f"flecha a {want // 1000}s tras usar {name}", w.player.set_time.call_args is not None and w.player.set_time.call_args.args == (want,))
w.url.setFocus()
QTest.mouseClick(w.video, Qt.MouseButton.LeftButton)
w.vclick.stop()
check("clic en el vídeo recupera el teclado", QApplication.focusWidget() is w.video)
w.cur = None

# un título de la web con HTML no se interpreta (cargaría archivos, o \\\\servidor\\x en Windows)
from PyQt6.QtGui import QPixmap
pm = QPixmap(777, 555)
pm.fill()
pm.save(home + "/canario.png")
w.cur = {"show": f'<img src="{home}/canario.png">', "title": "Ep 1"}
w.update_now()
check("un título con HTML se pinta como texto", w.now.sizeHint().height() < 100)
w.cur = None

# el ID de AniList sobrevive a reiniciar (también el 0 = no reconocido)
config.save_history({"a.com": {n: {"url": "u", "aid": i, "eps": {"u": {"title": "t", "seen": False}}} for n, i in (("A", 212888), ("B", 0))}})
check("el ID de AniList sobrevive a reiniciar", [sh.get("aid") for sh in config.load_history()["a.com"].values()] == [212888, 0])

# siguiente episodio: solo al final, y solo si hay siguiente
w.eps = eps()
w.play(1)
w.loading = False
w.player.get_state.return_value = vlc.State.Playing
w.player.get_length.return_value = 1_440_000
for t, want in ((600_000, False), (1_400_000, True)):
    w.player.get_time.return_value = t
    w.skip_tick()
    check(f"siguiente episodio en t={t // 1000}s: {'visible' if want else 'oculto'}", w.skip.isVisible() == want and (not want or "Siguiente" in w.skip.text()))
w.skip_click()
check("el botón pasa al episodio siguiente", w.i == 2)
w.play(len(w.eps) - 1)
w.loading = False
check("en el último episodio no sale", not w.near_end())
w.player.get_state.return_value = vlc.State.Paused
w.player.get_length.return_value = 0
w.player.get_time.return_value = 0
w.skip.hide()
w.cur = None

# color: cambia acento y fondos teñidos, y un valor desconocido cae en rojo
css = A.style("Morado")
check("el color morado no deja rojo", "#7c3aed" in css and not any("#" + c in css for c in A.COLORS["Rojo"]))
check("un color desconocido es rojo", A.style("fucsia-nuclear") == A.style("Rojo"))

# ajustes: Aplicar solo se activa con cambios, guarda y no cierra
got = []
d = A.SettingsDialog(dict(w.st), w, got.append)
d.show()
check("aplicar apagado sin cambios", not d.apply_btn.isEnabled())
d.auto.toggle()
check("aplicar encendido al cambiar algo", d.apply_btn.isEnabled())
d.auto.toggle()
check("aplicar apagado al deshacer el cambio", not d.apply_btn.isEnabled())
d.auto.toggle()
d.apply_btn.click()
check("aplicar guarda y no cierra", len(got) == 1 and d.isVisible() and not d.apply_btn.isEnabled())
area = d.screen().availableGeometry()
d.move(area.left(), area.bottom() - 200)
d.adv_btn.setChecked(True)
qt.processEvents()
check("avanzado abierto no se sale de la pantalla", area.top() <= d.frameGeometry().top() and d.frameGeometry().bottom() <= area.bottom())
from PyQt6.QtCore import QRect
real_screen, d.screen = d.screen, lambda: MagicMock(availableGeometry=lambda: QRect(0, 0, 800, 500))
d.fit()
qt.processEvents()
check("en una pantalla baja se desplaza y Aplicar sigue a la vista", d.frameGeometry().bottom() <= 499 and d.scroll.verticalScrollBar().maximum() > 0 and d.rect().contains(d.bb.geometry()))
d.screen = real_screen
d.close()

# índice antiguo sin "size"
lib._save({"k": {"show": "X", "title": "t", "path": str(f), "sha256": "0"}})
try:
    w.fill_dl()
    check("índice sin size", True)
except KeyError:
    check("índice sin size", False)

# modo efímero borra lo descargado
lib.add(a, f, "0")
w.st["ephemeral"], w.cur = True, None
w.close()
check("efímero borra los archivos descargados", not f.exists())

# una respuesta vieja de búsqueda no pisa a la nueva
w.st["ephemeral"] = False
got = []
w.loaded, real_loaded = got.append, w.loaded
calls.clear(); ok_calls = []
w.run = lambda fn, ok, *a, bad=None: ok_calls.append(ok)
w.url.setText("uno"); w.load()
w.url.setText("dos"); w.load()
ok_calls[1](["dos"]); ok_calls[0](["uno"])
check("una carga vieja se descarta", got == [["dos"]])
w.loaded = real_loaded

# si un servidor falla después de cambiar la lista, no reproduce otro episodio
bads.clear()
w.run = lambda fn, ok, *a, bad=None: bads.append(bad)
w.eps = [dict(e, qualities=[("a", "u"), ("b", "v")]) for e in eps()]
w.play(1)
w.eps = eps()
n = len(bads)
bads[-1]("boom")
check("el reintento no salta a otra lista", len(bads) == n and not w.loading)

# episodios nuevos: solo en emisión y contando desde el último visto
w.run = lambda *a, **k: None
g = [("a.com", "X", {"aid": 5, "url": "https://a.com/media/x/3", "eps": {"https://a.com/media/x/2": {"seen": True}, "https://a.com/media/x/3": {"seen": False}}})]
w.airing = {5: 4}
check("2 episodios sin ver ya emitidos", w.new_episodes(g) == 2)
w.airing = {}
check("serie terminada: sin aviso", w.new_episodes(g) == 0)

# horario: cada episodio subido se avisa una sola vez, también tras volver a abrir
import time
notes = []
w.notify = notes.append
w.hist = {"animeav1.com": {"X": {"url": "https://animeav1.com/media/x/3", "eps": {"https://animeav1.com/media/x/3": {"seen": True, "title": "t"}}}}}
now = time.time()
ep = lambda n: [{"title": "X", "slug": "x", "n": n, "ts": now + n}, {"title": "Otra", "slug": "y", "n": 9, "ts": now}]
w.sched, w.st["sched_ts"] = {}, 0.0
w.got_sched(ep(4))
check("aviso solo de tus series", notes == ["X: episodio 4"])
w.got_sched(ep(4))
check("sin episodio nuevo no repite", len(notes) == 1)
w.got_sched(ep(5))
check("avisa del recién subido", notes[-1] == "X: episodio 5")
w.sched, w.st = {}, config.load_settings()
w.got_sched(ep(5))
check("al volver a abrir no repite el aviso", len(notes) == 2)
check("la portada cuenta lo subido", w.new_episodes(w.groups()[0]) == 2)
top = w.schedtree.topLevelItem(0)
check("horario de hoy con la tuya marcada primero", top.text(0).startswith("Hoy") and top.child(0).text(0).startswith("★") and top.childCount() == 2)
page = '{id:1,title:"A \\"b\\"",synopsis:"s",slug:"a-b",startDate:"2026-10-07",latestEpisode:{id:2,number:11,createdAt:"2026-12-15T15:52:30.270687+00:00"}}'
real_text, S._text = S._text, lambda *a, **k: page
got_page = S.schedule(w.st)
S._text = real_text
check("se lee la página del horario", [(e["title"], e["slug"], e["n"]) for e in got_page] == [('A "b"', "a-b", 11)])
w.sched = {}

# descarga: barra visible solo mientras descarga
w.dl_busy, w.dl_cur, w.dl_info, w.dlq = True, {"title": "Ep 1"}, (50 << 20, 200 << 20), [{}]
w.show_dl()
check("barra de descarga", not w.dlstrip.isHidden() and w.dl_bar.value() == 25 and w.dl_pct.text() == "25 %" and "1 en cola" in w.dl_sub.text())
w.dl_busy, w.dlq = False, []
w.show_dl()
check("sin descarga no hay barra", w.dlstrip.isHidden())

# imágenes: captura por episodio en la lista y portada en el horario
ep1 = {"title": "Episodio 3", "cover": "https://cdn.animeav1.com/covers/44.jpg", "html": "https://animeav1.com/media/x/3", "qualities": None, "subs": []}
check("captura del episodio", w.thumb(ep1) == "https://cdn.animeav1.com/screenshots/44/3.jpg" and w.thumb({"title": "t"}) == "")
w.eps = [ep1]
w.fill_list()
check("episodios con miniatura apaisada", not w.list.item(0).icon().isNull() and w.list.iconSize().width() > w.list.iconSize().height())
w.got_sched([{"title": "X", "slug": "x", "n": 3, "ts": time.time(), "cover": ep1["cover"]}])
check("horario con portada", not w.schedtree.topLevelItem(0).child(0).icon(0).isNull())
w.sched, w.eps = {}, []

# descargas sin terminar: se guardan, se recuperan al reabrir y se pueden borrar
half = {"title": "Episodio 9", "show": "Z", "html": "https://animeav1.com/media/z/9", "qualities": [("a", "u")], "subs": []}
w.dlq, w.dl_busy, w.failed, w.closing, w.st["ephemeral"] = [], False, [], False, False
w.run = lambda *a, **k: None
w.enqueue(dict(half))
check("lo que se descarga queda apuntado", [e["title"] for e in lib.load_pending()] == ["Episodio 9"] and lib.load_pending()[0]["qualities"] is None)
w.dl_fail("se cortó la red")
check("un fallo lo deja pendiente", not w.dl_busy and len(w.failed) == 1 and len(lib.load_pending()) == 1)
w.resume_pending(list(w.failed))
check("continuar lo vuelve a descargar", w.dl_busy and not w.failed and len(lib.load_pending()) == 1)
w.dl_fail("x")
lib.save_pending([{"title": "yt", "page": "https://mp4upload.com/x", "qualities": [["a", "u"]], "subs": []}])
check("tampoco se guarda la dirección de un reproductor", lib.load_pending()[0]["qualities"] is None)
lib.save_pending([half])
part, meta = S.part_files(lib.dest(half))
part.parent.mkdir(parents=True, exist_ok=True)
part.write_bytes(b"1"); meta.write_text("9")
w.drop_pending(list(w.failed))
assert not part.exists()
w.failed = [dict(half)]
part.parent.mkdir(parents=True, exist_ok=True)
part.write_bytes(b"1")
asked, real_exec = [], A.QMessageBox.exec
A.QMessageBox.exec = lambda box: asked.append(box.text())
with open(part, "ab"):
    w.offer_pending()
check("no pregunta mientras otra ventana lo descarga", asked == [] or sys.platform != "win32")
asked.clear()
w.offer_pending()
check("al abrir pregunta por lo que quedó a medias", len(asked) == 1 and "Episodio 9" in asked[0] and len(w.failed) == 1)
A.QMessageBox.exec = real_exec
with open(part, "ab"):
    w.drop_pending(list(w.failed))  # archivo aún abierto: no puede reventar
w.trash_try()
check("borrado aplazado hasta que se suelta", not part.exists())
check("borrar quita el trozo y la nota", not part.exists() and not meta.exists() and lib.load_pending() == [])

# cancelar a propósito borra el trozo y no lo vuelve a ofrecer
w.dlq, w.dl_busy, w.failed, w.closing = [], False, [], False
w.run = lambda *a, **k: None
w.enqueue(dict(half))
part.parent.mkdir(parents=True, exist_ok=True)
part.write_bytes(b"1")
w.dl_cancel()
w.dl_fail("Blocked: Cancelado")
check("cancelar no deja nada pendiente", not part.exists() and w.failed == [] and lib.load_pending() == [])

# descargado: se abre desde el inicio sin conexión
video = config.DOWNLOADS / "Z" / "Episodio 9.mp4"
video.parent.mkdir(parents=True, exist_ok=True)
video.write_bytes(b"v")
lib.add(half, str(video), "0")
w.hist = {}
w.fill_home()
check("serie solo descargada sale en inicio", w.home.count() == 1 and w.home.item(0).data(Qt.ItemDataRole.UserRole) == ("", "Z"))
sh = {"url": "https://animeav1.com/media/z/8", "eps": {"https://animeav1.com/media/z/8": {"seen": True, "title": "Episodio 8"}}}
w.hist = {"animeav1.com": {"Z": sh}}
opened = []
real_local, w.open_local = w.open_local, lambda *a: opened.append(a)
real_load, w.load = w.load, lambda: opened.append("web")
w.fill_home()
w.home_open(w.home.item(0))
check("un clic abre la serie en la web, no la lista de descargas", opened == ["web"] and w.home.count() == 1)
w.load = real_load
w.open_local = real_local
lib.forget(lib.key(half))
video.unlink()
w.hist = {}

# catálogo: se abre desde el inicio, pagina y abre la serie al pulsar
asked = []
w.run = lambda fn, ok, *a, bad=None: asked.append((fn, ok, a))
card = lambda n: {"title": f"A{n}", "synopsis": "s", "url": f"https://animeav1.com/media/a{n}", "cover": ""}
w.stage.setCurrentWidget(w.home)
w.show_catalog()
asked[-1][1](([card(1), card(2)], 2))
check("el catálogo sale en la zona de inicio", w.stage.currentWidget() is w.catpage and w.cat.count() == 2 and not w.cat_more.isHidden() and w.ctrl.isHidden())
w.more_catalog()
asked[-1][1](([card(3)], 2))
check("cargar más añade la siguiente página", asked[-1][2][1] == 2 and w.cat.count() == 3 and w.cat_more.isHidden())
w.reload_catalog()
old = asked[-1][1]
w.cat_search.setText("x")
w.reload_catalog()
old(([card(9)], 1))
check("una respuesta vieja del catálogo se descarta", w.cat.count() == 0 and asked[-1][2][2] == "x")
asked[-1][1](([card(4)], 1))
# ficha: se abre sin reproducir ni tocar el historial, y «Volver» lo deja todo como estaba
import copy
w.hist = {"animeav1.com": {"A4": {"url": "https://animeav1.com/media/a4/2", "series": "https://animeav1.com/media/a4", "cover": "", "ts": 1, "aid": 0,
          "eps": {"https://animeav1.com/media/a4/1": {"title": "Episodio 1", "seen": True}, "https://animeav1.com/media/a4/2": {"title": "Episodio 2", "seen": False, "ms": 65000, "len": 1000000}}}}}
before = copy.deepcopy(w.hist)
results = S.Eps([{"title": f"Serie {n}", "open": f"https://animeav1.com/media/s{n}", "qualities": None, "subs": []} for n in range(3)])
results.search = ("https://animeav1.com/catalogo", "search")
w.source = "busqueda"
w.loaded(results)
w.url.setText("mi búsqueda")
plays, real_play = [], w.play
w.play = lambda i, qidx=0, seek=None, failed={}: plays.append((i, seek, w.go))


def series(name, n=3, info=None):
    e = S.Eps({"title": f"Episodio {k}", "show": name, "html": f"https://animeav1.com/media/{name.lower()}/{k}", "qualities": None, "subs": [], "cover": "",
               "series_url": f"https://animeav1.com/media/{name.lower()}"} for k in range(1, n + 1))
    e.info = info or {}
    return e


w.show()
w.cat_open(w.cat.item(0))
check("pulsar una portada abre su ficha y pide la serie", w.stage.currentWidget() is w.cardpage and w.url.text() == "https://animeav1.com/media/a4" and asked[-1][0] is S.load)
check("la ficha sale ya con lo que se sabe, y sin botón que reproduzca la serie anterior", w.card_title.text() == "A4" and w.card_text.text() == "s" and not w.card_play.isEnabled() and w.eps == [])
check("en la ficha no está el panel", not w.side.isVisibleTo(w) and w.side_on)
asked[-1][1](series("A4", info={"synopsis": "<b>Resumen</b>", "genres": ["Acción"], "year": "2023", "score": 9.24, "status": "Finalizado"}))
check("abrir la ficha no reproduce ni apunta nada", plays == [] and w.hist == before)
check("la ficha enseña los datos", w.card_meta.text() == "2023   ·   Finalizado   ·   ★ 9,2   ·   3 episodios" and w.card_genres.text() == "Acción")
check("el resumen no se interpreta como HTML", w.card_text.textFormat() == Qt.TextFormat.PlainText and w.card_text.text() == "<b>Resumen</b>")
check("los vistos salen marcados en la ficha", w.list.parentWidget() is not w.eppanel and "✓ Visto" in w.list.item(0).text() and "1:05" in w.list.item(1).text() and w.card_head.text().endswith("1 de 3 vistos"))
w.card_play.click()
check("continuar sigue en su episodio y su minuto, y suena", w.card_play.text() == "▶  Continuar por el 2" and plays == [(1, 65000, True)])
w.go = False
w.list_click(2)
check("un episodio de la ficha se reproduce", plays[-1] == (2, None, True))
w.go = False
w.card_back()
check("volver deja la página, la búsqueda y la lista", w.stage.currentWidget() is w.catpage and w.eps is results and w.url.text() == "mi búsqueda" and w.source == "busqueda" and w.search == results.search
      and w.list.parentWidget() is w.eppanel and w.list.count() == 3 and w.side.isVisibleTo(w))
w.play = real_play
w.play(1)
check("un resultado de búsqueda abre su ficha", w.stage.currentWidget() is w.cardpage and w.card["url"] == "https://animeav1.com/media/s1")
w.play = lambda i, qidx=0, seek=None, failed={}: plays.append((i, seek, w.go))
stale = asked[-1][1]
plays.clear()
w.card_back()
stale(series("S1"))
check("si vuelves antes de que cargue, no pisa nada", w.eps is results and not plays)
w.open_card("https://animeav1.com/media/s2", "S2")
asked[-1][1](series("S2"))
check("sin datos la ficha aguanta", w.card_text.text() == "Esta serie no trae resumen." and w.card_img.text() == "Sin portada" and w.card_play.text() == "▶  Ver episodio 1" and asked[-1][0] is S.anilist_info)
asked[-1][1]({"synopsis": "de AniList", "genres": ["Drama"], "score": 7.0, "year": "2020", "status": "", "cover": ""})
check("lo que falta lo pone AniList", w.card_text.text() == "de AniList" and "★ 7,0" in w.card_meta.text())
for e in w.eps:
    w.hist.setdefault("animeav1.com", {}).setdefault("S2", {"url": e["html"], "eps": {}})["eps"][e["html"]] = {"title": e["title"], "seen": True}
w.fill_list(); w.fill_card()
w.card_play.click()
check("todo visto: se puede volver a empezar", w.card_play.text() == "▶  Ver episodio 1" and plays == [(0, 0, True)])
w.go = False
w.bm = {"name": "", "folders": [{"name": "Vistos", "folders": [], "items": []}], "items": []}
w.bm_add(("Vistos",), "S2", "https://animeav1.com/media/s2", "https://x/c.jpg")
check("la ficha dice en qué lista está", w.card_bm.text() == " En «Vistos»")
w.leave_card()
w.bm_open(w.bmtree.topLevelItem(0).child(0))
check("un marcador abre la ficha", w.stage.currentWidget() is w.cardpage and w.card["title"] == "S2")
plays.clear()
w.url.setText("https://animeav1.com/media/a4")
w.load()
asked[-1][1](series("A4"))
check("un enlace pegado sigue directo, también desde la ficha", plays == [(1, 65000, False)] and w.stage.currentWidget() is not w.cardpage)
plays.clear()
w.home_open(w.home.item(0))
asked[-1][1](series("S2" if w.home.item(0).text().startswith("S2") else "A4"))
check("«Seguir viendo» sigue directo", len(plays) == 1 and w.stage.currentWidget() is not w.cardpage)
w.open_card("https://www.youtube.com/watch?v=abc", "Suelto")
check("un vídeo suelto de YouTube no tiene ficha", w.stage.currentWidget() is not w.cardpage and w.url.text().endswith("abc"))
bad_cb, real_run = [], w.run
w.run = lambda fn, ok, *a, bad=None: (asked.append((fn, ok, a)), bad_cb.append(bad))
w.open_card("https://animeav1.com/media/s2", "S2")
bad_cb[-1]("ValueError: sin conexión")
check("si la serie no carga, la ficha lo dice y deja reintentar", w.notice.text() == "sin conexión" and w.card_play.text() == "Reintentar" and w.card_play.isEnabled())
n = len(asked)
w.card_play.click()
check("reintentar vuelve a pedirla", len(asked) == n + 1 and w.card["state"] == "loading")
w.activateWindow(); qt.processEvents(); QTest.keyClick(w, Qt.Key.Key_Escape)
check("Esc sale de la ficha", w.stage.currentWidget() is not w.cardpage)

# mil episodios: solo se piden las miniaturas a la vista
w.run = real_run
w.next_cover, keep_next = (lambda: None), w.next_cover
long = series("Larga", 1000)
for e in long:
    e["cover"] = "https://cdn.animeav1.com/covers/777.jpg"
w.open_card("https://animeav1.com/media/larga", "Larga")
w.img_queue.clear()
w.card_loaded(long)
for _ in range(5):
    qt.processEvents()
asked_img = [u for u, _ in w.img_queue if "screenshots/777" in u]
w.card_scroll.verticalScrollBar().setValue(20000)
for _ in range(5):
    qt.processEvents()
more = [u for u, _ in w.img_queue if "screenshots/777" in u]
check(f"de mil episodios solo se piden las miniaturas que se ven ({len(asked_img)}, {len(more)})", len(asked_img) < 40 and len(asked_img) < len(more) < 80)
w.next_cover = keep_next
w.img_queue.clear()
w.card_back()
w.run = lambda fn, ok, *a, bad=None: (asked.append((fn, ok, a)), bad_cb.append(bad))

# lo último de YouTube: lo más nuevo arriba, un canal caído no tumba a los demás y no se insiste
import time
c1, c2, c3 = S.YT_CHANNELS
vid = lambda i, days: {"title": f"T{i}", "show": f"Serie {i}", "label": f"Episodio {i}", "url": f"https://www.youtube.com/watch?v={i}", "cover": "", "ts": time.time() - days * 86400}
w.show_yt()
check("YouTube oficial pide lo último", w.stage.currentWidget() is w.newspage and asked[-1][0] is S.yt_latest and w.sec_yt.isChecked())
asked[-1][1](({c1: [vid(1, 9)], c2: [vid(2, 1)]}, {c3: "YouTube está limitando las peticiones."}))
check("lo más nuevo arriba", [w.newslist.item(k).text() for k in range(2)] == ["Serie 2\nEpisodio 2  ·  ayer", "Serie 1\nEpisodio 1  ·  hace\u00a01\u00a0semana"])
check("el canal que falla lo dice", w.news_note.text() == "TMS Anime Latino: YouTube está limitando las peticiones." and not w.news_note.isHidden())
n = len(asked)
w.stage.setCurrentWidget(w.home)
w.show_yt()
check("con caché no se vuelve a preguntar", len(asked) == n and w.newslist.count() == 2)
w.load_news()
bad_cb[-1]("ConnectionError: x")
check("si falla todo se queda lo que ya había", w.newslist.count() == 2 and not w.news_note.isHidden())
plays.clear()
w.news_open(w.newslist.item(0))
check("un vídeo de lo último va directo", asked[-1][0] is S.load and asked[-1][2][1:] == ("https://www.youtube.com/watch?v=2",))
asked[-1][1](S.Eps([{"title": "T2", "show": "Serie 2", "html": "https://www.youtube.com/watch?v=2", "qualities": None, "subs": []}]))
check("y se reproduce", plays == [(0, None, True)] or plays == [(0, 0, True)])
# dos vídeos de la misma serie: cada uno se reanuda en el suyo, desde Recientes y desde la portada
w.hist, w.play = {}, real_play
real_yt, S._yt = S._yt, lambda st, url, **k: {"id": url[-1], "title": f"Serie EP {url[-1]} | SUB", "duration": 1400, "channel_id": c1}
for n, ms in ((1, 111000), (2, 222000)):
    w.news_open({"it": type("I", (), {"data": lambda self, _, n=n: vid(n, 1)})()}["it"])
    asked[-1][1](asked[-1][0](*asked[-1][2]))
    w._entry(w.cur).update(ms=ms, len=1400000)
w.play = lambda i, qidx=0, seek=None, failed={}: plays.append((w.eps[i]["html"][-1], seek))
w.fill_tree(); w.fill_home()
old = next(i for i in w.tree.findItems("Serie EP 1", Qt.MatchFlag.MatchStartsWith | Qt.MatchFlag.MatchRecursive) if i.childCount())
for name, go, want in (("Recientes", lambda: w.tree_open(old.child(0)), ("1", 111000)), ("la portada", lambda: w.home_open(w.home.item(0)), ("2", 222000))):
    plays.clear()
    go()
    asked[-1][1](asked[-1][0](*asked[-1][2]))
    check(f"un vídeo de lo último se reanuda desde {name}", plays == [want])
check("sin entradas repetidas", len(w.hist["www.youtube.com"]) == 2)
loose = [i for i in w.tree.findItems("Serie EP", Qt.MatchFlag.MatchStartsWith | Qt.MatchFlag.MatchRecursive) if i.childCount()]
check("los sueltos de una serie comparten tarjeta, y en Recientes siguen los dos", [w.home.item(k).text() for k in range(w.home.count())] == ["Serie\nEpisodio 2"] and len(loose) == 2)
kept = json.loads(json.dumps(w.hist))
for sh in w.hist["www.youtube.com"].values():
    sh["aid"] = 77  # AniList reconoce la serie en los dos títulos
w.fill_tree(); w.fill_home()
loose = [i for i in w.tree.findItems("Serie EP", Qt.MatchFlag.MatchStartsWith | Qt.MatchFlag.MatchRecursive) if i.childCount()]
loose[0].setSelected(True)
w.tree_delete()
check("con el mismo ID siguen siendo dos en Recientes, y borrar uno deja el otro", len(loose) == 2 and len(w.hist["www.youtube.com"]) == 1)
w.hist = kept
w.fill_home()
w.forget_show(w.home.item(0).data(Qt.ItemDataRole.UserRole))
check("quitar la tarjeta los quita todos", w.hist == {} and w.home.count() == 0)
S._yt = real_yt
w.open_card("https://animeav1.com/media/s2", "S2")
w.fullscreen(); w.fullscreen()
check("salir de pantalla completa en la ficha no saca el panel", w.stage.currentWidget() is w.cardpage and not w.side.isVisibleTo(w))
w.card_back()
w.show_yt()
w.news_open(w.newslist.item(0))
bad_cb[-1]("ValueError: bloqueado")
check("si no abre, lo siguiente no suena solo", not w.go and w.notice.text() == "bloqueado")
w.show_notice("")
# el panel cede el sitio si no tiene nada que enseñar, y vuelve con los resultados
w.side_on, w.eps, w.search = True, [], None
w.tabs.setCurrentWidget(w.eppanel)
w.show_yt()
check("sin serie, el panel deja su sitio", not w.side.isVisibleTo(w))
w.loaded(S.Eps([{"title": "R", "open": "https://animeav1.com/media/r", "qualities": None, "subs": []}]))
check("los resultados lo traen", w.side.isVisibleTo(w))
w.show_catalog()
check("cambiar de página cierra los resultados", w.eps == [] and not w.side.isVisibleTo(w))
w.open_tab(4)
check("Ctrl+5 saca el Horario", w.side.isVisibleTo(w) and w.tabs.stack.currentWidget() is w.schedtree)
w.tabs.setCurrentWidget(w.eppanel)
w.sync_side()
w.toggle_side()
check("el botón Panel lo abre con algo dentro", w.side.isVisibleTo(w) and w.tabs.stack.currentWidget() is w.tree)
w.tabs.setCurrentWidget(w.eppanel)
w.sync_side()

# rejilla: las columnas calculadas son las que se ven, y se maneja con el teclado
from PyQt6.QtTest import QTest
w.cat.clear()
for k in range(30):
    it = A.QListWidgetItem(f"T{k}")
    it.setData(Qt.ItemDataRole.UserRole, {"url": f"https://animeav1.com/media/t{k}", "title": f"T{k}", "cover": "", "synopsis": ""})
    it.setData(A.Tiles.TILE, {})
    w.cat.addItem(it)
def columns(width):
    grid = A.Tiles(300 / 212, 170)
    for k in range(30):
        grid.addItem(str(k))
    grid.resize(width, 500)
    grid.show()
    return grid.cols, sum(grid.visualItemRect(grid.item(k)).y() == grid.visualItemRect(grid.item(0)).y() for k in range(30))
check("la rejilla llena el ancho", all(a == b for a, b in map(columns, range(360, 1500, 57))) and columns(368)[0] == 2)
w.cat.setCurrentRow(0)
vol = w.vol.value()
QTest.keyClick(w.cat, Qt.Key.Key_Right)
QTest.keyClick(w.cat, Qt.Key.Key_Return)
check("flechas e Intro abren una tarjeta", w.stage.currentWidget() is w.cardpage and w.card["title"] == "T1" and w.vol.value() == vol)
w.card_back()
name = A.TilePainter.two_lines(w.fontMetrics(), "Un título larguísimo que no cabe de ninguna manera en dos líneas", 90)
check("título en dos líneas con puntos suspensivos", len(name) == 2 and name[1].endswith("…"))
w.cat.clear()
w.cat_page = 0
w.run, w.play, w.eps, w.search, w.hist, w.bm, w.card = real_run, real_play, [], None, {}, bm_mod.load(), {}
w.sbox.hide()
w.stage.setCurrentWidget(w.home)
page = 'results:[{id:"7",title:"A \\"b\\"",synopsis:null,categoryId:1,slug:"a-b",category:a}],pagination:{totalPages:3}'
real_text, S._text = S._text, lambda *a, **k: page
items, pages = S.catalog(w.st)
S._text = real_text
check("se lee la página del catálogo", pages == 3 and [(e["title"], e["url"], e["cover"]) for e in items] == [('A "b"', "https://animeav1.com/media/a-b", "https://cdn.animeav1.com/covers/7.jpg")])

# borrar al terminar no depende de la descarga por adelantado
d = A.SettingsDialog({**w.st, "dl_enabled": False, "del_episode": True, "del_series": True}, w)
r = d.result_settings()
check("borrar al terminar sin descarga por adelantado", d.delep.isEnabled() and d.delse.isEnabled() and r["del_episode"] and r["del_series"] and not d.ahead.isEnabled())
w.st.update(del_series=True, del_episode=False)
dropped = []
real_drop_show, w.drop_show = w.drop_show, dropped.append
local = lambda n: {"title": f"Episodio {n}", "show": "L", "key": f"https://animeav1.com/media/l/{n}", "html": f"https://animeav1.com/media/l/{n}", "qualities": None, "subs": []}
w.hist, w.run = {}, lambda *a, **k: None
w.player.get_state.return_value, w.player.get_position.return_value = vlc.State.Playing, 0.95
w.eps = [local(1), local(2)]
w.play(1)
w.loading = False
w.tick()
check("desde el PC no borra lo que no has visto", dropped == [])
w.set_seen(w.eps[0], True)
w.cur_seen = False
w.tick()
check("con todo lo descargado visto, borra la serie", dropped == ["L"])
w.drop_show, w.st["del_series"], w.hist, w.eps = real_drop_show, False, {}, []
w.player.get_state.return_value, w.player.get_position.return_value = vlc.State.Paused, 0.5

# el error se queda a la vista y se copia con un clic
w.closing, w.dl_stop, w.dlq, w.run = False, False, [], lambda *a, **k: None
w.dl_busy, w.dl_cur = True, dict(half)
w.dl_fail("Ningún servidor funcionó\nA: 404")
w.err_btn.click()
clip = QApplication.clipboard().text()
check("copiar el error", w.err_btn.isHidden() and half["html"] in clip and "A: 404" in clip and "Descarga fallida" in clip)
w.report("Ningún servidor funcionó", "x", half["html"])
w.dl_busy, w.dl_cur, w.dl_info = True, {"title": "otro", "html": "https://animeav1.com/media/o/1"}, None
w.show_dl()
check("el aviso sigue si se descarga otra cosa", not w.err_btn.isHidden())
w.dl_cur = dict(half)
w.show_dl()
check("el aviso se quita al descargar ese episodio", w.err_btn.isHidden())
w.dl_busy = False
w.drop_pending(list(w.failed))

# Mega y HLS se pueden elegir en «Calidad»: descargan y luego se reproducen
lib._save({})
ep = {"title": "Episodio 1", "show": "S", "html": "https://animeav1.com/media/s/1", "qualities": [("A", "u")], "subs": [],
      "mega": [("SUB", "https://mega.nz/file/a#b")], "hls": [("SUB", "https://player.zilla-networks.com/play/x")]}
w.run = lambda *a, **k: None
w.eps, w.i, w.cur, w.dlq, w.dl_busy = [ep], 0, ep, [], False
w.fill_quality(ep, ep["qualities"], -1)
check("Mega y HLS al final de Calidad", w.quality.count() == 3 and "Mega" in w.quality.itemText(1) and "HLS" in w.quality.itemText(2))
w.pick_quality(2)
check("elegir HLS lo descarga por HLS", w.dl_busy and w.dl_cur["via"][0] == "HLS" and w.play_when_ready == ep["html"])
w.dl_busy, w.play_when_ready = False, None
# página sin MP4Upload ni Voe: al fallar, «Calidad» ofrece igualmente las reservas
bads.clear()
w.run = lambda fn, ok, *a, bad=None: bads.append(bad)
bare = dict(ep, qualities=[])
w.eps, w.cur = [bare], None
w.play(0)
bads[-1]("No se encontró un flujo")
check("sin mp4 ni voe salen Mega y HLS", w.quality.count() == 2 and all("⬇" in w.quality.itemText(n) for n in range(2)))
w.run = lambda *a, **k: None
w.pick_quality(0)
check("y elegir Mega lo descarga", w.dl_busy and w.dl_cur["via"][0] == "Mega")
w.dl_busy, w.play_when_ready, w.eps, w.cur = False, None, [], None
lib.save_pending([])

# estado visible en episodios, inicio vacío y catálogo que carga solo
w.run = lambda *a, **k: None
w.hist = {"animeav1.com": {"X": {"url": "https://animeav1.com/media/x/1", "eps": {"https://animeav1.com/media/x/1": {"title": "Episodio 1", "seen": False, "ms": 600000, "len": 1200000}}}}}
w.eps = [{"title": "Episodio 1", "show": "X", "html": "https://animeav1.com/media/x/1", "cover": "https://cdn.animeav1.com/covers/44.jpg", "qualities": None, "subs": []}]
w.fill_list()
check("se ve dónde te quedaste", w.list.item(0).text() == "Episodio 1\nTe quedaste en 10:00")
w.hist, w.eps = {}, []
lib._save({})
w.fill_home()
check("inicio vacío invita al catálogo", not w.empty.isHidden() and w.home.count() == 0)
asked = []
w.run = lambda fn, ok, *a, bad=None: asked.append((ok, a))
w.reload_catalog()
asked[-1][0](([{"title": f"A{n}", "synopsis": "", "url": "u", "cover": ""} for n in range(20)], 3))
w.stage.setCurrentWidget(w.catpage)
w.show()
qt.processEvents()
w.cat.verticalScrollBar().setValue(w.cat.verticalScrollBar().maximum())
check("al bajar pide la siguiente página sola", asked[-1][1][1] == 2)
w.stage.setCurrentWidget(w.home)

# botón continuar: el primero sin terminar
lst = [{"title": f"Episodio {n}", "show": "X", "html": f"https://animeav1.com/media/x/{n}", "qualities": None, "subs": []} for n in (1, 2, 3)]
w.run = lambda *a, **k: None
w.hist = {"animeav1.com": {"X": {"url": lst[0]["html"], "eps": {lst[0]["html"]: {"title": "Episodio 1", "seen": True}}}}}
w.eps = lst
w.fill_list()
check("continuar apunta al siguiente del visto", w.resume_at == (1, 0) and w.resume_btn.text() == "▶  Continuar: Episodio 2")
w.hist = {}
w.fill_list()
check("serie nueva: empezar", w.resume_btn.text() == "▶  Empezar: Episodio 1")
w.eps = []
w.fill_list()
check("sin episodios no hay botón", w.resume_btn.isHidden())

# imágenes: de 12 en 12
asked = []
w.run = lambda fn, ok, *a, bad=None: asked.append(ok)
w.covers, w.img_queue, w.img_active = {}, [], 0
for n in range(16):
    w.icon(f"https://cdn.animeav1.com/covers/{n}.jpg")
check("como mucho 12 descargas a la vez", len(asked) == 12 and len(w.img_queue) == 4)
asked[0](b"datos")
check("al acabar una entra otra", len(asked) == 13)
w.img_queue, w.img_active, w.covers = [], 0, {}

# sin ffmpeg: una sola pregunta para toda la cola
if sys.platform == "win32":
    from unittest import mock
    ran = []
    w.run = lambda fn, ok, *a, bad=None: ran.append((fn, ok))
    eps = [{"title": f"Episodio {n}", "show": "Y", "html": f"https://animeav1.com/media/y/{n}", "qualities": None, "subs": []} for n in (1, 2)]
    w.dlq, w.failed, w.dl_busy = [], [], False
    yes, no = A.QMessageBox.StandardButton.Yes, A.QMessageBox.StandardButton.No
    with mock.patch.object(A.shutil, "which", return_value=None), mock.patch.object(A.QMessageBox, "question", return_value=no) as q_, \
            mock.patch.object(A.QTimer, "singleShot") as later:
        for e in eps:
            w.enqueue(e)
        check("pregunta una sola vez", later.call_count == 1 and not ran)
        w.offer_ffmpeg()
        check("si no quieres, la cola queda pendiente", not w.dlq and len(w.failed) == 2 and not w.installing)
        q_.return_value = yes
        w.enqueue(eps[0])
        w.offer_ffmpeg()
        check("si quieres, se instala", ran[-1][0] is A.S.install_ffmpeg)
    ran[-1][1](None)
    check("y sigue la descarga", ran[-1][0] is A.S.save)
    w.dlq, w.failed, w.dl_busy = [], [], False

# quitar de la portada borra la serie y sus repetidos
w.hist = {"a.com": {"Overgeared": show("https://a.com/anime/o", 1, 212888)}, "b.com": {"Tempal": show("https://b.com/media/t", 3, 212888), "Otra": show("https://b.com/media/z", 0, 0)}}
w.forget_show(("b.com", "Tempal"))
check("quitar de la portada", list(w.hist) == ["b.com"] and list(w.hist["b.com"]) == ["Otra"])

# minireproductor: solo vídeo, y al salir todo vuelve
w.eps = [{"title": f"Ep {n}", "show": "X", "html": f"https://animeav1.com/media/x/{n}", "qualities": None, "subs": []} for n in range(1, 4)]
w.show()
w.play(0)
w.loading = False
w.toggle_mini()
chrome = (w.bar, w.ctrl, w.side, w.status, w.now)
check("el mini solo deja el vídeo", w.mini and not any(x.isVisibleTo(w) for x in chrome))
check("el mini es pequeño y siempre encima", w.width() == 480 and w.height() == 270 and w.windowHandle().flags() & Qt.WindowType.WindowStaysOnTopHint)
w.dl_busy, w.dl_cur = True, w.eps[0]
w.show_dl()
check("la descarga no asoma en el mini", not w.dlstrip.isVisibleTo(w))
w.play(1)
w.loading = False
check("cambiar de episodio sigue en el mini", w.mini and w.i == 1 and not any(x.isVisibleTo(w) for x in chrome))
w.dl_busy = False
taps = []
w.video.clicked.connect(lambda: taps.append(1))
QTest.mouseDClick(w.video, Qt.MouseButton.LeftButton, pos=w.video.rect().center())
w.vclick.stop()
check("doble clic vuelve a la ventana sin pausar", not w.mini and not taps)
check("al salir vuelve la interfaz", all(x.isVisibleTo(w) for x in chrome) and w.minimumWidth() == 840 and w.width() >= 840)
w.toggle_mini()
real_pos = A.QCursor.pos
A.QCursor.pos = staticmethod(lambda: w.frameGeometry().center())
w.fs_tick()
check("el mini ofrece volver a la vista normal", w.back.isVisible())
A.QCursor.pos = staticmethod(lambda: w.frameGeometry().bottomRight() + A.QPoint(50, 50))
w.fs_tick()
check("el botón se va al sacar el ratón", not w.back.isVisible())
A.QCursor.pos = real_pos
w.show_back(True)
w.back.click()
check("el botón vuelve a la vista normal", not w.mini and not w.back.isVisible())
w.fullscreen()
w.show_back(True)
w.back.click()
check("el botón también sale de pantalla completa", not w.fs and not w.back.isVisible())
w.toggle_mini()
w.stage.setCurrentWidget(w.home)
check("ir a la portada saca del mini", not w.mini)
w.toggle_mini()
check("sin vídeo no hay mini", not w.mini)

# tema Luca: fondos azules con Ayaka, sin rastro del granate, y el gato parpadea
css = A.style("Luca")
check("Luca pone a Ayaka de fondo", "luca/fondo.png" in css and "#110d0f" not in css and "#d7263d" not in css)
check("los demás temas no cambian", "luca" not in A.style("Rojo") and "#110d0f" in A.style("Rojo"))
check("están las imágenes y el sonido", all(os.path.exists(A.asset("luca", n)) for n in ("face.png", "gato.png", "boom.mp3", "risa.png", "risa.mp3", "fondo.png", "panel.png")))
w.inst = MagicMock()
cat = w.intro("Luca")
boom = w.inst.media_player_new.return_value
full = w.screen().geometry()
check("empieza con el pantallazo azul, en silencio", "LUCA_DETECTED" in cat.text() and cat.geometry() == full and not boom.play.called)
QTest.qWait(2700)
check("el gato sale grande sin tapar la pantalla", full.height() * .7 < cat.height() < full.height())
QTest.qWait(7000)
check("tres vine boom y la risa", boom.play.call_count == 4 and boom.release.call_count == 1)
boom.reset_mock()
cat = w.intro("Luca")
QTest.mouseClick(cat, Qt.MouseButton.LeftButton)
QTest.qWait(2700)
check("un clic lo corta", not boom.play.called and boom.release.call_count == 1)

# pantalla completa del sistema (botón verde del Mac), sin F: la barra y el ⏯ no pueden desaparecer
w.showFullScreen()
w.stage.setCurrentWidget(w.home)
w.stage.setCurrentWidget(w.video)
check("en pantalla completa del sistema siguen los controles", w.ctrl.isVisibleTo(w) and w.play_btn.isVisibleTo(w))
w.fullscreen()
check("F deja solo el vídeo", not w.ctrl.isVisibleTo(w) and not w.bar.isVisibleTo(w))
w.fullscreen()
check("F otra vez vuelve sin salir de la del sistema", w.ctrl.isVisibleTo(w) and w.isFullScreen())
w.showNormal()
w.fullscreen()
w.showNormal()
qt.processEvents()
check("salir con el botón del sistema devuelve la interfaz", w.ctrl.isVisibleTo(w) and w.bar.isVisibleTo(w))

# nieve navideña
from datetime import date
import snow
check("solo nieva del 1 de diciembre al 15 de enero", [snow.season(date(2026, *d)) for d in ((11, 30), (12, 1), (12, 31), (1, 1), (1, 15), (1, 16), (7, 1))] == [False, True, True, True, True, False, False])
with mock.patch.object(snow, "season", lambda: True):
    w.stage.setCurrentWidget(w.home)
    w.apply_settings({"snow": True})
    check("nieva en la portada", w.snow.isVisibleTo(w.stage) and w.snow.timer.isActive() and w.snow.size() == w.stage.size())
    check("la nieve deja pasar clics y rueda también como ventana nativa", bool(w.snow.windowFlags() & Qt.WindowType.WindowTransparentForInput))
    for _ in range(3000):
        w.snow.fall()
    check("la nieve cuaja sin pasarse", 0 < max(w.snow.ground) <= w.snow.TOP)
    w.snow.grab()
    w.stage.setCurrentWidget(w.catpage)
    w.grab()  # coloca la página
    check("la nieve no pisa los controles ni las tarjetas, y le queda sitio", all(w.solid().contains(x.mapTo(w.stage, x.rect().center())) for x in (w.cat_search, w.cat)) and not (A.QRegion(w.stage.rect()) - w.solid()).isEmpty())
    w.stage.setCurrentWidget(w.video)
    check("no nieva sobre el vídeo", not w.snow.isVisibleTo(w.stage) and not w.snow.timer.isActive())
    w.stage.setCurrentWidget(w.home)
    w.apply_settings({"snow": False})
    check("se quita en Ajustes", not w.snow.isVisibleTo(w.stage) and not w.snow.timer.isActive())
    w.apply_settings({"snow": True})
with mock.patch.object(snow, "season", lambda: False):
    w.snow.sync()
    check("fuera de Navidad no nieva", not w.snow.isVisibleTo(w.stage))

# tema personal: se lee de una carpeta del usuario
mine = Path(home) / "tema"
mine.mkdir()
for n in ("face", "fondo", "panel"):
    (mine / f"{n}.png").write_bytes(Path(A.asset("icon.png")).read_bytes())
for bad in ("{roto", "[]", '{"name": "Prueba", "colors": ["zz"], "tone": [0, 1, 1]}'):
    (mine / "tema.json").write_text(bad, encoding="utf-8")
    A.load_mine(mine)
check("un tema personal roto se ignora", not A.MINE)
(mine / "tema.json").write_text('{"name": "Prueba", "colors": ["111111", "222222", "333333", "444444", "555555", "666666", "777777"], "tone": [0.5, 1, 0.3]}', encoding="utf-8")
A.load_mine(mine)
check("el tema personal usa su carpeta", mine.as_posix() + "/fondo.png" in A.style("Prueba") and not A.Player.avatar("Prueba").isNull())
(mine / "tema.py").write_text("w.marca = app.__name__, folder.name", encoding="utf-8")
A.run_mine(w)
check("el código del tema recibe ventana, módulo y carpeta", w.marca == ("app", "tema"))
(mine / "tema.py").write_text("1/0", encoding="utf-8")
A.run_mine(w)
check("un tema.py roto solo avisa", "ZeroDivisionError" in w.status.currentMessage())
for d in (A.COLORS, A.THEMES, A.MINE):
    d.pop("Prueba", None)

css = A.style("Cris")
check("Cris pone lo de Barbie de fondo", "cris/fondo.png" in css and "luca" not in css and "#110d0f" not in css)
check("están las imágenes y el audio de Cris", all(os.path.exists(A.asset("cris", n)) for n in ("face.png", "fondo.png", "panel.png", "nah.mp3", "mano.png", "hola.mp3", "clap.mp3", "choque.png")))
w.inst = MagicMock()
w.sfx = None
play = w.inst.media_player_new.return_value.play
from unittest import mock
def ajustes(color):
    def dialog(st, parent, apply):
        def run():
            color and apply({"color": color})
            check("mientras Ajustes sigue abierto no suena", play.call_count == before)
        return MagicMock(exec=run)
    before = play.call_count
    with mock.patch.object(A, "SettingsDialog", dialog):
        w.settings()
    return play.call_count - before
check("al cerrar Ajustes tras aplicar Cris suena", ajustes("Cris") == 1)
check("cerrar sin aplicar no suena", ajustes("") == 0)
check("con otro color no suena", ajustes("Rojo") == 0)

boom = w.inst.media_player_new.return_value
boom.reset_mock()
boom.get_state.return_value, boom.get_time.return_value = vlc.State.Playing, 0
w.inst.media_new_path.reset_mock()
man = w.intro("Cris")
wide = man.width()
hand = man.pixmap().cacheKey()
names = lambda: [Path(c.args[0]).name for c in w.inst.media_new_path.call_args_list]
QTest.qWait(400)
check("no choca hasta que acaba el saludo", names() == ["hola.mp3"])
boom.play.side_effect = lambda: setattr(boom.get_state, "return_value", vlc.State.Playing)  # el clap ya no está «terminado»
boom.get_state.return_value = vlc.State.Ended
QTest.qWait(100)
check("el clap suena y la imagen espera al golpe", names() == ["hola.mp3", "clap.mp3"] and man.pixmap().cacheKey() == hand)
boom.get_time.return_value = 10
QTest.qWait(100)
check("al sonar cambia a las manos chocadas", man.pixmap().cacheKey() != hand)
QTest.qWait(2000)
heard = [Path(c.args[0]).name for c in w.inst.media_new_path.call_args_list]
check("Cris: saludo y luego el clap", heard == ["hola.mp3", "clap.mp3"] and w.inst.media_player_new.return_value.release.call_count == 1)
check("la mano no tapa la pantalla", 0 < wide < w.screen().geometry().width())

# descargado: siguen los reproductores, y se puede volver a bajar con el motor que elijas
page = {"title": "Episodio 1", "show": "M", "html": "https://animeav1.com/media/m/1", "subs": [], "mega": [("SUB", "https://mega.nz/file/a#b")],
        "qualities": [("Subtitulado · MP4Upload", "https://www.mp4upload.com/embed-x.html")]}
mine = config.DOWNLOADS / "M" / (lib.dest(page).name + ".mp4")
mine.parent.mkdir(parents=True, exist_ok=True)
mine.write_bytes(b"v")
lib.add(page, str(mine), lib.sha256(mine))
check("volver a descargar no pisa lo que ya tienes", lib.dest(page).name == mine.stem + "-2")
real_prepare, S.prepare = S.prepare, lambda st, ep, q=0, p=None: "https://web"
check("descargado suena el archivo", S.resolve(w.st, dict(page)) == str(mine))
check("si eliges reproductor, suena el de la web", S.resolve(w.st, {**page, "online": True}) == "https://web")
S.prepare = real_prepare
w.cur = dict(page)
w.fill_quality(w.cur, page["qualities"], -1, True)
items = [w.quality.itemText(n) for n in range(w.quality.count())]
check("el selector muestra reproductores, tu descarga y reservas", items == ["Subtitulado · MP4Upload", "En tu PC (descargado)", "⬇ Subtitulado · Mega (descargar y sustituir)"] and w.quality.currentIndex() == 1)
check("motores disponibles", S.engines(w.st, page)[1] == ["Subtitulado · MP4Upload", "Subtitulado · Mega"])
got, real_dl = [], w.download_via
w.download_via, w.eps, w.i = got.append, [w.cur], 0
w.pick_quality(2)
check("la reserva elegida es la correcta", got == [("Mega", "SUB", "https://mega.nz/file/a#b")])
w.download_via = real_dl
w.dlq, w.dl_busy, w.failed, w.run = [], False, [], lambda *a, **k: None
w.next_dl, real_next = lambda: None, w.next_dl
w.enqueue(dict(page))
check("sin elegir motor no se repite la descarga", w.dlq == [])
w.enqueue({**page, "key": page["html"], "engine": "Subtitulado · Mega"})
check("eligiendo motor sí", len(w.dlq) == 1 and "key" not in w.dlq[0])
w.next_dl = real_next
used = []
real = S._fallback, S.need_ffprobe, S.prepare
S._fallback = lambda st, ep, *a: used.append(ep["via"][0]) or str(mine)
S.need_ffprobe = lambda: None
S.save(w.st, {**page, "engine": "Subtitulado · Mega"})
check("descarga con el motor elegido", used == ["Mega"])
def boom_prepare(*a):
    raise ValueError("caído")
S.prepare = boom_prepare
try:
    S.save(w.st, {**page, "engine": "Subtitulado · MP4Upload"})
    fell = True
except ValueError:
    fell = False
check("si falla el motor elegido no cambia a otro", not fell and used == ["Mega"])
S._fallback, S.need_ffprobe, S.prepare = real
again = {**page, "engine": "Subtitulado · Mega"}
w.dlq, w.failed, offered = [], [again], []
part, meta = S.part_files(lib.dest(again))
part.write_bytes(b"1")
real_exec, A.QMessageBox.exec = A.QMessageBox.exec, lambda box: offered.append(box.text())
w.offer_pending()
A.QMessageBox.exec = real_exec
check("una redescarga a medias se ofrece al volver", len(offered) == 1)
w.drop_pending(list(w.failed))
check("borrarla no toca el archivo bueno", not part.exists() and mine.exists())
new_file = mine.with_name(mine.stem + "-2.mp4")
new_file.write_bytes(b"n")
w.next_dl, real_next = lambda: None, w.next_dl
w.dl_done(again, (str(new_file), lib.sha256(new_file)))
w.next_dl = real_next
check("al terminar, el nuevo sustituye al anterior", lib.get(page)["path"] == str(new_file) and not mine.exists())
lib.forget(lib.key(page))
new_file.unlink()

# fin de temporada: se ofrece la continuación y se pasa a ella
ep = {"title": "Episodio 12", "show": "S", "series_url": "https://animeav1.com/media/s", "html": "https://animeav1.com/media/s/12", "qualities": None, "subs": []}
w.eps, w.i, w.cur, w.loading, asked, loads = [ep], 0, ep, False, [], []
w.run = lambda fn, ok, *a, bad=None: asked.append((fn, ok))
w.find_sequel()
w.find_sequel()
check("en el último episodio busca la continuación una sola vez", [f for f, _ in asked] == [S.next_season])
asked[0][1](("S 2", "https://animeav1.com/media/s-2"))
real_load, w.load = w.load, lambda: loads.append(w.url.text())
w.step(1)
check("siguiente al final carga la temporada nueva", loads == ["https://animeav1.com/media/s-2"] and w.go and w.jumped is ep)
w.load, w.go = real_load, False

def fake(st, url, **kw):
    node = lambda f, s, t: {"relationType": "SEQUEL", "node": {"format": f, "status": s, "title": {"romaji": t, "english": None}}}
    m = {"synonyms": [], "title": {"romaji": "S", "english": None},
         "relations": {"edges": [node("MOVIE", "FINISHED", "S Movie"), node("TV", "FINISHED", "S 2nd Season")]}}
    r = MagicMock()
    r.json.return_value = {"data": {"Page": {"media": [m]}}}
    return r
real = S.fetch, S.site_search
S.fetch = fake
S.site_search = lambda st, site, q: [{"title": "S Specials", "open": "x"}, {"title": "S 2nd Season", "open": "https://animeav1.com/media/s-2"}]
check("elige la serie que continúa, por nombre exacto", S.next_season(w.st, "S", ep["series_url"]) == ("S 2nd Season", "https://animeav1.com/media/s-2"))
check("otra serie no vale", S.next_season(w.st, "Otra", ep["series_url"]) is None)
S.fetch, S.site_search = real

# cambiar de episodio en los créditos: mientras el nuevo carga, VLC sigue en el final del anterior
w.run, w.go, w.hold, w.st["ephemeral"] = lambda fn, ok, *a, bad=None: bads.append(bad), False, False, False
eps_x = [{"title": f"Ep {n}", "show": "X", "html": f"https://animeav1.com/media/x/{n}", "qualities": None, "subs": []} for n in range(1, 8)]
w.hist, w.cur, w.eps = {}, None, eps_x
w.play(0)
w.loading = False
w.player.get_state.return_value, w.player.get_position.return_value = vlc.State.Playing, 0.95
w.step(1)
w.tick()
check("el siguiente no se da por visto mientras carga", not w._entry(w.eps[1])["seen"])

# sin conexión al acabar un episodio: se para ahí, no recorre la serie entera
w.play(0)
w.loading = False
w.player.get_state.return_value = vlc.State.Ended
w.player.stop.side_effect = lambda: setattr(w.player.get_state, "return_value", vlc.State.Stopped)
for _ in range(5):
    w.tick()
    if w.loading:
        bads[-1]("sin red")
check("el título es el del episodio que ha fallado", "Ep 2" in w.now.text() and "Ep 2" in w.windowTitle())
check("sin conexión no se salta episodios", w.i == 1 and w._entry(w.eps[2]) is None)
w.player.stop.side_effect = None

# el minuto guardado sobrevive a un vídeo que no llega a arrancar, y al cambiar de servidor se sigue en él
def guardado(ms=600000):
    w.hist = {"animeav1.com": {"X": {"url": eps_x[2]["html"], "eps": {eps_x[2]["html"]: {"title": "Ep 3", "seen": False, "ms": ms, "len": 1400000}}}}}
guardado()
w.play(2, seek=600000)
w.cur["qualities"] = [("A", "u"), ("B", "v")]
w.start(w.token, 2, 0, 600000, "C:/no.mp4")
w.player.get_time.return_value, w.player.get_length.return_value = -1, -1
for state in (vlc.State.Opening, vlc.State.Error):
    w.player.get_state.return_value = state
    w.save_resume()
    check(f"cerrar en {state} no pierde el minuto", w._entry(w.cur)["ms"] == 600000 and w._entry(w.cur)["len"] == 1400000)
seeks, real_play, w.play = [], w.play, lambda i, qidx=0, seek=None, failed={}: seeks.append(seek)
w.pick_quality(1)
w.pending_seek = 0  # ya estaba sonando y se cae a mitad
w.pick_quality(0)
w.play = real_play
check("cambiar de servidor tras un error sigue en el minuto", seeks == [600000, 600000])

# el minuto se le da a VLC al abrir, y no se pausa hasta que está en él
w.cur, w.go = None, False
w.play(2, seek=600000)
w.cur["qualities"] = [("A", "u")]
w.inst = MagicMock()
w.start(w.token, 2, 0, 600000, "C:/no.mp4")
check("VLC arranca en el minuto", w.inst.media_new_path.return_value.add_option.call_args.args == (":start-time=600.0",))
w.player.get_state.return_value, w.player.get_position.return_value = vlc.State.Playing, 0.4
w.player.get_time.return_value = 0
w.tick()
check("no se pausa antes de llegar", w.hold and w.pending_seek == 600000)
w.player.get_time.return_value = 600100
w.tick()
check("al llegar se queda en pausa", not w.hold and not w.pending_seek and w.player.set_pause.call_args.args == (1,))

# pulsar un episodio a medias sigue donde pone «Te quedaste en»; uno ya visto empieza de cero
guardado()
w.cur, w.loading = None, False
w.list_click(2)
check("un clic en la lista sigue en su minuto", w.pending_seek == 600000)
w._entry(w.eps[2])["seen"], w.cur, w.loading = True, None, False
w.list_click(2)
check("un episodio visto empieza de cero", w.pending_seek == 0)

# Espacio en el catálogo tampoco reproduce a escondidas
w.stage.setCurrentWidget(w.catpage)
w.loading = False
w.player.play.reset_mock(); w.player.pause.reset_mock()
w.player.get_state.return_value = vlc.State.Paused
w.toggle()
check("Espacio en el catálogo vuelve al vídeo", w.stage.currentWidget() is w.video and not w.player.play.called and not w.player.pause.called)

# marcar como vistos hasta aquí
w.hist, w.cur, w.i = {}, None, -1
w.seen_until(4)
seen = w.hist["animeav1.com"]["X"]["eps"]
check("vistos hasta el 5 y se continúa en el 6", len(seen) == 5 and all(e["seen"] for e in seen.values()) and w.resume_at == (5, 0))
check("y queda guardado", config.load_history() == w.hist)
w.want, w.want_next = w.hist["animeav1.com"]["X"]["url"], True
w.loaded(S.Eps(eps_x))
check("desde la portada abre el 6", w.i == 5)

# guardado seguro: o el archivo entero nuevo, o el de antes
import json
import threading
import bookmarks as bm
before = config.HISTORY_FILE.read_bytes()
with mock.patch.object(config.os, "fsync", side_effect=OSError("disco lleno")):
    try:
        config.save_history({})
        check("un guardado fallido se nota", False)
    except OSError:
        check("un guardado fallido se nota", True)
check("si falla a medias queda el anterior, sin restos", config.HISTORY_FILE.read_bytes() == before and not list(config.DIR.glob("*.tmp")))
tries, real_replace = [], os.replace
def busy(a, b):
    tries.append(1)
    if len(tries) < 3:
        raise PermissionError("ocupado")
    real_replace(a, b)
with mock.patch.object(config.os, "replace", busy):
    config.save_history({})
check("si otro programa lo tiene abierto, se reintenta", len(tries) == 3 and config.HISTORY_FILE.read_text(encoding="utf-8") == "{}")

pending = config.DIR / "pending.json"
marks, index = config.DIR / "bookmarks.json", config.DIR / "downloads.json"
readers = ((config.SETTINGS_FILE, config.load_settings), (config.RESUME_FILE, config.load_resume), (config.HISTORY_FILE, config.load_history),
           (marks, bm.load), (index, lib.entries), (pending, lib.load_pending))
for file, read in readers:
    for junk in (b"", b"\0" * 50, b'{"a": ', b"7"):  # vacío, ceros (apagón), cortado y de otro tipo
        for old in config.DIR.glob("*.roto-*"):
            old.unlink()
        config.damaged.clear()
        file.write_bytes(junk)
        read()
        kept = list(config.DIR.glob(f"{file.stem}.roto-*.json"))
        check(f"{file.name} dañado ({junk[:6]}) se conserva aparte", len(kept) == 1 and kept[0].read_bytes() == junk and config.damaged == kept and not file.exists())
check("sin marcadores salen las carpetas de siempre", [f["name"] for f in bm.load()["folders"]] == list(bm.DEFAULT))
check("un archivo que falta no es un archivo dañado", len(config.damaged) == 1)
config.save_settings({**config.DEFAULTS, "check_updates": False})
w2 = A.Player()
w2.timer.stop()
check("al abrir avisa de lo dañado", not w2.err_btn.isHidden() and "pending.roto-" in w2.err_text)
w2.run = lambda *a, **k: None
for name in ("history", "bookmarks"):
    (config.DIR / f"{name}.json").write_bytes(b"{")
config.load_history(), bm.load()
w2.st["ephemeral"] = True
w2.close()
check("el modo efímero borra la copia dañada del historial, no la de marcadores", [p.name.split(".")[0] for p in config.DIR.glob("*.roto-*")] == ["bookmarks"])
config.damaged.clear()

config.HISTORY_FILE.write_text("{}", encoding="utf-8")
with mock.patch.object(Path, "read_bytes", side_effect=PermissionError("ocupado")):
    try:
        config.load_history()
        check("no poder leer no es estar vacío", False)
    except PermissionError:
        check("no poder leer no es estar vacío", config.HISTORY_FILE.exists() and not config.damaged)

lib._save({"fijo": {"show": "X", "title": "t", "path": "p", "sha256": "0", "size": 1}})
bad_reads, stop = [], threading.Event()
def reader():
    while not stop.is_set():
        try:
            if "fijo" not in lib._load():
                bad_reads.append("vacío")
        except Exception as e:
            bad_reads.append(repr(e))
def writer(tag):
    for n in range(40):
        lib.add({"key": f"{tag}{n}", "title": "t"}, __file__, "0")
threads = [threading.Thread(target=reader) for _ in range(2)] + [threading.Thread(target=writer, args=(t,)) for t in "ab"]
for t in threads:
    t.start()
for t in threads[2:]:
    t.join()
stop.set()
for t in threads[:2]:
    t.join()
check(f"leer y guardar a la vez no pierde descargas {bad_reads[:1]}", not bad_reads and len(lib._load()) == 81)

# lo que no se puede descargar lo dice
from unittest.mock import patch
config.save_history({})
lib._save({})
w.hist, w.dlq, w.dl_busy, w.failed, w.st["ephemeral"], w.closing = {}, [], False, [], False, False
w.err_btn.hide()
w.enqueue({"title": "Sin dirección", "qualities": None, "subs": []})
check("lo que no se puede descargar lo dice", not w.dl_busy and not w.err_btn.isHidden() and "Sin dirección" in w.err_text)
w.err_btn.hide()
lib.save_pending([])

# una búsqueda fallida se queda a la vista hasta la siguiente
bads.clear()
w.run = lambda fn, ok, *a, bad=None: bads.append(bad)
w.url.setText("nada")
w.load()
bads[-1]("ValueError: Sin resultados para «nada»")
check("la búsqueda fallida se ve", not w.notice.isHidden() and w.notice.text() == "Sin resultados para «nada»")
w.fullscreen()
check("sin estorbar en pantalla completa", w.notice.isHidden())
w.fullscreen()
check("y vuelve al salir", not w.notice.isHidden())
w.load()
check("y se quita al buscar otra cosa", w.notice.isHidden())

# marcar como visto no mueve la lista ni pliega la serie en Recientes
w.show()
w.eps = [{"title": f"Ep {n}", "show": "Larga", "html": f"https://animeav1.com/media/larga/{n}", "qualities": None, "subs": []} for n in range(1, 61)]
w.i, w.cur = 0, w.eps[0]
w.tabs.setCurrentWidget(w.eppanel)
w.fill_list()
qt.processEvents()
bar = w.list.verticalScrollBar()
bar.setValue(bar.maximum() // 2)
at = bar.value()
w.seen_until(40)
check("la lista se queda donde estaba", at > 0 and bar.value() == at)
w.eps = [dict(e) for e in w.eps]
w.i, w.cur = 50, w.eps[50]
w.fill_list()
qt.processEvents()
check("una lista nueva va a su episodio", w.list.viewport().rect().intersects(w.list.visualItemRect(w.list.item(50))))
w.eps = []
w.tabs.setCurrentWidget(w.tree)
w.fill_tree()
serie = lambda: w.tree.topLevelItem(0).child(0)
serie().setExpanded(True)
qt.processEvents()
bar = w.tree.verticalScrollBar()
bar.setValue(bar.maximum() // 2)
at = bar.value()
serie().child(20).setCheckState(0, Qt.CheckState.Unchecked)
check("Recientes sigue desplegado y en su sitio", serie().isExpanded() and at > 0 and bar.value() == at)

# borrar vídeos descargados pregunta antes; sin nada seleccionado, no
vids = []
for n in (1, 2):
    p = config.DOWNLOADS / "Borrar" / f"{n}.mp4"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    lib.add({"key": f"borrar{n}", "title": f"Ep {n}", "show": "Borrar"}, p, "0")
    vids.append(p)
w.fill_dl()
asked, answer = [], A.QMessageBox.StandardButton.No
with patch.object(A.QMessageBox, "question", lambda *a, **k: (asked.append(a[2]), answer)[1]):
    w.dl_delete()
    check("sin selección no pregunta", not asked)
    w.dltree.setCurrentItem(w.dltree.topLevelItem(0))
    w.dl_delete()
    check("decir que no conserva los vídeos", len(asked) == 1 and "2 episodios" in asked[0] and all(p.exists() for p in vids) and len(lib.entries()) == 2)
    answer = A.QMessageBox.StandardButton.Yes
    w.dl_delete()
    check("decir que sí los borra", not any(p.exists() for p in vids) and not lib.entries())

# Archive.org ya no está: los ajustes la olvidan y lo descargado se sigue viendo sin conexión
config.save_settings({**config.DEFAULTS, "allowlist": ["archive.org", "ia800.us.archive.org", "mio.com"], "check_updates": False})
al = config.load_settings()["allowlist"]
check("los ajustes olvidan Archive.org y conservan lo tuyo", "mio.com" in al and "youtube.com" in al and not any("archive.org" in d for d in al))
p = config.DOWNLOADS / "Serie IA" / "1.mp4"
p.parent.mkdir(parents=True)
p.write_bytes(b"x")
lib.add({"ia": "serie-ia/1", "title": "Ep 1", "show": "Serie IA"}, p, lib.sha256(p))
w.run = lambda fn, ok, *a, bad=None: (calls.append((fn, a)), bads.append(bad))
calls.clear()
w.open_local("Serie IA")
fn, args = next(c for c in calls if c[0] is S.resolve)
check("lo bajado de Archive.org se abre del disco", fn(*args) == str(p))
w.fill_home(); w.fill_dl()
check("y sigue en la portada y en Descargas", any("Serie IA" in w.home.item(n).text() for n in range(w.home.count())) and "Serie IA" in w.dltree.topLevelItem(0).text(0))
bm_old = {"name": "", "folders": [{"name": "G", "folders": [], "items": [{"title": "Vieja", "url": "https://archive.org/details/x", "cover": ""}]}], "items": []}
w.bm, w.hist = bm_old, {"archive.org": {"Vieja": {"url": "https://archive.org/details/x", "series": "https://archive.org/details/x", "eps": {"https://archive.org/details/x": {"title": "V", "seen": False}}}}}
w.fill_bm(); w.fill_tree(); w.fill_home()
real_run, w.run = w.run, lambda fn, ok, *a, bad=None: A.Job(fn, *a)
def direct(fn, ok, *a, bad=None):
    try:
        ok(fn(*a))
    except Exception as e:
        bad and bad(f"{type(e).__name__}: {e}")
w.run = direct
w.bm_open(w.bmtree.topLevelItem(0).child(0))
check("un marcador antiguo dice que esa fuente ya no está", "Archive.org ya no está" in w.notice.text())
w.show_notice("")
w.tree_open(w.tree.topLevelItem(0).child(0))
check("y el historial antiguo también", "Archive.org ya no está" in w.notice.text())
w.show_notice("")
w.run = real_run

# YouTube: se ve con su audio y subtítulos, cuenta como visto, abre la serie por el episodio y no se descarga
V_ = "https://www.youtube.com/watch?v="
yt = [{"title": f"Serie EP {n}", "show": "Serie YT", "series_url": "https://www.youtube.com/playlist?list=PL1", "html": f"{V_}abc{n}", "cover": "", "qualities": None, "subs": []} for n in (9, 10)]
w.hist, w.dlq, w.dl_busy, w.st["dl_enabled"] = {}, [], False, True
w.source, w.i, w.cur = "https://www.youtube.com/playlist?list=PL1", -1, None
w.loaded(S.Eps(yt))
check("YouTube no se descarga por adelantado", not w.dlq and not w.dl_busy)
w.st["dl_enabled"] = False
w.cur.update(qualities=[("1080p", "https://r.googlevideo.com/v"), ("720p", "https://r.googlevideo.com/w")], audio="https://r.googlevideo.com/a", subs=[("es", "https://www.youtube.com/s")], lang="subtítulos en español", qsel=0)
media = w.inst.media_new.return_value
media.reset_mock()
w.start(w.token, 0, 0, 65000, "https://r.googlevideo.com/v")
opts = [c.args[0] for c in media.add_option.call_args_list]
check("VLC recibe el audio y los subtítulos por la pasarela", any(o.startswith(":input-slave=http://127.0.0.1:") for o in opts) and ":start-time=65.0" in opts and media.slaves_add.call_args.args[2].startswith(b"http://127.0.0.1:"))
check("y se ve en qué idioma está", "subtítulos en español" in w.now.text())
w.st["pref_q"], w.quality.view = "Subtitulado · X", w.quality.view
w.pick_quality(1)
check("la resolución de YouTube no pisa tu servidor preferido", w.st["pref_q"] == "Subtitulado · X" and w.st["pref_yt"] == "720p")
w.set_seen(yt[0], True)
w.fill_home()
check("la portada saca el número del título, no del código del vídeo", w.home.item(0).text() == "Serie YT\nEpisodio 9")
w.play(1)
check("los episodios van en orden en Recientes", [w.tree.topLevelItem(0).child(0).child(n).text(0) for n in (0, 1)] == ["Serie EP 9", "Serie EP 10"])
calls.clear()
w.tree_open(w.tree.topLevelItem(0).child(0).child(0))
check("un episodio de Recientes abre su serie por ahí", w.url.text() == "https://www.youtube.com/playlist?list=PL1" and w.want == f"{V_}abc9")
w.want = None
D = A.descargas_yt
with mock.patch.object(w.ytdl, "offer", return_value=False) as offer:
    w.dl_dialog(0, 1)
check("sin «Descargar vídeos» se ofrece, y si dices que no, no pasa nada", offer.called and w.stage.currentWidget() is not w.ytdl and w.sec_dl.isHidden() and not w.ytdl.links.toPlainText())
D.engine().parent.mkdir(parents=True, exist_ok=True)
D.engine().write_bytes(b"MZ")
w.dl_dialog(0, 1)
check("Descargar manda el enlace del episodio a «Descargar vídeos»", w.stage.currentWidget() is w.ytdl and w.ytdl.links.toPlainText() == f"{V_}abc9" and not w.dl_busy)
w.dl_dialog(False)
w.dl_dialog(1, 1)
check("otro episodio se suma y uno repetido no", w.ytdl.links.toPlainText().split() == [f"{V_}abc9", f"{V_}abc10"] and w.sec_dl.isChecked())
w.ytdl.links.clear()

# el aviso de un episodio que falló se va al abrir otro; el de una descarga se queda
w.eps = [{"title": f"Ep {n}", "show": "X", "html": f"https://animeav1.com/media/x/{n}", "qualities": None, "subs": []} for n in range(1, 8)]
w.play(0); bads[-1]("ValueError: roto")
check("el fallo se avisa", not w.err_btn.isHidden())
w.play(1)
check("y se quita al abrir otro episodio", w.err_btn.isHidden())
w.report("Descarga fallida: x", "red", "https://animeav1.com/media/z/1")
w.play(2)
check("el de una descarga se queda", not w.err_btn.isHidden())

w.err_btn.hide()

# títulos largos: enteros en la lista, sin barra horizontal
long_title = "Un título larguísimo de esos que ocupan bastante más que el ancho del panel lateral y antes se cortaban por la mitad"
w.eps = [{"title": long_title, "qualities": None, "subs": [], "open": "https://x.com/1"}, {"title": "Corto", "qualities": None, "subs": [], "open": "https://x.com/2"}]
w.i, w.cur = -1, None
w.tabs.setCurrentWidget(w.eppanel)
w.fill_list()
qt.processEvents()
big, small = (w.list.visualItemRect(w.list.item(n)) for n in (0, 1))
check("un título largo ocupa varias líneas", big.height() > small.height() and not w.list.horizontalScrollBar().isVisible())

# imágenes de la web: solo fotos. Un SVG podría leer archivos del PC
from PyQt6.QtCore import QBuffer, QIODevice
from PyQt6.QtGui import QPixmap
pic = QPixmap(8, 8); pic.fill(Qt.GlobalColor.red)
buf = QBuffer(); buf.open(QIODevice.OpenModeFlag.WriteOnly); pic.save(buf, "PNG")
svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><rect width="8" height="8"/></svg>'
w.st["allowlist"] = [*w.st["allowlist"], "img.com"]
for name, data, ok in (("foto", bytes(buf.data()), True), ("svg", svg, False)):
    w.img_queue.clear()
    w.next_cover, keep_next = (lambda: None), w.next_cover
    w.load_cover(f"https://img.com/{name}")
    w.img_queue[-1][1](data)
    w.next_cover = keep_next
    check(f"portada {name}: {'se ve' if ok else 'se rechaza'}", w.covers[f"https://img.com/{name}"].isNull() is not ok)
w.bm = {"name": "", "folders": [], "items": [{"title": "x", "url": 'https://x.com/<img src="//srv/x">', "cover": ""}]}
w.fill_bm()
check("la dirección de un marcador no se interpreta como HTML", "<img" not in w.bmtree.topLevelItem(0).toolTip(0))

assert not failed, failed
print("OK")
