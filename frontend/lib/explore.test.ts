import { describe, expect, it } from "vitest"
import {
  MAX_CONVERSATION_RUNS,
  composerMode,
  conversationTitle,
  decisionText,
  exploreHref,
  filterHistory,
  groupHistory,
  panelFromParam,
  runIdsFromParams,
} from "./explore"
import type { AgentRunSummary } from "./types"

const A = "3f1c2a8e-1111-4c1d-9e2f-000000000001"
const B = "3f1c2a8e-2222-4c1d-9e2f-000000000002"

function run(id: string, started_at: string, question: string | null = null): AgentRunSummary {
  return { run_id: id, question, status: "completed", started_at, completed_at: null, title: null, insight_status: null }
}

describe("explore URL state", () => {
  it("reads repeated and comma separated run ids, drops junk and duplicates", () => {
    const params = new URLSearchParams(`run=${A}&run=${B},${A}&run=<script>`)
    expect(runIdsFromParams(params)).toEqual([A, B])
  })

  it("keeps only the latest runs of a long conversation", () => {
    const ids = Array.from({ length: MAX_CONVERSATION_RUNS + 2 }, (_, i) => `aaaaaaaa-0000-0000-0000-${String(i).padStart(12, "0")}`)
    const params = new URLSearchParams(ids.map((id) => `run=${id}`).join("&"))
    expect(runIdsFromParams(params)).toEqual(ids.slice(2))
  })

  it("round-trips runs and panel through the href", () => {
    const href = exploreHref([A, B], "sources")
    const params = new URL(href, "http://x").searchParams
    expect(runIdsFromParams(params)).toEqual([A, B])
    expect(panelFromParam(params.get("panel"))).toEqual({ open: true, tab: "sources" })
    expect(exploreHref([])).toBe("/data-graph")
    expect(exploreHref([A], "data")).toBe(`/data-graph?run=${A}`)
  })

  it("treats unknown panel values as the data tab and off as closed", () => {
    expect(panelFromParam(null)).toEqual({ open: true, tab: "data" })
    expect(panelFromParam("weird")).toEqual({ open: true, tab: "data" })
    expect(panelFromParam("off").open).toBe(false)
  })
})

describe("composer mode", () => {
  it("maps the latest run status to what sending does", () => {
    expect(composerMode(false, undefined)).toBe("ask")
    expect(composerMode(true, "pending_approval")).toBe("investigate-more")
    expect(composerMode(true, "running")).toBe("busy")
    expect(composerMode(true, "decision_processing")).toBe("busy")
    expect(composerMode(true, undefined)).toBe("busy")
    expect(composerMode(true, "completed")).toBe("follow-up")
    expect(composerMode(true, "failed")).toBe("follow-up")
  })
})

describe("history", () => {
  const labels = { today: "Hôm nay", yesterday: "Hôm qua", week: "7 ngày qua", older: "Cũ hơn" }
  const now = new Date(2026, 11, 3, 15, 0)

  it("groups by local day, newest first, skipping empty groups", () => {
    const groups = groupHistory([
      run("old", new Date(2026, 10, 1, 9).toISOString()),
      run("t1", new Date(2026, 11, 3, 8).toISOString()),
      run("t2", new Date(2026, 11, 3, 14).toISOString()),
      run("y", new Date(2026, 11, 2, 23).toISOString()),
    ], labels, now)
    expect(groups.map((g) => g.label)).toEqual(["Hôm nay", "Hôm qua", "Cũ hơn"])
    expect(groups[0].items.map((i) => i.run_id)).toEqual(["t2", "t1"])
  })

  it("filters by question or title ignoring Vietnamese diacritics", () => {
    const items = [run(A, now.toISOString(), "Lỗi thanh toán nào nghiêm trọng?"), { ...run(B, now.toISOString()), title: "Đăng nhập chậm" }]
    expect(filterHistory(items, "thanh toan").map((i) => i.run_id)).toEqual([A])
    expect(filterHistory(items, "DANG NHAP").map((i) => i.run_id)).toEqual([B])
    expect(filterHistory(items, "  ")).toHaveLength(2)
  })
})

describe("decision bubbles", () => {
  const labels = { approve: "Duyệt kết luận", edit: "Sửa rồi duyệt", investigateMore: "Điều tra thêm", reject: "Từ chối" }
  it("says what the reviewer decided, with their own words", () => {
    expect(decisionText({ action: "approve", reason: null, edited_title: null }, labels)).toBe("Duyệt kết luận")
    expect(decisionText({ action: "edit", reason: null, edited_title: "Tiêu đề mới" }, labels)).toBe("Sửa rồi duyệt: “Tiêu đề mới”")
    expect(decisionText({ action: "investigate_more", reason: "So sánh với tháng trước", edited_title: null }, labels)).toBe("Điều tra thêm: So sánh với tháng trước")
    expect(decisionText({ action: "reject", reason: "Thiếu bằng chứng", edited_title: null }, labels)).toBe("Từ chối — Thiếu bằng chứng")
  })

  it("shortens long conversation titles", () => {
    expect(conversationTitle("  a   b ", "x")).toBe("a b")
    expect(conversationTitle(null, "Khám phá")).toBe("Khám phá")
    expect(conversationTitle("x".repeat(100), "", 10)).toBe(`${"x".repeat(9)}…`)
  })
})
