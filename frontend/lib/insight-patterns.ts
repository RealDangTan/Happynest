/**
 * Đọc `insights.affected_context` dạng plan 47 (synthesizer understand-v4): các cơ
 * chế hỏng xếp từ đau nhất, mỗi cơ chế kèm trích dẫn nguyên văn đã được server
 * đối chiếu với phản hồi gốc. Insight cũ (không có `patterns`) → null để giao
 * diện giữ cách hiển thị cũ.
 */

export type InsightQuote = {
  ref: string;
  text: string;
  /** Chỉ có khi là mã phản hồi đầy đủ → mở được `/feedbacks/<id>`. */
  feedbackId?: string;
  source?: string;
};

export type InsightPattern = {
  name: string;
  mechanism: string;
  whoAndWhen: string;
  pain: string;
  sampleCount: number | null;
  quotes: InsightQuote[];
  repro: string;
  doneWhen: string;
};

export type SharpContext = {
  patterns: InsightPattern[];
  nonObvious: string[];
  labelBlindspot: string | null;
  verbatimsRead: number | null;
};

const isObj = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);
const str = (v: unknown) => (typeof v === "string" ? v.trim() : "");
const strList = (v: unknown) => (Array.isArray(v) ? v.map(str).filter(Boolean) : []);
const count = (v: unknown) => (typeof v === "number" && Number.isFinite(v) && v >= 0 ? Math.round(v) : null);
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function readQuote(raw: unknown): InsightQuote | null {
  if (!isObj(raw)) return null;
  const text = str(raw.text);
  if (!text) return null;
  const id = str(raw.feedback_id);
  return {
    ref: str(raw.ref),
    text,
    feedbackId: UUID_RE.test(id) ? id.toLowerCase() : undefined,
    source: str(raw.source) || undefined,
  };
}

function readPattern(raw: unknown): InsightPattern | null {
  if (!isObj(raw)) return null;
  const name = str(raw.name);
  if (!name) return null;
  return {
    name,
    mechanism: str(raw.mechanism),
    whoAndWhen: str(raw.who_and_when),
    pain: str(raw.pain),
    sampleCount: count(raw.sample_count),
    quotes: Array.isArray(raw.quotes)
      ? raw.quotes.map(readQuote).filter((q): q is InsightQuote => q !== null)
      : [],
    repro: str(raw.repro),
    doneWhen: str(raw.done_when),
  };
}

export function readSharpContext(raw: unknown): SharpContext | null {
  if (!isObj(raw) || !Array.isArray(raw.patterns)) return null;
  const patterns = raw.patterns.map(readPattern).filter((p): p is InsightPattern => p !== null);
  const nonObvious = strList(raw.non_obvious);
  if (!patterns.length && !nonObvious.length) return null;
  const sample = isObj(raw.sample) ? count(raw.sample.verbatims_read) : null;
  return {
    patterns,
    nonObvious,
    labelBlindspot: str(raw.label_blindspot) || null,
    verbatimsRead: sample,
  };
}
