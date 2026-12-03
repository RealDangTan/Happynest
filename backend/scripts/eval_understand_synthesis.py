"""Đo bước tổng hợp UNDERSTAND (plan 47) trên dữ liệu thật — KHÔNG ghi DB.

Chạy (từ backend/):
    uv run python scripts/eval_understand_synthesis.py --product-id <uuid> \\
        --models deepseek/deepseek-v4.1-flash,z-ai/glm-5.3 --reasoning z-ai/glm-5.3=low

Mỗi câu hỏi: phát lại đúng các bước deterministic của planner production (bảng
đếm mở đầu + các lần đọc phản hồi gốc của `rule:read_verbatims`), dựng payload
bằng `nodes.synth_inputs`, rồi gọi TỪNG model với đúng prompt/schema v4 và chạy
guard trích dẫn của server. Gọi tuần tự (credit thấp → OpenRouter trả 402 khi
nhiều call song song). Kết quả: <out>/<câu>__<model>.json + <out>/report.md.

Không in API key; không tạo evidence/insight/llm_call_logs. Chi phí ước tính:
deepseek-v4.1-flash ~0,003 USD/lần, glm-5.3 ~0,015–0,03 USD/lần (thí nghiệm
2026-12-03); semantic_search tốn thêm 1 call embedding mỗi câu hỏi.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from openai import OpenAI  # noqa: E402

from app.analytics import tools as analytics  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models.product import Product  # noqa: E402
from app.services import schema_registry, taxonomy_service  # noqa: E402
from app.services.llm_client import _extract_json  # noqa: E402
from understand_agent import nodes  # noqa: E402

DEFAULT_QUESTIONS = (
    "Điều gì khiến người dùng không hài lòng nhất?",
    "Người dùng gặp vấn đề gì khi dùng tính năng AI?",
    "Vì sao người dùng bực mình đến mức muốn bỏ sản phẩm?",
)
REASONING_LEVELS = {"off": {"enabled": False}, "minimal": {"effort": "minimal"},
                    "low": {"effort": "low"}, "medium": {"effort": "medium"}, "high": {"effort": "high"}}


def _slug(text: str) -> str:
    """Tên file ASCII từ câu hỏi tiếng Việt: "Điều gì…" → "dieu-gi…"."""
    plain = unicodedata.normalize("NFKD", text.lower().replace("đ", "d"))
    plain = plain.encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain)[:40].strip("-") or "q"


def _context(db, product_id: uuid.UUID) -> dict:
    product = db.get(Product, product_id)
    if product is None:
        raise SystemExit(f"Không thấy product {product_id}")
    return {
        "product_name": product.name,
        "schema_fields": schema_registry.schema_fields(schema_registry.get_active_schema(db, product_id)),
        "taxonomy": [{"slug": s, "name": n, "name_vi": v}
                     for s, n, v in taxonomy_service.get_taxonomy_labels(db, product_id)],
    }


def gather(product_id: uuid.UUID, question: str) -> dict:
    """Evidence như production đi qua các bước deterministic (không có bước LLM planner)."""
    with SessionLocal() as db:
        state: dict = {"question": question, "product_context": _context(db, product_id),
                       "evidence": [], "tool_history": [], "run_id": None}
        action = nodes._opener_action(state)
        while action is not None:
            tool, params = action["tool"], action.get("params") or {}
            try:
                result, ok = analytics.TOOLS[tool](db, product_id, params), True
            except Exception as exc:  # noqa: BLE001 — giống dispatch: tool lỗi thành observation
                result, ok = {"error": f"{type(exc).__name__}"}, False
            statement = json.dumps(result, ensure_ascii=False)[: nodes._STATEMENT_MAX]
            state["evidence"].append({
                "evidence_id": f"exp-{len(state['evidence']) + 1:02d}", "tool": tool,
                "statement": f"{tool}: {statement}", "payload": result, "ok": ok, "params": params,
            })
            state["tool_history"].append({"tool": tool, "ok": ok, "sig": nodes._action_sig(action)})
            action = nodes._verbatim_action(state, budget_left=99)
    return state


def call_model(client: OpenAI, model: str, user: str, reasoning: dict | None, temperature: float) -> dict:
    fmt = {"type": "json_schema", "json_schema": {"name": "SharpInsight", "strict": True,
                                                  "schema": nodes.SharpInsight.strict_json_schema()}}
    extra: dict = {"usage": {"include": True}}
    if reasoning is not None:
        extra["reasoning"] = reasoning
    t0 = time.perf_counter()
    record: dict = {"model": model, "reasoning": reasoning}
    try:
        resp = client.chat.completions.create(
            model=model, temperature=temperature, max_tokens=8000, response_format=fmt,
            messages=[{"role": "system", "content": nodes._SYNTH_SYSTEM}, {"role": "user", "content": user}],
            extra_body=extra,
        )
        content = resp.choices[0].message.content or ""
        usage = resp.usage.model_dump() if getattr(resp, "usage", None) else {}
        record.update(content=content, usage={k: usage.get(k) for k in ("prompt_tokens", "completion_tokens", "cost")})
    except Exception as exc:  # noqa: BLE001
        record["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    record["latency_s"] = round(time.perf_counter() - t0, 1)
    return record


def evaluate(record: dict, verbatims: list[dict]) -> None:
    if "content" not in record:
        return
    try:
        out = nodes.SharpInsight.model_validate_json(_extract_json(record["content"]))
    except ValueError as exc:
        record["error"] = f"parse: {str(exc)[:200]}"
        return
    report = {"quotes_total": 0, "quotes_dropped": 0, "quotes_remapped": 0}
    record["guarded"] = nodes._apply_sharp_guards(out, verbatims, report)
    record["guard_report"] = report


def render(results: list[dict], out_dir: Path) -> None:
    lines = ["# Đo synthesizer understand-v4 (plan 47)", "",
             "| Câu hỏi | Model | $ | Giây | Trích dẫn hợp lệ / tổng | Pattern giữ | Confidence | Lỗi |",
             "|---|---|---|---|---|---|---|---|"]
    for r in results:
        rep, g = r.get("guard_report") or {}, r.get("guarded") or {}
        valid = rep.get("quotes_total", 0) - rep.get("quotes_dropped", 0)
        lines.append(
            f"| {r['question'][:40]} | {r['model']} | {(r.get('usage') or {}).get('cost') or '—'} | "
            f"{r['latency_s']} | {valid}/{rep.get('quotes_total', '—')} | {len(g.get('patterns') or [])} | "
            f"{round(g['confidence'], 2) if 'confidence' in g else '—'} | {r.get('error') or ''} |")
    for r in results:
        g = r.get("guarded")
        if not g:
            continue
        lines += ["", f"## {r['question']} — {r['model']}", "", f"**{g['headline']}**", "", g["answer"], ""]
        for i, p in enumerate(g["patterns"], 1):
            lines.append(f"{i}. **{p['name']}** ({p['sample_count']} trong mẫu) — {p['mechanism']}")
            lines += [f"   - “{q['text']}” ({q['ref']})" for q in p["quotes"]]
            lines.append(f"   - Tái hiện: {p['repro']}")
            lines.append(f"   - Xong khi: {p['done_when']}")
        if g["non_obvious"]:
            lines += ["", "Không hiển nhiên:"] + [f"- {x}" for x in g["non_obvious"]]
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--product-id", required=True, type=uuid.UUID)
    ap.add_argument("--question", action="append", help="lặp lại được; mặc định 3 câu về bất mãn")
    ap.add_argument("--models", default=get_settings().llm_model_for("understand_synthesize"),
                    help="danh sách model phân tách bằng dấu phẩy")
    ap.add_argument("--reasoning", action="append", default=[],
                    help="model=off|low|medium|high (mặc định off)")
    ap.add_argument("--temperature", type=float, default=get_settings().UNDERSTAND_SYNTHESIZE_TEMPERATURE)
    ap.add_argument("--out", type=Path, default=Path("storage/eval/understand-synthesis"))
    args = ap.parse_args()

    settings = get_settings()
    client = OpenAI(base_url=settings.LLM_BASE_URL, api_key=settings.LLM_API_KEY, timeout=240, max_retries=1)
    reasoning = {k: REASONING_LEVELS[v] for k, v in (item.split("=", 1) for item in args.reasoning)}
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    args.out.mkdir(parents=True, exist_ok=True)

    results: list[dict] = []
    for question in args.question or DEFAULT_QUESTIONS:
        state = gather(args.product_id, question)
        evidence = [e for e in state["evidence"] if nodes._usable_evidence(e)]
        verbatims, user = nodes.synth_inputs(state, evidence)
        print(f"[{question[:50]}] evidence={len(evidence)} verbatims={len(verbatims)}", flush=True)
        for model in models:
            record = call_model(client, model, user, reasoning.get(model, REASONING_LEVELS["off"]), args.temperature)
            record["question"] = question
            evaluate(record, verbatims)
            name = f"{_slug(question)}__{model.replace('/', '_')}.json"
            (args.out / name).write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
            rep = record.get("guard_report") or {}
            print(f"  {model}: {record['latency_s']}s cost={(record.get('usage') or {}).get('cost')} "
                  f"quotes={rep.get('quotes_total', 0) - rep.get('quotes_dropped', 0)}/{rep.get('quotes_total')} "
                  f"err={record.get('error')}", flush=True)
            results.append(record)
    render(results, args.out)
    print(f"report: {args.out / 'report.md'}")


if __name__ == "__main__":
    main()
