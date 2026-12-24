import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Field } from "./index";

describe("Field", () => {
  it("把输入的文字交给 onChange", () => {
    const onChange = vi.fn();
    render(<Field label="金额" value="" onChange={onChange} />);
    fireEvent.change(screen.getByLabelText("金额"), { target: { value: "100" } });
    expect(onChange).toHaveBeenCalledWith("100");
  });

  it("有 error 时显示提示并标记输入框", () => {
    render(<Field label="金额" value="x" onChange={() => {}} error="不是数字" />);
    expect(screen.getByRole("alert").textContent).toBe("不是数字");
    expect(screen.getByLabelText("金额").getAttribute("aria-invalid")).toBe("true");
  });
});
