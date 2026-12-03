import { describe, expect, it } from "vitest";

import {
  displaySlug,
  groupProposalTree,
  groupTaxonomyTree,
  proposalShape,
  selectedProposalPayload,
  taxonomyJobPhase,
} from "./taxonomy";
import type { ProposedTopic, TaxonomyJob, TaxonomyNode } from "./types";

const node = (overrides: Partial<TaxonomyNode>): TaxonomyNode => ({
  id: "id",
  product_id: "p",
  parent_id: null,
  name: "N",
  name_vi: null,
  slug: "n",
  description: null,
  kind: "canonical",
  status: "active",
  evidence_count: 0,
  first_seen: null,
  last_seen: null,
  created_at: "2026-01-01",
  ...overrides,
});

describe("groupProposalTree", () => {
  it("gom con vào đúng cha theo NAME và giữ thứ tự gốc", () => {
    const topics: ProposedTopic[] = [
      { name: "Payment", parent: null },
      { name: "Payment failure", parent: "Payment" },
      { name: "Refund", parent: "Payment" },
      { name: "Search", parent: null },
    ];
    const tree = groupProposalTree(topics);
    expect(tree).toHaveLength(2);
    expect(tree[0].root.name).toBe("Payment");
    expect(tree[0].children.map((c) => c.name)).toEqual([
      "Payment failure",
      "Refund",
    ]);
    expect(tree[1].root.name).toBe("Search");
    expect(tree[1].children).toHaveLength(0);
  });

  it("parent lạ → node thăng cấp root thay vì mất tích", () => {
    const topics: ProposedTopic[] = [
      { name: "Orphan", parent: "Ghost" },
      { name: "Root", parent: null },
    ];
    const tree = groupProposalTree(topics);
    expect(tree.map((r) => r.root.name)).toEqual(["Orphan", "Root"]);
  });
});

describe("groupTaxonomyTree", () => {
  it("dựng cây theo parent_id, bỏ con mồ côi lên root", () => {
    const root = node({ id: "r", name: "Payment", slug: "payment" });
    const child = node({
      id: "c",
      name: "Payment failure",
      slug: "payment.payment_failure",
      parent_id: "r",
    });
    const orphan = node({ id: "x", name: "X", parent_id: "missing" });
    const tree = groupTaxonomyTree([root, child, orphan]);
    expect(tree).toHaveLength(2);
    expect(tree[0].children).toHaveLength(1);
    expect(tree[1].node.id).toBe("x");
  });
});

describe("selectedProposalPayload", () => {
  it("chỉ giữ node được chọn; parent bị bỏ → thăng cấp root", () => {
    const topics: ProposedTopic[] = [
      { name: "Payment", parent: null, selected: false },
      {
        name: "Payment Failure",
        name_vi: "Lỗi thanh toán",
        parent: "Payment",
      },
      { name: "Search", name_vi: "Tìm kiếm", parent: null },
      { name: "Bỏ", parent: "Search", selected: false },
    ];
    expect(selectedProposalPayload(topics)).toEqual([
      {
        name: "Payment Failure",
        name_vi: "Lỗi thanh toán",
        parent: null,
        description: null,
      },
      { name: "Search", name_vi: "Tìm kiếm", parent: null, description: null },
    ]);
  });

  it("mặc định selected khi thiếu field; name_vi fallback = name", () => {
    expect(selectedProposalPayload([{ name: "A", parent: null }])).toEqual([
      { name: "A", name_vi: "A", parent: null, description: null },
    ]);
  });
});

describe("displaySlug", () => {
  it("giữ slug, null → gạch", () => {
    expect(displaySlug("payment.payment_failure")).toBe(
      "payment.payment_failure",
    );
    expect(displaySlug(null)).toBe("—");
  });
});

const job = (overrides: Partial<TaxonomyJob>): TaxonomyJob => ({
  id: "j",
  product_id: "p",
  import_id: null,
  trigger: "import",
  status: "completed",
  review_status: null,
  sample_size: 30,
  proposal: { topics: [{ name: "A", parent: null }] },
  stats: null,
  error: null,
  created_at: "2026-12-03",
  completed_at: "2026-12-03",
  ...overrides,
});

describe("taxonomyJobPhase", () => {
  it("phân loại trạng thái job cho importer / trang Chủ đề", () => {
    expect(taxonomyJobPhase(null)).toBeNull();
    expect(taxonomyJobPhase(job({ status: "running", proposal: null }))).toBe("running");
    expect(taxonomyJobPhase(job({}))).toBe("review");
    expect(taxonomyJobPhase(job({ review_status: "applied" }))).toBe("applied");
    expect(taxonomyJobPhase(job({ review_status: "superseded" }))).toBe("closed");
    expect(taxonomyJobPhase(job({ status: "failed", proposal: null }))).toBe("failed");
    expect(taxonomyJobPhase(job({ status: "failed", review_status: "dismissed" }))).toBe("closed");
  });
});

describe("proposalShape", () => {
  it("đếm cha và con; parent lạ tính là cha", () => {
    expect(
      proposalShape([
        { name: "Sync", parent: null },
        { name: "Note Sync", parent: "Sync" },
        { name: "Photo Sync", parent: "Sync" },
        { name: "Orphan", parent: "Ghost" },
      ]),
    ).toEqual({ roots: 2, children: 2 });
  });
});
