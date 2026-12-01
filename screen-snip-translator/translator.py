"""Dịch văn bản giữ cấu trúc đoạn (Gemini ngữ cảnh -> GoogleTranslator -> MyMemory -> GoogleGTX) kèm cache."""

import json
import os
from pathlib import Path
import re
import sys
import threading
import time
from deep_translator import GoogleTranslator, MyMemoryTranslator
import requests

APP_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)
CACHE_PATH = APP_DIR / "cache.json"
CONFIG_PATH = APP_DIR / "config.json"
MAX_TEXT_LEN = 2500
MAX_CACHE_ITEMS = 500


class TranslationError(Exception):
    """Ngoại lệ khi tất cả các tầng dịch đều thất bại."""


def split_paragraphs(raw_text: str) -> list[str]:
    text = (raw_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []
    blocks = re.split(r"\n\s*\n", text)
    paragraphs: list[str] = []
    for block in blocks:
        lines = [" ".join(ln.split()) for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        cur = lines[0]
        for ln in lines[1:]:
            is_bullet = ln.startswith(("•", "- ", "* ", "– ", "— ")) or (
                len(ln) > 2 and ln[0].isdigit() and ln[1] in ".)"
            )
            if is_bullet:
                paragraphs.append(cur)
                cur = ln
            else:
                cur = f"{cur} {ln}"
        paragraphs.append(cur)
    return paragraphs


def normalize_text(raw_text: str) -> str:
    joined = "\n\n".join(split_paragraphs(raw_text))
    if len(joined) > MAX_TEXT_LEN:
        cut = joined[:MAX_TEXT_LEN]
        last_space = cut.rfind(" ")
        joined = (cut[:last_space] if last_space > MAX_TEXT_LEN - 120 else cut).rstrip()
    return joined


def _norm_lang(target_lang: str) -> str:
    lang = (target_lang or "vi").lower().strip()
    return lang if lang in ("vi", "en") else "vi"


def _pack_batches(paragraphs: list[str], limit: int = 450) -> list[str]:
    batches: list[str] = []
    cur = ""
    for para in paragraphs:
        if len(para) > limit:
            if cur:
                batches.append(cur)
                cur = ""
            words = para.split(" ")
            chunk = ""
            for w in words:
                nxt = f"{chunk} {w}".strip() if chunk else w
                if len(nxt) <= limit:
                    chunk = nxt
                else:
                    if chunk:
                        batches.append(chunk)
                    chunk = w[:limit]
            if chunk:
                batches.append(chunk)
            continue

        candidate = f"{cur}\n\n{para}" if cur else para
        if len(candidate) <= limit:
            cur = candidate
        else:
            batches.append(cur)
            cur = para
    if cur:
        batches.append(cur)
    return batches


class Translator:
    def __init__(
        self,
        cache_path: Path = CACHE_PATH,
        config_path: Path = CONFIG_PATH,
    ) -> None:
        self._cache_path = cache_path
        self._config_path = config_path
        # Key: (normalized_text, target_lang, mode)
        self._cache: dict[tuple[str, str, str], str] = {}
        self._lock = threading.Lock()
        self._disabled_gemini_keys: set[str] = set()
        self._google_cooldown_until: float = 0.0
        self._load_disk_cache()

    def _get_gemini_settings(self) -> tuple[str, str]:
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        model = "gemini-2.5-flash"
        if self._config_path.exists():
            try:
                cfg = json.loads(self._config_path.read_text(encoding="utf-8"))
                if not api_key:
                    api_key = str(cfg.get("gemini_api_key", "")).strip()
                if cfg.get("gemini_model"):
                    model = str(cfg["gemini_model"]).strip()
            except Exception:
                pass

        if not api_key or api_key.upper().startswith(("DAN_API_KEY", "YOUR_API_KEY", "PASTE_")):
            return "", model
        if api_key in self._disabled_gemini_keys:
            return "", model
        if not api_key.startswith(("AIza", "AQ.")):
            print("[WARN] Invalid gemini_api_key format, skipping Gemini for this session.", flush=True)
            self._disabled_gemini_keys.add(api_key)
            return "", model
        return api_key, model

    def current_mode(self) -> str:
        api_key, _ = self._get_gemini_settings()
        return "context" if api_key else "standard"

    def _load_disk_cache(self) -> None:
        if not self._cache_path.exists():
            return
        try:
            raw = json.loads(self._cache_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if not isinstance(v, str) or not v.strip():
                        continue
                    parts = k.split("::", 2)
                    if len(parts) == 3:
                        mode, lang, text = parts
                        self._cache[(text, lang, mode)] = v
                    elif len(parts) == 2:
                        lang, text = parts
                        self._cache[(text, lang, "standard")] = v
        except Exception as exc:
            print(f"[WARN] Could not load cache.json: {exc}", flush=True)

    def _save_disk_cache(self) -> None:
        try:
            data = {
                f"{mode}::{lang}::{text}": val
                for (text, lang, mode), val in self._cache.items()
            }
            self._cache_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except Exception as exc:
            print(f"[WARN] Could not save cache.json: {exc}", flush=True)

    def get_cached(
        self, raw_text: str, target_lang: str, mode: str | None = None
    ) -> str | None:
        cleaned = normalize_text(raw_text)
        if not cleaned:
            return None
        lang = _norm_lang(target_lang)
        active_mode = mode or self.current_mode()
        with self._lock:
            hit = self._cache.get((cleaned, lang, active_mode))
            if hit is None and active_mode == "standard":
                hit = self._cache.get((cleaned, lang, "context"))
            return hit

    def _put_cache(self, cleaned: str, lang: str, mode: str, result: str) -> None:
        with self._lock:
            if len(self._cache) >= MAX_CACHE_ITEMS:
                self._cache.pop(next(iter(self._cache)))
            self._cache[(cleaned, lang, mode)] = result
            self._save_disk_cache()

    def _try_gemini(self, cleaned: str, lang: str, api_key: str, model: str) -> str:
        lang_label = "Tiếng Việt" if lang == "vi" else "Tiếng Anh (English)"
        prompt = (
            f"Hãy dịch văn bản sau sang {lang_label} một cách tự nhiên, mượt mà, "
            "đúng sắc thái ngữ cảnh (kỹ thuật, học thuật, tin tức hoặc đời sống). "
            "Giữ nguyên cấu trúc các đoạn văn (cách nhau bởi dòng trống \\n\\n). "
            "Chỉ trả về đúng nội dung bản dịch, tuyệt đối không giải thích hay thêm lời bình.\n\n"
            f"{cleaned}"
        )
        if api_key.startswith("AQ."):
            url = f"https://aiplatform.googleapis.com/v1/publishers/google/models/{model}:generateContent"
            headers = {"Content-Type": "application/json"}
            params = {"key": api_key}
        else:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
            params = None

        resp = requests.post(
            url,
            params=params,
            headers=headers,
            json={
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.2},
            },
            timeout=10,
        )
        if resp.status_code in (400, 401, 403):
            self._disabled_gemini_keys.add(api_key)
            print(
                f"[WARN] Gemini key rejected with HTTP {resp.status_code}; disabling Gemini for this key in current session.",
                flush=True,
            )
            resp.raise_for_status()
        resp.raise_for_status()
        data = resp.json()
        candidates = data.get("candidates") or []
        parts = (candidates[0].get("content") or {}).get("parts") if candidates else None
        out = "".join(p.get("text", "") for p in (parts or [])).strip()
        if not out:
            raise TranslationError("Gemini returned empty text")
        return "\n\n".join(split_paragraphs(out)) or out

    def _translate_google_one(self, batch: str, lang: str) -> str:
        delays = (0.5, 1.0)
        last_exc: Exception | None = None
        for attempt in range(len(delays) + 1):
            try:
                out = (
                    GoogleTranslator(source="auto", target=lang).translate(batch) or ""
                ).strip()
                if out:
                    return out
            except Exception as exc:
                last_exc = exc
                msg = str(exc).lower()
                print(
                    f"[WARN] GoogleTranslator attempt {attempt + 1} failed ({lang}): {exc}",
                    flush=True,
                )
                if "too many requests" in msg or "429" in msg:
                    self._google_cooldown_until = time.monotonic() + 180.0
                    break
                if attempt < len(delays):
                    time.sleep(delays[attempt])
        raise TranslationError(str(last_exc or "GoogleTranslator empty response"))

    def _try_google(self, paragraphs: list[str], lang: str) -> str:
        if time.monotonic() < self._google_cooldown_until:
            raise TranslationError("GoogleTranslator in 429 cooldown")
        batches = _pack_batches(paragraphs, 1200)
        return "\n\n".join(self._translate_google_one(b, lang) for b in batches)

    def _try_mymemory(self, paragraphs: list[str], lang: str) -> str:
        mm_target = "vi-VN" if lang == "vi" else "en-US"
        mm = MyMemoryTranslator(source="auto", target=mm_target)
        mm._source = "Autodetect"
        out_batches: list[str] = []
        for batch in _pack_batches(paragraphs, 450):
            part = (mm.translate(batch) or "").strip()
            if (
                not part
                or "MYMEMORY WARNING" in part.upper()
                or "INVALID SOURCE LANGUAGE" in part.upper()
            ):
                raise TranslationError(f"MyMemory rejected batch: {part}")
            out_batches.append("\n\n".join(split_paragraphs(part)) or part)
        return "\n\n".join(out_batches)

    def _try_google_gtx(self, cleaned: str, lang: str) -> str:
        resp = requests.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "auto", "tl": lang, "dt": "t", "q": cleaned},
            timeout=8,
        )
        resp.raise_for_status()
        data = resp.json()
        raw = "".join(seg[0] for seg in (data[0] or []) if seg and seg[0]).strip()
        if not raw:
            raise TranslationError("Empty gtx response")
        return "\n\n".join(split_paragraphs(raw)) or raw

    def translate(self, text: str, target_lang: str = "vi") -> str:
        cleaned = normalize_text(text)
        if not cleaned:
            return ""
        lang = _norm_lang(target_lang)
        paragraphs = split_paragraphs(cleaned)

        api_key, model = self._get_gemini_settings()
        desired_mode = "context" if api_key else "standard"

        cached = self.get_cached(cleaned, lang, mode=desired_mode)
        if cached is not None:
            return cached

        if api_key:
            try:
                result = self._try_gemini(cleaned, lang, api_key, model)
                if result:
                    self._put_cache(cleaned, lang, "context", result)
                    return result
            except Exception as exc:
                print(f"[WARN] Gemini contextual translation failed ({lang}): {exc}", flush=True)

        std_cached = self.get_cached(cleaned, lang, mode="standard")
        if std_cached is not None:
            return std_cached

        result = ""
        for provider_name, fn in (
            ("GoogleTranslator", lambda: self._try_google(paragraphs, lang)),
            ("MyMemoryTranslator", lambda: self._try_mymemory(paragraphs, lang)),
            ("GoogleGTX", lambda: self._try_google_gtx(cleaned, lang)),
        ):
            try:
                result = fn()
                if result:
                    break
            except Exception as exc:
                print(f"[WARN] {provider_name} fallback failed ({lang}): {exc}", flush=True)

        if not result:
            raise TranslationError(
                "Máy chủ dịch đang quá tải hoặc mất mạng. Vui lòng thử lại sau vài giây."
            )

        self._put_cache(cleaned, lang, "standard", result)
        return result
