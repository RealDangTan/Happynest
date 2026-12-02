# HappyNest resources

## Knowledge — trong repo (nguồn chính, đáng tin nhất)
- [docs/e2e_flow_report.md](../e2e_flow_report.md) — luồng LISTEN → UNDERSTAND → ACT đã chạy thật, kèm số liệu. Use for: câu chuyện demo.
- [docs/decisions.md](../decisions.md) — nhật ký quyết định (Context / Decision / Alternatives / Consequence). Use for: trả lời "vì sao chọn X".
- [docs/sitemap-voc.md](../sitemap-voc.md) — sơ đồ màn hình. Use for: nối UI ↔ API.
- [docs/api-checklist.md](../api-checklist.md) — danh sách endpoint. Use for: tra nhanh API.
- [docs/evidence/](../evidence/) — số liệu đo (cluster sweep, đánh giá). Use for: dẫn chứng khi bị hỏi "đo thế nào".

## Knowledge — tài liệu chính thức của thư viện
- [FastAPI docs](https://fastapi.tiangolo.com/) — router, dependency injection, Pydantic. Use for: backend API.
- [LangGraph docs](https://docs.langchain.com/oss/python/langgraph/overview) — StateGraph, node, edge, interrupt, checkpointer. Use for: agent UNDERSTAND/ACT.
- [pgvector](https://github.com/pgvector/pgvector) — kiểu `vector`, toán tử khoảng cách cosine. Use for: lưu và tìm embedding.
- [scikit-learn: HDBSCAN](https://scikit-learn.org/stable/modules/clustering.html#hdbscan) — gom cụm theo mật độ, nhãn noise = -1. Use for: clustering.
- [Microsoft Presidio](https://microsoft.github.io/presidio/) — phát hiện và che PII. Use for: bước sanitize.
- [OpenAI embeddings guide](https://platform.openai.com/docs/guides/embeddings) — text-embedding-3-small, 1536 chiều. Use for: embed.
- [Next.js docs](https://nextjs.org/docs) — App Router, middleware, rewrites. Use for: frontend.
- [Langfuse docs](https://langfuse.com/docs) — trace LLM call. Use for: chứng minh quan sát được agent.

## Communities
- Giảng viên hướng dẫn + 1–2 bạn cùng lớp: nhờ hỏi thử như hội đồng (mock defense) sau checkpoint cuối.

## Gaps
- Không có nguồn ngoài cho logic riêng của HappyNest (taxonomy, priority matrix) — nguồn duy nhất là code + decisions.md.
