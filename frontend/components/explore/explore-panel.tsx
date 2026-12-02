"use client"
/**
 * Panel bên của cuộc trò chuyện (kiểu artifact của Claude): Dữ liệu · Nguồn ·
 * Hoạt động. Dữ liệu = phạm vi xem + 4 cách xem; Nguồn = bằng chứng của câu hỏi
 * đang xem (chip trích dẫn mở đúng mục); Hoạt động = trạng thái + AiTrace.
 */
import { useEffect, useId } from "react"
import { Maximize2, Minimize2, X } from "lucide-react"
import { AiTrace } from "@/components/ai/ai-trace"
import { EvidenceCard } from "@/components/ai/evidence-card"
import { Button } from "@/components/ui/button"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { ExploreDataViews, ScopePicker, useScopeSummary, type ExploreData } from "@/components/explore/explore-data"
import { ExploreTrace } from "@/components/explore/explore-trace"
import { useRunEvidence } from "@/components/explore/investigation-turn"
import type { ExplorePanelTab } from "@/lib/explore"
import { useT } from "@/lib/i18n"
import { cn } from "@/lib/utils"

function SourcesView({ runId, focus }: { runId: string | null; focus: number | null }) {
  const t = useT().explore.panel
  const uid = useId()
  const { evidence, title } = useRunEvidence(runId)
  useEffect(() => {
    if (focus == null) return
    const frame = requestAnimationFrame(() => {
      document.getElementById(`${uid}-src-${focus}`)?.scrollIntoView({ block: "start", behavior: "smooth" })
    })
    return () => cancelAnimationFrame(frame)
  }, [focus, uid, evidence.length])
  if (!runId) return <p className="text-sm text-muted-foreground">{t.noRun}</p>
  if (!evidence.length) return <p className="text-sm text-muted-foreground">{t.sourcesEmpty}</p>
  return (
    <div className="flex flex-col gap-3">
      {title ? <p className="text-xs text-muted-foreground">{t.sourcesFor(title)}</p> : null}
      <ol className="flex flex-col gap-3">
        {evidence.map(({ item, repeats }, i) => (
          <li key={item.evidence_id ?? i} id={`${uid}-src-${i}`} className="scroll-mt-4">
            <EvidenceCard
              statement={item.statement}
              index={i + 1}
              repeats={repeats}
              className={cn(focus === i && "border-sky-line ring-2 ring-sky-soft")}
            />
          </li>
        ))}
      </ol>
    </div>
  )
}

function ActivityView({ runId }: { runId: string | null }) {
  const copy = useT().explore
  const t = copy.panel
  const { run } = useRunEvidence(runId)
  if (!runId) return <p className="text-sm text-muted-foreground">{t.noRun}</p>
  const data = run.data
  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs text-muted-foreground">{t.activityHint}</p>
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-xs">
        <dt className="text-muted-foreground">{t.activityStatus}</dt>
        <dd>{data ? copy.status[data.status] ?? data.status : "…"}</dd>
        <dt className="text-muted-foreground">{t.activityRun}</dt>
        <dd className="font-mono break-all">{runId}</dd>
      </dl>
      {data?.error ? <p className="text-xs break-words text-destructive">{data.error}</p> : null}
      <AiTrace runId={runId} active={data?.status === "running"} startedAt={data?.started_at} />
    </div>
  )
}

export function ExplorePanel({
  tab,
  onTab,
  data,
  runId,
  focusSource,
  onAsk,
  onClose,
  wide,
  onToggleWide,
  className,
}: {
  tab: ExplorePanelTab
  onTab: (tab: ExplorePanelTab) => void
  data: ExploreData
  /** Câu hỏi đang xem chi tiết (Nguồn/Hoạt động). */
  runId: string | null
  focusSource: number | null
  onAsk: (question: string) => void
  onClose: () => void
  wide?: boolean
  onToggleWide?: () => void
  className?: string
}) {
  const t = useT().explore.panel
  const summary = useScopeSummary(data)
  return (
    <div className={cn("flex min-h-0 min-w-0 flex-1 flex-col", className)}>
      <div className="flex shrink-0 items-center gap-1 border-b px-3 py-2">
        <Tabs value={tab} onValueChange={(value) => onTab(value as ExplorePanelTab)} className="min-w-0 flex-1">
          <TabsList variant="line" className="h-8">
            <TabsTrigger value="data">{t.data}</TabsTrigger>
            <TabsTrigger value="sources">{t.sources}</TabsTrigger>
            <TabsTrigger value="activity">{t.activity}</TabsTrigger>
            <TabsTrigger value="trace">{t.trace}</TabsTrigger>
          </TabsList>
        </Tabs>
        {onToggleWide ? (
          <Button
            size="icon-sm"
            variant="ghost"
            className="hidden lg:inline-flex"
            onClick={onToggleWide}
            aria-label={wide ? t.narrow : t.widen}
            title={wide ? t.narrow : t.widen}
          >
            {wide ? <Minimize2 /> : <Maximize2 />}
          </Button>
        ) : null}
        <Button size="icon-sm" variant="ghost" onClick={onClose} aria-label={t.close} title={t.close}>
          <X />
        </Button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
        {tab === "data" ? (
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <ScopePicker data={data} />
            </div>
            <p className="text-xs text-muted-foreground">{summary}</p>
            <ExploreDataViews data={data} compact onAsk={onAsk} />
          </div>
        ) : tab === "sources" ? (
          <SourcesView runId={runId} focus={focusSource} />
        ) : tab === "trace" ? (
          <ExploreTrace runId={runId} />
        ) : (
          <ActivityView runId={runId} />
        )}
      </div>
    </div>
  )
}
