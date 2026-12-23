"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { compactNumber } from "@/lib/number-format";
import {
  clearDefaultModel,
  createProviderAccount,
  createRoutingGroup,
  deleteControlPlaneProfile,
  deleteModelPrice,
  deleteProviderAccount,
  deleteRoutingGroup,
  discoverProviderModels,
  exportUsageOtlp,
  fetchUsageSummary,
  getEmbeddingConfig,
  getOtlpSettings,
  importLegacyProviderConfigs,
  listControlPlaneModels,
  listControlPlaneProfiles,
  listAccountHealth,
  listModelPrices,
  listDefaultModels,
  listModelControlPresets,
  listProviderAccounts,
  listQuotaSnapshots,
  refreshProviderQuotas,
  listRoutingGroups,
  modelControlPresetDefaults,
  parseRoutingTargets,
  recordQuotaSnapshot,
  saveControlPlaneProfile,
  saveEmbeddingConfig,
  saveModelPrice,
  setDefaultModel,
  setPriceCurrency,
  updateOtlpSettings,
  updateControlPlaneModel,
  updateProviderAccount,
  type AccountHealth,
  type ControlPlaneProfile,
  type DefaultModels,
  type EmbeddingConfig,
  type ModelDescriptor,
  type ModelPrice,
  type OtlpSettings,
  type ProviderAccount,
  type ProviderPreset,
  type QuotaSnapshot,
  type RoutingGroup,
  type RoutingMode,
  type UsageSummary,
} from "@/lib/model-control-api";
import { listSubscriptions, type SubscriptionAccount } from "@/lib/m7-api";
import { displayModelName, type NamingSettings } from "@/lib/model-naming";
import { getAppSettings } from "@/lib/settings-api";
import { TrashIcon } from "@/components/ui/icons";
import { ProviderIcon } from "./ProviderIcon";

interface AccountForm {
  provider: string;
  name: string;
  backend: ProviderPreset["backend"];
  baseUrl: string;
  apiKey: string;
  proxyUrl: string;
}

const EMPTY_FORM: AccountForm = {
  provider: "",
  name: "",
  backend: "openai-compatible",
  baseUrl: "",
  apiKey: "",
  proxyUrl: "",
};

const GATEWAY_URL =
  process.env.NEXT_PUBLIC_GATEWAY_URL ?? "http://127.0.0.1:3421";

export function ModelControlPlane() {
  const [naming, setNaming] = useState<NamingSettings>({});
  const [presets, setPresets] = useState<ProviderPreset[]>([]);
  const [accounts, setAccounts] = useState<ProviderAccount[]>([]);
  const [profiles, setProfiles] = useState<ControlPlaneProfile[]>([]);
  const [groups, setGroups] = useState<RoutingGroup[]>([]);
  const [quotas, setQuotas] = useState<QuotaSnapshot[]>([]);
  const [health, setHealth] = useState<AccountHealth[]>([]);
  const [subscriptions, setSubscriptions] = useState<SubscriptionAccount[]>([]);
  const [prices, setPrices] = useState<ModelPrice[]>([]);
  const [priceCurrency, setPriceCurrencyState] = useState("USD");
  const [priceModel, setPriceModel] = useState("");
  const [priceInput, setPriceInput] = useState("");
  const [priceOutput, setPriceOutput] = useState("");
  const [priceCached, setPriceCached] = useState("");
  const [priceReasoning, setPriceReasoning] = useState("");
  const [presetQuery, setPresetQuery] = useState("");
  const [showProviderSearch, setShowProviderSearch] = useState(true);
  const [showAdd, setShowAdd] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editForm, setEditForm] = useState({
    name: "",
    baseUrl: "",
    apiKey: "",
    proxyUrl: "",
  });
  const [otlp, setOtlp] = useState<OtlpSettings | null>(null);
  const [otlpBusy, setOtlpBusy] = useState(false);
  const [otlpMessage, setOtlpMessage] = useState("");
  const [usage, setUsage] = useState<UsageSummary | null>(null);
  const [defaults, setDefaults] = useState<DefaultModels | null>(null);
  const [models, setModels] = useState<Record<string, ModelDescriptor[]>>({});
  const [form, setForm] = useState<AccountForm>(EMPTY_FORM);
  const [profileName, setProfileName] = useState("");
  const [groupName, setGroupName] = useState("");
  const [groupMode, setGroupMode] = useState<RoutingMode>("order");
  const [groupTargets, setGroupTargets] = useState("");
  const [groupSticky, setGroupSticky] = useState(true);
  const [quotaAccount, setQuotaAccount] = useState("");
  const [quotaWindow, setQuotaWindow] = useState("weekly");
  const [quotaRemaining, setQuotaRemaining] = useState("");
  const [quotaLimit, setQuotaLimit] = useState("");
  const [quotaReset, setQuotaReset] = useState("");
  const [embeddingConfig, setEmbeddingConfig] = useState<EmbeddingConfig | null>(null);
  const [embeddingConfigForm, setEmbeddingConfigForm] = useState({
    max_inputs: "128",
    max_chars_per_input: "32000",
    max_total_chars: "256000",
  });
  const [embeddingConfigMessage, setEmbeddingConfigMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refreshAccounts = async () => {
    const next = await listProviderAccounts();
    setAccounts(next);
    const entries = await Promise.all(
      next.map(async (account) => [
        account.id,
        await listControlPlaneModels(account.id),
      ] as const)
    );
    setModels(Object.fromEntries(entries));
  };

  const refreshDefaults = async () => {
    setDefaults(await listDefaultModels());
  };

  useEffect(() => {
    Promise.all([
      listModelControlPresets(),
      listProviderAccounts(),
      listControlPlaneProfiles(),
      listRoutingGroups(),
      listQuotaSnapshots(),
      fetchUsageSummary(),
      listDefaultModels(),
      listModelPrices(),
      getOtlpSettings(),
      getEmbeddingConfig(),
      listAccountHealth(),
      listSubscriptions(),
    ])
      .then(async ([
        nextPresets,
        nextAccounts,
        nextProfiles,
        nextGroups,
        nextQuotas,
        nextUsage,
        nextDefaults,
        nextPrices,
        nextOtlp,
        nextEmbeddingConfig,
        nextHealth,
        nextSubscriptions,
      ]) => {
        setPresets(nextPresets);
        setAccounts(nextAccounts);
        setProfiles(nextProfiles);
        setGroups(nextGroups);
        setQuotas(nextQuotas);
        setUsage(nextUsage);
        setDefaults(nextDefaults);
        setPrices(nextPrices.prices);
        setPriceCurrencyState(nextPrices.currency);
        setOtlp(nextOtlp);
        setEmbeddingConfig(nextEmbeddingConfig);
        setEmbeddingConfigForm({
          max_inputs: String(nextEmbeddingConfig.max_inputs),
          max_chars_per_input: String(nextEmbeddingConfig.max_chars_per_input),
          max_total_chars: String(nextEmbeddingConfig.max_total_chars),
        });
        setHealth(nextHealth);
        setSubscriptions(nextSubscriptions);
        const entries = await Promise.all(
          nextAccounts.map(async (account) => [
            account.id,
            await listControlPlaneModels(account.id),
          ] as const)
        );
        setModels(Object.fromEntries(entries));
      })
      .catch((err) => setError(err instanceof Error ? err.message : "加载失败"));
  }, []);

  const pickPreset = (providerId: string) => {
    const preset = presets.find((item) => item.id === providerId);
    if (!preset) return;
    const defaults = modelControlPresetDefaults(preset);
    setForm((current) => ({
      ...current,
      provider: preset.id,
      name: preset.label,
      backend: defaults.backend,
      baseUrl: defaults.baseUrl,
    }));
    setShowAdd(true);
    window.setTimeout(() => {
      document.getElementById("provider-add-form")?.scrollIntoView({
        behavior: "smooth",
        block: "start",
      });
    }, 0);
  };

  const handleCreate = async () => {
    if (!form.provider || !form.name.trim() || !form.apiKey.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await createProviderAccount({
        provider: form.provider,
        name: form.name.trim(),
        backend: form.backend,
        base_url: form.baseUrl.trim() || undefined,
        api_key: form.apiKey.trim(),
        proxy_url: form.proxyUrl.trim() || undefined,
      });
      setForm(EMPTY_FORM);
      setShowAdd(false);
      await refreshAccounts();
      await refreshDefaults();
    } catch (err) {
      setError(err instanceof Error ? err.message : "添加账号失败");
    } finally {
      setBusy(false);
    }
  };

  const startEdit = (account: ProviderAccount) => {
    setEditingId(account.id);
    setEditForm({
      name: account.name,
      baseUrl: account.base_url ?? "",
      apiKey: "",
      proxyUrl: account.proxy_url ?? "",
    });
  };

  const handleSaveEdit = async (account: ProviderAccount) => {
    setBusy(true);
    setError(null);
    try {
      const updated = await updateProviderAccount(account.id, {
        name: editForm.name.trim() || account.name,
        base_url: editForm.baseUrl.trim() || undefined,
        api_key: editForm.apiKey.trim() || undefined,
        proxy_url: editForm.proxyUrl.trim() || undefined,
      });
      setAccounts((current) =>
        current.map((item) => (item.id === updated.id ? updated : item))
      );
      setEditingId(null);
      await refreshDefaults();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存账号配置失败");
    } finally {
      setBusy(false);
    }
  };

  const handleRefreshAccountQuota = async (accountId: string) => {
    setBusy(true);
    setError(null);
    try {
      await refreshProviderQuotas(accountId);
      setQuotas(await listQuotaSnapshots());
    } catch (err) {
      setError(err instanceof Error ? err.message : "读取余额失败");
    } finally {
      setBusy(false);
    }
  };

  const handleDiscover = async (accountId: string) => {
    setBusy(true);
    setError(null);
    try {
      const discovered = await discoverProviderModels(accountId);
      setModels((current) => ({ ...current, [accountId]: discovered }));
      await refreshAccounts();
      await refreshDefaults();
    } catch (err) {
      setError(err instanceof Error ? err.message : "刷新模型失败");
    } finally {
      setBusy(false);
    }
  };

  const handleToggle = async (account: ProviderAccount) => {
    const updated = await updateProviderAccount(account.id, {
      enabled: !account.enabled,
    });
    setAccounts((current) =>
      current.map((item) => (item.id === updated.id ? updated : item))
    );
    await refreshDefaults();
  };

  const handleDelete = async (accountId: string) => {
    await deleteProviderAccount(accountId);
    setAccounts((current) => current.filter((item) => item.id !== accountId));
    setModels((current) => {
      const next = { ...current };
      delete next[accountId];
      return next;
    });
    await refreshDefaults();
  };

  const handleLegacyImport = async () => {
    setBusy(true);
    setError(null);
    try {
      await importLegacyProviderConfigs();
      await refreshAccounts();
      await refreshDefaults();
    } catch (err) {
      setError(err instanceof Error ? err.message : "导入旧配置失败");
    } finally {
      setBusy(false);
    }
  };

  const handleToggleModelPurpose = async (accountId: string, model: ModelDescriptor) => {
    const nextPurpose = modelPurpose(model) === "embedding" ? "chat" : "embedding";
    setBusy(true);
    setError(null);
    try {
      const updated = await updateControlPlaneModel(model.id, { purpose: nextPurpose });
      setModels((current) => ({
        ...current,
        [accountId]: (current[accountId] ?? []).map((item) =>
          item.id === updated.id ? updated : item
        ),
      }));
      await refreshDefaults();
    } catch (err) {
      setError(err instanceof Error ? err.message : "更新模型用途失败");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveEmbeddingConfig = async () => {
    setBusy(true);
    setError(null);
    setEmbeddingConfigMessage("");
    try {
      const saved = await saveEmbeddingConfig({
        max_inputs: Number(embeddingConfigForm.max_inputs),
        max_chars_per_input: Number(embeddingConfigForm.max_chars_per_input),
        max_total_chars: Number(embeddingConfigForm.max_total_chars),
      });
      setEmbeddingConfig(saved);
      setEmbeddingConfigForm({
        max_inputs: String(saved.max_inputs),
        max_chars_per_input: String(saved.max_chars_per_input),
        max_total_chars: String(saved.max_total_chars),
      });
      setEmbeddingConfigMessage("已保存");
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存 Embedding 上限失败");
    } finally {
      setBusy(false);
    }
  };

  const handleSetDefault = async (
    purpose: "chat" | "embedding",
    selection: string
  ) => {
    setBusy(true);
    setError(null);
    try {
      if (!selection) {
        setDefaults(await clearDefaultModel(purpose));
        return;
      }
      const [accountId, ...modelParts] = selection.split("::");
      setDefaults(await setDefaultModel(purpose, accountId, modelParts.join("::")));
    } catch (err) {
      setError(err instanceof Error ? err.message : "设置默认模型失败");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveProfile = async () => {
    const name = profileName.trim();
    if (!name) return;
    const payload = {
      accounts: accounts.map((account) => ({
        id: account.id,
        provider: account.provider,
        name: account.name,
        enabled: account.enabled,
        models: (models[account.id] ?? []).map((model) => model.model_id),
      })),
    };
    try {
      const created = await saveControlPlaneProfile(name, payload);
      setProfiles((current) => [
        created,
        ...current.filter((profile) => profile.id !== created.id),
      ]);
      setProfileName("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存快照失败");
    }
  };

  const handleDeleteProfile = async (profileId: string) => {
    await deleteControlPlaneProfile(profileId);
    setProfiles((current) => current.filter((profile) => profile.id !== profileId));
  };

  const handleCreateGroup = async () => {
    const members = parseRoutingTargets(groupTargets);
    if (!groupName.trim() || members.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      const created = await createRoutingGroup({
        name: groupName.trim(),
        mode: groupMode,
        members,
        sticky: groupSticky,
      });
      setGroups((current) => [created, ...current]);
      setGroupName("");
      setGroupTargets("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建路由组失败");
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteGroup = async (groupId: string) => {
    await deleteRoutingGroup(groupId);
    setGroups((current) => current.filter((group) => group.id !== groupId));
  };

  const handleRefreshQuotas = async () => {
    setBusy(true);
    setError(null);
    try {
      const result = await refreshProviderQuotas();
      const failed = result.results.filter((item) => item.error);
      if (failed.length) {
        setError(
          failed
            .map((item) => `${item.account_name}: ${item.error}`)
            .join("；")
        );
      }
      setQuotas(await listQuotaSnapshots());
    } catch (err) {
      setError(err instanceof Error ? err.message : "自动读取配额失败");
    } finally {
      setBusy(false);
    }
  };

  const handleRecordQuota = async () => {
    const accountId = quotaAccount || accounts[0]?.id;
    if (!accountId || !quotaWindow.trim() || !quotaRemaining || !quotaLimit) return;
    setBusy(true);
    setError(null);
    try {
      const created = await recordQuotaSnapshot({
        account_id: accountId,
        window_name: quotaWindow.trim(),
        remaining: Number(quotaRemaining),
        limit_value: Number(quotaLimit),
        unit: "requests",
        reset_at: quotaReset || undefined,
      });
      setQuotas((current) => [
        created,
        ...current.filter(
          (quota) =>
            quota.account_id !== created.account_id ||
            quota.window_name !== created.window_name
        ),
      ]);
      setQuotaRemaining("");
      setQuotaLimit("");
      setQuotaReset("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "记录配额失败");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveOtlp = async () => {
    if (!otlp) return;
    setOtlpBusy(true);
    setError(null);
    try {
      setOtlp(
        await updateOtlpSettings({
          enabled: otlp.enabled,
          endpoint: otlp.endpoint ?? "",
          headers_json: otlp.headers_json ?? "",
          batch_size: otlp.batch_size,
        })
      );
      setOtlpMessage("OTLP 设置已保存");
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存 OTLP 设置失败");
    } finally {
      setOtlpBusy(false);
    }
  };

  const handleExportOtlp = async () => {
    setOtlpBusy(true);
    setError(null);
    setOtlpMessage("");
    try {
      const result = await exportUsageOtlp();
      setOtlpMessage(
        `已导出 ${result.exported} 条，${result.batches} 个批次`
      );
      setOtlp(await getOtlpSettings());
    } catch (err) {
      setError(err instanceof Error ? err.message : "OTLP 导出失败");
    } finally {
      setOtlpBusy(false);
    }
  };

  const handleSavePrice = async () => {
    if (!priceModel.trim() || !priceInput || !priceOutput) return;
    setBusy(true);
    setError(null);
    try {
      const saved = await saveModelPrice({
        model_id: priceModel.trim(),
        input_per_mtok: Number(priceInput),
        output_per_mtok: Number(priceOutput),
        cached_per_mtok: priceCached ? Number(priceCached) : null,
        reasoning_per_mtok: priceReasoning ? Number(priceReasoning) : null,
      });
      setPrices((current) => [
        saved,
        ...current.filter((price) => price.model_id !== saved.model_id),
      ]);
      setPriceModel("");
      setPriceInput("");
      setPriceOutput("");
      setPriceCached("");
      setPriceReasoning("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存模型价格失败");
    } finally {
      setBusy(false);
    }
  };

  const handleDeletePrice = async (modelId: string) => {
    try {
      await deleteModelPrice(modelId);
      setPrices((current) => current.filter((price) => price.model_id !== modelId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除模型价格失败");
    }
  };

  const handlePriceCurrency = async (currency: string) => {
    if (!/^[A-Za-z]{3}$/.test(currency)) {
      setError("币种必须是三个字母，例如 USD 或 CNY");
      return;
    }
    try {
      setPriceCurrencyState(await setPriceCurrency(currency));
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存币种失败");
    }
  };

  useEffect(() => {
    void getAppSettings().then((settings) =>
      setNaming({
        provider_in_model_names: settings.provider_in_model_names,
        bare_model_ids: settings.bare_model_ids,
        provider_first: settings.provider_first,
        model_card_details: settings.model_card_details,
      })
    );
  }, []);

  useEffect(() => {
    const apply = () => {
      setShowProviderSearch(localStorage.getItem("opentalos.showProviderSearch") !== "0");
    };
    apply();
    window.addEventListener("opentalos-settings-changed", apply);
    return () => window.removeEventListener("opentalos-settings-changed", apply);
  }, []);

  const presetGroups = useMemo(() => {
    const query = presetQuery.trim().toLowerCase();
    const visible = presets.filter(
      (preset) =>
        !query ||
        `${preset.label} ${preset.id} ${preset.backend}`.toLowerCase().includes(query)
    );
    return [
      { id: "provider", label: "供应商", items: visible.filter((item) => item.category === "provider") },
      { id: "relay", label: "中转", items: visible.filter((item) => item.category === "relay") },
      { id: "local", label: "本机", items: visible.filter((item) => item.category === "local") },
      { id: "custom", label: "自定义", items: visible.filter((item) => item.category === "custom") },
    ];
  }, [presets, presetQuery]);

  const modelPurpose = (model: ModelDescriptor): "chat" | "embedding" =>
    model.purpose ?? (model.protocol === "openai-embedding" ? "embedding" : "chat");
  const allModelOptions = accounts.flatMap((account) =>
    account.enabled
      ? (models[account.id] ?? []).map((model) => ({
          key: `${account.id}::${model.model_id}`,
          label: `${account.name} · ${model.model_id}`,
          purpose: modelPurpose(model),
        }))
      : []
  );
  const defaultModelOptions = allModelOptions.filter((option) => option.purpose === "chat");
  const embeddingModelOptions = allModelOptions.filter((option) => option.purpose === "embedding");
  const chatDefaultValue =
    defaults?.chat?.selection === "manual"
      ? `${defaults.chat.account_id}::${defaults.chat.model_id}`
      : "";
  const embeddingDefaultValue = defaults?.embedding
    ? `${defaults.embedding.account_id}::${defaults.embedding.model_id}`
    : "";

  return (
    <section className="mb-8 border-b border-border pb-8">
      <div className="mb-4 flex items-start justify-between gap-4">
        <div>
          <h2 className="text-base font-semibold">模型控制面</h2>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => { setForm({ ...EMPTY_FORM, backend: "openai-compatible" }); setShowAdd(true); }}
            className="rounded-lg bg-accent px-3 py-1.5 text-xs font-medium text-white"
          >
            添加自定义
          </button>
          <button
            type="button"
            onClick={() => void handleLegacyImport()}
            disabled={busy}
            className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar disabled:opacity-50"
          >
            导入旧配置
          </button>
        </div>
      </div>

      <div className="mb-5 rounded-lg border border-border bg-sidebar px-3 py-2 font-mono text-xs">
        <div className="text-text-secondary">Gateway endpoints</div>
        <div className="mt-1 select-all text-text">{GATEWAY_URL}/v1</div>
        <div className="mt-1 text-text-secondary">
          /chat/completions · /responses · /messages · /v1beta/models/...
        </div>
      </div>

      <div className="mb-4 flex flex-wrap items-center gap-2">
        {showProviderSearch && (
          <input
            value={presetQuery}
            onChange={(event) => setPresetQuery(event.target.value)}
            placeholder="搜索供应商、地址或协议"
            className="min-w-0 flex-1 rounded-lg border border-border px-3 py-2 text-sm"
          />
        )}
        <Link href="/providers/import" className="rounded-lg border border-border px-3 py-2 text-xs hover:bg-sidebar">
          导入 Provider
        </Link>
      </div>

      <div className="mb-5 space-y-4">
        {presetGroups.map((group) =>
          group.items.length ? (
            <div key={group.id}>
              <h3 className="mb-2 text-xs font-medium text-text-secondary">{group.label}</h3>
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                {group.items.map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => pickPreset(preset.id)}
                    className={`flex items-center justify-between rounded-lg border px-3 py-2 text-left text-sm ${
                      form.provider === preset.id
                        ? "border-accent bg-sidebar"
                        : "border-border hover:bg-sidebar"
                    }`}
                  >
                    <span className="flex min-w-0 items-center gap-2">
                      <ProviderIcon provider={preset.id} size={22} />
                      <span className="truncate font-medium">{preset.label}</span>
                    </span>
                    <span className="ml-2 shrink-0 text-[10px] text-text-secondary">{preset.category}</span>
                  </button>
                ))}
              </div>
            </div>
          ) : null
        )}
      </div>

      {showAdd && (
      <div id="provider-add-form" className="mb-5 scroll-mt-4 rounded-xl border border-border bg-surface p-4">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="text-sm font-medium">添加 Provider</h3>
          <button type="button" onClick={() => setShowAdd(false)} className="text-xs text-text-secondary hover:text-text">取消</button>
        </div>
        <div className="grid gap-2 md:grid-cols-2">
        <input
          value={form.name}
          onChange={(event) => setForm({ ...form, name: event.target.value })}
          placeholder="账号名称"
          className="rounded-lg border border-border px-3 py-1.5 text-sm"
        />
        <select
          value={form.provider}
          onChange={(event) => pickPreset(event.target.value)}
          className="rounded-lg border border-border px-3 py-1.5 text-sm"
        >
          <option value="">选择 Provider</option>
          {presets.map((preset) => (
            <option key={preset.id} value={preset.id}>
              {preset.label}
            </option>
          ))}
        </select>
        <input
          value={form.baseUrl}
          onChange={(event) => setForm({ ...form, baseUrl: event.target.value })}
          placeholder="Base URL"
          className="rounded-lg border border-border px-3 py-1.5 text-sm"
        />
        <input
          value={form.apiKey}
          onChange={(event) => setForm({ ...form, apiKey: event.target.value })}
          type="password"
          placeholder="API Key"
          className="rounded-lg border border-border px-3 py-1.5 text-sm"
        />
        <input
          value={form.proxyUrl}
          onChange={(event) => setForm({ ...form, proxyUrl: event.target.value })}
          placeholder="账号代理（可选，http:// 或 socks5://）"
          className="rounded-lg border border-border px-3 py-1.5 text-sm md:col-span-2"
        />
        <button
          type="button"
          disabled={busy || !form.provider || !form.name.trim() || !form.apiKey.trim()}
          onClick={() => void handleCreate()}
          className="rounded-lg bg-text px-4 py-2 text-sm font-medium text-white disabled:opacity-50 md:col-span-2"
        >
          {busy ? "处理中…" : "添加账号"}
        </button>
        </div>
      </div>
      )}

      {error && <p className="mb-3 text-xs text-red-500">{error}</p>}

      <div className="mb-5 rounded-lg border border-border bg-sidebar/60 px-3 py-3">
        <h3 className="mb-2 text-sm font-medium">默认模型</h3>
        <div className="grid gap-3 md:grid-cols-2">
          <label className="text-xs text-text-secondary">
            <span>聊天模型</span>
            <select
              aria-label="聊天默认模型"
              value={chatDefaultValue}
              disabled={busy || !defaults}
              onChange={(event) => void handleSetDefault("chat", event.target.value)}
              className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-text disabled:opacity-50"
            >
              <option value="">
                {defaults?.chat
                  ? `自动选择（当前 ${defaults.chat.account_name} · ${defaults.chat.model_id}）`
                  : "自动选择"}
              </option>
              {defaultModelOptions.map((option) => (
                <option key={option.key} value={option.key}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs text-text-secondary">
            <span>Embedding 模型</span>
            <select
              aria-label="Embedding 默认模型"
              value={embeddingDefaultValue}
              disabled={busy || !defaults}
              onChange={(event) => void handleSetDefault("embedding", event.target.value)}
              className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-text disabled:opacity-50"
            >
              <option value="">未选择</option>
              {embeddingModelOptions.map((option) => (
                <option key={option.key} value={option.key}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
        </div>
      </div>

      <div className="mb-5 rounded-lg border border-border bg-sidebar/60 px-3 py-3">
        <h3 className="mb-2 text-sm font-medium">Embedding 全局上限</h3>
        <div className="grid gap-2 md:grid-cols-3">
          <label className="text-xs text-text-secondary">
            <span>最大输入条数</span>
            <input
              aria-label="最大输入条数"
              type="number"
              value={embeddingConfigForm.max_inputs}
              onChange={(event) => setEmbeddingConfigForm({ ...embeddingConfigForm, max_inputs: event.target.value })}
              className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-1.5 text-sm"
            />
          </label>
          <label className="text-xs text-text-secondary">
            <span>单条最大字符</span>
            <input
              aria-label="单条最大字符"
              type="number"
              value={embeddingConfigForm.max_chars_per_input}
              onChange={(event) => setEmbeddingConfigForm({ ...embeddingConfigForm, max_chars_per_input: event.target.value })}
              className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-1.5 text-sm"
            />
          </label>
          <label className="text-xs text-text-secondary">
            <span>合计最大字符</span>
            <input
              aria-label="合计最大字符"
              type="number"
              value={embeddingConfigForm.max_total_chars}
              onChange={(event) => setEmbeddingConfigForm({ ...embeddingConfigForm, max_total_chars: event.target.value })}
              className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-1.5 text-sm"
            />
          </label>
        </div>
        <div className="mt-2 flex items-center gap-2">
          <button
            type="button"
            disabled={busy || !embeddingConfig}
            onClick={() => void handleSaveEmbeddingConfig()}
            className="rounded-lg bg-text px-3 py-1.5 text-xs text-white disabled:opacity-50"
          >
            保存 Embedding 上限
          </button>
          {embeddingConfigMessage && <span className="text-xs text-emerald-600">{embeddingConfigMessage}</span>}
        </div>
      </div>

      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-sm font-medium">订阅账号</h3>
        <Link href="/subscriptions" className="text-xs text-accent hover:underline">
          管理订阅池
        </Link>
      </div>
      {subscriptions.length === 0 ? (
        <p className="mb-5 text-sm text-text-secondary">还没有订阅账号。</p>
      ) : (
        <div className="mb-6 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
          {subscriptions.map((account) => (
            <div key={account.id} className="rounded-xl border border-border bg-surface p-3">
              <div className="flex items-start gap-3">
                <ProviderIcon provider={account.provider} size={34} />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium">{account.name}</p>
                  <p className="text-xs text-text-secondary">{account.provider}</p>
                </div>
                <span className={account.signed_in ? "text-xs text-emerald-600" : "text-xs text-text-secondary"}>
                  {account.signed_in ? "已登录" : "未登录"}
                </span>
              </div>
              <div className="mt-3 flex flex-wrap gap-1 text-[11px] text-text-secondary">
                <span className="rounded-full bg-sidebar px-2 py-0.5">订阅</span>
                <span className="rounded-full bg-sidebar px-2 py-0.5">{account.models.length} 模型</span>
              </div>
              <div className="mt-2 flex flex-wrap gap-1">
                {account.models.slice(0, 5).map((model) => (
                  <span key={model} className="rounded border border-border px-1.5 py-0.5 text-[10px] text-text-secondary">{model}</span>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="mb-3 flex items-center justify-between">
        <div>
          <h3 className="text-sm font-medium">API Key 账号</h3>
          <p className="text-xs text-text-secondary">{accounts.length} 个账号 · {accounts.filter((item) => item.enabled).length} 个启用</p>
        </div>
      </div>
      {accounts.length === 0 ? (
        <p className="text-sm text-text-secondary">还没有 API Key 账号。</p>
      ) : (
        <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
          {accounts.map((account) => {
            const healthRow = health.find(
              (item) => item.provider === account.provider && item.account_name === account.name
            );
            const recentLabel = healthRow
              ? `最近使用 ${healthRow.last_used_at.slice(0, 16).replace("T", " ")}`
              : "未使用";
            const trend = healthRow?.days ?? [];
            const accountQuotas = quotas.filter((item) => item.account_id === account.id);
            const exhausted = accountQuotas.some((item) => item.remaining <= 0);
            const defaultModel =
              defaults?.chat?.account_id === account.id ? defaults.chat.model_id : null;
            return (
              <div key={account.id} className="rounded-xl border border-border bg-surface p-3">
                <div className="flex items-start gap-3">
                  <ProviderIcon provider={account.provider} size={34} />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">{account.name}</p>
                    <p className="truncate text-xs text-text-secondary">{account.provider} · {account.api_key_masked}</p>
                  </div>
                  <button type="button" onClick={() => void handleDelete(account.id)} aria-label={`删除账号：${account.name}`} className="text-text-secondary hover:text-red-500">
                    <TrashIcon width={14} height={14} />
                  </button>
                </div>
                <div className="mt-2 flex flex-wrap gap-1 text-[11px]">
                  <span className="rounded-full bg-sidebar px-2 py-0.5 text-text-secondary">{account.model_count} 模型</span>
                  {!account.enabled && <span className="rounded-full bg-red-50 px-2 py-0.5 text-red-600">已停用</span>}
                  {exhausted && <span className="rounded-full bg-amber-50 px-2 py-0.5 text-amber-700">已耗尽</span>}
                  <span className={`rounded-full px-2 py-0.5 ${healthRow ? "bg-emerald-50 text-emerald-700" : "bg-sidebar text-text-secondary"}`}>
                    {recentLabel}
                  </span>
                </div>
                {trend.length > 0 && (
                  <div className="mt-2 flex items-center gap-2 text-[10px] text-text-secondary">
                    <span className="whitespace-nowrap">近 7 天 {formatCompact(trend.reduce((sum, item) => sum + item.total_tokens, 0))}</span>
                    <UsageSparkline days={trend} />
                  </div>
                )}
                <label className="mt-2 block text-xs text-text-secondary">
                  默认模型
                  <select
                    value={defaultModel ? `${account.id}::${defaultModel}` : ""}
                    disabled={busy || !account.enabled || (models[account.id] ?? []).length === 0}
                    onChange={(event) => void handleSetDefault("chat", event.target.value)}
                    className="mt-1 w-full rounded-md border border-border bg-surface px-2 py-1 text-xs text-text disabled:opacity-50"
                  >
                    <option value="">自动选择</option>
                    {(models[account.id] ?? [])
                      .filter((model) => modelPurpose(model) === "chat")
                      .map((model) => (
                      <option key={model.id} value={`${account.id}::${model.model_id}`}>
                        {displayModelName(account.provider, model.model_id, naming)}
                      </option>
                    ))}
                  </select>
                </label>
                <div className="mt-1 space-y-0.5 text-xs text-text-secondary">
                  {accountQuotas.length ? (
                    accountQuotas.slice(0, 3).map((quota) => (
                      <div key={quota.id} className="flex justify-between gap-2">
                        <span>{quotaWindowLabel(quota.window_name)}</span>
                        <span className="tabular-nums">
                          {quota.window_name.startsWith("balance")
                            ? `${quota.remaining} ${quota.unit}`
                            : `${quota.remaining}/${quota.limit_value} ${quota.unit}`}
                        </span>
                      </div>
                    ))
                  ) : (
                    <p>余额：未记录</p>
                  )}
                </div>
                <div className="mt-2 flex flex-wrap gap-1">
                  {(models[account.id] ?? [])
                    .slice(0, naming.model_card_details === "compact" ? 3 : 6)
                    .map((model) => (
                    <span key={model.id} className="inline-flex items-center gap-1 rounded border border-border px-1.5 py-0.5 text-[10px] text-text-secondary">
                      {displayModelName(account.provider, model.model_id, naming)}
                      <span className="rounded bg-sidebar px-1">{modelPurpose(model) === "embedding" ? "Embedding" : "Chat"}</span>
                      <button
                        type="button"
                        disabled={busy}
                        aria-label={`切换模型用途：${model.model_id}`}
                        title="切换模型用途"
                        onClick={() => void handleToggleModelPurpose(account.id, model)}
                        className="underline disabled:opacity-40"
                      >
                        {modelPurpose(model) === "embedding" ? "改为 Chat" : "改为 Embedding"}
                      </button>
                    </span>
                  ))}
                </div>
                <div className="mt-3 flex flex-wrap gap-2">
                  <button type="button" onClick={() => startEdit(account)} className="rounded-md border border-border px-2 py-1 text-xs hover:bg-sidebar">配置</button>
                  <button type="button" onClick={() => void handleRefreshAccountQuota(account.id)} disabled={busy} className="rounded-md border border-border px-2 py-1 text-xs hover:bg-sidebar disabled:opacity-50">刷新余额</button>
                  <button type="button" onClick={() => void handleDiscover(account.id)} disabled={busy} className="rounded-md border border-border px-2 py-1 text-xs hover:bg-sidebar disabled:opacity-50">刷新模型</button>
                  <button type="button" onClick={() => void handleToggle(account)} className="rounded-md border border-border px-2 py-1 text-xs hover:bg-sidebar">{account.enabled ? "停用" : "启用"}</button>
                </div>
                {editingId === account.id && (
                  <div className="mt-3 space-y-2 rounded-lg border border-border bg-sidebar p-2">
                    <input value={editForm.name} onChange={(event) => setEditForm({ ...editForm, name: event.target.value })} placeholder="账号名称" className="w-full rounded-md border border-border px-2 py-1 text-xs" />
                    <input value={editForm.baseUrl} onChange={(event) => setEditForm({ ...editForm, baseUrl: event.target.value })} placeholder="Base URL" className="w-full rounded-md border border-border px-2 py-1 text-xs" />
                    <input value={editForm.apiKey} onChange={(event) => setEditForm({ ...editForm, apiKey: event.target.value })} type="password" placeholder="新 API Key（留空不修改）" className="w-full rounded-md border border-border px-2 py-1 text-xs" />
                    <input value={editForm.proxyUrl} onChange={(event) => setEditForm({ ...editForm, proxyUrl: event.target.value })} placeholder="代理 URL（可选）" className="w-full rounded-md border border-border px-2 py-1 text-xs" />
                    <div className="flex gap-2">
                      <button type="button" disabled={busy} onClick={() => void handleSaveEdit(account)} className="rounded-md bg-text px-2 py-1 text-xs text-white disabled:opacity-50">保存</button>
                      <button type="button" onClick={() => setEditingId(null)} className="rounded-md border border-border px-2 py-1 text-xs">取消</button>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      <details className="mt-6 border-t border-border pt-4">
        <summary className="cursor-pointer text-sm font-medium">高级设置：路由、配额、价格、OTLP、快照</summary>
        <div className="mt-4 space-y-6">
      <div>
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-sm font-medium">路由组</h3>
          <span className="text-xs text-text-secondary">
            {usage ? `${usage.requests} requests · ${usage.total_tokens} tokens` : ""}
          </span>
        </div>
        <div className="grid gap-2 md:grid-cols-2">
          <input
            value={groupName}
            onChange={(event) => setGroupName(event.target.value)}
            placeholder="路由组名称"
            className="rounded-lg border border-border px-3 py-1.5 text-sm"
          />
          <select
            value={groupMode}
            onChange={(event) => setGroupMode(event.target.value as RoutingMode)}
            className="rounded-lg border border-border px-3 py-1.5 text-sm"
          >
            <option value="order">order</option>
            <option value="rotate">rotate</option>
            <option value="usage">usage</option>
            <option value="smart">smart</option>
            <option value="pace">pace</option>
            <option value="weight">weight</option>
          </select>
          <textarea
            value={groupTargets}
            onChange={(event) => setGroupTargets(event.target.value)}
            placeholder={"模型或嵌套组，每行一个\nexample: openai/gpt-4o\ngroup/backup"}
            className="min-h-20 rounded-lg border border-border px-3 py-1.5 font-mono text-xs md:col-span-2"
          />
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={groupSticky}
              onChange={(event) => setGroupSticky(event.target.checked)}
            />
            会话粘性
          </label>
          <button
            type="button"
            onClick={() => void handleCreateGroup()}
            disabled={busy || !groupName.trim() || !groupTargets.trim()}
            className="rounded-lg bg-text px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            创建路由组
          </button>
        </div>
        {groups.length > 0 && (
          <div className="mt-2 space-y-2">
            {groups.map((group) => (
              <div
                key={group.id}
                className="flex flex-wrap items-center gap-2 rounded-lg border border-border px-3 py-2 text-sm"
              >
                <span className="font-medium">{group.name}</span>
                <span className="text-xs text-text-secondary">
                  {group.mode} · {group.sticky ? "sticky" : "turn"}
                </span>
                <span className="flex-1" />
                <span className="font-mono text-xs text-text-secondary">
                  {group.members.map((member) => member.target).join(" → ")}
                </span>
                <button
                  type="button"
                  onClick={() => void handleDeleteGroup(group.id)}
                  aria-label={`删除路由组：${group.name}`}
                  className="text-text-secondary hover:text-red-500"
                >
                  <TrashIcon width={14} height={14} />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="mt-6">
        <h3 className="mb-2 text-sm font-medium">配额快照</h3>
        <div className="grid gap-2 md:grid-cols-5">
          <select
            value={quotaAccount || accounts[0]?.id || ""}
            onChange={(event) => setQuotaAccount(event.target.value)}
            className="rounded-lg border border-border px-3 py-1.5 text-sm md:col-span-2"
          >
            {accounts.map((account) => (
              <option key={account.id} value={account.id}>
                {account.name}
              </option>
            ))}
          </select>
          <input
            value={quotaWindow}
            onChange={(event) => setQuotaWindow(event.target.value)}
            placeholder="窗口"
            className="rounded-lg border border-border px-3 py-1.5 text-sm"
          />
          <input
            value={quotaRemaining}
            onChange={(event) => setQuotaRemaining(event.target.value)}
            type="number"
            min="0"
            placeholder="剩余"
            className="rounded-lg border border-border px-3 py-1.5 text-sm"
          />
          <input
            value={quotaLimit}
            onChange={(event) => setQuotaLimit(event.target.value)}
            type="number"
            min="1"
            placeholder="总量"
            className="rounded-lg border border-border px-3 py-1.5 text-sm"
          />
          <input
            value={quotaReset}
            onChange={(event) => setQuotaReset(event.target.value)}
            type="datetime-local"
            className="rounded-lg border border-border px-3 py-1.5 text-sm md:col-span-3"
          />
          <button
            type="button"
            onClick={() => void handleRecordQuota()}
            disabled={busy || !accounts.length || !quotaRemaining || !quotaLimit}
            className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar disabled:opacity-50 md:col-span-2"
          >
            记录配额
          </button>
          <button
            type="button"
            onClick={() => void handleRefreshQuotas()}
            disabled={busy || !accounts.length}
            className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar disabled:opacity-50 md:col-span-2"
          >
            自动读取配额/余额
          </button>
        </div>
        {quotas.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-2">
            {quotas.map((quota) => {
              const account = accounts.find((item) => item.id === quota.account_id);
              return (
                <span
                  key={quota.id}
                  className="rounded-lg border border-border px-2 py-1 text-xs text-text-secondary"
                >
                  {account?.name ?? quota.account_id} · {quota.window_name} ·{" "}
                  {quota.remaining}/{quota.limit_value} {quota.unit}
                </span>
              );
            })}
          </div>
        )}
      </div>

      <div className="mt-6 border-t border-border pt-5">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-medium">模型价格与币种</h3>
          <label className="flex items-center gap-2 text-xs text-text-secondary">
            币种
            <input
              defaultValue={priceCurrency}
              onBlur={(event) => void handlePriceCurrency(event.target.value)}
              className="w-20 rounded-lg border border-border px-2 py-1 text-xs"
              maxLength={3}
            />
          </label>
        </div>
        <p className="mb-3 text-xs text-text-secondary">
          每百万 token 的价格。Gateway 与用量页按这里的价格和币种计算。
        </p>
        <div className="grid gap-2 md:grid-cols-5">
          <input
            value={priceModel}
            onChange={(event) => setPriceModel(event.target.value)}
            placeholder="模型 ID"
            className="rounded-lg border border-border px-3 py-1.5 text-sm md:col-span-2"
          />
          <input
            value={priceInput}
            onChange={(event) => setPriceInput(event.target.value)}
            type="number"
            min="0"
            step="0.0001"
            placeholder="输入 / Mtok"
            className="rounded-lg border border-border px-3 py-1.5 text-sm"
          />
          <input
            value={priceOutput}
            onChange={(event) => setPriceOutput(event.target.value)}
            type="number"
            min="0"
            step="0.0001"
            placeholder="输出 / Mtok"
            className="rounded-lg border border-border px-3 py-1.5 text-sm"
          />
          <button
            type="button"
            onClick={() => void handleSavePrice()}
            disabled={busy || !priceModel.trim() || !priceInput || !priceOutput}
            className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar disabled:opacity-50"
          >
            保存价格
          </button>
          <input
            value={priceCached}
            onChange={(event) => setPriceCached(event.target.value)}
            type="number"
            min="0"
            step="0.0001"
            placeholder="缓存读取 / Mtok（可选）"
            className="rounded-lg border border-border px-3 py-1.5 text-sm md:col-span-2"
          />
          <input
            value={priceReasoning}
            onChange={(event) => setPriceReasoning(event.target.value)}
            type="number"
            min="0"
            step="0.0001"
            placeholder="推理 token / Mtok（可选）"
            className="rounded-lg border border-border px-3 py-1.5 text-sm md:col-span-2"
          />
        </div>
        {prices.length > 0 && (
          <div className="mt-3 divide-y divide-border border-y border-border text-xs">
            {prices.map((price) => (
              <div key={price.model_id} className="flex flex-wrap items-center gap-2 py-2">
                <span className="min-w-0 flex-1 truncate font-mono">{price.model_id}</span>
                <span className="text-text-secondary">
                  输入 {price.input_per_mtok} · 输出 {price.output_per_mtok}
                </span>
                <button
                  type="button"
                  aria-label={`删除模型价格 ${price.model_id}`}
                  onClick={() => void handleDeletePrice(price.model_id)}
                  className="p-1 text-text-secondary hover:text-red-500"
                >
                  <TrashIcon width={13} height={13} />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="mt-6 border-t border-border pt-5">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-medium">OTLP 用量导出</h3>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => void handleSaveOtlp()}
              disabled={otlpBusy || !otlp}
              className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar disabled:opacity-50"
            >
              保存设置
            </button>
            <button
              type="button"
              onClick={() => void handleExportOtlp()}
              disabled={otlpBusy || !otlp?.endpoint}
              className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar disabled:opacity-50"
            >
              立即导出
            </button>
          </div>
        </div>
        <p className="mb-3 text-xs text-text-secondary">
          只导出请求元数据、Token、成本和状态；不会导出提示词、响应、错误或凭证。
        </p>
        {otlp && (
          <div className="grid gap-2 md:grid-cols-4">
            <label className="flex items-center gap-2 rounded-lg border border-border px-3 py-1.5 text-sm">
              <input
                type="checkbox"
                checked={otlp.enabled}
                onChange={(event) =>
                  setOtlp({ ...otlp, enabled: event.target.checked })
                }
              />
              启用后台导出
            </label>
            <input
              value={otlp.endpoint ?? ""}
              onChange={(event) => setOtlp({ ...otlp, endpoint: event.target.value })}
              placeholder="https://collector/v1/logs"
              className="rounded-lg border border-border px-3 py-1.5 text-sm md:col-span-2"
            />
            <input
              value={otlp.batch_size}
              onChange={(event) =>
                setOtlp({ ...otlp, batch_size: Number(event.target.value) })
              }
              type="number"
              min="1"
              max="1000"
              placeholder="批量大小"
              className="rounded-lg border border-border px-3 py-1.5 text-sm"
            />
            <textarea
              value={otlp.headers_json ?? ""}
              onChange={(event) =>
                setOtlp({ ...otlp, headers_json: event.target.value })
              }
              placeholder='请求头 JSON，例如 {"Authorization":"Bearer ..."}'
              rows={2}
              className="rounded-lg border border-border px-3 py-1.5 text-sm md:col-span-3"
            />
            <div className="flex items-end text-xs text-text-secondary">
              {otlp.last_export_at ? `上次导出：${otlp.last_export_at}` : "尚未导出"}
            </div>
          </div>
        )}
        {otlpMessage && <p className="mt-2 text-xs text-text-secondary">{otlpMessage}</p>}
      </div>

      <div className="mt-6">
        <h3 className="mb-2 text-sm font-medium">控制面快照</h3>
        <div className="flex gap-2">
          <input
            value={profileName}
            onChange={(event) => setProfileName(event.target.value)}
            placeholder="快照名称"
            className="min-w-0 flex-1 rounded-lg border border-border px-3 py-1.5 text-sm"
          />
          <button
            type="button"
            onClick={() => void handleSaveProfile()}
            disabled={!profileName.trim()}
            className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar disabled:opacity-50"
          >
            保存
          </button>
        </div>
        {profiles.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-2">
            {profiles.map((profile) => (
              <span
                key={profile.id}
                className="inline-flex items-center gap-1 rounded-lg border border-border px-2 py-1 text-xs"
              >
                {profile.name}
                <button
                  type="button"
                  aria-label={`删除快照：${profile.name}`}
                  onClick={() => void handleDeleteProfile(profile.id)}
                  className="text-text-secondary hover:text-red-500"
                >
                  ×
                </button>
              </span>
            ))}
          </div>
        )}
      </div>
        </div>
      </details>
    </section>
  );
}

function quotaWindowLabel(name: string): string {
  const value = name.toLowerCase();
  if (value.startsWith("balance")) return "余额";
  if (value.includes("5h") || value.includes("hour") || value.includes("session")) return "5 小时";
  if (value.includes("week") || value.includes("7d") || value.includes("周")) return "本周";
  if (value.includes("month") || value.includes("30d") || value.includes("月")) return "本月";
  return name;
}


function formatCompact(value: number): string {
  return compactNumber(value);
}

function UsageSparkline({
  days,
}: {
  days: Array<{ day: string; total_tokens: number }>;
}) {
  const values = days.map((item) => item.total_tokens);
  const max = Math.max(...values, 1);
  const width = 72;
  const height = 18;
  const points = values
    .map((value, index) => {
      const x = values.length === 1 ? width / 2 : (index / (values.length - 1)) * width;
      const y = height - 2 - (value / max) * (height - 4);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      aria-label="最近 7 天 Token 趋势"
      className="shrink-0 text-text-secondary/70"
    >
      <polyline
        points={points}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
