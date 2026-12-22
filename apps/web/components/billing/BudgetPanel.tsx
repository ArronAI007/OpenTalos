"use client";

import { useCallback, useEffect, useState } from "react";

import {
  formatMicros,
  fromMicros,
  getBudget,
  getConfig,
  listAlerts,
  saveBudget,
  saveConfig,
  toMicros,
  type AlertEvent,
  type BillingConfig,
} from "@/lib/billing-api";

export function BudgetPanel({
  canManage,
  isPlatformAdmin,
}: {
  canManage: boolean;
  isPlatformAdmin: boolean;
}) {
  const [soft, setSoft] = useState("");
  const [hard, setHard] = useState("");
  const [low, setLow] = useState("");
  const [webhookUrl, setWebhookUrl] = useState("");
  const [channels, setChannels] = useState<string[]>(["inbox"]);
  const [alerts, setAlerts] = useState<AlertEvent[]>([]);
  const [spend, setSpend] = useState(0);
  const [config, setConfig] = useState<BillingConfig | null>(null);
  const [timezone, setTimezone] = useState("");
  const [markupPercent, setMarkupPercent] = useState("");
  const [message, setMessage] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const [budget, alertResult, cfg] = await Promise.all([getBudget(), listAlerts(), getConfig()]);
    setSoft(budget.rule.monthly_soft_micros ? String(fromMicros(budget.rule.monthly_soft_micros)) : "");
    setHard(budget.rule.hard_limit_micros ? String(fromMicros(budget.rule.hard_limit_micros)) : "");
    setLow(budget.rule.low_balance_micros ? String(fromMicros(budget.rule.low_balance_micros)) : "");
    setWebhookUrl(budget.rule.webhook_url ?? "");
    setChannels(budget.rule.channels ?? ["inbox"]);
    setSpend(budget.period_spend_micros);
    setAlerts(alertResult.alerts);
    setConfig(cfg);
    setTimezone(cfg.billing_timezone ?? "");
    setMarkupPercent(String((cfg.default_markup_basis_points ?? 0) / 100));
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh().catch((error) => setMessage(error instanceof Error ? error.message : "加载失败"));
  }, [refresh]);

  const toggleChannel = (channel: string) => {
    setChannels((current) =>
      current.includes(channel) ? current.filter((item) => item !== channel) : [...current, channel]
    );
  };

  const save = async () => {
    try {
      await saveBudget({
        monthly_soft_micros: soft ? toMicros(Number(soft)) : null,
        hard_limit_micros: hard ? toMicros(Number(hard)) : null,
        low_balance_micros: low ? toMicros(Number(low)) : null,
        channels,
        webhook_url: webhookUrl || null,
      });
      await refresh();
      setMessage("预算已保存");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "保存失败");
    }
  };

  const saveBillingConfig = async () => {
    try {
      await saveConfig({
        billing_timezone: timezone,
        default_markup_basis_points: Math.round(Number(markupPercent || 0) * 100),
      });
      await refresh();
      setMessage("计费配置已保存");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "保存失败");
    }
  };

  return (
    <div className="space-y-3 text-xs">
      {message && <p className="text-amber-700">{message}</p>}
      <p>本期消费：{formatMicros(spend)}</p>
      {canManage && (
        <div className="space-y-2 rounded border border-border p-2">
          <div className="flex flex-wrap gap-2">
            <input value={soft} onChange={(e) => setSoft(e.target.value)} placeholder="月度软阈值" className="w-28 rounded border border-border px-2 py-1" aria-label="月度软阈值" />
            <input value={hard} onChange={(e) => setHard(e.target.value)} placeholder="月度硬上限" className="w-28 rounded border border-border px-2 py-1" aria-label="月度硬上限" />
            <input value={low} onChange={(e) => setLow(e.target.value)} placeholder="低余额阈值" className="w-28 rounded border border-border px-2 py-1" aria-label="低余额阈值" />
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {["inbox", "system", "webhook"].map((channel) => (
              <label key={channel} className="flex items-center gap-1">
                <input type="checkbox" checked={channels.includes(channel)} onChange={() => toggleChannel(channel)} />
                {channel}
              </label>
            ))}
            <input value={webhookUrl} onChange={(e) => setWebhookUrl(e.target.value)} placeholder="Webhook URL" className="w-64 rounded border border-border px-2 py-1" aria-label="Webhook URL" />
          </div>
          <button type="button" onClick={() => void save()} className="rounded border border-border px-2 py-1">保存预算</button>
        </div>
      )}
      {isPlatformAdmin && (
        <div className="space-y-2 rounded border border-border p-2">
          <p className="font-medium">计费配置</p>
          <div className="flex flex-wrap gap-2">
            <input value={timezone} onChange={(e) => setTimezone(e.target.value)} placeholder="计费时区（如 Asia/Shanghai）" className="w-52 rounded border border-border px-2 py-1" aria-label="计费时区" />
            <input value={markupPercent} onChange={(e) => setMarkupPercent(e.target.value)} placeholder="默认加价 %" className="w-28 rounded border border-border px-2 py-1" aria-label="默认加价比例" />
            <button type="button" onClick={() => void saveBillingConfig()} className="rounded border border-border px-2 py-1">保存配置</button>
          </div>
          {config && (
            <p className="text-text-secondary">
              当前：时区 {config.billing_timezone || "系统"} · 默认加价 {(config.default_markup_basis_points ?? 0) / 100}% · 估算安全系数 {config.estimate_safety_basis_points}
            </p>
          )}
        </div>
      )}
      {alerts.map((alert) => (
        <p key={alert.id}>
          {alert.created_at.slice(0, 19)} · {alert.rule_kind} · {alert.channel} · {alert.status}
        </p>
      ))}
    </div>
  );
}
