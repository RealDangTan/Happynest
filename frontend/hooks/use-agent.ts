"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/lib/api";
import type {
  AgentDecision,
  AgentGraph,
  AgentRunListResponse,
  AgentRunStatusResponse,
  AgentRunTimeline,
  AgentTraceResponse,
} from "@/lib/types";

export const AGENT_DECISION_KEY = ["agent", "decision"] as const;

export type AgentDecisionVariables = {
  runId: string;
  action: AgentDecision;
  editedInsight?: { title?: string; finding?: string };
  reason?: string;
  /** Số lượt duyệt đã thấy lúc gửi — chỉ dùng phía client để hiện bong bóng
   * quyết định cho tới khi timeline có lượt mới (không gửi lên server). */
  knownReviews?: number;
};

/** UNDERSTAND investigation — graph runs in background to the Gate #2 interrupt. */
export function useCreateAgentRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { product_id: string; question: string }) =>
      apiFetch<{ run_id: string }>("/api/agent/runs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["analysis", "runs"] });
      void qc.invalidateQueries({ queryKey: ["agent", "runs"] });
    },
  });
}

/** Lịch sử điều tra của sản phẩm (plan 44) — câu hỏi + trạng thái. */
export function useAgentRuns(productId: string | null) {
  return useQuery({
    queryKey: ["agent", "runs", productId],
    enabled: productId != null,
    queryFn: () =>
      apiFetch<AgentRunListResponse>(`/api/agent/runs?product_id=${productId}&limit=50`),
    refetchInterval: (query) =>
      query.state.data?.items.some((run) => run.status === "running") ? 15_000 : false,
    staleTime: 10_000,
  });
}

/** Câu hỏi + các lượt duyệt đã ghi — dựng lại luồng chat sau F5. Poll thưa khi
 * graph còn chạy để bong bóng quyết định hiện ngay khi backend ghi xong. */
export function useAgentTimeline(runId: string | null, active: boolean) {
  return useQuery({
    queryKey: ["agent", "run", runId, "timeline"],
    enabled: runId != null,
    queryFn: () => apiFetch<AgentRunTimeline>(`/api/agent/runs/${runId}/timeline`),
    refetchInterval: active ? 4000 : false,
    staleTime: 0,
  });
}

/** Poll while running; stop once the gate decision or a final status lands. */
export function useAgentRun(runId: string | null) {
  return useQuery({
    queryKey: ["agent", "run", runId],
    enabled: runId != null,
    queryFn: () =>
      apiFetch<AgentRunStatusResponse>(`/api/agent/runs/${runId}`),
    // pending_approval chỉ đổi khi CHÍNH người dùng quyết định (mutation tự
    // cập nhật cache) — poll thưa để bộ đếm task toàn app không tạo tải nền.
    refetchInterval: (query) => {
      const status = query.state.data?.status ?? "";
      if (status === "decision_processing") return 1500;
      if (status === "running") return 3000;
      if (status === "pending_approval") return 15_000;
      return false;
    },
    staleTime: 0,
  });
}

/** Đường đi realtime của graph (plan 45) — poll 2s khi run còn chạy. */
export function useAgentGraph(runId: string | null, live: boolean) {
  return useQuery({
    queryKey: ["agent", "run", runId, "graph"],
    enabled: runId != null,
    queryFn: () => apiFetch<AgentGraph>(`/api/agent/runs/${runId}/graph`),
    refetchInterval: live ? 2000 : false,
    staleTime: 0,
  });
}

/** Live metadata trace (HAX G4) — poll while the investigation runs, then stop. */
export function useAgentTrace(runId: string | null, active: boolean) {
  return useQuery({
    queryKey: ["agent", "run", runId, "trace"],
    enabled: runId != null,
    queryFn: () =>
      apiFetch<AgentTraceResponse>(`/api/agent/runs/${runId}/trace`),
    refetchInterval: active ? 2000 : false,
    staleTime: 0,
  });
}

/** Gate #2 — the final human decision on a finding. */
export function useAgentDecision() {
  const qc = useQueryClient();
  return useMutation({
    mutationKey: AGENT_DECISION_KEY,
    mutationFn: ({
      runId,
      action,
      editedInsight,
      reason,
    }: AgentDecisionVariables) =>
      apiFetch<{
        run_id: string;
        final_status: string | null;
        insights_created: string[];
      }>(`/api/agent/runs/${runId}/decision?background=true`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action,
          edited_insight: editedInsight ?? null,
          reason: reason ?? null,
        }),
      }),
    onSuccess: (_result, variables) => {
      qc.setQueryData<AgentRunStatusResponse>(["agent", "run", variables.runId], old => old ? {
        ...old, status: "decision_processing", error: null,
      } : old);
      void qc.invalidateQueries({ queryKey: ["agent"] });
      void qc.invalidateQueries({ queryKey: ["insights"] });
      void qc.invalidateQueries({ queryKey: ["analysis", "runs"] });
    },
  });
}
