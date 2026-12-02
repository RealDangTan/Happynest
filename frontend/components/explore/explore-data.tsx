"use client"
/**
 * Phần dữ liệu của màn Khám phá (plan 44): phạm vi xem + Đám mây chủ đề / Xu
 * hướng / Chủ đề / Bảng + phản hồi gốc của chủ đề đang chọn. Một hook giữ state,
 * hai cách bày: rộng ở empty state (dẫn người dùng đặt câu hỏi) và gọn trong
 * panel bên khi đã vào cuộc trò chuyện.
 */
import { useMemo, useState } from "react"
import Link from "next/link"
import { useQuery } from "@tanstack/react-query"
import {
  getCoreRowModel,
  getFacetedRowModel,
  getFacetedUniqueValues,
  getFilteredRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useLegacyTable,
  type LegacyColumnDef,
} from "@tanstack/react-table/legacy"
import { ChevronDown, Database, Sparkles } from "lucide-react"
import { SentimentIndicator } from "@/components/sentiment-indicator"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { Spinner } from "@/components/ui/spinner"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { DataTable, DataTableColumnHeader, DataTablePagination, DataTableToolbar } from "@/components/data-table"
import { FeedbackTrends, feedbackDay, type TrendRange } from "@/components/feedback-trends"
import { TopicPills } from "@/components/topic-pills"
import { useInvestigationSession } from "@/hooks/use-investigation-session"
import { useTaxonomy } from "@/hooks/use-taxonomy"
import { apiFetch } from "@/lib/api"
import { scopeLine, shortDate, topTopics, topicLabeler } from "@/lib/graph"
import { useT } from "@/lib/i18n"
import { SEVERITY_LABEL } from "@/lib/labels"
import { multiSelectFilterFn, severitySortFn } from "@/lib/table-sorts"
import { SEVERITY_TONE } from "@/lib/tone"
import type { Feedback, FeedbackListResponse, ImportRecord, Severity } from "@/lib/types"
import { cn } from "@/lib/utils"

function useImportFeedbacks(importIds: string[]) {
  return useQuery({
    queryKey: ["data-graph", "feedbacks", "scope", importIds],
    queryFn: async () => {
      const results = await Promise.all(
        importIds.map((id) => apiFetch<FeedbackListResponse>(`/api/feedbacks?import_id=${id}&limit=100`)),
      )
      return {
        items: results.flatMap((r) => r.items),
        partial: results.some((r) => r.total > r.items.length),
      }
    },
    enabled: importIds.length > 0,
    staleTime: 30_000,
  })
}

/** State dữ liệu khám phá theo sản phẩm; phạm vi + chủ đề + tab giữ trong phiên. */
export function useExploreData(productId: string | null, initialImportId: string | null, initialTopic: string) {
  const taxonomyQuery = useTaxonomy(productId)
  const topicLabel = useMemo(() => topicLabeler(taxonomyQuery.data?.items ?? []), [taxonomyQuery.data])
  const importsQuery = useQuery({
    queryKey: ["imports", "data-graph", productId],
    queryFn: () =>
      apiFetch<{ items: ImportRecord[] }>(`/api/imports?limit=50&product_id=${productId}&status=imported`),
    enabled: productId != null,
    staleTime: 30_000,
  })
  const imports = useMemo(() => importsQuery.data?.items ?? [], [importsQuery.data])
  const [scope, setScope] = useInvestigationSession<string[] | null>(
    "scope", productId, initialImportId ? [initialImportId] : null,
  )
  // null = chưa chọn phạm vi → mặc định toàn bộ file đã nhập.
  const effectiveScope = useMemo(() => scope ?? imports.map((i) => i.id), [scope, imports])
  const [view, setView] = useInvestigationSession("view", productId, "cloud")
  const [selectedTopic, setSelectedTopic] = useInvestigationSession<string>("topic", productId, initialTopic)
  const [trendRange, setTrendRange] = useState<TrendRange | null>(null)

  const feedbacks = useImportFeedbacks(effectiveScope)
  const items = useMemo(() => (feedbacks.data?.items ?? []).filter((f) => Boolean(f.ai_analysis)), [feedbacks.data])
  const pendingExcluded = (feedbacks.data?.items.length ?? 0) - items.length
  const dates = useMemo(() => items.map((f) => f.occurred_at.slice(0, 10)).sort(), [items])
  const words = useMemo(() => topTopics(items), [items])

  // Số liệu chỉ đúng khi cả danh sách file lẫn phản hồi đã về (QA HN-006).
  const scopeLoading =
    productId == null || importsQuery.isPending || (effectiveScope.length > 0 && feedbacks.isPending)
  const noAnalyzed = !scopeLoading && !feedbacks.isError && items.length === 0
  const canAsk = !scopeLoading && !feedbacks.isError && items.length > 0

  const applyScope = (ids: string[]) => {
    setScope(ids)
    setSelectedTopic("")
    setTrendRange(null)
  }

  return {
    productId, imports, effectiveScope, applyScope, feedbacks, items, pendingExcluded, dates, words,
    topicLabel, view, setView, selectedTopic, setSelectedTopic, trendRange, setTrendRange,
    scopeLoading, noAnalyzed, canAsk,
  }
}

export type ExploreData = ReturnType<typeof useExploreData>

/** Một dòng mô tả phạm vi đang xem (số file, khoảng ngày, số đã phân loại). */
export function useScopeSummary(data: ExploreData): string {
  const t = useT().graph
  if (data.scopeLoading) return t.scopeLoading
  if (data.effectiveScope.length === 0) return t.scopeEmpty
  return scopeLine(
    data.effectiveScope.length, data.dates[0] ?? "—", data.dates.at(-1) ?? "—", data.items.length, data.pendingExcluded,
  )
}

/** Chọn file để giới hạn phạm vi xem — popover gọn thay cột "Bộ dữ liệu" cũ. */
export function ScopePicker({ data, align = "start" }: { data: ExploreData; align?: "start" | "end" }) {
  const t = useT().explore
  const [open, setOpen] = useState(false)
  const [checked, setChecked] = useState<Set<string>>(new Set())
  const picked = data.effectiveScope.filter((id) => data.imports.some((i) => i.id === id)).length
  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        if (next) setChecked(new Set(data.effectiveScope))
        setOpen(next)
      }}
    >
      <PopoverTrigger asChild>
        <Button size="sm" variant="outline" className="max-w-full">
          <Database data-icon="inline-start" />
          <span className="truncate">{t.scopeButton(picked, data.imports.length)}</span>
          <ChevronDown data-icon="inline-end" />
        </Button>
      </PopoverTrigger>
      <PopoverContent align={align} className="w-80 gap-3 p-3">
        <p className="text-xs text-muted-foreground">{t.scopeHint}</p>
        <div className="flex max-h-64 flex-col gap-0.5 overflow-y-auto">
          {data.imports.map((item) => (
            <label
              key={item.id}
              className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-accent/60"
            >
              <Checkbox
                checked={checked.has(item.id)}
                onCheckedChange={() =>
                  setChecked((old) => {
                    const next = new Set(old)
                    if (next.has(item.id)) next.delete(item.id)
                    else next.add(item.id)
                    return next
                  })
                }
                aria-label={item.original_filename ?? item.id}
              />
              <span className="min-w-0 flex-1 truncate">{item.original_filename ?? "Lô dữ liệu"}</span>
            </label>
          ))}
          {data.imports.length === 0 ? <p className="px-2 py-1 text-sm text-muted-foreground">{t.noImports}</p> : null}
        </div>
        <div className="flex items-center justify-between gap-2">
          <Button size="sm" variant="ghost" asChild>
            <Link href="/vault">{t.openVault}</Link>
          </Button>
          <Button
            size="sm"
            disabled={checked.size === 0}
            onClick={() => {
              data.applyScope([...checked])
              setOpen(false)
            }}
          >
            {t.applyScope}
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  )
}

/** Tab Bảng — duyệt TOÀN BỘ items trong scope với search/sort/facet/phân trang. */
function ScopeTable({ items, topicLabel }: { items: Feedback[]; topicLabel: (topic: string) => string }) {
  const columns = useMemo<LegacyColumnDef<Feedback>[]>(
    () => [
      {
        id: "content",
        enableSorting: false,
        enableHiding: false,
        meta: { thClassName: "w-[42%]" },
        header: "Feedback",
        cell: ({ row }) => (
          <Link href={`/feedbacks/${row.original.id}`} className="line-clamp-2 block max-w-md text-sm hover:underline">
            {row.original.feedback_text}
          </Link>
        ),
      },
      {
        id: "topics",
        enableSorting: false,
        meta: { label: "Topic" },
        header: ({ column }) => <DataTableColumnHeader column={column} title="Topic" />,
        cell: ({ row }) => (
          <TopicPills
            topics={row.original.ai_analysis?.topics}
            uncategorized={Boolean(row.original.ai_analysis?.uncategorized)}
            label={topicLabel}
          />
        ),
      },
      {
        id: "sentiment",
        accessorFn: (f: Feedback) => f.ai_analysis?.sentiment ?? "",
        enableSorting: false,
        filterFn: multiSelectFilterFn,
        meta: { label: "Sentiment" },
        header: ({ column }) => <DataTableColumnHeader column={column} title="Sentiment" />,
        cell: ({ row }) => <SentimentIndicator value={row.original.ai_analysis?.sentiment} />,
      },
      {
        id: "severity",
        accessorFn: (f: Feedback) => f.ai_analysis?.severity ?? "",
        filterFn: multiSelectFilterFn,
        sortingFn: severitySortFn,
        sortDescFirst: true,
        meta: { label: "Severity" },
        header: ({ column }) => <DataTableColumnHeader column={column} title="Severity" />,
        cell: ({ row }) => {
          const severity = row.original.ai_analysis?.severity
          return severity ? (
            <Badge variant={SEVERITY_TONE[severity] ?? "secondary"}>
              {SEVERITY_LABEL.vi[severity as Severity] ?? severity}
            </Badge>
          ) : (
            "—"
          )
        },
      },
      {
        id: "occurred_at",
        accessorFn: (f: Feedback) => f.occurred_at,
        meta: { label: "Occurred" },
        header: ({ column }) => <DataTableColumnHeader column={column} title="Occurred" />,
        cell: ({ row }) => (
          <span className="font-mono text-xs whitespace-nowrap">{shortDate(row.original.occurred_at)}</span>
        ),
      },
    ],
    [topicLabel],
  )

  const table = useLegacyTable({
    data: items,
    columns,
    enableMultiSort: false,
    getCoreRowModel: getCoreRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
    getFacetedRowModel: getFacetedRowModel(),
    getFacetedUniqueValues: getFacetedUniqueValues(),
    globalFilterFn: "includesString",
    initialState: {
      sorting: [{ id: "occurred_at", desc: true }],
      pagination: { pageIndex: 0, pageSize: 20 },
    },
  })

  return (
    <div className="flex min-w-0 flex-col gap-3">
      <DataTableToolbar
        table={table}
        filters={[
          {
            columnId: "sentiment",
            title: "Sentiment",
            options: ["positive", "neutral", "negative", "mixed"].map((value) => ({
              value,
              label: value[0].toUpperCase() + value.slice(1),
            })),
          },
        ]}
      />
      <DataTable table={table} />
      <DataTablePagination table={table} />
    </div>
  )
}

const CLOUD_INK = ["text-leaf-ink", "text-sky-ink", "text-coral-ink", "text-iris-ink", "text-sun-ink"]

function WordCloud({
  words,
  label,
  selected,
  onSelect,
  compact,
}: {
  words: { topic: string; count: number }[]
  label: (topic: string) => string
  selected: string
  onSelect: (topic: string) => void
  compact?: boolean
}) {
  const max = Math.max(...words.map((w) => w.count), 1)
  return (
    <div
      className={cn(
        "flex flex-wrap items-baseline justify-center gap-x-5 gap-y-2",
        compact ? "px-3 py-5" : "px-6 py-8",
      )}
    >
      {words.map(({ topic, count }, i) => {
        const scale = (compact ? 0.75 : 0.8) + (count / max) * (compact ? 1.05 : 1.6)
        return (
          <button
            key={topic}
            type="button"
            onClick={() => onSelect(topic === selected ? "" : topic)}
            aria-pressed={topic === selected}
            title={`${label(topic)} · ${count} phản hồi`}
            style={{ fontSize: `${scale}rem` }}
            className={cn(
              "rounded-md px-1 font-heading underline-offset-4 transition-[color,opacity,background-color] hover:underline focus-visible:outline-2 focus-visible:outline-ring",
              CLOUD_INK[i % CLOUD_INK.length],
              selected && topic !== selected && "opacity-40",
              topic === selected && "bg-accent underline",
            )}
          >
            {label(topic)}
          </button>
        )
      })}
    </div>
  )
}

/** Chủ đề đang chọn + phản hồi gốc (mẫu Dovetail "Themes"). */
function TopicPanel({
  topic,
  label,
  items,
  onClear,
  onAsk,
}: {
  topic: string
  label: string
  items: Feedback[]
  onClear: () => void
  onAsk: () => void
}) {
  const negative = items.filter((f) => f.ai_analysis?.sentiment === "negative").length
  return (
    <section className="flex min-w-0 flex-col gap-3 rounded-xl border bg-card p-3" aria-label={`Chủ đề ${label}`}>
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <p className="text-xs text-muted-foreground">Chủ đề đang xem</p>
          <p className="font-heading text-lg leading-snug text-signal" title={label !== topic ? topic : undefined}>
            {label}
          </p>
          <p className="font-mono text-xs text-muted-foreground">
            {items.length} phản hồi · {negative} tiêu cực
          </p>
        </div>
        <Button size="sm" variant="ghost" onClick={onClear}>
          Bỏ chọn
        </Button>
      </div>
      <Button size="sm" variant="secondary" className="self-start" onClick={onAsk}>
        <Sparkles data-icon="inline-start" />
        Hỏi AI về chủ đề này
      </Button>
      <ul className="flex max-h-[24rem] flex-col gap-2 overflow-y-auto pr-1" aria-label={`Phản hồi về ${label}`}>
        {items.slice(0, 30).map((f) => {
          const severity = f.ai_analysis?.severity
          return (
            <li key={f.id}>
              <Link
                href={`/feedbacks/${f.id}`}
                className="flex flex-col gap-1.5 rounded-lg border bg-background p-2.5 text-sm transition-colors hover:bg-accent/60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
              >
                <span className="line-clamp-3 leading-relaxed">“{f.feedback_text}”</span>
                <span className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                  <SentimentIndicator value={f.ai_analysis?.sentiment} />
                  {severity ? (
                    <Badge variant={SEVERITY_TONE[severity] ?? "secondary"}>
                      {SEVERITY_LABEL.vi[severity as Severity] ?? severity}
                    </Badge>
                  ) : null}
                  <span className="ml-auto font-mono">{shortDate(f.occurred_at)}</span>
                </span>
              </Link>
            </li>
          )
        })}
      </ul>
      {items.length > 30 ? (
        <p className="text-xs text-muted-foreground">
          Đang hiện 30/{items.length} phản hồi mới nhất. Mở tab Bảng để xem toàn bộ.
        </p>
      ) : null}
    </section>
  )
}

/** Vì sao biểu đồ chủ đề trống: chưa phân loại gì, hay mọi mục UNCATEGORIZED (HN-007). */
function TopicsEmpty({ analyzed }: { analyzed: number }) {
  const t = useT().graph
  if (analyzed === 0)
    return (
      <Empty>
        <EmptyHeader>
          <EmptyTitle>{t.emptyNoneTitle}</EmptyTitle>
          <EmptyDescription>{t.emptyNoneBody}</EmptyDescription>
        </EmptyHeader>
        <EmptyContent>
          <Button size="sm" variant="outline" asChild>
            <Link href="/vault?analyze=1">{t.emptyNoneCta}</Link>
          </Button>
        </EmptyContent>
      </Empty>
    )
  return (
    <Empty>
      <EmptyHeader>
        <EmptyTitle>{t.emptyUncatTitle(analyzed)}</EmptyTitle>
        <EmptyDescription>{t.emptyUncatBody}</EmptyDescription>
      </EmptyHeader>
      <EmptyContent className="flex-row flex-wrap justify-center">
        <Button size="sm" asChild>
          <Link href="/taxonomy">{t.emptyUncatCta}</Link>
        </Button>
        <Button size="sm" variant="outline" asChild>
          <Link href="/vault?reclassify=1">{t.emptyUncatReclassify}</Link>
        </Button>
      </EmptyContent>
    </Empty>
  )
}

function Loading() {
  return (
    <div className="flex justify-center p-8">
      <Spinner />
    </div>
  )
}

/**
 * Bốn cách xem dữ liệu. `compact` = trong panel bên (chủ đề đang chọn xếp dưới),
 * ngược lại = empty state rộng (chủ đề đang chọn nằm cạnh ở màn xl).
 */
export function ExploreDataViews({
  data,
  compact = false,
  onAsk,
}: {
  data: ExploreData
  compact?: boolean
  onAsk: (question: string) => void
}) {
  const t = useT()
  const { items, words, topicLabel, selectedTopic, setSelectedTopic, trendRange, setTrendRange } = data
  const tableItems = useMemo(() => {
    if (!trendRange) return items
    return items.filter((item) => {
      const day = feedbackDay(item)
      return day >= trendRange.start && day < trendRange.end
    })
  }, [items, trendRange])
  const matched = useMemo(
    () =>
      selectedTopic
        ? items
            .filter((f) => f.ai_analysis?.topics?.includes(selectedTopic))
            .sort((a, b) => b.occurred_at.localeCompare(a.occurred_at))
        : [],
    [items, selectedTopic],
  )
  const pending = data.feedbacks.isPending && data.effectiveScope.length > 0

  const topicPanel = selectedTopic ? (
    <TopicPanel
      topic={selectedTopic}
      label={topicLabel(selectedTopic)}
      items={matched}
      onClear={() => setSelectedTopic("")}
      onAsk={() => onAsk(`Vì sao người dùng phản hồi về “${topicLabel(selectedTopic)}”?`)}
    />
  ) : null

  return (
    <div
      className={cn(
        "grid min-w-0 items-start gap-4",
        !compact && selectedTopic && "xl:grid-cols-[minmax(0,1fr)_minmax(17rem,21rem)]",
      )}
    >
      <Tabs value={data.view} onValueChange={data.setView} className="min-w-0 gap-3">
        <TabsList className="max-w-full flex-wrap group-data-horizontal/tabs:h-auto">
          <TabsTrigger value="cloud">Đám mây chủ đề</TabsTrigger>
          <TabsTrigger value="trends">{t.graph.trends.tab}</TabsTrigger>
          <TabsTrigger value="topics">Chủ đề</TabsTrigger>
          <TabsTrigger value="table">Bảng</TabsTrigger>
        </TabsList>
        <TabsContent value="cloud" className="min-w-0">
          {pending || data.scopeLoading ? (
            <Loading />
          ) : words.length ? (
            <>
              <WordCloud
                words={words}
                label={topicLabel}
                selected={selectedTopic}
                onSelect={setSelectedTopic}
                compact={compact}
              />
              <p className="pb-2 text-center text-xs text-muted-foreground">
                Cỡ chữ = số phản hồi nhắc tới chủ đề. Bấm một chủ đề để đọc phản hồi gốc.
              </p>
            </>
          ) : (
            <TopicsEmpty analyzed={items.length} />
          )}
        </TabsContent>
        <TabsContent value="trends" className="min-w-0">
          {data.scopeLoading ? (
            <Loading />
          ) : data.feedbacks.isError ? (
            <div className="flex flex-col items-start gap-2 p-4">
              <p className="text-sm text-muted-foreground">{t.graph.trends.loadFailed}</p>
              <Button size="sm" variant="outline" onClick={() => void data.feedbacks.refetch()}>
                {t.graph.trends.retry}
              </Button>
            </div>
          ) : (
            <FeedbackTrends
              items={items}
              partial={data.feedbacks.data?.partial ?? false}
              onViewFeedback={(range) => {
                setTrendRange(range)
                data.setView("table")
              }}
            />
          )}
        </TabsContent>
        <TabsContent value="topics" className="min-w-0">
          {pending || data.scopeLoading ? (
            <Loading />
          ) : words.length === 0 ? (
            <TopicsEmpty analyzed={items.length} />
          ) : (
            <ul className="flex flex-col gap-3 px-1 py-3">
              {words.map(({ topic, count }) => (
                <li key={topic} className="flex items-center gap-3">
                  <button
                    type="button"
                    aria-pressed={topic === selectedTopic}
                    className={cn(
                      "w-32 truncate text-left text-sm font-medium hover:text-signal",
                      topic === selectedTopic && "text-signal underline underline-offset-4",
                    )}
                    onClick={() => setSelectedTopic(topic === selectedTopic ? "" : topic)}
                  >
                    {topicLabel(topic)}
                  </button>
                  <div className="h-3 flex-1 rounded bg-secondary">
                    <div
                      className="h-3 rounded bg-chart-1"
                      style={{ width: `${(count / (words[0]?.count || 1)) * 100}%` }}
                    />
                  </div>
                  <span className="font-mono text-xs text-muted-foreground">{count}</span>
                </li>
              ))}
            </ul>
          )}
        </TabsContent>
        <TabsContent value="table" className="min-w-0">
          {trendRange ? (
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border bg-card px-3 py-2">
              <p className="text-sm">
                {trendRange.label} · {t.graph.trends.count(tableItems.length)}
              </p>
              <Button size="sm" variant="ghost" onClick={() => setTrendRange(null)}>
                {t.graph.trends.clear}
              </Button>
            </div>
          ) : null}
          {data.scopeLoading ? (
            <Loading />
          ) : tableItems.length ? (
            <ScopeTable key={trendRange?.start} items={tableItems} topicLabel={topicLabel} />
          ) : trendRange ? (
            <p className="p-4 text-sm text-muted-foreground">{t.graph.trends.emptyTitle}</p>
          ) : (
            <TopicsEmpty analyzed={0} />
          )}
        </TabsContent>
      </Tabs>
      {topicPanel}
    </div>
  )
}
