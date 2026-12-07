import { describe, expect, test } from "vitest";

import { allowanceValue } from "@/lib/allowance";

const QUOTA = { remaining: 30, limit_value: 100, unit: "USD" };

describe("allowanceValue", () => {
  test("used mode subtracts remaining from the limit", () => {
    expect(allowanceValue(QUOTA, "used")).toEqual({
      value: "70 USD",
      detail: "剩余 30 USD",
    });
  });

  test("left mode shows the remaining balance", () => {
    expect(allowanceValue(QUOTA, "left")).toEqual({
      value: "30 USD",
      detail: "上限 100 USD",
    });
  });

  test("falls back to remaining when no limit is recorded", () => {
    expect(allowanceValue({ remaining: 12.5, limit_value: 0, unit: "USD" }, "used")).toEqual({
      value: "12.5 USD",
      detail: "未记录上限",
    });
  });
});
