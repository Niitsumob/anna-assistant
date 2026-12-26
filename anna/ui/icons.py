"""线条图标。都画在 24×24 的格子里，颜色跟着主题走，不用图片。"""

from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

from anna.ui import theme

#: 每个图标是几笔。一笔是一串点；("o", x, y, r) 是圆，("dot", x, y) 是小圆点，("fill", 点…) 是填实的
STROKES: dict[str, list] = {
    "run": [("fill", (8, 5), (19, 12), (8, 19))],
    "play": [("fill", (8, 5), (19, 12), (8, 19))],
    "pause": [("fill", (7, 5), (10, 5), (10, 19), (7, 19)), ("fill", (14, 5), (17, 5), (17, 19), (14, 19))],
    "stop": [("fill", (6, 6), (18, 6), (18, 18), (6, 18))],
    "skills": [[(5, 19), (16, 8)], [(14, 4), (20, 4), (20, 10), (14, 4)], [(4, 14), (10, 20)]],
    "settings": [[(4, 7), (11, 7)], [(17, 7), (20, 7)], ("o", 14, 7, 2.6), [(4, 17), (7, 17)], [(13, 17), (20, 17)], ("o", 10, 17, 2.6)],
    "plus": [[(12, 5), (12, 19)], [(5, 12), (19, 12)]],
    "minus": [[(5, 12), (19, 12)]],
    "close": [[(6, 6), (18, 18)], [(18, 6), (6, 18)]],
    "check": [[(5, 13), (10, 18), (19, 7)]],
    "left": [[(14, 6), (8, 12), (14, 18)]],
    "right": [[(10, 6), (16, 12), (10, 18)]],
    "down": [[(6, 10), (12, 16), (18, 10)]],
    "up": [[(6, 14), (12, 8), (18, 14)]],
    "refresh": [[(19, 5), (19, 10), (14, 10)], ("arc", 12, 12, 7, 20, 290)],
    "folder": [[(4, 18), (4, 6), (10, 6), (12, 8), (20, 8), (20, 18), (4, 18)]],
    "trash": [[(5, 7), (19, 7)], [(9, 7), (9, 4), (15, 4), (15, 7)], [(7, 7), (8, 20), (16, 20), (17, 7)]],
    "camera": [[(4, 8), (8, 8), (10, 5), (14, 5), (16, 8), (20, 8), (20, 19), (4, 19), (4, 8)], ("o", 12, 13, 3.2)],
    "import": [[(12, 4), (12, 15)], [(7, 10), (12, 15), (17, 10)], [(5, 20), (19, 20)]],
    "export": [[(12, 15), (12, 4)], [(7, 9), (12, 4), (17, 9)], [(5, 20), (19, 20)]],
    "edit": [[(5, 19), (6, 15), (16, 5), (19, 8), (9, 18), (5, 19)]],
    "eye": [[(3, 12), (7, 7.5), (12, 6), (17, 7.5), (21, 12), (17, 16.5), (12, 18), (7, 16.5), (3, 12)], ("o", 12, 12, 2.6)],
    "plans": [("o", 12, 12, 8), [(12, 7), (12, 12), (15.5, 14)]],
    "gift": [[(5, 11), (19, 11), (19, 20), (5, 20), (5, 11)], [(4, 8), (20, 8), (20, 11), (4, 11), (4, 8)], [(12, 8), (12, 20)],
             [(12, 8), (8, 4.5), (7, 7), (12, 8)], [(12, 8), (16, 4.5), (17, 7), (12, 8)]],
    "grip": [("dot", 9, 6), ("dot", 15, 6), ("dot", 9, 12), ("dot", 15, 12), ("dot", 9, 18), ("dot", 15, 18)],
    "window": [[(4, 6), (20, 6), (20, 18), (4, 18), (4, 6)], [(4, 9), (20, 9)]],
}


def _hexagon(rect: QRectF) -> QPainterPath:
    """尖头朝上的六边形：波动门在游戏里就是这个样子。"""
    centre, radius = rect.center(), min(rect.width(), rect.height()) / 2
    points = [QPointF(centre.x() + radius * 0.92 * math.sin(math.radians(60 * i)), centre.y() - radius * math.cos(math.radians(60 * i))) for i in range(6)]
    path = QPainterPath()
    path.addPolygon(QPolygonF([*points, points[0]]))
    return path


def paint_gate(painter: QPainter, rect: QRectF, color: str | None, *, filled: bool = True, width: float = 1.6) -> None:
    """画一个门。`color` 给 None 是还不知道颜色的空门。"""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = _hexagon(rect.adjusted(width, width, -width, -width))
    if color == "rainbow":
        brush = QLinearGradient(rect.topLeft(), rect.bottomRight())
        for index, stop in enumerate(theme.RAINBOW):
            brush.setColorAt(index / (len(theme.RAINBOW) - 1), QColor(stop))
    else:
        brush = QColor(theme.GATES.get(color, theme.current().muted))
    painter.setPen(QPen(brush, width) if color == "rainbow" else QPen(brush, width))
    if filled and color:
        painter.fillPath(path, brush)
    painter.drawPath(path)
    painter.restore()


@lru_cache(maxsize=512)
def _pixmap(name: str, size: int, color: str, ratio: float) -> QPixmap:
    pixmap = QPixmap(round(size * ratio), round(size * ratio))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size * ratio / 24, size * ratio / 24)
    if name == "gates":
        painter.setPen(QPen(QColor(color), 1.9))
        painter.drawPath(_hexagon(QRectF(3, 3, 18, 18)))
        painter.setBrush(QColor(color))
        painter.drawPath(_hexagon(QRectF(9, 9, 6, 6)))
    for stroke in STROKES.get(name, ()):
        painter.setPen(QPen(QColor(color), 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if stroke[0] == "o":
            painter.drawEllipse(QPointF(stroke[1], stroke[2]), stroke[3], stroke[3])
        elif stroke[0] == "dot":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(QPointF(stroke[1], stroke[2]), 1.5, 1.5)
        elif stroke[0] == "arc":
            _kind, x, y, radius, start, span = stroke
            painter.drawArc(QRectF(x - radius, y - radius, 2 * radius, 2 * radius), start * 16, span * 16)
        elif stroke[0] == "fill":
            painter.setBrush(QColor(color))
            painter.drawPolygon(QPolygonF([QPointF(*point) for point in stroke[1:]]))
        else:
            painter.drawPolyline(QPolygonF([QPointF(*point) for point in stroke]))
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def pixmap(name: str, size: int = 18, color: str | None = None, ratio: float = 2.0) -> QPixmap:
    return _pixmap(name, size, color or theme.current().text2, ratio)


def icon(name: str, color: str | None = None, size: int = 18) -> QIcon:
    result = QIcon(pixmap(name, size, color))
    result.addPixmap(pixmap(name, size, theme.current().muted), QIcon.Mode.Disabled)
    return result
