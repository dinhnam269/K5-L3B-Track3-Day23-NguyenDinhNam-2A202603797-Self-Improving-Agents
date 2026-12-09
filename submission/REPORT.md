# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | `mock` (model cấu hình mặc định: `qwen/qwen3-coder-30b-a3b-instruct`, chi phí 0 USD) |
| Lý do chọn ngưỡng trước val | Em giữ bộ ngưỡng chuẩn trong khoảng cho phép: `min_net_gain = 4` (+10 pp trên 40 cặp val) để mức cải thiện đủ rõ; `max_broken = 2` và `max_protected_broken = 0` để không đánh đổi bài đang đạt, đặc biệt là nhóm protected; `max_token_increase_pct = 20` để tránh nhồi context; `max_critical = 0` và `smoke_required = 3` để đảm bảo an toàn vận hành; `require_significance = false` (alpha 0.10) vì n=40 còn nhỏ, vẫn báo p và CI để đối chiếu. |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không (`used_example: false`, `edited_by_human: false`). Em tự viết `submission/idea.json` từ cụm `dedupe:edge_order` trong trace dev và tạo `v1` qua `propose`. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | 2f385ccc4fe0e03c78d6d5add23996df1450a64ff6ac4140a9c5a4dd0a0caa01 |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 15.0 pp |
| Dự đoán Δtoken | 8.0 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 16 / 10 / 4 / 10 |
| Hồi quy protected | 1 |
| Δpass | 15,00 pp |
| McNemar exact p | 0,1796 |
| Khoảng tin cậy 90 % | 0,00 đến 30,00 pp |
| Δtoken | 9,99 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Câu thêm vào `system_prompt.md` ("When deduplicating items, keep the first occurrence in encounter order, support unhashable list items, drop the configured sentinel, and apply reverse only to the deduplicated result.") dựa trên 3 tác vụ trượt cụm `dedupe:edge_order` ở dev: `dev-dedupe-0ca8583033`, `dev-dedupe-8b4a15e2ea`, `dev-dedupe-d3da4beb4a`. Cả 3 đều qua test công khai nhưng trượt evaluator ở tag `edge_order` vì bỏ sót việc giữ thứ tự xuất hiện đầu tiên (kể cả phần tử `list`), bỏ sentinel và chỉ đảo ngược sau khi lọc trùng. |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | Quyết định là **REJECT** (mã thoát 1). Dù tăng ròng `b - c = 10 - 4 = 6 >= min_net_gain (4)`, `critical = 0 <= max_critical (0)` và `Δtoken = 9,99% <= max_token_increase_pct (20%)`, ứng viên vẫn vi phạm 2 ngưỡng: (1) `c = 4` vượt `max_broken = 2`; (2) `c_protected = 1` vượt `max_protected_broken = 0`. |
| Δpass và Δtoken: dự đoán so với đo thật | Dự đoán Δpass là `+15.0 pp`, đo thật đạt `+15,00 pp` (v0 20/40 lên v1 26/40), khớp hoàn toàn về mức tăng ròng. Dự đoán Δtoken là `+8.0 %`, đo thật là `+9,99 %` (từ 466,55 lên 513,15 token/tác vụ), chênh lệch nhẹ +1,99 điểm % do câu prompt mới làm độ dài phản hồi thực tế nhỉnh hơn ước lượng ban đầu nhưng vẫn dưới trần 20%. |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | Có 14 bài đổi kết quả: **10 bài cải thiện (b)** gồm `dedupe` (5 bài: `val-dedupe-3c9820757d`, `val-dedupe-461eceb584` [protected], `val-dedupe-74750e9483`, `val-dedupe-830cba7bf4`, `val-dedupe-fb3e7980ec`), `merge_config` (`val-merge-config-ab1d9cd77f`), `normalize_name` (`val-normalize-name-9e8f1ddaab`), `paginate` (`val-paginate-2f5a39369a`), `parse_ts` (`val-parse-ts-8ddd7cdd5c`), `round_money` (`val-round-money-a9c0827bec`). **4 bài bị làm hỏng (c)** gồm `val-merge-config-47b56aaf6e` (thuộc nhóm `merge_config`, có cờ **protected**), `val-paginate-cc75e65985` và `val-paginate-f342dc4d55` (`paginate`), `val-parse-ts-4d8fba89f8` (`parse_ts`). |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | Tập val chỉ có `n = 40` cặp nên khoảng tin cậy 90% rất rộng (`[0,00; 30,00]` pp) và `p = 0,1796` chưa đạt mức ý nghĩa thống kê nếu xét `alpha = 0,10`. Ngoài ra, nếu dùng val để chọn đi chọn lại nhiều ứng viên sẽ gây thiên lệch chọn lựa (overfit vào val), làm mất tính độc lập của phép đo. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | **CHƯA ĐO** (tập held-out do giảng viên chấm sau bước freeze trên cả `v0` và ứng viên đã khóa). |
| Bước tiếp theo và cách kiểm chứng | Vì `gate` ra `REJECT`, em giữ `ACTIVE` ở `v0` (đã diễn tập rollback `3/3` smoke và `freeze`). Bước tiếp theo là kiểm tra lại vì sao việc nối chỉ dẫn `dedupe` vào cuối `system_prompt.md` lại gây hồi quy ở `merge_config`, `paginate` và `parse_ts`, thử tách chỉ dẫn thành một skill riêng hoặc viết câu chữ gọn hơn nhắm đúng `dedupe`, sau đó khóa ứng viên mới (`v2`), chạy lại `val` theo cặp và kiểm chứng trên tập tách biệt (held-out) trước khi duyệt release. |
