# Learning path: Code HappyNest (bảo vệ khóa luận)

**Finish line:** Buổi bảo vệ thử 15 câu: nói kiến trúc trong 2 phút, lần theo GP-0005 qua mọi chặng (chỉ đúng file/hàm), trả lời "vì sao chọn X" và "giới hạn là gì".
**Running example:** Bạn là PM của HappyBot. Review Google Play **GP-0005** (1 sao): *"Tôi gõ số điện thoại 0901234567 vào chat thì bot cứ lặp lại câu trả lời vô tận. Annoying!"* — có PII, trộn Việt–Anh, là lỗi thật của sản phẩm AI. Mọi bài đi theo đúng dòng này (`docs/feedback-mock/google-play-reviews.csv`).
**Time:** 8 bài × ~30 phút + checkpoint ≈ 4,5 giờ, trong 1 ngày.

## Stage 1: Bản đồ. Biết mọi thứ nằm ở đâu

| # | Lesson | After this, you can… | Uses | Leads to | Status |
|---|---|---|---|---|---|
| 1 | Kiến trúc trong 2 phút | Nói kiến trúc HappyNest trong 2 phút: 4 khối, 3 chặng, 3 cổng duyệt | already known: HappyNest làm gì | 2–8 | ▶ next |
| 2 | GP-0005 nằm ở đâu trong DB | Chỉ ra GP-0005 nằm ở cột nào của bảng `feedback` sau mỗi chặng | 1 | 3–7 | |

**Checkpoint:** Không nhìn ghi chú: vẽ 4 khối + bảng `feedback` và 5 bảng nối với nó.

## Stage 2: LISTEN. Từ file CSV tới dữ liệu đã hiểu

| # | Lesson | After this, you can… | Uses | Leads to | Status |
|---|---|---|---|---|---|
| 3 | Nhập file & che PII | Giải thích GP-0005 đi từ CSV vào DB và số điện thoại bị che ở đâu | 1, 2 | 4 | |
| 4 | Gắn nhãn & embedding | Giải thích analysis run gắn nhãn + vector cho GP-0005, và xử lý khi LLM trả JSON sai | 3 | 5, 6 | |
| 5 | Gom cụm & xu hướng | Giải thích vì sao GP-0005 rơi vào một cụm (HDBSCAN) và vì sao có lúc 100% noise | 4 | 6 | |

**Checkpoint:** Lần theo GP-0005 từ CSV tới `cluster_id`, nói file + hàm ở mỗi bước.

## Stage 3: UNDERSTAND & ACT. Agent làm việc

| # | Lesson | After this, you can… | Uses | Leads to | Status |
|---|---|---|---|---|---|
| 6 | Agent UNDERSTAND | Giải thích vòng planner → tool → evaluator, giới hạn ngân sách, và Gate G2 dừng/chạy tiếp | 2, 5 | 7 | |
| 7 | ACT & ma trận ưu tiên | Giải thích insight thành action, cách tính điểm ưu tiên và Gate G3 | 6 | 8 | |

**Checkpoint:** Kể trọn vòng cụm → insight → action cho vấn đề "bot lặp câu trả lời".

## Stage 4: Giao diện & bảo vệ

| # | Lesson | After this, you can… | Uses | Leads to | Status |
|---|---|---|---|---|---|
| 8 | Từ màn hình tới bảng DB | Lần ngược bất kỳ màn hình nào tới hook → endpoint → bảng DB | 1, 3, 6 | finish | |

**Final checkpoint:** Bảo vệ thử 15 câu (trộn bài 1–8 + `docs/decisions.md`).

## Cách dùng
- Mở [index.html](index.html), học lần lượt bài 1 → 8. Tra nhanh bằng [phao-bao-ve.html](reference/phao-bao-ve.html).
- File bài nằm ở `lessons/`; mỗi bài có phần "Câu hỏi hội đồng" ở cuối để luyện nói.

## Changes
- 2026-12-01: Nén còn 8 bài vì buổi bảo vệ là ngày mai; không dạy kiến thức nền chung, mỗi bài kèm "câu hỏi hội đồng".
- 2026-12-02: Đã dựng đủ bài 2–8, trang mục lục `index.html` và bản phao `reference/phao-bao-ve.html`. Số liệu đã đối chiếu với code và decisions.md; chỗ chưa có số đo được ghi là giới hạn.
