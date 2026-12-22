// @vitest-environment jsdom

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

import BillingPage from "./page";
import { getPrincipal } from "@/lib/billing-api";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => "/billing",
  useRouter: () => ({ push: vi.fn() }),
}));

vi.mock("@/lib/identity-api", () => ({
  getOIDCStatus: vi.fn(async () => ({ enabled: false, provider_name: null, start_url: "" })),
  startOIDCLogin: vi.fn(),
}));

vi.mock("@/lib/billing-api", () => ({
  getPrincipal: vi.fn(),
  login: vi.fn(),
  logout: vi.fn(),
}));

vi.mock("@/components/billing/PlanPanel", () => ({
  PlanPanel: ({ principal }: { principal: { tenant: { id: string } } }) => (
    <div>PlanPanel:{principal.tenant.id}</div>
  ),
}));
vi.mock("@/components/billing/WalletPanel", () => ({ WalletPanel: () => <div>WalletPanel</div> }));
vi.mock("@/components/billing/PricingPanel", () => ({ PricingPanel: () => <div>PricingPanel</div> }));
vi.mock("@/components/billing/StatementsPanel", () => ({ StatementsPanel: () => <div>StatementsPanel</div> }));
vi.mock("@/components/billing/PaymentsPanel", () => ({ PaymentsPanel: () => <div>PaymentsPanel</div> }));
vi.mock("@/components/billing/BudgetPanel", () => ({ BudgetPanel: () => <div>BudgetPanel</div> }));
vi.mock("@/components/billing/MembersPanel", () => ({ MembersPanel: () => <div>MembersPanel</div> }));

beforeEach(() => {
  vi.clearAllMocks();
});

test("billing page shows plan tab and renders PlanPanel with principal", async () => {
  vi.mocked(getPrincipal).mockResolvedValue({
    member: { id: "m1", username: "alice", display_name: "Alice", role: "owner", status: "active" },
    tenant: { id: "t1", name: "Tenant A", currency: "USD", status: "active", is_default: 1 },
    role: "owner",
    permissions: ["billing.read", "platform.manage"],
    local: false,
    platform_admin: true,
  });
  render(<BillingPage />);
  expect(await screen.findByText("WalletPanel")).toBeTruthy();
  expect(screen.getByText("套餐与配额")).toBeTruthy();
  await userEvent.click(screen.getByText("套餐与配额"));
  await waitFor(() => expect(screen.getByText("PlanPanel:t1")).toBeTruthy());
});
