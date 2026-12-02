import type { AgentReviewTurn, AgentRunSummary } from "@/lib/types"

/** Màn Khám phá dạng chat (plan 44) — hàm thuần cho URL, lịch sử và ô soạn. */

export const EXPLORE_PATH = "/data-graph"
/** Một cuộc trò chuyện giữ tối đa chừng này câu hỏi nối tiếp trên URL. */
export const MAX_CONVERSATION_RUNS = 10

export type ExplorePanelTab = "data" | "sources" | "activity" | "trace"
const PANEL_TABS: readonly ExplorePanelTab[] = ["data", "sources", "activity", "trace"]

const RUN_ID = /^[0-9a-f][0-9a-f-]{7,63}$/i

/** `?run=a&run=b` → danh sách run hợp lệ, không trùng, giữ thứ tự hỏi. */
export function runIdsFromParams(params: { getAll(name: string): string[] }): string[] {
  const ids: string[] = []
  for (const raw of params.getAll("run")) {
    for (const part of raw.split(",")) {
      const id = part.trim()
      if (RUN_ID.test(id) && !ids.includes(id)) ids.push(id)
    }
  }
  return ids.slice(-MAX_CONVERSATION_RUNS)
}

/** `?panel=` → tab đang mở của panel bên, hoặc null khi người dùng đã đóng. */
export function panelFromParam(value: string | null): { open: boolean; tab: ExplorePanelTab } {
  if (value === "off") return { open: false, tab: "data" }
  const tab = PANEL_TABS.find((item) => item === value) ?? "data"
  return { open: true, tab }
}

export function exploreHref(runIds: string[], panel?: ExplorePanelTab | "off" | null): string {
  const params = new URLSearchParams()
  for (const id of runIds.slice(-MAX_CONVERSATION_RUNS)) params.append("run", id)
  if (panel && panel !== "data") params.set("panel", panel)
  const query = params.toString()
  return query ? `${EXPLORE_PATH}?${query}` : EXPLORE_PATH
}

export type ComposerMode = "ask" | "follow-up" | "investigate-more" | "busy"

/** Ô soạn làm gì theo trạng thái câu hỏi cuối của cuộc trò chuyện:
 * chưa hỏi → hỏi; chờ duyệt → tin nhắn thành yêu cầu "Điều tra thêm";
 * đang chạy/đang lưu/chưa tải → khoá gửi; đã xong → hỏi câu mới. */
export function composerMode(hasRun: boolean, status: string | undefined): ComposerMode {
  if (!hasRun) return "ask"
  if (status === "pending_approval") return "investigate-more"
  if (status === "completed" || status === "failed" || status === "cancelled") return "follow-up"
  return "busy"
}

export type HistoryLabels = { today: string; yesterday: string; week: string; older: string }
export type HistoryGroup = { label: string; items: AgentRunSummary[] }

function dayStart(date: Date): number {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime()
}

/** Nhóm lịch sử theo ngày bắt đầu (giờ máy người dùng), mới nhất trước. */
export function groupHistory(
  items: AgentRunSummary[],
  labels: HistoryLabels,
  now: Date = new Date(),
): HistoryGroup[] {
  const today = dayStart(now)
  const day = 86_400_000
  const order: (keyof HistoryLabels)[] = ["today", "yesterday", "week", "older"]
  const buckets: Record<keyof HistoryLabels, AgentRunSummary[]> = {
    today: [], yesterday: [], week: [], older: [],
  }
  const sorted = [...items].sort((a, b) => b.started_at.localeCompare(a.started_at))
  for (const item of sorted) {
    const started = dayStart(new Date(item.started_at))
    const key = started >= today ? "today" : started >= today - day ? "yesterday" : started >= today - 7 * day ? "week" : "older"
    buckets[key].push(item)
  }
  return order.filter((key) => buckets[key].length).map((key) => ({ label: labels[key], items: buckets[key] }))
}

/** Lọc lịch sử theo chữ người dùng gõ (không phân biệt hoa thường, dấu). */
export function filterHistory(items: AgentRunSummary[], query: string): AgentRunSummary[] {
  // "đ" không tách dấu khi NFD — đổi tay.
  const fold = (text: string) =>
    text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase().replace(/đ/g, "d")
  const needle = fold(query.trim())
  if (!needle) return items
  return items.filter((item) => fold(`${item.question ?? ""} ${item.title ?? ""}`).includes(needle))
}

export type DecisionLabels = {
  approve: string
  edit: string
  investigateMore: string
  reject: string
}

/** Lời bong bóng người dùng cho một quyết định Gate #2 đã gửi. */
export function decisionText(
  turn: Pick<AgentReviewTurn, "action" | "reason" | "edited_title">,
  labels: DecisionLabels,
): string {
  const reason = turn.reason?.trim()
  switch (turn.action) {
    case "approve":
      return reason ? `${labels.approve} — ${reason}` : labels.approve
    case "edit":
      return turn.edited_title ? `${labels.edit}: “${turn.edited_title}”` : labels.edit
    case "investigate_more":
      return reason ? `${labels.investigateMore}: ${reason}` : labels.investigateMore
    case "reject":
      return reason ? `${labels.reject} — ${reason}` : labels.reject
    default:
      return turn.action
  }
}

/** Tiêu đề cuộc trò chuyện: câu hỏi đầu, cắt gọn. */
export function conversationTitle(question: string | null | undefined, fallback: string, max = 80): string {
  const text = question?.replace(/\s+/g, " ").trim()
  if (!text) return fallback
  return text.length > max ? `${text.slice(0, max - 1)}…` : text
}
