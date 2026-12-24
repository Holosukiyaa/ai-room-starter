import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { CheckoutPage } from "./index";

describe("CheckoutPage", () => {
  it("默认输入下显示 135.00，改折扣后实时更新", () => {
    render(<CheckoutPage />);
    expect(screen.getByText("折后合计：135.00")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("折扣率"), { target: { value: "0.5" } });
    expect(screen.getByText("折后合计：75.00")).toBeTruthy();
  });

  it("金额里有非数字时提示，不显示结算", () => {
    render(<CheckoutPage />);
    fireEvent.change(screen.getByLabelText("金额（用逗号分隔）"), { target: { value: "100, abc" } });
    expect(screen.getByRole("alert").textContent).toContain("不是数字");
    expect(screen.queryByText(/折后合计/)).toBeNull();
  });
});
