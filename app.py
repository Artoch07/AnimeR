"""AnimeR, reproductor nativo Zero-Web: PyQt6 + python-vlc. Ejecutar: python app.py"""
import colorsys
import html
import json
import os
import sys
import re
import shutil
import subprocess
import time
import traceback
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import vlc
from PyQt6.QtCore import QByteArray, QDateTime, QEvent, QLocale, QLibraryInfo, QObject, QPoint, QTranslator, QRect, QRectF, QSize, Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QCursor, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QDesktopServices, QFont, QIcon, QKeySequence, QPixmap, QRegion, QShortcut
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame, QInputDialog,
                             QHBoxLayout, QLabel, QLineEdit, QListWidget, QMainWindow, QMenu, QMessageBox,
                             QListWidgetItem, QPlainTextEdit, QPushButton, QSlider, QSpinBox, QSplitter, QScrollArea, QSystemTrayIcon, QProgressBar, QLayout, QStackedWidget, QStyle, QStyledItemDelegate, QToolTip, QToolButton, QButtonGroup, QFileDialog, QSizePolicy, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

import bookmarks as bm
import config
import descargas_yt
from icons import icon as ico
import library as lib
import snow
import sources as S
import update
from proxy import FilterProxy, MediaGateway


class Job(QThread):
    """Ejecuta una función de red fuera del hilo de la GUI."""
    done, fail = pyqtSignal(object), pyqtSignal(str)

    def __init__(self, fn, *args):
        super().__init__()
        self.fn, self.args = fn, args

    def run(self):
        try:
            self.done.emit(self.fn(*self.args))
        except Exception as e:  # se muestra en la barra de estado
            self.fail.emit(f"{type(e).__name__}: {e}")


class SettingsDialog(QDialog):
    def __init__(self, st, parent=None, on_apply=lambda new: None):
        super().__init__(parent)
        self.on_apply = on_apply
        self.setWindowTitle("Ajustes")
        self.proxy = QLineEdit(st["proxy"])
        self.proxy.setToolTip("El filtro de conexiones interno siempre está activo (solo pasan los dominios permitidos).\nAquí puedes encadenarlo con un proxy externo; déjalo vacío si no usas ninguno.")
        self.proxy.setPlaceholderText("proxy externo opcional: http://host:puerto o socks5://host:puerto")
        self.allow = QPlainTextEdit("\n".join(st["allowlist"]))
        self.eph = QCheckBox("Modo efímero: borrar historial y descargas al cerrar")
        self.eph.setChecked(st["ephemeral"])
        self.snow = QCheckBox("Nieve navideña (del 1 de diciembre al 15 de enero)")
        self.snow.setChecked(st["snow"])
        self.upd = QCheckBox("Buscar actualizaciones al arrancar")
        self.upd.setChecked(st["check_updates"])
        self.auto = QCheckBox("Reproducción automática del siguiente episodio")
        self.auto.setChecked(st["autoplay"])
        self.dl = QCheckBox("Descargar episodio por adelantado")
        self.dl.setChecked(st["dl_enabled"])
        self.ahead = QSpinBox()
        self.ahead.setRange(1, 10)
        self.ahead.setValue(st["dl_ahead"])
        self.delep = QCheckBox("Borrar episodio al terminar de verlo")
        self.delep.setChecked(st["del_episode"])
        self.delse = QCheckBox("Borrar serie completa al terminar su último episodio")
        self.delse.setChecked(st["del_series"])
        self.cap = QSpinBox()
        self.cap.setRange(1, 5000)
        self.cap.setSuffix(" GB")
        self.cap.setValue(st["max_total_gb"])
        self.fcap = QSpinBox()
        self.fcap.setRange(1, 200)
        self.fcap.setSuffix(" GB")
        self.fcap.setValue(st["max_file_gb"])
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Aplicar")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        body = self.body = QWidget()
        f = QFormLayout(body)
        self.scroll = QScrollArea()
        self.scroll.setWidget(body)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer = QVBoxLayout(self)
        outer.addWidget(self.scroll)
        self.color = QComboBox()
        self.color.addItems(list(COLORS))
        self.color.setCurrentText(st["color"])
        f.addRow("Color", self.color)
        f.addRow(self.snow)
        self.voices = QCheckBox("Voces más claras (menos graves)")
        self.voices.setChecked(st["clear_voices"])
        f.addRow(self.voices)
        f.addRow(self.auto)
        f.addRow(self.upd)
        f.addRow(self.eph)
        head = QLabel("Descargas")
        head.setObjectName("head")
        f.addRow(head)
        f.addRow(self.dl)
        tip = "1 = solo el episodio actual.\nMás de 1 = el actual y los siguientes."
        self.lbl_ahead = QLabel(f"Episodios de golpe  <span style='color:#{COLORS.get(st['color'], COLOR)[3]}'>(?)</span>")
        self.lbl_ahead.setToolTip(tip)
        self.ahead.setToolTip(tip)
        f.addRow(self.lbl_ahead, self.ahead)
        f.addRow(self.delep)
        f.addRow(self.delse)
        self.lbl_cap, self.lbl_fcap = QLabel("Límite total de descargas"), QLabel("Límite por archivo")
        f.addRow(self.lbl_cap, self.cap)
        f.addRow(self.lbl_fcap, self.fcap)
        if hasattr(parent, "ytdl"):
            head = QLabel("Descargar vídeos")
            head.setObjectName("head")
            f.addRow(head)
            self.engine_btn = QPushButton()
            self.engine_btn.setAutoDefault(False)
            self.engine_btn.clicked.connect(self.engine_click)
            f.addRow(self.engine_btn)
            parent.ytdl.changed.connect(self.sync_engine)
            self.sync_engine()
        self.dl.toggled.connect(self.sync_dl)
        self.sync_dl()
        self.adv_btn = QPushButton("Avanzado  ▸")
        self.adv_btn.setCheckable(True)
        self.adv_btn.setAutoDefault(False)
        self.adv = QWidget()
        af = QFormLayout(self.adv)
        af.setContentsMargins(0, 0, 0, 0)
        note = QLabel("El filtro de conexiones interno siempre está activo.")
        note.setStyleSheet("color:#8a93a6")
        af.addRow(note)
        af.addRow("Proxy externo\n(opcional)", self.proxy)
        af.addRow("Dominios permitidos\n(uno por línea)", self.allow)
        self.adv.hide()
        self.adv_btn.toggled.connect(self.show_adv)
        f.addRow(self.adv_btn)
        f.addRow(self.adv)
        if hasattr(parent, "show_keys"):
            keys = QPushButton("Atajos de teclado (F1)")
            keys.setAutoDefault(False)
            keys.clicked.connect(lambda: parent.show_keys())
            f.addRow(keys)
        outer.addWidget(bb)  # fuera del scroll: Aplicar siempre a la vista
        self.bb = bb
        self.apply_btn = bb.button(QDialogButtonBox.StandardButton.Ok)
        self.saved = self.result_settings()
        for sig in (self.color.currentTextChanged, self.proxy.textChanged, self.allow.textChanged, self.ahead.valueChanged, self.cap.valueChanged, self.fcap.valueChanged, self.voices.toggled,
                    *(c.toggled for c in (self.snow, self.auto, self.upd, self.eph, self.dl, self.delep, self.delse))):
            sig.connect(self.sync_apply)
        self.sync_apply()
        self.fit()

    def fit(self):
        """Tan alta como su contenido, sin salirse de la pantalla (entonces aparece la barra de desplazamiento)."""
        self.body.layout().activate()
        area, m, hint = self.screen().availableGeometry(), self.layout().contentsMargins(), self.body.sizeHint()
        bar = self.scroll.verticalScrollBar().sizeHint().width()
        h = hint.height() + self.bb.sizeHint().height() + self.layout().spacing() + m.top() + m.bottom()
        title = max(self.frameGeometry().height() - self.height(), 40)  # la barra de título aún no se sabe antes de mostrarse
        self.resize(min(hint.width() + bar + m.left() + m.right(), area.width()), min(h, area.height() - title))
        if self.isVisible():
            over = self.frameGeometry().bottom() - area.bottom()
            if over > 0:
                self.move(self.x(), max(self.y() - over, area.top()))

    def showEvent(self, e):
        super().showEvent(e)
        self.fit()

    def sync_apply(self):
        self.apply_btn.setEnabled(self.result_settings() != self.saved)

    def show_adv(self, on):
        self.adv.setVisible(on)
        self.adv_btn.setText("Avanzado  ▾" if on else "Avanzado  ▸")
        self.fit()

    def sync_dl(self):
        """Las opciones de descarga por adelantado se ven siempre, en gris mientras no se active. Las de borrar valen también para lo que bajas a mano."""
        on = self.dl.isChecked()
        for w in (self.ahead, self.cap, self.fcap, self.lbl_ahead, self.lbl_cap, self.lbl_fcap):
            w.setEnabled(on)

    def sync_engine(self):
        installing = self.parent().ytdl.installing
        self.engine_btn.setEnabled(not installing)
        self.engine_btn.setText("Descargando…" if installing else "Borrar «Descargar vídeos»…" if descargas_yt.engine().is_file() else "Descargar vídeos de YouTube y otras webs…")

    def engine_click(self):
        ytdl = self.parent().ytdl
        if not descargas_yt.engine().is_file():
            return ytdl.need_engine(lambda: None)
        if ytdl.busy():
            return QMessageBox.information(self, "Ajustes", "Hay una descarga en curso. Espera a que termine o cancélala.")
        yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
        for text in ("¿Borrar «Descargar vídeos»?\n\nSe quita su programa (yt-dlp) y desaparece del menú principal. Los vídeos que ya bajaste no se borran.",
                     "¿Seguro que quieres borrarlo?\n\nPara volver a usarlo tendrás que descargarlo otra vez."):
            if QMessageBox.question(self, "Borrar «Descargar vídeos»", text, yes | no, no) != yes:
                return
        try:
            ytdl.remove_engine()
        except OSError as e:
            return QMessageBox.warning(self, "Ajustes", f"No se pudo borrar yt-dlp: {e}")
        if self.parent().stage.currentWidget() is ytdl:
            self.parent().stage.setCurrentWidget(self.parent().home)

    def doms(self):
        return [d.strip().lower() for d in self.allow.toPlainText().splitlines() if d.strip()]

    def accept(self):
        bad = [d for d in self.doms() if not S.valid_domain(d)]
        if bad:
            self.adv_btn.setChecked(True)  # que se vea el campo del que habla el aviso
            # un sufijo como "com" o "ba" permitiría medio internet
            QMessageBox.warning(self, "Dominio no válido", "Usa dominios completos (ej. youtube.com), no sufijos públicos:\n" + "\n".join(bad))
            return
        self.saved = self.result_settings()  # aplicar no cierra la ventana
        self.on_apply(self.saved)
        self.sync_apply()

    def result_settings(self):
        return {"color": self.color.currentText(), "snow": self.snow.isChecked(), "proxy": self.proxy.text().strip(), "allowlist": self.doms(),
                "ephemeral": self.eph.isChecked(), "autoplay": self.auto.isChecked(), "check_updates": self.upd.isChecked(), "dl_enabled": self.dl.isChecked(),
                "dl_ahead": self.ahead.value(), "del_episode": self.delep.isChecked(), "del_series": self.delse.isChecked(),
                "max_total_gb": self.cap.value(), "max_file_gb": self.fcap.value(),
                "clear_voices": self.voices.isChecked()}


# color de la app: acento, hover, brillo, texto de ayuda y tres fondos teñidos. STYLE está escrito en rojo y se traduce.
COLORS = {
    "Rojo": ("d7263d", "ee3a50", "ff3b4e", "ff6b79", "31191e", "43292f", "5c3b43"),
    "Morado": ("7c3aed", "9055f5", "9d6bff", "b794ff", "221933", "352647", "4c3a66"),
    "Azul": ("2563eb", "3b78f6", "4f8cff", "84adff", "172136", "233250", "364b73"),
    "Verde": ("15803d", "1c9a4b", "2fbf63", "6fda96", "142a1d", "1f3d2b", "305740"),
    "Rosa": ("db2777", "ea4290", "ff5ca8", "ff8fc3", "341725", "492436", "65374e"),
    "Luca": ("2f6fc4", "3f82d8", "7cc4ff", "a8d8ff", "16253a", "223653", "345076"),
    "Cris": ("e0218a", "ee3a9d", "ff4fb0", "ff8fcd", "4a1535", "641f48", "86305f"),
    "Dorado": ("a66a10", "be7d1a", "e8a532", "f0bd66", "2e2414", "42341d", "5e4a2a"),
}
COLOR = COLORS["Rojo"]
THEMES = {"Luca": (.6, 1, .5), "Cris": (.91, 1.5, .65)}  # tono, luz y saturación de los fondos; sus imágenes, en assets/<nombre>
MINE = {}  # tema personal: {nombre: carpeta}


def load_mine(folder):
    """Tema personal, fuera de la app: carpeta con face.png, fondo.png, panel.png y tema.json {name, colors, tone}
    (como una entrada de COLORS y otra de THEMES). Si falta algo o está mal, se ignora."""
    try:
        t = json.loads((folder / "tema.json").read_text(encoding="utf-8"))
        name, colors, tone = t["name"], tuple(t["colors"]), tuple(float(n) for n in t["tone"])
        ok = (isinstance(name, str) and name and name not in COLORS and len(colors) == 7 and all(re.fullmatch("[0-9a-f]{6}", c) for c in colors)
              and len(tone) == 3 and all(0 <= n <= 3 for n in tone) and all((folder / f"{n}.png").is_file() for n in ("face", "fondo", "panel")))
    except (OSError, ValueError, KeyError, TypeError):
        return
    if ok:
        COLORS[name], THEMES[name], MINE[name] = colors, tone, folder


load_mine(config.DIR / "tema")


def run_mine(w):
    """Extras del tema personal: su tema.py (código del propio usuario, en su PC) recibe la ventana y este módulo."""
    for folder in MINE.values():
        f = folder / "tema.py"
        try:
            if f.is_file():
                exec(compile(f.read_text(encoding="utf-8"), str(f), "exec"), {"w": w, "app": sys.modules[__name__], "folder": folder})
        except Exception as e:  # un tema roto no impide usar la app
            w.status.showMessage(f"El tema personal ha fallado: {type(e).__name__}: {e}", 15000)


STYLE = """
QWidget{background:#110d0f;color:#e8e8ec;font-size:13px}
QMainWindow,QDialog{background:#110d0f}
QLineEdit,QSpinBox,QPlainTextEdit{background:#1d171a;border:1px solid #33272c;border-radius:9px;padding:7px 10px;selection-background-color:#d7263d}
QLineEdit:focus,QSpinBox:focus,QPlainTextEdit:focus{border-color:#ff3b4e}
QComboBox{background:#1d171a;border:1px solid #33272c;border-radius:9px;padding:6px 10px}
QComboBox:hover{border-color:#5c3b43}
QComboBox::drop-down{border:0;width:24px}
QComboBox::down-arrow{image:url(@DOWN@);width:10px;height:10px}
QSpinBox{padding-right:30px;max-width:120px}
QCheckBox::indicator,QTreeView::indicator,QListView::indicator{width:18px;height:18px;border:1px solid #5c3b43;border-radius:5px;background:#1d171a}
QCheckBox::indicator:hover,QTreeView::indicator:hover,QListView::indicator:hover{border-color:#ff3b4e}
QCheckBox::indicator:checked,QTreeView::indicator:checked,QListView::indicator:checked{background:#d7263d;border-color:#d7263d;image:url(@CHECK@)}
QCheckBox{spacing:8px}
QCheckBox:disabled,QSpinBox:disabled,QLabel:disabled,QComboBox:disabled,QLineEdit:disabled{color:#5b6070}
QSpinBox:disabled{background:#161113}
QSpinBox::up-button{subcontrol-origin:border;subcontrol-position:top right;width:24px;border-left:1px solid #33272c;border-top-right-radius:9px;background:#221b1e}
QSpinBox::down-button{subcontrol-origin:border;subcontrol-position:bottom right;width:24px;border-left:1px solid #33272c;border-bottom-right-radius:9px;background:#221b1e}
QSpinBox::up-button:hover,QSpinBox::down-button:hover{background:#2f2429}
QSpinBox::up-button:pressed,QSpinBox::down-button:pressed{background:#d7263d}
QPushButton#section{background:transparent;border:1px solid transparent;border-radius:9px;padding:6px 14px;color:#9aa1b2;font-weight:600}
QPushButton#section:focus{border-color:#ff3b4e}
QPushButton#section:hover{background:#241c1f;color:#e8e8ec}
QPushButton#section:checked{background:#d7263d;color:white}
QPushButton#error{background:#3a1a1f;border:1px solid #d7263d;border-radius:8px;padding:2px 10px;color:#ffd7dc}
QLabel#notice{background:#3a1a1f;border:1px solid #d7263d;border-radius:8px;padding:8px 12px;color:#ffd7dc}
QPushButton#error:hover{background:#d7263d;color:white}
QFrame#dlcard{background:#181315;border:1px solid #2b2125;border-radius:12px}
QFrame#dlcard QLabel{background:transparent}
QProgressBar{background:#2b2125;border:0;border-radius:4px}
QProgressBar::chunk{background:#d7263d;border-radius:4px}
QSpinBox::up-arrow{image:url(@UP@);width:10px;height:10px}
QSpinBox::down-arrow{image:url(@DOWN@);width:10px;height:10px}
QComboBox QAbstractItemView{background:#1d171a;border:1px solid #33272c;selection-background-color:#d7263d;outline:0}
QPushButton{background:#221b1e;border:1px solid #33272c;border-radius:9px;padding:7px 14px}
QPushButton:hover{background:#2f2429;border-color:#5c3b43}
QPushButton:focus,QListWidget:focus,QTreeWidget:focus,QComboBox:focus{border-color:#ff3b4e}
QPushButton:pressed{background:#43292f}
QPushButton:disabled{background:#161113;border-color:#221b1e;color:#5b6070}
QPushButton#primary{background:#d7263d;border-color:#d7263d;color:white;font-weight:600}
QPushButton#primary:hover{background:#ee3a50}
QPushButton#primary:disabled{background:#161113;border-color:#221b1e;color:#5b6070}
QPushButton#play{background:#d7263d;border-color:#d7263d;color:white;border-radius:18px}
QPushButton#play:hover{background:#ee3a50}
QWidget#ctrl QPushButton{font-size:15px;padding:0}
QListWidget,QTreeWidget{background:#181315;border:1px solid #2b2125;border-radius:12px;outline:0;padding:6px}
QTreeWidget{indentation:16}
QListWidget::item,QTreeWidget::item{padding:8px 8px;border-radius:8px;margin:1px 0}
QListWidget::item:hover,QTreeWidget::item:hover{background:#241c1f}
QListWidget::item:selected,QTreeWidget::item:selected{background:#31191e;color:#ffffff;border-left:3px solid #d7263d}
QListWidget::item:selected:!active,QTreeWidget::item:selected:!active{background:#31191e;color:#ffffff}
QTreeView{show-decoration-selected:0}
QTreeView::branch,QTreeView::branch:selected,QTreeView::branch:hover{background:#181315}
QTreeView::branch:has-children:!has-siblings:closed,QTreeView::branch:closed:has-children:has-siblings{image:url(@RIGHT@)}
QTreeView::branch:open:has-children:!has-siblings,QTreeView::branch:open:has-children:has-siblings{image:url(@DOWN@)}
QListWidget::item:disabled,QTreeWidget::item:disabled{color:#6c7384;background:transparent}
QToolButton#nav{background:#1d171a;border:1px solid #33272c;border-radius:11px;padding:9px 2px;font-size:12px;color:#aab0c0}
QToolButton#nav:hover{background:#2b2125;color:#e8e8ec}
QToolButton#nav:checked{background:#d7263d;border-color:#d7263d;color:white;font-weight:600}
QSlider::groove:horizontal{height:5px;background:#33272c;border-radius:2px}
QSlider::sub-page:horizontal{background:#ff3b4e;border-radius:2px}
QSlider::handle:horizontal{width:14px;margin:-5px 0;border-radius:7px;background:#e8e8ec}
QSlider#seek::groove:horizontal{height:8px;background:#33272c;border-radius:4px}
QSlider#seek::sub-page:horizontal{background:#ff3b4e;border-radius:4px}
QSlider#seek::handle:horizontal{width:18px;margin:-6px 0;border-radius:9px;background:#fff}
QSplitter::handle{background:transparent;width:10px}
QMenu{background:#1d171a;border:1px solid #33272c;border-radius:10px;padding:6px}
QMenu::item{padding:8px 24px;border-radius:7px}
QMenu::item:selected{background:#d7263d}
QMenu::separator{height:1px;background:#33272c;margin:5px 8px}
QStatusBar{background:#0b0809;color:#9aa1b2}
QStatusBar::item{border:0}
QToolTip{background:#1d171a;color:#e8e8ec;border:1px solid #33272c;padding:4px}
QScrollBar:vertical{background:transparent;width:10px;margin:2px}
QScrollBar::handle:vertical{background:#3d2d32;border-radius:5px;min-height:28px}
QScrollBar::handle:vertical:hover{background:#5c3b43}
QScrollBar::add-line,QScrollBar::sub-line{height:0}
QLabel#head{color:#9aa1b2;padding:2px 4px}
QListWidget#home{background:#110d0f;padding:4px 0}
QPushButton#skip{background:rgba(12,13,17,175);border:1px solid rgba(255,255,255,170);border-radius:8px;color:white;font-size:15px;font-weight:600;padding:11px 22px}
QPushButton#skip:hover{background:rgba(255,255,255,225);color:#0b0c0f}
QPushButton#brand{background:transparent;border:1px solid transparent;border-radius:19px;padding:3px 12px 3px 4px;font-size:17px;font-weight:700;color:#ffffff}
QPushButton#brand:hover{background:#221b1e;border-color:#d7263d}
QListWidget#home{border:0}
QLabel#now{font-size:16px;font-weight:600;padding:2px 8px}
QMessageBox QLabel{color:#e8e8ec}
QWidget#card QLabel,QWidget#card QScrollArea,QWidget#cardbody,QWidget#cardplain{background:transparent}
QWidget#card QListWidget{background:transparent;border:0;padding:0}
QWidget#card QListWidget::item{background:rgba(255,255,255,14)}
QWidget#card QListWidget::item:hover{background:rgba(255,255,255,34)}
QWidget#card QListWidget::item:selected{background:rgba(255,255,255,56)}
QWidget#card QWidget#qt_scrollarea_vcontainer,QWidget#card QScrollBar{background:transparent}
QLabel#cardtitle{font-size:26px;font-weight:700;color:#ffffff}
QLabel#cardmeta,QLabel#cardtext{font-size:14px;color:#d5d2d8}
QLabel#cardgenres{color:#9aa1b2}
QLabel#cardhead{font-size:16px;font-weight:600;color:#ffffff}
QWidget#card QLabel#cardcover{background:rgba(255,255,255,14);border-radius:12px;color:#9aa1b2}
"""


def style(color="Rojo"):
    """Tema con las flechas de los selectores numéricos y desplegables (imágenes de assets/)."""
    assets = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "assets").replace("\\", "/")
    global COLOR
    COLOR = COLORS.get(color, COLORS["Rojo"])
    css = re.sub("#(" + "|".join(COLORS["Rojo"]) + ")", lambda m: "#" + COLOR[COLORS["Rojo"].index(m[1])], STYLE)
    if color in THEMES:  # además de los acentos, se tiñen los fondos y el dibujo del tema se asoma tras las listas
        hue, light, sat = THEMES[color]

        def tint(m):
            h, li, s = colorsys.rgb_to_hls(*(int(m[1][i:i + 2], 16) / 255 for i in (0, 2, 4)))
            if li > .3 or .1 < h < .9:
                return m[0]
            return "#" + "".join(f"{round(c * 255):02x}" for c in colorsys.hls_to_rgb(hue, li * light, min(s * 2, sat)))
        css = re.sub("#([0-9a-f]{6})", tint, css)
        css += "\nQWidget#empty{background:transparent}"
        for sel, img in (("QListWidget,QTreeWidget", "panel"), ("QListWidget#home", "fondo")):
            css += f"\n{sel}{{background-image:url({theme_img(color, img)});background-repeat:no-repeat;background-position:bottom right;background-attachment:fixed}}"
    return css.replace("@UP@", assets + "/arrow_up.png").replace("@DOWN@", assets + "/arrow_down.png").replace("@RIGHT@", assets + "/arrow_right.png").replace("@CHECK@", assets + "/check.png")


def asset(*name):
    return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "assets", *name)


def theme_img(theme, img):
    return (str(MINE[theme] / f"{img}.png") if theme in MINE else asset(theme.lower(), f"{img}.png")).replace("\\", "/")


SEEN = "#a3a9b8"  # lo ya visto: apagado, pero legible


class VideoFrame(QFrame):
    """Zona de vídeo: clic = pausa, doble clic = pantalla completa. En el minireproductor, además, arrastrar mueve y los bordes redimensionan."""
    clicked, doubled = pyqtSignal(), pyqtSignal()
    mini, swallow, press = False, False, None

    def edges(self, p):
        e, m = Qt.Edge(0), 10
        for near, edge in ((p.x() < m, Qt.Edge.LeftEdge), (p.x() >= self.width() - m, Qt.Edge.RightEdge),
                           (p.y() < m, Qt.Edge.TopEdge), (p.y() >= self.height() - m, Qt.Edge.BottomEdge)):
            if near:
                e |= edge
        return e

    def mousePressEvent(self, e):
        self.swallow, self.press = False, None
        if self.mini and e.button() == Qt.MouseButton.LeftButton:
            edges = self.edges(e.position().toPoint())
            if edges:
                self.swallow = True
                self.window().windowHandle().startSystemResize(edges)
            else:
                self.press = e.globalPosition().toPoint()

    def mouseMoveEvent(self, e):
        if self.press is not None and (e.globalPosition().toPoint() - self.press).manhattanLength() >= QApplication.startDragDistance():
            self.press, self.swallow = None, True  # arrastrar no es un clic: no pausa
            self.window().windowHandle().startSystemMove()

    def mouseReleaseEvent(self, e):
        self.press = None
        if e.button() == Qt.MouseButton.LeftButton and not self.swallow:
            self.clicked.emit()
        self.swallow = False

    def mouseDoubleClickEvent(self, e):
        self.swallow = True  # el segundo «soltar» del doble clic no debe pausar
        self.doubled.emit()


class FlowLayout(QLayout):
    """Coloca los widgets en fila y los pasa a la línea siguiente cuando no caben: al estrechar la ventana nada desaparece."""

    def __init__(self, hspace=8, vspace=8):
        super().__init__()
        self.items, self.hs, self.vs = [], hspace, vspace

    def addItem(self, item):
        self.items.append(item)

    def count(self):
        return len(self.items)

    def itemAt(self, i):
        return self.items[i] if 0 <= i < len(self.items) else None

    def takeAt(self, i):
        return self.items.pop(i) if 0 <= i < len(self.items) else None

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._place(QRect(0, 0, w, 0), True)

    def setGeometry(self, r):
        super().setGeometry(r)
        self._place(r, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        s = QSize()
        for i in self.items:
            s = s.expandedTo(i.minimumSize())
        return s

    def _place(self, r, test):
        x, y, lh, row = r.x(), r.y(), 0, []

        def put():
            for i, x, sz in row if not test else ():
                i.setGeometry(QRect(QPoint(x, y + (lh - sz.height()) // 2), sz))  # centrados en su fila
        for i in self.items:
            if i.widget() and i.widget().isHidden():
                continue
            sz = i.sizeHint()
            if x + sz.width() > r.right() + 1 and lh:
                put()
                x, y, lh, row = r.x(), y + lh + self.vs, 0, []
            row.append((i, x, sz))
            x += sz.width() + self.hs
            lh = max(lh, sz.height())
        put()
        return y + lh - r.y()


class ListKeys(QObject):
    """En una lista con el foco, las flechas la recorren (y no mueven el volumen) e Intro abre. Viendo un vídeo mandan sus teclas."""
    MOVE = (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right)

    def __init__(self, view, watching, open_):
        super().__init__(view)
        self.watching, self.open = watching, open_
        view.installEventFilter(self)

    def eventFilter(self, w, e):
        if e.type() == QEvent.Type.ShortcutOverride and e.key() in self.MOVE and not self.watching():
            e.accept()
            return True
        if e.type() == QEvent.Type.KeyPress and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            it = w.currentItem()
            if it and it.flags() & Qt.ItemFlag.ItemIsEnabled:
                self.open(it)
            return True
        return False


class Tiles(QListWidget):
    """Rejilla de tarjetas (portada, catálogo y YouTube): reparte el ancho en columnas iguales y las pinta enteras.
    Cada tarjeta es un elemento con «título\nlínea» y, en TILE, lo que lleva encima la imagen: tag, badge, local, frac y line."""
    TILE = Qt.ItemDataRole.UserRole + 2
    LEAST = 160  # ancho mínimo de una columna

    def __init__(self, ratio, wide, line=True):
        super().__init__()
        self.ratio, self.wide, self.line, self.cols = ratio, wide, line, 1  # alto/ancho de la imagen, ancho cómodo, ¿lleva línea bajo el título?
        self.setObjectName("home")
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setMovement(QListWidget.Movement.Static)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setItemDelegate(TilePainter(self))

    def fit(self):
        room = self.width() - 28  # barra de desplazamiento y holgura, esté o no: si no, al aparecer cambiaría las columnas
        self.cols = max(room // self.wide, 2 if room >= 2 * self.LEAST else 1)
        w = room // self.cols - 1
        cell = QSize(w, int((w - 16) * self.ratio) + 26 + self.fontMetrics().height() * (3 if self.line else 2))
        if cell != self.gridSize():
            self.setGridSize(cell)
            self.verticalScrollBar().setSingleStep(cell.height() // 4)

    def resizeEvent(self, e):
        self.fit()
        super().resizeEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.count() == 1 and self.item(0).data(self.TILE) is None:  # un aviso, no una tarjeta
            p = QPainter(self.viewport())
            p.setPen(QColor("#9aa1b2"))
            p.drawText(self.viewport().rect().adjusted(20, 30, -20, 0), Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap, self.item(0).text())

    def cards(self):
        """Los huecos de las tarjetas que se ven."""
        for k in range(self.verticalScrollBar().value() // max(self.gridSize().height(), 1) * self.cols, self.count()):
            r = self.visualItemRect(self.item(k))
            if r.top() > self.viewport().height():
                return
            yield r


class TilePainter(QStyledItemDelegate):
    def sizeHint(self, o, i):
        return self.parent().gridSize()

    @staticmethod
    def two_lines(fm, text, w):
        first, rest = "", text.split()
        while rest and fm.horizontalAdvance(f"{first} {rest[0]}".strip()) <= w:
            first = f"{first} {rest.pop(0)}".strip()
        cut = lambda t: fm.elidedText(t, Qt.TextElideMode.ElideRight, w)
        return [first, cut(" ".join(rest))] if first and rest else [first or cut(text)]

    def paint(self, p, o, i):
        d = i.data(Tiles.TILE)
        if d is None:
            return
        name, _, line = i.data(Qt.ItemDataRole.DisplayRole).partition("\n")
        hot, key = (bool(o.state & s) for s in (QStyle.StateFlag.State_MouseOver, QStyle.StateFlag.State_HasFocus))
        accent = QColor("#" + COLOR[2])
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        p.setPen(QPen(accent, 2) if key else Qt.PenStyle.NoPen)
        if hot or key:
            p.setBrush(QColor(255, 255, 255, 22))
            p.drawRoundedRect(QRectF(o.rect).adjusted(2, 2, -2, -2), 12, 12)
        pic = QRectF(o.rect.x() + 8, o.rect.y() + 8, o.rect.width() - 16, int((o.rect.width() - 16) * self.parent().ratio))
        path = QPainterPath()
        path.addRoundedRect(pic, 9, 9)
        p.save()
        p.setClipPath(path)
        p.fillRect(pic, QColor("#221b1e"))
        icon = i.data(Qt.ItemDataRole.DecorationRole)
        if icon and not icon.isNull():
            pm = icon.pixmap(QSize(999, 999))
            p.drawPixmap(pic, pm, QRectF(pm.rect()))
        if d.get("frac"):
            bar = QRectF(pic.x(), pic.bottom() - 5, pic.width(), 5)
            p.fillRect(bar, QColor(0, 0, 0, 190))
            bar.setWidth(pic.width() * d["frac"])
            p.fillRect(bar, accent)
        p.restore()
        if hot:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(accent, 2))
            p.drawPath(path)
        font = QFont(o.font)
        small = QFont(font)
        small.setPixelSize(11)
        small.setBold(True)
        p.setFont(small)
        for text, fill, right, low in ((d.get("tag"), QColor(12, 10, 11, 225), True, True), (d.get("badge"), QColor("#" + COLOR[0]), True, False), (d.get("local") and "En tu PC", QColor("#1f8a4c"), False, False)):
            if text:
                w = min(p.fontMetrics().horizontalAdvance(text) + 14, pic.width() - 12)
                box = QRectF(pic.right() - w - 6 if right else pic.x() + 6, pic.bottom() - 26 if low else pic.y() + 6, w, 20)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(fill)
                p.drawRoundedRect(box, 6, 6)
                p.setPen(QColor("white"))
                p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        p.setPen(QColor("#ffffff" if hot or key else "#e8e8ec"))
        fm, x, y = p.fontMetrics(), int(pic.x()) + 1, int(pic.bottom()) + 7 + p.fontMetrics().ascent()
        for text in self.two_lines(fm, name, int(pic.width()) - 2):
            p.drawText(x, y, text)
            y += fm.height()
        font.setWeight(QFont.Weight.Normal)
        p.setFont(font)
        p.setPen(QColor("#a3a9b8"))
        p.drawText(x, y, p.fontMetrics().elidedText(d.get("line", line), Qt.TextElideMode.ElideRight, int(pic.width()) - 2))
        p.restore()


class EpisodeList(QListWidget):
    """Avisa al pintarse: así se piden solo las miniaturas que se ven, sea al abrir, al desplazar o al ensanchar."""
    painted = pyqtSignal()

    def paintEvent(self, e):
        super().paintEvent(e)
        self.painted.emit()


class Backdrop(QWidget):
    """Página con una portada desenfocada y oscura de fondo."""
    resized = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.src = self.done = None

    def set_image(self, pm):
        self.src, self.done = None if pm is None or pm.isNull() else pm, None
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.resized.emit()

    def paintEvent(self, e):
        if not self.src:
            return
        if self.done is None or self.done.size() != self.size():  # reducir y ampliar desenfoca; una vez por tamaño, no en cada pintado
            grow, smooth = Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation
            pm = self.src
            for size in (QSize(28, 28), QSize(90, 90), QSize(270, 270), self.size()):
                pm = pm.scaled(size, grow, smooth)
            self.done = pm.copy((pm.width() - self.width()) // 2, (pm.height() - self.height()) // 3, self.width(), self.height())
            shade = QLinearGradient(0, 0, 0, self.height())
            shade.setColorAt(0, QColor(10, 8, 9, 165))
            shade.setColorAt(1, QColor(10, 8, 9, 225))
            p = QPainter(self.done)
            p.fillRect(self.done.rect(), shade)
            p.end()
        p = QPainter(self)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 12, 12)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setClipPath(path)
        p.drawPixmap(0, 0, self.done)


class SeekSlider(QSlider):
    """Barra de tiempo grande: clic y arrastre saltan a esa posición, y al pasar el ratón muestra el tiempo."""

    def __init__(self, length_ms):
        super().__init__(Qt.Orientation.Horizontal)
        self.length_ms = length_ms
        self.setRange(0, 1000)
        self.setMouseTracking(True)
        self.setMinimumHeight(30)
        self.setObjectName("seek")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def _at(self, x):
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(x), max(self.width(), 1))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.setValue(self._at(e.position().x()))
            self.setSliderDown(True)

    def mouseMoveEvent(self, e):
        v = self._at(e.position().x())
        if self.isSliderDown():
            self.setValue(v)
        s = max(self.length_ms(), 0) * v // 1000 // 1000
        QToolTip.showText(e.globalPosition().toPoint(), f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}", self)

    def mouseReleaseEvent(self, e):
        if self.isSliderDown():
            self.setSliderDown(False)  # emite sliderReleased -> salta a la posición


class Tabs(QWidget):
    """Pestañas visuales: botones grandes (icono + texto) repartidos a todo el ancho, así que siempre caben."""

    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        self.bar, self.stack, self.group = QHBoxLayout(), QStackedWidget(), QButtonGroup(self)
        self.bar.setSpacing(6)
        v.addLayout(self.bar)
        v.addWidget(self.stack, 1)

    def addTab(self, w, text, icon, tip=""):
        b = QToolButton()
        b.setIcon(ico(icon))
        b.setIconSize(QSize(22, 22))
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        b.setObjectName("nav")
        b.setText(text)
        b.setToolTip(tip)
        b.setCheckable(True)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        idx = self.stack.addWidget(w)
        self.group.addButton(b, idx)
        self.bar.addWidget(b, 1)
        b.clicked.connect(lambda _=False, w=w: self.stack.setCurrentWidget(w))
        b.setChecked(idx == 0)

    def setCurrentWidget(self, w):
        self.stack.setCurrentWidget(w)
        self.group.button(self.stack.indexOf(w)).setChecked(True)


class DownloadDialog(QDialog):
    """Elegir cuántos episodios (los N siguientes desde el actual) o cuáles marcar a mano."""

    def __init__(self, eps, start, st, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Descargar episodios")
        self.eps, self.st = eps[start:], st
        self.count = QSpinBox()
        self.count.setRange(1, len(self.eps))
        self.count.setValue(min(10, len(self.eps)))
        self.list = QListWidget()
        for k, e in enumerate(self.eps):
            it = QListWidgetItem(f"{start + k + 1}. {e['title']}" + ("  (descargado)" if lib.get(e) else "") + ("  ← actual" if k == 0 else ""))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            self.list.addItem(it)
        self.info = QLabel()
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f = QFormLayout(self)
        f.addRow("Cuántos, desde el actual", self.count)
        f.addRow(QLabel("…o marca a mano los que quieras:"))
        f.addRow(self.list)
        self.engine = QComboBox()
        self.engine.addItem("Automático")
        f.addRow("Motor de descarga", self.engine)
        f.addRow(self.info)
        f.addRow(bb)
        self.engine.currentIndexChanged.connect(self.estimate)
        if parent and self.eps:  # los motores se ven en la página del primer episodio
            parent.run(S.engines, lambda res: self.engine.addItems(dict.fromkeys(res[1])), st, dict(self.eps[0]), bad=lambda m: None)
        self.count.valueChanged.connect(self.pick)
        self.list.itemChanged.connect(self.estimate)
        self.pick(self.count.value())

    def pick(self, n):
        self.list.blockSignals(True)
        for k in range(self.list.count()):
            self.list.item(k).setCheckState(Qt.CheckState.Checked if k < n else Qt.CheckState.Unchecked)
        self.list.blockSignals(False)
        self.estimate()

    def chosen(self):
        extra = {"engine": self.engine.currentText()} if self.engine.currentIndex() > 0 else {}
        return [{**e, **extra} if extra else e for k, e in enumerate(self.eps) if self.list.item(k).checkState() == Qt.CheckState.Checked]

    def estimate(self):
        new = [e for e in self.chosen() if e.get("engine") or not lib.get(e)]
        ent = lib.entries().values()
        used, cap = lib.total(), self.st["max_total_gb"] << 30
        txt = f"{len(new)} por descargar · usado {used / 2**30:.1f} de {self.st['max_total_gb']} GB"
        warn = False
        if ent and new:
            est = sum(e["size"] for e in ent) / len(ent) * len(new)
            txt += f"\nEstimado ≈ {est / 2**30:.1f} GB (según el tamaño medio de lo ya descargado)"
            warn = used + est > cap
        if warn:
            txt += f"\nAtención: superarías el límite total: al llegar al tope las descargas se detienen (puedes subirlo en Ajustes)"
        if old := sum(1 for e in new if lib.get(e)):
            txt += f"\n{old} ya descargado(s): se sustituirán cuando termine el nuevo"
        self.info.setText(txt)
        self.info.setStyleSheet("color:#c0392b" if warn else "")


class Player(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"AnimeR {update.VERSION}")
        self.setWindowIcon(QIcon(os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(__file__)), "assets", "icon.png")))
        self.resize(1100, 650)
        self.st = config.load_settings()
        self.eps, self.i, self.source = [], -1, ""
        self.token = 0          # descarta respuestas de red obsoletas
        self.loads = 0          # ídem para listas: solo vale la última carga o búsqueda pedida
        self.airing = {}        # id de AniList -> episodios ya emitidos (solo series en emisión)
        self.airing_asked = set()
        self.sched = {}         # slug de AnimeAV1 -> último episodio subido (página /horario)
        self.tray = None
        self.pending_seek = 0   # minuto (ms) en el que arrancará el vídeo, hasta que arranca
        self.jobs = set()
        self.hist, self.search, self.want, self.cur_seen = config.load_history(), None, None, True
        self.cur, self.dlq, self.dl_busy, self.dl_stop, self.dl_info, self.trash = None, [], False, False, None, set()
        self.warned, self.bm, self.covers, self.hold = False, bm.load(), {}, False
        self.qbase, self.alts, self.play_when_ready, self.jumped = [], [], None, None
        self.err_url, self.err_playing = "", False
        self.installing = False
        self.img_queue, self.img_active = [], 0
        self.failed, self.closing = lib.load_pending(), False  # descargas sin terminar
        self.want_next, self.cover_asked, self.aid_asked = False, set(), set()
        self.card, self.card_from = {}, None  # ficha abierta y cómo estaba todo antes de abrirla (para «Volver»)
        self.news, self.news_ts, self.news_busy = {}, 0, False  # lo último de cada canal oficial de YouTube
        self.loading = False  # hay un episodio resolviéndose: VLC aún informa del estado del anterior
        self.was_max = False  # para volver de pantalla completa como estabas
        self.mini, self.mini_geo, self.normal_geo = False, None, None
        # fs = modo solo vídeo (F). No es isFullScreen(): el botón verde del Mac pone la ventana a pantalla completa con la interfaz
        self.fs, self.was_full = False, False
        self.go = False  # True = arrancar solo (siguiente episodio / cambio de calidad); si no, espera al botón ⏯
        self.inst = None
        self.player = None
        self.proxy = S.PROXY = FilterProxy(lambda: self.st["allowlist"], lambda: self.st["proxy"])  # tráfico de requests/yt-dlp
        self.gw = MediaGateway(lambda: self.st)  # VLC solo habla con esta pasarela local, nunca con internet

        # --- UI ---
        self.url = QLineEdit()
        self.url.setPlaceholderText("¿Qué vemos hoy?  Escribe un anime o pega una dirección")
        self.url.setToolTip("Un nombre busca en tu última web · yt:nombre busca en los canales oficiales de YouTube")
        self.url.returnPressed.connect(self.load)
        self.bar = QWidget()
        bl = QHBoxLayout(self.bar)
        bl.setContentsMargins(0, 0, 0, 0)
        self.brand = brand = self._btn(" AnimeR", self.go_home, "Inicio: tus series (vuelve a pulsar para volver al vídeo)", "brand")
        brand.setIcon(QIcon(self.avatar(self.st["color"])))
        brand.setIconSize(QSize(32, 32))
        brand.setCursor(Qt.CursorShape.PointingHandCursor)
        brand.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # al abrir, el foco es del buscador
        bl.addWidget(brand)
        bl.addWidget(self.url)
        bl.addWidget(self._btn("Cargar", self.load, "Cargar la dirección o buscar (Enter)", "primary"))
        bl.addWidget(self._btn("", self.settings, "Ajustes", icon="settings"))
        self.upd_btn = self._btn("", self.update_click, "Buscar actualizaciones", icon="refresh")
        bl.addWidget(self.upd_btn)
        self.side_btn = self._btn(" Panel", self.toggle_side, "Ocultar el panel lateral (lista, recientes, descargas)", icon="panel")
        self.side_on = True
        bl.addWidget(self.side_btn)

        self.notice = QLabel()  # la última carga o búsqueda falló: se queda a la vista hasta la siguiente
        self.notice.setObjectName("notice")
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setWordWrap(True)
        self.notice.hide()

        self.video = VideoFrame()
        self.vclick = QTimer(self, singleShot=True, interval=220, timeout=lambda: self.toggle())
        self.video.clicked.connect(self.vclick.start)
        self.video.doubled.connect(lambda: (self.vclick.stop(), self.toggle_mini() if self.mini else self.fullscreen()))
        self.video.setStyleSheet("background:#000;border-radius:10px")
        self.video.setMinimumSize(320, 180)
        self.video.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.now = QLabel("Pega una dirección arriba para empezar")
        self.now.setObjectName("now")
        self.now.setTextFormat(Qt.TextFormat.PlainText)  # lleva títulos que vienen de la web: nunca como HTML
        self.now.setWordWrap(True)
        self.now.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.list = EpisodeList()
        self.list.painted.connect(self.load_thumbs, Qt.ConnectionType.QueuedConnection)
        self.list.setWordWrap(True)  # un título largo sigue en otra línea; sin barra horizontal
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.list.currentItemChanged.connect(self.follow_ep)
        ListKeys(self.list, self.watching, lambda it: self.list_click(self.list.row(it)))
        self.list.itemClicked.connect(lambda it: self.list_click(self.list.row(it)))
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.list_menu)
        self.dltree = QTreeWidget()
        self.dltree.setHeaderHidden(True)
        self.dltree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.dltree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.dltree.customContextMenuRequested.connect(self.dl_menu)
        self.dltree.itemDoubleClicked.connect(self.dl_open)
        QShortcut(QKeySequence("Delete"), self.dltree, activated=self.dl_delete, context=Qt.ShortcutContext.WidgetShortcut)
        self.bmtree = QTreeWidget()
        self.bmtree.setHeaderHidden(True)
        self.bmtree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.bmtree.customContextMenuRequested.connect(self.bm_menu)
        self.bmtree.itemDoubleClicked.connect(self.bm_open)
        QShortcut(QKeySequence("Delete"), self.bmtree, activated=self.bm_remove, context=Qt.ShortcutContext.WidgetShortcut)
        self.sbox = QLineEdit()
        self.sbox.setPlaceholderText("Buscar en esta web…")
        self.sbox.setVisible(False)
        self.sbox.returnPressed.connect(self.do_search)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.tree_menu)
        self.tree.itemDoubleClicked.connect(self.tree_open)
        self.tree.itemChanged.connect(self.tree_changed)
        QShortcut(QKeySequence("Delete"), self.tree, activated=self.tree_delete, context=Qt.ShortcutContext.WidgetShortcut)
        self.dlhead = QLabel()
        self.dlhead.setObjectName("head")
        self.dlhead.setWordWrap(True)
        self.dlhead.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        dlbar = QWidget()
        db = QHBoxLayout(dlbar)
        db.setContentsMargins(0, 0, 0, 0)
        db.addWidget(self._btn(" Abrir carpeta", self.dl_open_folder, icon="folder"))
        db.addWidget(self._btn(" Mover fuera…", self.dl_move, icon="move"))
        dlpanel = QWidget()
        dv = QVBoxLayout(dlpanel)
        dv.setContentsMargins(0, 0, 0, 0)
        dv.addWidget(self.dlhead)
        self.dluse = QProgressBar()
        self.dluse.setFixedHeight(8)
        self.dluse.setTextVisible(False)
        self.dluse.setAccessibleName("Espacio de descargas usado")
        dv.addWidget(self.dluse)
        dv.addWidget(dlbar)
        dv.addWidget(self.dltree, 1)
        self.tabs = Tabs()
        self.eppanel = QWidget()
        el = QVBoxLayout(self.eppanel)
        el.setContentsMargins(0, 0, 0, 0)
        el.setSpacing(6)
        self.ephead = QLabel()
        self.ephead.setObjectName("head")
        self.ephead.setWordWrap(True)
        el.addWidget(self.ephead)
        self.resume_btn = self._btn("", self.resume_series, name="primary")
        self.resume_at = None  # (índice, ms)
        self.resume_btn.hide()
        el.addWidget(self.resume_btn)
        el.addWidget(self.list, 1)
        self.tabs.addTab(self.eppanel, "Episodios", "episodes")
        self.tabs.addTab(self.tree, "Recientes", "recent")
        self.tabs.addTab(dlpanel, "Descargas", "download")
        self.tabs.addTab(self.bmtree, "Marcadores", "bookmark")
        self.schedtree = QTreeWidget()
        self.schedtree.setHeaderHidden(True)
        self.schedtree.setAccessibleName("Horario")
        self.schedtree.itemDoubleClicked.connect(self.sched_open)
        self.tabs.addTab(self.schedtree, "Horario", "calendar", "Qué días salen los episodios (★ = las que estás viendo)")
        for tree, fn in ((self.tree, self.tree_open), (self.dltree, self.dl_open), (self.bmtree, self.bm_open), (self.schedtree, self.sched_open)):
            ListKeys(tree, self.watching, fn)
        self.side = QWidget()
        sl = QVBoxLayout(self.side)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.addWidget(self.sbox)
        sl.addWidget(self.tabs, 1)

        self.slider = SeekSlider(lambda: self.player.get_length())
        self.slider.sliderReleased.connect(lambda: self.player.set_position(self.slider.value() / 1000))
        self.t_cur, self.t_len = QLabel("0:00"), QLabel("0:00")
        for lb in (self.t_cur, self.t_len):
            lb.setMinimumWidth(52)
            lb.setStyleSheet("color:#9aa1b2")
        self.t_len.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.speed = QComboBox()
        self.speed.setToolTip("Velocidad")
        self.speed.addItems(["0.75×", "1×", "1.25×", "1.5×", "2×"])
        self.speed.setCurrentIndex(1)
        self.speed.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.speed.activated.connect(lambda i: self.player.set_rate((0.75, 1, 1.25, 1.5, 2)[i]))
        self.vol = QSlider(Qt.Orientation.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setValue(self.st["volume"])
        self.vol.setMinimumWidth(60)
        self.vol.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.vol.valueChanged.connect(lambda v: self.player.audio_set_volume(v))
        self.quality = QComboBox()
        self.quality.setToolTip("Calidad")
        self.quality.activated.connect(self.pick_quality)
        self.quality.setPlaceholderText("Calidad")
        self.quality.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.ctrl = QWidget()
        cv = QVBoxLayout(self.ctrl)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(8)
        self.seekw = QWidget()
        seek = QHBoxLayout(self.seekw)
        seek.setContentsMargins(0, 0, 0, 0)
        seek.setSpacing(10)
        seek.addWidget(self.t_cur)
        seek.addWidget(self.slider, 1)
        seek.addWidget(self.t_len)
        cv.addWidget(self.seekw)
        # ventana propia: VLC pinta en una ventana nativa y taparía un widget normal puesto encima
        self.osd = QFrame(self, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.osd.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.osd.setStyleSheet("QFrame{background:#0b0c0f}")
        self.osd.setWindowOpacity(0.8)
        QHBoxLayout(self.osd).setContentsMargins(16, 10, 16, 10)
        flow = FlowLayout()
        cv.addLayout(flow)

        def group(*ws):
            g = QWidget()
            gl = QHBoxLayout(g)
            gl.setContentsMargins(0, 0, 0, 0)
            for w in ws:
                gl.addWidget(w)
            flow.addWidget(g)

        def tb(icon, fn, tip, name="", w=40):
            b = self._btn("", fn, tip, name, icon)
            b.setFixedSize(w, 36)
            return b
        self.play_btn = tb("play", self.toggle, "Reproducir / pausa (Espacio)", "play", 56)
        self.playing = False
        group(tb("prev", lambda: self.step(-1), "Episodio anterior (P)"), tb("back", lambda: self.seek(-10000), "Retroceder 10 s (←)"),
              self.play_btn, tb("fwd", lambda: self.seek(10000), "Adelantar 10 s (→)"),
              tb("next", lambda: self.step(1), "Episodio siguiente (N)"))
        vl = QLabel()
        vl.setPixmap(ico("volume").pixmap(20, 20))
        vl.setToolTip("Volumen")
        self.vol.setFixedWidth(90)
        group(vl, self.vol)
        for cb, w in ((self.speed, 66), (self.quality, 124)):
            cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(6)
            cb.setFixedWidth(w)
            flow.addWidget(cb)
        self.quality.view().setMinimumWidth(340)
        group(tb("download", self.dl_dialog, "Descargar episodios…"), tb("mini", self.toggle_mini, "Minireproductor (V)"), tb("fullscreen", self.fullscreen, "Pantalla completa (F)"))

        left = QWidget()
        self.left_lay = ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(10)
        self.home = Tiles(300 / 212, 170)
        self.home.setAccessibleName("Seguir viendo")
        self.home.itemClicked.connect(self.home_open)
        self.home.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.home.customContextMenuRequested.connect(self.home_menu)
        self.empty = QWidget(self.home)
        self.empty.setObjectName("empty")  # transparente en el tema Luca: si no, tapa a Ayaka
        ev = QVBoxLayout(self.empty)
        ev.addStretch(1)
        msg = QLabel("Todavía no estás viendo nada.\nLo que empieces aparecerá aquí para seguir donde lo dejaste.")
        msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        msg.setWordWrap(True)
        msg.setStyleSheet("color:#8a93a6;font-size:14px;background:transparent")
        ev.addWidget(msg)
        go = self._btn("Explorar el catálogo", self.show_catalog, name="primary")
        ev.addWidget(go, 0, Qt.AlignmentFlag.AlignHCenter)
        ev.addStretch(2)
        QVBoxLayout(self.home).addWidget(self.empty)
        self.stage = QStackedWidget()  # portada «Continuar viendo» hasta que se reproduce algo
        self.stage.addWidget(self.home)
        self.stage.addWidget(self.video)
        self.stage.addWidget(self.build_catalog())
        self.ytdl = descargas_yt.Panel(self)
        self.stage.addWidget(self.ytdl)
        self.stage.addWidget(self.build_news())
        self.stage.addWidget(self.build_card())
        for grid, fn in ((self.home, self.home_open), (self.cat, self.cat_open), (self.newslist, self.news_open)):
            ListKeys(grid, self.watching, fn)
        self.stage.currentChanged.connect(self.sync_stage)
        self.snow = snow.Snow(self.stage, lambda: self.st["snow"] and snow.season() and self.stage.currentWidget() not in (self.video, self.cardpage), self.solid)
        self.stage.currentChanged.connect(self.snow.sync)
        ll.addWidget(self.stage, 1)
        ll.insertWidget(0, self.now)
        self.sections = QWidget()  # «Seguir viendo» / «Catálogo» / …; en una ventana estrecha pasan a otra línea
        sec = FlowLayout()
        self.sections.setLayout(sec)
        sec.setContentsMargins(0, 0, 0, 0)
        self.sec_home = self._btn("Seguir viendo", lambda: self.stage.setCurrentWidget(self.home))
        self.sec_cat = self._btn("Catálogo", self.show_catalog, "Explorar todos los animes")
        self.sec_dl = self._btn("Descargar vídeos", self.show_ytdl, "Bajar vídeos o MP3 de YouTube y otras webs pegando su enlace")
        for b in (self.sec_home, self.sec_cat, self.sec_dl):
            b.setCheckable(True)
            b.setObjectName("section")
        self.sec_yt = self._btn("YouTube oficial", self.show_yt, "Lo último que han subido los canales oficiales de anime")
        self.sec_yt.setObjectName("section")
        self.sec_yt.setCheckable(True)
        for b in (self.sec_home, self.sec_cat, self.sec_yt, self.sec_dl):
            sec.addWidget(b)
        self.ytdl.changed.connect(self.sync_ytdl)
        self.sync_ytdl()
        ll.insertWidget(0, self.sections)
        ll.addWidget(self.ctrl)
        self.sync_stage()
        self.split = split = QSplitter()
        split.addWidget(left)
        split.addWidget(self.side)
        split.setSizes([760, 400])
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)  # el panel lateral conserva su ancho; el vídeo se queda con lo que sobra
        split.setChildrenCollapsible(False)
        split.setHandleWidth(14)
        self.side.setMinimumWidth(430)  # caben las cinco pestañas sin cortarse
        left.setMinimumWidth(360)
        self.setMinimumSize(840, 480)
        self.ctrl.setObjectName("ctrl")
        root = QWidget()
        self.root_lay = rl = QVBoxLayout(root)
        rl.setContentsMargins(14, 12, 14, 6)
        rl.setSpacing(10)
        rl.addWidget(self.bar)
        rl.addWidget(self.notice)
        rl.addWidget(split, 1)
        self.setCentralWidget(root)
        for w_ in (self.list, self.tree, self.bmtree, self.dltree, self.schedtree):
            w_.setIconSize(QSize(46, 64))
        # ventana propia, como la capa de pantalla completa: un widget normal quedaría debajo del vídeo de VLC
        self.skip = QPushButton("Saltar intro  »", self)
        self.skip.setObjectName("skip")
        self.back = QPushButton("Vista normal", self)
        self.back.setObjectName("skip")
        self.back.clicked.connect(self.normal_view)
        for b in (self.skip, self.back):  # flotan sobre el vídeo sin quitar el foco
            b.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowDoesNotAcceptFocus)
            b.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            b.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.skip.clicked.connect(self.skip_click)
        self.status = self.statusBar()
        self.dlstrip = QFrame()  # descarga en curso, solo mientras descarga
        self.dlstrip.setObjectName("dlcard")
        card = QHBoxLayout(self.dlstrip)
        card.setContentsMargins(12, 10, 12, 10)
        card.setSpacing(12)
        self.dl_img = QLabel()
        self.dl_img.setFixedSize(96, 54)
        self.dl_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.dl_label, self.dl_sub, self.dl_pct = QLabel(), QLabel(), QLabel()
        for lb, css in ((self.dl_label, "font-weight:600;font-size:14px"), (self.dl_sub, "color:#9aa1b2;font-size:12px"), (self.dl_pct, "font-weight:700;font-size:20px")):
            lb.setTextFormat(Qt.TextFormat.PlainText)  # lleva títulos que vienen de la web
            lb.setStyleSheet(css)
        for lb in (self.dl_label, self.dl_sub):
            lb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.dl_bar = QProgressBar()
        self.dl_bar.setFixedHeight(8)
        self.dl_bar.setTextVisible(False)
        self.dl_bar.setAccessibleName("Progreso de la descarga")
        mid = QVBoxLayout()
        mid.setSpacing(5)
        for wd in (self.dl_label, self.dl_bar, self.dl_sub):
            mid.addWidget(wd)
        card.addWidget(self.dl_img)
        card.addLayout(mid, 1)
        card.addWidget(self.dl_pct)
        card.addWidget(self._btn("Cancelar", self.ask_cancel, "Cancelar la descarga y la cola"))
        self.dl_marks = []  # (hora, bytes) de los últimos segundos, para la velocidad
        self.dlstrip.hide()
        rl.addWidget(self.dlstrip)
        self.sec_label = QLabel()
        shield = QLabel()
        shield.setPixmap(ico("shield", "#9aa1b2").pixmap(16, 16))
        self.err_btn = QPushButton()  # el último error se queda a la vista; un clic lo copia
        self.err_btn.setObjectName("error")
        self.err_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.err_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.err_btn.clicked.connect(self.copy_error)
        self.err_btn.hide()
        self.status.addPermanentWidget(self.err_btn)
        self.status.addPermanentWidget(shield)
        self.status.addPermanentWidget(self.sec_label)

        # --- Atajos ---
        self.keys = (("Space", "Espacio", "Reproducir / pausa", self.toggle),
                     ("Right", "→", "Adelantar 10 s", lambda: self.seek(10000)), ("Left", "←", "Retroceder 10 s", lambda: self.seek(-10000)),
                     ("N", "N", "Episodio siguiente", lambda: self.step(1)), ("P", "P", "Episodio anterior", lambda: self.step(-1)),
                     ("G", "G", "Ir a un episodio", self.goto_ep), ("I", "I", "Saltar la intro", self.skip_intro),
                     ("Up", "↑", "Subir el volumen", lambda: self.vol.setValue(self.vol.value() + 5)),
                     ("Down", "↓", "Bajar el volumen", lambda: self.vol.setValue(self.vol.value() - 5)),
                     ("M", "M", "Silencio", lambda: self.player.audio_toggle_mute()),
                     ("+", "+", "Más velocidad", lambda: self.step_speed(1)), ("-", "-", "Menos velocidad", lambda: self.step_speed(-1)),
                     ("F", "F", "Pantalla completa", self.fullscreen), ("Esc", "Esc", "Salir del minireproductor, de pantalla completa, de la ficha o del buscador", self.escape),
                     ("V", "V", "Minireproductor: solo el vídeo, siempre encima (arrastra para moverlo)", self.toggle_mini),
                     *((f"Ctrl+{n + 1}", f"Ctrl + {n + 1}", f"Panel: {b.text()}", lambda n=n: self.open_tab(n)) for n, b in enumerate(self.tabs.group.buttons())),
                     ("Ctrl+L", "Ctrl + L", "Escribir en el buscador", self.focus_search), ("F1", "F1", "Ver estos atajos", self.show_keys))
        for seq, _, _, fn in self.keys:
            QShortcut(QKeySequence(seq), self, activated=fn)

        for w_, name in ((self.url, "Buscar un anime o pegar una dirección"), (self.sbox, "Buscar en esta web"), (self.video, "Vídeo"),
                         (self.slider, "Posición del vídeo"), (self.vol, "Volumen"), (self.speed, "Velocidad"), (self.quality, "Calidad"),
                         (self.home, "Seguir viendo"), (self.list, "Episodios"), (self.tree, "Recientes"),
                         (self.dltree, "Descargas"), (self.bmtree, "Marcadores")):
            w_.setAccessibleName(name)

        self.timer = QTimer(self, interval=500, timeout=self.tick)
        self.fs_timer = QTimer(self, interval=100, timeout=self.fs_tick)
        self.skip_timer = QTimer(self, interval=200, timeout=self.skip_tick)
        self.skip_timer.start()
        self.cover_timer = QTimer(self, singleShot=True, interval=300, timeout=lambda: (self.fill_bm(), self.fill_tree(), self.fill_home()))
        self.ticks = 0
        self.init_vlc()
        self.fill_list()
        self.fill_tree()
        self.fill_dl()
        self.fill_bm()
        self.fill_home()
        self.fill_sched()
        QTimer.singleShot(2000, self.check_sched)
        QTimer.singleShot(1000, self.offer_pending)
        self.sched_timer = QTimer(self, interval=30 * 60_000, timeout=self.check_sched)
        self.sched_timer.start()
        if self.st["geometry"]:
            self.restoreGeometry(QByteArray.fromBase64(self.st["geometry"].encode()))
        self.url.setText(config.load_resume().get("source", ""))  # lo último que viste, listo para Cargar
        self.timer.start()
        if config.damaged:
            self.report("Había datos guardados dañados", "AnimeR ha seguido sin ellos. Se conservan aparte:\n" + "\n".join(map(str, config.damaged)))
        self.new = None  # info de la actualización detectada
        update.cleanup()
        if self.st["check_updates"]:
            QTimer.singleShot(3000, lambda: self.check_update(False))

    @staticmethod
    def avatar(color=""):
        src = QPixmap(theme_img(color, "face") if color in THEMES else asset("icon.png"))
        out = QPixmap(96, 96)
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        clip = QPainterPath()
        clip.addEllipse(2, 2, 92, 92)
        p.setClipPath(clip)
        p.drawPixmap(QRect(0, 0, 96, 96), src, QRect(src.width() // 6, 0, src.width() * 2 // 3, src.width() * 2 // 3))
        p.setClipping(False)
        p.setPen(QPen(QColor("#" + COLOR[0]), 4))
        p.drawEllipse(2, 2, 92, 92)
        p.end()
        return out

    def intro(self, theme):
        """Saludo al abrir. Luca: pantallazo azul de mentira, tres fogonazos del gato y el gato riéndose. Cris: un men
        saluda, ofrece la mano y choca. Un clic lo corta."""
        full = self.screen().geometry()
        cat = QLabel(self, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        cat.setWordWrap(True)
        cat.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)  # los recortes flotan sobre lo que haya detrás
        timer = QTimer(cat, singleShot=True)
        boom = self.inst.media_player_new()  # aparte: no toca el reproductor del episodio

        def bsod():
            cat.setStyleSheet(f"background:#0078d7;color:#fff;font-size:26px;padding:{full.height() // 8}px {full.width() // 10}px")
            cat.setText("<p style='font-size:140px'>:(</p><p>Se ha producido un problema en el PC y es necesario reiniciarlo.<br>"
                        "Solo estamos recopilando información sobre el error.</p><p>0% completado</p><p style='font-size:16px'>Código de detención: LUCA_DETECTED</p>")
            cat.setGeometry(full)
            cat.show()

        def meme(image, sound, size=.8):
            cat.hide()
            cat.setStyleSheet("background:transparent")
            pm = QPixmap(asset(theme.lower(), image)).scaled(int(full.width() * size), int(full.height() * size),
                                                            Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            cat.setGeometry(QRect(full.center() - QPoint(pm.width() // 2, pm.height() // 2), pm.size()))
            cat.setPixmap(pm)
            if sound:
                play(sound)
            cat.show()

        def play(sound):
            boom.stop()
            boom.set_media(self.inst.media_new_path(asset(theme.lower(), sound)))
            boom.play()

        # cada paso: (cuánto dura, qué hace). La duración son ms o una condición del audio, para ir clavado al sonido
        ended, started = lambda: boom.get_state() == vlc.State.Ended, lambda: boom.get_time() > 0 or ended()
        if theme == "Cris":  # mano tendida mientras saluda; al acabar, clap, y las manos chocan justo cuando empieza a sonar
            steps = [(ended, lambda: meme("mano.png", "hola.mp3", .65)), (started, lambda: play("clap.mp3")),
                     (1500, lambda: meme("choque.png", None, .65))]
        else:
            steps = [(2500, bsod)] + [(450, lambda: meme("gato.png", "boom.mp3")), (250, cat.hide)] * 3 + [(3600, lambda: meme("risa.png", "risa.mp3"))]

        def end(_=None):
            timer.stop()
            steps.clear()
            boom.stop()
            boom.release()
            cat.hide()
            cat.deleteLater()

        until, waited = None, 0

        def advance():
            nonlocal until, waited
            if until and not until() and waited < 8000:  # tope por si VLC no llega a reproducir
                waited += 20
                return timer.start(20)
            if not steps:
                return end()
            wait, fn = steps.pop(0)
            fn()
            until, waited = (wait, 0) if callable(wait) else (None, 0)
            timer.start(20 if until else wait)

        timer.timeout.connect(advance)
        cat.mousePressEvent = end
        advance()
        return cat

    def go_home(self):
        if self.stage.currentWidget() is self.home:
            if self.cur is not None:
                self.stage.setCurrentWidget(self.video)
            return
        self.quiet()
        self.stage.setCurrentWidget(self.home)

    def quiet(self):
        """Nada se queda sonando detrás de la portada."""
        self.go = self.hold = False
        self.player.set_pause(1)
        self.player.audio_set_mute(False)

    def solid(self):
        """Lo que se lee o se pulsa en la página: la nieve cae por detrás."""
        page, out = self.stage.currentWidget(), QRegion()
        for grid in (self.home, self.cat, self.newslist):
            if grid.isVisibleTo(self.stage):
                at = grid.viewport().mapTo(self.stage, QPoint(0, 0))
                for r in grid.cards():
                    out += r.intersected(grid.viewport().rect()).translated(at)
        for kind in (QPushButton, QLabel, QLineEdit, QComboBox, QCheckBox, QPlainTextEdit, QProgressBar):
            for w in page.findChildren(kind):
                if w.isVisibleTo(self.stage):
                    out += QRect(w.mapTo(self.stage, QPoint(0, 0)), w.size())
        return out

    def watching(self):
        return self.stage.currentWidget() is self.video

    def sync_stage(self):
        page = self.stage.currentWidget()
        browsing = page is not self.video
        if not browsing and self.url.hasFocus():
            self.setFocus()  # al irse la rejilla, Qt pasa el foco al buscador y las teclas del reproductor se escribirían ahí
        if browsing and self.mini:
            self.toggle_mini()
        self.ctrl.setVisible(not browsing and not self.only_video())
        if hasattr(self, "sections"):
            self.sections.setVisible(browsing)
            self.sec_home.setChecked(page is self.home)
            self.sec_cat.setChecked(page is self.catpage)
            self.sec_dl.setChecked(page is self.ytdl)
            self.sec_yt.setChecked(page is self.newspage)
        card = page is self.cardpage
        self.dock_list(card)
        if self.side.parentWidget() and not self.only_video():  # la ficha ya lleva el título y los episodios: el panel le quitaría el sitio
            self.now.setVisible(not card and page is not self.newspage)  # YouTube lleva su título junto a los botones
            self.side_btn.setVisible(not card)
            self.sync_side()
        if browsing:
            self.now.setText({self.home: "Seguimos donde lo dejaste", self.ytdl: "Descargar vídeos", self.newspage: "Lo último en YouTube oficial"}.get(page, "Catálogo de anime"))
        else:
            self.update_now()

    def sync_side(self):
        """El panel deja su sitio en la ficha y, si solo diría «Aquí aparecerán los episodios», en las páginas para explorar."""
        page = self.stage.currentWidget()
        idle = page in (self.catpage, self.newspage, self.ytdl) and self.tabs.stack.currentWidget() is self.eppanel and not self.eps and not self.search
        self.side.setVisible(self.side_on and not self.only_video() and page is not self.cardpage and not idle)

    def open_tab(self, n):
        if self.only_video() or self.stage.currentWidget() is self.cardpage:
            return
        self.side_on = True
        self.tabs.setCurrentWidget(self.tabs.stack.widget(n))
        self.sync_side()

    def escape(self):
        if self.url.hasFocus() or self.sbox.hasFocus():
            return self.setFocus()  # vuelven a funcionar las teclas de una letra
        if self.mini:
            self.toggle_mini()
        elif self.fs:
            self.fullscreen()
        elif self.stage.currentWidget() is self.cardpage:
            self.card_back()
        elif self.isFullScreen():
            self.showNormal()

    def keyPressEvent(self, e):
        b = self.focusWidget()
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and isinstance(b, QPushButton):
            return b.click()
        super().keyPressEvent(e)

    def focus_search(self):
        if self.mini:
            self.toggle_mini()
        if self.fs:
            self.fullscreen()
        self.url.setFocus()
        self.url.selectAll()

    def step_speed(self, d):
        i = max(0, min(self.speed.currentIndex() + d, self.speed.count() - 1))
        self.speed.setCurrentIndex(i)
        self.player.set_rate((0.75, 1, 1.25, 1.5, 2)[i])
        self.status.showMessage(f"Velocidad {self.speed.currentText()}", 2000)

    def keys_text(self):
        return "\n".join(f"{shown}\t{what}" for _, shown, what, _ in self.keys)

    def show_keys(self):
        QMessageBox.information(self, "Atajos de teclado", self.keys_text())

    def toggle_side(self):
        show = self.side_on = not self.side.isVisible()
        if show and not self.eps and self.stage.currentWidget() is not self.home:
            self.tabs.setCurrentWidget(self.tree)  # sin serie abierta, algo que enseñar
        self.sync_side()
        self.side_btn.setToolTip("Ocultar el panel lateral" if show else "Mostrar el panel lateral (lista, recientes, descargas)")

    def showEvent(self, e):
        super().showEvent(e)
        if not getattr(self, "_sized", False):  # reparto inicial: el panel lateral con ancho fijo, el vídeo con el resto
            self._sized = True
            self.split.setSizes([max(self.width() - 440, 400), 420])

    def _btn(self, text, fn, tip="", name="", icon=""):
        b = QPushButton(text)
        if icon:
            b.setIcon(ico(icon))
            b.setIconSize(QSize(20, 20))
        b.setToolTip(tip)
        key = re.search(r"\s*\(([^()]+)\)$", tip)  # «Episodio anterior (P)»: el nombre sin la tecla, la tecla aparte
        b.setAccessibleName(text.strip() or (tip[:key.start()] if key else tip))
        if key:
            b.setAccessibleDescription(f"Tecla: {key[1]}")
        if name:
            b.setObjectName(name)
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # con el tabulador, no con un clic: Espacio sigue siendo la pausa
        b.clicked.connect(lambda: fn())
        return b

    # --- VLC ---
    def init_vlc(self):
        self.inst = vlc.Instance(*self.vlc_args())
        ver = re.match(r"(\d+)\.(\d+)\.(\d+)", vlc.libvlc_get_version().decode())
        if ver and tuple(map(int, ver.groups())) < (3, 0, 21):  # versiones anteriores tienen fallos de decodificadores conocidos
            self.status.showMessage(f"VLC {ver.group()} es antiguo y tiene fallos de seguridad conocidos: actualízalo", 20000)
        self.player = self.inst.media_player_new()
        self.player.audio_set_volume(self.vol.value())
        self.player.video_set_mouse_input(False)  # los clics llegan a la ventana (pausa / pantalla completa), no a VLC
        self.player.video_set_key_input(False)
        self.apply_voices()
        wid = int(self.video.winId())
        {"win32": self.player.set_hwnd, "darwin": self.player.set_nsobject}.get(sys.platform, self.player.set_xwindow)(wid)

    # --- Carga / reproducción ---
    def clear_error(self, ep):
        """El aviso sobra en cuanto ese mismo episodio se está descargando o reproduciendo."""
        if self.err_url and self.err_url == (ep.get("html") or ep.get("page")):
            self.err_url = ""
            self.err_btn.hide()

    def report(self, what, msg, url="", playing=False):
        """`playing`: el fallo es del episodio que se intentaba ver; sobra al abrir otro."""
        self.err_url, self.err_playing = url, playing
        self.err_text = "\n".join(x for x in (f"AnimeR {update.VERSION}", what, url, msg) if x)
        self.err_btn.setText(f"⚠  {what[:60]} — clic para copiar el error")
        self.err_btn.setToolTip(f"<p>{html.escape(msg[:600])}</p>")
        self.err_btn.show()

    def copy_error(self):
        QApplication.clipboard().setText(self.err_text)
        self.err_btn.hide()  # ya lo tienes: no hace falta que siga ahí
        self.status.showMessage("Error copiado: ya puedes pegarlo", 4000)

    def run(self, fn, ok, *args, bad=None):
        j = Job(fn, *args)
        self.jobs.add(j)
        j.done.connect(ok)
        j.fail.connect(bad or (lambda m: self.report("Algo falló", m, self.url.text())))
        j.finished.connect(lambda: self.jobs.discard(j))
        j.start()

    def load(self, card=False):
        text = self.url.text().strip()
        if text:
            self.source = text
            self.status.showMessage("Cargando metadatos…")
            self.fetch_list(S.load, self.st, text, card=card)

    # --- YouTube oficial: lo último de sus canales ---
    def build_news(self):
        self.newspage = QWidget()
        v = QVBoxLayout(self.newspage)
        v.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        head = QLabel("Lo último en YouTube oficial")
        head.setObjectName("now")
        head.setWordWrap(True)
        row.addWidget(head, 1)
        row.addWidget(self._btn("Ver series", self.show_yt_series, "Todas las series de estos canales, en la lista de la derecha", icon="episodes"))
        self.news_btn = self._btn("Actualizar", self.load_news, "Volver a mirar los canales", icon="refresh")
        row.addWidget(self.news_btn)
        v.addLayout(row)
        self.news_note = QLabel()
        self.news_note.setObjectName("notice")
        self.news_note.setTextFormat(Qt.TextFormat.PlainText)
        self.news_note.setWordWrap(True)
        self.news_note.hide()
        v.addWidget(self.news_note)
        self.newslist = Tiles(180 / 320, 210)
        self.newslist.setAccessibleName("Lo último en YouTube oficial")
        self.newslist.itemClicked.connect(self.news_open)
        v.addWidget(self.newslist, 1)
        return self.newspage

    def drop_results(self):
        """Al ir a otra página, los resultados de la búsqueda anterior dejan sitio."""
        if self.eps and self.eps[0].get("open"):
            self.eps, self.search = [], None
            self.url.clear()
            self.status.clearMessage()
            self.sbox.hide()
            self.fill_list()

    def show_yt(self):
        self.drop_results()
        if self.stage.currentWidget() is self.video:
            self.quiet()
        self.stage.setCurrentWidget(self.newspage)
        self.sync_stage()
        if time.time() - self.news_ts > 1800:  # media hora de caché, también si falló: insistir es lo que hace que YouTube limite
            self.load_news()

    def load_news(self):
        if self.news_busy:
            return
        self.news_busy, self.news_ts = True, time.time()
        self.news_btn.setEnabled(False)
        self.fill_news()
        self.run(S.yt_latest, self.got_news, self.st, bad=lambda m: self.got_news(({}, {c: m for c in S.YT_CHANNELS})))

    def got_news(self, res):
        good, bad = res
        self.news_busy = False
        self.news_btn.setEnabled(True)
        self.news.update(good)  # un canal que falla conserva lo que ya se sabía de él
        why = {}
        for cid, msg in bad.items():
            why.setdefault(msg, []).append(S.YT_CHANNELS[cid])
        self.news_note.setText("\n".join(f"{', '.join(names)}: {msg[:200]}" for msg, names in why.items()))
        self.news_note.setVisible(bool(bad))
        self.fill_news()

    def fill_news(self):
        keep = self.newslist.verticalScrollBar().value()
        self.newslist.clear()
        for e, cid in sorted(((e, cid) for cid, items in self.news.items() for e in items), key=lambda x: -x[0]["ts"]):
            img = self.thumb({"html": e["url"], "cover": e["cover"]})
            it = QListWidgetItem(self.icon(img, size=(320, 180)), f"{e['show']}\n{'  ·  '.join(x for x in (e['label'], self.ago(e['ts'])) if x)}")
            it.setData(Tiles.TILE, {"tag": e["label"], "line": " · ".join(x for x in (self.ago(e["ts"]), S.YT_CHANNELS.get(cid, "")) if x)})
            it.setData(Qt.ItemDataRole.UserRole, {**e, "cover": img})
            it.setToolTip(f"<p>{html.escape(e['title'])}<br>{html.escape(S.YT_CHANNELS.get(cid, ''))}</p>")
            self.newslist.addItem(it)
        if not self.newslist.count():
            self.placeholder(self.newslist, "Mirando qué hay de nuevo…" if self.news_busy else "No hay nada que enseñar ahora mismo.")
        self.newslist.doItemsLayout()
        self.newslist.verticalScrollBar().setValue(keep)

    @staticmethod
    def ago(ts):
        """«hoy», «ayer», «hace 3 semanas»… Por días: YouTube no siempre da la hora."""
        if not ts:
            return ""
        n = (date.today() - date.fromtimestamp(ts)).days
        if n < 2:
            return "ayer" if n == 1 else "hoy"
        n, one, many = next((n // d, one, many) for d, one, many in ((365, "año", "años"), (30, "mes", "meses"), (7, "semana", "semanas"), (1, "día", "días")) if n >= d)
        return f"hace\u00a0{n}\u00a0{one if n == 1 else many}"  # sin partirse entre dos líneas

    def news_open(self, it):
        if e := it.data(Qt.ItemDataRole.UserRole):
            self.want, self.want_next, self.go = None, False, True
            self.url.setText(e["url"])
            self.load()

    # --- Ficha de una serie ---
    def build_card(self):
        self.cardpage = Backdrop()
        self.cardpage.setObjectName("card")
        self.cardpage.resized.connect(self.fit_card)
        v = QVBoxLayout(self.cardpage)
        v.setContentsMargins(18, 14, 8, 8)
        v.addWidget(self._btn("‹  Volver", self.card_back, "Volver a donde estabas (Esc)"), 0, Qt.AlignmentFlag.AlignLeft)
        self.card_scroll = QScrollArea()
        self.card_scroll.setWidgetResizable(True)
        self.card_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.card_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        v.addWidget(self.card_scroll, 1)
        body = QWidget()
        body.setObjectName("cardbody")
        self.card_scroll.setWidget(body)
        self.card_scroll.viewport().setObjectName("cardplain")
        self.card_lay = bv = QVBoxLayout(body)
        bv.setContentsMargins(0, 6, 10, 10)
        bv.setSpacing(12)
        top = QHBoxLayout()
        top.setSpacing(24)
        self.card_img = QLabel()
        self.card_img.setObjectName("cardcover")
        self.card_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(self.card_img, 0, Qt.AlignmentFlag.AlignTop)
        right = QVBoxLayout()
        right.setSpacing(10)
        self.card_title, self.card_meta, self.card_genres, self.card_text, self.card_head = (QLabel() for _ in range(5))
        for lb, name in ((self.card_title, "cardtitle"), (self.card_meta, "cardmeta"), (self.card_genres, "cardgenres"), (self.card_text, "cardtext"), (self.card_head, "cardhead")):
            lb.setObjectName(name)
            lb.setTextFormat(Qt.TextFormat.PlainText)  # todo viene de la web
            lb.setWordWrap(True)
        self.card_text.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.card_more = self._btn("Leer más", self.card_unfold, name="section")
        self.card_more.setStyleSheet("padding:4px 0;background:transparent")
        for lb in (self.card_title, self.card_text):
            lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        buttons = QWidget()
        buttons.setObjectName("cardplain")
        bl = FlowLayout()
        buttons.setLayout(bl)
        bl.setContentsMargins(0, 0, 0, 0)
        self.card_play = self._btn("Ver episodio 1", self.card_watch, name="primary")
        self.card_bm = self._btn("Añadir a la lista", self.card_mark, "Guardar la serie en Marcadores", icon="bookmark")
        bl.addWidget(self.card_play)
        bl.addWidget(self.card_bm)
        for w in (self.card_title, self.card_meta, self.card_genres, buttons, self.card_text):
            right.addWidget(w)
        right.addWidget(self.card_more, 0, Qt.AlignmentFlag.AlignLeft)
        right.addStretch(1)
        top.addLayout(right, 1)
        bv.addLayout(top)
        bv.addWidget(self.card_head)
        bv.addStretch(1)
        return self.cardpage

    def dock_list(self, on):
        """La lista de episodios es una sola: en la ficha va debajo de los datos, en columnas; si no, en el panel."""
        if on == (self.list.parentWidget() is not self.eppanel):
            return
        self.list.setFlow(QListWidget.Flow.LeftToRight if on else QListWidget.Flow.TopToBottom)
        self.list.setWrapping(on)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff if on else Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust if on else QListWidget.ResizeMode.Fixed)
        if on:
            self.card_lay.insertWidget(2, self.list)
            self.fit_card()
        else:
            self.list.setGridSize(QSize())
            for k in range(self.list.count()):
                self.list.item(k).setSizeHint(QSize())
            self.list.setMinimumHeight(0)
            self.list.setMaximumHeight(16777215)
            self.eppanel.layout().addWidget(self.list, 1)
        self.list.show()

    def open_card(self, url, title, cover="", synopsis=""):
        """La ficha de una serie, sin reproducir nada. Se abre ya con lo que se sabe; episodios y datos llegan después."""
        self.want, self.want_next = None, False
        if S.is_yt(url) and "list=" not in url:  # un vídeo suelto no es una serie
            self.url.setText(url)
            return self.load()
        page, focus = self.stage.currentWidget(), self.focusWidget()
        if page is self.video:
            self.quiet()
        if page is not self.cardpage:
            self.card_from = {"page": page, "focus": focus, "eps": self.eps, "search": self.search, "source": self.source, "url": self.url.text(), "tab": self.tabs.stack.currentWidget(),
                              "scroll": [(w, w.verticalScrollBar().value()) for w in (self.list, self.cat, self.newslist, self.home)]}
        self.card = {"url": url, "title": title, "cover": cover, "synopsis": synopsis, "state": "loading"}
        self.eps = []  # los de la serie anterior no son de esta ficha
        self.fill_list()
        self.stage.setCurrentWidget(self.cardpage)
        if isinstance(focus, Tiles):  # se llegó con el teclado: se sigue con él
            self.card["keyed"] = True
            self.card_play.setFocus(Qt.FocusReason.TabFocusReason)
        else:
            self.setFocus()  # el buscador suelta el teclado: Esc vuelve
        self.card_scroll.verticalScrollBar().setValue(0)
        self.card_photo(cover)
        self.fill_card()
        self.url.setText(url)
        self.load(card=True)

    def card_loaded(self, eps):
        if not eps or eps[0].get("open"):  # no era una serie: se enseña lo que haya, como siempre
            self.leave_card()
            return self.loaded(eps)
        c = self.card
        self.loaded(eps, card=True)
        c.update({k: v for k, v in getattr(eps, "info", {}).items() if v}, state="")
        if not c["cover"] and eps[0].get("cover"):
            c["cover"] = eps[0]["cover"]
            self.card_photo(c["cover"])
        self.fill_card()
        if not (c.get("synopsis") and c.get("genres")):  # AnimeAV1 ya lo trae todo
            self.run(S.anilist_info, lambda info: self.card_extra(c, info), self.st, c["title"], bad=lambda m: None)

    def card_extra(self, c, info):
        if c is not self.card or not info:
            return
        yt = S.is_yt(c["url"])  # allí la portada es una captura y la descripción, publicidad del canal
        c.update({k: v for k, v in info.items() if v and (yt or not c.get(k))})
        if yt and info.get("cover"):
            self.card_photo(info["cover"])
        self.fill_card()

    def card_photo(self, url):
        """La portada de la ficha, a su tamaño real (las de las listas están recortadas). Si no llega, se queda la que hubiera."""
        ready = self.covers.get(url)
        if not url or ready and not ready.isNull():
            self.set_card_photo(ready.pixmap(QSize(320, 300)) if url else QPixmap())
        elif self.card.get("photo") is None:
            self.set_card_photo(QPixmap())
        if url:
            self.run(S.fetch_image, lambda data, c=self.card: c is self.card and not (pm := self.photo(data)).isNull() and self.set_card_photo(pm), self.st, url, bad=lambda m: None)

    def set_card_photo(self, pm):
        self.card["photo"] = None if pm.isNull() else pm
        self.cardpage.set_image(pm)
        self.fit_card()

    def fit_card(self):
        """Portada y columnas de episodios según el ancho; la lista mide lo que ocupa, así que solo se desplaza la ficha."""
        width, pm = self.cardpage.width(), self.card.get("photo")
        wide = pm is not None and pm.width() > pm.height()
        w = (320 if wide else 230) if width >= 860 else 240 if wide else 160
        h = w * 9 // 16 if wide else w * 17 // 12
        self.card_img.setFixedSize(w, h)
        if pm is None:
            self.card_img.setPixmap(QPixmap())
            self.card_img.setText("Sin portada")
        else:
            r = self.card_img.devicePixelRatioF()
            big = pm.scaled(int(w * r), int(h * r), Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            out = QPixmap(int(w * r), int(h * r))
            out.fill(Qt.GlobalColor.transparent)
            path = QPainterPath()
            path.addRoundedRect(QRectF(out.rect()), 12 * r, 12 * r)
            p = QPainter(out)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setClipPath(path)
            p.drawPixmap((out.width() - big.width()) // 2, (out.height() - big.height()) // 2, big)
            p.end()
            out.setDevicePixelRatio(r)
            self.card_img.setPixmap(out)
        room = QRect(0, 0, max(width - w - 24 - 48, 100), 10**6)
        self.card_text.ensurePolished()
        fm, text = self.card_text.fontMetrics(), self.card_text.text()
        need, limit = fm.boundingRect(room, Qt.TextFlag.TextWordWrap, text).height(), fm.lineSpacing() * (9 if width >= 860 else 5)
        cut = need > limit + fm.lineSpacing()  # un resumen largo se pliega: los episodios quedan a la vista
        self.card_text.setMaximumHeight(limit if cut and not self.card.get("open") else 16777215)
        self.card_more.setVisible(cut)
        self.card_more.setText("Leer menos" if self.card.get("open") else "Leer más")
        if self.list.parentWidget() is not self.eppanel:
            self.list.setVisible(bool(self.eps))
            room = width - 48
            cols, tall = max(room // 300, 1), 74 if self.list.iconSize().width() > 60 else 56
            cell = QSize(room // cols - 1, tall)
            self.list.setGridSize(cell)
            for k in range(self.list.count()):  # que cada uno llene su hueco
                self.list.item(k).setSizeHint(cell - QSize(8, 6))
            self.list.setFixedHeight((self.list.count() + cols - 1) // cols * tall + 6)

    def follow_ep(self, it, _=None):
        """En la ficha se desplaza la página, no la lista: que el episodio elegido con las flechas se vea."""
        if it and self.list.hasFocus() and self.stage.currentWidget() is self.cardpage:
            at = self.list.viewport().mapTo(self.card_scroll.widget(), self.list.visualItemRect(it).center())
            self.card_scroll.ensureVisible(at.x(), at.y(), 0, 60)

    def card_unfold(self):
        self.card["open"] = not self.card.get("open")
        self.fit_card()

    @staticmethod
    def ep_no(ep):
        """El número de un episodio según su título; None si no lo dice."""
        return S.ep_number(ep["title"]) if S.is_yt(ep.get("html")) else int(m[1]) if (m := re.search(r"(\d+)\D*$", ep["title"])) else None

    def fill_card(self):
        c, n = self.card, len(self.eps)
        self.card_title.setText(c["title"])
        meta = [c.get("year"), c.get("status"), f"★ {c['score']:.1f}".replace(".", ",") if c.get("score") else "", f"{n} episodio{'' if n == 1 else 's'}" if n else ""]
        self.card_meta.setText("   ·   ".join(x for x in meta if x))
        self.card_meta.setVisible(any(meta))
        self.card_genres.setText("  ·  ".join(c.get("genres") or []))
        self.card_genres.setVisible(bool(c.get("genres")))
        text = (c.get("synopsis") or "").strip()
        self.card_text.setText(text or ("" if c["state"] else "Esta serie no trae resumen."))
        entries = [self._entry(e) or {} for e in self.eps]
        seen, started = sum(bool(e.get("seen")) for e in entries), any(entries)
        self.card_head.setText({"loading": "Cargando los episodios…", "failed": "No se han podido cargar los episodios"}.get(c["state"]) or f"Episodios   ·   {seen} de {n} vistos" if n or c["state"] else "")
        self.card_play.setEnabled(c["state"] != "loading")
        if self.card_play.isEnabled() and self.card_bm.hasFocus() and self.card.pop('keyed', False):  # apagado mientras cargaba, el foco había pasado al siguiente
            self.card_play.setFocus(Qt.FocusReason.TabFocusReason)
        if c["state"] == "failed":
            self.card_play.setText("Reintentar")
        else:
            no = self.ep_no(self.eps[self.resume_at[0] if self.resume_at else 0]) if n else 1
            if self.resume_at and started:
                self.card_play.setText(f"▶  Continuar por el {no}" if no is not None else "▶  Continuar")
            else:
                self.card_play.setText(f"▶  Ver episodio {no}" if no is not None else "▶  Ver")
        self.card_play.setAccessibleName(self.card_play.text().strip("▶ "))
        hit = bm.find(self.bm, c["url"])
        self.card_bm.setText(f" En «{(hit[0] or ('Marcadores',))[-1]}»".replace("&", "&&") if hit else " Añadir a la lista")
        self.fit_card()

    def card_watch(self):
        if self.card["state"] == "failed":
            return self.open_card(self.card["url"], self.card["title"], self.card["cover"], self.card["synopsis"])
        if self.eps:
            i, ms = self.resume_at or (0, 0)  # todo visto: desde el principio
            self.go = True
            self.play(i, seek=ms)

    def card_mark(self):
        c, m = self.card, QMenu(self)
        for p in bm.paths(self.bm):
            m.addAction("/".join(p), lambda _=False, p=p: self.bm_add(p, c["title"], c["url"], c["cover"]))
        if bm.find(self.bm, c["url"]):
            m.addSeparator()
            m.addAction("Quitar de la lista", lambda _=False: (bm.remove(self.bm, c["url"]), self.bm_save()))
        m.exec(self.card_bm.mapToGlobal(QPoint(0, self.card_bm.height() + 4)))

    def leave_card(self):
        """Se pide otra cosa desde la ficha: fuera de ella, con el panel a la vista."""
        if self.stage.currentWidget() is self.cardpage:
            self.stage.setCurrentWidget(self.card_from["page"])

    def card_back(self):
        """Todo como estaba antes de abrir la ficha: página, búsqueda, lista y posición."""
        b = self.card_from
        self.loads += 1  # lo que aún estuviera cargando ya no interesa
        self.show_notice("")
        self.status.clearMessage()
        self.eps, self.search, self.source = b["eps"], b["search"], b["source"]
        self.url.setText(b["url"])
        self.sbox.setVisible(bool(self.search))
        self.leave_card()
        self.fill_list()
        self.tabs.setCurrentWidget(b["tab"])
        self.sync_side()
        if isinstance(b["focus"], Tiles):
            b["focus"].setFocus(Qt.FocusReason.TabFocusReason)

        def scroll():
            for w, y in b["scroll"]:
                w.doItemsLayout()
                w.verticalScrollBar().setValue(y)
        scroll()
        QTimer.singleShot(0, scroll)  # otra vez cuando el panel ya ha recuperado su ancho

    def show_yt_series(self):
        self.url.setText("yt:")
        self.load()
        self.url.clear()

    def fetch_list(self, fn, *args, card=False):
        """Carga o búsqueda: si mientras tanto se pide otra, la respuesta vieja (o su error) se descarta. `card`: es para la ficha, no para reproducir."""
        self.loads += 1
        n = self.loads
        self.show_notice("")
        if not card:
            self.leave_card()

        def failed(m):
            if n == self.loads:
                self.go = False  # lo siguiente que se abra no arranca solo por esto
                self.show_notice(m.removeprefix("ValueError: ").removeprefix("Blocked: "))
                if card:
                    self.card["state"] = "failed"
                    self.fill_card()
        self.run(fn, lambda eps: n == self.loads and (self.card_loaded if card else self.loaded)(eps), *args, bad=failed)

    def show_notice(self, text):
        self.notice.setText(text)
        self.notice.setVisible(bool(text) and not self.only_video())
        if text:
            self.status.clearMessage()  # ya no se está cargando

    def loaded(self, eps, card=False):
        self.eps = eps
        self.search = getattr(eps, "search", None)
        self.sbox.setVisible(bool(self.search))
        if self.search and self.source.startswith("https://"):  # recordar la web: luego basta escribir un nombre
            u = urlparse(self.source)
            self.st["search_site"] = f"{u.scheme}://{u.netloc}/"
        self.fill_list()
        self.tabs.setCurrentWidget(self.eppanel)
        if self.search or eps and eps[0].get("open"):  # los resultados solo están en el panel
            self.side_on = True
        self.sync_side()
        self.status.showMessage(f"{len(eps)} resultados" if eps and eps[0].get("open") else f"{len(eps)} episodios" if eps else "Usa el buscador de la derecha")
        if card or eps and eps[0].get("open"):  # ficha o resultados de búsqueda: elige el usuario
            return
        idx = next((n for n, e in enumerate(eps) if self.want and e.get("html") == self.want), None)
        if idx is not None and self.want_next and (self._entry(eps[idx]) or {}).get("seen") and idx + 1 < len(eps):
            idx += 1  # desde una portada: si ese episodio ya lo terminaste, el siguiente
        self.want, self.want_next = None, False
        if idx is None and eps and eps[0].get("html"):  # serie ya empezada: seguir donde ibas (el siguiente si ese ya lo viste)
            sh = self.hist.get(urlparse(eps[0]["html"]).hostname, {}).get(eps[0].get("show") or "(sin nombre)")
            idx = next((n for n, e in enumerate(eps) if sh and e.get("html") == sh["url"]), None)
            if idx is not None and sh["eps"].get(eps[idx]["html"], {}).get("seen") and idx + 1 < len(eps):
                idx += 1
        r = config.load_resume()
        if idx is not None:
            e = self._entry(eps[idx]) or {}
            old = r["ms"] if r.get("source") == self.source and r["index"] == idx else 0
            return self.play(idx, seek=0 if e.get("seen") else e.get("ms", old))
        if r.get("source") == self.source and 0 <= r.get("index", -1) < len(eps):
            self.play(r["index"], seek=r["ms"])
        elif eps:
            self.play(0)

    def saved_ms(self, ep):
        """El «Te quedaste en» de un episodio; 0 si ya lo terminaste."""
        e = self._entry(ep) or {}
        return 0 if e.get("seen") else e.get("ms", 0)

    def position(self):
        """El minuto del episodio abierto, también si aún no ha arrancado o se ha caído (VLC diría 0 o -1)."""
        if self.pending_seek or self.loading:
            return self.pending_seek
        if self.player.get_state() in (vlc.State.Playing, vlc.State.Paused):
            return max(self.player.get_time(), 0)
        return self.saved_ms(self.cur)

    def play(self, i, qidx=0, seek=None, failed={}):
        """Sin `seek`, sigue en el minuto guardado del episodio."""
        if not 0 <= i < len(self.eps):
            return
        if self.eps[i].get("open"):  # resultado de búsqueda -> cargar los episodios de esa serie
            e = self.eps[i]
            return self.open_card(e["open"], e["title"], e.get("cover") or "", e.get("synopsis") or "")
        prev, new = self.cur, self.eps[i]
        if prev is not None and prev is not new and self.cur_seen and self.st["del_episode"]:
            self.drop(prev)
        seek = self.saved_ms(new) if seek is None else seek
        self.i, self.token, self.cur, self.loading, self.pending_seek = i, self.token + 1, new, True, seek
        self.cur_seen = False
        if self.err_playing:
            self.err_playing = False
            self.err_btn.hide()
        self.stage.setCurrentWidget(self.video)
        if not self.go:  # si no, el buscador se queda las flechas y el espacio (con autoplay no: podrías estar escribiendo)
            self.video.setFocus()
        self.skip.hide()
        self.record(new)
        if self.st["dl_enabled"]:  # ventana de descarga: actual + siguientes (máx. 10), nunca la serie entera
            for e in self.eps[i:i + self.st["dl_ahead"]]:
                self.enqueue(e)
        self.list.setCurrentRow(i)
        self.status.showMessage("Preparando el vídeo… (puede tardar)")
        def next_server(msg, t=self.token):  # como ani-cli: si un servidor falla se prueban todos los demás antes de rendirse
            if t != self.token:
                return
            if not self.on_list():  # se buscó otra cosa mientras tanto: el índice ya apunta a otro episodio
                self.load_failed()
                return self.status.showMessage(msg, 10000)
            qs, k = new.get("qualities") or [], new.get("qsel", qidx)
            bad = {**failed, k: msg}
            nxt = next((n for n in range(len(qs)) if n not in bad), None)
            if nxt is not None and k < len(qs):
                self.status.showMessage(f"{qs[k][0]} falló, probando {qs[nxt][0]}…", 8000)
                self.play(i, nxt, seek, bad)
            elif len(bad) > 1:
                self.load_failed()
                self.offer_alternatives(new, qs)
                self.report("Ningún servidor funcionó", "\n".join(f"{qs[n][0]}: {m}" for n, m in bad.items()), new.get("html") or new.get("page") or "", playing=True)
            else:
                self.load_failed()
                self.offer_alternatives(new, qs)
                self.report("No se pudo reproducir", msg + ("\nPuedes verlo eligiendo Mega o HLS en «Calidad»." if self.alts else ""), new.get("html") or new.get("page") or "", playing=True)
        self.run(S.resolve, lambda url, t=self.token: self.start(t, i, qidx, seek, url), self.st, new, qidx, self.st["pref_yt" if S.is_yt(new.get("html")) else "pref_q"] if qidx == 0 and not failed else None, bad=next_server)

    def load_failed(self):
        """VLC suelta el episodio anterior: si siguiera, su minuto y su final se apuntarían al que ha fallado (y se saltaría al siguiente)."""
        self.loading = False
        self.player.stop()
        self.player.set_media(None)

    def resume_series(self):
        if self.resume_at:
            self.go = True
            self.play(self.resume_at[0], seek=self.resume_at[1])

    def list_click(self, r):
        if not (self.loading and r == self.i and self.on_list()):  # doble clic: el segundo no vuelve a resolver
            self.go = self.go or self.stage.currentWidget() is self.cardpage
            self.play(r)

    def goto_ep(self):
        """Saltar a un episodio por su número (series largas), como el selector de ani-cli."""
        n, ok = QInputDialog.getInt(self, "Ir al episodio", "Número de episodio:", max(self.i, 0) + 1, 1, max(len(self.eps), 1))
        if ok and self.eps:
            hit = next((k for k, e in enumerate(self.eps) if re.search(rf"(?<!\d){n}\D*$", e["title"])), n - 1)
            self.play(min(hit, len(self.eps) - 1))

    def start(self, token, i, qidx, seek, url):
        if token != self.token:
            return
        self.loading, ep = False, self.cur
        self.clear_error(ep)
        qidx = ep.get("qsel", qidx) if ep["qualities"] else 0  # la opción que realmente resolvió prepare (preferencia o elegida)
        qs = ep["qualities"] or [("Local", url)]
        e = lib.get(ep)
        local = bool(e) and url == e["path"]
        self.fill_quality(ep, qs, -1 if local else min(qidx, len(qs) - 1), local)
        if local and ep["qualities"] is None and ep.get("html"):  # descargado: los demás reproductores se buscan aparte
            self.run(S.engines, lambda res, t=token: self.got_players(t, res[0]), self.st, dict(ep), bad=lambda m: None)
        media = self.inst.media_new(self.gw.register(url, ep.get("referer"))) if url.startswith("https://") else self.inst.media_new_path(url)
        if seek > 0:  # saltar después de arrancar no vale: si se pausa enseguida, VLC pierde el salto y vuelve al principio
            media.add_option(f":start-time={seek / 1000}")
        yt = S.is_yt(ep.get("html")) and not local
        if yt:
            if ep.get("audio"):
                media.add_option(f":input-slave={self.gw.register(ep['audio'])}")
            for _, sub in ep["subs"]:
                media.slaves_add(vlc.MediaSlaveType.subtitle, 4, self.gw.register(sub, sub=True).encode())
        self.player.set_media(media)
        self.player.set_rate((0.75, 1, 1.25, 1.5, 2)[self.speed.currentIndex()])
        if not local and not yt:  # la resolución de tu archivo no es la de ningún reproductor
            self.run(S.probe_res, lambda res, t=token, n=min(qidx, len(qs) - 1): self.show_res(t, n, res), media.get_mrl() if url.startswith("https://") else url)
        go, self.go = self.go and self.stage.currentWidget() is self.video, False
        self.hold = not go  # se abre el vídeo ya (barra y calidad usables) y se deja en pausa en el primer fotograma
        self.player.audio_set_mute(self.hold)
        self.player.play()
        self.pending_seek = seek
        self.setWindowTitle(f"AnimeR — {ep['title']}")
        self.update_now()
        self.status.showMessage("Reproduciendo" if go else "Cargado, listo para reproducir", 4000)

    def apply_voices(self):
        """Ecualizador para entender mejor los diálogos. Se puede poner y quitar sobre la marcha."""
        eq = None
        if self.st["clear_voices"]:
            eq = vlc.libvlc_audio_equalizer_new()
            vlc.libvlc_audio_equalizer_set_preamp(eq, 8.0)
            for i in range(vlc.libvlc_audio_equalizer_get_band_count()):
                f = vlc.libvlc_audio_equalizer_get_band_frequency(i)
                vlc.libvlc_audio_equalizer_set_amp_at_index(eq, -8.0 if f < 200 else 5.0 if 900 <= f <= 4000 else 0.0, i)
        self.player.set_equalizer(eq)
        if eq:
            vlc.libvlc_audio_equalizer_release(eq)  # VLC se queda con una copia

    def vlc_args(self):
        # Búfer solo en RAM (VLC no escribe caché de red a disco); sin red de metadatos ni biblioteca.
        args = ["--no-video-title-show", "--no-snapshot-preview", "--no-metadata-network-access",
                "--no-media-library", "--network-caching=5000", "--no-lua", "--no-sub-autodetect-file"]
        return args

    def got_players(self, token, filled):
        if token == self.token:
            self.cur.update({k: filled[k] for k in ("qualities", "subs", "mega", "hls", "dl") if k in filled})
            self.fill_quality(self.cur, filled["qualities"] or [], -1, True)
            self.update_now()

    def fill_quality(self, ep, qs, current, local=False):
        """Los servidores del episodio, tu descarga si la hay y, al final, las reservas (no se pueden ver en directo)."""
        if local:
            qs = [q for q in qs if q[0] != "Local"]
        self.quality.clear()
        self.quality.addItems([f"{q} · {ep.get('res', {})[n]}" if n in ep.get("res", {}) else q for n, (q, _) in enumerate(qs)])
        self.qbase = [q for q, _ in qs]
        self.mine = bool(lib.get(ep))
        if self.mine:
            self.quality.addItem("En tu PC (descargado)")
        self.alts = S.alternatives(self.st, ep)
        for alt in self.alts:
            self.quality.addItem(f"⬇ {S.engine_name(alt)} (descargar y {'sustituir' if self.mine else 'ver'})")
        self.quality.setCurrentIndex(len(self.qbase) if local else current)

    def offer_alternatives(self, ep, qs):
        self.status.clearMessage()
        self.fill_quality(ep, qs, -1)
        self.setWindowTitle(f"AnimeR — {ep['title']}")
        self.update_now()
        if self.alts:
            self.status.showMessage("Elige Mega o HLS en «Calidad» para descargarlo y verlo", 30000)

    def download_via(self, alt):
        ep, k = self.cur, lib.key(self.cur)
        if self.dl_busy and lib.key(self.dl_cur) == k:
            return self.status.showMessage("Este episodio ya se está descargando", 5000)
        self.dlq = [e for e in self.dlq if lib.key(e) != k]  # la elección a mano sustituye a lo que hubiera en cola
        self.play_when_ready = k
        ep.pop("online", None)  # al terminar se pone lo recién bajado
        self.enqueue({**ep, "via": list(alt)})
        self.status.showMessage(f"Descargando por {alt[0]}: se pondrá solo al terminar", 8000)

    def pick_quality(self, q):
        """Cambia de idioma/servidor y lo recuerda para los siguientes episodios."""
        if not self.on_list():
            return self.status.showMessage("Abre de nuevo la serie para cambiar la calidad", 4000)
        if self.mine and q == len(self.qbase):
            self.cur.pop("online", None)
            self.go = True
            return self.play(self.i, 0, self.position())
        if q >= len(self.qbase):
            return self.download_via(self.alts[q - len(self.qbase) - self.mine])
        self.cur["online"] = True
        if self.qbase[q] != "Local":
            self.st["pref_yt" if S.is_yt(self.cur.get("html")) else "pref_q"] = self.qbase[q]
            config.save_settings(self.st)
        self.go = True
        self.play(self.i, q, self.position())

    def update_now(self):
        ep = self.cur or {}
        text = "  ·  ".join(x for x in (ep.get("show"), ep.get("title"), self.quality.currentText(), ep.get("lang")) if x)
        self.now.setText(text)
        self.now.setToolTip(f"<p>{html.escape(text)}</p>" if text else "")

    def show_res(self, token, n, res):
        """Muestra la resolución real en el selector de calidad (la web solo da 'Subtitulado/Latino · servidor')."""
        if token == self.token and res and n < len(self.qbase):
            self.cur.setdefault("res", {})[n] = res
            self.quality.setItemText(n, f"{self.qbase[n]} · {res}")
            self.update_now()

    # --- Saltar intro ---
    def skip_tick(self):
        op, show = self.skippable(), False
        if (op and not self.mini and not self.loading and self.stage.currentWidget() is self.video and self.isActiveWindow() and not self.isMinimized()
                and self.player.get_state() in (vlc.State.Playing, vlc.State.Paused)):
            t = self.player.get_time() / 1000
            show = op[0] - 2 <= t < min(op[0] + 10, op[1] - 1)
        nxt = not show and not self.mini and self.near_end()
        if not (show or nxt):
            return self.skip.hide()
        recap = op is not None and op == (self.cur or {}).get("recap")
        self.skip.setText(("Siguiente temporada  »" if self.i + 1 >= len(self.eps) else "Siguiente episodio  »") if nxt else "Saltar resumen  »" if recap else "Saltar intro  »")
        self.skip.setAccessibleName(self.skip.text().rstrip(" »"))
        sz = self.skip.sizeHint()
        bottom = 90 if self.fs else 24  # en pantalla completa, por encima de la barra de tiempo
        self.skip.resize(sz)
        self.skip.move(self.video.mapToGlobal(QPoint(self.video.width() - sz.width() - 28, self.video.height() - sz.height() - bottom)))
        self.skip.show()

    def skippable(self):
        """El tramo que se puede saltar ahora: el resumen si estamos en él; si no, el opening."""
        ep = self.cur or {}
        r = ep.get("recap")
        if r and r[0] - 2 <= self.player.get_time() / 1000 < r[1] - 1:
            return r
        return ep.get("op")

    def near_end(self):
        """Créditos finales (o los últimos 75 s si no se sabe dónde empiezan) de un episodio que tiene siguiente."""
        if (self.loading or not self.isActiveWindow() or self.isMinimized() or self.stage.currentWidget() is not self.video
                or not self.on_list()):
            return False
        sequel = (self.cur or {}).get("sequel")
        if self.i + 1 >= len(self.eps) and not sequel:
            return False
        state = self.player.get_state()
        if sequel and state == vlc.State.Ended:  # sin reproducción automática el botón se queda al acabar
            return True
        if state not in (vlc.State.Playing, vlc.State.Paused):
            return False
        n = self.player.get_length()
        ed = (self.cur or {}).get("ed")
        start = ed[0] * 1000 if ed and ed[0] * 1000 > n / 2 else n - 75_000
        return n > 300_000 and start <= self.player.get_time() < n

    def find_sequel(self):
        """En el último episodio de la lista, mira una vez si hay siguiente temporada."""
        ep = self.cur
        if ep is None or "sequel" in ep or self.loading or not ep.get("series_url") or S.is_yt(ep["series_url"]) or not self.on_list() or self.i + 1 != len(self.eps):
            return
        ep["sequel"] = None

        def found(res, ep=ep):
            ep["sequel"] = res
            if res and ep is self.cur:
                self.status.showMessage(f"Hay continuación: {res[0]}", 10000)
        self.run(S.next_season, found, self.st, ep.get("show") or "", ep["series_url"], bad=lambda m: None)

    def skip_click(self):
        if self.near_end():
            self.set_seen(self.cur, True)
            self.cur_seen = self.go = True
            return self.step(1)
        self.skip_intro()

    def skip_intro(self):
        op = self.skippable()
        if op and op[0] - 5 <= self.player.get_time() / 1000 < op[1]:  # solo cerca del opening: antes puede haber historia
            self.player.set_time(int(op[1] * 1000))
        else:
            self.seek(85000)
        self.skip.hide()

    def find_op(self):
        """Pide una vez por episodio (y otra si cambia la duración: otro servidor = otro corte) cuándo es el opening."""
        ep, n = self.cur, self.player.get_length() / 1000
        if ep is None or self.loading or n <= 0 or abs(ep.get("op_len", -99) - n) < 2:
            return
        ep.update(op_len=n, op=None, ed=None, recap=None)
        self.run(S.op_times, lambda found, ep=ep: ep.update(found or {}), self.st, lib.key(ep), n, bad=lambda m: None)

    # --- Continuar viendo ---
    @staticmethod
    def series_of(sh):
        return re.sub(r"(/media/[\w-]+)/\d+/?$", r"\1", sh.get("series") or sh["url"])

    def groups(self):
        """El historial agrupado por anime (misma ficha, o mismo ID de AniList aunque cambie la web o el idioma). Lo más reciente primero, en cada grupo y entre grupos."""
        rows = [(host, show, sh) for host, shows in self.hist.items() for show, sh in shows.items()]
        rows.sort(key=lambda r: r[2].get("ts", 0))
        rows.reverse()
        aid = {self.series_of(sh): sh["aid"] for _, _, sh in rows if sh.get("aid")}
        out = {}
        for r in rows:
            url = self.series_of(r[2])
            out.setdefault(url if self.loose_name(r[1], r[2]) else aid.get(url, url), []).append(r)  # dos episodios sueltos son la misma serie, no el mismo vídeo
        for g in out.values():  # a igual fecha, el nombre limpio antes que «X Episodio 1 Sub Español»
            g.sort(key=lambda r: (-r[2].get("ts", 0), len(r[1])))
        return list(out.values())

    def home_groups(self):
        """groups(), pero los episodios sueltos de YouTube de una misma serie comparten tarjeta. En Recientes sigue cada uno con su minuto."""
        out = {}
        for n, g in enumerate(self.groups()):
            out.setdefault(self.loose_name(g[0][1], g[0][2]) or n, []).extend(g)
        return list(out.values())

    def loose_name(self, show, sh):
        """La serie de un episodio suelto de YouTube (el historial lo guarda con el título del vídeo), o ""."""
        name, label = S._yt_name(show) if S.is_yt(sh["url"]) and "list=" not in self.series_of(sh) else ("", "")
        return name if label.startswith("Episodio") else ""

    def fill_home(self):
        at, y = self.home.currentItem(), self.home.verticalScrollBar().value()
        at = at and at.data(Qt.ItemDataRole.UserRole)
        self.home.clear()
        ents = lib.entries()
        groups = self.home_groups()
        for g in groups:
            for _, show, sh in g:
                name = re.sub(r"\s+Episodio\s+\d+.*$", "", show)
                if "aid" not in sh and name not in self.aid_asked:
                    self.aid_asked.add(name)
                    self.run(S.anilist_id, lambda i, sh=sh: self.got_aid(sh, i), self.st, name, bad=lambda m: None)
        ids = {sh["aid"] for g in groups[:12] for _, _, sh in g if sh.get("aid")} - self.airing_asked
        if ids:  # una sola petición para todas, una vez por sesión
            self.airing_asked |= ids
            self.run(S.aired, self.got_airing, self.st, sorted(ids), bad=lambda m: None)
        for g in groups[:12]:
            host, show, sh = g[0]
            url = self.series_of(sh)
            cover, show_name = sh.get("cover") or "", re.sub(r"\s+Episodio\s+\d+.*$", "", show)  # nombres guardados por versiones anteriores
            n = self.ep_label(sh)
            new = self.new_episodes(g)
            show_name = self.loose_name(show, sh) or show_name
            e = sh["eps"].get(sh["url"], {})
            it = QListWidgetItem(self.icon(cover), show_name + (f"\n{n}" if n else ""))
            it.setData(Tiles.TILE, {"frac": 1 if e.get("seen") else min(e.get("ms", 0) / e["len"], 1) if e.get("len") else 0,
                                    "badge": f"+{new} nuevo{'s' if new > 1 else ''}" if new else "", "local": bool(self.downloaded(sh, ents))})
            it.setData(Qt.ItemDataRole.UserRole, (host, show))
            extra = f"<br>{new} sin ver ya emitido{'s' if new > 1 else ''}" if new else ""
            it.setToolTip(f"<p>{html.escape(show_name)}{extra}</p>")  # los tooltips interpretan HTML
            self.home.addItem(it)
            if not cover and url not in self.cover_asked:  # historial de versiones anteriores, sin portada
                self.cover_asked.add(url)
                self.run(S.series_info, lambda info, sh=sh: self.got_cover(sh, info["cover"]), self.st, url, bad=lambda m: None)
        known = {show for g in groups for _, _, sh in g for show in self.downloaded(sh, ents).values()}
        only = sorted({e["show"] for e in ents.values()} - known)
        for show in only:
            it = QListWidgetItem(f"{show}\nEn tu PC")
            it.setData(Qt.ItemDataRole.UserRole, ("", show))
            it.setData(Tiles.TILE, {"local": True})
            self.home.addItem(it)
        for k in range(self.home.count()):  # se rellena con cada portada que llega: que no pierda el sitio
            if at and self.home.item(k).data(Qt.ItemDataRole.UserRole) == at:
                self.home.setCurrentRow(k)
        self.home.doItemsLayout()
        self.home.verticalScrollBar().setValue(y)
        self.empty.setVisible(not groups and not only)

    @staticmethod
    def ep_label(sh):
        """«Episodio N» de lo último visto. En YouTube el número está en el título: la dirección es un código que puede acabar en cifras."""
        yt = S.is_yt(sh["url"])
        n = S.ep_number(sh["eps"].get(sh["url"], {}).get("title", "")) if yt else (m := re.search(r"(\d+)/?$", sh["url"])) and m[1]
        return f"Episodio {n}" if n else ""

    # --- Catálogo ---
    GENRES = (("Todos los géneros", ""), ("Acción", "accion"), ("Aventura", "aventura"), ("Comedia", "comedia"), ("Drama", "drama"), ("Fantasía", "fantasia"),
              ("Romance", "romance"), ("Ciencia ficción", "ciencia-ficcion"), ("Deportes", "deportes"), ("Escolares", "escolares"), ("Isekai", "isekai"),
              ("Mecha", "mecha"), ("Misterio", "misterio"), ("Música", "musica"), ("Psicológico", "psicologico"), ("Recuentos de la vida", "recuentos-de-la-vida"),
              ("Seinen", "seinen"), ("Shoujo", "shoujo"), ("Shounen", "shounen"), ("Sobrenatural", "sobrenatural"), ("Suspenso", "suspenso"), ("Terror", "terror"))
    ORDERS = (("Más populares", "popular"), ("Mejor puntuados", "score"), ("Recién añadidos", "latest_added"), ("Por nombre", "title"))

    def build_catalog(self):
        self.catpage = QWidget()
        self.cat_page, self.cat_pages, self.cat_req = 0, 1, 0
        v = QVBoxLayout(self.catpage)
        v.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.cat_search = QLineEdit()
        self.cat_search.setPlaceholderText("Buscar en el catálogo…")
        self.cat_search.setAccessibleName("Buscar en el catálogo")
        self.cat_search.returnPressed.connect(self.reload_catalog)
        row.addWidget(self.cat_search, 2)
        self.cat_genre, self.cat_order = QComboBox(), QComboBox()
        for box, options, name in ((self.cat_genre, self.GENRES, "Género"), (self.cat_order, self.ORDERS, "Orden")):
            for text, value in options:
                box.addItem(text, value)
            box.setAccessibleName(name)
            box.activated.connect(lambda _: self.reload_catalog())
            box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)  # en estrecho encogen ellos y no el buscador
            box.setMinimumContentsLength(6)
            box.view().setMinimumWidth(190)
            box.setMaximumWidth(190)
            row.addWidget(box, 1)
        v.addLayout(row)
        self.cat = Tiles(300 / 212, 170, line=False)
        self.cat.setAccessibleName("Catálogo")
        self.cat.itemClicked.connect(self.cat_open)
        self.cat.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.cat.customContextMenuRequested.connect(self.cat_menu)
        v.addWidget(self.cat, 1)
        self.cat.verticalScrollBar().valueChanged.connect(self.cat_scrolled)
        self.cat_more = self._btn("Cargar más", self.more_catalog)
        self.cat_more.hide()
        v.addWidget(self.cat_more)
        return self.catpage

    def cat_scrolled(self, value):
        bar = self.cat.verticalScrollBar()
        if bar.maximum() and value >= bar.maximum() - 200 and self.cat_more.isEnabled() and not self.cat_more.isHidden() and self.cat_more.text() == "Cargar más":
            self.more_catalog()

    def show_catalog(self):
        self.drop_results()
        if self.stage.currentWidget() is self.video:
            self.go = self.hold = False
            self.player.set_pause(1)
        self.stage.setCurrentWidget(self.catpage)
        self.sync_stage()
        if not self.cat_page:
            self.reload_catalog()

    def sync_ytdl(self):
        """«Descargar vídeos» solo está en el menú si se ha descargado (desde Ajustes)."""
        self.sec_dl.setVisible(descargas_yt.engine().is_file())

    def show_ytdl(self):
        if self.stage.currentWidget() is self.video:
            self.go = self.hold = False
            self.player.set_pause(1)
        self.stage.setCurrentWidget(self.ytdl)
        self.sync_stage()

    def reload_catalog(self):
        self.cat_page, self.cat_pages = 0, 1
        self.cat.clear()
        self.more_catalog()

    def more_catalog(self):
        self.cat_req += 1  # si cambias de filtro, la respuesta vieja se descarta
        n, page = self.cat_req, self.cat_page + 1
        self.cat_more.setEnabled(False)
        self.status.showMessage("Cargando el catálogo…")
        self.run(S.catalog, lambda res: self.got_catalog(n, page, res), self.st, page, self.cat_search.text().strip(),
                 self.cat_genre.currentData(), self.cat_order.currentData(), bad=lambda m: self.catalog_failed(n))

    def catalog_failed(self, n):
        if n == self.cat_req:
            self.status.showMessage("No se pudo cargar el catálogo: revisa la conexión", 8000)
            self.cat_more.setText("Reintentar")
            self.cat_more.setEnabled(True)
            self.cat_more.show()

    def got_catalog(self, n, page, res):
        if n != self.cat_req:
            return
        items, self.cat_pages = res
        self.cat_page = page
        for e in items:
            it = QListWidgetItem(self.icon(e["cover"]), e["title"])
            it.setData(Qt.ItemDataRole.UserRole, e)
            it.setData(Tiles.TILE, {})
            synopsis = e["synopsis"].strip()
            it.setToolTip(f"<p><b>{html.escape(e['title'])}</b></p><p>{html.escape(synopsis[:400])}{'…' if len(synopsis) > 400 else ''}</p>")
            self.cat.addItem(it)
        if not self.cat.count():
            self.placeholder(self.cat, "No hay ningún anime con esa búsqueda.")
        self.cat_more.setText("Cargar más")
        self.cat_more.setEnabled(True)
        self.cat_more.setVisible(page < self.cat_pages)
        self.status.clearMessage()

    def cat_open(self, it):
        if e := it.data(Qt.ItemDataRole.UserRole):
            self.open_card(e["url"], e["title"], e["cover"], e["synopsis"])

    def cat_menu(self, pos):
        it = self.cat.itemAt(pos)
        if it and (e := it.data(Qt.ItemDataRole.UserRole)):
            m = QMenu(self)
            m.addAction("Ver episodios", lambda _=False: self.cat_open(it))
            self.bm_submenu(m, e["title"], e["url"], e["cover"])
            m.exec(self.cat.viewport().mapToGlobal(pos))

    # --- Horario y avisos ---
    @staticmethod
    def slug(url):
        m = re.search(r"animeav1\.com/media/([\w-]+)", url)
        return m[1] if m else ""

    def watched(self):
        """{slug: número del último episodio que has abierto} de las series del historial."""
        out = {}
        for shows in self.hist.values():
            for sh in shows.values():
                slug = self.slug(self.series_of(sh))
                nums = [int(n[1]) for url in sh["eps"] if (n := re.search(r"/(\d+)/?$", url))]
                if slug and nums:
                    out[slug] = max(nums + [out.get(slug, 0)])
        return out

    def check_sched(self):
        self.run(S.schedule, self.got_sched, self.st, bad=lambda m: None)  # sin conexión: se reintenta en media hora

    def got_sched(self, entries):
        self.sched = {e["slug"]: e for e in entries}
        news = []
        for slug, last in self.watched().items():
            e = self.sched.get(slug)
            if not e or time.time() - e["ts"] > 14 * 86400:
                continue
            # subido después de la última vez que se miró y que aún no has abierto
            if e["ts"] > self.st["sched_ts"] and e["n"] > last:
                news.append(f"{e['title']}: episodio {e['n']}")
        self.st["sched_ts"] = float(max([self.st["sched_ts"], *(e["ts"] for e in entries)]))
        config.save_settings(self.st)
        self.fill_sched()
        self.fill_home()
        if news:
            self.notify("\n".join(news[:4]) + (f"\ny {len(news) - 4} más" if len(news) > 4 else ""))

    def notify(self, text):
        self.status.showMessage("Episodio nuevo — " + text.replace("\n", " · "), 30000)
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        if self.tray is None:
            self.tray = QSystemTrayIcon(self.windowIcon(), self)
            self.tray.setToolTip("AnimeR")
            self.tray.activated.connect(self.show_sched)
            self.tray.messageClicked.connect(self.show_sched)
        self.tray.show()
        self.tray.showMessage("AnimeR: episodio nuevo", text, self.windowIcon(), 15000)

    def show_sched(self, *_):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.leave_card()
        self.side_on = True
        self.tabs.setCurrentWidget(self.schedtree)
        self.sync_side()

    def fill_sched(self):
        self.schedtree.clear()
        recent = sorted((e for e in self.sched.values() if time.time() - e["ts"] < 14 * 86400),
                        key=lambda e: time.localtime(e["ts"])[3:5])
        if not recent:
            return self.placeholder(self.schedtree, "Cargando el horario…\nSi no aparece, revisa la conexión.")
        mine, es, today = self.watched(), QLocale("es_ES"), time.localtime().tm_wday
        for k in range(7):
            day = (today + k) % 7
            rows = sorted((e for e in recent if time.localtime(e["ts"]).tm_wday == day), key=lambda e: e["slug"] not in mine)
            if not rows:
                continue
            top = QTreeWidgetItem(self.schedtree, [("Hoy, " if k == 0 else "") + es.dayName(day + 1)])
            for e in rows:
                when = es.toString(QDateTime.fromSecsSinceEpoch(int(e["ts"])), "d MMM, HH:mm")
                it = QTreeWidgetItem(top, [("★ " if e["slug"] in mine else "") + f"{e['title']}\n{time.strftime('%H:%M', time.localtime(e['ts']))}  ·  Episodio {e['n']}"])
                if e.get("cover"):
                    it.setData(0, Qt.ItemDataRole.UserRole + 1, e["cover"])
                    it.setIcon(0, self.icon(e["cover"], True))
                it.setToolTip(0, f"<p>{html.escape(e['title'])}<br>Episodio {e['n']}, subido el {when}<br>El siguiente suele salir una semana después.</p>")
                it.setData(0, Qt.ItemDataRole.UserRole, e["slug"])
                if e["slug"] in mine:
                    f = it.font(0)
                    f.setBold(True)
                    it.setFont(0, f)
            top.setExpanded(True)

    def sched_open(self, it):
        slug = it.data(0, Qt.ItemDataRole.UserRole)
        if slug:
            e = self.sched[slug]
            self.open_card(f"https://animeav1.com/media/{slug}", e["title"], e.get("cover") or "")

    def new_episodes(self, group):
        """Cuántos episodios emitidos quedan por delante del último visto, en series que aún están en emisión."""
        # lo ya subido a AnimeAV1 manda; para otras webs, lo emitido según AniList
        aired = next((self.sched[s]["n"] for _, _, sh in group if (s := self.slug(self.series_of(sh))) in self.sched),
                     next((self.airing[sh["aid"]] for _, _, sh in group if sh.get("aid") in self.airing), 0))
        seen = [int(n[1]) for _, _, sh in group for url, e in sh["eps"].items() if e.get("seen") and not S.is_yt(url) and (n := re.search(r"(\d+)/?$", url))]
        return max(aired - max(seen), 0) if aired and seen else 0

    def got_airing(self, aired):
        if aired:
            self.airing.update(aired)
            self.fill_home()

    def got_aid(self, sh, aid):
        for shows in self.hist.values():  # el mismo nombre en otra web se pregunta una sola vez
            for show, other in shows.items():
                if other is sh or re.sub(r"\s+Episodio\s+\d+.*$", "", show) in [re.sub(r"\s+Episodio\s+\d+.*$", "", s) for x in self.hist.values() for s, o in x.items() if o is sh]:
                    other["aid"] = aid
        config.save_history(self.hist)
        self.cover_timer.start()

    def got_cover(self, sh, cover):
        if cover:
            sh["cover"] = cover
            config.save_history(self.hist)
            self.fill_home()
            self.fill_tree()

    def downloaded(self, sh, ents=None):
        """{clave: serie de la biblioteca} de lo descargado de esta serie del historial."""
        series = self.series_of(sh)
        return {k: e["show"] for k, e in (lib.entries() if ents is None else ents).items() if k.startswith("https://") and self.series_of({"url": k}) == series}

    def home_open(self, it):
        d = it.data(Qt.ItemDataRole.UserRole)
        if d and d[0] == "":  # serie solo descargada, sin historial
            return self.open_local(d[1])
        sh = self.hist.get(d[0], {}).get(d[1]) if d else None
        if sh:
            self.want, self.want_next = sh["url"], True
            self.url.setText(self.series_of(sh))
            self.load()

    def home_menu(self, pos):
        it = self.home.itemAt(pos)
        d = it and it.data(Qt.ItemDataRole.UserRole)
        sh = self.hist.get(d[0], {}).get(d[1]) if d else None
        if not sh:
            return
        m = QMenu(self)
        m.addAction("Seguir viendo", lambda _=False: self.home_open(it))
        if have := self.downloaded(sh):
            m.addAction(f"Ver descargados ({len(have)})", lambda _=False: self.open_local(next(iter(have.values()))))
        if sh.get("series"):
            self.bm_submenu(m, re.sub(r"\s+Episodio\s+\d+.*$", "", d[1]), sh["series"], sh.get("cover", ""))
        m.addAction("Quitar de la portada (borra su historial)", lambda _=False: self.forget_show(d))
        m.exec(self.home.viewport().mapToGlobal(pos))

    def forget_show(self, key):
        """Borra la serie del historial, con sus repetidos de otras webs (si no, reaparecería con el otro nombre)."""
        for host, show, _ in next((g for g in self.home_groups() if any(r[:2] == key for r in g)), []):
            self.hist.get(host, {}).pop(show, None)
        for host in [h for h, shows in self.hist.items() if not shows]:
            del self.hist[host]
        self.save_hist()

    # --- Búsqueda y registro (sitio > serie > episodio) ---
    def do_search(self):
        if self.search and self.sbox.text().strip():
            self.status.showMessage("Buscando…")
            self.fetch_list(S.search, self.st, *self.search, self.sbox.text().strip())

    def _entry(self, ep):
        if not ep.get("html"):
            return None
        host, show = urlparse(ep["html"]).hostname, ep.get("show") or "(sin nombre)"
        return self.hist.get(host, {}).get(show, {}).get("eps", {}).get(ep["html"])

    def record(self, ep):
        if not ep.get("html") or self.st["ephemeral"]:
            return
        host, show = urlparse(ep["html"]).hostname, ep.get("show") or "(sin nombre)"
        sh = self.hist.setdefault(host, {}).pop(show, None) or {"eps": {}}
        self.hist[host][show] = sh  # al final = más reciente
        sh["url"] = ep["html"]
        sh["ts"] = time.time()
        if ep.get("series_url"):
            sh["series"], sh["cover"] = ep["series_url"], ep.get("cover") or sh.get("cover", "")
        sh["eps"].setdefault(ep["html"], {"title": ep["title"], "seen": False})
        self.save_hist()

    def set_seen(self, ep, v):
        self.record(ep)
        if self._entry(ep):
            self._entry(ep)["seen"] = v
            self.save_hist()

    def seen_until(self, r):
        """Marca como vistos el episodio r y los anteriores (serie empezada en otro sitio)."""
        last = self.eps[r]
        self.record(last)
        eps = self.hist[urlparse(last["html"]).hostname][last.get("show") or "(sin nombre)"]["eps"]
        for e in self.eps[:r + 1]:
            eps.setdefault(e["html"], {"title": e["title"]})["seen"] = True
        self.save_hist()

    def save_hist(self):
        config.save_history(self.hist)
        self.fill_list()
        if self.stage.currentWidget() is self.cardpage:
            self.fill_card()
        self.fill_tree()
        self.fill_home()
        self.fill_sched()

    def fill_list(self):
        row = self.i if self.on_list() else -1
        last, self.listed = getattr(self, "listed", (None, -1)), (self.eps, row)
        keep = self.list.verticalScrollBar().value() if last[0] is self.eps and last[1] == row else None  # misma lista: no se mueve de donde la dejaste
        self.list.clear()
        seen = 0
        for n, e in enumerate(self.eps):
            entry, dl = self._entry(e) or {}, lib.get(e)
            done = entry.get("seen")
            seen += bool(done)
            frac = 1 if done else min(entry.get("ms", 0) / entry["len"], 1) if entry.get("len") else 0
            ms = entry.get("ms", 0) // 1000
            status = ["✓ Visto" if done else f"Te quedaste en {ms // 60}:{ms % 60:02d}" if frac and ms else "", "En tu PC" if dl else ""]
            status = "  ·  ".join(x for x in status if x)
            it = QListWidgetItem(e["title"] + (f"\n{status}" if status else ""))
            it.setToolTip(f"<p>{html.escape(e['title'])}</p>")
            if done:
                it.setForeground(QColor(SEEN))
            img, size = (e.get("cover"), (212, 300)) if e.get("open") else (self.thumb(e), (320, 180))
            if img:
                mark = (frac, bool(dl))
                it.setData(Qt.ItemDataRole.UserRole, img)
                it.setData(Qt.ItemDataRole.UserRole + 1, mark)
                it.setIcon(self.mark(self.icon(img if img in self.covers else "", True, size), *mark))
            self.list.addItem(it)
        self.resume_at = None
        if self.eps and not self.eps[0].get("open"):
            touched = [n for n, e in enumerate(self.eps) if self._entry(e)]
            n, ms = (touched[-1], 0) if touched else (0, 0)
            if touched:
                entry = self._entry(self.eps[n])
                if entry.get("seen"):
                    n = n + 1 if n + 1 < len(self.eps) else None
                else:
                    ms = entry.get("ms", 0)
            if n is not None:
                self.resume_at = (n, ms)
                text = f"▶  {'Continuar' if touched else 'Empezar'}: {self.eps[n]['title']}"
                self.resume_btn.setText(self.resume_btn.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, self.side.minimumWidth() - 60).replace("&", "&&"))
                self.resume_btn.setToolTip(f"<p>{html.escape(text[3:])}</p>")
                self.resume_btn.setAccessibleName(text[3:])
        self.resume_btn.setVisible(self.resume_at is not None)
        self.list.setIconSize(QSize(96, 54) if any(self.thumb(e) for e in self.eps) else QSize(46, 64))
        show = (self.eps[0].get("show") if self.eps else "") or ""
        info = f"{len(self.eps)} resultados · clic para abrir" if self.eps and self.eps[0].get("open") else f"{len(self.eps)} episodios · {seen} vistos · clic para reproducir"
        self.ephead.setText(f"<b style='font-size:15px'>{html.escape(show)}</b><br><span style='color:#8a93a6'>{info}</span>" if self.eps else "")
        self.ephead.setVisible(bool(self.eps))
        if not self.eps:
            self.placeholder(self.list, "Aquí aparecerán los episodios.\nPega una dirección o usa el buscador.")
        self.list.setCurrentRow(row)
        if keep is not None:
            self.list.doItemsLayout()  # recién rellenada, la barra aún no sabe cuánto mide
            self.list.verticalScrollBar().setValue(keep)
        if self.list.parentWidget() is not self.eppanel:
            self.fit_card()

    def load_thumbs(self):
        """Pide solo las miniaturas a la vista: una serie puede tener más de mil episodios."""
        seen = self.list.viewport().visibleRegion().boundingRect()
        if seen.isEmpty() or not self.list.count():
            return
        size = (212, 300) if self.eps and self.eps[0].get("open") else (320, 180)
        for k in range(self.list.count()):
            url = self.list.item(k).data(Qt.ItemDataRole.UserRole)
            if url and url not in self.covers and self.list.visualItemRect(self.list.item(k)).intersects(seen):
                self.load_cover(url, size)

    @staticmethod
    def placeholder(w, text):
        it = QTreeWidgetItem(w, [text]) if isinstance(w, QTreeWidget) else QListWidgetItem(text, w)
        it.setFlags(Qt.ItemFlag.NoItemFlags)

    def fill_tree(self):
        self.tree.blockSignals(True)
        keep, hosts = self.tree.verticalScrollBar().value(), [self.tree.topLevelItem(n) for n in range(self.tree.topLevelItemCount())]
        opened = {h.child(n).data(0, Qt.ItemDataRole.UserRole) for h in hosts for n in range(h.childCount()) if h.child(n).isExpanded()}
        self.tree.clear()
        first = {(g[0][0], g[0][1]) for g in self.groups()}
        for host, shows in reversed(self.hist.items()):
            if not any((host, s) in first for s in shows):
                continue
            hi = QTreeWidgetItem(self.tree, [host])
            hi.setIcon(0, ico("site", "#9aa1b2"))
            hi.setData(0, Qt.ItemDataRole.UserRole, (host,))
            for show, sh in reversed(shows.items()):
                if (host, show) not in first:
                    continue
                nseen = sum(1 for e in sh["eps"].values() if e["seen"])
                si = QTreeWidgetItem(hi, [f"{show}      {nseen}/{len(sh['eps'])} vistos"])
                si.setToolTip(0, f"<p>{html.escape(show)}</p>")
                si.setForeground(0, QColor("#e8e8ec") if nseen < len(sh["eps"]) else QColor(SEEN))
                si.setData(0, Qt.ItemDataRole.UserRole, (host, show))
                if sh.get("cover"):
                    si.setIcon(0, self.icon(sh["cover"], True))
                for url, e in sorted(sh["eps"].items(), key=lambda kv: S.natural_key(kv[1]["title"] if S.is_yt(kv[0]) else kv[0])):
                    ei = QTreeWidgetItem(si, [e["title"]])
                    if e["seen"]:
                        ei.setForeground(0, QColor(SEEN))
                    ei.setFlags(ei.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    ei.setCheckState(0, Qt.CheckState.Checked if e["seen"] else Qt.CheckState.Unchecked)
                    ei.setData(0, Qt.ItemDataRole.UserRole, (host, show, url))
                si.setExpanded((host, show) in opened or bool(self.eps) and (self.eps[0].get("show") or "") == show)  # las que tenías abiertas y la que estás viendo
            hi.setExpanded(True)
        if not self.hist:
            self.placeholder(self.tree, "Aquí verás lo último que has visto,\nordenado por web y serie.")
        self.tree.doItemsLayout()
        self.tree.verticalScrollBar().setValue(keep)
        self.tree.blockSignals(False)

    def tree_changed(self, it):
        d = it.data(0, Qt.ItemDataRole.UserRole)
        if len(d) == 3:
            self.hist[d[0]][d[1]]["eps"][d[2]]["seen"] = it.checkState(0) == Qt.CheckState.Checked
            self.save_hist()

    def tree_open(self, it):
        d = it.data(0, Qt.ItemDataRole.UserRole)
        sh = self.hist[d[0]][d[1]] if len(d) > 1 else {}
        if S.is_yt(sh.get("series")):  # la dirección de un vídeo no lleva a su lista: se abre la serie en ese episodio
            self.want, self.want_next = d[2] if len(d) == 3 else sh["url"], len(d) == 2
            self.url.setText(sh["series"])
            return self.load()
        self.want, self.want_next = d[2] if len(d) == 3 else None, False
        self.url.setText(d[2] if len(d) == 3 else self.hist[d[0]][d[1]]["url"] if len(d) == 2 else f"https://{d[0]}/")
        self.load()

    def tree_menu(self, pos):
        if self.tree.itemAt(pos):
            m = QMenu(self)
            d = self.tree.itemAt(pos).data(0, Qt.ItemDataRole.UserRole)
            if d is None:
                return
            sh = self.hist.get(d[0], {}).get(d[1], {}) if len(d) == 2 else {}
            if sh.get("series"):
                self.bm_submenu(m, d[1], sh["series"], sh.get("cover", ""))
            m.addAction("Eliminar del registro", self.tree_delete)
            m.exec(self.tree.viewport().mapToGlobal(pos))

    def tree_delete(self):
        groups = self.groups()
        for it in self.tree.selectedItems():
            d = it.data(0, Qt.ItemDataRole.UserRole)
            if len(d) == 3:
                self.hist.get(d[0], {}).get(d[1], {}).get("eps", {}).pop(d[2], None)
            elif len(d) == 2:
                for host, show, _ in next((g for g in groups if any(r[:2] == d for r in g)), []):  # con sus repetidos: si no, reaparecería con el otro nombre
                    self.hist.get(host, {}).pop(show, None)
            else:
                self.hist.pop(d[0], None)
        for host in list(self.hist):  # limpia carpetas vacías
            for show in [s for s, sh in self.hist[host].items() if not sh["eps"]]:
                del self.hist[host][show]
            if not self.hist[host]:
                del self.hist[host]
        self.save_hist()

    # --- Marcadores (carpetas > series: solo título, enlace y portada) ---
    def bm_submenu(self, menu, title, url, cover):
        sub = menu.addMenu("Marcadores: añadir / mover a…")
        for p in bm.paths(self.bm):
            sub.addAction("/".join(p), lambda _=False, p=p: self.bm_add(p, title, url, cover))

    def bm_add(self, path, title, url, cover=""):
        def put(c):
            bm.add(self.bm, path, title, url, c)
            self.bm_save()
            self.status.showMessage(f"«{title}» → {'/'.join(path)}", 4000)
        if cover:
            put(cover)
        else:  # una sola petición a la ficha para guardar su portada; si falla se guarda sin ella
            self.run(S.series_info, lambda info: put(info["cover"]), self.st, url, bad=lambda m: put(""))

    def bm_save(self):
        bm.save(self.bm)
        self.fill_bm()
        if self.card:
            self.fill_card()

    def fill_bm(self):
        self.bmtree.clear()

        def build(parent, node, path):
            for f in node["folders"]:
                fi = QTreeWidgetItem(parent, [f"📁 {f['name']}"])
                fi.setData(0, Qt.ItemDataRole.UserRole, ("f", path + (f["name"],)))
                build(fi, f, path + (f["name"],))
                fi.setExpanded(True)
            for it in node["items"]:
                ii = QTreeWidgetItem(parent, [it["title"]])
                ii.setData(0, Qt.ItemDataRole.UserRole, ("i", it["url"]))
                ii.setToolTip(0, f"<p>{html.escape(it['title'])}<br>{html.escape(it['url'])}</p>")
                if it["cover"]:
                    ii.setIcon(0, self.icon(it["cover"], True))
        build(self.bmtree, self.bm, ())

    @staticmethod
    def thumb(ep):
        """Captura del episodio en AnimeAV1 (sale del número de la portada de la serie), o ""."""
        if S.is_yt(ep.get("html")):
            return (ep.get("cover") or "").replace("/mqdefault.", "/hqdefault.")  # otra dirección que la portada: cada imagen se guarda a un solo tamaño
        i = re.search(r"cdn\.animeav1\.com/covers/(\d+)\.", ep.get("cover") or "")
        n = re.search(r"animeav1\.com/media/[\w-]+/(\d+)/?$", ep.get("html") or "")
        return f"https://cdn.animeav1.com/screenshots/{i[1]}/{n[1]}.jpg" if i and n else ""

    @staticmethod
    def mark(icon, frac, local):
        """Barra de lo visto abajo y punto verde si está en el PC, sobre la miniatura."""
        if not frac and not local:
            return icon
        pm = icon.pixmap(QSize(320, 300))
        w, h = pm.width() / pm.devicePixelRatio(), pm.height() / pm.devicePixelRatio()
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        if frac:
            bar = max(int(h) // 11, 4)
            p.fillRect(QRect(0, int(h) - bar, int(w), bar), QColor(0, 0, 0, 170))
            p.fillRect(QRect(0, int(h) - bar, int(w * frac), bar), QColor("#" + COLOR[2]))
        if local:
            d = max(int(h) // 5, 10)
            p.setBrush(QColor("#1f8a4c"))
            p.drawEllipse(int(w) - d - d // 4, d // 4, d, d)
        p.end()
        return QIcon(pm)

    def icon(self, url, blank=False, size=(212, 300)):
        """Portada ya descargada, o la pide y devuelve un hueco (gris si blank) hasta que llegue."""
        if url and url not in self.covers:
            self.load_cover(url, size)
        ic = self.covers.get(url) or QIcon()
        if ic.isNull() and blank:
            pm = QPixmap(size[0] * 150 // 212, size[1] * 212 // 300)
            pm.fill(QColor("#221b1e"))
            ic = QIcon(pm)
        return ic

    def next_cover(self):
        while self.img_queue and self.img_active < 12:  # de 12 en 12: abrir el horario pedía 50 a la vez
            url, done = self.img_queue.pop(0)
            self.img_active += 1

            def end(data, url=url, done=done):
                self.img_active -= 1
                if data:
                    done(data)
                    self.cover_timer.start()
                self.next_cover()
            self.run(S.fetch_image, end, self.st, url, bad=lambda m, end=end: end(b""))

    @staticmethod
    def photo(data):
        """Solo fotos: un SVG de la web podría leer archivos del PC o de la red."""
        pm = QPixmap()
        if data.startswith((b"\xff\xd8\xff", b"\x89PNG", b"RIFF", b"GIF8")):
            pm.loadFromData(data)
        return pm

    def load_cover(self, url, size=(212, 300)):
        """Miniatura opcional: solo si el host de la imagen está en la allowlist (si no, se omite)."""
        try:
            S.check_url(url, self.st["allowlist"])
        except S.Blocked:
            return
        self.covers[url] = QIcon()  # marca "en curso"

        def done(data):
            pm = self.photo(data)
            if not pm.isNull():
                w, h = size
                pm = pm.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
                ic = self.covers[url] = QIcon(pm.copy((pm.width() - w) // 2, (pm.height() - h) // 2, w, h))  # todas del mismo tamaño
                # en el sitio: reconstruir las listas movería el scroll
                for k in range(self.list.count()):
                    if self.list.item(k).data(Qt.ItemDataRole.UserRole) == url:
                        self.list.item(k).setIcon(self.mark(ic, *self.list.item(k).data(Qt.ItemDataRole.UserRole + 1)))
                for grid in (self.cat, self.newslist):
                    for k in range(grid.count()):
                        if (grid.item(k).data(Qt.ItemDataRole.UserRole) or {}).get("cover") == url:
                            grid.item(k).setIcon(ic)
                for d in range(self.schedtree.topLevelItemCount()):
                    top = self.schedtree.topLevelItem(d)
                    for k in range(top.childCount()):
                        if top.child(k).data(0, Qt.ItemDataRole.UserRole + 1) == url:
                            top.child(k).setIcon(0, ic)
                self.fill_dl_covers(url, ic)
        self.img_queue.append((url, done))
        self.next_cover()

    def fill_dl_covers(self, url, ic):
        for k in range(self.dltree.topLevelItemCount()):
            top = self.dltree.topLevelItem(k)
            if top.data(0, Qt.ItemDataRole.UserRole + 1) == url:
                top.setIcon(0, ic)

    def bm_sel(self, pos=None):
        it = self.bmtree.itemAt(pos) if pos is not None else (self.bmtree.selectedItems() or [None])[0]
        return it.data(0, Qt.ItemDataRole.UserRole) if it else None

    def bm_open(self, it):
        d = it.data(0, Qt.ItemDataRole.UserRole)
        if d[0] == "i":
            self.bm_card(d[1])

    def bm_card(self, url):
        e = bm.find(self.bm, url)[1]
        self.open_card(url, e["title"], e["cover"])

    def bm_remove(self):
        d = self.bm_sel()
        if d and d[0] == "i":
            bm.remove(self.bm, d[1])
            self.bm_save()

    def bm_menu(self, pos):
        d, m = self.bm_sel(pos), QMenu(self)
        if d is None:
            m.addAction("Nueva carpeta…", lambda _=False: self.bm_new(()))
        elif d[0] == "i":
            m.addAction("Abrir serie", lambda _=False: self.bm_card(d[1]))
            sub = m.addMenu("Mover a…")
            hit = bm.find(self.bm, d[1])
            for p in bm.paths(self.bm):
                sub.addAction("/".join(p), lambda _=False, p=p: (bm.add(self.bm, p, hit[1]["title"], d[1], hit[1]["cover"]), self.bm_save()))
            m.addAction("Quitar de marcadores", self.bm_remove)
        else:
            p = d[1]
            m.addAction("Nueva subcarpeta…", lambda _=False: self.bm_new(p))
            m.addAction("Renombrar…", lambda _=False: self.bm_rename(p))
            m.addAction("Eliminar carpeta (y lo que contiene)", lambda _=False: self.bm_delete(p))
        m.exec(self.bmtree.viewport().mapToGlobal(pos))

    def bm_new(self, parent):
        name, ok = QInputDialog.getText(self, "Nueva carpeta", "Nombre:")
        if ok and not bm.new_folder(self.bm, parent, name):
            self.status.showMessage("Nombre vacío o ya existente en esa carpeta", 4000)
        self.bm_save()

    def bm_rename(self, path):
        name, ok = QInputDialog.getText(self, "Renombrar carpeta", "Nombre:", text=path[-1])
        if ok and not bm.rename(self.bm, path, name):
            self.status.showMessage("Nombre vacío o ya existente en esa carpeta", 4000)
        self.bm_save()

    def bm_delete(self, path):
        n = bm.folder(self.bm, path)
        if (n["items"] or n["folders"]) and QMessageBox.question(self, "Eliminar carpeta", f"«{path[-1]}» y todo lo que contiene se quitará de marcadores. ¿Continuar?") \
                != QMessageBox.StandardButton.Yes:
            return
        bm.delete(self.bm, path)
        self.bm_save()

    def dl_series(self, url):
        self.status.showMessage("Cargando episodios de la serie…")
        self.run(S.load, self.dl_series_pick, self.st, url)

    def dl_series_pick(self, eps):
        if not eps:
            return self.status.showMessage("La serie no tiene episodios", 4000)
        self.status.clearMessage()
        d = DownloadDialog(eps, 0, self.st, self)
        d.count.setValue(len(eps))  # por defecto, la serie entera
        if d.exec():
            for e in d.chosen():
                self.enqueue(e)

    # --- Descargas / biblioteca ---
    def enqueue(self, ep):
        chosen = ep.get("engine") or ep.get("via")  # elegido a mano: vale aunque ya esté descargado
        if chosen and ep.get("html"):
            ep = {x: y for x, y in ep.items() if x != "key"}
        if S.is_yt(ep.get("html") or ep.get("page")):  # se bajan desde «Descargar vídeos», solo si se pide
            return
        k = lib.key(ep)
        if not k:
            return self.report("No se puede descargar", f"«{ep['title']}» no tiene una dirección que identifique el episodio")
        if chosen and self.dl_busy and lib.key(self.dl_cur) == k:
            return self.status.showMessage("Este episodio ya se está descargando", 5000)
        if chosen:
            self.dlq = [q for q in self.dlq if lib.key(q) != k]
        if ep.get("open") or ep.get("key") or (not chosen and lib.get(ep)) or any(lib.key(q) == k for q in self.dlq) or (self.dl_busy and lib.key(self.dl_cur) == k):
            return
        self.failed = [q for q in self.failed if lib.key(q) != k]
        self.dlq.append(ep)
        self.next_dl()
        self.save_pending()

    def next_dl(self):
        if self.dl_busy or not self.dlq:
            return
        if sys.platform == "win32" and not shutil.which("ffprobe"):
            if not self.installing:  # se pregunta cuando ya esté toda la cola puesta, y una sola vez
                self.installing = True
                QTimer.singleShot(0, self.offer_ffmpeg)
            return
        ep = self.dl_cur = self.dlq.pop(0)
        self.dl_busy, self.dl_stop, self.dl_info, self.dl_marks = True, False, None, []
        self.run(S.save, lambda res, ep=ep: self.dl_done(ep, res), self.st, dict(ep), 0, lambda: self.dl_stop,
                 lambda n, size: setattr(self, "dl_info", (n, size)), bad=self.dl_fail)

    def offer_ffmpeg(self, then=None):
        """`then`: qué hacer con ffmpeg ya instalado, además de seguir con la cola."""
        self.installing = True
        if QMessageBox.question(self, "Falta ffmpeg", "Para descargar hace falta ffmpeg, un programa gratuito que comprueba los vídeos. "
                                "¿Instalarlo ahora? Son unos 80 MB y solo se hace una vez.") != QMessageBox.StandardButton.Yes:
            return self.no_ffmpeg()
        self.status.showMessage("Instalando ffmpeg… puede tardar unos minutos")

        def done(_):
            self.installing = False
            self.status.showMessage("ffmpeg instalado", 5000)
            self.next_dl()
            self.save_pending()
            if then:
                then()

        def bad(msg):
            self.report("No se pudo instalar ffmpeg", msg)
            self.no_ffmpeg()
        self.run(S.install_ffmpeg, done, self.st, bad=bad)

    def no_ffmpeg(self):
        """Sin ffmpeg la cola queda pendiente: se volverá a preguntar al continuarla."""
        self.installing = False
        self.failed += self.dlq
        self.dlq.clear()
        self.save_pending()
        self.status.showMessage("Descarga pendiente: hace falta ffmpeg", 8000)

    def dl_done(self, ep, res):
        old = lib.get(ep)
        lib.add(ep, *res)
        if old and old["path"] != res[0]:  # sustituido por otra fuente
            self.trash_add(old["path"])
            self.trash_try()
        self.dl_busy = False
        self.fill_dl()
        used, cap = lib.total(), self.st["max_total_gb"] << 30
        if used >= 0.8 * cap and not self.warned:  # aviso antes de llegar al tope
            self.warned = True
            QMessageBox.warning(self, "Descargas casi llenas", f"Llevas {used / 2**30:.1f} GB de {self.st['max_total_gb']} GB. Al llegar al tope las "
                                "descargas se detendrán. Borra series ya vistas o sube el límite en Ajustes.")
        elif used < 0.8 * cap:
            self.warned = False
        self.status.showMessage(f"Descargado: {ep['title']}", 4000)
        if self.play_when_ready == lib.key(ep) and self.cur is not None and lib.key(self.cur) == self.play_when_ready and self.on_list() \
                and self.stage.currentWidget() is self.video:
            self.play_when_ready, self.go = None, True
            self.play(self.i)
        self.next_dl()
        self.save_pending()

    def dl_fail(self, msg):
        self.dl_busy = False
        if self.dl_stop and not self.closing:  # lo cancelaste tú
            self.status.showMessage("Descarga cancelada", 5000)
            self.drop_pending([self.dl_cur])
            return self.next_dl()
        if msg.startswith("Limit: "):  # se superaría el límite por archivo / total: avisar y ofrecer subirlo
            kind, need, text = msg[7:].split("|", 2)
            if QMessageBox.question(self, "Límite de descargas", f"<p>«{html.escape(self.dl_cur['title'])}»: {html.escape(text)}.</p><p>¿Subir el límite a {need} GB y reintentar?</p>") \
                    == QMessageBox.StandardButton.Yes:
                self.st["max_file_gb" if kind == "file" else "max_total_gb"] = int(need)
                config.save_settings(self.st)
                self.dlq.insert(0, self.dl_cur)
            else:
                self.failed.append(self.dl_cur)
                if kind == "total":  # el resto también fallaría
                    self.failed += self.dlq
                    self.dlq.clear()
        else:
            self.failed.append(self.dl_cur)
            self.report(f"Descarga fallida: {self.dl_cur['title']}", msg, self.dl_cur.get("html") or self.dl_cur.get("page") or "")
            self.status.showMessage("Podrás continuarla al volver a abrir AnimeR", 10000)
        self.next_dl()  # tras cancelar la cola está vacía, salvo lo que se haya encolado después
        self.save_pending()

    def save_pending(self):
        if not self.closing and not self.st["ephemeral"]:
            lib.save_pending(([self.dl_cur] if self.dl_busy else []) + self.dlq + self.failed)

    @staticmethod
    def in_use(path):
        """¿Lo está escribiendo otra ventana de AnimeR? Windows no deja renombrar un archivo abierto."""
        try:
            os.replace(path, f"{path}.x")
            os.replace(f"{path}.x", path)
        except PermissionError:
            return True
        except OSError:
            pass
        return False

    def offer_pending(self):
        """Al abrir: continuar o borrar lo que se quedó sin terminar."""
        items = self.failed = [e for e in self.failed if e.get("engine") or e.get("via") or not lib.get(e)]  # los ya terminados se olvidan
        self.save_pending()
        if not items or self.dl_busy or any(self.in_use(S.part_files(lib.dest(e))[0]) for e in items):
            return
        names = "\n".join(f"• {e.get('show') or ''} — {e['title']}" for e in items[:8]) + (f"\n… y {len(items) - 8} más" if len(items) > 8 else "")
        box = QMessageBox(QMessageBox.Icon.Question, "Descargas sin terminar", f"Quedó sin terminar:\n\n{names}", parent=self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setInformativeText("Borrar quita lo que está a medias y lo pendiente. Lo ya descargado no se toca.")
        go = box.addButton("Continuar", QMessageBox.ButtonRole.AcceptRole)
        delete = box.addButton("Borrar", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Más tarde", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is go:
            self.resume_pending(items)
        elif box.clickedButton() is delete:
            self.drop_pending(items)

    def resume_pending(self, items):
        for e in items:
            self.enqueue(e)

    def drop_pending(self, items):
        for e in items:
            for p in S.part_files(lib.dest(e)):
                self.trash_add(str(p))
        self.trash_try()  # si aún está abierto se reintenta; la carpeta vacía de la serie se quita
        gone = {lib.key(e) for e in items}
        self.failed = [e for e in self.failed if lib.key(e) not in gone]
        self.save_pending()

    def show_dl(self):
        self.dlstrip.setVisible(self.dl_busy and not self.only_video())
        if not self.dl_busy:
            return
        self.clear_error(self.dl_cur)
        ep, (n, size) = self.dl_cur, self.dl_info or (0, 0)
        img = self.thumb(ep) or ep.get("cover")
        if img:
            self.dl_img.setPixmap(self.icon(img, True, (320, 180) if self.thumb(ep) else (212, 300)).pixmap(96, 54))
        self.dl_img.setVisible(bool(img))
        self.dl_label.setText(" — ".join(x for x in (ep.get("show"), ep["title"]) if x))
        self.dl_marks = [*self.dl_marks, (time.monotonic(), n)][-12:]  # unos 6 s
        (t0, n0), (t1, _) = self.dl_marks[0], self.dl_marks[-1]
        speed = (n - n0) / (t1 - t0) if t1 > t0 else 0
        parts = [f"{n >> 20} de {size >> 20} MB" if size else f"{n >> 20} MB" if n else "Preparando…"]
        if speed > 0:
            parts.append(f"{speed / 2**20:.1f} MB/s".replace(".", ","))
            if size:
                left = int((size - n) / speed)
                parts.append(f"quedan {left // 60} min {left % 60:02d} s" if left >= 60 else f"quedan {left} s")
        if self.dlq:
            parts.append(f"{len(self.dlq)} en cola")
        self.dl_sub.setText("   ·   ".join(parts))
        self.dl_bar.setRange(0, 100 if size else 0)  # sin tamaño conocido: barra animada
        if size:
            self.dl_bar.setValue(min(n * 100 // size, 100))
        self.dl_pct.setText(f"{min(n * 100 // size, 100)} %" if size else "")

    def ask_cancel(self):
        if QMessageBox.question(self, "Cancelar descarga", "¿Cancelar la descarga y la cola? Se borra lo que esté a medias.") == QMessageBox.StandardButton.Yes:
            self.dl_cancel()

    def dl_cancel(self):
        queued, self.dlq = self.dlq, []
        if not self.closing:  # cancelado a propósito: no se ofrece continuarlo
            self.drop_pending(queued)
        self.dl_stop = True

    def list_menu(self, pos):
        it = self.list.itemAt(pos)
        if not it or not self.eps:
            return
        r, m = self.list.row(it), QMenu(self)
        if self.eps[0].get("open"):  # resultado de búsqueda = una serie entera
            e = self.eps[r]
            m.addAction("Abrir serie", lambda _=False: self.play(r))
            if not S.is_yt(e["open"]):
                m.addAction("Descargar serie…", lambda _=False: self.dl_series(e["open"]))
            self.bm_submenu(m, e["title"], e["open"], e.get("cover", ""))
            return m.exec(self.list.viewport().mapToGlobal(pos))
        if self.eps[r].get("html") and not self.st["ephemeral"]:
            m.addAction("Marcar como vistos hasta aquí", lambda _=False: self.seen_until(r))
        m.addAction("Descargar este episodio…", lambda _=False: self.dl_dialog(r, 1))
        if not S.is_yt(self.eps[r].get("html")):
            m.addAction("Descargar varios episodios… (cuántos / cuáles)", self.dl_dialog)
            m.addAction(f"Descargar toda la serie / temporada ({len(self.eps)})…", lambda _=False: self.dl_dialog(0, len(self.eps)))
        m.addAction("Cancelar descargas", self.dl_cancel)
        e0 = self.eps[0]
        if e0.get("series_url"):
            self.bm_submenu(m, e0.get("show") or e0["series_url"], e0["series_url"], e0.get("cover", ""))
        m.exec(self.list.viewport().mapToGlobal(pos))

    def dl_dialog(self, start=None, count=None):
        if self.eps and S.is_yt(self.eps[0].get("html")):  # un episodio de YouTube: su enlace pasa a «Descargar vídeos»
            link = self.eps[max(self.i, 0) if start is None or start is False else start]["html"]
            return self.ytdl.need_engine(lambda: (self.ytdl.add_link(link), self.show_ytdl()))
        if not self.eps or self.eps[0].get("open") or (self.eps[0].get("key") and not self.eps[0].get("html")):
            return self.status.showMessage("Abre primero una serie para elegir qué descargar", 4000)
        d = DownloadDialog(self.eps, max(self.i, 0) if start is None or start is False else start, self.st, self)
        if count:
            d.count.setValue(count)
        if d.exec():
            for e in d.chosen():
                self.enqueue(e)

    def fill_dl(self):
        self.dltree.clear()
        shows, ents = {}, lib.entries()
        for k, e in ents.items():
            shows.setdefault(e["show"], []).append((k, e))
        covers = {name: sh["cover"] for h in self.hist.values() for name, sh in h.items() if sh.get("cover")}
        for show, items in sorted(shows.items()):
            si = QTreeWidgetItem(self.dltree, [f"{show}  ({len(items)})"])
            si.setToolTip(0, f"<p>{html.escape(show)}</p>")
            if show in covers:
                si.setData(0, Qt.ItemDataRole.UserRole + 1, covers[show])
                si.setIcon(0, self.icon(covers[show], True))
            si.setData(0, Qt.ItemDataRole.UserRole, (show,))
            for k, e in sorted(items, key=lambda x: S.natural_key(x[1]["title"])):
                ei = QTreeWidgetItem(si, [f"{e['title']}  ·  {e['size'] >> 20} MB"])
                ei.setData(0, Qt.ItemDataRole.UserRole, (show, k))
            si.setExpanded(True)
        if not shows:
            self.placeholder(self.dltree, "Aún no hay episodios descargados.\nUsa el botón de descarga, junto al reproductor.")
        if hasattr(self, "cover_timer"):
            self.cover_timer.start()
        used, cap, n = sum(e.get("size", 0) for e in ents.values()), self.st["max_total_gb"] << 30, len(ents)
        self.dlhead.setText(f"{n} episodio{'' if n == 1 else 's'}  ·  {used / 2**30:.1f} GB de {self.st['max_total_gb']} GB".replace(".", ","))
        self.dlhead.setToolTip(str(config.DOWNLOADS))
        self.dluse.setValue(min(used * 100 // cap, 100))

    def dl_open(self, it):
        d = it.data(0, Qt.ItemDataRole.UserRole)
        self.open_local(d[0], d[1] if len(d) == 2 else None)

    def open_local(self, show, key=None):
        """Los episodios descargados de una serie, directamente del disco (sin conexión)."""
        covers = {name: sh["cover"] for h in self.hist.values() for name, sh in h.items() if sh.get("cover")}
        items = sorted(((k, e) for k, e in lib.entries().items() if e["show"] == show), key=lambda x: S.natural_key(x[1]["title"]))
        self.eps = [{"title": e["title"], "show": e["show"], "key": k, "qualities": None, "subs": [], "cover": covers.get(show, ""),
                     **({"html": k} if k.startswith("https://") else {})} for k, e in items]  # con "html" cuenta como visto
        self.search = None
        self.loads += 1
        self.sbox.hide()
        self.fill_list()
        self.go = False
        if self.eps:
            self.play(next((n for n, e in enumerate(self.eps) if e["key"] == key), 0))

    def dl_open_folder(self):
        config.DOWNLOADS.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(config.DOWNLOADS)))

    def dl_show(self, path):
        if sys.platform == "win32":
            subprocess.Popen([os.path.join(os.environ["SystemRoot"], "explorer.exe"), f"/select,{path}"])  # ruta entera: si no, valdría un explorer.exe de la carpeta actual
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))

    def dl_keys(self):
        ks = []
        for it in self.dltree.selectedItems():
            d = it.data(0, Qt.ItemDataRole.UserRole)
            ks += [d[1]] if len(d) == 2 else [k for k, e in lib.entries().items() if e["show"] == d[0]]
        return list(dict.fromkeys(ks))

    def dl_move(self):
        ks = self.dl_keys()
        if not ks:
            return self.status.showMessage("Selecciona un episodio o una serie de la lista", 4000)
        dest = QFileDialog.getExistingDirectory(self, "Mover los archivos a…")
        if not dest:
            return

        def work(keys, d):
            out, fails = [], []
            for k in keys:
                try:
                    out.append(lib.move_out(k, d))
                except OSError as e:
                    fails.append(str(e))
            return out, fails

        def done(res):
            self.fill_dl()
            self.status.showMessage(f"Movidos {len(res[0])} archivo(s) a {dest}" + (f" · {len(res[1])} fallaron: {res[1][0]}" if res[1] else ""), 10000)
        self.status.showMessage("Moviendo archivos…")
        self.run(work, done, ks, dest)

    def dl_menu(self, pos):
        it = self.dltree.itemAt(pos)
        if it:
            m = QMenu(self)
            d = it.data(0, Qt.ItemDataRole.UserRole)
            if d is None:
                return
            if len(d) == 2 and lib.entries().get(d[1]):
                m.addAction("Mostrar en el Explorador", lambda _=False: self.dl_show(lib.entries()[d[1]]["path"]))
            m.addAction("Mover fuera de la app…", self.dl_move)
            m.addAction("Borrar archivo(s)", self.dl_delete)
            m.exec(self.dltree.viewport().mapToGlobal(pos))

    def dl_delete(self):
        ents = lib.entries()
        ks = [k for k in self.dl_keys() if k in ents]
        if not ks:
            return
        what = f"«{ents[ks[0]]['title']}»" if len(ks) == 1 else f"{len(ks)} episodios"
        if QMessageBox.question(self, "Borrar descargas", f"<p>¿Borrar {html.escape(what)} del disco ({sum(ents[k]['size'] for k in ks) >> 20} MB)? No se puede deshacer.</p>",
                                defaultButton=QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        for k in ks:
            self.trash_add(lib.forget(k))
        self.trash_try()
        self.fill_dl()

    def drop(self, ep):
        self.trash_add(lib.forget(lib.key(ep)))
        self.fill_dl()

    def drop_show(self, show):
        for k, e in lib.entries().items():
            if e["show"] == (show or "sin_serie"):
                self.trash_add(lib.forget(k))
        self.fill_dl()

    def trash_add(self, path):
        if path:
            self.trash.add(path)

    def trash_try(self):
        """Borra lo pendiente; si VLC aún tiene el archivo abierto se reintenta más tarde."""
        for p in list(self.trash):
            try:
                Path(p).unlink(missing_ok=True)
                self.trash.discard(p)
                Path(p).parent.rmdir()
            except OSError:
                pass

    def on_list(self):
        """False si la lista se cambió (p. ej. por una búsqueda) y self.i ya no apunta a lo que se está viendo."""
        return 0 <= self.i < len(self.eps) and self.eps[self.i] is self.cur

    def step(self, d):
        if self.cur is not None and not self.on_list():
            return self.status.showMessage("Abre de nuevo la serie para cambiar de episodio", 4000)
        if self.cur is not None and self.i + d == len(self.eps) and (sequel := self.cur.get("sequel")):
            self.jumped, self.go = self.cur, True  # jumped: el final del vídeo se sigue viendo mientras carga
            self.url.setText(sequel[1])
            return self.load()
        self.play(self.i + d)

    def toggle(self):
        if self.cur is not None and self.stage.currentWidget() is not self.video:  # Espacio en la portada o el catálogo: volver al vídeo, no sonar a escondidas
            return self.stage.setCurrentWidget(self.video)
        if self.hold:  # pulsó ⏯ mientras cargaba: reproducir en cuanto esté listo
            self.hold = False
            self.player.audio_set_mute(False)
            return
        if self.player.get_state() in (vlc.State.NothingSpecial, vlc.State.Stopped, vlc.State.Ended):
            self.player.stop()  # en Ended, libVLC ignora play() si no se para antes
            if media := self.player.get_media():
                media.add_option(":start-time=0")  # verlo otra vez es desde el principio
            self.player.play()
        else:
            self.player.pause()

    def seek(self, ms):
        self.player.set_time(max(0, self.player.get_time() + ms))

    def only_video(self):
        return self.mini or self.fs

    def chrome(self, on):
        """on=True deja solo el vídeo (pantalla completa y minireproductor)."""
        self.back.hide()
        for w in (self.bar, self.ctrl, self.status, self.now):
            w.setVisible(not on)
        self.notice.setVisible(not on and bool(self.notice.text()))
        self.sync_side()
        self.dlstrip.setVisible(self.dl_busy and not on)
        self.root_lay.setContentsMargins(*((0, 0, 0, 0) if on else (14, 12, 14, 6)))
        for lay in (self.root_lay, self.left_lay):
            lay.setSpacing(0 if on else 10)
        self.video.setStyleSheet(f"background:#000;border-radius:{0 if on else 10}px")

    def toggle_mini(self):
        """Ventana sin bordes, siempre encima y solo con el vídeo. Es la misma ventana: VLC sigue pintando donde estaba."""
        on = not self.mini
        if on and (self.cur is None or self.stage.currentWidget() is not self.video):
            return self.status.showMessage("Abre un episodio para usar el minireproductor", 4000)
        if on:
            fs, keep = self.fs, self.was_max  # recién salido de pantalla completa, isMaximized() aún no es fiable
            if fs:
                self.fullscreen()
            self.was_max, self.normal_geo = keep if fs else self.isMaximized(), self.saveGeometry()
            self.showNormal()
        else:
            self.mini_geo = self.geometry()
        self.mini = self.video.mini = on
        self.skip.hide()
        self.chrome(on)
        if not on:
            self.ctrl.setVisible(self.stage.currentWidget() is self.video)
        # flags en la ventana nativa, no en el widget: setWindowFlags la recrearía y VLC perdería dónde pintar
        h = self.windowHandle()
        extra = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        h.setFlags(h.flags() | extra if on else h.flags() & ~extra)
        left = self.split.widget(0)
        self.video.setMinimumSize(*((240, 135) if on else (320, 180)))
        self.stage.setMinimumSize(*((240, 135) if on else (0, 0)))
        left.setMinimumSize(*((240, 135) if on else (360, 0)))
        self.setMinimumSize(*((240, 135) if on else (840, 480)))
        if on:
            a = self.screen().availableGeometry()
            self.setGeometry(self.mini_geo or QRect(a.right() - 503, a.bottom() - 293, 480, 270))
            self.video.setFocus()
            self.fs_timer.start()
        else:
            self.fs_timer.stop()
            self.video.unsetCursor()
            self.restoreGeometry(self.normal_geo)
            if self.was_max:
                self.showMaximized()

    def normal_view(self):
        self.toggle_mini() if self.mini else self.fullscreen()
        self.raise_()
        self.activateWindow()  # el botón no acepta foco: sin esto el teclado se quedaría en la otra app

    def show_back(self, on):
        """Botón arriba a la derecha del vídeo para salir del minireproductor o de la pantalla completa."""
        if not on:
            return self.back.hide()
        self.back.resize(self.back.sizeHint())
        self.back.move(self.video.mapToGlobal(QPoint(self.video.width() - self.back.width() - 12, 12)))
        self.back.show()

    def mini_cursor(self):
        """Cursor de redimensionar en los bordes. Se sondea por lo mismo que en fs_tick: VLC se queda los movimientos."""
        e, E = self.video.edges(self.video.mapFromGlobal(QCursor.pos())), Qt.Edge
        side, tall = bool(e & (E.LeftEdge | E.RightEdge)), bool(e & (E.TopEdge | E.BottomEdge))
        if side and tall:
            fdiag = e in (E.LeftEdge | E.TopEdge, E.RightEdge | E.BottomEdge)
            self.video.setCursor(Qt.CursorShape.SizeFDiagCursor if fdiag else Qt.CursorShape.SizeBDiagCursor)
        elif side or tall:
            self.video.setCursor(Qt.CursorShape.SizeHorCursor if side else Qt.CursorShape.SizeVerCursor)
        else:
            self.video.unsetCursor()

    def fullscreen(self):
        if self.mini:
            self.toggle_mini()  # ya deja was_max como estaba antes del mini
        elif not self.fs:
            self.was_max, self.was_full = self.isMaximized(), self.isFullScreen()
        on = self.fs = not self.fs
        self.chrome(on)
        if on:  # solo la barra de tiempo pasa a la capa flotante
            self.osd.layout().addWidget(self.seekw)
        else:
            self.osd.hide()
            self.ctrl.layout().insertWidget(0, self.seekw)
        self.seekw.show()
        if not on:
            self.ctrl.setVisible(self.stage.currentWidget() is self.video)
            self.sync_stage()  # en la ficha no hay panel
        self.showFullScreen() if on or self.was_full else self.showMaximized() if self.was_max else self.showNormal()
        self.mouse_at, self.mouse_idle = QCursor.pos(), 0
        self.fs_timer.start() if on else self.fs_timer.stop()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.WindowStateChange and getattr(self, "fs", False) and not self.isFullScreen():
            self.was_full = False  # salió con el botón del sistema: vuelve la interfaz
            QTimer.singleShot(0, lambda: self.fs and not self.isFullScreen() and self.fullscreen())

    def fs_tick(self):
        """En pantalla completa la barra de tiempo sale encima del vídeo al mover el ratón y se va a los 1,5 s quieto."""
        # Se sondea el cursor: sobre la ventana nativa de VLC, Qt no recibe los eventos de movimiento.
        if self.mini:
            self.show_back(not self.isMinimized() and self.frameGeometry().contains(QCursor.pos()))
            return self.mini_cursor()
        pos = QCursor.pos()
        busy = self.slider.isSliderDown() or QApplication.activePopupWidget() is not None or (
            self.osd.isVisible() and self.osd.geometry().contains(pos) or self.back.isVisible() and self.back.geometry().contains(pos))
        if pos != self.mouse_at or busy:
            self.mouse_at, self.mouse_idle = pos, 0
            if not self.osd.isVisible() and self.isActiveWindow():
                g, h = self.geometry(), self.osd.sizeHint().height()
                self.osd.setGeometry(g.x(), g.y() + g.height() - h, g.width(), h)
                self.osd.show()
        else:
            self.mouse_idle += 1
            if self.mouse_idle >= 15:
                self.osd.hide()
        self.show_back(self.osd.isVisible())

    def tick(self):
        state = self.player.get_state()
        if (state == vlc.State.Playing) != self.playing:
            self.playing = not self.playing
            self.play_btn.setIcon(ico("pause" if self.playing else "play"))
        if state in (vlc.State.Playing, vlc.State.Paused):
            self.find_op()
            self.find_sequel()
            if not self.loading and self.player.get_time() > 0:
                self.pending_seek = 0  # ya está en su minuto
        if state == vlc.State.Playing and not self.loading:  # cargando, lo que suena es aún el episodio anterior
            if self.hold and not self.pending_seek:  # en pausa cuando ya está en su minuto, no antes
                self.hold = False
                self.player.set_pause(1)
                self.player.audio_set_mute(False)
            if not self.cur_seen and self.player.get_position() > 0.9:
                self.cur_seen = True
                self.set_seen(self.cur, True)
                # viendo desde el PC la lista es solo lo descargado: ahí no se borra nada que no hayas visto
                if self.st["del_series"] and self.on_list() and self.cur is self.eps[-1] and (not self.cur.get("key") or all((self._entry(e) or {}).get("seen") for e in self.eps)):  # último episodio terminado: la serie entera
                    self.drop_show(self.cur.get("show"))
        elif state == vlc.State.Ended and self.st["autoplay"] and not self.loading and self.on_list() \
                and (self.i + 1 < len(self.eps) or self.cur.get("sequel") and self.jumped is not self.cur):
            self.go = True
            self.step(1)
            return
        if state == vlc.State.Error and not self.loading and self.cur is not None and self.cur is not getattr(self, "failed_ep", None):
            self.failed_ep = self.cur
            self.status.showMessage("Este servidor no se pudo reproducir: prueba otra opción en Calidad", 15000)
            self.report("VLC no pudo reproducir", self.quality.currentText(), self.cur.get("html") or self.cur.get("page") or "", playing=True)
        if not self.slider.isSliderDown():
            self.slider.setValue(int(max(self.player.get_position(), 0) * 1000))
        t, n = max(self.player.get_time(), 0) // 1000, max(self.player.get_length(), 0) // 1000
        self.t_cur.setText(f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if n >= 3600 else f"{t // 60}:{t % 60:02d}")
        self.t_len.setText(f"{n // 3600}:{n % 3600 // 60:02d}:{n % 60:02d}" if n >= 3600 else f"{n // 60}:{n % 60:02d}")
        self.ticks += 1
        self.show_dl()
        n = self.proxy.count
        self.sec_label.setText(f"{n} bloqueadas" if n else "")
        self.sec_label.setToolTip("Conexiones bloqueadas por el proxy de filtrado:\n" + ("\n".join(f"{t}  {tg}  — {w}" for t, tg, w in list(self.proxy.blocked)[-12:]).replace("<", "‹") or "ninguna"))
        if self.ticks % 10 == 0:
            self.trash_try()
        if self.ticks % 10 == 0 and state == vlc.State.Playing:
            self.save_resume()

    def save_resume(self):
        started = not self.pending_seek and self.player.get_state() in (vlc.State.Playing, vlc.State.Paused, vlc.State.Ended)
        if started and not self.st["ephemeral"] and not self.loading and self.on_list():
            ms = max(self.player.get_time(), 0)
            if not self.cur.get("key"):  # «lo último que viste» es de la lista de la web
                config.save_resume(self.source, self.i, ms)
            e = self._entry(self.cur)
            if e:  # cada serie recuerda su minuto, no solo la última
                e["ms"], e["len"] = ms, max(self.player.get_length(), 0)
                config.save_history(self.hist)

    # --- Ajustes / cierre ---
    # --- Actualizaciones ---
    def check_update(self, manual):
        self.run(update.check, lambda info: self.update_found(info, manual), bad=lambda m: manual and self.status.showMessage(f"No se pudo comprobar: {m}", 8000))

    def update_click(self):
        if self.new:
            self.update_ask()
        else:
            self.status.showMessage("Buscando actualizaciones…", 3000)
            self.check_update(True)

    def update_found(self, info, manual):
        self.new = info
        if not info:
            return manual and self.status.showMessage(f"AnimeR {update.VERSION} está al día", 5000)
        self.upd_btn.setText(f" {info['version']}")
        self.upd_btn.setObjectName("primary")
        self.upd_btn.setStyle(self.upd_btn.style())  # reaplica el estilo con el nuevo nombre
        self.upd_btn.setToolTip("Hay una versión nueva: clic para actualizar")
        self.status.showMessage(f"Hay una versión nueva: {info['version']}", 15000)
        self.update_ask()

    def update_ask(self):
        i = self.new
        m = QMessageBox(QMessageBox.Icon.Question, "Actualización disponible", f"AnimeR {i['version']} (tienes la {update.VERSION}). ¿Actualizar ahora?", parent=self)
        m.setTextFormat(Qt.TextFormat.PlainText)  # las notas vienen de internet: nunca como HTML
        m.setInformativeText(i["notes"])
        go = m.addButton("Actualizar", QMessageBox.ButtonRole.AcceptRole)
        m.addButton("Más tarde", QMessageBox.ButtonRole.RejectRole)
        m.exec()
        if m.clickedButton() is go:
            self.status.showMessage("Descargando actualización…")
            self.run(update.stage, self.update_apply, i)

    def update_apply(self, staged):
        if staged is None:
            return QMessageBox.information(self, "AnimeR", "Código actualizado. Cierra y vuelve a abrir la app.")
        if not self.close():  # hay un vídeo bajándose y ha preferido seguir: la actualización, otra vez
            return
        try:
            update.apply(staged)
        except Exception as e:  # la ventana ya se cerró: el aviso sale suelto
            QMessageBox.critical(None, "AnimeR", f"No se pudo aplicar la actualización: {e}")
        QApplication.quit()

    def apply_settings(self, new):
        self.st = {**self.st, **new}
        with self.proxy.lock:
            self.proxy.extra.clear()  # un dominio que acabas de quitar deja de valer ya, no al reiniciar
        config.save_settings(self.st)
        self.apply_voices()
        self.snow.sync()
        QApplication.instance().setStyleSheet(style(self.st["color"]))
        self.brand.setIcon(QIcon(self.avatar(self.st["color"])))
        self.fill_home()
        self.fill_dl()
        self.status.showMessage("Ajustes guardados", 3000)
        self.farewell = self.st["color"] == "Cris"  # suena al cerrar Ajustes, no al aplicar

    def settings(self):
        self.farewell = False
        SettingsDialog(self.st, self, self.apply_settings).exec()
        if self.farewell:
            self.sfx = getattr(self, "sfx", None) or self.inst.media_player_new()  # aparte: no toca el episodio
            self.sfx.stop()
            self.sfx.set_media(self.inst.media_new_path(asset("cris", "nah.mp3")))
            self.sfx.play()

    def closeEvent(self, e):
        if not self.ytdl.can_close():
            return e.ignore()
        self.st.update(geometry=bytes((self.normal_geo if self.mini else self.saveGeometry()).toBase64()).decode(), volume=self.vol.value())
        config.save_settings(self.st)
        self.save_resume()
        if self.tray:
            self.tray.hide()
        unfinished = ([self.dl_cur] if self.dl_busy else []) + self.dlq + self.failed
        self.save_pending()  # antes de cancelar, que vacía la cola
        self.closing = True
        self.proxy.close()
        self.gw.close()
        self.dl_cancel()
        self.player.stop()
        for j in list(self.jobs):
            j.wait(5000)
        if self.cur is not None and self.cur_seen and self.st["del_episode"]:
            self.drop(self.cur)
        self.trash_try()
        if self.st["ephemeral"]:
            self.drop_pending(unfinished)
            lib.save_pending([])
            config.clear_resume()
            config.HISTORY_FILE.unlink(missing_ok=True)
            for ent in lib.entries().values():  # solo lo que descargó la app; el resto de la carpeta Vídeos no se toca
                self.trash_add(ent["path"])
            self.trash_try()
            (config.DIR / "downloads.json").unlink(missing_ok=True)
            for name in ("history", "resume", "pending", "downloads"):  # también sus copias dañadas; las de ajustes y marcadores se quedan
                for p in config.DIR.glob(f"{name}.roto-*"):
                    p.unlink(missing_ok=True)
        super().closeEvent(e)


def self_check():
    """`AnimeR --comprobar`: ¿está entero lo que se ha empaquetado? Sin mostrar ventana; 0 = bien. Lo exige release.bat."""
    try:
        from PyQt6.QtGui import QImageReader
        import socks, ssl  # noqa: F401,E401  (proxy SOCKS y HTTPS)
        from Cryptodome.Cipher import AES  # noqa: F401  (descargas de Mega)
        from yt_dlp import YoutubeDL
        with YoutubeDL({"quiet": True, "cachedir": False}) as ydl:
            assert ydl.get_info_extractor("Youtube") and ydl.get_info_extractor("Generic")
        assert {b"jpeg", b"webp", b"png"} <= {bytes(f) for f in QImageReader.supportedImageFormats()}, "faltan formatos de portada"
        assert QTranslator().load("qtbase_es", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)), "falta el español"
        assert Player().player is not None, "VLC no arranca"
        if sys.platform == "darwin" and getattr(sys, "frozen", False):
            for name in ("ffmpeg", "ffprobe"):
                ff = shutil.which(name)
                assert ff and ff.startswith(sys._MEIPASS), f"{name} no va dentro de la app: {ff}"
                subprocess.run([ff, "-version"], check=True, capture_output=True, timeout=30)
    except Exception:  # la ventana de error de un .exe se quedaría esperando un clic
        import tempfile
        Path(tempfile.gettempdir(), "animer-comprobar.log").write_text(traceback.format_exc(), encoding="utf-8")
        return 1
    return 0


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    tr = QTranslator(app)  # botones estándar (Aceptar, Cancelar, Sí…) en español
    if tr.load("qtbase_es", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(tr)
    if sys.platform == "win32":
        app.setFont(QFont("Segoe UI", 10))
        os.environ["PATH"] += os.pathsep + str(config.DIR / "ffmpeg")  # el instalado desde la app, si no hay otro
    elif sys.platform == "darwin":
        # primero el ffmpeg que va dentro de la app; una app de macOS no hereda el PATH de la terminal
        os.environ["PATH"] = os.pathsep.join([getattr(sys, "_MEIPASS", ""), os.environ["PATH"], "/opt/homebrew/bin", "/usr/local/bin"]).lstrip(os.pathsep)
    app.setStyleSheet(style(config.load_settings()["color"]))
    if "--comprobar" in sys.argv:
        sys.exit(self_check())
    w = Player()
    # sin esto, PyQt cierra la app de golpe ante cualquier fallo suelto (p. ej. no poder guardar el historial)
    sys.excepthook = lambda *e: w.report("Fallo interno", "".join(traceback.format_exception(*e)))
    w.show()
    run_mine(w)
    # la animación de arranque de Luca y Cris (w.intro) está desactivada a petición: se conserva el código
    sys.exit(app.exec())
