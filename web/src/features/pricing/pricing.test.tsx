import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PriceSummary, PricingError, total } from "./index";

describe("total", () => {
  it("汇总并打折，保留两位小数", () => {
    expect(total([10, 20.5], 0.8)).toBe(24.4);
    expect(total([])).toBe(0);
  });

  it("拒绝负数金额和越界折扣", () => {
    expect(() => total([-1])).toThrow(PricingError);
    expect(() => total([1], 0)).toThrow(PricingError);
    expect(() => total([1], Number.NaN)).toThrow(PricingError);
  });
});

describe("PriceSummary", () => {
  it("显示折后合计", () => {
    render(<PriceSummary amounts={[100, 50]} rate={0.9} />);
    expect(screen.getByText("折后合计：135.00")).toBeTruthy();
  });

  it("输入不合法时显示原因", () => {
    render(<PriceSummary amounts={[100]} rate={2} />);
    expect(screen.getByText(/折扣率必须在/)).toBeTruthy();
  });
});
