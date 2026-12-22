"use client";

import { useCallback, useEffect, useState } from "react";

import {
  confirmOrder,
  createOrder,
  exportReconciliationUrl,
  formatMicros,
  listOrders,
  reconcile,
  refundOrder,
  toMicros,
  type PaymentOrder,
} from "@/lib/billing-api";

export function PaymentsPanel({ canManage }: { canManage: boolean }) {
  const [orders, setOrders] = useState<PaymentOrder[]>([]);
  const [amount, setAmount] = useState("100");
  const [message, setMessage] = useState<string | null>(null);
  const [periodStart, setPeriodStart] = useState("2026-01-01T00:00:00Z");
  const [periodEnd, setPeriodEnd] = useState("2027-01-01T00:00:00Z");
  const [channelRows, setChannelRows] = useState("transaction_id,amount_micros\ntxn-1,1000000");
  const [differences, setDifferences] = useState<Array<Record<string, unknown>> | null>(null);

  const refresh = useCallback(async () => {
    setOrders((await listOrders()).orders);
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh().catch((error) => setMessage(error instanceof Error ? error.message : "加载失败"));
  }, [refresh]);

  const create = async () => {
    try {
      await createOrder({ amount_micros: toMicros(Number(amount)), method: "manual" });
      await refresh();
      setMessage("订单已创建");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "创建失败");
    }
  };

  const confirm = async (order: PaymentOrder) => {
    try {
      await confirmOrder(order.id, { external_txn_id: `manual-${order.id.slice(0, 8)}`, amount_micros: order.amount_micros });
      await refresh();
      setMessage("已确认到账");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "确认失败");
    }
  };

  const refund = async (order: PaymentOrder) => {
    try {
      await refundOrder(order.id, { amount_micros: order.amount_micros, reason: "退款" });
      await refresh();
      setMessage("已退款");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "退款失败");
    }
  };

  const runReconcile = async () => {
    try {
      const rows = channelRows
        .split("\n")
        .slice(1)
        .map((line) => line.split(","))
        .filter((parts) => parts.length >= 2 && parts[0].trim())
        .map((parts) => ({ transaction_id: parts[0].trim(), amount_micros: Number(parts[1] || 0) }));
      const result = await reconcile({
        channel: "manual",
        rows,
        period_start: periodStart,
        period_end: periodEnd,
      });
      setDifferences(result.differences);
      setMessage(result.differences.length === 0 ? "对账一致" : `发现 ${result.differences.length} 项差异`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "对账失败");
    }
  };

  return (
    <div className="space-y-3 text-xs">
      {message && <p className="text-amber-700">{message}</p>}
      {canManage && (
        <div className="flex gap-2">
          <input value={amount} onChange={(e) => setAmount(e.target.value)} className="w-24 rounded border border-border px-2 py-1" aria-label="充值金额" />
          <button type="button" onClick={() => void create()} className="rounded border border-border px-2 py-1">创建充值订单</button>
        </div>
      )}
      {orders.map((order) => (
        <div key={order.id} className="flex items-center gap-2 rounded border border-border p-2">
          <span>{formatMicros(order.amount_micros, order.currency)} · {order.status} · {order.method}</span>
          <span className="flex-1" />
          {canManage && order.status === "pending" && (
            <button type="button" onClick={() => void confirm(order)} className="underline">确认到账</button>
          )}
          {canManage && (order.status === "paid" || order.status === "partially_refunded") && (
            <button type="button" onClick={() => void refund(order)} className="underline">退款</button>
          )}
        </div>
      ))}
      {canManage && (
        <div className="space-y-2 rounded border border-border p-2">
          <p className="font-medium">对账</p>
          <div className="flex flex-wrap gap-2">
            <input value={periodStart} onChange={(e) => setPeriodStart(e.target.value)} className="w-52 rounded border border-border px-2 py-1" aria-label="对账开始" />
            <input value={periodEnd} onChange={(e) => setPeriodEnd(e.target.value)} className="w-52 rounded border border-border px-2 py-1" aria-label="对账结束" />
            <a href={exportReconciliationUrl(periodStart, periodEnd)} target="_blank" rel="noreferrer" className="rounded border border-border px-2 py-1 underline">导出对账 CSV</a>
          </div>
          <textarea value={channelRows} onChange={(e) => setChannelRows(e.target.value)} className="min-h-16 w-full rounded border border-border p-2 font-mono" aria-label="渠道对账行" />
          <button type="button" onClick={() => void runReconcile()} className="rounded border border-border px-2 py-1">提交渠道对账</button>
          {differences && differences.length > 0 && (
            <p className="text-red-600">差异：{differences.map((item: Record<string, unknown>) => String(item.type ?? "")).join("、")}</p>
          )}
        </div>
      )}
    </div>
  );
}
