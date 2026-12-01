"""Khởi tạo app, System Tray, Global Hotkey và luồng OCR -> Dịch -> Popup."""

import ctypes
from ctypes import wintypes
import json
import sys
import threading
import time
import traceback
from pathlib import Path


APP_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))


def _setup_streams() -> None:
    if sys.stdout is None or sys.stderr is None:
        log_path = APP_DIR / "app.log"
        mode = "w" if log_path.exists() and log_path.stat().st_size > 1_000_000 else "a"
        log_file = open(log_path, mode, encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_file
        if sys.stderr is None:
            sys.stderr = log_file


_setup_streams()

import keyboard
from PyQt6.QtCore import QObject, QThread, Qt, pyqtSignal
from PyQt6.QtGui import QActionGroup, QColor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from ocr_engine import capture_and_ocr
from overlay import SnipOverlay
from popup import ResultPopup
from translator import TranslationError, Translator

CONFIG_PATH = APP_DIR / "config.json"


class HotkeyBridge(QObject):
    triggered = pyqtSignal()


class PipelineWorker(QThread):
    loading_started = pyqtSignal(int, str, str, tuple, float)
    empty_ocr = pyqtSignal(int, str, tuple, float)
    result_ready = pyqtSignal(int, str, str, str, tuple, float, bool)
    error_occurred = pyqtSignal(int, str, str, tuple, float, bool, str)

    def __init__(
        self,
        req_id: int,
        translator: Translator,
        target_lang: str,
        phys_rect: tuple[int, int, int, int],
        dpr: float,
        ocr_text: str | None = None,
    ) -> None:
        super().__init__()
        self._req_id = req_id
        self._translator = translator
        self._target_lang = target_lang
        self._phys_rect = phys_rect
        self._dpr = dpr
        self._ocr_text = ocr_text

    def run(self) -> None:
        is_retranslate = self._ocr_text is not None
        text = self._ocr_text or ""
        try:
            if not is_retranslate:
                time.sleep(0.04)  # wait one frame so DWM removes overlay tint before grab
                text = capture_and_ocr(self._phys_rect, self._dpr)
                if not text:
                    print("[INFO] OCR result: (no text detected)", flush=True)
                    self.empty_ocr.emit(
                        self._req_id, self._target_lang, self._phys_rect, self._dpr
                    )
                    return
                print(f"[INFO] OCR result:\n{text}", flush=True)
                if self._translator.get_cached(text, self._target_lang) is None:
                    self.loading_started.emit(
                        self._req_id,
                        text,
                        self._target_lang,
                        self._phys_rect,
                        self._dpr,
                    )

            translated = self._translator.translate(text, self._target_lang)
            print(f"[INFO] Translated ({self._target_lang}):\n{translated}", flush=True)
            self.result_ready.emit(
                self._req_id,
                text,
                translated,
                self._target_lang,
                self._phys_rect,
                self._dpr,
                is_retranslate,
            )
        except TranslationError as exc:
            print(f"[ERROR] Translation failed ({self._target_lang}): {exc}", flush=True)
            self.error_occurred.emit(
                self._req_id,
                text,
                self._target_lang,
                self._phys_rect,
                self._dpr,
                is_retranslate,
                str(exc),
            )
        except Exception as exc:
            print(
                f"[ERROR] Unexpected worker error:\n{traceback.format_exc()}",
                flush=True,
            )
            self.error_occurred.emit(
                self._req_id,
                text,
                self._target_lang,
                self._phys_rect,
                self._dpr,
                is_retranslate,
                f"Đã xảy ra lỗi xử lý: {exc}",
            )


def load_config() -> dict:
    default = {"hotkey": "alt+shift+s", "target_lang": "vi", "gemini_api_key": ""}
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {**default, **data}
        except Exception:
            pass
    save_config(default)
    return default


def save_config(config: dict) -> None:
    try:
        CONFIG_PATH.write_text(
            json.dumps(config, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except Exception as exc:
        print(f"[WARN] Could not save config.json: {exc}", flush=True)


def _make_tray_icon() -> QIcon:
    for ico_path in (APP_DIR / "app.ico", RESOURCE_DIR / "app.ico"):
        if ico_path.exists():
            icon = QIcon(str(ico_path))
            if not icon.isNull():
                return icon
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(0, 170, 255))
    painter.setPen(QPen(QColor(255, 255, 255), 2))
    painter.drawEllipse(2, 2, 28, 28)
    painter.drawRect(10, 10, 12, 12)
    painter.end()
    return QIcon(pixmap)


def _parse_win_hotkey(hotkey: str) -> tuple[int, int] | None:
    mod_map = {"alt": 0x0001, "ctrl": 0x0002, "control": 0x0002, "shift": 0x0004, "win": 0x0008}
    parts = [p.strip().lower() for p in hotkey.split("+") if p.strip()]
    mods, vk = 0x4000, 0  # MOD_NOREPEAT
    for p in parts:
        if p in mod_map:
            mods |= mod_map[p]
        elif len(p) == 1 and p.isalnum():
            vk = ord(p.upper())
        else:
            return None
    return (mods, vk) if vk else None


def _register_keyboard_fallback(hotkey: str, callback) -> None:
    try:
        keyboard.add_hotkey(hotkey, callback, suppress=False)
        print(f"[INFO] Hotkey {hotkey} registered (keyboard hook)", flush=True)
    except Exception as exc:
        print(f"[ERROR] Keyboard hook failed for {hotkey}: {exc}", flush=True)


def start_hotkey_listener(hotkeys: list[str], bridge: HotkeyBridge) -> None:
    ready = threading.Event()

    def _loop() -> None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        registered_ids: list[int] = []

        for idx, hk in enumerate(hotkeys, start=1):
            parsed = _parse_win_hotkey(hk)
            if parsed is None:
                print(
                    f"[WARN] RegisterHotKey unsupported key format '{hk}', falling back to keyboard hook",
                    flush=True,
                )
                _register_keyboard_fallback(hk, bridge.triggered.emit)
                continue

            mods, vk = parsed
            ctypes.set_last_error(0)
            if user32.RegisterHotKey(None, idx, mods, vk):
                registered_ids.append(idx)
                print(f"[INFO] Hotkey {hk} registered (WinAPI)", flush=True)
            else:
                err = ctypes.get_last_error()
                print(
                    f"[WARN] RegisterHotKey failed for {hk} (error code {err}), falling back to keyboard hook",
                    flush=True,
                )
                _register_keyboard_fallback(hk, bridge.triggered.emit)

        ready.set()
        if not registered_ids:
            return

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:  # WM_HOTKEY
                bridge.triggered.emit()

        for idx in registered_ids:
            user32.UnregisterHotKey(None, idx)

    threading.Thread(target=_loop, daemon=True).start()
    ready.wait(timeout=3.0)


def _collect_hotkeys(config: dict) -> list[str]:
    raw = config.get("hotkeys") or [config.get("hotkey", "alt+shift+s")]
    result: list[str] = []
    for hk in [*raw, "ctrl+alt+z"]:
        if hk and hk.lower() not in [x.lower() for x in result]:
            result.append(hk)
    return result


def main() -> None:
    config = load_config()
    if config.get("target_lang") not in ("vi", "en"):
        config["target_lang"] = "vi"
    hotkeys = _collect_hotkeys(config)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    icon = _make_tray_icon()
    app.setWindowIcon(icon)

    translator = Translator()
    overlay = SnipOverlay()
    popup = ResultPopup(translator=translator)
    workers: list[PipelineWorker] = []
    latest_req = [0]

    def _launch_worker(
        phys_rect: tuple[int, int, int, int],
        dpr: float,
        target_lang: str,
        ocr_text: str | None = None,
    ) -> None:
        latest_req[0] += 1
        worker = PipelineWorker(
            req_id=latest_req[0],
            translator=translator,
            target_lang=target_lang,
            phys_rect=phys_rect,
            dpr=dpr,
            ocr_text=ocr_text,
        )
        workers.append(worker)
        worker.loading_started.connect(_on_loading_started)
        worker.empty_ocr.connect(_on_empty_ocr)
        worker.result_ready.connect(_on_result_ready)
        worker.error_occurred.connect(_on_error_occurred)
        worker.finished.connect(lambda w=worker: workers.remove(w) if w in workers else None)
        worker.start()

    def _on_loading_started(
        req_id: int,
        source_text: str,
        target_lang: str,
        phys_rect: tuple[int, int, int, int],
        dpr: float,
    ) -> None:
        if req_id != latest_req[0]:
            return
        popup.show_loading(source_text, target_lang, phys_rect, dpr)

    def _on_empty_ocr(
        req_id: int,
        target_lang: str,
        phys_rect: tuple[int, int, int, int],
        dpr: float,
    ) -> None:
        if req_id != latest_req[0]:
            return
        popup.show_empty_ocr(target_lang, phys_rect, dpr)

    def _on_result_ready(
        req_id: int,
        source_text: str,
        translated_text: str,
        target_lang: str,
        phys_rect: tuple[int, int, int, int],
        dpr: float,
        is_retranslate: bool,
    ) -> None:
        if req_id != latest_req[0]:
            return
        popup.show_result(
            source_text=source_text,
            translated_text=translated_text,
            target_lang=target_lang,
            phys_rect=phys_rect,
            dpr=dpr,
            reposition=not is_retranslate and not popup.isVisible(),
        )

    def _on_error_occurred(
        req_id: int,
        source_text: str,
        failed_lang: str,
        phys_rect: tuple[int, int, int, int],
        dpr: float,
        is_retranslate: bool,
        detail: str,
    ) -> None:
        if req_id != latest_req[0]:
            return
        popup.show_error(
            source_text=source_text,
            failed_lang=failed_lang,
            phys_rect=phys_rect,
            dpr=dpr,
            is_retranslate=is_retranslate,
            detail=detail,
        )

    def _on_region_selected(rect: tuple[int, int, int, int], dpr: float) -> None:
        print(f"[INFO] Region selected: {rect} (dpr={dpr})", flush=True)
        _launch_worker(rect, dpr, target_lang=config["target_lang"], ocr_text=None)

    overlay.region_selected.connect(_on_region_selected)

    def _trigger_overlay() -> None:
        print("[INFO] Overlay triggered", flush=True)
        if popup.isVisible():
            popup.hide()
            QApplication.processEvents()
        if not overlay.isVisible():
            overlay.open()

    bridge = HotkeyBridge()
    bridge.triggered.connect(_trigger_overlay, Qt.ConnectionType.QueuedConnection)
    start_hotkey_listener(hotkeys, bridge)

    tray = QSystemTrayIcon(icon, app)
    tray.setToolTip(f"Screen Snip Translator ({', '.join(hotkeys)})")
    menu = QMenu()

    snip_action = menu.addAction("Quét dịch ngay")
    snip_action.triggered.connect(_trigger_overlay)
    menu.addSeparator()

    lang_group = QActionGroup(menu)
    lang_group.setExclusive(True)
    vi_action = menu.addAction("Target: Tiếng Việt (VI)")
    vi_action.setCheckable(True)
    en_action = menu.addAction("Target: Tiếng Anh (EN)")
    en_action.setCheckable(True)
    lang_group.addAction(vi_action)
    lang_group.addAction(en_action)

    def _sync_lang_actions() -> None:
        vi_action.setChecked(config["target_lang"] == "vi")
        en_action.setChecked(config["target_lang"] == "en")

    def _persist_lang(lang: str) -> None:
        if config.get("target_lang") != lang:
            latest_cfg = load_config()
            latest_cfg["target_lang"] = lang
            config.update(latest_cfg)
            save_config(config)
            print(f"[INFO] Target language set to: {lang}", flush=True)
        _sync_lang_actions()

    def _on_popup_lang_switched(lang: str, need_translate: bool) -> None:
        _persist_lang(lang)
        if need_translate and popup.source_text:
            _launch_worker(
                popup.anchor_rect, popup.dpr, target_lang=lang, ocr_text=popup.source_text
            )

    def _on_tray_lang_selected(lang: str) -> None:
        _persist_lang(lang)
        if popup.isVisible() and popup.source_text:
            popup._on_switch_lang(lang)

    _sync_lang_actions()
    vi_action.triggered.connect(lambda: _on_tray_lang_selected("vi"))
    en_action.triggered.connect(lambda: _on_tray_lang_selected("en"))
    popup.lang_switched.connect(_on_popup_lang_switched)

    menu.addSeparator()
    quit_action = menu.addAction("Quit")
    quit_action.triggered.connect(lambda: (keyboard.unhook_all(), app.quit()))

    tray.setContextMenu(menu)
    tray.setVisible(True)
    tray.showMessage(
        "Screen Snip Translator",
        f"App đã chạy! Bấm Alt+Shift+S để dịch sang {config['target_lang'].upper()}.",
        QSystemTrayIcon.MessageIcon.Information,
        2000,
    )
    print("[INFO] Tray icon ready", flush=True)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
