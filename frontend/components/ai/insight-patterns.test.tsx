import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { InsightPatterns } from "./insight-patterns";

const FB = "3f2b8c1e-9a4d-4e2f-8b1a-0c9d8e7f6a5b";
const context = {
  patterns: [
    {
      name: "Trừ tiền nhưng không mở khóa gói",
      mechanism: "Webhook thanh toán không cập nhật quyền",
      who_and_when: "Người vừa nâng cấp Pro",
      pain: "Mất tiền thật",
      sample_count: 4,
      quotes: [{ ref: "F01", text: "Bị trừ tiền 2 lần mà app vẫn báo chưa thanh toán", feedback_id: FB }],
      repro: "Mua gói bằng thẻ test",
      done_when: "Mở khóa trong 5 giây",
    },
    { name: "Bot nhắn khách lúc 2h sáng", mechanism: "Lịch gửi sai múi giờ", quotes: [] },
  ],
  non_obvious: ["Nhãn billing chỉ bắt được một nửa ca mất tiền."],
  label_blindspot: "ai_issue để trống ở phần lớn ca thanh toán",
  sample: { verbatims_read: 62 },
};

describe("explore answer pattern cards (plan 47)", () => {
  it("renders ranked mechanisms with verbatim quotes linking to the original feedback", () => {
    const html = renderToStaticMarkup(<InsightPatterns context={context} />);
    expect(html).toContain("Trừ tiền nhưng không mở khóa gói");
    expect(html).toContain("“Bị trừ tiền 2 lần mà app vẫn báo chưa thanh toán”");
    expect(html).toContain(`href="/feedbacks/${FB}"`);
    expect(html).toContain("4 phản hồi trong mẫu");
    expect(html).toContain("Đọc từ 62 phản hồi gốc");
    expect(html).toContain("Điều không hiển nhiên");
    expect(html).toContain("Nhãn tự động đang che mất");
    // ca tái hiện thu gọn mặc định — chỉ có nút mở
    expect(html).toContain('aria-expanded="false"');
    expect(html).not.toContain("Mua gói bằng thẻ test");
    expect(html.indexOf("Trừ tiền")).toBeLessThan(html.indexOf("Bot nhắn khách"));
  });

  it("renders nothing for insights saved before plan 47", () => {
    expect(renderToStaticMarkup(<InsightPatterns context={{ app_version: "2.17" }} />)).toBe("");
  });
});
