"use client"
/**
 * HIỂU / Khám phá — giao diện chatbot (plan 44, tham chiếu Claude.ai).
 *
 * - Chưa hỏi: lời chào + dữ liệu khám phá (Đám mây chủ đề / Xu hướng / Chủ đề /
 *   Bảng) + câu hỏi gần đây; câu gợi ý nằm ngay trên ô soạn.
 * - Đã hỏi: luồng chat giữa màn, Gate #2 và gợi ý hành động là tin nhắn trong
 *   luồng; phạm vi, dữ liệu, nguồn và hoạt động chuyển sang panel bên.
 * - F5: `?run=` (lặp được cho câu hỏi nối tiếp) + `?panel=` là nguồn sự thật;
 *   mọi nội dung đọc lại từ backend. sessionStorage chỉ giữ bản nháp, phạm vi
 *   xem và cuộc trò chuyện gần nhất để quay lại từ sidebar.
 */
import { Suspense, useCallback, useEffect, useRef, useState } from "react"
import { useRouter, useSearchParams } from "next/navigation"
import { useQueryClient } from "@tanstack/react-query"
import { PanelRight, Plus } from "lucide-react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
} from "@/components/ui/message-scroller"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { Spinner } from "@/components/ui/spinner"
import { ExploreComposer } from "@/components/explore/explore-composer"
import { ExploreDataViews, ScopePicker, useExploreData, useScopeSummary } from "@/components/explore/explore-data"
import { HistoryButton, RecentQuestions } from "@/components/explore/explore-history"
import { ExplorePanel } from "@/components/explore/explore-panel"
import { InvestigationTurn } from "@/components/explore/investigation-turn"
import { NextStepBar } from "@/components/journey/next-step-bar"
import { NestMark } from "@/components/shell/chat-thread"
import { useAgentDecision, useAgentRun, useAgentTimeline, useCreateAgentRun } from "@/hooks/use-agent"
import { useInvestigationSession } from "@/hooks/use-investigation-session"
import { useProduct } from "@/hooks/use-product"
import {
  composerMode,
  conversationTitle,
  exploreHref,
  panelFromParam,
  runIdsFromParams,
  type ExplorePanelTab,
} from "@/lib/explore"
import { useT } from "@/lib/i18n"
import type { AgentRunTimeline } from "@/lib/types"
import { cn } from "@/lib/utils"

const DESKTOP = "(min-width: 1024px)"
const MAX_REASON = 1000

function isDesktop(): boolean {
  return typeof window !== "undefined" && window.matchMedia(DESKTOP).matches
}

/** Đổi một tham số URL không điều hướng (Next đồng bộ useSearchParams). */
function replaceParam(name: string, value: string | null) {
  const url = new URL(window.location.href)
  if (value == null) url.searchParams.delete(name)
  else url.searchParams.set(name, value)
  window.history.replaceState(null, "", `${url.pathname}${url.search}`)
}

function Explore({
  runIds,
  panelParam,
  initialImportId,
  initialTopic,
  askIntent,
  hasIntent,
}: {
  runIds: string[]
  panelParam: string | null
  initialImportId: string | null
  initialTopic: string
  askIntent: boolean
  /** URL mang ý định riêng (ask/import/topic) — không tự mở lại cuộc cũ. */
  hasIntent: boolean
}) {
  const t = useT()
  const copy = t.explore
  const router = useRouter()
  const queryClient = useQueryClient()
  const { product, productId } = useProduct()
  const data = useExploreData(productId, initialImportId, initialTopic)
  const summary = useScopeSummary(data)
  const composerRef = useRef<HTMLTextAreaElement>(null)

  const [draft, setDraft] = useInvestigationSession("question", productId, "")
  const [questions, setQuestions] = useInvestigationSession<Record<string, string>>("questions", productId, {})
  const [saved, setSaved] = useInvestigationSession<string[]>("conversation", productId, [])
  const [wide, setWide] = useInvestigationSession("panel-wide", productId, false)
  const [focus, setFocus] = useState<{ runId: string | null; source: number | null }>({ runId: null, source: null })
  const [sheetOpen, setSheetOpen] = useState(false)

  const createRun = useCreateAgentRun()
  const decision = useAgentDecision()
  const inConversation = runIds.length > 0
  const lastRunId = runIds.at(-1) ?? null
  const lastRun = useAgentRun(lastRunId)
  const firstTimeline = useAgentTimeline(runIds[0] ?? null, false)
  const firstRun = useAgentRun(runIds[0] ?? null)
  const mode = composerMode(inConversation, lastRun.data?.status)
  const panel = panelFromParam(panelParam)
  const focusRunId = focus.runId && runIds.includes(focus.runId) ? focus.runId : lastRunId
  const runKey = runIds.join(",")

  // Quay lại từ sidebar (URL trống) → mở lại cuộc trò chuyện gần nhất của tab.
  const savedKey = saved.join(",")
  const restoring = !runIds.length && !hasIntent && savedKey !== ""
  useEffect(() => {
    if (runIds.length || hasIntent || !savedKey) return
    router.replace(exploreHref(savedKey.split(",")))
  }, [runIds.length, hasIntent, savedKey, router])

  // URL là nguồn sự thật; bản sao trong phiên chỉ để quay lại.
  useEffect(() => {
    if (runKey && runKey !== savedKey) setSaved(runKey.split(","))
  }, [runKey]) // eslint-disable-line react-hooks/exhaustive-deps

  // ?ask=1 từ lộ trình: đưa con trỏ vào ô soạn rồi dọn URL.
  useEffect(() => {
    if (!askIntent) return
    composerRef.current?.focus()
    router.replace(exploreHref(runIds), { scroll: false })
  }, [askIntent]) // eslint-disable-line react-hooks/exhaustive-deps

  // Màn đủ rộng thì panel nằm cạnh khung chat — đóng Sheet để không còn lớp phủ.
  useEffect(() => {
    if (!sheetOpen) return
    const query = window.matchMedia(DESKTOP)
    const close = () => {
      if (query.matches) setSheetOpen(false)
    }
    close()
    query.addEventListener("change", close)
    return () => query.removeEventListener("change", close)
  }, [sheetOpen])

  const setPanel = useCallback((value: ExplorePanelTab | "off") => {
    replaceParam("panel", value === "data" ? null : value)
  }, [])

  const openPanel = (tab: ExplorePanelTab, runId?: string, source: number | null = null) => {
    if (runId) setFocus({ runId, source })
    setPanel(tab)
    if (!isDesktop()) setSheetOpen(true)
  }

  const fillComposer = (text: string) => {
    setDraft(text)
    requestAnimationFrame(() => {
      const box = composerRef.current
      if (!box) return
      box.focus()
      box.setSelectionRange(text.length, text.length)
    })
  }

  const openRun = (runId: string) => {
    setFocus({ runId: null, source: null })
    router.push(exploreHref([runId]))
  }

  const newChat = () => {
    setSaved([])
    setFocus({ runId: null, source: null })
    setSheetOpen(false)
    router.push(exploreHref([]))
  }

  const rememberQuestion = (runId: string, question: string) =>
    setQuestions((old) => Object.fromEntries([...Object.entries(old), [runId, question]].slice(-30)))

  const start = async (question: string, replacing?: string) => {
    if (!productId || createRun.isPending) return
    try {
      const { run_id } = await createRun.mutateAsync({ product_id: productId, question })
      rememberQuestion(run_id, question)
      const next = replacing ? runIds.map((id) => (id === replacing ? run_id : id)) : [...runIds, run_id]
      setSaved(next)
      if (runIds.length) router.replace(exploreHref(next, panel.open ? panel.tab : "off"), { scroll: false })
      else router.push(exploreHref(next))
      return true
    } catch (err) {
      toast.error(err instanceof Error ? err.message : t.graph.startFailed)
      return false
    }
  }

  const send = async () => {
    const text = draft.trim()
    if (text.length < 3) return
    if (mode === "investigate-more" && lastRunId) {
      const known =
        queryClient.getQueryData<AgentRunTimeline>(["agent", "run", lastRunId, "timeline"])?.reviews.length ?? 0
      decision.mutate(
        { runId: lastRunId, action: "investigate_more", reason: text.slice(0, MAX_REASON), knownReviews: known },
        {
          onSuccess: () => {
            setDraft("")
            toast.info(copy.turn.investigateSent)
          },
          onError: () => toast.error(copy.turn.decisionFailed),
        },
      )
      return
    }
    if (mode === "busy") return
    if (await start(text)) setDraft("")
  }

  const blockedReason = !productId
    ? copy.composer.needProduct
    : mode !== "investigate-more" &&
        data.noAnalyzed &&
        data.effectiveScope.length >= data.imports.length
      ? t.graph.noData
      : undefined

  // Cùng thứ tự dự phòng với bong bóng câu hỏi trong InvestigationTurn.
  const firstQuestion = runIds[0]
    ? questions[runIds[0]] || firstTimeline.data?.question || firstRun.data?.pending_approval?.question || null
    : null
  const title = inConversation ? conversationTitle(firstQuestion, copy.title) : copy.title

  const panelProps = {
    tab: panel.tab,
    onTab: (tab: ExplorePanelTab) => setPanel(tab),
    data,
    runId: focusRunId,
    focusSource: focus.source,
    onAsk: fillComposer,
  }

  return (
    // Trừ padding của <main> (pt-20 = navbar h-14 + 1.5rem; pb-16; px-4/8) để
    // khung chat chiếm đúng phần còn lại của màn, không cuộn cả trang.
    <div className="-mx-4 -mt-6 -mb-16 flex h-[calc(100dvh-3.5rem)] min-h-0 md:-mx-8">
      <section className="flex min-w-0 flex-1 flex-col" aria-label={title}>
        <header className="flex h-12 shrink-0 items-center gap-1 border-b px-3 md:px-4">
          <h1 className="min-w-0 flex-1 truncate font-heading text-base" title={firstQuestion ?? undefined}>
            {title}
          </h1>
          <HistoryButton productId={productId} activeRunIds={runIds} onOpen={openRun} />
          {inConversation ? (
            <>
              <Button size="sm" variant="ghost" onClick={newChat} aria-label={copy.newChat} title={copy.newChat}>
                <Plus data-icon="inline-start" />
                {/* Panel mở thì khung chat hẹp lại — nhường chỗ cho tiêu đề câu hỏi. */}
                <span className={cn("hidden sm:inline", panel.open && "lg:hidden 2xl:inline")}>{copy.newChat}</span>
              </Button>
              <Button
                size="icon-sm"
                variant={panel.open ? "secondary" : "ghost"}
                aria-label={copy.panel.toggle}
                title={copy.panel.toggle}
                aria-pressed={panel.open}
                onClick={() => {
                  if (!isDesktop()) setSheetOpen(true)
                  else setPanel(panel.open ? "off" : panel.tab)
                }}
              >
                <PanelRight />
              </Button>
            </>
          ) : null}
        </header>

        {inConversation ? (
          <MessageScrollerProvider key={runIds[0]} autoScroll>
            <MessageScroller className="min-h-0 flex-1">
              <MessageScrollerViewport>
                <MessageScrollerContent className="mx-auto w-full max-w-3xl gap-10 px-4 pt-6 pb-10 md:px-6">
                  {runIds.map((runId, i) => (
                    <MessageScrollerItem key={runId} scrollAnchor>
                      <InvestigationTurn
                        runId={runId}
                        question={questions[runId] ?? null}
                        independent={i > 0}
                        onRetry={(question) => void start(question, runId)}
                        onCite={(id, index) => openPanel("sources", id, index)}
                        onOpenActivity={(id) => openPanel("activity", id)}
                      />
                    </MessageScrollerItem>
                  ))}
                </MessageScrollerContent>
              </MessageScrollerViewport>
              <MessageScrollerButton />
            </MessageScroller>
          </MessageScrollerProvider>
        ) : restoring ? (
          <div className="flex min-h-0 flex-1 items-center justify-center" role="status">
            <Spinner />
          </div>
        ) : (
          <div className="min-h-0 flex-1 overflow-y-auto">
            <div className="mx-auto flex w-full max-w-3xl flex-col gap-8 px-4 pt-6 pb-8 md:px-6">
              <NextStepBar hideKinds={["ask"]} />
              <div className="flex flex-col items-center gap-3 pt-4 text-center">
                <span className="text-foreground/80">
                  <NestMark />
                </span>
                <h2 className="max-w-2xl font-heading text-3xl leading-tight text-balance md:text-[2.5rem]">
                  {product?.name ? copy.greetingProduct(product.name) : copy.greeting}
                </h2>
                <p className="max-w-xl text-sm leading-relaxed text-pretty text-muted-foreground">
                  {copy.greetingBody}
                </p>
              </div>
              <section
                aria-labelledby="explore-data-title"
                className="flex min-w-0 flex-col gap-3 rounded-2xl border bg-card p-4 md:p-5"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <h3 id="explore-data-title" className="text-sm font-medium">
                      {copy.dataTitle}
                    </h3>
                    <p className="text-xs text-muted-foreground">{summary}</p>
                  </div>
                  <ScopePicker data={data} align="end" />
                </div>
                <ExploreDataViews data={data} onAsk={fillComposer} />
              </section>
              <RecentQuestions productId={productId} onOpen={openRun} />
            </div>
          </div>
        )}

        <div className="shrink-0 px-4 pt-2 pb-3 md:px-6">
          <div className="mx-auto w-full max-w-3xl">
            <ExploreComposer
              ref={composerRef}
              value={draft}
              onChange={setDraft}
              onSubmit={() => void send()}
              mode={mode}
              sending={createRun.isPending || decision.isPending}
              blockedReason={blockedReason}
              suggestions={inConversation ? undefined : t.graph.suggestions}
              onPickSuggestion={fillComposer}
            />
          </div>
        </div>
      </section>

      {inConversation && panel.open ? (
        <aside
          aria-label={copy.panel.toggle}
          className={cn(
            "hidden min-h-0 shrink-0 flex-col border-l bg-card/50 transition-[width] duration-200 motion-reduce:transition-none lg:flex",
            wide ? "w-[min(46rem,55%)]" : "w-[24rem] xl:w-[27rem]",
          )}
        >
          <ExplorePanel {...panelProps} onClose={() => setPanel("off")} wide={wide} onToggleWide={() => setWide(!wide)} />
        </aside>
      ) : null}

      <Sheet open={sheetOpen} onOpenChange={setSheetOpen}>
        <SheetContent showCloseButton={false} className="w-full gap-0 p-0 sm:max-w-md lg:hidden">
          <SheetHeader className="sr-only">
            <SheetTitle>{copy.panel.toggle}</SheetTitle>
            <SheetDescription>{summary}</SheetDescription>
          </SheetHeader>
          <ExplorePanel {...panelProps} onClose={() => setSheetOpen(false)} />
        </SheetContent>
      </Sheet>
    </div>
  )
}

export default function DataGraphPage() {
  return (
    <Suspense fallback={<Spinner />}>
      <DataGraphWithParams />
    </Suspense>
  )
}

function DataGraphWithParams() {
  const params = useSearchParams()
  const { productId } = useProduct()
  return (
    <Explore
      key={productId}
      runIds={runIdsFromParams(params)}
      panelParam={params.get("panel")}
      initialImportId={params.get("import")}
      initialTopic={params.get("topic") ?? ""}
      askIntent={params.get("ask") === "1"}
      hasIntent={params.has("ask") || params.has("import") || params.has("topic")}
    />
  )
}
