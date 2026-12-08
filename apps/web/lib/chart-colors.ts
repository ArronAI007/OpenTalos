/** Chart palettes: the colorblind mode swaps in the Okabe-Ito set (015 US5). */
export const DEFAULT_CHART_COLORS = [
  "#5b5bd6", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444", "#a855f7",
];

export const COLORBLIND_CHART_COLORS = [
  "#0072b2", "#e69f00", "#009e73", "#cc79a7", "#56b4e9", "#f0e442",
];

export function chartPalette(colorblind?: string | null): string[] {
  return colorblind && colorblind !== "none"
    ? COLORBLIND_CHART_COLORS
    : DEFAULT_CHART_COLORS;
}

const STATUS_LABELS: Record<string, string> = {
  ok: "成功",
  failed: "失败",
  cancelled: "已取消",
  timeout: "超时",
  error: "错误",
};

export function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status;
}
