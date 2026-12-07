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

describe("allowanceValue for wallet balances", () => {
  test("balance windows always show the remaining amount", () => {
    const quota = { remaining: 65.91, limit_value: 65.91, unit: "CNY", window_name: "balance:CNY" };
    expect(allowanceValue(quota, "used")).toEqual({
      value: "65.91 CNY",
      detail: "Provider 余额",
    });
    expect(allowanceValue(quota, "left")).toEqual({
      value: "65.91 CNY",
      detail: "Provider 余额",
    });
  });

  test("plan windows still honour used/left", () => {
    const quota = { remaining: 30, limit_value: 100, unit: "USD", window_name: "5h" };
    expect(allowanceValue(quota, "used").value).toBe("70 USD");
    expect(allowanceValue(quota, "left").value).toBe("30 USD");
  });
});
