"use client"
import { forwardRef } from "react"
import { ArrowUp, Search, ShieldCheck, Sparkles } from "lucide-react"
import { Button } from "@/components/ui/button"
import { InputGroup, InputGroupAddon, InputGroupTextarea } from "@/components/ui/input-group"
import { Spinner } from "@/components/ui/spinner"
import type { ComposerMode } from "@/lib/explore"
import { useT } from "@/lib/i18n"
import { cn } from "@/lib/utils"

/**
 * Ô soạn dính đáy (kiểu Claude). Việc của nút gửi đổi theo câu hỏi cuối:
 * hỏi mới, gửi "Điều tra thêm" khi đang chờ duyệt, hoặc khoá khi AI đang chạy.
 */
export const ExploreComposer = forwardRef<HTMLTextAreaElement, {
  value: string
  onChange: (value: string) => void
  onSubmit: () => void
  mode: ComposerMode
  sending: boolean
  /** Lý do không gửi được (chưa có sản phẩm / chưa có dữ liệu) — hiện thay gợi ý. */
  blockedReason?: React.ReactNode
  suggestions?: string[]
  onPickSuggestion?: (text: string) => void
}>(function ExploreComposer(
  { value, onChange, onSubmit, mode, sending, blockedReason, suggestions, onPickSuggestion },
  ref,
) {
  const dict = useT()
  const t = dict.explore.composer
  const investigate = mode === "investigate-more"
  const minLength = 3
  const canSend = !blockedReason && mode !== "busy" && !sending && value.trim().length >= minLength
  const placeholder =
    mode === "investigate-more" ? t.investigateMore : mode === "follow-up" ? t.followUp : mode === "busy" ? t.busy : t.placeholder
  const hint = blockedReason ?? (investigate ? t.hintInvestigate : mode === "busy" ? t.hintBusy : t.hintAsk)

  return (
    <div className="flex flex-col gap-2">
      {suggestions?.length && !blockedReason ? (
        <div className="flex flex-wrap gap-2" role="group" aria-label={dict.graph.suggestionsLabel}>
          {suggestions.map((suggestion) => (
            <button
              key={suggestion}
              type="button"
              disabled={sending}
              onClick={() => onPickSuggestion?.(suggestion)}
              className="inline-flex max-w-full items-center gap-1.5 rounded-full border bg-card px-3 py-1.5 text-left text-xs text-foreground transition-colors hover:border-leaf-line hover:bg-leaf-soft/50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:opacity-50"
            >
              <Sparkles className="size-3.5 shrink-0 text-leaf-ink" aria-hidden />
              <span className="min-w-0">{suggestion}</span>
            </button>
          ))}
        </div>
      ) : null}
      <InputGroup
        className={cn(
          "h-auto flex-col items-stretch rounded-2xl bg-card shadow-sm transition-colors",
          investigate && "border-sky-line ring-2 ring-sky-soft",
        )}
      >
        <InputGroupTextarea
          ref={ref}
          value={value}
          rows={1}
          aria-label={t.label}
          placeholder={placeholder}
          disabled={Boolean(blockedReason)}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              if (canSend) onSubmit()
            }
          }}
          className="field-sizing-content max-h-48 min-h-14 px-4 pt-3.5 text-[0.9375rem]"
        />
        <InputGroupAddon align="block-end" className="gap-2 px-3 pb-2.5">
          <span
            className={cn(
              "flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground",
              investigate && "text-sky-ink",
            )}
            aria-live="polite"
          >
            {investigate ? <Search className="size-3.5 shrink-0" aria-hidden /> : null}
            <span className="min-w-0 truncate">{hint}</span>
          </span>
          <Button
            size="icon"
            className="ml-auto size-9 shrink-0 rounded-full"
            disabled={!canSend}
            onClick={onSubmit}
            aria-label={investigate ? t.sendInvestigate : t.send}
            title={investigate ? t.sendInvestigate : t.send}
          >
            {sending ? <Spinner /> : <ArrowUp />}
          </Button>
        </InputGroupAddon>
      </InputGroup>
      <p className="flex items-center justify-center gap-1.5 text-center text-[11px] text-muted-foreground">
        <ShieldCheck className="size-3.5 shrink-0 text-lichen" aria-hidden />
        {t.safety}
      </p>
    </div>
  )
})
