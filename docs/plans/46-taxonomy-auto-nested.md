# Taxonomy tự chạy sau import + cây cha → con — plan 46

> Thực thi INLINE, không thêm thư viện. Có MỘT migration Alembic (`0025`, bảng mới `taxonomy_jobs`). Không commit khi owner chưa bảo.

**Goal:** (1) Nhập dữ liệu xong thì AI tự sinh đề xuất taxonomy ở chế độ nền, FE thấy trạng thái đang chạy/xong ngay sau import. (2) Đề xuất có chiều sâu thật: chủ đề CHA sinh từ mẫu chung, rồi TỪNG cha được đọc thêm phản hồi của riêng nó để sinh chủ đề CON.

## Hiện trạng (đọc code 2026-12-03)

- `taxonomies.parent_id` đã có từ đầu; `apply_proposal` dựng cây theo `parent` = name; FE `groupProposalTree`/`groupTaxonomyTree` đã vẽ 2 cấp → **không cần đổi bảng `taxonomies`**.
- `generate_proposal` (prompt v5) gọi GPT **một lần** với 30 mẫu phân tầng, xin luôn cả cây. Prompt ghi "mỗi gốc 0–5 con, chỉ thêm khi đủ bằng chứng" → với 30 mẫu chia 5–6 gốc, mỗi gốc chỉ ~5 mẫu nên model gần như không dám sinh con. DB dev xác nhận: đa số sản phẩm có 5–14 gốc, 0–2 con.
- Proposal STATELESS: FE giữ trong `useState`, mất khi rời trang → không thể chạy nền sau import.
- Import chạy trong `BackgroundTasks` (`execute_import_background`), FE poll `GET /api/imports/{id}`.

## Quyết định

| Vấn đề | Cách làm | Lý do |
|---|---|---|
| Cổng duyệt | Tự chạy = tự **sinh đề xuất** (bản nháp). Áp dụng vẫn do người bấm (`/apply`). | Giữ nguyên tắc "AI không bao giờ gọi apply" (plan 31). |
| Lưu bản nháp + trạng thái | Bảng mới `taxonomy_jobs` (migration `0025`): `status` running/completed/failed, `trigger` import/manual, `import_id`, `proposal` JSONB, `stats` JSONB, `review_status` (null = chờ duyệt / applied / dismissed / superseded). | Bản nháp sống qua F5, FE importer và trang Chủ đề cùng đọc một nguồn. |
| Không chạy trùng | Partial unique index `(product_id) WHERE status='running'` + kiểm tra trước khi tạo; job `running` quá 15 phút coi là treo → đánh `failed` rồi mới cho job mới. | Chặn cả race hai import kết thúc cùng lúc; server chết giữa chừng không khoá sản phẩm mãi. |
| Kích hoạt | Cuối `execute_import_background`, nếu import `imported` > 0 dòng và `TAXONOMY_AUTO_GENERATE_AFTER_IMPORT` (mặc định bật) → tạo job + chạy ngay trong cùng luồng nền. Lỗi taxonomy không ảnh hưởng import. | Request import đã trả 202 từ trước — không chặn. |
| Sinh cha | Lượt 1 (`TaxonomyRootsOut`): 30 mẫu phân tầng (giữ `_stratified_samples`), mỗi mẫu có id `s1..sN`. Model trả 3–7 chủ đề cha + `keywords` (VI/EN) + `sample_ids` thuộc về cha đó. Cha trùng tên cha đang có → tái dùng. | Cha cần độ phủ rộng — mẫu phân tầng theo thời gian đã tốt cho việc này. |
| Gom căn cứ cho từng cha | Mẫu lượt 1 đã gán + quét toàn corpus (≤1000 văn bản đã gộp trùng, đã ẩn danh) theo `keywords` (bỏ dấu + casefold, khớp chuỗi con, từ khoá < 3 ký tự bỏ qua), xếp theo số từ khoá khớp → tối đa 25 phản hồi/cha. Không dùng embedding. | Sau import chưa có embedding (chỉ có sau Analysis); quét Python trên ≤1000 dòng là tức thì, không tốn LLM, test được. |
| Sinh con | Lượt 2, mỗi cha một call (`TaxonomyChildrenOut`, song song tối đa 4): đưa cha + các cha anh em + con đang có + căn cứ → 2–6 con, mỗi con kèm `evidence_ids`. Cha < 3 căn cứ thì bỏ qua (không gọi LLM). | Đúng ý owner: dự đoán con theo từng cha với dữ liệu của chính cha đó. |
| Guard chương trình | Bỏ con trùng tên cha / trùng cha khác / trùng con khác; bỏ con < 2 `evidence_ids` hợp lệ; tối đa 6 con/cha. | Model nhỏ hay vi phạm prompt (bằng chứng plan 34). |
| Hợp đồng proposal | Vẫn `TaxonomyProposalOut` phẳng (`parent` = name) → `/apply`, FE review không đổi. Số căn cứ + cờ "đã có" nằm trong `stats.topic_meta`. | Không đổi strict schema cũ, không vỡ test/FE hiện có. |
| LLM log | Cả hai lượt dùng `call_type=taxonomy_generate` (không thêm giá trị enum PG), `prompt_version="v6"`; Langfuse phân biệt qua tên schema. | Tránh migration enum không đảo được. |
| `/generate` đồng bộ | Giữ endpoint, đổi sang sinh 2 lượt. FE chuyển sang job. | Tương thích client/test cũ. |
| FE | `useTaxonomyJob` poll 3s khi đang chạy. Importer `StepResult`: thẻ trạng thái (đang sinh / X cha · Y con chờ duyệt → nút sang trang Chủ đề / lỗi). Trang Chủ đề: thẻ "đang sinh", nạp bản nháp từ job, nút sinh tạo job, Áp dụng gửi `job_id`, Bỏ bản nháp → dismiss; hiện số cha/con, số căn cứ, nhãn "đã có". Lộ trình: job đang chạy → bước chờ; bản nháp chờ duyệt → "Duyệt cây chủ đề" thay cho "Sinh đề xuất". | Người dùng thấy ngay sau import, không bấm sinh lần hai. |
| Test | `conftest` đặt `TAXONOMY_AUTO_GENERATE_AFTER_IMPORT=false` để suite import không gọi LLM thật; test riêng bật cờ + mock. | Nguyên tắc an toàn chi phí của suite. |

## Việc
- [x] 1. Migration `0025_taxonomy_jobs` + model `TaxonomyJob` + config (`TAXONOMY_AUTO_GENERATE_AFTER_IMPORT`, `TAXONOMY_CHILD_SAMPLE_SIZE`, `TAXONOMY_JOB_STALE_MINUTES`).
- [x] 2. `taxonomy_service`: schema `TaxonomyRootsOut`/`TaxonomyChildrenOut`, prompt v6 hai lượt, gom căn cứ theo từ khoá, guard, `generate_proposal` dùng luồng mới.
- [x] 3. `app/services/taxonomy_jobs.py`: start (chống trùng + reclaim treo), run, trigger sau import; nối vào `execute_import_background`.
- [x] 4. Routes: `POST /api/taxonomies/jobs`, `GET /api/taxonomies/jobs/latest`, `POST /api/taxonomies/jobs/{id}/dismiss`, `/apply` nhận `job_id`.
- [x] 5. pytest: sinh 2 lượt (mock), guard, gom căn cứ, chống trùng job, trigger sau import, routes.
- [x] 6. FE: types, hook, `lib/taxonomy` (+test), importer `StepResult`, trang Chủ đề, lộ trình, i18n.
- [ ] 7. tsc, vitest, eslint file đã sửa; `alembic upgrade head` trên DB dev; thử thật một lần trên dev server (Demo AI) — cần khởi động lại backend.
