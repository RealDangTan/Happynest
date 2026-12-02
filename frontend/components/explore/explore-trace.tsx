"use client"
/**
 * Tab Trace của sidebar (plan 45): sơ đồ graph UNDERSTAND + node đang chạy,
 * dựng từ checkpoint LangGraph. Để trình bày với hội đồng: agent đang ở đâu,
 * đã gọi công cụ nào, vì sao rẽ nhánh.
 */
import { Fragment } from "react"
import { ArrowDown, Check, Hourglass, RefreshCw } from "lucide-react"
import { Spinner } from "@/components/ui/spinner"
import { useAgentGraph, useAgentRuns } from "@/hooks/use-agent"
import { useProduct } from "@/hooks/use-product"
import { useT } from "@/lib/i18n"
import type { AgentGraph, AgentGraphStep } from "@/lib/types"
import { cn } from "@/lib/utils"

const LOOP = ["planner", "dispatch", "evaluator"]

type NodeState = "idle" | "done" | "running" | "waiting"

function nodeState(node: string, steps: AgentGraphStep[]): { state: NodeState; count: number; lastMs: number | null } {
  const mine = steps.filter((s) => s.node === node)
  const last = mine.at(-1)
  return {
    state: !last ? "idle" : last.status,
    count: mine.length,
    lastMs: [...mine].reverse().find((s) => s.duration_ms != null)?.duration_ms ?? null,
  }
}

const STATE_CLASS: Record<NodeState, string> = {
  idle: "border-border text-muted-foreground",
  done: "border-leaf-line bg-leaf-soft/15 text-foreground",
  running: "border-sky-line bg-sky-soft/25 text-foreground ring-2 ring-sky-line/60",
  waiting: "border-sun-line bg-sun-soft/25 text-foreground ring-2 ring-sun-line/60",
}

function NodeCard({ node, steps }: { node: string; steps: AgentGraphStep[] }) {
  const t = useT().tracePanel
  const { state, count, lastMs } = nodeState(node, steps)
  const [label, hint] = t.nodes[node] ?? [node, ""]
  return (
    <div
      className={cn("flex items-start gap-2 rounded-lg border px-2.5 py-2 transition-colors", STATE_CLASS[state])}
      aria-current={state === "running" || state === "waiting" ? "step" : undefined}
    >
      <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center">
        {state === "running" ? <Spinner className="size-3.5" /> : null}
        {state === "waiting" ? <Hourglass className="size-3.5 text-sun-ink" aria-hidden /> : null}
        {state === "done" ? <Check className="size-3.5 text-leaf" aria-hidden /> : null}
        {state === "idle" ? <span className="size-1.5 rounded-full bg-muted-foreground/40" aria-hidden /> : null}
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-1.5 text-[13px] font-medium">
          <span className="truncate">{label}</span>
          {count > 1 ? (
            <span className="rounded-full bg-muted px-1.5 font-mono text-[10px] leading-4">×{count}</span>
          ) : null}
          {lastMs != null && state !== "running" ? (
            <span className="ml-auto font-mono text-[10px] font-normal text-muted-foreground">{t.seconds(lastMs)}</span>
          ) : null}
        </span>
        <span className="block text-[11px] leading-snug text-muted-foreground">{hint}</span>
      </span>
    </div>
  )
}

function Arrow({ label }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-1 py-0.5 text-muted-foreground" aria-hidden>
      <ArrowDown className="size-3.5" />
      {label ? <span className="text-[10px]">{label}</span> : null}
    </div>
  )
}

function stepDetail(step: AgentGraphStep, t: ReturnType<typeof useT>["tracePanel"]): string {
  const parts: string[] = []
  if (step.node === "planner") {
    parts.push(step.action === "synthesize" ? t.detail.synthesize : step.tool ? t.detail.tool(step.tool) : "")
  } else if (step.node === "dispatch") {
    if (step.tool) parts.push(t.detail.tool(step.tool))
    if (step.tool_ok === false) parts.push(t.detail.toolFailed)
  } else if (step.node === "evaluator") {
    if (step.sufficient != null) parts.push(step.sufficient ? t.detail.sufficient : t.detail.insufficient)
  } else if (step.node === "apply_decision" && step.final_status) {
    parts.push(t.detail.final(step.final_status))
  }
  return parts.filter(Boolean).join(" · ")
}

function Block({ label, text, tone }: { label: string; text: string; tone?: string }) {
  return (
    <div>
      <p className="pb-0.5 text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">{label}</p>
      <pre className={cn("max-h-48 overflow-auto rounded-md bg-muted px-2 py-1.5 font-mono text-[11px] leading-snug break-words whitespace-pre-wrap", tone)}>
        {text}
      </pre>
    </div>
  )
}

/** Một bước như dòng log debug: gập/mở để xem suy luận, đầu vào, đầu ra. */
function StepLog({ step, defaultOpen }: { step: AgentGraphStep; defaultOpen: boolean }) {
  const t = useT().tracePanel
  const detail = stepDetail(step, t)
  const hasBody = Boolean(step.thought || step.input || step.output)
  return (
    <li className="rounded-lg border bg-card text-xs">
      <details open={defaultOpen && hasBody} className="group">
        <summary className="flex cursor-pointer list-none items-baseline gap-2 px-2.5 py-1.5 [&::-webkit-details-marker]:hidden">
          <span className="w-5 shrink-0 text-right font-mono text-[10px] text-muted-foreground">{step.seq + 1}</span>
          <span className="min-w-0 flex-1">
            <span className="font-medium">{(t.nodes[step.node] ?? [step.node])[0]}</span>
            {detail ? <span className="text-muted-foreground"> — {detail}</span> : null}
          </span>
          <span className="shrink-0 font-mono text-[10px] text-muted-foreground">
            {step.duration_ms != null ? t.seconds(step.duration_ms) : t.status[step.status]}
          </span>
        </summary>
        {hasBody ? (
          <div className="flex flex-col gap-2 border-t px-2.5 py-2">
            {step.thought ? <Block label={t.thought} text={step.thought} /> : null}
            {step.input ? <Block label={t.input} text={step.input} /> : null}
            {step.output ? <Block label={t.output} text={step.output} /> : null}
          </div>
        ) : null}
      </details>
    </li>
  )
}

function Graph({ data }: { data: AgentGraph }) {
  const t = useT().tracePanel
  const rounds = data.steps.filter((s) => s.node === "planner").length
  return (
    <div className="flex flex-col">
      <NodeCard node="load_context" steps={data.steps} />
      <Arrow />
      <div className="rounded-xl border border-dashed border-border p-2">
        <p className="flex items-center gap-1 px-1 pb-1.5 text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">
          <RefreshCw className="size-3" aria-hidden />
          Loop{rounds ? ` · ${rounds}` : ""}
        </p>
        {LOOP.map((node, i) => (
          <Fragment key={node}>
            {i > 0 ? <Arrow /> : null}
            <NodeCard node={node} steps={data.steps} />
          </Fragment>
        ))}
      </div>
      <Arrow label="synthesize" />
      <NodeCard node="synthesizer" steps={data.steps} />
      <Arrow />
      <NodeCard node="persist_insight" steps={data.steps} />
      <Arrow />
      <NodeCard node="apply_decision" steps={data.steps} />
      <p className="px-1 pt-1.5 text-[10px] text-muted-foreground">
        apply_decision → planner (investigate_more)
      </p>
      <h3 className="px-1 pt-4 pb-1.5 text-[11px] font-semibold tracking-wider text-muted-foreground uppercase">
        {t.stepsTitle}
      </h3>
      <ol className="flex flex-col gap-1.5 pb-4">
        {[...data.steps].reverse().slice(0, 40).map((step, index) => (
          <StepLog key={step.seq} step={step} defaultOpen={index === 0} />
        ))}
      </ol>
    </div>
  )
}

export function ExploreTrace({ runId }: { runId: string | null }) {
  const t = useT().tracePanel
  const { productId } = useProduct()
  const runs = useAgentRuns(productId)
  const listed = runs.data?.items.find((r) => r.run_id === runId)
  // Poll nhanh khi run (theo danh sách) còn chạy; graph tự dừng khi run_status đổi.
  const graph = useAgentGraph(runId, listed ? listed.status === "running" : true)
  const data = graph.data
  const live = data?.run_status === "running" && data.current_node !== "persist_insight"
  const head = data?.current_node ? (t.nodes[data.current_node] ?? [data.current_node])[0] : null

  if (!runId) return <p className="text-sm text-muted-foreground">{t.noRun}</p>
  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs text-muted-foreground">{t.subtitle}</p>
      <div className="flex items-center gap-2 rounded-md bg-muted px-2.5 py-1.5 text-xs">
        <span
          className={cn("size-2 shrink-0 rounded-full", live ? "animate-pulse bg-sky motion-reduce:animate-none" : "bg-muted-foreground/40")}
          aria-hidden
        />
        <span className="min-w-0 flex-1 truncate" title={listed?.question ?? undefined}>
          {listed?.question ?? t.following}
        </span>
        <span className="shrink-0 font-medium">
          {live && head ? head : live ? t.live : data?.current_node ? t.status.waiting : t.idle}
        </span>
      </div>
      {graph.isPending ? (
        <Spinner />
      ) : graph.isError ? (
        <p className="text-sm text-muted-foreground">{t.loadFailed}</p>
      ) : !data || !data.steps.length ? (
        <p className="text-sm text-muted-foreground">{t.noSteps}</p>
      ) : (
        <Graph data={data} />
      )}
    </div>
  )
}
