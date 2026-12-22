"use client";

import { useCallback, useEffect, useState } from "react";

import { getBudget, listAlerts, saveBudget, toMicros, type AlertEvent } from "@/lib/billing-api";

export function BudgetPanel() {
  const [soft, setSoft] = useState("");
  const [hard, setHard] = useState("");
  const [low, setLow] = useState("");
  const [alerts, setAlerts] = useState<AlertEvent[]>([]);
  const [message, setMessage] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const [budget, alertResult] = await Promise.all([getBudget(), listAlerts()]);
    setSoft(budget.rule.monthly_soft_micros ? String(budget.rule.monthly_soft_micros / 1_000_000) : "");
    setHard(budget.rule.hard_limit_micros ? String(budget.rule.hard_limit_micros / 1_000_000) : "");
    setLow(budget.rule.low_balance_micros ? String(budget.rule.low_balance_micros / 1_000_000) : "");
    setAlerts(alertResult.alerts);
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh().catch((error) => setMessage(error instanceof Error ? error.message : "加载失败"));
  }, [refresh]);

  const save = async () => {
    try {
      await saveBudget({
        monthly_soft_micros: soft ? toMicros(Number(soft)) : null,
        hard_limit_micros: hard ? toMicros(Number(hard)) : null,
        low_balance_micros: low ? toMicros(Number(low)) : null,
        channels: ["inbox"],
      });
      await refresh();
      setMessage("预算已保存");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "保存失败");
    }
  };

  return (
    <div className="space-y-3 text-xs">
      {message && <p className="text-amber-700">{message}</p>}
      <div className="flex flex-wrap gap-2">
        <input value={soft} onChange={(e) => setSoft(e.target.value)} placeholder="月度软阈值" className="w-28 rounded border border-border px-2 py-1" aria-label="月度软阈值" />
        <input value={hard} onChange={(e) => setHard(e.target.value)} placeholder="月度硬上限" className="w-28 rounded border border-border px-2 py-1" aria-label="月度硬上限" />
        <input value={low} onChange={(e) => setLow(e.target.value)} placeholder="低余额阈值" className="w-28 rounded border border-border px-2 py-1" aria-label="低余额阈值" />
        <button type="button" onClick={() => void save()} className="rounded border border-border px-2 py-1">保存预算</button>
      </div>
      {alerts.map((alert) => (
        <p key={alert.id}>{alert.created_at.slice(0, 19)} · {alert.rule_kind} · {alert.channel} · {alert.status}</p>
      ))}
    </div>
  );
}
