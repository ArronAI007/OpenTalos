/**
 * Quota card presentation driven by the `allowance_display` setting.
 * `used = limit - remaining`; without a recorded limit we can only show the
 * remaining balance (012 FR-002).
 */

export interface QuotaLike {
  remaining: number;
  limit_value: number;
  unit: string;
}

export interface AllowanceView {
  value: string;
  detail: string;
}

function number(value: number): string {
  return Number(value).toLocaleString("en-US", { maximumFractionDigits: 2 });
}

export function allowanceValue(quota: QuotaLike, mode: "used" | "left"): AllowanceView {
  const remaining = Number(quota.remaining) || 0;
  const limit = Number(quota.limit_value) || 0;
  const unit = quota.unit ?? "";
  if (limit <= 0) {
    return { value: `${number(remaining)} ${unit}`.trim(), detail: "未记录上限" };
  }
  if (mode === "left") {
    return {
      value: `${number(remaining)} ${unit}`.trim(),
      detail: `上限 ${number(limit)} ${unit}`.trim(),
    };
  }
  return {
    value: `${number(Math.max(0, limit - remaining))} ${unit}`.trim(),
    detail: `剩余 ${number(remaining)} ${unit}`.trim(),
  };
}
