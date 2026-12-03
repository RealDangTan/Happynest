import { describe, expect, it } from "vitest";
import { readSharpContext } from "./insight-patterns";

const FB = "3f2b8c1e-9a4d-4e2f-8b1a-0c9d8e7f6a5b";

describe("readSharpContext (plan 47)", () => {
  it("returns null for insights saved before plan 47", () => {
    expect(readSharpContext({})).toBeNull();
    expect(readSharpContext({ app_version: "2.17" })).toBeNull();
    expect(readSharpContext(null)).toBeNull();
    expect(readSharpContext({ patterns: [], non_obvious: [] })).toBeNull();
  });

  it("reads patterns, quotes and only trusts full feedback ids", () => {
    const ctx = readSharpContext({
      patterns: [
        {
          name: "Trừ tiền nhưng không mở khóa gói",
          mechanism: "Webhook không cập nhật quyền",
          who_and_when: "Người vừa nâng cấp",
          pain: "Mất tiền",
          sample_count: 4,
          quotes: [
            { ref: "F01", text: "Bị trừ tiền 2 lần", feedback_id: FB.toUpperCase(), source: "app" },
            { ref: "F02", text: "Không mở khóa", feedback_id: "3f2b8c1e-9a4d" },
            { ref: "F03", text: "" },
          ],
          repro: "Mua gói bằng thẻ test",
          done_when: "Mở khóa trong 5 giây",
        },
        { mechanism: "không có tên → bỏ" },
      ],
      non_obvious: ["Nhãn billing chỉ bắt một nửa", 3],
      label_blindspot: "ai_issue trống",
      sample: { verbatims_read: 62 },
    });
    expect(ctx?.patterns).toHaveLength(1);
    const [pattern] = ctx!.patterns;
    expect(pattern.quotes.map((q) => q.feedbackId)).toEqual([FB, undefined]);
    expect(pattern.whoAndWhen).toBe("Người vừa nâng cấp");
    expect(pattern.doneWhen).toBe("Mở khóa trong 5 giây");
    expect(ctx?.nonObvious).toEqual(["Nhãn billing chỉ bắt một nửa"]);
    expect(ctx?.verbatimsRead).toBe(62);
  });
});
