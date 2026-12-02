# Tab Trace ở sidebar — plan 45

> Thực thi INLINE, không thêm thư viện, không migration. Không commit khi owner chưa bảo.

**Goal:** Sidebar có tab thứ ba **Trace** hiện realtime agent UNDERSTAND đang đi tới node nào trên sơ đồ graph (load_context → planner → dispatch → evaluator → … → Gate #2), để trình bày khi hội đồng hỏi.

## Quyết định

| Vấn đề | Cách làm | Lý do |
|---|---|---|
| Nguồn dữ liệu | `GET /api/agent/runs/{id}/graph`: dựng từ `graph.aget_state_history` (checkpoint LangGraph) — mỗi snapshot có `next` (node sắp chạy) và `created_at`. Node chạy giữa snapshot i và i+1; snapshot cuối = node đang chạy (hoặc `waiting` nếu đậu ở Gate #2). | Dùng đúng thứ graph đã ghi, không thêm bảng. Đo thực tế ~2s/lần. |
| Sơ đồ | Node/cạnh lấy từ `build_graph(None).get_graph()` để khớp code thật, kể cả cạnh điều kiện. | Sơ đồ không lệch khi sửa graph. |
| Realtime | FE poll 2s khi run `running`/`decision_processing`; cache server 2s để nhiều tab không nhân tải. | Backend thật không có SSE; poll đủ cho demo. |
| Chọn run | Theo `?run=` cuối của `/data-graph`, không có thì run mới nhất của sản phẩm. | Hội đồng hỏi → mở Trace là thấy đúng câu đang chạy. |
| PII | Chỉ trả tên node, tên tool, cờ đủ/thiếu bằng chứng, thời gian. Không trả prompt/nội dung. | Giữ ranh giới như `/trace`. |
| Layout | `ChatProvider` thêm `traceOpen` (loại trừ với chat); sidebar rộng `w-80` như tab Chat. | Không đổi cấu trúc 3 chặng. |

## Việc
- [x] 1. Backend: `app/services/agent_graph_trace.py` + schema + endpoint + test.
- [x] 2. FE: type, hook `useAgentGraph`, i18n.
- [x] 3. FE: `components/shell/trace-panel.tsx`, tab Trace trong `left-panel.tsx`, `chat-provider`, `layout`, `top-navbar`.
- [x] 4. tsc, vitest, eslint, pytest; kiểm trên dev server (cần khởi động lại backend).

## Kết quả (2026-12-03)

- Backend: `GET /api/agent/runs/{id}/graph` (`app/services/agent_graph_trace.py`), pytest 2 test mới. Thử trên 2 run thật: đúng thứ tự load_context → planner → dispatch → evaluator → … → Gate #2 (`waiting`) / apply_decision (`approved`).
- FE: tab **Trace** (segment thứ 3 của sidebar), `components/shell/trace-panel.tsx`; hiện node đang chạy (sky), chờ duyệt (sun), xong (leaf), số lần lặp và thời gian từng bước.
- Chưa xem realtime với run đang chạy thật (tốn lượt LLM); logic poll 2s dùng `run_status`/danh sách run.
- Thời gian của Gate #2 gồm cả lúc chờ người duyệt.
