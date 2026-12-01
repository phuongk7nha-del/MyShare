"""Cửa sổ phủ trong suốt cho phép kéo chọn vùng màn hình."""

from PyQt6.QtCore import QPoint, QRect, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QApplication, QWidget


class SnipOverlay(QWidget):
    region_selected = pyqtSignal(tuple, float)  # (x, y, w, h) physical px, dpr

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._start: QPoint | None = None
        self._end: QPoint | None = None

    def open(self) -> None:
        self._start = self._end = None
        self.setGeometry(QApplication.primaryScreen().virtualGeometry())
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 77))
        if self._start is not None and self._end is not None:
            rect = QRect(self._start, self._end).normalized()
            painter.fillRect(rect, QColor(255, 255, 255, 25))
            painter.setPen(QPen(QColor(0, 210, 255), 2))
            painter.drawRect(rect)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._start = self._end = event.pos()
            self.update()

    def mouseMoveEvent(self, event) -> None:
        if self._start is not None:
            self._end = event.pos()
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._start is not None:
            rect = QRect(self._start, event.pos()).normalized()
            self._start = self._end = None
            self.hide()
            QApplication.processEvents()
            if rect.width() < 5 or rect.height() < 5:
                print("[INFO] Region too small (<5x5), cancelled.", flush=True)
                return
            top_left = self.mapToGlobal(rect.topLeft())
            screen = QApplication.screenAt(self.mapToGlobal(rect.center())) or self.screen()
            dpr = screen.devicePixelRatio()
            # shortcut: assumes uniform DPI across monitors; use per-screen physical offset for mixed-DPI setups
            phys = (
                round(top_left.x() * dpr),
                round(top_left.y() * dpr),
                round(rect.width() * dpr),
                round(rect.height() * dpr),
            )
            self.region_selected.emit(phys, dpr)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._start = self._end = None
            self.hide()
