"use client";

import { useCallback, useEffect, useState } from "react";

import {
  closePeriod,
  createInvoice,
  exportStatementUrl,
  listInvoices,
  listStatements,
  type InvoiceRequest,
  type Statement,
} from "@/lib/billing-api";

export function StatementsPanel() {
  const [statements, setStatements] = useState<Statement[]>([]);
  const [invoices, setInvoices] = useState<InvoiceRequest[]>([]);
  const [period, setPeriod] = useState("2026-12");
  const [message, setMessage] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const [statementResult, invoiceResult] = await Promise.all([listStatements(), listInvoices()]);
    setStatements(statementResult.statements);
    setInvoices(invoiceResult.invoices);
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh().catch((error) => setMessage(error instanceof Error ? error.message : "加载失败"));
  }, [refresh]);

  const close = async () => {
    try {
      await closePeriod(period);
      await refresh();
      setMessage("已关账");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "关账失败");
    }
  };

  const applyInvoice = async (statement: Statement) => {
    try {
      await createInvoice({ statement_id: statement.id, amount_micros: statement.billable_micros });
      await refresh();
      setMessage("发票申请已提交");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "申请失败");
    }
  };

  return (
    <div className="space-y-3 text-xs">
      {message && <p className="text-amber-700">{message}</p>}
      <div className="flex items-center gap-2">
        <input value={period} onChange={(e) => setPeriod(e.target.value)} className="w-28 rounded border border-border px-2 py-1" aria-label="账期" />
        <button type="button" onClick={() => void close()} className="rounded border border-border px-2 py-1">关账</button>
      </div>
      {statements.map((statement) => (
        <div key={statement.id} className="rounded border border-border p-2">
          <p>{statement.period_id} · 消费 {statement.charge_total_micros} · 可开票 {statement.billable_micros} · 差异 {statement.differences.length}</p>
          <div className="mt-1 flex gap-2">
            <a href={exportStatementUrl(statement.id)} className="underline" target="_blank" rel="noreferrer">导出 CSV</a>
            <button type="button" onClick={() => void applyInvoice(statement)} className="underline">申请发票</button>
          </div>
        </div>
      ))}
      {invoices.map((invoice) => (
        <p key={invoice.id}>发票 {invoice.status} · {invoice.amount_micros} micros</p>
      ))}
    </div>
  );
}
