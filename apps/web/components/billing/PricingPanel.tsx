"use client";

import { useCallback, useEffect, useState } from "react";

import { grantAllowance, listAllowances, listPrices, savePrice, toMicros, type Allowance, type SalePrice } from "@/lib/billing-api";

export function PricingPanel() {
  const [prices, setPrices] = useState<SalePrice[]>([]);
  const [allowances, setAllowances] = useState<Allowance[]>([]);
  const [model, setModel] = useState("openai/gpt-4o");
  const [input, setInput] = useState("1");
  const [output, setOutput] = useState("2");
  const [message, setMessage] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const [priceResult, allowanceResult] = await Promise.all([listPrices(), listAllowances()]);
    setPrices(priceResult.prices);
    setAllowances(allowanceResult.allowances);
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

  const grant = async () => {
    try {
      await grantAllowance({ kind: "amount", total_micros: toMicros(Number(input)), note: "赠送" });
      await refresh();
      setMessage("免费额度已发放");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "发放失败");
    }
  };

  return (
    <div className="space-y-4 text-xs">
      {message && <p className="text-amber-700">{message}</p>}
      <div className="flex flex-wrap gap-2">
        <input value={model} onChange={(e) => setModel(e.target.value)} className="w-48 rounded border border-border px-2 py-1" aria-label="模型" />
        <input value={input} onChange={(e) => setInput(e.target.value)} className="w-24 rounded border border-border px-2 py-1" aria-label="输入单价" />
        <input value={output} onChange={(e) => setOutput(e.target.value)} className="w-24 rounded border border-border px-2 py-1" aria-label="输出单价" />
        <button type="button" onClick={() => void save()} className="rounded border border-border px-2 py-1">保存售价</button>
        <button type="button" onClick={() => void grant()} className="rounded border border-border px-2 py-1">发放免费额度</button>
      </div>
      <div className="space-y-1">
        {prices.map((price) => (
          <p key={price.id}>{price.model_id} · 输入 {price.input_per_mtok_micros} · 输出 {price.output_per_mtok_micros} · {price.effective_from.slice(0, 10)}</p>
        ))}
      </div>
      <div className="space-y-1">
        {allowances.map((item) => (
          <p key={item.id}>额度 {item.kind} · 剩余 {item.total_micros - item.used_micros} · {item.status}</p>
        ))}
      </div>
    </div>
  );
}
