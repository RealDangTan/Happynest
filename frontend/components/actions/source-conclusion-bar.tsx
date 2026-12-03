"use client"

import { useId, useMemo, useState, type ReactNode } from "react"
import Link from "next/link"
import { ArrowLeftRight, Check } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { useT } from "@/lib/i18n"
import { REPORT_STATUS_LABEL } from "@/lib/report-markdown"
import { INSIGHT_STATUS_TONE } from "@/lib/tone"
import { cn } from "@/lib/utils"
import type { InsightItem } from "@/lib/types"

/** Từ chừng này kết luận trở lên mới hiện ô tìm trong danh sách đổi kết luận. */
const SEARCH_FROM = 7

function isApproved(status: InsightItem["status"]) {
  return status === "approved" || status === "edited"
}

function shortDate(iso: string): string {
  const d = new Date(iso)
  return Number.isNaN(d.getTime())
    ? "—"
    : d.toLocaleDateString("vi-VN", {
        day: "2-digit",
        month: "2-digit",
        year: "numeric",
      })
}

function StatusBadge({ status }: { status: InsightItem["status"] }) {
  return (
    <Badge variant={INSIGHT_STATUS_TONE[status] ?? "secondary"}>
      {REPORT_STATUS_LABEL[status] ?? status}
    </Badge>
  )
}

/**
 * Kết luận nguồn của các màn HÀNH ĐỘNG (Ma trận ưu tiên, Phòng ban).
 *
 * Mọi hành động đều sinh từ MỘT kết luận, nên kết luận là chủ thể của trang —
 * không phải một bộ lọc. Trước đây nó là ô Select "Kết luận: …" bị cắt chữ,
 * đứng chung hàng với các bộ lọc phòng ban/trạng thái nên trông như filter;
 * muốn xem hành động của kết luận khác phải đoán ra ô đó. Giờ tiêu đề đầy đủ
 * đứng đầu trang kèm trạng thái, và việc chuyển kết luận là một nút có tên.
 */
export function SourceConclusionBar({
  reports,
  selected,
  onSelect,
  summary,
}: {
  reports: InsightItem[]
  selected: InsightItem | null
  onSelect: (id: string) => void
  /** Dòng phụ, ví dụ "3 hành động · 1 chờ quyết định". */
  summary?: ReactNode
}) {
  const tb = useT().conclusionBar
  const labelId = useId()
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")

  const groups = useMemo(() => {
    const q = query.trim().toLowerCase()
    const sorted = [...reports]
      .filter((r) => !q || r.title.toLowerCase().includes(q))
      .sort((a, b) => b.created_at.localeCompare(a.created_at))
    return [
      {
        key: "approved",
        label: tb.groupApproved,
        items: sorted.filter((r) => isApproved(r.status)),
      },
      {
        key: "other",
        label: tb.groupOther,
        items: sorted.filter((r) => !isApproved(r.status)),
      },
    ]
  }, [reports, query, tb.groupApproved, tb.groupOther])
  const matchCount = groups[0].items.length + groups[1].items.length

  return (
    // Container query (không phải breakpoint màn hình): cột nội dung có thể hẹp
    // dù màn rộng (sidebar + panel) — dưới ~42rem thì xếp dọc để tiêu đề không
    // bị ép thành nhiều dòng ngắn.
    <section
      aria-labelledby={labelId}
      className="@container rounded-xl border bg-card px-4 py-3.5"
    >
      <div className="flex flex-col gap-3 @2xl:flex-row @2xl:items-center @2xl:justify-between @2xl:gap-6">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
            <span
              id={labelId}
              className="font-semibold tracking-wide uppercase"
            >
              {tb.label}
            </span>
            {selected ? <StatusBadge status={selected.status} /> : null}
            {summary ? <span>{summary}</span> : null}
          </div>
          <p className="font-heading text-lg leading-snug text-pretty wrap-anywhere">
            {selected?.title ?? tb.none}
          </p>
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {selected ? (
            <Button variant="ghost" size="sm" asChild>
              <Link href={`/reports?report=${selected.id}`}>
                {tb.openReport}
              </Link>
            </Button>
          ) : null}
          <Popover
            open={open}
            onOpenChange={(next) => {
              setOpen(next)
              if (!next) setQuery("")
            }}
          >
            <PopoverTrigger asChild>
              <Button variant="outline" size="sm" disabled={reports.length < 2}>
                <ArrowLeftRight data-icon="inline-start" />
                {tb.switch}
                <span className="font-mono text-xs text-muted-foreground">
                  {reports.length}
                </span>
              </Button>
            </PopoverTrigger>
            <PopoverContent
              align="end"
              className="w-[min(30rem,calc(100vw-2rem))] gap-2 p-2"
            >
              <p className="px-2 pt-1 text-xs font-medium text-muted-foreground">
                {tb.switchTitle}
              </p>
              {reports.length >= SEARCH_FROM ? (
                <Input
                  autoFocus
                  aria-label={tb.search}
                  placeholder={tb.search}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              ) : null}
              <div className="-mx-0.5 flex max-h-[min(24rem,60vh)] flex-col gap-3 overflow-y-auto px-0.5">
                {groups.map((group) =>
                  group.items.length > 0 ? (
                    <div
                      key={group.key}
                      role="group"
                      aria-label={group.label}
                      className="flex flex-col gap-0.5"
                    >
                      <p className="px-2 text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                        {group.label}
                      </p>
                      {group.items.map((r) => {
                        const active = r.id === selected?.id
                        return (
                          <button
                            key={r.id}
                            type="button"
                            aria-current={active ? "true" : undefined}
                            onClick={() => {
                              onSelect(r.id)
                              setOpen(false)
                              setQuery("")
                            }}
                            className={cn(
                              "flex w-full items-start gap-2 rounded-md px-2 py-2 text-left transition-colors hover:bg-accent focus-visible:outline-2 focus-visible:outline-ring",
                              active && "bg-accent"
                            )}
                          >
                            <Check
                              aria-hidden
                              className={cn(
                                "mt-0.5 size-4 shrink-0",
                                active ? "opacity-100" : "opacity-0"
                              )}
                            />
                            <span className="flex min-w-0 flex-1 flex-col gap-1">
                              <span className="line-clamp-2 text-sm leading-snug">
                                {r.title}
                              </span>
                              <span className="flex items-center gap-2">
                                <StatusBadge status={r.status} />
                                <span className="font-mono text-[11px] text-muted-foreground">
                                  {shortDate(r.created_at)}
                                </span>
                              </span>
                            </span>
                          </button>
                        )
                      })}
                    </div>
                  ) : null
                )}
                {matchCount === 0 ? (
                  <p className="px-2 py-3 text-sm text-muted-foreground">
                    {tb.noMatch}
                  </p>
                ) : null}
              </div>
            </PopoverContent>
          </Popover>
        </div>
      </div>
    </section>
  )
}
