Markdown
# WORKSPACE RULES FOR ANTIGRAVITY

1. **Tư duy Lazy Senior Dev (Skill `ponytail`):** 
   - Luôn áp dụng nguyên tắc YAGNI. Viết giải pháp ngắn gọn, ít dòng code nhất nhưng giải quyết triệt để vấn đề.
   - Không tự ý thêm database, logging phức tạp, hay các thư viện nặng ngoài danh sách trong `SPEC.md`.
2. **Tuân thủ từng chặng:**
   - Chỉ thực hiện đúng phạm vi được giao trong prompt hiện tại. Không tự ý code trước các module của chặng sau.
3. **An toàn trạng thái Windows (Chống kẹt UI):**
   - Mọi cửa sổ Overlay toàn màn hình BẮT BUỘC phải có cơ chế thoát khẩn cấp bằng phím `Esc` và luôn đặt `WindowStaysOnTopHint`.
   - Mọi luồng gọi mạng (dịch thuật) hoặc OCR nặng phải chạy bất đồng bộ (QThread/Worker) hoặc có timeout rõ ràng để không làm treo giao diện PyQt6.
4. **Chuẩn hóa tọa độ DPI:**
   - Khi truyền tọa độ từ PyQt6 sang thư viện chụp ảnh, luôn đồng bộ hóa hệ số `devicePixelRatio()` của màn hình để tránh lệch vùng cắt.
5. **Quy trình kiểm thử:**
   - Sau khi hoàn thành mỗi module, cung cấp lệnh chạy test ngắn gọn để người dùng kiểm tra ngay trên terminal.