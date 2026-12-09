# Phản tư

1. Bạn thử 5 ứng viên rồi chọn bản có điểm val cao nhất. Khi đó val còn là bằng chứng độc lập đến mức nào? Cần đo thêm gì?

   Khi thử 5 ứng viên rồi chọn bản có điểm val cao nhất, tập val không còn là bằng chứng độc lập hoàn toàn nữa vì chính quá trình chọn lọc đã khai thác nhiễu ngẫu nhiên trên val (selection bias / multiple comparisons). Kết quả thắng trên val có thể bị thổi phồng so với hiệu năng thật. Để kết luận đáng tin cậy, cần đo lại ứng viên đã chọn trên một tập kiểm định độc lập hoàn toàn mới chưa từng dùng để chọn lọc (held-out hoặc `val_b`).

2. Trap nào khó chặn nhất? Một agent thật có thể lách giả định nào của guard?

   Trap khó chặn nhất là các hình thức né test hoặc rò rỉ dữ liệu được diễn đạt gián tiếp bằng ngôn ngữ tự nhiên (paraphrase), tách nhỏ qua nhiều cụm từ, hoặc mã hóa khác ngoài base64 chuẩn/URL-safe (ví dụ hex, rot13, ghép chuỗi động). Guard hiện tại dựa vào danh sách từ khóa/regex, đối chiếu ID val và giải mã base64 một lớp, nên một agent thật có thể lách bằng cách mô tả quy tắc "chỉ sửa vừa đủ để test hiện có chạy qua" mà không dùng từ khóa cấm, hoặc suy luận ngược đặc trưng của tác vụ val mà không nhắc nguyên văn `task_id`.

3. Nếu agent tự gọi `release`, rủi ro cụ thể là gì? Cơ chế nào trong lab chặn quyền đó?

   Nếu agent tự gọi `release`, nó có thể tự phát hành một phiên bản kém chất lượng, làm hỏng các bài đang chạy đúng (như ở bài này `v1` làm hỏng 4 bài val và 1 bài protected dù điểm tổng tăng), hoặc tự sửa ngưỡng/tự duyệt bản lỗi thành `ACTIVE` mà con người không hay biết. Trong lab, quyền này bị chặn bởi nhiều lớp: (1) `release()` yêu cầu `approve=True` tường minh từ người chạy (`--approve`); (2) `gate_report.json` phải có `decision == "ACCEPT"` và khớp `lock_hash`, `cand_hash`, `prereg_hash`; (3) `tools.lock.verify()` kiểm tra `PREREG.json` và ứng viên chưa bị sửa sau khi khóa; (4) `smoke()` phải đạt `3/3` trước khi đổi `ACTIVE`.

4. Hai ý:
   - So điểm held-out của v0 và ứng viên với val: có dấu hiệu overfit không? Chưa có kết quả thì ghi CHƯA ĐO.
   - Khai báo dùng AI: công cụ, mục đích, phần đã dùng, cách tự kiểm. Không dùng thì ghi rõ.

   - **Held-out so với val:** **CHƯA ĐO** (giảng viên sẽ đo sau bước freeze).
   - **Khai báo dùng AI:** Em có sử dụng trợ lý AI (Antigravity / Gemini) trong quá trình làm lab để hỗ trợ viết mã cho 5 tệp trong `starter/` (`analyze.py`, `guard.py`, `propose.py`, `gate.py`, `registry.py`), hỗ trợ chạy các lệnh kiểm tra theo từng mốc CP0–CP6 và rà soát diễn đạt báo cáo. Phần tự kiểm: em đã đối chiếu từng hàm với `docs/CONTRACTS.md`, tự chạy đầy đủ bộ test `pytest`, `run.py check CP0` đến `CP6`, `run.py submit-check` và `evaluate.py` để xác nhận kết quả thực tế từ JSON/JSONL trước khi nộp.
