"use client";

import { useCallback, useEffect, useState } from "react";

import {
  formatMicros,
  grantAllowance,
  listAllowances,
  listPrices,
  resolvePrice,
  revokeAllowance,
  saveAllowanceRules,
  savePrice,
  toMicros,
  type Allowance,
  type SalePrice,
} from "@/lib/billing-api";

export function PricingPanel({ canManage }: { canManage: boolean }) {
  const [prices, setPrices] = useState<SalePrice[]>([]);
  const [allowances, setAllowances] = useState<Allowance[]>([]);
  const [rules, setRules] = useState<Array<Record<string, unknown>>>([]);
  const [model, setModel] = useState("openai/gpt-4o");
  const [input, setInput] = useState("1");
  const [output, setOutput] = useState("2");
  const [ruleAmount, setRuleAmount] = useState("10");
  const [resolved, setResolved] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const [priceResult, allowanceResult] = await Promise.all([listPrices(), listAllowances()]);
    setPrices(priceResult.prices);
    setAllowances(allowanceResult.allowances);
    setRules(allowanceResult.rules);
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh().catch((error) => setMessage(error instanceof Error ? error.message : "加载失败"));
  }, [refresh]);

  const save = async () => {
    setMessage(null);
    try {
      await savePrice(model, {
        input_per_mtok_micros: toMicros(Number(input)),
        output_per_mtok_micros: toMicros(Number(output)),
      });
      await refresh();
      setMessage("售价已保存");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "保存失败");
    }
  };

  const checkResolved = async () => {
    try {
      const value = await resolvePrice(model);
      setResolved(value.priced ? `已定价（${value.source}）` : "未定价（请求会被拒绝）");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "查询失败");
    }
  };

  const grant = async () => {
    try {
      await grantAllowance({ kind: "amount", total_micros: toMicros(Number(input)), note: "赠送" });
      await refresh();
      setMessage("免费额度已发放");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "发放失败");
    }
  };

  const addMonthlyRule = async () => {
    try {
      const next = [
        ...rules,
        {
          rule_id: `monthly-${rules.length + 1}`,
          kind: "amount",
          amount_micros: toMicros(Number(ruleAmount)),
          period_type: "monthly",
        },
      ];
      await saveAllowanceRules(next);
      await refresh();
      setMessage("自动额度规则已保存");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "保存规则失败");
    }
  };

  const removeRule = async (ruleId: unknown) => {
    try {
      await saveAllowanceRules(rules.filter((rule) => rule.rule_id !== ruleId));
      await refresh();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "删除规则失败");
    }
  };

  return (
    <div className="space-y-4 text-xs">
      {message && <p className="text-amber-700">{message}</p>}
      <div className="flex flex-wrap gap-2">
        <input value={model} onChange={(e) => setModel(e.target.value)} className="w-48 rounded border border-border px-2 py-1" aria-label="模型" />
        <input value={input} onChange={(e) => setInput(e.target.value)} className="w-24 rounded border border-border px-2 py-1" aria-label="输入单价" />
        <input value={output} onChange={(e) => setOutput(e.target.value)} className="w-24 rounded border border-border px-2 py-1" aria-label="输出单价" />
        {canManage && (
          <>
            <button type="button" onClick={() => void save()} className="rounded border border-border px-2 py-1">保存售价</button>
            <button type="button" onClick={() => void grant()} className="rounded border border-border px-2 py-1">发放免费额度</button>
          </>
        )}
        <button type="button" onClick={() => void checkResolved()} className="rounded border border-border px-2 py-1">检查定价</button>
        {resolved && <span className="text-text-secondary">{resolved}</span>}
      </div>
      <div className="space-y-1">
        {prices.map((price) => (
          <p key={price.id}>
            {price.model_id} · 输入 {formatMicros(price.input_per_mtok_micros, "USD")}/M · 输出 {formatMicros(price.output_per_mtok_micros, "USD")}/M · {price.effective_from.slice(0, 10)}
          </p>
        ))}
      </div>
      {canManage && (
        <div className="space-y-2 rounded border border-border p-2">
          <p className="font-medium">周期自动额度规则</p>
          <div className="flex flex-wrap gap-2">
            <input value={ruleAmount} onChange={(e) => setRuleAmount(e.target.value)} className="w-24 rounded border border-border px-2 py-1" aria-label="每月赠送金额" />
            <button type="button" onClick={() => void addMonthlyRule()} className="rounded border border-border px-2 py-1">添加每月赠送规则</button>
          </div>
          {rules.map((rule) => (
            <p key={String(rule.rule_id)}>
              {String(rule.rule_id)} · {String(rule.kind)} · {formatMicros(Number(rule.amount_micros ?? 0), "USD")} · {String(rule.period_type)}
              <button type="button" onClick={() => void removeRule(rule.rule_id)} className="ml-2 underline">删除</button>
            </p>
          ))}
        </div>
      )}
      <div className="space-y-1">
        {allowances.map((item) => (
          <p key={item.id}>
            额度 {item.kind} · 剩余 {item.kind === "amount"
              ? formatMicros(Math.max(0, item.total_micros - item.used_micros), "USD")
              : `${Math.max(0, item.total_tokens - item.used_tokens)} tokens`} · {item.status}
            {canManage && item.status === "active" && (
              <button type="button" onClick={() => void revokeAllowance(item.id).then(() => refresh())} className="ml-2 underline">撤销</button>
            )}
          </p>
        ))}
      </div>
    </div>
  );
}
