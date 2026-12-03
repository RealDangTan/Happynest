"use client"
import Link from "next/link"
import { ArrowRight, CheckCircle2, ListTree, TriangleAlert } from "lucide-react"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Spinner } from "@/components/ui/spinner"
import { useTaxonomyJob } from "@/hooks/use-taxonomy"
import { useT } from "@/lib/i18n"
import { proposalShape, taxonomyJobPhase } from "@/lib/taxonomy"

/**
 * Plan 46 — trạng thái lượt AI tự sinh cây chủ đề sau khi import xong.
 * Job do BE tạo ngay sau khi nạp dòng; poll cho tới khi có kết quả.
 */
export function TaxonomyJobStatus({
  productId,
  importId,
}: {
  productId: string
  importId: string
}) {
  const t = useT().importer.result
  const query = useTaxonomyJob(productId, { awaitImportId: importId })
  // Job của chính import này; hoặc job đang chạy của sản phẩm (import này bị
  // bỏ qua vì đã có lượt khác chạy — không chạy trùng).
  const latest = query.data ?? null
  const job =
    latest && (latest.import_id === importId || latest.status === "running") ? latest : null
  const phase = taxonomyJobPhase(job)
  if (!job || !phase || phase === "closed") return null

  if (phase === "running") {
    return (
      <Card aria-live="polite">
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Spinner /> {t.taxonomyRunningTitle}
          </CardTitle>
          <CardDescription>{t.taxonomyRunningBody}</CardDescription>
        </CardHeader>
        <CardFooter>
          <Button variant="outline" asChild>
            <Link href="/taxonomy">{t.taxonomyOpen}</Link>
          </Button>
        </CardFooter>
      </Card>
    )
  }

  if (phase === "failed") {
    return (
      <Alert variant="destructive">
        <TriangleAlert className="size-4" />
        <AlertTitle>{t.taxonomyFailedTitle}</AlertTitle>
        <AlertDescription className="flex flex-col gap-2">
          <span className="break-words">{job.error ?? t.taxonomyFailedBody}</span>
          <Link href="/taxonomy" className="font-medium underline underline-offset-4">
            {t.taxonomyOpen}
          </Link>
        </AlertDescription>
      </Alert>
    )
  }

  if (phase === "applied") {
    return (
      <p className="flex items-center gap-2 text-sm text-muted-foreground">
        <CheckCircle2 className="size-4 text-lichen" />
        {t.taxonomyAppliedTitle}
        <Link href="/taxonomy" className="underline underline-offset-4">
          {t.taxonomyOpen}
        </Link>
      </p>
    )
  }

  const shape = proposalShape(job.proposal?.topics ?? [])
  return (
    <Card className="border-leaf-line/60 bg-leaf-soft/35">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ListTree className="size-4" />
          {t.taxonomyReadyTitle(shape.roots, shape.children)}
        </CardTitle>
        <CardDescription>{t.taxonomyReadyBody}</CardDescription>
      </CardHeader>
      <CardFooter className="justify-end">
        <Button asChild>
          <Link href="/taxonomy">
            {t.taxonomyReview}
            <ArrowRight data-icon="inline-end" />
          </Link>
        </Button>
      </CardFooter>
    </Card>
  )
}
