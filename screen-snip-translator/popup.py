"""Cửa sổ popup hiển thị bản dịch (kéo thả được, giữ đoạn văn, Copy & VI <-> EN)."""

import html
import math
import time

from PyQt6.QtCore import QEvent, QPoint, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QGuiApplication, QKeySequence, QShortcut, QTextOption
from PyQt6.QtWidgets import (
    QAbstractSlider,
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from translator import Translator, split_paragraphs


class ResultPopup(QWidget):
    lang_switched = pyqtSignal(str, bool)  # (target_lang, need_network_translate)

    def __init__(self, translator: Translator | None = None) -> None:
        super().__init__()
        self._translator = translator
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedWidth(420)

        self._source_text = ""
        self._translated_text = ""
        self._target_lang = "vi"
        self._displayed_lang = "vi"
        self._anchor_rect = (0, 0, 0, 0)
        self._dpr = 1.0
        self._drag_offset: QPoint | None = None
        self._loading = False
        self._shown_at = 0.0

        self._build_ui()
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self.hide)

    def _build_ui(self) -> None:
        self.setStyleSheet(
            """
            QFrame#card {
                background-color: #1E222A;
                border: 1px solid #3A4252;
                border-radius: 10px;
            }
            QLabel#langBadge {
                color: #9CA3AF;
                font-family: 'Segoe UI';
                font-size: 12px;
                font-weight: 600;
            }
            QLabel#hintLabel {
                color: #FBBF24;
                font-family: 'Segoe UI';
                font-size: 11px;
                padding: 2px 2px 0px 2px;
            }
            QTextEdit {
                background-color: #262B36;
                color: #F3F4F6;
                border: 1px solid #323946;
                border-radius: 6px;
                padding: 8px 10px;
                font-family: 'Segoe UI';
                font-size: 14px;
                selection-background-color: #00AAFF;
                selection-color: #FFFFFF;
            }
            QScrollBar:vertical {
                background: #262B36;
                width: 8px;
                margin: 4px 2px 4px 0px;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical {
                background: #4B5563;
                min-height: 24px;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical:hover {
                background: #6B7280;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
            QPushButton {
                background-color: #2E3440;
                color: #E5E7EB;
                border: 1px solid #434C5E;
                border-radius: 5px;
                padding: 4px 10px;
                font-family: 'Segoe UI';
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #3B4252;
            }
            QPushButton[active="true"] {
                background-color: #0095EB;
                color: #FFFFFF;
                border-color: #00AAFF;
            }
            QPushButton#closeBtn {
                padding: 2px 8px;
                color: #9CA3AF;
            }
            QPushButton#closeBtn:hover {
                background-color: #DC2626;
                color: #FFFFFF;
                border-color: #DC2626;
            }
            """
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        card = QFrame(self)
        card.setObjectName("card")
        outer.addWidget(card)

        root = QVBoxLayout(card)
        root.setContentsMargins(14, 10, 14, 12)
        root.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(6)

        self._badge = QLabel("⠿ Đích: VI")
        self._badge.setObjectName("langBadge")
        self._badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        header.addWidget(self._badge)
        header.addStretch()

        self._btn_vi = QPushButton("VI")
        self._btn_vi.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_vi.clicked.connect(lambda: self._on_switch_lang("vi"))
        header.addWidget(self._btn_vi)

        self._btn_en = QPushButton("EN")
        self._btn_en.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_en.clicked.connect(lambda: self._on_switch_lang("en"))
        header.addWidget(self._btn_en)

        self._btn_copy = QPushButton("Copy")
        self._btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_copy.clicked.connect(self._copy_translation)
        header.addWidget(self._btn_copy)

        btn_close = QPushButton("✕")
        btn_close.setObjectName("closeBtn")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.hide)
        header.addWidget(btn_close)

        root.addLayout(header)

        self._text_box = QTextEdit()
        self._text_box.setReadOnly(True)
        self._text_box.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self._text_box.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self._text_box.document().setDocumentMargin(6)
        self._text_box.verticalScrollBar().setSingleStep(14)
        self._text_box.verticalScrollBar().triggerAction(
            QAbstractSlider.SliderAction.SliderToMinimum
        )
        root.addWidget(self._text_box)

        self._hint_label = QLabel("")
        self._hint_label.setObjectName("hintLabel")
        self._hint_label.setWordWrap(True)
        self._hint_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._hint_label.hide()
        root.addWidget(self._hint_label)

    def _set_hint(self, msg: str = "") -> None:
        if msg:
            self._hint_label.setText(msg)
            self._hint_label.show()
        else:
            self._hint_label.clear()
            self._hint_label.hide()

    def _refresh_lang_ui(self) -> None:
        code = self._target_lang.upper()
        self._badge.setText(f"⠿ Đích: {code}")
        for btn, lang in ((self._btn_vi, "vi"), (self._btn_en, "en")):
            btn.setProperty("active", "true" if self._target_lang == lang else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _render_text(self, text: str) -> None:
        paras = split_paragraphs(text)
        if not paras:
            self._text_box.clear()
        else:
            blocks = []
            for idx, para in enumerate(paras):
                mb = "10px" if idx < len(paras) - 1 else "2px"
                escaped = html.escape(para).replace("\n", "<br>")
                blocks.append(
                    f'<p style="margin-top:0px; margin-bottom:{mb}; line-height:142%;">{escaped}</p>'
                )
            self._text_box.setHtml("".join(blocks))
        self._text_box.verticalScrollBar().setValue(0)
        self._fit_box_height()

    def _fit_box_height(self) -> None:
        inner_w = self.width() - 66
        vp_w = self._text_box.viewport().width()
        if vp_w > 120:
            inner_w = min(inner_w, vp_w)

        doc = self._text_box.document()
        doc.setTextWidth(inner_w)
        doc_h = math.ceil(doc.size().height()) + 26
        self._text_box.setFixedHeight(max(74, min(340, doc_h)))
        self.adjustSize()

    def _present(self, reposition: bool) -> None:
        if reposition:
            self._place_near_selection()
        self._shown_at = time.monotonic()
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()
        self._fit_box_height()
        if reposition:
            self._place_near_selection()

    def _on_switch_lang(self, lang: str) -> None:
        if lang == self._target_lang and self._translated_text:
            return
        if not self._source_text:
            return

        cached = (
            self._translator.get_cached(self._source_text, lang)
            if self._translator is not None
            else None
        )
        if cached is not None:
            self._loading = False
            self._target_lang = lang
            self._displayed_lang = lang
            self._translated_text = cached
            self._set_hint("")
            self._refresh_lang_ui()
            self._render_text(cached)
            self.lang_switched.emit(lang, False)
            return

        self._loading = True
        self._target_lang = lang
        self._refresh_lang_ui()
        self._set_hint(f"⏳ Đang dịch sang {lang.upper()}...")
        self.adjustSize()
        self.lang_switched.emit(lang, True)

    def _copy_translation(self) -> None:
        if not self._translated_text:
            return
        QApplication.clipboard().setText(self._translated_text)
        self._btn_copy.setText("Copied ✓")
        QTimer.singleShot(1000, lambda: self._btn_copy.setText("Copy"))

    def show_loading(
        self,
        source_text: str,
        target_lang: str,
        phys_rect: tuple[int, int, int, int],
        dpr: float,
    ) -> None:
        self._loading = True
        self._source_text = source_text
        self._translated_text = ""
        self._target_lang = target_lang
        self._displayed_lang = target_lang
        self._anchor_rect = phys_rect
        self._dpr = dpr or 1.0

        self._set_hint("")
        self._refresh_lang_ui()
        self._render_text(f"⏳ Đang dịch sang {target_lang.upper()}...")
        self._present(reposition=True)

    def show_empty_ocr(
        self,
        target_lang: str,
        phys_rect: tuple[int, int, int, int],
        dpr: float,
    ) -> None:
        self._loading = False
        self._source_text = ""
        self._translated_text = ""
        self._target_lang = target_lang
        self._displayed_lang = target_lang
        self._anchor_rect = phys_rect
        self._dpr = dpr or 1.0

        self._refresh_lang_ui()
        self._render_text("Không nhận diện được văn bản trong vùng vừa chọn.")
        self._set_hint("💡 Hãy quét vùng chữ rõ nét hơn hoặc phóng to văn bản.")
        self._present(reposition=True)

    def show_result(
        self,
        source_text: str,
        translated_text: str,
        target_lang: str,
        phys_rect: tuple[int, int, int, int],
        dpr: float,
        reposition: bool = True,
    ) -> None:
        self._loading = False
        self._source_text = source_text
        self._translated_text = translated_text
        self._target_lang = target_lang
        self._displayed_lang = target_lang
        self._anchor_rect = phys_rect
        self._dpr = dpr or 1.0

        self._set_hint("")
        self._refresh_lang_ui()
        self._render_text(translated_text)
        self._present(reposition=reposition)

    def show_error(
        self,
        source_text: str,
        failed_lang: str,
        phys_rect: tuple[int, int, int, int],
        dpr: float,
        is_retranslate: bool,
        detail: str = "",
    ) -> None:
        self._loading = False
        if is_retranslate and self._translated_text:
            self._target_lang = self._displayed_lang
            self._refresh_lang_ui()
            self._set_hint(
                f"⚠ Chưa dịch được sang {failed_lang.upper()} — giữ nguyên bản hiện tại. Hãy thử lại sau vài giây."
            )
            self.adjustSize()
            return

        self._source_text = source_text
        self._translated_text = ""
        self._target_lang = failed_lang
        self._displayed_lang = failed_lang
        self._anchor_rect = phys_rect
        self._dpr = dpr or 1.0

        self._refresh_lang_ui()
        msg = detail or "Tạm thời chưa thể dịch do máy chủ giới hạn lượt gọi hoặc lỗi mạng."
        self._render_text(msg)
        self._set_hint("💡 Hãy bấm VI / EN hoặc quét lại sau vài giây.")
        self._present(reposition=True)

    def _place_near_selection(self) -> None:
        x, y, w, h = self._anchor_rect
        dpr = self._dpr if self._dpr > 0 else 1.0
        lx = round(x / dpr)
        ly = round(y / dpr)
        lw = round(w / dpr)
        lh = round(h / dpr)

        center = QPoint(lx + lw // 2, ly + lh // 2)
        primary = QGuiApplication.primaryScreen()
        screen = QGuiApplication.screenAt(center) or primary
        avail = screen.availableGeometry() if screen else primary.availableGeometry()

        pw, ph = self.width(), self.height()
        px = lx
        py = ly + lh + 8

        if py + ph > avail.bottom() - 8:
            py = ly - ph - 8

        max_x = max(avail.left() + 8, avail.right() - pw - 8)
        max_y = max(avail.top() + 8, avail.bottom() - ph - 8)
        px = max(avail.left() + 8, min(px, max_x))
        py = max(avail.top() + 8, min(py, max_y))
        self.move(px, py)

    @property
    def source_text(self) -> str:
        return self._source_text

    @property
    def anchor_rect(self) -> tuple[int, int, int, int]:
        return self._anchor_rect

    @property
    def dpr(self) -> float:
        return self._dpr

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = (
                event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            )
            self.setCursor(Qt.CursorShape.SizeAllCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and (
            event.buttons() & Qt.MouseButton.LeftButton
        ):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag_offset is not None:
            self._drag_offset = None
            self.unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.WindowDeactivate and self.isVisible():
            if self._loading or (time.monotonic() - self._shown_at) < 0.45:
                super().changeEvent(event)
                return
            self._drag_offset = None
            self.unsetCursor()
            self.hide()
        super().changeEvent(event)
