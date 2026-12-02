"use client"
import { useMemo, useState } from "react"
import { History } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { Skeleton } from "@/components/ui/skeleton"
import { useAgentRuns } from "@/hooks/use-agent"
import { filterHistory, groupHistory } from "@/lib/explore"
import { useAppLang, useT, type AppLang } from "@/lib/i18n"
import type { AgentRunSummary } from "@/lib/types"
import { cn } from "@/lib/utils"

const STATUS_DOT: Record<string, string> = {
  running: "bg-sky animate-pulse motion-reduce:animate-none",
  pending_approval: "bg-sun",
  completed: "bg-leaf",
  failed: "bg-coral",
  cancelled: "bg-muted-foreground/50",
}

const LOCALE: Record<AppLang, string> = { vi: "vi-VN", en: "en-US" }

function timeOf(iso: string, lang: AppLang): string {
  return new Date(iso).toLocaleTimeString(LOCALE[lang], { hour: "2-digit", minute: "2-digit" })
}

function dateOf(iso: string, lang: AppLang): string {
  return new Date(iso).toLocaleDateString(LOCALE[lang], { day: "2-digit", month: "2-digit" })
}

/** Một câu đã hỏi: câu hỏi (hoặc tiêu đề kết luận) + chấm trạng thái + giờ. */
function HistoryRow({ item, active, onOpen, showDate }: {
  item: AgentRunSummary; active: boolean; onOpen: (runId: string) => void; showDate?: boolean
}) {
  const t = useT().explore
  const lang = useAppLang()
  const status = t.status[item.status] ?? item.status
  return (
    <button
      type="button"
      onClick={() => onOpen(item.run_id)}
      aria-current={active ? "true" : undefined}
      className={cn(
        "group flex w-full min-w-0 items-start gap-2.5 rounded-lg px-2.5 py-2 text-left transition-colors hover:bg-accent/70 focus-visible:outline-2 focus-visible:outline-ring",
        active && "bg-accent",
      )}
    >
      <span
        className={cn("mt-1.5 size-2 shrink-0 rounded-full", STATUS_DOT[item.status] ?? "bg-muted-foreground/50")}
        aria-hidden
      />
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="line-clamp-2 text-sm leading-snug">{item.question ?? item.title ?? t.untitled}</span>
        <span className="truncate text-xs text-muted-foreground">
          {status} · {showDate ? `${dateOf(item.started_at, lang)} ` : ""}
          {timeOf(item.started_at, lang)}
        </span>
      </span>
    </button>
  )
}

/** Nút "Lịch sử" ở đầu khung chat: danh sách câu đã hỏi, tìm được, mở lại được. */
export function HistoryButton({ productId, activeRunIds, onOpen }: {
  productId: string | null; activeRunIds: string[]; onOpen: (runId: string) => void
}) {
  const t = useT().explore
  const runs = useAgentRuns(productId)
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const groups = useMemo(
    () => groupHistory(filterHistory(runs.data?.items ?? [], query), t.groups),
    [runs.data, query, t.groups],
  )
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button size="sm" variant="ghost" disabled={!productId}>
          <History data-icon="inline-start" />
          {t.history}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[min(24rem,calc(100vw-2rem))] gap-2 p-2">
        <p className="px-2 pt-1 text-xs font-medium text-muted-foreground">{t.historyTitle}</p>
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t.historySearch}
          aria-label={t.historySearch}
          className="h-8"
        />
        <div className="flex max-h-[min(26rem,60vh)] flex-col gap-2 overflow-y-auto">
          {runs.isPending ? (
            <div className="flex flex-col gap-2 p-2">
              <Skeleton className="h-9" />
              <Skeleton className="h-9" />
            </div>
          ) : runs.isError ? (
            <p className="p-2 text-sm text-muted-foreground">{t.historyLoadFailed}</p>
          ) : !runs.data?.items.length ? (
            <p className="p-2 text-sm text-muted-foreground">{t.historyEmpty}</p>
          ) : !groups.length ? (
            <p className="p-2 text-sm text-muted-foreground">{t.historyNoMatch}</p>
          ) : (
            groups.map((group) => (
              <section key={group.label} aria-label={group.label} className="flex flex-col">
                <h3 className="px-2.5 pt-1 pb-0.5 text-[11px] font-medium tracking-wide text-muted-foreground uppercase">
                  {group.label}
                </h3>
                {group.items.map((item) => (
                  <HistoryRow
                    key={item.run_id}
                    item={item}
                    active={activeRunIds.includes(item.run_id)}
                    showDate={group.label === t.groups.older || group.label === t.groups.week}
                    onOpen={(runId) => {
                      setOpen(false)
                      onOpen(runId)
                    }}
                  />
                ))}
              </section>
            ))
          )}
        </div>
      </PopoverContent>
    </Popover>
  )
}

/** "Câu hỏi gần đây" trên empty state — lối vào nhanh lại cuộc điều tra cũ. */
export function RecentQuestions({ productId, onOpen, limit = 5 }: {
  productId: string | null; onOpen: (runId: string) => void; limit?: number
}) {
  const t = useT().explore
  const runs = useAgentRuns(productId)
  const items = (runs.data?.items ?? []).slice(0, limit)
  if (!items.length) return null
  return (
    <section aria-labelledby="recent-questions" className="flex flex-col gap-1">
      <h2 id="recent-questions" className="px-2.5 text-xs font-medium text-muted-foreground">
        {t.recent}
      </h2>
      <div className="grid gap-0.5 sm:grid-cols-2">
        {items.map((item) => (
          <HistoryRow key={item.run_id} item={item} active={false} onOpen={onOpen} showDate />
        ))}
      </div>
    </section>
  )
}
