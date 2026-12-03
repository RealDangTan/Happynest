# Khám phá trả lời sắc, có trích dẫn thật, dùng được cho ACT — plan 47

> Thực thi INLINE, không thêm thư viện, KHÔNG migration (pattern mới nằm trong `insights.affected_context` JSONB). Không commit khi owner chưa bảo.

**Goal:** Câu trả lời của UNDERSTAND (màn Khám phá) phải (1) dựa trên phản hồi thật đã đọc chứ không chỉ số đếm nhãn, (2) gọi tên cơ chế hỏng cụ thể, kèm trích dẫn nguyên văn, (3) có ca tái hiện + tiêu chí "đã sửa" để ACT dùng trực tiếp, (4) viết tiếng Việt tự nhiên, không văn mẫu. Đổi sang model rẻ nhưng tốt hơn cho bước tổng hợp.

## Hiện trạng (trace run `cffcc5e7`, 2026-12-03)

- 3 lượt hỏi ("Điều gì khiến người dùng không hài lòng nhất?" + 2 lần "Điều tra thêm… ví dụ ra") gọi 4 tool, **0 lần** đọc phản hồi thật (`representative_feedback`, `semantic_search`).
- `aggregate_first` đếm topic trên TOÀN BỘ phản hồi (cả khen) → "41 phản hồi nhắc tới ai_output_quality" bị trình bày như 41 lời chê. Lọc `sentiment=negative` thì chỉ còn 21.
- `review_feedback` chỉ vào payload planner ([nodes.py:409](../../backend/understand_agent/nodes.py)), system prompt không nhắc tới; evaluator và synthesizer không thấy → yêu cầu "ví dụ ra" của người duyệt mất hút.
- `rule:stop` ([nodes.py:376](../../backend/understand_agent/nodes.py)) dừng ngay khi evaluator (qwen3-30b-a3b) nói "đủ" — kể cả sau đúng 1 bảng đếm. Run dùng 10/18 call, 6/8 vòng.
- Synthesizer: `temperature=0`, schema chỉ `title/finding` ≤ 2000 ký tự, `max_tokens=2048` → văn báo cáo, không có chỗ cho trích dẫn hay ca tái hiện.

## Thí nghiệm so sánh (2026-12-03, ngoài app, không ghi DB)

Cùng câu hỏi, sản phẩm golden-case. Evidence mới = đếm nhãn trên negative + 62 verbatim (30 representative negative, 20 semantic negative, 12 mixed). Prompt "trung tính" = không cài sẵn gì về sản phẩm/persona (bản đầu lỡ mớm "bot Messenger cho shop, API cho dev" đã bị loại khỏi so sánh). Mỗi ô chạy 1 lần, temp 0.7.

| Prompt + evidence | Model (OpenRouter) | $/lần tổng hợp | Trích dẫn khớp nguyên văn | Nhận xét |
|---|---|---|---|---|
| Cũ + chỉ số đếm | qwen3-30b-a3b (đang dùng) | 0,0003 | — | "Chất lượng AI kém, đặc biệt độ chính xác" |
| Cũ + chỉ số đếm | glm-5.3 | 0,0007 | — | Vẫn chung chung, còn đọc sai "hơn một nửa phản hồi tiêu cực" → **đổi model riêng không cứu được** |
| Trung tính + verbatim | qwen3-30b-a3b | 0,0010 | 9/9 | 3 pattern nông, gán nhầm F47 (hết ví) vào lỗi đăng xuất, confidence 0,98 |
| Trung tính + verbatim | **deepseek-v4.1-flash** (reasoning off) | 0,0033 | 18/18 | Sắc, tiếng Việt sạch, confidence 0,62 hợp lý; bắt được "bot không bao giờ nói *tôi không biết*" là lỗi thiết kế chứ không phải lỗi model |
| Trung tính + verbatim | **glm-5.3** (reasoning low) | 0,014–0,027 | 20/20 | Sắc nhất: thanh toán #1 vì mất tiền thật; 4 lỗi file = 1 pipeline ingest; 3 lỗi lịch sử = 1 gốc persistence; dám xếp "lan man" cuối vì "chưa ai mất tiền vì nó" |
| Trung tính + verbatim | glm-5.3-flash | 0,0018 | 23/23 | Nội dung tốt nhưng lẫn chữ Hán / tiếng Anh ("社交", "genug") → rủi ro UI |
| Trung tính + verbatim | claude-haiku-5.5 (reasoning off) | 0,0038 | 21/22 | Ổn nhưng xếp hạng "an toàn" (#1 là lan man), tự sửa 1 trích dẫn |

Kết luận: **dữ liệu verbatim + prompt "cơ chế hỏng" là điều kiện cần; model là hệ số nhân.** deepseek-v4.1-flash và glm-5.3 mặc định bật reasoning và đốt hết token trước khi ra JSON → bắt buộc truyền `reasoning` qua `extra_body` của OpenRouter. Giá glm-5.3 dao động theo nhà cung cấp OpenRouter định tuyến.

Rủi ro đo lường: n = 1 mỗi ô, 1 câu hỏi, 1 sản phẩm. Việc 1 chuyển harness vào repo để chạy lại ≥ 3 câu hỏi trước khi chốt model.

## Quyết định

| Vấn đề | Cách làm | Lý do |
|---|---|---|
| Đọc phản hồi thật | Rule deterministic `rule:read_verbatims`: trước MỌI synthesize, nếu chưa có evidence từ `representative_feedback`/`semantic_search` → chạy `representative_feedback(n=30, filters)` rồi `semantic_search(query=câu hỏi, k=30, filters)`. Filters = filters của câu hỏi (xem dòng dưới). Thêm 12 mẫu `mixed` khi câu hỏi về bất mãn. | Không để LLM planner quyết định có đọc hay không — trace cho thấy qwen3 không bao giờ chọn đọc. |
| Đếm đúng câu hỏi | Bộ dò `_is_dissatisfaction` (regex giống `_is_temporal`: không hài lòng, phàn nàn, bực, chê, tệ, lỗi, complain, frustrat…) → opener `aggregate_feedback(topic, filters={sentiment: negative})`. | Hết lỗi "41 lần nhắc tới" bị đọc thành 41 lời chê. |
| Điều tra thêm | Vòng `investigate_more`: bước đầu là `semantic_search(query=review_feedback, k=30, filters của bước tool gần nhất)`; `review_feedback` đưa vào payload evaluator + synthesizer; trong code: chưa có verbatim mới trong vòng này thì evaluator `sufficient_evidence=false`. | Yêu cầu của người duyệt phải tới được bước viết câu trả lời. |
| Dừng sớm | `rule:stop` không được bắn khi chưa có evidence verbatim (guard giống `_temporal_action`). | Chặn kiểu "1 bảng đếm rồi tổng hợp". |
| Synthesizer v4 | Prompt trung tính từ thí nghiệm (`understand-v4`), schema mới: `headline, answer, patterns[name, mechanism, who_and_when, pain, sample_count, quotes[ref,text], repro, done_when], non_obvious[], label_blindspot, confidence, limitations[]`. Verbatim đưa vào prompt với ref ngắn `F01…` dựng từ `payload` của evidence; server map ref → `feedback_id`. | Định dạng là thứ ép model nói cụ thể; ref ngắn giúp trích dẫn khớp 100% trong thí nghiệm. |
| Lưu trữ | `title = headline[:255]`, `finding = answer`, `affected_context = {patterns, non_obvious, label_blindspot}`, `limitations` giữ nguyên, `evidence = id các evidence row đã dùng`. | Không migration; ACT đã nhận `affected_context` ([act_agent.py:150](../../backend/app/services/act_agent.py)). |
| Guard server | Bỏ quote có ref lạ hoặc text không phải chuỗi con của verbatim; bỏ pattern < 2 quote hợp lệ; `confidence > 1` → chia 100 rồi kẹp [0, 1] (glm-5.3 từng trả 62); có ký tự CJK → gọi lại 1 lần, vẫn còn thì loại câu chứa ký tự đó. Ghi `synthesizer:guard` lên trace như hiện có. | Model rẻ vẫn có lỗi vặt quan sát được trong thí nghiệm. |
| Model | Knob mới theo plan 30: `MODEL_UNDERSTAND_SYNTHESIZE` (call_type `synthesize`), mặc định `deepseek/deepseek-v4.1-flash`; `REASONING_UNDERSTAND_SYNTHESIZE=off|low|medium` → `extra_body.reasoning`; `chat_structured(temperature=…)` (synthesize 0,7, còn lại 0); `max_tokens` synthesize 2048 → 6000. plan/evaluate giữ qwen3 tới khi đo. glm-5.3 là lựa chọn "sắc nhất" bật bằng env. | Rẻ ~3×/run so với hiện tại nhưng vẫn < 1 cent; đổi model không cần sửa code. |
| ACT | Prompt ACT coi `affected_context.patterns[].repro/done_when` là ca tái hiện + tiêu chí nghiệm thu của action. | Đúng mục tiêu "đưa ra ACT để fix". |
| FE | `investigation-turn.tsx` / `investigation-card.tsx`: headline + answer, thẻ pattern (cơ chế, ai/khi nào, trích dẫn bấm được sang feedback gốc, "Tái hiện" / "Xong khi" thu gọn), mục "Điều không hiển nhiên". Insight cũ (không có `patterns`) hiển thị như hiện tại. | Tương thích ngược dữ liệu đã lưu. |

## Việc

- [x] 1. Chuyển harness thí nghiệm vào `backend/scripts/eval_understand_synthesis.py` (gom evidence read-only → gọi N model → kiểm tra trích dẫn → `report.md`); chạy 3 câu hỏi × {deepseek-v4.1-flash, glm-5.3}. Harness phát lại đúng các bước deterministic của planner và dựng payload bằng `nodes.synth_inputs` (dùng chung với production) nên đo đúng prompt thật.
- [x] 2. `llm_client` + `config`: `temperature`, `reasoning` per call; knob `MODEL_UNDERSTAND_SYNTHESIZE`, `REASONING_UNDERSTAND_SYNTHESIZE`, `UNDERSTAND_SYNTHESIZE_TEMPERATURE`; cập nhật `.env.example`.
- [x] 3. `nodes.py` planner: `_is_dissatisfaction`, opener có filter, `rule:read_verbatims`, guard `rule:stop`, bước đầu vòng `investigate_more`.
- [x] 4. `nodes.py` evaluator/synthesizer: `review_feedback` vào payload; synthesizer v4 + schema + dựng ref verbatim + guard + map sang `InsightDraft`.
- [x] 5. `act_agent.py`: dùng `patterns` làm tiêu chí nghiệm thu (`act-v3`).
- [x] 6. FE: `lib/insight-patterns.ts` (đọc `affected_context`), `components/ai/insight-patterns.tsx`, gắn vào `investigation-turn.tsx` + `investigation-card.tsx`, i18n `explore.turn.patterns`.
- [x] 7. pytest: mở rộng `tests/test_understand_planner_stops.py` (read_verbatims, dissatisfaction, stop guard, investigate_more, trần iteration), test guard trích dẫn/confidence/CJK, test map `affected_context`; vitest thẻ pattern + parser.
- [x] 8. Thử thật trên dev: hỏi lại đúng câu cũ, đọc trace Langfuse + checkpoint, so với run `cffcc5e7`.

## Kết quả đo (2026-12-03)

Harness, golden-case, 3 câu hỏi × 2 model: 6/6 lượt parse được, **106/106 trích dẫn khớp nguyên văn**, 0 bị bỏ hay gán lại; deepseek-v4.1-flash 0,003–0,004 USD/lần (20–40 s), glm-5.3 0,005–0,015 USD/lần (17–35 s). Hai model đều sắc; giữ deepseek làm mặc định.

Run thật `47f239e1` (cùng câu hỏi với `cffcc5e7`, rồi 1 vòng "Ví dụ ra đi, cụ thể người dùng gặp chuyện gì"):

| | `cffcc5e7` (trước) | `47f239e1` (sau) |
|---|---|---|
| Đọc phản hồi gốc | 0 | 62 (50 negative + 12 mixed) → 66 ở vòng 2 |
| Kết luận vòng 1 | "Chất lượng AI kém, đặc biệt độ chính xác"; "41 phản hồi nhắc ai_output_quality" (lẫn lời khen) | 6 cơ chế xếp theo mức đau, 19 trích dẫn; #1 "bot tự tin trả lời sai câu có hậu quả tiền/pháp lý mà người dùng không có cách biết là sai"; chỉ ra bảng nhãn chỉ phủ 19,5% và đang kể chuyện khác |
| Vòng "ví dụ ra" | Không đọc thêm phản hồi nào | `semantic_search` theo câu hỏi + yêu cầu → 40 trích dẫn |
| LLM call | 10 (qwen3) | Vòng 1: 4 evaluate + 1 synthesize; cả 2 vòng: 9 |

Còn yếu: ở vòng "ví dụ ra", model dồn nhiều ví dụ vào pattern #1 (14 trích dẫn, gộp đọc file + dịch + hỏi nhiều ý) — kém tách bạch hơn vòng 1. Hướng sửa (chưa làm): dặn rõ "người duyệt đòi ví dụ → thêm trích dẫn vào từng cơ chế, không gộp cơ chế".

## Ghi chú thực thi (2026-12-03)

Khác bản kế hoạch ở trên — đã cân nhắc, ghi lại để người review biết:

- **CJK**: không gọi lại model; guard bỏ câu chứa chữ Hán/Kana/Hangul (câu duy nhất thì xóa ký tự). Lý do: thêm 1 call cho lỗi hiếm làm tăng độ trễ và chi phí; deepseek-v4.1-flash (mặc định) không chèn CJK trong thí nghiệm.
- **max_tokens synthesize = 8000** (không phải 6000): thí nghiệm đo 3,9k–6,1k completion token, deepseek 5,4k — 6000 sát mép.
- **Đọc mẫu `mixed`** chỉ khi câu hỏi về bất mãn VÀ đã đọc được ít nhất một phản hồi gốc (sản phẩm chưa gán sentiment thì bỏ qua, khỏi phí 1 vòng).
- **Trần `UNDERSTAND_MAX_ITERATIONS`** có đúng một ngoại lệ: bước `semantic_search` theo yêu cầu người duyệt của vòng "Điều tra thêm" (1 lần/vòng, vẫn cần ≥2 call budget). Thiếu nó, vòng thứ 3 chạm trần ngay và yêu cầu của người duyệt lại mất hút như run `cffcc5e7`.
- **Truy vấn vòng điều tra thêm** = câu hỏi + yêu cầu người duyệt (không chỉ yêu cầu): "ví dụ ra" một mình là truy vấn ngữ nghĩa vô nghĩa.
- **Evaluator** nhận thêm `has_verbatims`; chưa đọc phản hồi gốc → `sufficient_evidence=false` (prompt `understand-v3`). Rule planner vẫn là chốt chặn chính.
- **Hypothesis**: schema v4 không có trường giả thuyết → `hypothesis_statement=null`; phần "không hiển nhiên" nằm ở `affected_context.non_obvious`.
- **Thứ tự evidence của insight**: bảng đếm trước, rồi các lần đọc có câu được trích (chip "Dựa trên" giữ thứ tự cũ).
- Vòng "Điều tra thêm" đặt phản hồi gốc của vòng hiện tại lên đầu danh sách ref để trần 80 verbatim không cắt mất đúng thứ người duyệt vừa đòi.
