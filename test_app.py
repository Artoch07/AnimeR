"""Regresiones de la ventana (sin red ni VLC real). Usa un HOME temporal: no toca ajustes, historial ni descargas reales."""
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
import config
import library as lib
import sources as S
import update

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

assert not failed, failed
print("OK")
