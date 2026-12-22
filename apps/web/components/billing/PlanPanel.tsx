"use client";

import { useCallback, useEffect, useState } from "react";

import { listTenants, type BillingPrincipal, type Tenant } from "@/lib/billing-api";
import {
  archivePlan,
  assignTenantPlan,
  createPlan,
  getGovernanceConfig,
  getTenantDenials,
  getTenantPlan,
  getTenantUsage,
  listPlans,
  saveGovernanceConfig,
  updatePlan,
  type GovernanceConfig,
  type Plan,
  type PlanPayload,
  type PlanUsage,
  type TenantPlanResponse,
} from "@/lib/governance-api";

const EMPTY_DRAFT = {
  id: "",
  code: "",
  name: "",
  description: "",
  allowedModels: "",
  monthlyRequests: "",
  monthlyTokens: "",
  monthlyCostMicros: "",
  rpm: "",
  tpm: "",
  maxConcurrency: "",
  overageMode: "block" as "block" | "wallet",
  isDefault: false,
};

function numberOrNull(value: string): number | null {
  if (value.trim() === "") return null;
  return Number(value);
}

function planToPayload(draft: typeof EMPTY_DRAFT): PlanPayload {
  return {
    ...(draft.id ? {} : { code: draft.code.trim() }),
    name: draft.name.trim(),
    description: draft.description.trim(),
    is_default: draft.isDefault,
    allowed_models: draft.allowedModels
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean),
    monthly_requests: numberOrNull(draft.monthlyRequests),
    monthly_tokens: numberOrNull(draft.monthlyTokens),
    monthly_cost_micros: numberOrNull(draft.monthlyCostMicros),
    rpm: numberOrNull(draft.rpm),
    tpm: numberOrNull(draft.tpm),
    max_concurrency: numberOrNull(draft.maxConcurrency),
    overage_mode: draft.overageMode,
  };
}

function draftFromPlan(plan: Plan): typeof EMPTY_DRAFT {
  return {
    id: plan.id,
    code: plan.code,
    name: plan.name,
    description: plan.description,
    allowedModels: plan.allowed_models.join(", "),
    monthlyRequests: plan.monthly_requests === null ? "" : String(plan.monthly_requests),
    monthlyTokens: plan.monthly_tokens === null ? "" : String(plan.monthly_tokens),
    monthlyCostMicros: plan.monthly_cost_micros === null ? "" : String(plan.monthly_cost_micros),
    rpm: plan.rpm === null ? "" : String(plan.rpm),
    tpm: plan.tpm === null ? "" : String(plan.tpm),
    maxConcurrency: plan.max_concurrency === null ? "" : String(plan.max_concurrency),
    overageMode: plan.overage_mode,
    isDefault: plan.is_default,
  };
}

function limitText(limit: number | null): string {
  return limit === null ? "不限" : String(limit);
}

function MetricCard({
  label,
  used,
  limit,
  remaining,
  resetAt,
  percent,
  overage,
}: {
  label: string;
  used: number;
  limit: number | null;
  remaining: number | null;
  resetAt: string;
  percent: number | null;
  overage: number;
}) {
  return (
    <div className="rounded border border-border p-2">
      <p className="font-medium">{label}</p>
      <p>
        已用 {used} / {limitText(limit)}
      </p>
      <p>
        剩余 {remaining === null ? "不限" : remaining}
        {percent !== null ? ` · ${percent}%` : ""}
      </p>
      {overage > 0 && <p className="text-amber-700">超额 {overage}</p>}
      <p className="text-text-secondary">重置：{resetAt}</p>
    </div>
  );
}

export function PlanPanel({ principal }: { principal: BillingPrincipal }) {
  const isPlatformAdmin = Boolean(principal.platform_admin);
  const [tenantId, setTenantId] = useState(principal.tenant.id);
  const [planState, setPlanState] = useState<TenantPlanResponse | null>(null);
  const [usage, setUsage] = useState<PlanUsage | null>(null);
  const [denials, setDenials] = useState<Record<string, number>>({});
  const [plans, setPlans] = useState<Plan[]>([]);
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [config, setConfig] = useState<GovernanceConfig | null>(null);
  const [thresholdsText, setThresholdsText] = useState("80,100");
  const [staleLease, setStaleLease] = useState("900");
  const [draft, setDraft] = useState({ ...EMPTY_DRAFT });
  const [assignPlanId, setAssignPlanId] = useState("");
  const [assignReason, setAssignReason] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const refreshTenant = useCallback(async (targetTenant: string) => {
    const [planResult, usageResult, denialResult] = await Promise.all([
      getTenantPlan(targetTenant),
      getTenantUsage(targetTenant),
      getTenantDenials(targetTenant, { limit: 20 }),
    ]);
    setPlanState(planResult);
    setUsage(usageResult);
    setDenials(denialResult.summary);
  }, []);

  const refreshAdmin = useCallback(async () => {
    const [planList, tenantList, cfg] = await Promise.all([
      listPlans(),
      listTenants(),
      getGovernanceConfig(),
    ]);
    setPlans(planList);
    setTenants(tenantList.tenants);
    setConfig(cfg);
    setThresholdsText(cfg.quota_alert_thresholds.join(","));
    setStaleLease(String(cfg.stale_lease_seconds));
  }, []);

  const refresh = useCallback(async () => {
    await refreshTenant(tenantId);
    if (isPlatformAdmin) await refreshAdmin();
  }, [isPlatformAdmin, refreshAdmin, refreshTenant, tenantId]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setLoading(true);
    void refresh()
      .catch((error) => setMessage(error instanceof Error ? error.message : "加载失败"))
      .finally(() => setLoading(false));
  }, [refresh]);

  const savePlan = async () => {
    setMessage(null);
    try {
      const payload = planToPayload(draft);
      if (draft.id) await updatePlan(draft.id, payload);
      else await createPlan(payload);
      setDraft({ ...EMPTY_DRAFT });
      await refresh();
      setMessage(draft.id ? "套餐已更新" : "套餐已创建");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "保存失败");
    }
  };

  const archive = async (planId: string) => {
    setMessage(null);
    try {
      await archivePlan(planId);
      await refresh();
      setMessage("套餐已归档");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "归档失败");
    }
  };

  const assign = async () => {
    setMessage(null);
    try {
      await assignTenantPlan(tenantId, assignPlanId || null, assignReason);
      setAssignReason("");
      await refresh();
      setMessage(assignPlanId ? "已分配套餐" : "已解除套餐");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "分配失败");
    }
  };

  const saveConfig = async () => {
    setMessage(null);
    try {
      const thresholds = thresholdsText
        .split(",")
        .map((item) => Number(item.trim()))
        .filter((item) => !Number.isNaN(item));
      await saveGovernanceConfig({
        quota_alert_thresholds: thresholds,
        stale_lease_seconds: Number(staleLease),
      });
      await refreshAdmin();
      setMessage("治理配置已保存");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "保存失败");
    }
  };

  if (loading && !usage) return <p className="text-xs text-text-secondary">加载中…</p>;

  const quotaLabels: Array<[keyof PlanUsage["quotas"], string]> = [
    ["requests", "月度请求"],
    ["tokens", "月度 Token"],
    ["cost_micros", "月度费用（micros）"],
  ];

  return (
    <div className="space-y-4 text-xs">
      {message && <p className="text-amber-700">{message}</p>}

      {isPlatformAdmin && (
        <div className="flex flex-wrap items-center gap-2">
          <label>
            租户
            <select
              aria-label="选择租户"
              value={tenantId}
              onChange={(event) => setTenantId(event.target.value)}
              className="ml-1 rounded border border-border px-2 py-1"
            >
              {tenants.map((tenant) => (
                <option key={tenant.id} value={tenant.id}>
                  {tenant.name}
                </option>
              ))}
            </select>
          </label>
          <select
            aria-label="分配套餐"
            value={assignPlanId}
            onChange={(event) => setAssignPlanId(event.target.value)}
            className="rounded border border-border px-2 py-1"
          >
            <option value="">解除套餐（旧版规则）</option>
            {plans
              .filter((plan) => plan.status === "active")
              .map((plan) => (
                <option key={plan.id} value={plan.id}>
                  {plan.name}（{plan.code}）
                </option>
              ))}
          </select>
          <input
            aria-label="分配原因"
            value={assignReason}
            onChange={(event) => setAssignReason(event.target.value)}
            placeholder="原因（可选）"
            className="rounded border border-border px-2 py-1"
          />
          <button type="button" onClick={() => void assign()} className="rounded border border-border px-3 py-1">
            保存分配
          </button>
        </div>
      )}

      <section className="space-y-2 rounded border border-border p-3">
        <h3 className="text-sm font-medium">当前套餐与配额</h3>
        {!usage || !usage.plan || usage.legacy ? (
          <p>当前未分配套餐，沿用既有 Key 与钱包规则。</p>
        ) : (
          <>
            <p>
              {usage.plan.name}（{usage.plan.code}） · 周期 {usage.period_id} · 超额策略{" "}
              {usage.plan.overage_mode === "wallet" ? "钱包继续" : "阻断"}
            </p>
            <p>允许模型：{usage.allowed_models.length ? usage.allowed_models.join(", ") : "全部模型"}</p>
            <div className="grid gap-2 sm:grid-cols-3">
              {quotaLabels.map(([metric, label]) => {
                const item = usage.quotas[metric];
                return (
                  <MetricCard
                    key={metric}
                    label={label}
                    used={item.used}
                    limit={item.limit}
                    remaining={item.remaining}
                    resetAt={usage.reset_at}
                    percent={item.percent}
                    overage={item.overage}
                  />
                );
              })}
            </div>
            <div className="flex flex-wrap gap-3">
              <span>RPM：{usage.rate_limits.rpm.used} / {limitText(usage.rate_limits.rpm.limit)}</span>
              <span>TPM：{usage.rate_limits.tpm.used} / {limitText(usage.rate_limits.tpm.limit)}</span>
              <span>
                并发：{usage.rate_limits.max_concurrency.active} /{" "}
                {limitText(usage.rate_limits.max_concurrency.limit)}
              </span>
              <span>在途请求：{usage.in_flight_requests}</span>
            </div>
          </>
        )}
        <p>
          拒绝统计：
          {Object.keys(denials).length
            ? Object.entries(denials)
                .map(([key, value]) => `${key}=${value}`)
                .join("，")
            : "无"}
        </p>
        {planState?.assignment && (
          <p className="text-text-secondary">生效时间：{planState.assignment.effective_from}</p>
        )}
      </section>

      {isPlatformAdmin && (
        <>
          <section className="space-y-2 rounded border border-border p-3">
            <h3 className="text-sm font-medium">套餐管理</h3>
            <div className="grid gap-2 sm:grid-cols-3">
              <input
                aria-label="套餐编码"
                value={draft.code}
                disabled={Boolean(draft.id)}
                onChange={(event) => setDraft({ ...draft, code: event.target.value })}
                placeholder="编码如 pro"
                className="rounded border border-border px-2 py-1"
              />
              <input
                aria-label="套餐名称"
                value={draft.name}
                onChange={(event) => setDraft({ ...draft, name: event.target.value })}
                placeholder="套餐名称"
                className="rounded border border-border px-2 py-1"
              />
              <input
                aria-label="套餐描述"
                value={draft.description}
                onChange={(event) => setDraft({ ...draft, description: event.target.value })}
                placeholder="描述"
                className="rounded border border-border px-2 py-1"
              />
              <input
                aria-label="允许模型"
                value={draft.allowedModels}
                onChange={(event) => setDraft({ ...draft, allowedModels: event.target.value })}
                placeholder="允许模型，逗号分隔"
                className="rounded border border-border px-2 py-1"
              />
              <input
                aria-label="月度请求"
                value={draft.monthlyRequests}
                onChange={(event) => setDraft({ ...draft, monthlyRequests: event.target.value })}
                placeholder="月度请求"
                className="rounded border border-border px-2 py-1"
              />
              <input
                aria-label="月度Token"
                value={draft.monthlyTokens}
                onChange={(event) => setDraft({ ...draft, monthlyTokens: event.target.value })}
                placeholder="月度 Token"
                className="rounded border border-border px-2 py-1"
              />
              <input
                aria-label="月度费用"
                value={draft.monthlyCostMicros}
                onChange={(event) => setDraft({ ...draft, monthlyCostMicros: event.target.value })}
                placeholder="月度费用 micros"
                className="rounded border border-border px-2 py-1"
              />
              <input
                aria-label="RPM"
                value={draft.rpm}
                onChange={(event) => setDraft({ ...draft, rpm: event.target.value })}
                placeholder="RPM"
                className="rounded border border-border px-2 py-1"
              />
              <input
                aria-label="TPM"
                value={draft.tpm}
                onChange={(event) => setDraft({ ...draft, tpm: event.target.value })}
                placeholder="TPM"
                className="rounded border border-border px-2 py-1"
              />
              <input
                aria-label="最大并发"
                value={draft.maxConcurrency}
                onChange={(event) => setDraft({ ...draft, maxConcurrency: event.target.value })}
                placeholder="最大并发"
                className="rounded border border-border px-2 py-1"
              />
              <select
                aria-label="超额策略"
                value={draft.overageMode}
                onChange={(event) =>
                  setDraft({ ...draft, overageMode: event.target.value as "block" | "wallet" })
                }
                className="rounded border border-border px-2 py-1"
              >
                <option value="block">阻断</option>
                <option value="wallet">钱包继续</option>
              </select>
              <label className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={draft.isDefault}
                  onChange={(event) => setDraft({ ...draft, isDefault: event.target.checked })}
                />
                默认套餐
              </label>
              <button type="button" onClick={() => void savePlan()} className="rounded border border-border px-3 py-1">
                {draft.id ? "更新套餐" : "创建套餐"}
              </button>
            </div>
            {plans.map((plan) => (
              <p key={plan.id} className="flex flex-wrap items-center gap-2">
                <span>
                  {plan.name}（{plan.code}）· {plan.status} · RPM {limitText(plan.rpm)} · 额度{" "}
                  {limitText(plan.monthly_requests)}
                </span>
                <button type="button" onClick={() => setDraft(draftFromPlan(plan))} className="underline">
                  编辑
                </button>
                <button type="button" onClick={() => void archive(plan.id)} className="underline">
                  归档
                </button>
              </p>
            ))}
          </section>

          {config && (
            <section className="space-y-2 rounded border border-border p-3">
              <h3 className="text-sm font-medium">治理配置</h3>
              <div className="flex flex-wrap gap-2">
                <label>
                  告警阈值（%）
                  <input
                    aria-label="告警阈值"
                    value={thresholdsText}
                    onChange={(event) => setThresholdsText(event.target.value)}
                    className="ml-1 w-28 rounded border border-border px-2 py-1"
                  />
                </label>
                <label>
                  租约过期秒数
                  <input
                    aria-label="租约过期秒数"
                    value={staleLease}
                    onChange={(event) => setStaleLease(event.target.value)}
                    className="ml-1 w-24 rounded border border-border px-2 py-1"
                  />
                </label>
                <button type="button" onClick={() => void saveConfig()} className="rounded border border-border px-3 py-1">
                  保存治理配置
                </button>
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}
