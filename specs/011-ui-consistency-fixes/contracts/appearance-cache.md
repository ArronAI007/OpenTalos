# Contract — 外观启动应用与本地缓存

**目的**：让主题/语言/强调色/字号/字体/壁纸/减少动画/对比度在任意入口首屏即生效，并与服务端设置保持一致。

## 1. 公共 API（`apps/web/lib/appearance.ts`）

```ts
export interface AppearanceSettings {
  theme: "system" | "light" | "dark";
  language: "zh" | "en";
  accent: string;
  text_size: "small" | "normal" | "large";
  ui_font: string;
  code_font: string;
  wallpaper: string;
  reduce_motion: boolean;
  contrast: "system" | "more" | "default";
}

export const APPEARANCE_CACHE_KEY = "opentalos.appearance.v1";

export function readCachedAppearance(): AppearanceSettings | null;
export function applyAppearance(settings: AppearanceSettings): void;
export function rememberAppearance(settings: AppearanceSettings): void;
export function toAppearance(settings: AppSettings): AppearanceSettings;
```

**行为契约**

| 函数 | 契约 |
|---|---|
| `readCachedAppearance` | 读取并逐字段校验；`v !== 1`、字段类型不符、JSON 非法 → 返回 `null` 并删除坏缓存；读写异常不得抛出 |
| `applyAppearance` | 幂等；只写 DOM（`classList`、`dataset`、CSS 变量 `--ui-font`/`--code-font`/`--wallpaper-image`/`--color-accent`） |
| `rememberAppearance` | 写缓存，`try/catch` 静默失败；不写任何非外观字段 |
| `toAppearance` | 从服务端设置对象裁剪出外观字段（白名单，避免把价格/密钥带入浏览器） |

## 2. 启动时序

```text
layout.tsx inline script      → 预置 .dark（现有，保留，防 FOUC）
AppShell mount                → readCachedAppearance() → applyAppearance()   （本地，立即）
                              → getAppSettings() → toAppearance() → applyAppearance() + rememberAppearance()
                              → 失败：保留本地结果，不阻塞渲染
设置页修改                     → applyAppearance() + rememberAppearance()  （即时）
```

**约束**

1. 首屏不得因等待设置接口而空白（缓存优先）。
2. 应用外观不得触发 React 重渲染（纯 DOM），避免闪烁。
3. 语言仍由 `AppShell` 的 `useLocalizedDom` 消费 `localStorage["opentalos.language"]`，由 `rememberAppearance` 一并写入。
4. 缓存不包含：模型、Provider、密钥、价格、告警阈值。

## 3. 验收

- `apps/web/lib/appearance.test.ts`：合法缓存往返、`v` 不匹配回退、字段类型错误回退、`toAppearance` 白名单。
- 组件测试：渲染 `AppShell` 且预置缓存 → `<html>` 带 `dark`、`data-text-size`、`--color-accent`。
- 手工：冷启动直接打开 `/usage`，六项外观在 200ms 内生效（quickstart §4.4）。
