"""Nieve navideña: capa animada sobre la portada y el catálogo (nunca sobre el vídeo)."""
import math
import random
from datetime import date

from PyQt6.QtCore import QEvent, QPointF, QRect, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient, QRegion
from PyQt6.QtWidgets import QWidget


def season(day=None):
    """Del 1 de diciembre al 15 de enero."""
    day = day or date.today()
    return day.month == 12 or (day.month == 1 and day.day <= 15)


def flake(size, crystal):
    """Copo ya dibujado: un punto suave o un cristal de seis brazos."""
    pm = QPixmap(size * 2, size * 2)  # al doble y se reduce al pintar: bordes limpios
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(size, size)
    if crystal:
        p.setPen(QPen(QColor(255, 255, 255, 230), max(size / 9, 1.2), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        r = size * .9
        for _ in range(6):
            p.drawLine(QPointF(0, 0), QPointF(0, -r))
            for at, arm in ((.45, .28), (.72, .2)):
                for side in (-1, 1):
                    p.drawLine(QPointF(0, -r * at), QPointF(side * r * arm, -r * (at + arm)))
            p.rotate(60)
    else:
        g = QRadialGradient(QPointF(0, 0), size)
        for at, alpha in ((0, 255), (.35, 210), (1, 0)):
            g.setColorAt(at, QColor(255, 255, 255, alpha))
        p.setBrush(g)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(0, 0), size, size)
    p.end()
    return pm


class Snow(QWidget):
    """Copos en tres planos (lejos, medio, cerca) con viento que va y viene; los que llegan abajo cuajan."""
    # tamaño, caída (px/s), opacidad, cristal, proporción
    KINDS = ((5, 22, .35, False, 45), (8, 36, .55, False, 30), (12, 52, .75, False, 12), (15, 44, .6, True, 9), (22, 58, .7, True, 4))
    STEP, TOP = 12, 22  # ancho de cada columna de nieve cuajada y su altura máxima

    def __init__(self, parent, active, solid):
        super().__init__(parent)
        self.solid = solid  # función: región donde no se pinta (textos, tarjetas y botones)
        self.active = active  # función: ¿toca nevar ahora?
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setWindowFlag(Qt.WindowType.WindowTransparentForInput)  # con VLC es una ventana nativa de Windows, que ignora el atributo anterior
        self.setStyleSheet("background:transparent")
        self.pix = [flake(k[0], k[3]) for k in self.KINDS]
        self.flakes, self.ground, self.time, self.storm = [], [], 0, 0  # storm: segundos de ventisca que quedan
        self.timer = QTimer(self, interval=33, timeout=self.fall)
        parent.installEventFilter(self)
        self.sync()

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.Resize:
            self.fit()
        return False

    def sync(self, *_):
        on = bool(self.active())
        self.setVisible(on)
        if on:
            self.fit()
            self.raise_()
            self.timer.start()
        else:
            self.timer.stop()

    def fit(self):
        self.resize(self.parent().size())
        n = self.width() // self.STEP + 2
        self.ground = (self.ground + [0] * n)[:n]
        want = min(self.width() * self.height() // 11000, 160)
        self.flakes = self.flakes[:want] + [self.new(random.random() * self.height()) for _ in range(want - len(self.flakes))]

    def new(self, y=-25):
        """[x, y, tipo, fase, giro]"""
        return [random.random() * max(self.width(), 1), y, random.choices(range(len(self.KINDS)), [k[4] for k in self.KINDS])[0], random.random() * 6.3, random.choice((-1, 1))]

    def area(self):
        r = QRegion()
        for x, y, k, *_ in self.flakes:
            s = self.KINDS[k][0]
            r += QRect(int(x) - s, int(y) - s, s * 2 + 2, s * 2 + 2)
        return r

    def fall(self):
        if self.window().isMinimized():
            return
        dt, old = .033, self.area()
        self.time += dt
        self.storm = max(self.storm - dt, 0)
        rush = 1 + 3 * min(self.storm, 1)
        wind = (math.sin(self.time * .21) + .5 * math.sin(self.time * .53)) * 14 + 330 * min(self.storm, 1)
        landed = False
        for i, f in enumerate(self.flakes):
            size, speed = self.KINDS[f[2]][:2]
            f[1] += speed * rush * dt
            f[0] = (f[0] + (wind * speed / 45 + 9 * math.sin(self.time * .9 + f[3])) * dt + 25) % (self.width() + 50) - 25
            col = min(max(int(f[0] / self.STEP), 0), len(self.ground) - 1)
            if f[1] >= self.height() - self.ground[col]:
                near = self.ground[max(col - 1, 0):col + 2]
                if self.ground[col] <= min(near) + 2.5:  # no hace torres: cae hacia el lado bajo
                    self.ground[col] = min(self.ground[col] + size / 6, self.TOP)
                    landed = True
                self.flakes[i] = self.new()
        dirty = old + self.area()  # solo se repinta por donde pasan
        if landed:
            dirty += QRect(0, self.height() - self.TOP - 6, self.width(), self.TOP + 6)
        self.update(dirty)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setClipRegion(QRegion(self.rect()) - self.solid())
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        for x, y, k, phase, turn in self.flakes:
            size, _, alpha, crystal, _ = self.KINDS[k]
            p.setOpacity(alpha)
            p.save()
            p.translate(x, y)
            if crystal:
                p.rotate(math.degrees(phase + turn * self.time * .5))
            p.drawPixmap(QRect(-size // 2, -size // 2, size, size), self.pix[k])
            p.restore()
        if any(self.ground):
            p.setOpacity(.8)
            path, h = QPainterPath(QPointF(0, self.height())), self.height()
            pts = [QPointF(i * self.STEP, h - g) for i, g in enumerate(self.ground)]
            path.lineTo(pts[0])
            for a, b in zip(pts, pts[1:]):
                path.quadTo(a, (a + b) / 2)
            path.lineTo(pts[-1])
            path.lineTo(QPointF(pts[-1].x(), h))
            p.fillPath(path, QColor(236, 244, 250))
