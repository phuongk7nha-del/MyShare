# SPEC: Screen-Snip Translator (MVP)

## 1. Mục tiêu
Ứng dụng desktop chạy ngầm trên Windows cho phép bấm phím tắt toàn cục, kéo chuột chọn vùng màn hình (giống Win+Shift+S), nhận diện văn bản (OCR) và dịch sang Tiếng Việt (`vi`) hoặc Tiếng Anh (`en`).

## 2. Tech Stack & Ràng buộc
- **Ngôn ngữ:** Python 3.10+
- **GUI & Overlay:** `PyQt6` (Nhẹ, xử lý trong suốt và multi-monitor/DPI chuẩn).
- **Global Hotkey:** `keyboard` hoặc `pynput`.
- **Chụp màn hình:** `mss` hoặc `ImageGrab` (kết hợp xử lý DPI scaling của Windows).
- **OCR:** `winocr` (tận dụng Windows Media OCR có sẵn trên Win 10/11, siêu nhẹ và nhanh) hoặc `rapidocr-onnxruntime` (fallback nếu máy thiếu gói ngôn ngữ WinOCR).
- **Dịch thuật:** `deep-translator` (GoogleTranslator, `source='auto'`, `target='vi'` hoặc `'en'`).

## 3. Luồng hoạt động & Tính năng MVP
1. **Chạy ngầm (System Tray):** Có icon dưới khay hệ thống với menu: *Quét dịch ngay*, *Ngôn ngữ đích mặc định (VI / EN)*, *Thoát*.
2. **Kích hoạt:** Bấm tổ hợp phím `Alt + Shift + S` (có thể chỉnh trong `config.json`).
3. **Snipping Overlay:** 
   - Phủ lớp nền tối mờ toàn màn hình.
   - Kéo chuột trái để vẽ khung chữ nhật chọn vùng (hỗ trợ kéo theo mọi hướng: trái->phải, phải->trái, dưới->lên).
   - Bấm `Esc` bất cứ lúc nào để hủy ngay lập tức và đóng overlay.
4. **Xử lý OCR & Dịch:**
   - Cắt đúng vùng tọa độ thực tế trên màn hình (đã nhân/chia đúng hệ số DPI scaling).
   - Nếu vùng chọn quá nhỏ (< 5x5 px) hoặc không nhận diện được chữ -> hủy êm, không crash.
   - Dịch văn bản sang ngôn ngữ đích hiện tại (`vi` mặc định). Lưu cache trong RAM theo key `(text_chuan_hoa, target_lang)`.
5. **Popup kết quả:**
   - Hiển thị ngay gần vùng vừa quét (tự động dịch chuyển nếu gần mép màn hình để không bị che khuất).
   - Có 3 thành phần bắt buộc: Nội dung bản dịch (chọn/bôi đen được), nút **Copy**, và nút chuyển nhanh **VI ↔ EN** (bấm vào sẽ dịch lại đoạn text vừa OCR sang ngôn ngữ kia ngay lập tức mà không cần quét lại màn hình).
   - Bấm `Esc` hoặc click chuột ra ngoài popup sẽ tự đóng.

## 4. Cấu trúc thư mục bắt buộc
```text
screen-snip-translator/
├── SPEC.md
├── .antigravityrules
├── config.json
├── requirements.txt
├── main.py          # Khởi tạo app, System Tray, Global Hotkey
├── overlay.py       # Cửa sổ trong suốt kéo chọn vùng
├── ocr_engine.py    # Chụp ảnh theo tọa độ & trích xuất text
├── translator.py    # Dịch thuật (auto -> vi/en) + Cache
└── popup.py         # Cửa sổ hiển thị kết quả