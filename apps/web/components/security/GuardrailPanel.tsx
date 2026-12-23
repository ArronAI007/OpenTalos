"use client";

import { useCallback, useEffect, useState } from "react";

import { getPrincipal, type BillingPrincipal } from "@/lib/billing-api";
import {
  applyTemplate,
  createPolicy,
  createRule,
  deletePolicy,
  deleteRule,
  getGuardrailConfig,
  getProvider,
  getTemplate,
  guardrailEventsExportUrl,
  listGuardrailEvents,
  listPolicies,
  saveGuardrailConfig,
  saveProvider,
  saveTemplate,
  testGuardrail,
  type GuardrailEvent,
  type GuardrailPlatformConfig,
  type GuardrailPolicy,
  type GuardrailProviderConfig,
  type GuardrailTestResponse,
} from "@/lib/guardrails-api";

const CATEGORIES = [
  "hate", "harassment", "sexual", "violence", "self_harm", "illegal",
  "credentials", "sensitive_data", "prompt_injection", "custom",
];

export function GuardrailPanel() {
  const [principal, setPrincipal] = useState<BillingPrincipal | null>(null);
  const [policies, setPolicies] = useState<GuardrailPolicy[]>([]);
  const [provider, setProvider] = useState<GuardrailProviderConfig | null>(null);
  const [events, setEvents] = useState<GuardrailEvent[]>([]);
  const [eventSummary, setEventSummary] = useState<Record<string, Record<string, number>>>({});
  const [platformConfig, setPlatformConfig] = useState<GuardrailPlatformConfig | null>(null);
  const [templateText, setTemplateText] = useState("");
  const [policyName, setPolicyName] = useState("");
  const [policyStage, setPolicyStage] = useState("both");
  const [scopeModels, setScopeModels] = useState("");
  const [failMode, setFailMode] = useState("fail_closed");
  const [bufferChars, setBufferChars] = useState("512");
  const [rulePolicyId, setRulePolicyId] = useState("");
  const [ruleName, setRuleName] = useState("");
  const [ruleCategory, setRuleCategory] = useState("prompt_injection");
  const [ruleType, setRuleType] = useState("builtin");
  const [ruleAction, setRuleAction] = useState("block");
  const [ruleStage, setRuleStage] = useState("both");
  const [rulePatterns, setRulePatterns] = useState("");
  const [ruleThreshold, setRuleThreshold] = useState("");
  const [rulePriority, setRulePriority] = useState("100");
  const [providerName, setProviderName] = useState("");
  const [providerType, setProviderType] = useState("http");
  const [providerEndpoint, setProviderEndpoint] = useState("");
  const [providerPlugin, setProviderPlugin] = useState("");
  const [providerCredential, setProviderCredential] = useState("");
  const [providerTimeout, setProviderTimeout] = useState("5");
  const [providerConfidence, setProviderConfidence] = useState("0.5");
  const [providerEnabled, setProviderEnabled] = useState(false);
  const [outboundAck, setOutboundAck] = useState(false);
  const [sendRaw, setSendRaw] = useState(false);
  const [confirmRaw, setConfirmRaw] = useState(false);
  const [testText, setTestText] = useState("");
  const [testStage, setTestStage] = useState("request");
  const [testModel, setTestModel] = useState("");
  const [testUseProvider, setTestUseProvider] = useState(false);
  const [testResult, setTestResult] = useState<GuardrailTestResponse | null>(null);
  const [eventCategory, setEventCategory] = useState("");
  const [eventAction, setEventAction] = useState("");
  const [eventStage, setEventStage] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const isPlatformAdmin = Boolean(principal?.platform_admin);
  const canManage = Boolean(
    principal && (principal.local || isPlatformAdmin || principal.role === "owner" || principal.role === "admin")
  );

  const refresh = useCallback(async () => {
    const principalResult = await getPrincipal().catch(() => null);
    setPrincipal(principalResult);
    const [policyList, providerResult, eventResult] = await Promise.all([
      listPolicies(),
      getProvider().catch(() => null),
      listGuardrailEvents({
        category: eventCategory || undefined,
        action: eventAction || undefined,
        stage: eventStage || undefined,
        limit: 50,
      }).catch(() => ({ tenant_id: "", events: [], total: 0, summary: { by_category: {}, by_action: {}, by_stage: {}, by_result: {} } })),
    ]);
    setPolicies(policyList);
    setProvider(providerResult);
    setEvents(eventResult.events);
    setEventSummary(eventResult.summary as unknown as Record<string, Record<string, number>>);
    if (principalResult?.platform_admin) {
      const [configResult, template] = await Promise.all([
        getGuardrailConfig(),
        getTemplate().catch(() => null),
      ]);
      setPlatformConfig(configResult);
      if (template) setTemplateText(JSON.stringify({ ...template, rules: template.rules }, null, 2));
    }
  }, [eventAction, eventCategory, eventStage]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setLoading(true);
    void refresh()
      .catch((error) => setMessage(error instanceof Error ? error.message : "加载失败"))
      .finally(() => setLoading(false));
  }, [refresh]);

  useEffect(() => {
    if (provider && !providerName) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setProviderName(provider.provider_name ?? "");
      setProviderType(provider.provider_type ?? "http");
      setProviderEndpoint(provider.endpoint ?? "");
      setProviderPlugin(provider.plugin_id ?? "");
      setProviderTimeout(String(provider.timeout_seconds ?? 5));
      setProviderConfidence(String(provider.confidence_threshold ?? 0.5));
      setProviderEnabled(Boolean(provider.enabled));
      setOutboundAck(Boolean(provider.outbound_ack));
      setSendRaw(Boolean(provider.send_raw_content));
    }
  }, [provider, providerName]);

  const createPolicyClick = async () => {
    setMessage(null);
    try {
      await createPolicy({
        name: policyName,
        stage: policyStage,
        scope_models: scopeModels.split(",").map((item) => item.trim()).filter(Boolean),
        fail_mode: failMode,
        stream_buffer_chars: Number(bufferChars),
      });
      setPolicyName("");
      await refresh();
      setMessage("策略已创建");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "创建失败");
    }
  };

  const createRuleClick = async () => {
    setMessage(null);
    if (!rulePolicyId) {
      setMessage("请先选择策略");
      return;
    }
    try {
      const patterns = rulePatterns
        .split(/[,\n]/)
        .map((item) => item.trim())
        .filter(Boolean);
      const payload: Record<string, unknown> = {
        name: ruleName,
        category: ruleCategory,
        match_type: ruleType,
        action: ruleAction,
        stage: ruleStage,
        patterns,
        priority: Number(rulePriority),
      };
      if (ruleType === "provider") {
        payload.threshold = Number(ruleThreshold || 0.5);
      }
      await createRule(rulePolicyId, payload);
      setRuleName("");
      setRulePatterns("");
      await refresh();
      setMessage("规则已创建");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "创建规则失败");
    }
  };

  const saveProviderClick = async () => {
    setMessage(null);
    try {
      const payload: Record<string, unknown> = {
        provider_name: providerName,
        provider_type: providerType,
        enabled: providerEnabled,
        outbound_ack: outboundAck,
        timeout_seconds: Number(providerTimeout),
        confidence_threshold: Number(providerConfidence),
        send_raw_content: sendRaw,
      };
      if (providerType === "http") payload.endpoint = providerEndpoint;
      if (providerType === "plugin") payload.plugin_id = providerPlugin;
      if (providerCredential) payload.credential = providerCredential;
      if (sendRaw) payload.confirm_send_raw = confirmRaw;
      await saveProvider(payload);
      setProviderCredential("");
      setConfirmRaw(false);
      await refresh();
      setMessage("提供方已保存");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "保存失败");
    }
  };

  const runTest = async () => {
    setMessage(null);
    try {
      const result = await testGuardrail({
        text: testText,
        stage: testStage,
        model: testModel || null,
        use_provider: testUseProvider,
      });
      setTestResult(result);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "测试失败");
    }
  };

  const saveTemplateClick = async () => {
    setMessage(null);
    try {
      let parsed: Record<string, unknown>;
      try {
        parsed = JSON.parse(templateText) as Record<string, unknown>;
      } catch {
        throw new Error("模板必须是合法 JSON");
      }
      const omit = (record: Record<string, unknown>, keys: string[]) =>
        Object.fromEntries(Object.entries(record).filter(([key]) => !keys.includes(key)));
      const rules = Array.isArray(parsed.rules)
        ? (parsed.rules as Array<Record<string, unknown>>).map((rule) =>
            omit(rule, ["id", "policy_id", "tenant_id"]))
        : [];
      const policyFields = omit(parsed, ["id", "tenant_id", "is_template"]);
      await saveTemplate({ ...policyFields, rules });
      await refresh();
      setMessage("平台模板已保存");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "保存模板失败");
    }
  };

  const savePlatformConfig = async () => {
    if (!platformConfig) return;
    setMessage(null);
    try {
      await saveGuardrailConfig(platformConfig);
      await refresh();
      setMessage("平台配置已保存");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "保存配置失败");
    }
  };

  if (loading && !policies.length) return <p className="text-xs text-text-secondary">加载中…</p>;

  return (
    <div className="space-y-5 text-xs">
      {message && <p className="rounded border border-amber-300 bg-amber-50 px-2 py-1 text-amber-800">{message}</p>}

      <section className="space-y-2 rounded border border-border p-3">
        <h3 className="text-sm font-medium">护栏策略与规则</h3>
        {!policies.length && <p>当前租户尚未配置护栏策略；未启用时沿用既有隐私脱敏与网关行为。</p>}
        {canManage && (
          <div className="flex flex-wrap gap-2">
            <input aria-label="策略名称" value={policyName} onChange={(e) => setPolicyName(e.target.value)} placeholder="策略名称" className="rounded border border-border px-2 py-1" />
            <select aria-label="策略阶段" value={policyStage} onChange={(e) => setPolicyStage(e.target.value)} className="rounded border border-border px-2 py-1">
              <option value="both">请求与响应</option>
              <option value="request">仅请求</option>
              <option value="response">仅响应</option>
            </select>
            <input aria-label="作用模型" value={scopeModels} onChange={(e) => setScopeModels(e.target.value)} placeholder="模型模式，逗号分隔（空=全部）" className="w-48 rounded border border-border px-2 py-1" />
            <select aria-label="失败策略" value={failMode} onChange={(e) => setFailMode(e.target.value)} className="rounded border border-border px-2 py-1">
              <option value="fail_closed">fail_closed</option>
              <option value="fail_open">fail_open</option>
            </select>
            <input aria-label="流式窗口" value={bufferChars} onChange={(e) => setBufferChars(e.target.value)} className="w-20 rounded border border-border px-2 py-1" />
            <button type="button" onClick={() => void createPolicyClick()} className="rounded border border-border px-3 py-1">创建策略</button>
          </div>
        )}
        {policies.map((policy) => (
          <div key={policy.id} className="space-y-1 rounded border border-border p-2">
            <div className="flex flex-wrap items-center gap-2">
              <span>{policy.name} · {policy.stage} · {policy.fail_mode} · {policy.enabled ? "启用" : "停用"}</span>
              {canManage && (
                <button type="button" onClick={() => void deletePolicy(policy.id).then(() => refresh())} className="underline">删除策略</button>
              )}
            </div>
            {(policy.rules || []).map((rule) => (
              <div key={rule.id} className="flex flex-wrap items-center gap-2 pl-3 text-text-secondary">
                <span>规则：{rule.name} · {rule.category} · {rule.action} · {rule.match_type} · {rule.stage}</span>
                {canManage && (
                  <button type="button" onClick={() => void deleteRule(rule.id).then(() => refresh())} className="underline">删除规则</button>
                )}
              </div>
            ))}
          </div>
        ))}
        {canManage && policies.length > 0 && (
          <div className="space-y-2 rounded border border-border p-2">
            <select aria-label="选择策略" value={rulePolicyId} onChange={(e) => setRulePolicyId(e.target.value)} className="rounded border border-border px-2 py-1">
              <option value="">选择策略</option>
              {policies.map((policy) => <option key={policy.id} value={policy.id}>{policy.name}</option>)}
            </select>
            <div className="flex flex-wrap gap-2">
              <input aria-label="规则名称" value={ruleName} onChange={(e) => setRuleName(e.target.value)} placeholder="规则名称" className="rounded border border-border px-2 py-1" />
              <select aria-label="规则类别" value={ruleCategory} onChange={(e) => setRuleCategory(e.target.value)} className="rounded border border-border px-2 py-1">
                {CATEGORIES.map((category) => <option key={category} value={category}>{category}</option>)}
              </select>
              <select aria-label="匹配类型" value={ruleType} onChange={(e) => setRuleType(e.target.value)} className="rounded border border-border px-2 py-1">
                {["builtin", "regex", "keyword", "provider"].map((type) => <option key={type} value={type}>{type}</option>)}
              </select>
              <select aria-label="规则动作" value={ruleAction} onChange={(e) => setRuleAction(e.target.value)} className="rounded border border-border px-2 py-1">
                {["block", "redact", "warn"].map((action) => <option key={action} value={action}>{action}</option>)}
              </select>
              <select aria-label="规则阶段" value={ruleStage} onChange={(e) => setRuleStage(e.target.value)} className="rounded border border-border px-2 py-1">
                <option value="both">both</option>
                <option value="request">request</option>
                <option value="response">response</option>
              </select>
              <input aria-label="规则模式" value={rulePatterns} onChange={(e) => setRulePatterns(e.target.value)} placeholder="模式/关键词，逗号或换行分隔" className="w-56 rounded border border-border px-2 py-1" />
              {ruleType === "provider" && (
                <input aria-label="置信度阈值" value={ruleThreshold} onChange={(e) => setRuleThreshold(e.target.value)} placeholder="阈值 0-1" className="w-20 rounded border border-border px-2 py-1" />
              )}
              <input aria-label="规则优先级" value={rulePriority} onChange={(e) => setRulePriority(e.target.value)} className="w-16 rounded border border-border px-2 py-1" />
              <button type="button" onClick={() => void createRuleClick()} className="rounded border border-border px-3 py-1">创建规则</button>
            </div>
          </div>
        )}
      </section>

      <section className="space-y-2 rounded border border-border p-3">
        <h3 className="text-sm font-medium">规则测试（不落库）</h3>
        <textarea aria-label="测试文本" value={testText} onChange={(e) => setTestText(e.target.value)} placeholder="输入待测试文本" className="min-h-16 w-full rounded border border-border p-2" />
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label="测试阶段" value={testStage} onChange={(e) => setTestStage(e.target.value)} className="rounded border border-border px-2 py-1">
            <option value="request">request</option>
            <option value="response">response</option>
          </select>
          <input aria-label="测试模型" value={testModel} onChange={(e) => setTestModel(e.target.value)} placeholder="模型（可选）" className="w-40 rounded border border-border px-2 py-1" />
          <label className="flex items-center gap-1"><input type="checkbox" checked={testUseProvider} onChange={(e) => setTestUseProvider(e.target.checked)} />使用外部提供方</label>
          <button type="button" onClick={() => void runTest()} className="rounded border border-border px-3 py-1">运行测试</button>
        </div>
        {testResult && (
          <div className="space-y-1 rounded bg-sidebar p-2">
            <p>决策：{testResult.decision} · provider_used：{String(testResult.provider_used)} {testResult.provider_error ? `· ${testResult.provider_error}` : ""}</p>
            <p>命中：{testResult.hits.map((hit) => `${String(hit.rule_id)}:${String(hit.action)}`).join("，") || "无"}</p>
            <p>预览：{testResult.redacted_preview}</p>
          </div>
        )}
      </section>

      <section className="space-y-2 rounded border border-border p-3">
        <h3 className="text-sm font-medium">外部审核提供方</h3>
        <p>状态：{provider?.enabled ? "已启用" : "未启用"} · 凭据：{provider?.credential_set ? "已设置" : "未设置"} · 健康：{provider?.health_status ?? "unknown"}{provider?.last_error ? `（${provider.last_error}）` : ""}</p>
        {canManage && (
          <div className="flex flex-wrap gap-2">
            <input aria-label="提供方名称" value={providerName} onChange={(e) => setProviderName(e.target.value)} placeholder="提供方名称" className="rounded border border-border px-2 py-1" />
            <select aria-label="提供方类型" value={providerType} onChange={(e) => setProviderType(e.target.value)} className="rounded border border-border px-2 py-1">
              <option value="http">http</option>
              <option value="plugin">plugin</option>
            </select>
            {providerType === "http" ? (
              <input aria-label="提供方地址" value={providerEndpoint} onChange={(e) => setProviderEndpoint(e.target.value)} placeholder="公网 https 地址" className="w-56 rounded border border-border px-2 py-1" />
            ) : (
              <input aria-label="插件 ID" value={providerPlugin} onChange={(e) => setProviderPlugin(e.target.value)} placeholder="插件 ID" className="w-40 rounded border border-border px-2 py-1" />
            )}
            <input type="password" aria-label="提供方凭据" value={providerCredential} onChange={(e) => setProviderCredential(e.target.value)} placeholder={provider?.credential_set ? "已设置（留空保持）" : "凭据（写-only）"} className="rounded border border-border px-2 py-1" />
            <input aria-label="提供方超时" value={providerTimeout} onChange={(e) => setProviderTimeout(e.target.value)} className="w-16 rounded border border-border px-2 py-1" />
            <input aria-label="提供方置信度" value={providerConfidence} onChange={(e) => setProviderConfidence(e.target.value)} className="w-16 rounded border border-border px-2 py-1" />
            <label className="flex items-center gap-1"><input type="checkbox" checked={providerEnabled} onChange={(e) => setProviderEnabled(e.target.checked)} />启用</label>
            <label className="flex items-center gap-1"><input type="checkbox" checked={outboundAck} onChange={(e) => setOutboundAck(e.target.checked)} />确认出站告知</label>
            <label className="flex items-center gap-1"><input type="checkbox" checked={sendRaw} onChange={(e) => setSendRaw(e.target.checked)} />发送原文</label>
            {sendRaw && (
              <label className="flex items-center gap-1"><input type="checkbox" checked={confirmRaw} onChange={(e) => setConfirmRaw(e.target.checked)} />二次确认发送原文</label>
            )}
            <button type="button" onClick={() => void saveProviderClick()} className="rounded border border-border px-3 py-1">保存提供方</button>
          </div>
        )}
      </section>

      <section className="space-y-2 rounded border border-border p-3">
        <h3 className="flex flex-wrap items-center gap-2 text-sm font-medium">
          护栏事件
          <a href={guardrailEventsExportUrl("csv", { category: eventCategory || undefined, action: eventAction || undefined, stage: eventStage || undefined })} target="_blank" rel="noreferrer" className="text-xs underline">导出 CSV</a>
          <a href={guardrailEventsExportUrl("json", { category: eventCategory || undefined, action: eventAction || undefined, stage: eventStage || undefined })} target="_blank" rel="noreferrer" className="text-xs underline">导出 JSON</a>
        </h3>
        <div className="flex flex-wrap gap-2">
          <select aria-label="事件类别筛选" value={eventCategory} onChange={(e) => setEventCategory(e.target.value)} className="rounded border border-border px-2 py-1">
            <option value="">全部类别</option>
            {CATEGORIES.map((category) => <option key={category} value={category}>{category}</option>)}
          </select>
          <select aria-label="事件动作筛选" value={eventAction} onChange={(e) => setEventAction(e.target.value)} className="rounded border border-border px-2 py-1">
            <option value="">全部动作</option>
            {["allow", "block", "redact", "warn"].map((action) => <option key={action} value={action}>{action}</option>)}
          </select>
          <select aria-label="事件阶段筛选" value={eventStage} onChange={(e) => setEventStage(e.target.value)} className="rounded border border-border px-2 py-1">
            <option value="">全部阶段</option>
            {["request", "response", "provider"].map((stage) => <option key={stage} value={stage}>{stage}</option>)}
          </select>
        </div>
        <div className="flex flex-wrap gap-3">
          {Object.entries(eventSummary).map(([key, values]) => (
            <span key={key}>{key}：{Object.entries(values).map(([name, count]) => `${name}=${count}`).join("，") || "无"}</span>
          ))}
        </div>
        {events.slice(0, 20).map((event) => (
          <p key={event.id} className="text-text-secondary">
            {event.created_at.slice(0, 19)} · {event.stage} · {event.action} · {event.result} · {event.category ?? "-"} · {event.rule_id ?? "-"} · {event.error_code ?? ""}
          </p>
        ))}
      </section>

      {isPlatformAdmin && (
        <>
          <section className="space-y-2 rounded border border-border p-3">
            <h3 className="text-sm font-medium">平台默认策略模板</h3>
            <textarea aria-label="平台模板 JSON" value={templateText} onChange={(e) => setTemplateText(e.target.value)} className="min-h-24 w-full rounded border border-border p-2 font-mono" />
            <div className="flex flex-wrap gap-2">
              <button type="button" onClick={() => void saveTemplateClick()} className="rounded border border-border px-3 py-1">保存模板</button>
              {principal?.tenant?.id && (
                <button type="button" onClick={() => void applyTemplate(principal.tenant.id, false).then(() => refresh())} className="rounded border border-border px-3 py-1">应用到当前租户（默认停用）</button>
              )}
            </div>
          </section>
          {platformConfig && (
            <section className="space-y-2 rounded border border-border p-3">
              <h3 className="text-sm font-medium">平台护栏配置</h3>
              <div className="flex flex-wrap gap-2">
                <label>最大扫描字符<input aria-label="最大扫描字符" type="number" value={platformConfig.max_scan_chars} onChange={(e) => setPlatformConfig({ ...platformConfig, max_scan_chars: Number(e.target.value) })} className="ml-1 w-28 rounded border border-border px-1" /></label>
                <label>默认窗口<input aria-label="默认窗口" type="number" value={platformConfig.stream_buffer_default_chars} onChange={(e) => setPlatformConfig({ ...platformConfig, stream_buffer_default_chars: Number(e.target.value) })} className="ml-1 w-20 rounded border border-border px-1" /></label>
                <label>最大窗口<input aria-label="最大窗口" type="number" value={platformConfig.stream_buffer_max_chars} onChange={(e) => setPlatformConfig({ ...platformConfig, stream_buffer_max_chars: Number(e.target.value) })} className="ml-1 w-20 rounded border border-border px-1" /></label>
                <label>事件保留天数<input aria-label="事件保留天数" type="number" value={platformConfig.event_retention_days} onChange={(e) => setPlatformConfig({ ...platformConfig, event_retention_days: Number(e.target.value) })} className="ml-1 w-20 rounded border border-border px-1" /></label>
                <label className="flex items-center gap-1"><input type="checkbox" checked={platformConfig.external_provider_allowed} onChange={(e) => setPlatformConfig({ ...platformConfig, external_provider_allowed: e.target.checked })} />允许外部提供方</label>
                <label className="flex items-center gap-1"><input type="checkbox" checked={platformConfig.auto_apply_platform_template} onChange={(e) => setPlatformConfig({ ...platformConfig, auto_apply_platform_template: e.target.checked })} />新租户自动复制模板（停用）</label>
              </div>
              <button type="button" onClick={() => void savePlatformConfig()} className="rounded border border-border px-3 py-1">保存平台护栏配置</button>
            </section>
          )}
        </>
      )}
    </div>
  );
}
