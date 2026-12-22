"use client";

import { useCallback, useEffect, useState } from "react";

import {
  adjustWallet,
  formatMicros,
  getLedger,
  getWallet,
  toMicros,
  verifyWallet,
  type LedgerEntry,
  type Wallet,
} from "@/lib/billing-api";

export function WalletPanel({ canManage }: { canManage: boolean }) {
  const [wallet, setWallet] = useState<Wallet | null>(null);
  const [entries, setEntries] = useState<LedgerEntry[]>([]);
  const [amount, setAmount] = useState("10");
  const [reason, setReason] = useState("运营调整");
  const [message, setMessage] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const [nextWallet, nextLedger] = await Promise.all([getWallet(), getLedger()]);
    setWallet(nextWallet);
    setEntries(nextLedger.entries);
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh().catch((error) => setMessage(error instanceof Error ? error.message : "加载失败"));
  }, [refresh]);

  const adjust = async (direction: "credit" | "debit") => {
    setMessage(null);
    try {
      await adjustWallet({ amount_micros: toMicros(Number(amount)), direction, reason });
      await refresh();
      setMessage("已调整");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "调整失败");
    }
  };

  return (
    <div className="space-y-4">
      {message && <p className="text-xs text-amber-700">{message}</p>}
      {wallet && (
        <div className="grid gap-2 sm:grid-cols-4">
          <div className="rounded border border-border p-3 text-xs">余额<br />{formatMicros(wallet.balance_micros, wallet.currency)}</div>
          <div className="rounded border border-border p-3 text-xs">可用<br />{formatMicros(wallet.available_micros, wallet.currency)}</div>
          <div className="rounded border border-border p-3 text-xs">冻结<br />{formatMicros(wallet.frozen_micros, wallet.currency)}</div>
          <div className="rounded border border-border p-3 text-xs">欠款<br />{formatMicros(wallet.debt_micros, wallet.currency)}</div>
        </div>
      )}
      {canManage && (
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <input value={amount} onChange={(e) => setAmount(e.target.value)} className="w-24 rounded border border-border px-2 py-1" aria-label="金额" />
          <input value={reason} onChange={(e) => setReason(e.target.value)} className="w-40 rounded border border-border px-2 py-1" aria-label="原因" />
          <button type="button" onClick={() => void adjust("credit")} className="rounded border border-border px-2 py-1">调增</button>
          <button type="button" onClick={() => void adjust("debit")} className="rounded border border-border px-2 py-1">调减</button>
        </div>
      )}
      <button type="button" onClick={() => void verifyWallet().then((r) => setMessage(r.ok ? "账本一致" : "账本不一致"))} className="rounded border border-border px-2 py-1 text-xs">校验账本</button>
      <div className="max-h-64 space-y-1 overflow-auto text-xs">
        {entries.map((entry) => (
          <p key={entry.id} className="flex justify-between border-b border-border/50 py-1">
            <span>{entry.created_at.slice(0, 19)} · {entry.entry_type}</span>
            <span>{formatMicros(entry.amount_micros, entry.currency)} · {entry.note ?? ""}</span>
          </p>
        ))}
      </div>
    </div>
  );
}
