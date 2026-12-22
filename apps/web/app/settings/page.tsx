"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import {
  applyAppearance,
  rememberAppearance,
  rememberSidebarPrefs,
  toAppearance,
} from "@/lib/appearance";

import {
  ActivityIcon,
  ArchiveRestoreIcon,
  ChartBarIcon,
  InfoIcon,
  ServerIcon,
  SettingsIcon,
  ShieldIcon,
  SparklesIcon,
} from "@/components/ui/icons";
import { applyDesktopSetting, applyShortcut, desktopBridge, getDesktopCapabilities } from "@/lib/desktop-api";
import { parseTrayWindows, toggleTrayWindow } from "@/lib/desktop-preferences";
import { GATEWAY_URL } from "@/lib/gateway-api";
import { SecurityCenter } from "@/components/security/SecurityCenter";
import {
  downloadBackup,
  getSyncStatus,
  latestAutoConflictRun,
  listSyncRuns,
  saveSecret,
  SyncConflictError,
  testSyncProvider,
  uploadBackup,
  type SyncRun,
  type SyncStatus,
} from "@/lib/sync-api";
import { Switch } from "@/components/ui/Switch";
import {
  exportUsageOtlp,
  getOtlpSettings,
  listDefaultModels,
  listModelPrices,
  listProviderAccounts,
  setPriceCurrency,
  updateOtlpSettings,
  type DefaultModels,
  type OtlpSettings,
  type ProviderAccount,
} from "@/lib/model-control-api";
import {
  checkForUpdate,
  downloadUpdate,
  fetchReleaseInfo,
  installStagedUpdate,
  type ReleaseInfo,
  type UpdateCheckResult,
} from "@/lib/release-api";
import {
  exportAppSettings,
  getAppSettings,
  SETTINGS_DEFAULTS,
  importAppSettings,
  resetAppSettings,
  testProxy,
  updateAppSettings,
  type AppSettings,
  type ProxyTestResult,
} from "@/lib/settings-api";

type TabId =
  | "general"
  | "usage"
  | "network"
  | "models"
  | "privacy"
  | "observability"
  | "backup"
  | "about";

const TABS = [
  { id: "general", label: "常规", icon: SettingsIcon },
  { id: "usage", label: "额度", icon: ChartBarIcon },
  { id: "network", label: "网络与共享", icon: ServerIcon },
  { id: "models", label: "模型", icon: SparklesIcon },
  { id: "privacy", label: "隐私", icon: ShieldIcon },
  { id: "observability", label: "可观测性", icon: ActivityIcon },
  { id: "backup", label: "同步与备份", icon: ArchiveRestoreIcon },
  { id: "about", label: "关于", icon: InfoIcon },
] satisfies Array<{ id: TabId; label: string; icon: typeof SettingsIcon }>;

const EMPTY_SETTINGS: AppSettings = { ...SETTINGS_DEFAULTS };
export default function SettingsPage() {
  const [activeTab, setActiveTab] = useState<TabId>("general");
  const [draft, setDraft] = useState<AppSettings>(EMPTY_SETTINGS);
  const [currency, setCurrency] = useState("USD");
  const [accounts, setAccounts] = useState<ProviderAccount[]>([]);
  const [defaults, setDefaults] = useState<DefaultModels | null>(null);
  const [release, setRelease] = useState<ReleaseInfo | null>(null);
  const [update, setUpdate] = useState<UpdateCheckResult | null>(null);
  const [otlp, setOtlp] = useState<OtlpSettings | null>(null);
  const [proxyResult, setProxyResult] = useState<ProxyTestResult | null>(null);
  const [shortcutSaved, setShortcutSaved] = useState("");
  const [shortcutStatus, setShortcutStatus] = useState<string | null>(null);
  const [desktopCaps, setDesktopCaps] = useState<Record<string, { available: boolean; reason?: string }>>({});
  const [sync, setSync] = useState<SyncStatus | null>(null);
  const [syncRuns, setSyncRuns] = useState<SyncRun[]>([]);
  const [syncMessage, setSyncMessage] = useState<string | null>(null);
  const [syncConflict, setSyncConflict] = useState<SyncConflictError | null>(null);
  const [secrets, setSecrets] = useState({ sync_webdav_password: "", sync_s3_access_key: "", sync_s3_secret_key: "", sync_github_token: "", sync_passphrase: "" });
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const settingsInitialized = useRef(false);
  const otlpInitialized = useRef(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    Promise.allSettled([
      getAppSettings(),
      listProviderAccounts(),
      fetchReleaseInfo(),
      listModelPrices(),
      listDefaultModels(),
      getOtlpSettings(),
    ]).then((results) => {
      const [
        settingsResult,
        accountResult,
        releaseResult,
        priceResult,
        defaultResult,
        otlpResult,
      ] = results;
      if (settingsResult.status === "fulfilled") {
        setDraft(settingsResult.value);
        setShortcutSaved(settingsResult.value.quick_panel_shortcut);
      }
      if (accountResult.status === "fulfilled") setAccounts(accountResult.value);
      if (releaseResult.status === "fulfilled") setRelease(releaseResult.value);
      if (priceResult.status === "fulfilled") setCurrency(priceResult.value.currency);
      if (defaultResult.status === "fulfilled") setDefaults(defaultResult.value);
      if (otlpResult.status === "fulfilled") setOtlp(otlpResult.value);
      setLoaded(true);
    });
    void getDesktopCapabilities().then(setDesktopCaps);
    void refreshSync();
  }, []);

  useEffect(() => {
    const requested = new URLSearchParams(window.location.search).get("tab");
    if (requested && TABS.some((tab) => tab.id === requested)) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setActiveTab(requested as TabId);
    }
  }, []);

  useEffect(() => {
    if (!loaded) return;
    if (!settingsInitialized.current) {
      settingsInitialized.current = true;
      return;
    }
    const timer = window.setTimeout(() => {
      setError(null);
      void updateAppSettings(draft).catch((err) =>
        setError(err instanceof Error ? err.message : "自动保存设置失败")
      );
      void setPriceCurrency(currency).catch(() => undefined);
    }, 500);
    return () => window.clearTimeout(timer);
  }, [draft, currency, loaded]);

  useEffect(() => {
    if (!otlp) return;
    if (!otlpInitialized.current) {
      otlpInitialized.current = true;
      return;
    }
    const timer = window.setTimeout(() => {
      void updateOtlpSettings({
        enabled: otlp.enabled,
        endpoint: otlp.endpoint ?? "",
        headers_json: otlp.headers_json ?? "",
        batch_size: otlp.batch_size,
      })
        .then(setOtlp)
        .catch((err) =>
          setError(err instanceof Error ? err.message : "自动保存 OTLP 失败")
        );
    }, 500);
    return () => window.clearTimeout(timer);
  }, [otlp]);

  useEffect(() => {
    const appearance = toAppearance(draft);
    applyAppearance(appearance);
    rememberAppearance(appearance);
    rememberSidebarPrefs(draft.show_projects, draft.show_provider_search);
  }, [draft]);

  useEffect(() => {
    if (!loaded) return;
    const timer = window.setInterval(() => {
      void Promise.allSettled([getSyncStatus(), listSyncRuns()]).then(
        ([statusResult, runsResult]) => {
          if (statusResult.status === "fulfilled") setSync(statusResult.value);
          if (runsResult.status === "fulfilled") setSyncRuns(runsResult.value.runs);
        }
      );
    }, 30000);
    return () => window.clearInterval(timer);
  }, [loaded]);

  const patch = <K extends keyof AppSettings>(key: K, value: AppSettings[K]) => {
    setDraft((current) => ({ ...current, [key]: value }));
  };

  async function refreshSync() {
    const [status, runs] = await Promise.allSettled([getSyncStatus(), listSyncRuns()]);
    if (status.status === "fulfilled") setSync(status.value);
    if (runs.status === "fulfilled") setSyncRuns(runs.value.runs);
  }

  async function handleSaveSecrets() {
    setSyncMessage(null);
    try {
      for (const [name, value] of Object.entries(secrets)) {
        if (value) await saveSecret(name, value);
      }
      setSecrets({ sync_webdav_password: "", sync_s3_access_key: "", sync_s3_secret_key: "", sync_github_token: "", sync_passphrase: "" });
      setSyncMessage("凭据已保存");
      await refreshSync();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存凭据失败");
    }
  }

  async function handleSyncUpload(force?: "local") {
    setSyncMessage(null);
    setSyncConflict(null);
    try {
      const result = await uploadBackup(force);
      setSyncMessage(`已上传 ${result.version}（${result.bytes} 字节）`);
      await refreshSync();
    } catch (err) {
      if (err instanceof SyncConflictError) {
        setSyncConflict(err);
        return;
      }
      setError(err instanceof Error ? err.message : "上传失败");
    }
  }

  async function handleSyncDownload() {
    setSyncMessage(null);
    try {
      const result = await downloadBackup();
      setSyncMessage(`已恢复 ${result.version}：${result.restored.join(", ")}`);
      await refreshSync();
    } catch (err) {
      setError(err instanceof Error ? err.message : "下载恢复失败");
    }
  }

  async function handleSyncTest() {
    setSyncMessage(null);
    try {
      const result = await testSyncProvider();
      setSyncMessage(`连接正常（${result.latency_ms}ms）`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "连接失败");
    }
  }

  async function applyDesktop(key: keyof AppSettings, value: AppSettings[keyof AppSettings]) {
    patch(key, value as never);
    const result = await applyDesktopSetting(String(key), value);
    if (!result.ok) setError(result.error ?? "应用桌面设置失败");
  }

  async function handleApplyShortcut() {
    setError(null);
    setShortcutStatus(null);
    if (!desktopBridge()) {
      setShortcutStatus("已保存；桌面端运行时会注册该快捷键");
      return;
    }
    const result = await applyShortcut(draft.quick_panel_shortcut);
    if (!result.ok) {
      patch("quick_panel_shortcut", shortcutSaved);
      setError(result.error ?? "快捷键注册失败");
      setShortcutStatus(`失败：${result.status ?? "unknown"}`);
      return;
    }
    setShortcutSaved(draft.quick_panel_shortcut);
    setShortcutStatus(result.status === "unset" ? "已清除快捷键" : "快捷键已注册");
  }

  async function handleProxyTest() {
    setBusy(true);
    setError(null);
    setProxyResult(null);
    try {
      setProxyResult(await testProxy(draft.proxy));
    } catch (err) {
      setError(err instanceof Error ? err.message : "代理测试失败");
    } finally {
      setBusy(false);
    }
  }

  async function handleExportSettings() {
    setError(null);
    try {
      const payload = await exportAppSettings();
      const blob = new Blob([JSON.stringify(payload, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "opentalos-settings.json";
      anchor.click();
      URL.revokeObjectURL(url);
      setMessage("设置已导出");
    } catch (err) {
      setError(err instanceof Error ? err.message : "导出设置失败");
    }
  }

  async function handleImportSettings(file: File) {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const parsed = JSON.parse(await file.text()) as {
        settings?: AppSettings;
      } & Partial<AppSettings>;
      const imported = await importAppSettings(parsed.settings ?? (parsed as AppSettings));
      setDraft(imported);
      setMessage("设置已导入");
    } catch (err) {
      setError(err instanceof Error ? err.message : "导入设置失败");
    } finally {
      setBusy(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  async function handleResetSettings() {
    if (!window.confirm("恢复默认设置？代理和外观偏好会被重置。")) return;
    setBusy(true);
    setError(null);
    try {
      setDraft(await resetAppSettings());
      setMessage("已恢复默认设置");
    } catch (err) {
      setError(err instanceof Error ? err.message : "恢复默认设置失败");
    } finally {
      setBusy(false);
    }
  }

  async function handleExportOtlp() {
    setBusy(true);
    setError(null);
    try {
      const result = await exportUsageOtlp();
      setMessage(`已导出 ${result.exported} 条，${result.batches} 个批次`);
      setOtlp(await getOtlpSettings());
    } catch (err) {
      setError(err instanceof Error ? err.message : "OTLP 导出失败");
    } finally {
      setBusy(false);
    }
  }

  async function handleUpdateCheck() {
    setBusy(true);
    setMessage(null);
    try {
      const result = await checkForUpdate();
      setUpdate(result);
      setMessage(
        result.available
          ? `发现新版本 ${result.manifest.version}`
          : `当前已是最新版本 ${result.current_version}`
      );
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "检查更新失败");
    } finally {
      setBusy(false);
    }
  }

  async function handleUpdateDownload() {
    setBusy(true);
    setMessage(null);
    try {
      const pending = await downloadUpdate();
      setRelease((current) => (current ? { ...current, pending } : current));
      setMessage(`版本 ${pending.version} 已下载并校验`);
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "下载更新失败");
    } finally {
      setBusy(false);
    }
  }

  async function handleUpdateInstall() {
    setBusy(true);
    setMessage(null);
    try {
      await installStagedUpdate();
      setMessage("正在重启并安装更新…");
    } catch (err) {
      setBusy(false);
      setMessage(err instanceof Error ? err.message : "启动安装失败");
    }
  }

  const autoConflictRun = latestAutoConflictRun(syncRuns);

  return (
    <section className="p-6">
      {error && <p className="mb-3 text-sm text-red-500">{error}</p>}
      {message && <p className="mb-3 text-sm text-emerald-600">{message}</p>}

      <div className="grid gap-6 lg:grid-cols-[190px_minmax(0,1fr)]">
        <aside className="lg:sticky lg:top-4 lg:self-start">
          <nav
            aria-label="设置分类"
            className="flex gap-1 overflow-x-auto rounded-lg border border-border bg-surface p-1 lg:flex-col lg:overflow-visible"
          >
            {TABS.map((tab) => {
              const Icon = tab.icon;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setActiveTab(tab.id)}
                  aria-current={activeTab === tab.id ? "page" : undefined}
                  className={`flex shrink-0 items-center gap-2 rounded-md px-3 py-2 text-left text-sm ${
                    activeTab === tab.id
                      ? "bg-sidebar font-medium text-text"
                      : "text-text-secondary hover:bg-sidebar hover:text-text"
                  }`}
                >
                  <Icon width={16} height={16} />
                  {tab.label}
                </button>
              );
            })}
          </nav>
        </aside>

        <div className="min-w-0 space-y-5">
      {activeTab === "general" && (
        <div className="space-y-5">
          <SettingsCard>
            <SettingRow label="界面语言" description="选择界面显示语言。">
              <select data-no-i18n value={draft.language} onChange={(event) => patch("language", event.target.value as AppSettings["language"])} className={inputCls}>
                <option value="zh">简体中文</option>
                <option value="en">English</option>
              </select>
            </SettingRow>
            <SettingRow label="主题" description="跟随系统，或固定浅色/深色。">
              <select
                value={draft.theme}
                onChange={(event) =>
                  patch("theme", event.target.value as AppSettings["theme"])
                }
                className={inputCls}
              >
                <option value="system">跟随系统</option>
                <option value="light">浅色</option>
                <option value="dark">深色</option>
              </select>
            </SettingRow>
            <SettingRow label="强调色" description="按钮、链接和选中态使用这个颜色。">
              <div className="flex items-center gap-2">
                <input
                  type="color"
                  value={draft.accent || "#4f46e5"}
                  onChange={(event) => patch("accent", event.target.value)}
                  className="h-8 w-10 rounded border border-border bg-transparent"
                />
                <button
                  type="button"
                  onClick={() => patch("accent", "")}
                  className="text-xs text-text-secondary hover:text-text"
                >
                  恢复默认
                </button>
              </div>
            </SettingRow>
            <SettingRow label="字号" description="影响整个界面的基准字号。">
              <select
                value={draft.text_size}
                onChange={(event) =>
                  patch("text_size", event.target.value as AppSettings["text_size"])
                }
                className={inputCls}
              >
                <option value="small">小</option>
                <option value="normal">标准</option>
                <option value="large">大</option>
              </select>
            </SettingRow>
            <ToggleRow
              label="减少动画"
              description="关闭页面过渡和大部分动效。"
              checked={draft.reduce_motion}
              onChange={(value) => patch("reduce_motion", value)}
            />
            <SettingRow label="对比度" description="增强文字和分隔线对比。">
              <select value={draft.contrast} onChange={(event) => patch("contrast", event.target.value as AppSettings["contrast"])} className={inputCls}>
                <option value="system">跟随系统</option>
                <option value="more">增强</option>
                <option value="normal">标准</option>
              </select>
            </SettingRow>
            <SettingRow label="色盲友好配色" description="把红/绿语义色换成更易区分的配色。">
              <select value={draft.colorblind_safe ?? "none"} onChange={(event) => patch("colorblind_safe", event.target.value as AppSettings["colorblind_safe"])} className={inputCls}>
                <option value="none">关闭</option>
                <option value="deutan">红绿色弱（Deutan）</option>
                <option value="protan">红色弱（Protan）</option>
                <option value="tritan">蓝黄色弱（Tritan）</option>
              </select>
            </SettingRow>
            <SettingRow label="背景图片 URL" description="设置为界面背景，留空恢复纯色。">
              <input value={draft.wallpaper} onChange={(event) => patch("wallpaper", event.target.value)} placeholder="https://..." className={inputCls} />
            </SettingRow>
            <SettingRow label="界面字体">
              <div className="space-y-1">
                <select value={draft.ui_font} onChange={(event) => patch("ui_font", event.target.value)} className={inputCls}>
                  <option value="">系统默认</option>
                  <option value="&#45;apple-system, BlinkMacSystemFont, &quot;SF Pro Text&quot;, sans-serif">SF Pro / 系统</option>
                  <option value="PingFang SC, sans-serif">苹方 PingFang SC</option>
                  <option value="Helvetica Neue, Arial, sans-serif">Helvetica Neue</option>
                  <option value="Georgia, serif">Georgia</option>
                  <option value="Songti SC, serif">宋体 Songti SC</option>
                  <option value="Kaiti SC, serif">楷体 Kaiti SC</option>
                </select>
                <p data-no-i18n className="truncate text-xs text-text-secondary" style={{ fontFamily: draft.ui_font || undefined }}>
                  Aa 中文 0123 · Interface preview
                </p>
              </div>
            </SettingRow>
            <SettingRow label="代码字体">
              <div className="space-y-1">
                <select value={draft.code_font} onChange={(event) => patch("code_font", event.target.value)} className={inputCls}>
                  <option value="">系统等宽</option>
                  <option value="ui-monospace, SFMono-Regular, Menlo, Monaco, monospace">系统等宽</option>
                  <option value="SF Mono, Menlo, monospace">SF Mono</option>
                  <option value="Menlo, monospace">Menlo</option>
                  <option value="Monaco, monospace">Monaco</option>
                  <option value="Courier New, monospace">Courier New</option>
                  <option value="JetBrains Mono, monospace">JetBrains Mono</option>
                </select>
                <code className="block truncate text-xs text-text-secondary" style={{ fontFamily: draft.code_font || undefined }}>
                  const answer = 42;
                </code>
              </div>
            </SettingRow>
          </SettingsCard>
          <SettingsCard title="侧栏与页头" description="侧栏和供应商页面的显示项。">
            <ToggleRow label="显示项目切换" description="在侧栏显示项目文件夹和项目分组。" checked={draft.show_projects} onChange={(value) => patch("show_projects", value)} />
            <ToggleRow label="显示供应商搜索" description="在供应商页面显示搜索框。" checked={draft.show_provider_search} onChange={(value) => patch("show_provider_search", value)} />
          </SettingsCard>
          <SettingsCard title="菜单栏、托盘与快速面板" description="控制菜单栏图标元素、显示窗口和面板入口。">
            <ToggleRow label="显示图标" description="在托盘显示 OpenTalos 图标。" checked={draft.tray_show_logo} onChange={(value) => patch("tray_show_logo", value)} />
            <ToggleRow label="显示节奏条" description="用进度条表示当日成本节奏。" checked={draft.tray_show_pace} onChange={(value) => patch("tray_show_pace", value)} />
            <ToggleRow label="显示数字徽标" description="在图标上叠加当日 Token 数。" checked={draft.tray_show_number} onChange={(value) => patch("tray_show_number", value)} />
            <SettingRow label="菜单栏窗口" description="选择菜单栏中显示的内容。">
              <div className="flex items-center gap-4 text-sm">
                {(["usage", "cost", "status"] as const).map((window) => (
                  <label key={window} className="flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={parseTrayWindows(draft.tray_windows).includes(window)}
                      onChange={() => patch("tray_windows", toggleTrayWindow(draft.tray_windows, window))}
                    />
                    {window === "usage" ? "用量" : window === "cost" ? "金额" : "服务状态"}
                  </label>
                ))}
              </div>
            </SettingRow>
            <SettingRow label="点击托盘" description="单击托盘图标时的默认动作。">
              <select value={draft.tray_click} onChange={(event) => patch("tray_click", event.target.value as AppSettings["tray_click"])} className={inputCls}>
                <option value="panel">打开快速面板</option>
                <option value="window">打开主窗口</option>
              </select>
            </SettingRow>
            <SettingRow label="快速面板快捷键" description="需要桌面端运行；冲突时保留原快捷键。">
              <div className="flex flex-wrap items-center gap-2">
                <input
                  value={draft.quick_panel_shortcut}
                  onChange={(event) => patch("quick_panel_shortcut", event.target.value)}
                  placeholder="cmd+shift+space"
                  className={`${inputCls} w-48`}
                />
                <button
                  type="button"
                  onClick={() => void handleApplyShortcut()}
                  className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar"
                >
                  应用快捷键
                </button>
                {shortcutStatus && <span className="text-xs text-text-secondary">{shortcutStatus}</span>}
              </div>
            </SettingRow>
          </SettingsCard>
          <SettingsCard title="启动与生命周期" description="开机启动、退出行为和系统集成；不可用项会说明原因。">
            <ToggleRow label="开机启动" description="登录系统后自动启动 OpenTalos。" checked={draft.open_at_login} onChange={(value) => void applyDesktop("open_at_login", value)} />
            <ToggleRow label="关闭主窗口时询问" description="关闭窗口时先确认是否退出。" checked={draft.quit_ask} onChange={(value) => patch("quit_ask", value)} />
            <ToggleRow label="退出时还原 Agent 配置" description="正常退出时把托管的 Agent 配置恢复到启动前。" checked={draft.restore_agents_on_quit} onChange={(value) => patch("restore_agents_on_quit", value)} />
            {desktopCaps.dock_visible?.available === false ? (
              <p className="text-xs text-text-secondary">常驻 Dock：不可用（{desktopCaps.dock_visible.reason}）</p>
            ) : (
              <ToggleRow label="常驻 Dock" description="关闭后只保留菜单栏图标。" checked={draft.dock_visible} onChange={(value) => void applyDesktop("dock_visible", value)} />
            )}
            <ToggleRow label="保持唤醒" description="应用运行期间阻止系统休眠。" checked={draft.keep_awake} onChange={(value) => void applyDesktop("keep_awake", value)} />
            <ToggleRow label="轻量模式" description="降低托盘轮询与动画开销。" checked={draft.lightweight_mode} onChange={(value) => patch("lightweight_mode", value)} />
            <SettingRow label="子进程重启上限" description="时间窗内最多自动重启次数，超过判定崩溃循环。">
              <input type="number" min={1} max={10} value={draft.desktop_restart_limit} onChange={(event) => patch("desktop_restart_limit", Number(event.target.value))} className={`${inputCls} w-24`} />
            </SettingRow>
            <SettingRow label="重启统计时间窗（秒）" description="默认 300 秒。">
              <input type="number" min={30} max={3600} value={draft.desktop_restart_window_seconds} onChange={(event) => patch("desktop_restart_window_seconds", Number(event.target.value))} className={`${inputCls} w-24`} />
            </SettingRow>
            {desktopCaps.wsl_agents?.available === false ? (
              <p className="text-xs text-text-secondary">WSL Agent：不可用（{desktopCaps.wsl_agents.reason}）</p>
            ) : (
              <ToggleRow label="启用 WSL Agent" description="在 Windows 下通过 WSL 运行受管 Agent。" checked={draft.wsl_agents} onChange={(value) => void applyDesktop("wsl_agents", value)} />
            )}
            {desktopCaps.gpu_rendering?.available === false ? (
              <p className="text-xs text-text-secondary">GPU 渲染：不可用（{desktopCaps.gpu_rendering.reason}）</p>
            ) : (
              <ToggleRow label="GPU 渲染" description="关闭后需要重启应用，切换为软件渲染。" checked={draft.gpu_rendering} onChange={(value) => void applyDesktop("gpu_rendering", value)} />
            )}
            <SettingRow label="默认终端" description="从会话打开终端时使用。">
              <select value={draft.session_terminal} onChange={(event) => patch("session_terminal", event.target.value as AppSettings["session_terminal"])} className={inputCls}>
                <option value="system">系统默认</option>
                <option value="terminal">Terminal</option>
                <option value="iterm">iTerm</option>
                <option value="wt">Windows Terminal</option>
                <option value="gnome">GNOME Terminal</option>
                <option value="custom">自定义命令</option>
              </select>
            </SettingRow>
            {draft.session_terminal === "custom" && (
              <SettingRow label="终端命令" description="例如 kitty --single-instance；会话目录会作为最后一个参数。">
                <input value={draft.session_terminal_command} onChange={(event) => patch("session_terminal_command", event.target.value)} className={inputCls} />
              </SettingRow>
            )}
          </SettingsCard>
          <SettingsCard title="快速面板与启动" description="面板附加信息和启动动画。">
            <ToggleRow label="面板附加信息" description="在快速面板显示今日请求和最近 Session。" checked={draft.panel_extra} onChange={(value) => patch("panel_extra", value)} />
            <ToggleRow label="启动动画" description="关闭后直接进入主界面。" checked={draft.startup_animation} onChange={(value) => patch("startup_animation", value)} />
          </SettingsCard>

        </div>
      )}

      {activeTab === "usage" && (
        <div className="space-y-5">
          <div className="space-y-5">
            <SettingsCard title="显示" description="菜单栏、配额卡片和用量页的显示方式。">
              <ToggleRow label="菜单栏/托盘显示额度" description="在托盘标题和 Quick Panel 中显示配额摘要。" checked={draft.tray_show_usage} onChange={(value) => patch("tray_show_usage", value)} />
              <ToggleRow label="菜单栏/托盘显示金额" description="显示估算成本和币种。" checked={draft.tray_show_cost} onChange={(value) => patch("tray_show_cost", value)} />
              <SettingRow label="额度显示" description="配额卡片显示已用或剩余。">
                <select value={draft.allowance_display} onChange={(event) => patch("allowance_display", event.target.value as AppSettings["allowance_display"])} className={inputCls}>
                  <option value="used">已用</option>
                  <option value="left">剩余</option>
                </select>
              </SettingRow>
              <SettingRow label="币种" description="成本展示币种；价格在模型价格页维护。">
                <input value={currency} onChange={(event) => setCurrency(event.target.value.toUpperCase())} maxLength={3} className={`${inputCls} w-24`} />
              </SettingRow>
              <SettingRow label="时区" description="用量统计按该时区分桶；留空跟随系统。">
                <input
                  value={draft.timezone}
                  onChange={(event) => patch("timezone", event.target.value)}
                  placeholder="Asia/Shanghai"
                  className={inputCls}
                />
              </SettingRow>
              <SettingRow label="一天从几点开始" description="日统计和告警的切分时间。">
                <select value={draft.day_start} onChange={(event) => patch("day_start", Number(event.target.value))} className={inputCls}>
                  {Array.from({ length: 7 }, (_, hour) => <option key={hour} value={hour}>{String(hour).padStart(2, "0")}:00</option>)}
                </select>
              </SettingRow>
              <SettingRow label="数字单位" description="K/M/B 或 万/亿。">
                <select value={draft.number_units} onChange={(event) => patch("number_units", event.target.value as AppSettings["number_units"])} className={inputCls}>
                  <option value="compact">K / M / B</option>
                  <option value="chinese">万 / 亿</option>
                </select>
              </SettingRow>
              <SettingRow label="菜单栏刷新间隔" description="托盘读取用量的间隔，单位分钟。">
                <input type="number" min={1} max={1440} value={draft.tray_refresh_minutes} onChange={(event) => patch("tray_refresh_minutes", Number(event.target.value))} className={`${inputCls} w-24`} />
              </SettingRow>
            </SettingsCard>
          </div>
        </div>
      )}

      {activeTab === "network" && (
        <div className="space-y-5">
          <SettingsCard title="代理" description="全局代理用于模型请求；下载和更新可单独设置。">
            <SettingRow label="全局代理" description='留空跟随环境变量；填 direct 表示直连。'>
              <input
                value={draft.proxy}
                onChange={(event) => patch("proxy", event.target.value)}
                placeholder="http://127.0.0.1:7890"
                className={inputCls}
              />
            </SettingRow>
            <div className="flex items-center gap-2 pt-1">
              <button
                type="button"
                onClick={() => void handleProxyTest()}
                disabled={busy}
                className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar disabled:opacity-50"
              >
                测试代理
              </button>
              {proxyResult && (
                <span className={proxyResult.ok ? "text-xs text-emerald-600" : "text-xs text-red-500"}>
                  {proxyResult.ok
                    ? `连通 ${proxyResult.latency_ms}ms`
                    : proxyResult.error ?? "连接失败"}
                </span>
              )}
            </div>
          </SettingsCard>

          <SettingsCard title="共享与网关" description="本地网络安全和访问入口。">
            <LinkRow label="Gateway" value="端口、Token、局域网访问" href="/gateway" />
            <LinkRow label="安全与共享" value="局域网分享、密钥和权限" href="/security" />
          </SettingsCard>
        </div>
      )}

      {activeTab === "models" && (
        <div className="space-y-5">
          <SettingsCard title="快速检查" description="验证 Provider 和模型是否真实可用。">
            <LinkRow label="模型检查" value="刷新模型并进行真实请求测试" href="/providers" />
            <LinkRow label="运行健康" value="查看 API、Gateway 和运行记录" href="/?tab=runs" />
          </SettingsCard>

          <SettingsCard title="模型显示与命名" description="决定模型名如何展示、如何写入 Agent 配置。">
            <ToggleRow label="模型名包含供应商" description="显示为 provider/model。" checked={draft.provider_in_model_names} onChange={(value) => patch("provider_in_model_names", value)} />
            <ToggleRow label="使用裸模型 id" description="界面、/v1/models 与 Agent 配置都去掉供应商前缀。" checked={draft.bare_model_ids} onChange={(value) => patch("bare_model_ids", value)} />
            <ToggleRow label="供应商排在前面" description="模型列表按供应商分组排序。" checked={draft.provider_first} onChange={(value) => patch("provider_first", value)} />
            <SettingRow label="卡片密度" description="供应商卡片显示更多或更少的模型徽标。">
              <select value={draft.model_card_details} onChange={(event) => patch("model_card_details", event.target.value as AppSettings["model_card_details"])} className={inputCls}>
                <option value="full">完整</option>
                <option value="compact">紧凑</option>
              </select>
            </SettingRow>
            <ToggleRow label="输入按未缓存口径" description="用量页输入列与摘要扣除缓存读取。" checked={draft.in_uncached} onChange={(value) => patch("in_uncached", value)} />
            <SettingRow label="图片模型" description="留空使用默认 gpt-image-1；填写 provider/model 或裸 id。">
              <input value={draft.image_model} onChange={(event) => patch("image_model", event.target.value)} placeholder="gpt-image-1" className={inputCls} />
            </SettingRow>
            <SettingRow label="回复风格" description="追加到 Agent 系统提示词，影响回答详略。">
              <select value={draft.reply_style} onChange={(event) => patch("reply_style", event.target.value as AppSettings["reply_style"])} className={inputCls}>
                <option value="concise">简洁</option>
                <option value="balanced">均衡</option>
                <option value="detailed">详细</option>
              </select>
            </SettingRow>
          </SettingsCard>
          <SettingsCard title="路由" description="默认模型、路由策略和路由组。">
            <InfoRow label="默认聊天模型" value={defaults?.chat ? `${defaults.chat.provider}/${defaults.chat.model_id}` : "自动选择"} />
            <LinkRow label="路由设置" value="优先级、失败切换和会话粘性" href="/routing" />
            <LinkRow label="路由组" value="按组分配、权重和嵌套组" href="/routing-groups" />
          </SettingsCard>

          <SettingsCard title="网关可靠性" description="故障转移候选数、候选冷却阈值与冷却时长。">
            <SettingRow label="单请求最多尝试候选数" description="可重试失败时才切换候选。">
              <input type="number" min={1} max={10} value={draft.gateway_max_failover_attempts} onChange={(event) => patch("gateway_max_failover_attempts", Number(event.target.value))} className={`${inputCls} w-24`} />
            </SettingRow>
            <SettingRow label="候选连续失败阈值" description="达到后进入冷却期。">
              <input type="number" min={1} max={20} value={draft.gateway_candidate_failure_threshold} onChange={(event) => patch("gateway_candidate_failure_threshold", Number(event.target.value))} className={`${inputCls} w-24`} />
            </SettingRow>
            <SettingRow label="候选冷却时长（秒）" description="冷却期内跳过该候选，过期自动恢复。">
              <input type="number" min={1} max={3600} value={draft.gateway_candidate_cooldown_seconds} onChange={(event) => patch("gateway_candidate_cooldown_seconds", Number(event.target.value))} className={`${inputCls} w-24`} />
            </SettingRow>
          </SettingsCard>
          <SettingsCard title="禁用模型" description="匹配的模型不会出现在路由候选中。">
            <SettingRow label="禁用规则" description="逗号分隔，支持通配符。">
              <input value={draft.disabled_models} onChange={(event) => patch("disabled_models", event.target.value)} placeholder="例如 *embedding*, gpt-3*" className={inputCls} />
            </SettingRow>
          </SettingsCard>

          <SettingsCard title="高级" description="Provider 目录和模型来源。">
            <LinkRow label="供应商目录" value={`${accounts.length} 个账号 · ${accounts.filter((a) => a.enabled).length} 个启用`} href="/providers" />
            <LinkRow label="路由设置" value="默认模型、路由组和失败切换" href="/routing" />
          </SettingsCard>
        </div>
      )}

      {activeTab === "privacy" && (
        <div className="space-y-5">
          <SecurityCenter
            embedded
            initialTab="privacy"
            visibleTabs={["privacy", "sharing"]}
            title="隐私与共享"
            description="请求离开本机前的脱敏、规则、审计，以及 Gateway 共享控制。"
          />
          <SettingsCard title="更多隐私控制" description="Magpie 隐私页中对应到 OpenTalos 的入口。">
            <LinkRow label="订阅账号发现" value="扫描本机 Claude / ChatGPT / Copilot 等登录态" href="/subscriptions" />
            <LinkRow label="Agent 会话历史" value="查看本地 Agent 会话和来源" href="/conversations" />
            <LinkRow label="Gateway 请求记录" value="请求账本、保留与访问控制" href="/gateway" />
            <LinkRow label="安全与共享" value="Gateway Keys、局域网共享、TLS/mTLS" href="/security" />
          </SettingsCard>
        </div>
      )}

      {activeTab === "observability" && (
        <div className="space-y-5">
          <SettingsCard title="OTLP 导出" description="把脱敏后的请求用量发送到 OTLP/HTTP collector。">
            {otlp && (
              <>
                <ToggleRow
                  label="启用后台导出"
                  description="每 300 秒增量导出一次。"
                  checked={otlp.enabled}
                  onChange={(value) => setOtlp({ ...otlp, enabled: value })}
                />
                <SettingRow label="Endpoint" description="通常是 /v1/logs 地址。">
                  <input
                    value={otlp.endpoint ?? ""}
                    onChange={(event) => setOtlp({ ...otlp, endpoint: event.target.value })}
                    placeholder="https://collector/v1/logs"
                    className={inputCls}
                  />
                </SettingRow>
                <SettingRow label="批量大小" description="每个请求包含的日志条数。">
                  <input
                    type="number"
                    min={1}
                    max={1000}
                    value={otlp.batch_size}
                    onChange={(event) =>
                      setOtlp({ ...otlp, batch_size: Number(event.target.value) })
                    }
                    className={`${inputCls} w-24`}
                  />
                </SettingRow>
                <SettingRow label="请求头" description="JSON，例如 Authorization。">
                  <textarea
                    value={otlp.headers_json ?? ""}
                    onChange={(event) =>
                      setOtlp({ ...otlp, headers_json: event.target.value })
                    }
                    rows={2}
                    className={`${inputCls} font-mono text-xs`}
                  />
                </SettingRow>
                <div className="mt-3 flex gap-2">
                  <button
                    type="button"
                    onClick={() => void handleExportOtlp()}
                    disabled={busy || !otlp.endpoint}
                    className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar disabled:opacity-50"
                  >
                    立即导出
                  </button>
                </div>
                {otlp.last_export_at && (
                  <p className="mt-2 text-xs text-text-secondary">
                    上次导出：{otlp.last_export_at}
                  </p>
                )}
              </>
            )}
          </SettingsCard>
        </div>
      )}

      {activeTab === "backup" && (
        <div className="space-y-5">
          <SettingsCard title="同步与备份" description="WebDAV / S3 / GitHub 真实上传与恢复；凭据单独保存，不进入导出。">
            <SettingRow label="同步提供方" description="关闭时不安排自动备份。">
              <select value={draft.sync_provider} onChange={(event) => patch("sync_provider", event.target.value as AppSettings["sync_provider"])} className={inputCls}>
                <option value="none">未启用</option>
                <option value="webdav">WebDAV</option>
                <option value="s3">S3 兼容</option>
                <option value="github">GitHub</option>
              </select>
            </SettingRow>
            {draft.sync_provider === "webdav" && (
              <>
                <SettingRow label="WebDAV 地址"><input value={draft.sync_webdav_url} onChange={(e) => patch("sync_webdav_url", e.target.value)} placeholder="https://dav.example/backups" className={inputCls} /></SettingRow>
                <SettingRow label="WebDAV 用户"><input value={draft.sync_webdav_user} onChange={(e) => patch("sync_webdav_user", e.target.value)} className={inputCls} /></SettingRow>
              </>
            )}
            {draft.sync_provider === "s3" && (
              <>
                <SettingRow label="S3 Endpoint"><input value={draft.sync_s3_endpoint} onChange={(e) => patch("sync_s3_endpoint", e.target.value)} placeholder="https://s3.example" className={inputCls} /></SettingRow>
                <SettingRow label="Region / Bucket">
                  <div className="flex gap-2">
                    <input value={draft.sync_s3_region} onChange={(e) => patch("sync_s3_region", e.target.value)} className={`${inputCls} w-32`} />
                    <input value={draft.sync_s3_bucket} onChange={(e) => patch("sync_s3_bucket", e.target.value)} className={inputCls} />
                  </div>
                </SettingRow>
                <SettingRow label="对象前缀"><input value={draft.sync_s3_prefix} onChange={(e) => patch("sync_s3_prefix", e.target.value)} className={inputCls} /></SettingRow>
              </>
            )}
            {draft.sync_provider === "github" && (
              <>
                <SettingRow label="仓库" description="owner/repo。"><input value={draft.sync_github_repo} onChange={(e) => patch("sync_github_repo", e.target.value)} placeholder="owner/repo" className={inputCls} /></SettingRow>
                <SettingRow label="目录"><input value={draft.sync_github_path} onChange={(e) => patch("sync_github_path", e.target.value)} className={inputCls} /></SettingRow>
              </>
            )}
            <SettingRow label="自动备份 / 间隔 / 范围">
              <div className="flex flex-wrap items-center gap-2">
                <Switch label="自动备份" checked={draft.auto_backup} onChange={(value) => patch("auto_backup", value)} />
                <input type="number" min={1} max={720} value={draft.backup_interval_hours} onChange={(e) => patch("backup_interval_hours", Number(e.target.value))} className={`${inputCls} w-20`} />
                <input value={draft.backup_scopes} onChange={(e) => patch("backup_scopes", e.target.value)} className={`${inputCls} w-56`} />
              </div>
            </SettingRow>
            <SettingRow label="凭据" description="留空表示不修改；保存后只显示是否已设置。">
              <div className="grid gap-2 md:grid-cols-2">
                {([
                  ["sync_webdav_password", "WebDAV 密码"],
                  ["sync_s3_access_key", "S3 Access Key"],
                  ["sync_s3_secret_key", "S3 Secret Key"],
                  ["sync_github_token", "GitHub Token"],
                  ["sync_passphrase", "加密口令"],
                ] as const).map(([name, label]) => (
                  <input key={name} type="password" value={secrets[name]} placeholder={label} onChange={(e) => setSecrets((current) => ({ ...current, [name]: e.target.value }))} className={inputCls} />
                ))}
              </div>
            </SettingRow>
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button type="button" onClick={() => void handleSaveSecrets()} className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar">保存凭据</button>
              <button type="button" onClick={() => void handleSyncTest()} className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar">测试连接</button>
              <button type="button" onClick={() => void handleSyncUpload()} className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar">立即上传</button>
              <button type="button" onClick={() => void handleSyncDownload()} className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar">下载并恢复</button>
              {syncMessage && <span className="text-xs text-emerald-600">{syncMessage}</span>}
            </div>
            {syncConflict && (
              <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
                <p className="font-medium">远端备份与本地不同，请选择保留哪一方：</p>
                <p className="mt-1">
                  本地：{syncConflict.local?.version ?? "无记录"} · 远端：{syncConflict.remote?.version ?? "未知"}
                </p>
                <div className="mt-2 flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => void handleSyncUpload("local")}
                    className="rounded border border-amber-400 bg-white px-2 py-1 hover:bg-amber-100"
                  >
                    保留本地并覆盖远端
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleSyncDownload()}
                    className="rounded border border-amber-400 bg-white px-2 py-1 hover:bg-amber-100"
                  >
                    保留远端并恢复本地
                  </button>
                  <button
                    type="button"
                    onClick={() => setSyncConflict(null)}
                    className="rounded border border-border px-2 py-1 hover:bg-sidebar"
                  >
                    取消
                  </button>
                </div>
              </div>
            )}
            {!syncConflict && autoConflictRun && (
              <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
                <p className="font-medium">
                  自动备份因远端有更新的备份而跳过（{autoConflictRun.started_at.slice(0, 19)}）。请选择保留哪一方：
                </p>
                <div className="mt-2 flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => void handleSyncUpload("local")}
                    className="rounded border border-amber-400 bg-white px-2 py-1 hover:bg-amber-100"
                  >
                    保留本地并覆盖远端
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleSyncDownload()}
                    className="rounded border border-amber-400 bg-white px-2 py-1 hover:bg-amber-100"
                  >
                    保留远端并恢复本地
                  </button>
                </div>
              </div>
            )}
            <p className="text-xs text-text-secondary">
              上次同步：{sync?.last_sync_at ?? "无"} · 版本 {sync?.last_version ?? "—"} · 方向 {sync?.last_direction ?? "—"}
            </p>
            {syncRuns.length > 0 && (
              <div className="space-y-1 text-xs text-text-secondary">
                {syncRuns.slice(0, 5).map((run) => (
                  <p key={run.id}>{run.started_at.slice(0, 19)} · {run.direction} · {run.status}{run.error ? ` · ${run.error}` : ""}</p>
                ))}
              </div>
            )}
          </SettingsCard>
          <SettingsCard title="设置备份" description="导出或导入 OpenTalos 应用设置。">
            <div className="mt-3 flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => void handleExportSettings()}
                className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar"
              >
                导出设置 JSON
              </button>
              <button
                type="button"
                onClick={() => fileInput.current?.click()}
                disabled={busy}
                className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar disabled:opacity-50"
              >
                导入设置 JSON
              </button>
              <button
                type="button"
                onClick={() => void handleResetSettings()}
                disabled={busy}
                className="rounded-lg border border-red-200 px-3 py-1.5 text-xs text-red-600 hover:bg-red-50 disabled:opacity-50"
              >
                恢复默认
              </button>
              <input
                ref={fileInput}
                type="file"
                accept="application/json"
                hidden
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) void handleImportSettings(file);
                }}
              />
            </div>
          </SettingsCard>
          <SettingsCard title="Agent 与资源备份" description="配置、技能、MCP 和资源的版本化备份。">
            <LinkRow label="资源库" value="技能、MCP、记忆、插件和备份" href="/resources" />
            <LinkRow label="供应商" value="Provider 账号和模型配置" href="/providers" />
            <LinkRow label="Agent" value="外部 Agent 配置事务和恢复" href="/agents" />
          </SettingsCard>
        </div>
      )}

      {activeTab === "about" && (
        <div className="space-y-5">
          <SettingsCard title="应用更新" description="检查、下载并安装新版本。">
            <InfoRow
              label="当前版本"
              value={
                release
                  ? `OpenTalos ${release.version} · ${release.platform}/${release.arch}`
                  : "正在读取客户端版本"
              }
            />
            <div className="mt-3 flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => void handleUpdateCheck()}
                disabled={busy || !release?.configured}
                className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar disabled:opacity-50"
              >
                检查更新
              </button>
              {update?.available && (
                <button
                  type="button"
                  onClick={() => void handleUpdateDownload()}
                  disabled={busy}
                  className="rounded-lg bg-accent px-3 py-1.5 text-xs text-white disabled:opacity-50"
                >
                  下载更新
                </button>
              )}
              {release?.pending && (
                <button
                  type="button"
                  onClick={() => void handleUpdateInstall()}
                  disabled={busy}
                  className="rounded-lg bg-accent px-3 py-1.5 text-xs text-white disabled:opacity-50"
                >
                  重启并安装
                </button>
              )}
            </div>
            {release && !release.configured && (
              <p className="mt-3 text-xs text-text-secondary">
                当前构建未配置签名更新清单。
              </p>
            )}
            {release?.pending && (
              <p className="mt-2 text-xs text-text-secondary">
                已暂存版本 {release.pending.version}。
              </p>
            )}
          </SettingsCard>
          <SettingsCard title="关于 OpenTalos" description="本地优先的 Agent 工作台。">
            <InfoRow label="界面" value="Next.js + Python/FastAPI" />
            <InfoRow label="数据目录" value={release?.data_dir ?? "本机"} />
            <InfoRow label="Gateway" value={GATEWAY_URL.replace(/^https?:\/\//, "")} />
          </SettingsCard>
        </div>
      )}
        </div>
      </div>
    </section>
  );
}

const inputCls =
  "w-full rounded-lg border border-border bg-surface px-3 py-1.5 text-sm text-text outline-none focus:border-text-secondary";

function SettingsCard({
  title,
  children,
}: {
  title?: string;
  description?: string;
  children: React.ReactNode;
}) {
  return (
    <section className="space-y-2">
      {title && <h2 className="px-1 text-sm font-medium">{title}</h2>}
      <div className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface [&>*]:px-4 [&>*]:py-3">
        {children}
      </div>
    </section>
  );
}

function SettingRow({
  label,
  children,
}: {
  label: string;
  description?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="min-w-0">
        <p className="text-sm">{label}</p>
      </div>
      <div className="w-full sm:w-auto sm:min-w-[220px]">{children}</div>
    </div>
  );
}

function ToggleRow({
  label,
  description,
  checked,
  onChange,
}: {
  label: string;
  description?: string;
  checked: boolean;
  onChange: (value: boolean) => void;
}) {
  return (
    <SettingRow label={label} description={description}>
      <div className="flex items-center gap-2 text-sm text-text-secondary">
        <Switch label={label} checked={checked} onChange={onChange} />
        <span>{checked ? "开启" : "关闭"}</span>
      </div>
    </SettingRow>
  );
}

function InfoRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <span className="text-sm text-text-secondary">{label}</span>
      <span className="max-w-[65%] truncate font-mono text-xs">{value}</span>
    </div>
  );
}

function LinkRow({
  label,
  value,
  href,
}: {
  label: string;
  value: string;
  href: string;
}) {
  return (
    <Link
      href={href}
      className="flex items-center justify-between gap-3 text-sm hover:bg-sidebar"
    >
      <span>{label}</span>
      <span className="max-w-[65%] truncate text-xs text-text-secondary">{value} →</span>
    </Link>
  );
}
