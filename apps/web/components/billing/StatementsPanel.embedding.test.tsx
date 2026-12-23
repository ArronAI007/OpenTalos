// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { StatementsPanel } from "@/components/billing/StatementsPanel";
import { listInvoices, listStatements } from "@/lib/billing-api";

vi.mock("@/lib/billing-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/billing-api")>();
  return {
    ...actual,
    listStatements: vi.fn(async () => ({
      statements: [{
        id: "s1", tenant_id: "t1", period_id: "2026-12", currency: "USD",
        charge_total_micros: 6, refund_total_micros: 0, adjust_total_micros: 0,
        billable_micros: 6, differences: [],
        details: {
          rows: [{ request_id: "r1", key_id: "k1", model: "text-embedding-3-small", input_tokens: 6, output_tokens: 0, charge_micros: 6 }],
          by_model: [{ model: "text-embedding-3-small", requests: 2, input_tokens: 6, output_tokens: 0, charge_micros: 6 }],
        },
      }],
    })),
    listInvoices: vi.fn(async () => ({ invoices: [] })),
    closePeriod: vi.fn(), createInvoice: vi.fn(), updateInvoice: vi.fn(),
    exportStatementUrl: (id: string, format?: string) => `/api/billing/statements/${id}?format=${format ?? "csv"}`,
    formatMicros: (amount: number, currency = "USD") => `${currency} ${(amount / 1_000_000).toFixed(2)}`,
  };
});

test("statements panel shows embedding by_model calls/input tokens/amount", async () => {
  render(<StatementsPanel canManage={false} isPlatformAdmin={false} />);
  expect(await screen.findByText(/text-embedding-3-small · 2 次 · 输入 6 · USD 0\.00/)).toBeTruthy();
  expect(listStatements).toHaveBeenCalled();
  expect(listInvoices).toHaveBeenCalled();
});
