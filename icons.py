"""Iconos propios de AnimeR (SVG 24x24). Vectoriales: se ven igual en Windows y en Mac, sin depender de fuentes ni emoji."""
from PyQt6.QtCore import QByteArray, Qt
from PyQt6.QtGui import QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

F = 'fill="@" stroke="@"'
_TEN = '<path d="M8.6 10.6l1.5-1.1v6" stroke-width="1.7"/><rect x="12" y="9.5" width="3.8" height="6" rx="1.9" stroke-width="1.7"/>'
SVG = {
    "play": f'<path {F} d="M8 5.5v13l10.5-6.5z"/>',
    "pause": f'<rect {F} x="6.5" y="5.5" width="3.6" height="13" rx="1.2"/><rect {F} x="13.9" y="5.5" width="3.6" height="13" rx="1.2"/>',
    "prev": f'<path {F} d="M18.5 6v12L9 12z"/><path d="M5.5 6v12" stroke-width="2.6"/>',
    "next": f'<path {F} d="M5.5 6v12L15 12z"/><path d="M18.5 6v12" stroke-width="2.6"/>',
    "back": '<path d="M5 8.5a8 8 0 1 1-1 4.5M4.5 3.5v5.2h5.2"/>' + _TEN,
    "fwd": '<path d="M19 8.5a8 8 0 1 0 1 4.5M19.5 3.5v5.2h-5.2"/>' + _TEN,
    "volume": f'<path {F} d="M4 9.5h3.5L12.5 5v14l-5-4.5H4z"/><path d="M16 9a4.2 4.2 0 0 1 0 6M18.5 6.5a7.8 7.8 0 0 1 0 11"/>',
    "download": '<path d="M12 3.5v11M7.5 10.5l4.5 4.5 4.5-4.5M5 20h14"/>',
    "mini": '<path d="M3 5h18v14H3zM12 12h6v4h-6z"/>',
    "fullscreen": '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/>',
    "settings": '<path d="M4 7h9M19 7h1M4 17h1M11 17h9"/><circle cx="16" cy="7" r="2.7"/><circle cx="8" cy="17" r="2.7"/>',
    "refresh": '<path d="M20 11a8 8 0 0 0-14.5-3.5M4 13a8 8 0 0 0 14.5 3.500M5 3v5h5M19 21v-5h-5"/>',
    "episodes": '<rect x="3" y="6.5" width="18" height="14" rx="3.5"/><path d="M8.5 2.5L12 6.5l3.500-4"/>' + f'<path {F} d="M10 10.5v6l5-3z"/>',
    "recent": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5.3l3.5 2"/>',
    "calendar": '<rect x="4" y="5.5" width="16" height="15" rx="2"/><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4"/>',
    "bookmark": '<path d="M6.5 3.5h11v17l-5.5-4-5.5 4z"/><path d="M9.5 8.5h5"/>',
    "folder": '<path d="M3 6.5a2 2 0 0 1 2-2h4.5l2 2.5H19a2 2 0 0 1 2 2v8.5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "move": '<path d="M13 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-7M14 10l6-6M14.5 4H20v5.5"/>',
    "panel": '<rect x="3" y="4.5" width="18" height="15" rx="3"/><path d="M15 4.5v15"/>',
    "shield": '<path d="M12 3l7.5 3v5.5c0 4.5-3.2 8-7.5 9.500-4.300-1.500-7.500-5-7.500-9.500V6zM8.8 12l2.300 2.300 4.100-4.500"/>',
    "site": '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c5.5 5.5 5.500 11.5 0 17c-5.500-5.5-5.500-11.500 0-17"/>',
}


def icon(name, color="#f3ecee"):
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="@" stroke-width="2" '
           'stroke-linecap="round" stroke-linejoin="round">' + SVG[name] + '</svg>').replace("@", color)
    r = QSvgRenderer(QByteArray(svg.encode()))
    assert r.isValid(), name
    pm = QPixmap(96, 96)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    r.render(p)
    p.end()
    return QIcon(pm)
