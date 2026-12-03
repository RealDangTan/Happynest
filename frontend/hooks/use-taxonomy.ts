"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api";
import type {
  ReEnrichResponse,
  TaxonomyApplyResponse,
  TaxonomyGenerateRequest,
  TaxonomyGenerateResponse,
  TaxonomyJob,
  TaxonomyListResponse,
  TaxonomyNode,
  TaxonomyProposal,
  TopicRecommendResponse,
  TopicRecommendation,
} from "@/lib/types";

export function useTaxonomy(productId: string | null) {
  return useQuery({
    queryKey: ["taxonomy", productId],
    queryFn: () =>
      apiFetch<TaxonomyListResponse>(
        `/api/taxonomies?product_id=${productId}`,
      ),
    enabled: productId != null,
    staleTime: 30_000,
  });
}

/** GPT sinh proposal (tốn LLM) — proposal STATELESS. */
export function useGenerateProposal() {
  return useMutation({
    mutationFn: (body: TaxonomyGenerateRequest) =>
      apiFetch<TaxonomyGenerateResponse>("/api/taxonomies/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
  });
}

/** Human Gate: apply proposal (đã review/sửa) → Active Taxonomy / v2.
 * `jobId` (plan 46): bản nháp đến từ job nền → BE đánh dấu job `applied`. */
export function useApplyProposal(productId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ proposal, jobId }: { proposal: TaxonomyProposal; jobId?: string | null }) =>
      apiFetch<TaxonomyApplyResponse>("/api/taxonomies/apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ product_id: productId, proposal, job_id: jobId ?? null }),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["taxonomy", productId] });
      void qc.invalidateQueries({ queryKey: ["taxonomy-job", productId] });
      // version badge đọc từ products — đồng bộ sau khi bump.
      void qc.invalidateQueries({ queryKey: ["products"] });
    },
  });
}

/** Plan 46 — job sinh đề xuất mới nhất của sản phẩm (một cache chung cho
 * trang Chủ đề, lộ trình và màn kết quả import). Poll 3s khi đang chạy.
 * `awaitImportId`: màn kết quả import — job được BE tạo ngay sau khi nạp xong,
 * có thể chậm hơn lần poll đầu → poll tới khi thấy job của import đó (~30s). */
export function useTaxonomyJob(
  productId: string | null,
  options: { awaitImportId?: string | null } = {},
) {
  const { awaitImportId = null } = options;
  return useQuery({
    queryKey: ["taxonomy-job", productId],
    queryFn: () =>
      apiFetch<TaxonomyJob | null>(`/api/taxonomies/jobs/latest?product_id=${productId}`),
    enabled: productId != null,
    refetchInterval: (query) => {
      const job = query.state.data;
      if (job?.status === "running") return 3000;
      if (awaitImportId && job?.import_id !== awaitImportId && query.state.dataUpdateCount < 10) {
        return 3000;
      }
      return false;
    },
  });
}

/** Plan 46 — người bấm sinh đề xuất: tạo job nền (202), kết quả đọc qua poll. */
export function useStartTaxonomyJob(productId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Omit<TaxonomyGenerateRequest, "product_id">) =>
      apiFetch<TaxonomyJob>("/api/taxonomies/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ product_id: productId, ...body }),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["taxonomy-job", productId] });
    },
  });
}

/** Plan 46 — bỏ bản nháp (hoặc ẩn lỗi) của job: không hiện lại. */
export function useDismissTaxonomyJob(productId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (jobId: string) =>
      apiFetch<TaxonomyJob>(`/api/taxonomies/jobs/${jobId}/dismiss`, { method: "POST" }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["taxonomy-job", productId] });
    },
  });
}

/** GPT đề xuất topic từ pool uncategorized — pool rỗng không tốn LLM. */
export function useRecommendTopics() {
  return useMutation({
    mutationFn: (body: { product_id: string; pool_limit?: number }) =>
      apiFetch<TopicRecommendResponse>("/api/taxonomies/recommend", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
  });
}

/** Human Gate: nhận topic đề xuất → tạo node + bump version. */
export function useApplyRecommendations(productId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (topics: TopicRecommendation[]) =>
      apiFetch<TaxonomyApplyResponse>("/api/taxonomies/recommend/apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ product_id: productId, topics }),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["taxonomy", productId] });
      void qc.invalidateQueries({ queryKey: ["products"] });
    },
  });
}

/** Human CRUD (owner 2026-10-23): tự tay thêm node vào Active Taxonomy —
 * slug tự sinh phía BE, bump taxonomy_version. `name` = tiếng Anh canonical,
 * `name_vi` = nhãn hiển thị tiếng Việt (bỏ trống → BE fallback `name`). */
export function useCreateTaxonomyNode(productId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      name: string;
      name_vi?: string | null;
      parent_slug?: string | null;
      description?: string | null;
    }) =>
      apiFetch<TaxonomyNode>("/api/taxonomies/nodes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ product_id: productId, ...body }),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["taxonomy", productId] });
      void qc.invalidateQueries({ queryKey: ["products"] });
    },
  });
}

/** Human CRUD: đổi tên (EN canonical) / name_vi (hiển thị) / mô tả — slug
 * bất biến (plan 31). `name_vi` undefined = giữ nguyên nhãn hiển thị. */
export function useUpdateTaxonomyNode(productId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      slug,
      name,
      name_vi,
      description,
    }: {
      slug: string;
      name?: string;
      name_vi?: string;
      description?: string | null;
    }) =>
      apiFetch<TaxonomyNode>(`/api/taxonomies/nodes/${encodeURIComponent(slug)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ product_id: productId, name, name_vi, description }),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["taxonomy", productId] });
    },
  });
}

/** Human CRUD: xóa node lá (còn con → 409 từ BE). Dữ liệu cũ giữ nguyên slug. */
export function useDeleteTaxonomyNode(productId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (slug: string) =>
      apiFetch<void>(`/api/taxonomies/nodes/${encodeURIComponent(slug)}?product_id=${productId}`, {
        method: "DELETE",
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["taxonomy", productId] });
      void qc.invalidateQueries({ queryKey: ["products"] });
    },
  });
}

/** Vòng taxonomy evolution: clear nhãn rows uncategorized → run Analysis kế
 * tiếp enrich lại theo taxonomy mới. */
export function useReEnrichUncategorized() {
  return useMutation({
    mutationFn: (body: { product_id: string }) =>
      apiFetch<ReEnrichResponse>("/api/analysis/re-enrich-uncategorized", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
  });
}
