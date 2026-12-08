/** Compact token counts follow the interface language, not the unit preference. */
export function compactNumber(value: number): string {
  const english =
    typeof window !== "undefined" && window.localStorage.getItem("opentalos.language") === "en";
  return new Intl.NumberFormat(english ? "en-US" : "zh-CN", {
    notation: "compact",
  }).format(value);
}
