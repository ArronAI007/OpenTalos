"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import {
  ManagementPageHeader,
  MetricCard,
} from "@/components/ui/ManagementPage";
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
import {
  fetchConfig,
  listCustomAgents,
  type AppConfig,
} from "@/lib/api";
import {
  fetchGatewayHealth,
  GATEWAY_URL,
} from "@/lib/gateway-api";
import {
  exportUsageOtlp,
  getAlertSettings,
  getOtlpSettings,
  listDefaultModels,
  listModelPrices,
  listProviderAccounts,
  setPriceCurrency,
  updateAlertSettings,
  updateOtlpSettings,
  type AlertSettings,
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

const EMPTY_SETTINGS: AppSettings = {
  theme: "system",
  accent: "",
  text_size: "normal",
  reduce_motion: false,
  colorblind: false,
  provider_in_model_names: true,
  day_start: 0,
  number_units: "compact",
  allowance_display: "used",
  tray_show_usage: true,
  tray_show_cost: true,
  quota_refresh_mode: "manual",
  quota_refresh_minutes: 30,
  contrast: "system",
  wallpaper: "",
  ui_font: "",
  code_font: "",
  language: "zh",
  loading_bird: true,
  tray_click: "panel",
  quick_panel_shortcut: "",
  panel_artifacts: true,
  bar_icon: true,
  open_at_login: false,
  gateway_paused: false,
  quit_ask: true,
  restore_agents_on_quit: true,
  dock: false,
  lightweight: false,
  keep_awake: false,
  wsl_agents: false,
  session_terminal: "",
  gpu_rendering: true,
  model_ids_as_names: false,
  provider_before_model: false,
  tray_windows: "",
  tray_refresh_minutes: 30,
  tray_logos: true,
  tray_bird: true,
  tray_claude_logo: true,
  tray_pace: true,
  tray_number: false,
  total_currency: "USD",
  card_details: "",
  in_uncached: false,
  timezone: "",
  github_token: "",
  named_proxies: "[]",
  bare_model_ids: false,
  image_model: "",
  search_model: "",
  disabled_models: "",
  reply_style: "normal",
  sync_provider: "",
  proxy: "",
  plugin_proxy: "",
  update_proxy: "",
  update_source: "auto",
  auto_check_updates: true,
  auto_backup: true,
};

export default function SettingsPage() {
  const [activeTab, setActiveTab] = useState<TabId>("general");
  const [draft, setDraft] = useState<AppSettings>(EMPTY_SETTINGS);
  const [currency, setCurrency] = useState("USD");
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [accounts, setAccounts] = useState<ProviderAccount[]>([]);
  const [agentCount, setAgentCount] = useState(0);
  const [defaults, setDefaults] = useState<DefaultModels | null>(null);
  const [alertSettings, setAlertSettings] = useState<AlertSettings | null>(null);
  const [gatewayHealthy, setGatewayHealthy] = useState<boolean | null>(null);
  const [release, setRelease] = useState<ReleaseInfo | null>(null);
  const [update, setUpdate] = useState<UpdateCheckResult | null>(null);
  const [otlp, setOtlp] = useState<OtlpSettings | null>(null);
  const [proxyResult, setProxyResult] = useState<ProxyTestResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    Promise.allSettled([
      getAppSettings(),
      fetchConfig(),
      listProviderAccounts(),
      listCustomAgents(),
      fetchGatewayHealth(),
      fetchReleaseInfo(),
      listModelPrices(),
      listDefaultModels(),
      getAlertSettings(),
      getOtlpSettings(),
    ]).then((results) => {
      const [
        settingsResult,
        configResult,
        accountResult,
        agentResult,
        gatewayResult,
        releaseResult,
        priceResult,
        defaultResult,
        alertResult,
        otlpResult,
      ] = results;
      if (settingsResult.status === "fulfilled") setDraft(settingsResult.value);
      if (configResult.status === "fulfilled") setConfig(configResult.value);
      if (accountResult.status === "fulfilled") setAccounts(accountResult.value);
      if (agentResult.status === "fulfilled") setAgentCount(agentResult.value.length);
      setGatewayHealthy(gatewayResult.status === "fulfilled");
      if (releaseResult.status === "fulfilled") setRelease(releaseResult.value);
      if (priceResult.status === "fulfilled") setCurrency(priceResult.value.currency);
      if (defaultResult.status === "fulfilled") setDefaults(defaultResult.value);
      if (alertResult.status === "fulfilled") setAlertSettings(alertResult.value);
      if (otlpResult.status === "fulfilled") setOtlp(otlpResult.value);
    });
  }, []);

  useEffect(() => {
    applyAppearance(draft);
  }, [draft]);

  const patch = <K extends keyof AppSettings>(key: K, value: AppSettings[K]) => {
    setDraft((current) => ({ ...current, [key]: value }));
  };

  async function handleSave() {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const saved = await updateAppSettings(draft);
      const savedCurrency = await setPriceCurrency(currency);
      setDraft(saved);
      setCurrency(savedCurrency);
      setMessage("设置已保存");
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存设置失败");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveUsage() {
    if (!alertSettings) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const saved = await updateAppSettings(draft);
      const savedCurrency = await setPriceCurrency(currency);
      const alerts = await updateAlertSettings({
        enabled: Boolean(alertSettings.enabled),
        daily_cost: alertSettings.daily_cost ?? undefined,
        daily_tokens: alertSettings.daily_tokens ?? undefined,
        quota_percent: alertSettings.quota_percent ?? undefined,
        webhook_url: alertSettings.webhook_url ?? undefined,
        channels_json: alertSettings.channels_json || "{}",
        reset_reminder: Boolean(alertSettings.reset_reminder),
        task_done_reminder: Boolean(alertSettings.task_done_reminder),
        balance_threshold: alertSettings.balance_threshold ?? undefined,
        reset_hours: alertSettings.reset_hours,
        task_done_delay_minutes: alertSettings.task_done_delay_minutes,
      });
      setDraft(saved);
      setCurrency(savedCurrency);
      setAlertSettings(alerts);
      setMessage("额度设置已保存");
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存额度设置失败");
    } finally {
      setBusy(false);
    }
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

  async function handleSaveOtlp() {
    if (!otlp) return;
    setBusy(true);
    setError(null);
    try {
      setOtlp(
        await updateOtlpSettings({
          enabled: otlp.enabled,
          endpoint: otlp.endpoint ?? "",
          headers_json: otlp.headers_json ?? "",
          batch_size: otlp.batch_size,
        })
      );
      setMessage("OTLP 设置已保存");
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存 OTLP 设置失败");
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

  const channelValues = (() => {
    try {
      const parsed = JSON.parse(alertSettings?.channels_json || "{}") as Record<string, string>;
      return parsed && typeof parsed === "object" ? parsed : {};
    } catch {
      return {};
    }
  })();
  const patchChannel = (key: string, value: string) => {
    setAlertSettings((current) =>
      current
        ? {
            ...current,
            channels_json: JSON.stringify({ ...channelValues, [key]: value }),
          }
        : current
    );
  };

  return (
    <section className="p-6">
      <ManagementPageHeader
        title="设置"
        description="外观、用量、网络、模型、隐私、可观测性、备份和更新。"
        actions={
          <button
            type="button"
            onClick={() => void handleSave()}
            disabled={busy}
            className="rounded-lg bg-accent px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
          >
            保存设置
          </button>
        }
      />

      <div className="mb-6 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          label="API"
          value={config ? "运行中" : "检测中"}
          detail={config?.model_name ?? "模型配置待检测"}
        />
        <MetricCard
          label="Gateway"
          value={gatewayHealthy ? "运行中" : gatewayHealthy === false ? "离线" : "检测中"}
          detail={GATEWAY_URL.replace(/^https?:\/\//, "")}
        />
        <MetricCard
          label="Provider 账号"
          value={accounts.length}
          detail={`${accounts.filter((account) => account.enabled).length} 个已启用`}
        />
        <MetricCard label="自建 Agent" value={agentCount} detail="OpenTalos ReAct Agent" />
      </div>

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
        <div className="grid gap-5 lg:grid-cols-2">
          <SettingsCard title="外观" description="主题、强调色、字号和动效。">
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
            <ToggleRow
              label="色盲友好模式"
              description="为图表和状态色保留更高对比度。"
              checked={draft.colorblind}
              onChange={(value) => patch("colorblind", value)}
            />
          </SettingsCard>

          <SettingsCard title="模型名称" description="控制模型在界面中的显示方式。">
            <ToggleRow
              label="在模型名称中显示 Provider"
              description="关闭后只显示模型 ID，界面更简洁。"
              checked={draft.provider_in_model_names}
              onChange={(value) => patch("provider_in_model_names", value)}
            />
            <LinkRow
              label="默认模型"
              value={
                defaults?.chat
                  ? `${defaults.chat.provider}/${defaults.chat.model_id}`
                  : "自动选择"
              }
              href="/providers"
            />
            <LinkRow
              label="路由"
              value="主模型、失败切换和路由组"
              href="/routing"
            />
          </SettingsCard>

          <SettingsCard title="运行环境" description="桌面 API 和本地 Gateway 状态。">
            <InfoRow label="模型" value={config?.model_name ?? "未配置"} />
            <InfoRow
              label="技能目录"
              value={
                config?.skills_reachable === null
                  ? "检测中"
                  : config?.skills_reachable
                    ? "可用"
                    : "不可用"
              }
            />
            <InfoRow label="桌面外壳" value="pywebview + pystray" />
            <InfoRow label="网关地址" value={GATEWAY_URL.replace(/^https?:\/\//, "")} />
          </SettingsCard>

          <SettingsCard title="桌面与高级" description="对齐 Magpie 的常规设置；桌面专属项会保存为偏好。">
            <SettingRow label="对比度"><select value={draft.contrast} onChange={(event) => patch("contrast", event.target.value as AppSettings["contrast"])} className={inputCls}><option value="system">跟随系统</option><option value="more">增强</option><option value="normal">标准</option></select></SettingRow>
            <SettingRow label="背景图片 URL"><input value={draft.wallpaper} onChange={(event) => patch("wallpaper", event.target.value)} placeholder="https://..." className={inputCls} /></SettingRow>
            <SettingRow label="界面字体"><input value={draft.ui_font} onChange={(event) => patch("ui_font", event.target.value)} placeholder="系统默认" className={inputCls} /></SettingRow>
            <SettingRow label="代码字体"><input value={draft.code_font} onChange={(event) => patch("code_font", event.target.value)} placeholder="系统等宽" className={inputCls} /></SettingRow>
            <SettingRow label="界面语言"><select value={draft.language} onChange={(event) => patch("language", event.target.value as AppSettings["language"])} className={inputCls}><option value="zh">中文</option><option value="en">English</option></select></SettingRow>
            <ToggleRow label="显示 Loading 动画" checked={draft.loading_bird} onChange={(value) => patch("loading_bird", value)} />
            <SettingRow label="点击托盘图标"><select value={draft.tray_click} onChange={(event) => patch("tray_click", event.target.value as AppSettings["tray_click"])} className={inputCls}><option value="panel">打开 Quick Panel</option><option value="window">打开主窗口</option></select></SettingRow>
            <SettingRow label="Quick Panel 快捷键"><input value={draft.quick_panel_shortcut} onChange={(event) => patch("quick_panel_shortcut", event.target.value)} placeholder="例如 Cmd+Shift+M" className={inputCls} /></SettingRow>
            <ToggleRow label="Panel 显示 Artifacts" checked={draft.panel_artifacts} onChange={(value) => patch("panel_artifacts", value)} />
            <ToggleRow label="显示菜单栏图标" checked={draft.bar_icon} onChange={(value) => patch("bar_icon", value)} />
            <ToggleRow label="开机启动" checked={draft.open_at_login} onChange={(value) => patch("open_at_login", value)} />
            <ToggleRow label="暂停 Gateway" description="暂停后 Agent 使用自己的配置。" checked={draft.gateway_paused} onChange={(value) => patch("gateway_paused", value)} />
            <ToggleRow label="退出前询问" checked={draft.quit_ask} onChange={(value) => patch("quit_ask", value)} />
            <ToggleRow label="退出时恢复 Agent 配置" checked={draft.restore_agents_on_quit} onChange={(value) => patch("restore_agents_on_quit", value)} />
            <ToggleRow label="显示在 Dock" checked={draft.dock} onChange={(value) => patch("dock", value)} />
            <ToggleRow label="轻量模式" checked={draft.lightweight} onChange={(value) => patch("lightweight", value)} />
            <ToggleRow label="运行时保持唤醒" checked={draft.keep_awake} onChange={(value) => patch("keep_awake", value)} />
            <ToggleRow label="检测 WSL 中的 Agent" checked={draft.wsl_agents} onChange={(value) => patch("wsl_agents", value)} />
            <SettingRow label="Session 终端"><input value={draft.session_terminal} onChange={(event) => patch("session_terminal", event.target.value)} placeholder="系统默认终端" className={inputCls} /></SettingRow>
            <ToggleRow label="GPU 渲染" checked={draft.gpu_rendering} onChange={(value) => patch("gpu_rendering", value)} />
            <ToggleRow label="模型 ID 作为名称" checked={draft.model_ids_as_names} onChange={(value) => patch("model_ids_as_names", value)} />
            <ToggleRow label="名称前显示 Provider" checked={draft.provider_before_model} onChange={(value) => patch("provider_before_model", value)} />
          </SettingsCard>
        </div>
      )}

      {activeTab === "usage" && (
        <div className="space-y-5">
          <div className="grid gap-5 lg:grid-cols-2">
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
            </SettingsCard>

            <SettingsCard title="刷新" description="自动读取 Provider 配额和余额。">
              <SettingRow label="刷新方式" description="自动会在后台按间隔读取；仅手动只响应按钮。">
                <select value={draft.quota_refresh_mode} onChange={(event) => patch("quota_refresh_mode", event.target.value as AppSettings["quota_refresh_mode"])} className={inputCls}>
                  <option value="auto">自动</option>
                  <option value="manual">仅手动</option>
                </select>
              </SettingRow>
              <SettingRow label="刷新间隔" description="自动模式下的读取间隔，单位分钟。">
                <input type="number" min={1} max={1440} value={draft.quota_refresh_minutes} onChange={(event) => patch("quota_refresh_minutes", Number(event.target.value))} className={`${inputCls} w-24`} />
              </SettingRow>
              <p className="text-xs text-text-secondary">自动刷新在 API 进程内运行；仅手动时可在供应商账号卡片点“刷新余额”。</p>
            </SettingsCard>

            <SettingsCard title="菜单栏与高级" description="对齐 Magpie 的额度显示和高级选项。">
              <SettingRow label="菜单栏窗口"><input value={draft.tray_windows} onChange={(event) => patch("tray_windows", event.target.value)} placeholder="例如 5小时, 本周" className={inputCls} /></SettingRow>
              <SettingRow label="菜单栏刷新间隔"><input type="number" min={1} max={1440} value={draft.tray_refresh_minutes} onChange={(event) => patch("tray_refresh_minutes", Number(event.target.value))} className={inputCls} /></SettingRow>
              <ToggleRow label="菜单栏显示 Logo" checked={draft.tray_logos} onChange={(value) => patch("tray_logos", value)} />
              <ToggleRow label="菜单栏显示 Magpie 图标" checked={draft.tray_bird} onChange={(value) => patch("tray_bird", value)} />
              <ToggleRow label="菜单栏显示 Claude Logo" checked={draft.tray_claude_logo} onChange={(value) => patch("tray_claude_logo", value)} />
              <ToggleRow label="菜单栏显示 Pace" checked={draft.tray_pace} onChange={(value) => patch("tray_pace", value)} />
              <ToggleRow label="菜单栏显示金额" checked={draft.tray_show_cost} onChange={(value) => patch("tray_show_cost", value)} />
              <ToggleRow label="菜单栏显示数字" checked={draft.tray_number} onChange={(value) => patch("tray_number", value)} />
              <SettingRow label="汇总币种"><input value={draft.total_currency} onChange={(event) => patch("total_currency", event.target.value.toUpperCase())} maxLength={3} className={inputCls} /></SettingRow>
              <SettingRow label="额度卡详情"><input value={draft.card_details} onChange={(event) => patch("card_details", event.target.value)} placeholder="pace, cost, reset" className={inputCls} /></SettingRow>
              <ToggleRow label="In 不计缓存" checked={draft.in_uncached} onChange={(value) => patch("in_uncached", value)} />
              <SettingRow label="时区"><input value={draft.timezone} onChange={(event) => patch("timezone", event.target.value)} placeholder="Asia/Shanghai" className={inputCls} /></SettingRow>
            </SettingsCard>
          </div>

          {alertSettings && (
            <SettingsCard title="提醒" description="额度、余额、重置、任务完成和通知通道。">
              <div className="grid gap-3 md:grid-cols-4">
                <ToggleRow label="启用提醒" checked={Boolean(alertSettings.enabled)} onChange={(value) => setAlertSettings({ ...alertSettings, enabled: value })} />
                <SettingRow label="每日成本"><input type="number" min={0} value={alertSettings.daily_cost ?? ""} onChange={(event) => setAlertSettings({ ...alertSettings, daily_cost: event.target.value ? Number(event.target.value) : null })} className={inputCls} /></SettingRow>
                <SettingRow label="每日 Token"><input type="number" min={0} value={alertSettings.daily_tokens ?? ""} onChange={(event) => setAlertSettings({ ...alertSettings, daily_tokens: event.target.value ? Number(event.target.value) : null })} className={inputCls} /></SettingRow>
                <SettingRow label="额度剩余 %"><input type="number" min={0} max={100} value={alertSettings.quota_percent ?? ""} onChange={(event) => setAlertSettings({ ...alertSettings, quota_percent: event.target.value ? Number(event.target.value) : null })} className={inputCls} /></SettingRow>
                <SettingRow label="低余额阈值"><input type="number" min={0} value={alertSettings.balance_threshold ?? ""} onChange={(event) => setAlertSettings({ ...alertSettings, balance_threshold: event.target.value ? Number(event.target.value) : null })} className={inputCls} /></SettingRow>
                <SettingRow label="重置提醒">
                  <label className="flex items-center gap-2 text-xs text-text-secondary"><input type="checkbox" checked={Boolean(alertSettings.reset_reminder)} onChange={(event) => setAlertSettings({ ...alertSettings, reset_reminder: event.target.checked })} />提前</label>
                  <select value={alertSettings.reset_hours} onChange={(event) => setAlertSettings({ ...alertSettings, reset_hours: Number(event.target.value) })} className={inputCls}><option value={12}>12 小时</option><option value={24}>24 小时</option><option value={48}>48 小时</option></select>
                </SettingRow>
                <SettingRow label="任务完成提醒">
                  <label className="flex items-center gap-2 text-xs text-text-secondary"><input type="checkbox" checked={Boolean(alertSettings.task_done_reminder)} onChange={(event) => setAlertSettings({ ...alertSettings, task_done_reminder: event.target.checked })} />延迟</label>
                  <select value={alertSettings.task_done_delay_minutes} onChange={(event) => setAlertSettings({ ...alertSettings, task_done_delay_minutes: Number(event.target.value) })} className={inputCls}><option value={0}>立即</option><option value={1}>1 分钟</option><option value={3}>3 分钟</option><option value={10}>10 分钟</option></select>
                </SettingRow>
                <SettingRow label="Webhook URL"><input value={alertSettings.webhook_url ?? ""} onChange={(event) => setAlertSettings({ ...alertSettings, webhook_url: event.target.value })} className={inputCls} /></SettingRow>
              </div>
              <div className="grid gap-2 md:grid-cols-2">
                <input value={channelValues.bark_url ?? ""} onChange={(event) => patchChannel("bark_url", event.target.value)} placeholder="Bark URL" className={inputCls} />
                <input value={channelValues.telegram_bot_token ?? ""} onChange={(event) => patchChannel("telegram_bot_token", event.target.value)} placeholder="Telegram Bot Token" className={inputCls} />
                <input value={channelValues.telegram_chat_id ?? ""} onChange={(event) => patchChannel("telegram_chat_id", event.target.value)} placeholder="Telegram Chat ID" className={inputCls} />
                <input value={channelValues.discord_webhook ?? ""} onChange={(event) => patchChannel("discord_webhook", event.target.value)} placeholder="Discord Webhook" className={inputCls} />
                <input value={channelValues.pushover_token ?? ""} onChange={(event) => patchChannel("pushover_token", event.target.value)} placeholder="Pushover Token" className={inputCls} />
                <input value={channelValues.pushover_user ?? ""} onChange={(event) => patchChannel("pushover_user", event.target.value)} placeholder="Pushover User" className={inputCls} />
                <input value={channelValues.dingtalk_webhook ?? ""} onChange={(event) => patchChannel("dingtalk_webhook", event.target.value)} placeholder="DingTalk Webhook" className={inputCls} />
                <input value={channelValues.serverchan_key ?? ""} onChange={(event) => patchChannel("serverchan_key", event.target.value)} placeholder="ServerChan Key" className={inputCls} />
              </div>
              <button type="button" onClick={() => void handleSaveUsage()} disabled={busy} className="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white disabled:opacity-50">保存额度设置</button>
            </SettingsCard>
          )}
        </div>
      )}

      {activeTab === "network" && (
        <div className="grid gap-5 lg:grid-cols-2">
          <SettingsCard title="代理" description="全局代理用于模型请求；下载和更新可单独设置。">
            <SettingRow label="全局代理" description='留空跟随环境变量；填 direct 表示直连。'>
              <input
                value={draft.proxy}
                onChange={(event) => patch("proxy", event.target.value)}
                placeholder="http://127.0.0.1:7890"
                className={inputCls}
              />
            </SettingRow>
            <SettingRow label="插件下载代理" description="留空跟随全局代理。">
              <input
                value={draft.plugin_proxy}
                onChange={(event) => patch("plugin_proxy", event.target.value)}
                placeholder="direct 或代理 URL"
                className={inputCls}
              />
            </SettingRow>
            <SettingRow label="应用更新代理" description="留空跟随全局代理。">
              <input
                value={draft.update_proxy}
                onChange={(event) => patch("update_proxy", event.target.value)}
                placeholder="direct 或代理 URL"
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

          <SettingsCard title="更新与共享" description="更新来源和本地网络安全。">
            <SettingRow label="更新来源" description="自动会先试官网，再回退 GitHub。">
              <select
                value={draft.update_source}
                onChange={(event) =>
                  patch("update_source", event.target.value as AppSettings["update_source"])
                }
                className={inputCls}
              >
                <option value="auto">自动</option>
                <option value="site">官网</option>
                <option value="github">GitHub</option>
              </select>
            </SettingRow>
            <ToggleRow
              label="启动时检查更新"
              description="打开应用后检查一次新版本。"
              checked={draft.auto_check_updates}
              onChange={(value) => patch("auto_check_updates", value)}
            />
            <LinkRow label="Gateway" value="端口、Token、局域网访问" href="/gateway" />
            <LinkRow label="安全与共享" value="局域网分享、密钥和权限" href="/security" />
          </SettingsCard>
          <SettingsCard title="高级网络" description="对齐 Magpie 的 Network 高级项。">
            <SettingRow label="GitHub Token"><input value={draft.github_token} onChange={(event) => patch("github_token", event.target.value)} type="password" placeholder="提高 GitHub API 限额" className={inputCls} /></SettingRow>
            <SettingRow label="命名代理 JSON"><textarea value={draft.named_proxies} onChange={(event) => patch("named_proxies", event.target.value)} rows={3} placeholder='[{"name":"work","url":"http://..."}]' className={inputCls} /></SettingRow>
            <ToggleRow label="模型 ID 不带 Provider" checked={draft.bare_model_ids} onChange={(value) => patch("bare_model_ids", value)} />
            <LinkRow label="Gateway 端口/局域网" value="端口、Token、CORS、mTLS" href="/gateway" />
            <LinkRow label="安全与共享" value="LAN、Passkey、访问控制" href="/security" />
          </SettingsCard>
        </div>
      )}

      {activeTab === "models" && (
        <div className="grid gap-5 lg:grid-cols-2">
          <SettingsCard title="模型来源" description="Provider、默认模型和发现。">
            <LinkRow
              label="供应商"
              value={`${accounts.length} 个账号 · ${accounts.filter((a) => a.enabled).length} 个启用`}
              href="/providers"
            />
            <LinkRow
              label="默认模型"
              value={
                defaults?.chat
                  ? `${defaults.chat.provider}/${defaults.chat.model_id}`
                  : "自动选择"
              }
              href="/providers"
            />
            <LinkRow label="路由" value="路由策略和失败切换" href="/routing" />
            <LinkRow label="路由组" value="按组分配和权重" href="/routing-groups" />
          </SettingsCard>

          <SettingsCard title="Agent 与资源" description="本机 Agent 和跨 Agent 资源。">
            <LinkRow label="Agent" value="自建 Agent 和外部 Agent 平台" href="/agents" />
            <LinkRow label="资源库" value="技能、MCP、记忆、插件和备份" href="/resources" />
            <LinkRow label="运行记录" value="执行 trace 和耗时诊断" href="/runs" />
            <LinkRow label="Agent 评估" value="评测用例和通过率" href="/eval" />
          </SettingsCard>
          <SettingsCard title="模型高级" description="对齐 Magpie 的图片、搜索、回复和禁用模型设置。">
            <SettingRow label="图片模型"><input value={draft.image_model} onChange={(event) => patch("image_model", event.target.value)} placeholder="provider/model" className={inputCls} /></SettingRow>
            <SettingRow label="Web 搜索模型"><input value={draft.search_model} onChange={(event) => patch("search_model", event.target.value)} placeholder="provider/model" className={inputCls} /></SettingRow>
            <SettingRow label="禁用模型"><input value={draft.disabled_models} onChange={(event) => patch("disabled_models", event.target.value)} placeholder="逗号分隔，例如 *embedding*, gpt-3*" className={inputCls} /></SettingRow>
            <SettingRow label="回复风格"><select value={draft.reply_style} onChange={(event) => patch("reply_style", event.target.value)} className={inputCls}><option value="normal">标准</option><option value="concise">简洁</option><option value="detailed">详细</option></select></SettingRow>
            <LinkRow label="模型快速检查" value="在供应商页刷新模型并测试" href="/providers" />
            <LinkRow label="路由与回复" value="路由组、意图、模型选择" href="/routing" />
          </SettingsCard>
        </div>
      )}

      {activeTab === "privacy" && (
        <div className="grid gap-5 lg:grid-cols-2">
          <SettingsCard title="隐私与脱敏" description="请求发送前的敏感信息处理。">
            <LinkRow label="隐私与脱敏" value="密钥、个人信息和自定义遮罩" href="/privacy" />
            <LinkRow label="安全与共享" value="本地分享、访问控制和密钥" href="/security" />
            <InfoRow label="本地优先" value="数据默认保存在本机" />
          </SettingsCard>
          <SettingsCard title="可观测性与审计" description="运行 trace 和请求账本。">
            <LinkRow label="运行记录" value="查看 Agent 执行步骤和工具调用" href="/runs" />
            <LinkRow label="用量账本" value="Provider、客户端、成本与上下文占用" href="/usage" />
          </SettingsCard>
        </div>
      )}

      {activeTab === "observability" && (
        <div className="grid gap-5 lg:grid-cols-2">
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
                    onClick={() => void handleSaveOtlp()}
                    disabled={busy}
                    className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar disabled:opacity-50"
                  >
                    保存 OTLP
                  </button>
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
          <SettingsCard title="账本" description="OTLP 只发送元数据，不发送提示词或响应。">
            <LinkRow label="用量页" value="请求、Token、成本和客户端" href="/usage" />
            <LinkRow label="运行记录" value="Agent 执行 trace" href="/runs" />
          </SettingsCard>
        </div>
      )}

      {activeTab === "backup" && (
        <div className="grid gap-5 lg:grid-cols-2">
          <SettingsCard title="设置备份" description="导出或导入 OpenTalos 应用设置。">
            <ToggleRow
              label="自动备份"
              description="在资源库备份中保留最近的配置。"
              checked={draft.auto_backup}
              onChange={(value) => patch("auto_backup", value)}
            />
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
            <p className="mt-3 text-xs text-text-secondary">
              设置备份不包含 API Key、Provider 凭证或 Agent 配置；这些在资源库和供应商页面各自备份。
            </p>
          </SettingsCard>
          <SettingsCard title="Agent 与资源备份" description="配置、技能、MCP 和资源的版本化备份。">
            <LinkRow label="资源库" value="技能、MCP、记忆、插件和备份" href="/resources" />
            <LinkRow label="供应商" value="Provider 账号和模型配置" href="/providers" />
            <LinkRow label="Agent" value="外部 Agent 配置事务和恢复" href="/agents" />
          </SettingsCard>
          <SettingsCard title="同步服务" description="对齐 Magpie 的 WebDAV / S3 / 加密 GitHub 同步。">
            <SettingRow label="同步方式"><select value={draft.sync_provider} onChange={(event) => patch("sync_provider", event.target.value)} className={inputCls}><option value="">未启用</option><option value="webdav">WebDAV</option><option value="s3">S3 兼容</option><option value="github">加密 GitHub</option></select></SettingRow>
            <LinkRow label="备份归档" value="导出/导入 Agent 与资源备份" href="/resources" />
            <LinkRow label="设置备份" value="当前页导出/导入设置 JSON" href="/settings" />
            <p className="text-xs text-text-secondary">同步服务当前保存偏好；远端连接配置将在后续版本接入。</p>
          </SettingsCard>
        </div>
      )}

      {activeTab === "about" && (
        <div className="grid gap-5 lg:grid-cols-2">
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
            <p className="mt-3 text-xs text-text-secondary">
              DeepResearch、AgentRL、Agent 评估保持为独立工作台。
            </p>
          </SettingsCard>
        </div>
      )}
        </div>
      </div>
    </section>
  );
}

function applyAppearance(settings: AppSettings) {
  const root = document.documentElement;
  const dark =
    settings.theme === "dark" ||
    (settings.theme === "system" &&
      window.matchMedia("(prefers-color-scheme: dark)").matches);
  root.classList.toggle("dark", dark);
  root.classList.toggle("reduce-motion", settings.reduce_motion);
  root.classList.toggle("colorblind", settings.colorblind);
  root.dataset.textSize = settings.text_size;
  root.dataset.contrast = settings.contrast;
  root.classList.toggle("contrast-more", settings.contrast === "more");
  if (settings.ui_font) {
    root.style.setProperty("--ui-font", settings.ui_font);
  } else {
    root.style.removeProperty("--ui-font");
  }
  if (settings.code_font) {
    root.style.setProperty("--code-font", settings.code_font);
  } else {
    root.style.removeProperty("--code-font");
  }
  document.body.style.backgroundImage = settings.wallpaper
    ? `url("${settings.wallpaper.replaceAll('"', '')}")`
    : "";
  document.body.style.backgroundSize = settings.wallpaper ? "cover" : "";
  document.body.style.backgroundAttachment = settings.wallpaper ? "fixed" : "";
  if (settings.accent) {
    root.style.setProperty("--color-accent", settings.accent);
  } else {
    root.style.removeProperty("--color-accent");
  }
  try {
    localStorage.setItem("opentalos.theme", dark ? "dark" : "light");
  } catch {
    // localStorage may be unavailable in private windows.
  }
}

const inputCls =
  "w-full rounded-lg border border-border bg-transparent px-3 py-1.5 text-sm outline-none focus:border-text-secondary";

function SettingsCard({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: React.ReactNode;
}) {
  return (
    <section className="rounded-lg border border-border bg-surface p-4">
      <h2 className="text-sm font-medium">{title}</h2>
      {description && <p className="mt-1 text-xs text-text-secondary">{description}</p>}
      <div className="mt-4 space-y-4">{children}</div>
    </section>
  );
}

function SettingRow({
  label,
  description,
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
        {description && <p className="mt-0.5 text-xs text-text-secondary">{description}</p>}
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
      <label className="flex items-center gap-2 text-sm text-text-secondary">
        <input
          type="checkbox"
          checked={checked}
          onChange={(event) => onChange(event.target.checked)}
        />
        {checked ? "开启" : "关闭"}
      </label>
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
      className="flex items-center justify-between gap-3 rounded-lg border border-border px-3 py-2 text-sm hover:bg-sidebar"
    >
      <span>{label}</span>
      <span className="max-w-[65%] truncate text-xs text-text-secondary">{value} →</span>
    </Link>
  );
}
