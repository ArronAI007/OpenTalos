"use client";

import { useCallback, useEffect, useState } from "react";

import {
  closePeriod,
  createInvoice,
  exportStatementUrl,
  formatMicros,
  listInvoices,
  listStatements,
  updateInvoice,
  type InvoiceRequest,
  type Statement,
} from "@/lib/billing-api";

export function StatementsPanel({
  canManage,
  isPlatformAdmin,
}: {
  canManage: boolean;
  isPlatformAdmin: boolean;
}) {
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

  const changeInvoice = async (invoice: InvoiceRequest, status: "issued" | "void") => {
    try {
      await updateInvoice(invoice.id, {
        status,
        ...(status === "void" ? { void_reason: "作废" } : {}),
      });
      await refresh();
      setMessage(status === "issued" ? "已标记为已开票" : "已作废");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "更新失败");
    }
  };

  return (
    <div className="space-y-3 text-xs">
      {message && <p className="text-amber-700">{message}</p>}
      {isPlatformAdmin && (
        <div className="flex items-center gap-2">
          <input value={period} onChange={(e) => setPeriod(e.target.value)} className="w-28 rounded border border-border px-2 py-1" aria-label="账期" />
          <button type="button" onClick={() => void close()} className="rounded border border-border px-2 py-1">关账</button>
        </div>
      )}
      {statements.map((statement) => (
        <div key={statement.id} className="rounded border border-border p-2">
          <p>
            {statement.period_id} · 消费 {formatMicros(statement.charge_total_micros, statement.currency)}
            {" "}· 退款 {formatMicros(statement.refund_total_micros, statement.currency)}
            {" "}· 调整 {formatMicros(statement.adjust_total_micros, statement.currency)}
            {" "}· 可开票 {formatMicros(statement.billable_micros, statement.currency)}
          </p>
          {statement.details?.by_model?.map((row) => (
            <p key={row.model} className="text-text-secondary">
              {row.model} · {row.requests ?? 0} 次 · 输入 {row.input_tokens ?? 0} · {formatMicros(row.charge_micros, statement.currency)}
            </p>
          ))}
          {statement.details?.notes?.map((note) => (
            <p key={note} className="text-amber-700">{note}</p>
          ))}
          {statement.differences?.length > 0 && (
            <p className="text-red-600">核对差异 {statement.differences.length} 项</p>
          )}
          {statement.internal && (
            <p className="text-text-secondary">
              内部：成本 {formatMicros(statement.internal.cost_total_micros, statement.currency)}
              {" "}· 毛利 {formatMicros(statement.internal.margin_total_micros, statement.currency)}
            </p>
          )}
          <div className="mt-1 flex gap-2">
            <a href={exportStatementUrl(statement.id)} className="underline" target="_blank" rel="noreferrer">导出 CSV</a>
            <a href={exportStatementUrl(statement.id, "markdown")} className="underline" target="_blank" rel="noreferrer">导出文档</a>
            {canManage && statement.billable_micros > 0 && (
              <button type="button" onClick={() => void applyInvoice(statement)} className="underline">申请发票</button>
            )}
          </div>
        </div>
      ))}
      {invoices.map((invoice) => (
        <p key={invoice.id} className="flex items-center gap-2">
          <span>发票 {invoice.status} · {formatMicros(invoice.amount_micros)}</span>
          {canManage && invoice.status === "requested" && (
            <>
              <button type="button" onClick={() => void changeInvoice(invoice, "issued")} className="underline">已开票</button>
              <button type="button" onClick={() => void changeInvoice(invoice, "void")} className="underline">作废</button>
            </>
          )}
          {canManage && invoice.status === "issued" && (
            <button type="button" onClick={() => void changeInvoice(invoice, "void")} className="underline">作废</button>
          )}
        </p>
      ))}
    </div>
  );
}
