"use client"
/**
 * Câu trả lời Khám phá dạng plan 47: từng cơ chế hỏng (xếp từ đau nhất) kèm lời
 * người dùng nguyên văn — mở được phản hồi gốc — và "Cách tái hiện / Xong khi"
 * thu gọn cho người sửa. Insight cũ không có `patterns` → không vẽ gì.
 */
import { useState } from "react"
import Link from "next/link"
import { ChevronDown } from "lucide-react"
import { Button } from "@/components/ui/button"
import { useT } from "@/lib/i18n"
import { type InsightPattern, readSharpContext } from "@/lib/insight-patterns"
import { cn } from "@/lib/utils"

function PatternCard({ pattern, rank }: { pattern: InsightPattern; rank: number }) {
  const t = useT().explore.turn.patterns
  const [open, setOpen] = useState(false)
  const hasDetails = Boolean(pattern.repro || pattern.doneWhen)
  return (
    <li className="flex min-w-0 flex-col gap-2 rounded-lg border bg-card p-3">
      <div className="flex items-start gap-2.5">
        <span
          className={cn(
            "mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full font-mono text-xs",
            rank === 1 ? "bg-coral-soft text-coral-ink" : "bg-muted text-muted-foreground",
          )}
          aria-hidden
        >
          {rank}
        </span>
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <p className="font-medium leading-snug">{pattern.name}</p>
          {pattern.sampleCount ? (
            <span className="text-xs text-muted-foreground">{t.inSample(pattern.sampleCount)}</span>
          ) : null}
        </div>
      </div>
      {pattern.mechanism ? <p className="text-sm leading-relaxed">{pattern.mechanism}</p> : null}
      {pattern.whoAndWhen || pattern.pain ? (
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-xs">
          {pattern.whoAndWhen ? (
            <>
              <dt className="text-muted-foreground">{t.whoWhen}</dt>
              <dd>{pattern.whoAndWhen}</dd>
            </>
          ) : null}
          {pattern.pain ? (
            <>
              <dt className="text-muted-foreground">{t.pain}</dt>
              <dd>{pattern.pain}</dd>
            </>
          ) : null}
        </dl>
      ) : null}
      {pattern.quotes.length ? (
        <ul className="flex flex-col gap-2">
          {pattern.quotes.map((quote, i) => (
            <li key={`${quote.ref}-${i}`} className="border-l-2 border-sky-line pl-3">
              <p className="text-sm leading-relaxed break-words">“{quote.text}”</p>
              <p className="flex flex-wrap items-center gap-x-2 text-[11px] text-muted-foreground">
                {quote.ref ? <span className="font-mono">{quote.ref}</span> : null}
                {quote.source ? <span>{quote.source}</span> : null}
                {quote.feedbackId ? (
                  <Link
                    href={`/feedbacks/${quote.feedbackId}`}
                    className="font-medium text-signal underline-offset-2 hover:underline"
                  >
                    {t.openFeedback}
                  </Link>
                ) : null}
              </p>
            </li>
          ))}
        </ul>
      ) : null}
      {hasDetails ? (
        <div className="flex flex-col gap-2">
          <Button
            size="sm"
            variant="ghost"
            className="-ml-2 self-start"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
          >
            <ChevronDown data-icon="inline-start" className={cn("transition-transform", open && "rotate-180")} />
            {t.details}
          </Button>
          {open ? (
            <dl className="flex flex-col gap-2 rounded-md bg-muted/40 p-2.5 text-xs">
              {pattern.repro ? (
                <div className="flex flex-col gap-0.5">
                  <dt className="font-medium">{t.repro}</dt>
                  <dd className="leading-relaxed whitespace-pre-wrap">{pattern.repro}</dd>
                </div>
              ) : null}
              {pattern.doneWhen ? (
                <div className="flex flex-col gap-0.5">
                  <dt className="font-medium">{t.doneWhen}</dt>
                  <dd className="leading-relaxed whitespace-pre-wrap">{pattern.doneWhen}</dd>
                </div>
              ) : null}
            </dl>
          ) : null}
        </div>
      ) : null}
    </li>
  )
}

export function InsightPatterns({ context, className }: { context: unknown; className?: string }) {
  const t = useT().explore.turn.patterns
  const sharp = readSharpContext(context)
  if (!sharp) return null
  return (
    <section aria-label={t.title} className={cn("flex min-w-0 flex-col gap-3", className)}>
      {sharp.patterns.length ? (
        <>
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <h4 className="text-sm font-medium">{t.title}</h4>
            {sharp.verbatimsRead ? (
              <span className="text-xs text-muted-foreground">{t.sample(sharp.verbatimsRead)}</span>
            ) : null}
          </div>
          <ol className="flex flex-col gap-3">
            {sharp.patterns.map((pattern, i) => (
              <PatternCard key={`${i}-${pattern.name}`} pattern={pattern} rank={i + 1} />
            ))}
          </ol>
        </>
      ) : null}
      {sharp.nonObvious.length ? (
        <div className="flex flex-col gap-1.5 rounded-lg border border-sun-line bg-sun-soft/40 p-3">
          <p className="text-xs font-medium text-sun-ink">{t.nonObvious}</p>
          <ul className="flex list-disc flex-col gap-1 pl-4 text-sm leading-relaxed">
            {sharp.nonObvious.map((text, i) => (
              <li key={i}>{text}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {sharp.labelBlindspot ? (
        <p className="text-xs text-muted-foreground">
          <span className="font-medium text-foreground">{t.labelBlindspot}:</span> {sharp.labelBlindspot}
        </p>
      ) : null}
    </section>
  )
}
