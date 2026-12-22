"use client";

import { useCallback, useEffect, useState } from "react";

import { confirmOrder, createOrder, listOrders, refundOrder, toMicros, type PaymentOrder } from "@/lib/billing-api";

export function PaymentsPanel() {
  const [orders, setOrders] = useState<PaymentOrder[]>([]);
  const [amount, setAmount] = useState("100");
  const [message, setMessage] = useState<string | null>(null);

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

  return (
    <div className="space-y-3 text-xs">
      {message && <p className="text-amber-700">{message}</p>}
      <div className="flex gap-2">
        <input value={amount} onChange={(e) => setAmount(e.target.value)} className="w-24 rounded border border-border px-2 py-1" aria-label="充值金额" />
        <button type="button" onClick={() => void create()} className="rounded border border-border px-2 py-1">创建充值订单</button>
      </div>
      {orders.map((order) => (
        <div key={order.id} className="flex items-center gap-2 rounded border border-border p-2">
          <span>{order.amount_micros} · {order.status} · {order.method}</span>
          <span className="flex-1" />
          {order.status === "pending" && (
            <button type="button" onClick={() => void confirm(order)} className="underline">确认到账</button>
          )}
          {(order.status === "paid" || order.status === "partially_refunded") && (
            <button type="button" onClick={() => void refund(order)} className="underline">退款</button>
          )}
        </div>
      ))}
    </div>
  );
}
