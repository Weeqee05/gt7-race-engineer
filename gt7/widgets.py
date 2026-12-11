"""Shared cockpit controls and the track overview drawn from world coordinates."""

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .settings import ASSETS

ACCENT = "#ff7749"
MINT = "#58dabb"
MUTED = "#97a4af"
COLORS = [MINT, ACCENT, "#a69bff", "#eaca73", "#70b7fc", "#f08dc2"]
PANEL = "#171e24"
STYLE = """
QWidget {color:#eef2f4;font-family:"Golos Text","Segoe UI",sans-serif;font-size:13px;}
QMainWindow, QWidget#shell, QScrollArea, QWidget#page, QStackedWidget {background:#101519;}
QFrame#rail {background:#13191e;border-right:1px solid #2a3239;}
QFrame#topbar,QFrame#transport {background:#13191e;border-bottom:1px solid #293138;}
QFrame#transport {border-top:1px solid #303942;border-bottom:0;}
QFrame#card {background:#171e24;border:1px solid #2e3840;border-radius:12px;}
QLabel {background:transparent;}
QLabel[role="title"] {font-size:32px;font-weight:750;color:#f3f5f5;}
QLabel[role="h2"] {font-size:16px;font-weight:650;}
QLabel[role="muted"] {color:#a2afb8;}
QLabel[role="small"] {font-size:11px;color:#99a7b1;}
QLabel[role="caption"] {font-size:10px;font-weight:650;color:#9faeb9;letter-spacing:1px;}
QLabel[role="trackTitle"] {font-size:24px;font-weight:700;color:#f3f5f5;}
QLabel[role="driverValue"] {font-family:"IBM Plex Mono",Consolas,monospace;font-size:48px;color:#f4f6f6;}
QLabel[role="driverAlert"] {font-size:22px;font-weight:650;}
QLabel[role="lapTime"] {font-family:"IBM Plex Mono",Consolas,monospace;font-size:52px;color:#fff4ea;}
QLabel[role="lapDelta"] {font-family:"IBM Plex Mono",Consolas,monospace;font-size:17px;}
QFrame#connectionCard {background:#171f25;border:1px solid #2e3840;border-left:3px solid #ff794d;border-radius:12px;}
QLabel[role="number"] {font-family:"IBM Plex Mono",Consolas,monospace;font-size:25px;color:#f0f4f5;}
QLabel[role="mono"] {font-family:"IBM Plex Mono",Consolas,monospace;font-size:12px;}
QLabel[role="accent"] {color:#ff976f;font-size:12px;font-weight:600;}
QPushButton {background:#252e35;border:1px solid #38444c;border-radius:7px;padding:8px 13px;font-weight:550;}
QPushButton:hover {background:#303c43;border-color:#607079;}
QPushButton:pressed {background:#3a444c;}
QPushButton:disabled {color:#75818a;background:#1b2228;border-color:#2b343b;}
QPushButton[role="primary"] {background:#ff794d;color:#211711;border:1px solid #ff946e;font-weight:700;}
QPushButton[role="primary"]:hover {background:#ff946e;}
QPushButton[role="nav"] {text-align:left;background:transparent;border:0;padding:9px 12px;color:#a7b3bd;font-weight:550;}
QPushButton[role="nav"]:hover {background:#202930;color:#fff;}
QPushButton[role="nav"]:checked {background:#372a25;color:#ff9b75;}
QPushButton[role="quiet"] {color:#b6c3cb;background:transparent;border:1px solid #344049;}
QPushButton[role="icon"] {background:transparent;border:0;padding:5px;}
QPushButton[role="icon"]:hover {background:#273039;}
QLineEdit,QComboBox,QDoubleSpinBox,QSpinBox,QPlainTextEdit,QListWidget,QTableWidget {
 background:#11181d;border:1px solid #36414a;border-radius:6px;padding:5px 7px;
 selection-background-color:#384e51;selection-color:#fff;}
QLineEdit:focus,QComboBox:focus,QSpinBox:focus,QDoubleSpinBox:focus,QPlainTextEdit:focus {border:1px solid #c57755;}
QComboBox {padding-right:17px;min-height:20px;}
QComboBox QAbstractItemView,QAbstractSpinBox {background:#171f25;color:#edf2f4;}
QCheckBox {spacing:8px;}
QCheckBox::indicator {width:16px;height:16px;}
QHeaderView::section {background:#222c33;color:#c0ccd4;border:0;padding:7px;font-size:11px;}
QTableWidget {alternate-background-color:#161e24;gridline-color:#273138;}
QListWidget::item {padding:4px;}
QSplitter::handle {background:#2a353c;}
QScrollArea {border:0;}
QScrollBar:vertical {background:#141a1e;width:9px;margin:0;}
QScrollBar::handle:vertical {background:#3b474f;min-height:30px;border-radius:4px;}
QScrollBar:horizontal {background:#141a1e;height:9px;}
QScrollBar::handle:horizontal {background:#3b474f;min-width:30px;}
QScrollBar::add-line,QScrollBar::sub-line {width:0;height:0;}
QSlider::groove:horizontal {background:#34404a;height:4px;border-radius:2px;}
QSlider::sub-page:horizontal {background:#ff8457;border-radius:2px;}
QSlider::handle:horizontal {background:#ff976f;width:11px;margin:-4px 0;border-radius:5px;}
QProgressBar {border:0;border-radius:3px;background:#252f37;text-align:center;}
QProgressBar::chunk {background:#58dabb;border-radius:3px;}
QProgressBar[brake="true"]::chunk {background:#ff7749;}
QToolTip {background:#29343c;color:#fff;border:1px solid #43535e;padding:4px;}
QMessageBox,QDialog,QMenu {background:#192128;}
"""


def theme(app):
    for name in ("GolosText.ttf", "PlexMono.ttf"):
        QFontDatabase.addApplicationFont(str(ASSETS / name))
    app.setStyle("Fusion")
    app.setFont(QFont("Golos Text", 10))
    app.setStyleSheet(STYLE)
    pg.setConfigOptions(background=PANEL, foreground=MUTED, antialias=True, useOpenGL=False)


def label(text="", role="", wrap=False):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setProperty("role", role)
    w.setWordWrap(wrap)
    return w


def button(text, callback, role=""):
    b = QPushButton(text)
    b.setProperty("role", role)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(lambda checked=False: callback())
    return b


def card(title=""):
    box = QFrame()
    box.setObjectName("card")
    lay = QVBoxLayout(box)
    lay.setContentsMargins(17, 14, 17, 14)
    lay.setSpacing(10)
    if title:
        lay.addWidget(label(title, "h2"))
    return box, lay


def row(*items):
    layout = QHBoxLayout()
    layout.setSpacing(8)
    for item in items:
        if item is None:
            layout.addStretch()
        elif isinstance(item, QWidget):
            layout.addWidget(item)
        else:
            layout.addLayout(item)
    return layout


class TimelineSlider(QSlider):
    """Click, drag or use the arrow keys to seek in the recording."""

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        self.setSliderDown(True)
        self._at(event.position().x())
        event.accept()

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self._at(event.position().x())
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isSliderDown():
            self._at(event.position().x())
            self.setSliderDown(False)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        old = self.value()
        super().keyPressEvent(event)
        if self.value() != old:
            self.sliderReleased.emit()

    def _at(self, x):
        self.setValue(
            QStyle.sliderValueFromPosition(
                self.minimum(), self.maximum(), round(x), max(1, self.width() - 1)
            )
        )


class Page(QWidget):
    def __init__(self, title, description=""):
        super().__init__()
        self.setObjectName("page")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(23, 16, 23, 20)
        self.body.setSpacing(13)
        self.head = row(label(title, "title"), None)
        self.body.addLayout(self.head)
        if description:
            self.body.addWidget(label(description, "muted", True))


class Metric(QFrame):
    def __init__(self, title, caption=""):
        super().__init__()
        self.setObjectName("card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 12, 15, 12)
        layout.setSpacing(4)
        layout.addWidget(label(title.upper(), "caption"))
        self.value = label("—", "number")
        layout.addWidget(self.value)
        self.detail = label(caption, "small", True)
        layout.addWidget(self.detail)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)


def plot(xlabel="", ylabel="", aspect=False):
    p = pg.PlotWidget(background=PANEL)
    item = p.getPlotItem()
    item.setMenuEnabled(False)
    item.hideButtons()
    item.showGrid(x=True, y=True, alpha=0.13)
    for axis in ("left", "bottom"):
        ax = item.getAxis(axis)
        ax.setPen(pg.mkPen("#3b464e"))
        ax.setTextPen(pg.mkPen("#97a7b3"))
        ax.enableAutoSIPrefix(False)
    item.setLabel("bottom", xlabel)
    item.setLabel("left", ylabel)
    if aspect:
        item.setAspectLocked(True)
    p.setMinimumHeight(155)
    return p


def table(headers):
    w = QTableWidget(0, len(headers))
    w.setHorizontalHeaderLabels(headers)
    w.verticalHeader().setVisible(False)
    w.setAlternatingRowColors(True)
    w.setShowGrid(False)
    w.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    w.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    w.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    w.horizontalHeader().setStretchLastSection(True)
    return w


class Cell(QTableWidgetItem):
    def __lt__(self, other):
        a, b = self.data(Qt.ItemDataRole.UserRole + 1), other.data(Qt.ItemDataRole.UserRole + 1)
        if a is not None and b is not None:
            return a < b
        return super().__lt__(other)


def cells(w, r, values, sid=None, sort=()):
    w.insertRow(r)
    for col, val in enumerate(values):
        item = Cell(str(val))
        if sid is not None:
            item.setData(Qt.ItemDataRole.UserRole, sid)
        if col < len(sort) and sort[col] is not None:
            item.setData(Qt.ItemDataRole.UserRole + 1, sort[col])
        w.setItem(r, col, item)


ICON_LINES = {
    "qualify": [
        [(8, 2), (16, 2)],
        [(12, 3), (12, 6)],
        [(12, 9), (12, 14), (15, 14)],
        [(20, 7), (18, 9)],
        [
            (12, 6),
            (16, 7),
            (19, 10),
            (20, 14),
            (18, 18),
            (15, 21),
            (9, 21),
            (6, 18),
            (4, 14),
            (5, 10),
            (8, 7),
            (12, 6),
        ],
    ],
    "home": [
        [(3, 10), (12, 3), (21, 10)],
        [(5, 9), (5, 21), (10, 21), (10, 14), (14, 14), (14, 21), (19, 21), (19, 9)],
    ],
    "live": [[(2, 13), (6, 13), (9, 5), (13, 20), (16, 10), (19, 13), (22, 13)]],
    "compare": [
        [(3, 3), (3, 20), (22, 20)],
        [(5, 15), (10, 9), (14, 11), (21, 4)],
        [(5, 18), (11, 13), (15, 16), (21, 10)],
    ],
    "map": [
        [
            (3, 17),
            (5, 8),
            (10, 5),
            (13, 9),
            (19, 4),
            (22, 8),
            (18, 14),
            (13, 13),
            (10, 19),
            (5, 20),
            (3, 17),
        ]
    ],
    "strategy": [
        [(4, 20), (4, 6), (14, 6), (17, 3)],
        [(8, 20), (8, 13), (16, 13), (20, 9)],
        [(15, 17), (20, 17)],
    ],
    "radio": [
        [
            (4, 14),
            (4, 10),
            (6, 6),
            (10, 4),
            (14, 4),
            (18, 6),
            (20, 10),
            (20, 16),
            (17, 20),
            (13, 20),
        ],
        [(4, 12), (7, 12), (7, 17), (4, 17), (4, 12)],
        [(17, 12), (20, 12), (20, 17), (17, 17), (17, 12)],
    ],
    "history": [
        [(3, 8), (3, 3)],
        [(3, 8), (8, 8)],
        [(3, 8), (6, 5), (11, 3), (16, 4), (20, 8), (21, 13), (19, 18), (14, 21), (8, 20), (5, 17)],
        [(12, 7), (12, 13), (16, 15)],
    ],
    "stats": [
        [(4, 20), (4, 14), (7, 14), (7, 20), (4, 20)],
        [(10, 20), (10, 8), (13, 8), (13, 20), (10, 20)],
        [(16, 20), (16, 3), (19, 3), (19, 20), (16, 20)],
    ],
    "settings": [
        [(3, 6), (9, 6)],
        [(14, 6), (21, 6)],
        [(3, 12), (14, 12)],
        [(18, 12), (21, 12)],
        [(3, 18), (6, 18)],
        [(11, 18), (21, 18)],
        [(9, 3), (13, 3), (13, 9), (9, 9), (9, 3)],
        [(14, 10), (17, 10), (17, 14), (14, 14), (14, 10)],
        [(7, 16), (10, 16), (10, 21), (7, 21), (7, 16)],
    ],
    "full": [
        [(3, 9), (3, 3), (9, 3)],
        [(15, 3), (21, 3), (21, 9)],
        [(21, 15), (21, 21), (15, 21)],
        [(9, 21), (3, 21), (3, 15)],
    ],
}


def icon(name, color=MUTED):
    pm = QPixmap(48, 48)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(2, 2)
    pen = QPen(
        QColor(color),
        1.65,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    p.setPen(pen)
    for line in ICON_LINES[name]:
        p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in line]))
    p.end()
    return QIcon(pm)


class CircuitArt(QWidget):
    def __init__(self):
        super().__init__()
        self.xy = None
        self.marker = None
        self.highlight = None
        self.setMinimumSize(235, 220)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_path(self, xy, marker=None, highlight=None):
        if self.xy is xy and self.marker == marker and self.highlight is highlight:
            return
        self.xy, self.marker, self.highlight = xy, marker, highlight
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        rect = QRectF(0, 0, w, h)
        outline = QPainterPath()
        outline.addRoundedRect(rect, 9, 9)
        p.setClipPath(outline)
        gradient = QLinearGradient(0, h, w, 0)
        gradient.setColorAt(0, QColor("#18232b"))
        gradient.setColorAt(1, QColor("#203235"))
        p.fillRect(rect, gradient)
        p.setPen(QPen(QColor("#304044"), 0.7))
        for x in range(0, w, 24):
            p.drawLine(x, 0, x, h)
        for y in range(0, h, 24):
            p.drawLine(0, y, w, y)
        p.setPen(QPen(QColor("#445656"), 1))
        for x in range(12, w, 96):
            for y in range(12, h, 96):
                p.drawLine(x - 2, y, x + 2, y)
                p.drawLine(x, y - 2, x, y + 2)
        if self.xy is None or len(self.xy) < 2:
            p.setPen(QColor(MUTED))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Ожидание координат")
            return
        xy = np.asarray(self.xy)[:, :2]
        lo, hi = xy.min(axis=0), xy.max(axis=0)
        scale = min((w - 52) / max(1, hi[0] - lo[0]), (h - 40) / max(1, hi[1] - lo[1]))

        def screen(point):
            return QPointF(
                w / 2 + (point[0] - (lo[0] + hi[0]) / 2) * scale,
                h / 2 - (point[1] - (lo[1] + hi[1]) / 2) * scale,
            )

        points = [screen(v) for v in xy[:: max(1, len(xy) // 380)]]
        points.append(screen(xy[-1]))
        path = QPolygonF(points)
        for color, width in (("#172022", 10), ("#77908b", 6), ("#d3dfd5", 2.4)):
            p.setPen(
                QPen(
                    QColor(color),
                    width,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            p.drawPolyline(path)
        if self.highlight is not None and len(self.highlight) > 1:
            section = QPolygonF([screen(point) for point in self.highlight])
            for color, width in (("#482c23", 9), (ACCENT, 4)):
                p.setPen(
                    QPen(
                        QColor(color),
                        width,
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin,
                    )
                )
                p.drawPolyline(section)
        p.setPen(QPen(QColor("#12191b"), 2))
        p.setBrush(QColor(MINT if self.marker is not None else "#d3dfd5"))
        p.drawEllipse(screen(self.marker) if self.marker is not None else points[0], 4.5, 4.5)
        p.setPen(QColor("#a4bab7"))
        p.setFont(QFont("IBM Plex Mono", 8))
        p.drawText(10, h - 7, "X / Z")
        p.end()
