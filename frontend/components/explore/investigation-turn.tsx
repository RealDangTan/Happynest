"use client"
/**
 * Một câu hỏi trong cuộc trò chuyện Khám phá (plan 44), bày như tin nhắn chat:
 * câu hỏi (bong bóng phải) → tiến độ → bản nháp kết luận → khung duyệt Gate #2
 * → bong bóng quyết định của bạn → kết quả + gợi ý hành động. Mọi thứ đọc lại
 * từ backend (trạng thái run, timeline các lượt duyệt, báo cáo) nên F5 hay mở
 * từ lịch sử đều dựng lại đúng luồng.
 */
import { Fragment, useEffect, useMemo, useState } from "react"
import Link from "next/link"
import { useIsMutating, useMutationState, useQuery } from "@tanstack/react-query"
import { Check, ChevronDown, CircleAlert, CircleCheck, PenLine, Search, X } from "lucide-react"
import { toast } from "sonner"
import { BrandMark } from "@/components/brand-mark"
import { ConfidenceMeter } from "@/components/ai/confidence-meter"
import { InsightPatterns } from "@/components/ai/insight-patterns"
import { FindingReview, RunningProgress } from "@/components/ai/investigation-card"
import { InvestigationActions } from "@/components/ai/investigation-actions"
import { Button } from "@/components/ui/button"
import { Message } from "@/components/ui/message"
import { Skeleton } from "@/components/ui/skeleton"
import { Spinner } from "@/components/ui/spinner"
import {
  AGENT_DECISION_KEY,
  type AgentDecisionVariables,
  useAgentDecision,
  useAgentRun,
  useAgentTimeline,
} from "@/hooks/use-agent"
import { ApiError, apiFetch } from "@/lib/api"
import { agentItemText, dedupeEvidence, humanizeAgentText, parseEvidence } from "@/lib/evidence"
import { decisionText } from "@/lib/explore"
import { useT } from "@/lib/i18n"
import { TOOL_LABELS } from "@/lib/investigation"
import type { AgentDecision, InsightsListResponse, PendingApproval } from "@/lib/types"
import { cn } from "@/lib/utils"

/** Báo cáo (insight đã quyết) của run — cùng query key với thẻ điều tra cũ. */
function useRunReport(runId: string | null, status: string | undefined) {
  return useQuery({
    queryKey: ["insights", "investigation", runId],
    queryFn: () => apiFetch<InsightsListResponse>("/api/insights"),
    enabled: runId != null && status === "completed",
    staleTime: 0,
  })
}

/** Bằng chứng của run đang xem: bản nháp chờ duyệt hoặc báo cáo đã lưu. */
export function useRunEvidence(runId: string | null) {
  const run = useAgentRun(runId)
  const reports = useRunReport(runId, run.data?.status)
  const report = reports.data?.items.find((item) => item.run_id === runId) ?? null
  const pending = run.data?.pending_approval ?? null
  const evidence = useMemo(
    () => dedupeEvidence(pending?.evidence ?? report?.evidence ?? []),
    [pending, report],
  )
  return { run, report, pending, evidence, title: pending?.insight.title ?? report?.title ?? null }
}

/** Nhãn ngắn cho chip trích dẫn: loại bước kiểm tra, rơi về tiêu đề rút gọn. */
function citationLabel(statement: string): string {
  const view = parseEvidence(statement)
  const label = view.kind || view.title || "Bằng chứng"
  return label.length > 28 ? `${label.slice(0, 27)}…` : label
}

function AssistantRow({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <Message align="start" className={cn("gap-3", className)}>
      <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full border bg-card">
        <BrandMark className="size-4" />
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-3 pt-0.5">{children}</div>
    </Message>
  )
}

const DECISION_TONE: Record<string, { icon: typeof Check; className: string }> = {
  approve: { icon: Check, className: "border-leaf-line bg-leaf-soft/70 text-leaf-ink" },
  edit: { icon: PenLine, className: "border-sun-line bg-sun-soft/70 text-sun-ink" },
  investigate_more: { icon: Search, className: "border-sky-line bg-sky-soft/70 text-sky-ink" },
  reject: { icon: X, className: "border-coral-line bg-coral-soft/70 text-coral-ink" },
}

function UserBubble({ children, action }: { children: React.ReactNode; action?: string }) {
  const tone = action ? DECISION_TONE[action] : undefined
  const Icon = tone?.icon
  return (
    <Message align="end">
      <div
        className={cn(
          "flex max-w-[85%] items-start gap-2 rounded-2xl border px-4 py-2.5 text-sm leading-relaxed whitespace-pre-wrap wrap-break-word",
          tone?.className ?? "border-transparent bg-secondary text-secondary-foreground",
        )}
      >
        {Icon ? <Icon className="mt-0.5 size-4 shrink-0" aria-hidden /> : null}
        <span className="min-w-0">{children}</span>
      </div>
    </Message>
  )
}

type Evidence = ReturnType<typeof dedupeEvidence<{ evidence_id?: string; statement: string }>>

function DraftBody({
  title,
  finding,
  confidence,
  hypothesis,
  limitations,
  affectedContext,
  evidence,
  onCite,
}: {
  title: string
  finding: string
  confidence?: number | null
  hypothesis?: string | null
  limitations?: unknown[]
  /** insights.affected_context — plan 47 có `patterns` (cơ chế + trích dẫn). */
  affectedContext?: unknown
  evidence: Evidence
  onCite?: (index: number | null) => void
}) {
  const t = useT().explore.turn
  const [showLimits, setShowLimits] = useState(false)
  return (
    <article className="flex min-w-0 flex-col gap-3">
      <h3 className="font-heading text-xl leading-snug">{title}</h3>
      {confidence != null ? <ConfidenceMeter value={confidence} /> : null}
      <p className="text-[0.9375rem] leading-relaxed whitespace-pre-wrap">{humanizeAgentText(finding)}</p>
      <InsightPatterns context={affectedContext} />
      {evidence.length && onCite ? (
        <div className="flex flex-wrap items-center gap-1.5" aria-label={t.basedOn}>
          <span className="text-xs text-muted-foreground">{t.basedOn}</span>
          {evidence.slice(0, 6).map(({ item }, i) => (
            <button
              key={item.evidence_id ?? i}
              type="button"
              onClick={() => onCite(i)}
              className="inline-flex max-w-full items-center gap-1 rounded-full border border-sky-line bg-sky-soft/50 px-2 py-0.5 text-xs text-sky-ink transition-colors hover:bg-sky-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
            >
              <span className="font-mono">{i + 1}</span>
              <span className="truncate">{citationLabel(item.statement)}</span>
            </button>
          ))}
          {evidence.length > 6 ? (
            <Button size="xs" variant="ghost" onClick={() => onCite(6)}>
              +{evidence.length - 6}
            </Button>
          ) : null}
        </div>
      ) : null}
      {hypothesis ? (
        <p className="border-l-2 border-sun-line pl-3 text-sm text-muted-foreground">
          {t.hypothesis} {humanizeAgentText(hypothesis)}
        </p>
      ) : null}
      {limitations?.length ? (
        <div className="flex flex-col gap-2">
          <Button
            size="sm"
            variant="ghost"
            className="-ml-2 self-start"
            aria-expanded={showLimits}
            onClick={() => setShowLimits(!showLimits)}
          >
            <ChevronDown data-icon="inline-start" className={cn("transition-transform", showLimits && "rotate-180")} />
            {t.limits(limitations.length)}
          </Button>
          {showLimits ? (
            <ul className="flex list-disc flex-col gap-1 pl-5 text-xs text-muted-foreground">
              {limitations.map((text, i) => (
                <li key={i}>{agentItemText(text)}</li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </article>
  )
}

/** Bản nháp đã qua một lượt "Điều tra thêm" — gập lại, mở khi cần đối chiếu. */
function EarlierDraft({ index, title, finding, confidence }: {
  index: number; title: string; finding: string; confidence: number | null
}) {
  const t = useT().explore.turn
  const [open, setOpen] = useState(false)
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex min-w-0 items-center gap-2 self-start rounded-md text-left text-sm text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
      >
        <span className="shrink-0 font-mono text-xs uppercase">{t.draftEarlier(index)}</span>
        <span className="truncate font-medium text-foreground">{title}</span>
        <ChevronDown className={cn("size-4 shrink-0 transition-transform", open && "rotate-180")} aria-hidden />
        <span className="sr-only">{open ? t.hideDraft : t.showDraft}</span>
      </button>
      {open ? (
        <div className="rounded-lg border bg-muted/30 p-3">
          <DraftBody title={title} finding={finding} confidence={confidence} evidence={[]} />
        </div>
      ) : null}
    </div>
  )
}

export function InvestigationTurn({
  runId,
  question,
  independent,
  onRetry,
  onCite,
  onOpenActivity,
}: {
  runId: string
  /** Câu hỏi biết sẵn ở client (vừa gửi); thiếu thì đọc từ timeline. */
  question?: string | null
  /** Câu hỏi nối tiếp trong cùng cuộc trò chuyện — vẽ vạch phân cách. */
  independent?: boolean
  onRetry?: (question: string) => void
  onCite: (runId: string, index: number | null) => void
  onOpenActivity: (runId: string) => void
}) {
  const copy = useT().explore
  const t = copy.turn
  const { run, report, pending, evidence } = useRunEvidence(runId)
  const status = run.data?.status
  const running = status === "running"
  const timeline = useAgentTimeline(runId, running || status === "decision_processing")
  // Trạng thái đổi (chờ duyệt → đang chạy → xong) thì đọc lại các lượt duyệt.
  const refetchTimeline = timeline.refetch
  useEffect(() => {
    if (status) void refetchTimeline()
  }, [status, refetchTimeline])
  const reviews = useMemo(() => timeline.data?.reviews ?? [], [timeline.data])
  const asked = question || timeline.data?.question || pending?.question || null

  const decision = useAgentDecision()
  const submitting =
    useIsMutating({
      mutationKey: AGENT_DECISION_KEY,
      predicate: (m) => (m.state.variables as AgentDecisionVariables | undefined)?.runId === runId,
    }) > 0
  const sent = useMutationState({
    filters: {
      mutationKey: AGENT_DECISION_KEY,
      predicate: (m) =>
        m.state.status !== "error" && (m.state.variables as AgentDecisionVariables | undefined)?.runId === runId,
    },
    select: (m) => m.state.variables as AgentDecisionVariables,
  })
  const lastSent = sent.at(-1)
  // Bong bóng quyết định hiện ngay khi gửi, tới khi backend ghi lượt duyệt mới.
  const optimistic =
    lastSent && lastSent.knownReviews != null && timeline.data && reviews.length <= lastSent.knownReviews
      ? lastSent
      : null

  // Giữ bản nháp đang duyệt trên màn trong lúc "Điều tra thêm" chạy lại (backend
  // bỏ payload ngay) cho tới khi timeline có lượt duyệt chứa bản nháp đó.
  const [heldDraft, setHeldDraft] = useState<PendingApproval | null>(pending)
  if (pending && pending !== heldDraft) setHeldDraft(pending)
  const draft = pending && !running ? pending : optimistic ? heldDraft : null
  const gateOpen = Boolean(pending) && status === "pending_approval" && !submitting && !optimistic
  const saving = (submitting || status === "decision_processing") && !running

  const submit = (action: AgentDecision, editedInsight?: { title: string; finding: string }, reason?: string) => {
    decision.mutate(
      { runId, action, editedInsight, reason, knownReviews: reviews.length },
      {
        onSuccess: () => toast.info(action === "investigate_more" ? t.investigateSent : t.decisionSent),
        onError: () => toast.error(t.decisionFailed),
      },
    )
  }

  const completed = status === "completed"
  const failed = status === "failed" || status === "cancelled"
  const notFound = run.error instanceof ApiError && run.error.status === 404
  const cite = (index: number | null) => onCite(runId, index)

  return (
    <div className="flex flex-col gap-5" data-run={runId}>
      {independent ? (
        <div className="flex items-center gap-3 text-xs text-muted-foreground" role="separator">
          <span className="h-px flex-1 bg-border" />
          {t.independent}
          <span className="h-px flex-1 bg-border" />
        </div>
      ) : null}

      <UserBubble>
        {asked ?? (timeline.isPending ? <Skeleton className="h-4 w-48" /> : copy.untitled)}
      </UserBubble>

      {run.isError ? (
        <AssistantRow>
          <div className="flex flex-col items-start gap-2 text-sm">
            <p className="flex items-center gap-2">
              <CircleAlert className="size-4 text-coral-ink" aria-hidden />
              {notFound ? t.notFound : t.loadFailed}
            </p>
            {notFound ? null : (
              <Button size="sm" variant="outline" onClick={() => void run.refetch()}>
                {t.reconnect}
              </Button>
            )}
          </div>
        </AssistantRow>
      ) : null}

      {reviews.map((turn, i) => {
        const isFinal = completed && i === reviews.length - 1
        return (
          <Fragment key={`${turn.insight_id}-${turn.created_at}`}>
            <AssistantRow>
              {isFinal ? (
                <DraftBody
                  title={turn.draft_title}
                  finding={turn.draft_finding}
                  confidence={turn.finding_confidence ?? report?.finding_confidence}
                  hypothesis={report?.hypothesis?.statement}
                  limitations={report?.limitations}
                  affectedContext={report?.affected_context}
                  evidence={evidence}
                  onCite={cite}
                />
              ) : (
                <EarlierDraft
                  index={i + 1}
                  title={turn.draft_title}
                  finding={turn.draft_finding}
                  confidence={turn.finding_confidence}
                />
              )}
            </AssistantRow>
            <UserBubble action={turn.action}>{decisionText(turn, t.decisions)}</UserBubble>
          </Fragment>
        )
      })}

      {/* Run xong mà chưa đọc được lượt duyệt (dữ liệu cũ) — vẫn hiện kết luận. */}
      {completed && !reviews.length && report && !timeline.isPending && !optimistic ? (
        <AssistantRow>
          <DraftBody
            title={report.title}
            finding={report.finding}
            confidence={report.finding_confidence}
            hypothesis={report.hypothesis?.statement}
            limitations={report.limitations}
            affectedContext={report.affected_context}
            evidence={evidence}
            onCite={cite}
          />
        </AssistantRow>
      ) : null}

      {draft ? (
        <AssistantRow>
          <DraftBody
            title={draft.insight.title}
            finding={draft.insight.finding}
            confidence={draft.insight.finding_confidence}
            hypothesis={draft.insight.hypothesis_statement}
            limitations={draft.insight.limitations}
            affectedContext={draft.insight.affected_context}
            evidence={dedupeEvidence(draft.evidence)}
            onCite={cite}
          />
          {!draft.evidence.length ? <p className="text-sm text-muted-foreground">{t.noEvidence}</p> : null}
        </AssistantRow>
      ) : null}

      {gateOpen && pending ? (
        <AssistantRow>
          <FindingReview key={pending.insight_id ?? runId} pending={pending} busy={saving} onSubmit={submit} />
        </AssistantRow>
      ) : null}

      {optimistic ? (
        <UserBubble action={optimistic.action}>
          {decisionText(
            {
              action: optimistic.action,
              reason: optimistic.reason ?? null,
              edited_title: optimistic.editedInsight?.title ?? null,
            },
            t.decisions,
          )}
        </UserBubble>
      ) : null}

      {running && run.data ? (
        <AssistantRow>
          <RunningProgress
            startedAt={run.data.started_at}
            step={
              run.data.progress?.last_tool
                ? TOOL_LABELS[run.data.progress.last_tool] ?? "Đối chiếu dữ liệu"
                : "Đang xác định dữ liệu cần kiểm tra"
            }
            collected={run.data.progress?.evidence_count ?? 0}
            onRetry={asked && onRetry ? () => onRetry(asked) : undefined}
            onOpenActivity={() => onOpenActivity(runId)}
          />
        </AssistantRow>
      ) : null}

      {run.isPending ? (
        <AssistantRow>
          <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
            <Spinner />
            {t.runLoading}
          </p>
        </AssistantRow>
      ) : null}

      {saving ? (
        <AssistantRow>
          <p className="flex items-center gap-2 text-sm" role="status">
            <Spinner />
            {t.saving}
          </p>
        </AssistantRow>
      ) : null}

      {completed ? (
        <AssistantRow>
          <div className="flex flex-col gap-3">
            <p className="flex items-start gap-2 text-sm">
              <CircleCheck
                className={cn(
                  "mt-0.5 size-4 shrink-0",
                  report?.status === "rejected" ? "text-coral-ink" : "text-leaf-ink",
                )}
                aria-hidden
              />
              {report?.status === "rejected"
                ? t.savedRejected
                : report?.status === "edited"
                  ? t.savedEdited(report.title)
                  : report?.status === "approved"
                    ? t.savedApproved
                    : t.savedDone}
            </p>
            <Button size="sm" variant="outline" className="self-start" asChild>
              <Link href={report ? `/reports?report=${report.id}` : "/reports"}>{t.openReport}</Link>
            </Button>
            {report && (report.status === "approved" || report.status === "edited") ? (
              <InvestigationActions insightId={report.id} />
            ) : null}
          </div>
        </AssistantRow>
      ) : null}

      {failed ? (
        <AssistantRow>
          <div className="flex flex-col items-start gap-2 rounded-lg border border-coral-line bg-coral-soft/40 p-3 text-sm">
            <p className="flex items-center gap-2 font-medium text-coral-ink">
              <CircleAlert className="size-4" aria-hidden />
              {t.failedTitle}
            </p>
            <p className="text-muted-foreground">{t.failedBody}</p>
            {asked && onRetry ? (
              <Button size="sm" variant="outline" onClick={() => onRetry(asked)}>
                {t.retry}
              </Button>
            ) : null}
          </div>
        </AssistantRow>
      ) : null}
    </div>
  )
}
