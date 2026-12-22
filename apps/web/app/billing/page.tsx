"use client";

import { Suspense, useEffect, useState } from "react";

import { BudgetPanel } from "@/components/billing/BudgetPanel";
import { MembersPanel } from "@/components/billing/MembersPanel";
import { PaymentsPanel } from "@/components/billing/PaymentsPanel";
import { PricingPanel } from "@/components/billing/PricingPanel";
import { StatementsPanel } from "@/components/billing/StatementsPanel";
import { PlanPanel } from "@/components/billing/PlanPanel";
import { WalletPanel } from "@/components/billing/WalletPanel";
import { ManagementPageHeader } from "@/components/ui/ManagementPage";
import { getPrincipal, login, type BillingPrincipal } from "@/lib/billing-api";
import { getOIDCStatus, startOIDCLogin } from "@/lib/identity-api";

const TABS = [
  { id: "wallet", label: "钱包与账本" },
  { id: "pricing", label: "定价与额度" },
  { id: "statements", label: "账单与发票" },
  { id: "payments", label: "充值与退款" },
  { id: "budget", label: "预算与告警" },
  { id: "plan", label: "套餐与配额" },
  { id: "members", label: "成员与租户" },
] as const;

type TabId = (typeof TABS)[number]["id"];

function BillingContent() {
  const [principal, setPrincipal] = useState<BillingPrincipal | null>(null);
  const [tab, setTab] = useState<TabId>("wallet");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [tenantId, setTenantId] = useState("");
  const [ssoEnabled, setSsoEnabled] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getPrincipal()
      .then((value) => setPrincipal(value))
      .catch(() => setPrincipal(null));
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const ssoError = params.get("sso_error");
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (ssoError) setError(`企业登录失败：${ssoError}`);
    getOIDCStatus(tenantId || undefined)
      .then((status) => setSsoEnabled(status.enabled))
      .catch(() => setSsoEnabled(false));
  }, [tenantId]);

  const startSSO = async () => {
    setError(null);
    try {
      const result = await startOIDCLogin(tenantId || undefined);
      window.location.assign(result.authorization_url);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "企业登录不可用");
    }
  };

  const signIn = async () => {
    setError(null);
    try {
      await login(username, password);
      const next = await getPrincipal();
      setPrincipal(next);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "登录失败");
    }
  };

  if (!principal) {
    return (
      <section className="p-6">
        <ManagementPageHeader description="多租户计费中心：登录成员账号以管理本租户钱包、账单与充值。" />
        <div className="mt-4 flex max-w-sm flex-col gap-2">
          <input value={username} onChange={(e) => setUsername(e.target.value)} placeholder="用户名" className="rounded border border-border px-3 py-1.5 text-sm" aria-label="用户名" />
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="密码" className="rounded border border-border px-3 py-1.5 text-sm" aria-label="密码" />
          <button type="button" onClick={() => void signIn()} className="rounded bg-text px-3 py-1.5 text-sm text-white">登录</button>
          <input value={tenantId} onChange={(e) => setTenantId(e.target.value)} placeholder="租户 ID（企业 SSO 可选）" className="rounded border border-border px-3 py-1.5 text-sm" aria-label="租户 ID" />
          {ssoEnabled && (
            <button type="button" onClick={() => void startSSO()} className="rounded border border-border px-3 py-1.5 text-sm">企业 SSO 登录</button>
          )}
          {error && <p className="text-xs text-red-500">{error}</p>}
        </div>
      </section>
    );
  }

  return (
    <section className="p-6">
      <ManagementPageHeader
        description={`租户 ${principal.tenant.name} · 角色 ${principal.role}${principal.local ? "（本机管理员）" : ""}`}
      />
      <div className="mb-4 flex flex-wrap gap-1">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => setTab(item.id)}
            className={`rounded-lg border px-3 py-1.5 text-xs ${tab === item.id ? "border-text bg-sidebar" : "border-border"}`}
          >
            {item.label}
          </button>
        ))}
      </div>
      {tab === "wallet" && (
        <WalletPanel canManage={principal.permissions.includes("billing.manage")} />
      )}
      {tab === "pricing" && (
        <PricingPanel canManage={principal.permissions.includes("billing.manage")} />
      )}
      {tab === "statements" && (
        <StatementsPanel
          canManage={principal.permissions.includes("billing.manage")}
          isPlatformAdmin={principal.permissions.includes("platform.manage")}
        />
      )}
      {tab === "payments" && (
        <PaymentsPanel canManage={principal.permissions.includes("billing.manage")} />
      )}
      {tab === "budget" && (
        <BudgetPanel
          canManage={principal.permissions.includes("billing.manage")}
          isPlatformAdmin={principal.permissions.includes("platform.manage")}
        />
      )}
      {tab === "plan" && <PlanPanel principal={principal} />}
      {tab === "members" && (
        <MembersPanel principal={principal} onPrincipalChange={setPrincipal} />
      )}
    </section>
  );
}

export default function BillingPage() {
  return (
    <Suspense fallback={null}>
      <BillingContent />
    </Suspense>
  );
}
