"use client";

import { useCallback, useEffect, useState } from "react";

import {
  bindIdentity,
  bulkRevokeKeys,
  createIssuer,
  createShortKey,
  getIdentityConfig,
  getLoginPolicy,
  getOIDCConfig,
  identityAuditExportUrl,
  listExpiringKeys,
  listExternalIdentities,
  listIssuers,
  listShortKeys,
  queryIdentityAudit,
  revokeIssuer,
  revokeShortKey,
  rotateShortKey,
  saveIdentityConfig,
  saveLoginPolicy,
  saveOIDCConfig,
  unbindIdentity,
  updateIssuer,
  type ExternalIdentity,
  type IdentityAuditEvent,
  type IdentityConfig,
  type IssuerKey,
  type LoginPolicy,
  type OIDCProviderConfig,
  type ShortKey,
} from "@/lib/identity-api";

const EMPTY_OIDC: OIDCProviderConfig = {
  name: "", issuer: "", client_id: "", client_secret: "", token_auth_method: "client_secret_basic",
  scopes: "openid profile email", redirect_uri: "http://127.0.0.1:8400/api/identity/oidc/callback",
  subject_claim: "sub", email_claim: "email", username_claim: "preferred_username",
  role_claim: "groups", role_mapping: [], max_auto_role: "member", default_role: "viewer",
  provisioning_mode: "auto_create", enabled: true,
};

export function EnterpriseIdentityPanel() {
  const [oidc, setOidc] = useState<OIDCProviderConfig>(EMPTY_OIDC);
  const [secretSet, setSecretSet] = useState(false);
  const [policy, setPolicy] = useState<LoginPolicy | null>(null);
  const [identities, setIdentities] = useState<ExternalIdentity[]>([]);
  const [issuers, setIssuers] = useState<IssuerKey[]>([]);
  const [keys, setKeys] = useState<ShortKey[]>([]);
  const [expiring, setExpiring] = useState<ShortKey[]>([]);
  const [audit, setAudit] = useState<IdentityAuditEvent[]>([]);
  const [config, setConfig] = useState<IdentityConfig | null>(null);
  const [newIssuerSecret, setNewIssuerSecret] = useState<string | null>(null);
  const [newKeySecret, setNewKeySecret] = useState<string | null>(null);
  const [issuerName, setIssuerName] = useState("ci-issuer");
  const [issuerTtl, setIssuerTtl] = useState("3600");
  const [issuerModels, setIssuerModels] = useState("openai/gpt-4o");
  const [keyName, setKeyName] = useState("short-key");
  const [keyTtl, setKeyTtl] = useState("900");
  const [keyModels, setKeyModels] = useState("openai/gpt-4o");
  const [stateFilter, setStateFilter] = useState("");
  const [sourceFilter, setSourceFilter] = useState("");
  const [bindMember, setBindMember] = useState("");
  const [bindSubject, setBindSubject] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [roleMappingText, setRoleMappingText] = useState("[]");

  const refresh = useCallback(async () => {
    const [oidcResult, policyResult, identityResult, issuerResult, keyResult, expiringResult, auditResult, configResult] =
      await Promise.all([
        getOIDCConfig(),
        getLoginPolicy(),
        listExternalIdentities(),
        listIssuers(),
        listShortKeys({ state: stateFilter || undefined, source: sourceFilter || undefined }),
        listExpiringKeys(),
        queryIdentityAudit({ limit: "50" }),
        getIdentityConfig(),
      ]);
    if (oidcResult.provider) {
      setOidc({ ...EMPTY_OIDC, ...oidcResult.provider, client_secret: "" });
      setSecretSet(Boolean(oidcResult.provider.client_secret_set));
      setRoleMappingText(JSON.stringify(oidcResult.provider.role_mapping ?? []));
    }
    setPolicy(policyResult);
    setIdentities(identityResult);
    setIssuers(issuerResult);
    setKeys(keyResult);
    setExpiring(expiringResult);
    setAudit(auditResult.audit);
    setConfig(configResult);
  }, [stateFilter, sourceFilter]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh().catch((error) => setMessage(error instanceof Error ? error.message : "加载失败"));
  }, [refresh]);

  const saveOidc = async () => {
    try {
      let mappings: Array<Record<string, unknown>> = [];
      try {
        mappings = JSON.parse(roleMappingText || "[]") as Array<Record<string, unknown>>;
      } catch {
        throw new Error("角色映射必须是合法 JSON 数组");
      }
      const result = await saveOIDCConfig({ ...oidc, role_mapping: mappings });
      setSecretSet(Boolean(result.provider?.client_secret_set));
      setOidc((current) => ({ ...current, client_secret: "" }));
      setMessage("OIDC 配置已保存");
      await refresh();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "保存失败");
    }
  };

  const savePolicy = async () => {
    if (!policy) return;
    try {
      setPolicy(await saveLoginPolicy(policy));
      setMessage("登录策略已保存");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "保存失败");
    }
  };

  const addIssuer = async () => {
    try {
      const created = await createIssuer({
        name: issuerName,
        max_ttl_seconds: Number(issuerTtl),
        allowed_models: issuerModels.split(",").map((s) => s.trim()).filter(Boolean),
        allowed_scopes: ["chat.read"],
        limits: { daily_requests: 1000 },
      });
      setNewIssuerSecret(created.key ?? null);
      setMessage("签发者已创建，明文仅显示一次");
      await refresh();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "创建失败");
    }
  };

  const addKey = async () => {
    try {
      const created = await createShortKey({
        name: keyName,
        ttl_seconds: Number(keyTtl),
        allowed_models: keyModels.split(",").map((s) => s.trim()).filter(Boolean),
        scopes: ["chat.read"],
      });
      setNewKeySecret(created.key ?? null);
      setMessage("短时 Key 已创建，明文仅显示一次");
      await refresh();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "创建失败");
    }
  };

  const rotate = async (keyId: string) => {
    try {
      const result = await rotateShortKey(keyId);
      setNewKeySecret(result.key ?? null);
      setMessage("已轮换，新 Key 明文仅显示一次");
      await refresh();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "轮换失败");
    }
  };

  const saveConfig = async () => {
    if (!config) return;
    try {
      setConfig(await saveIdentityConfig(config));
      setMessage("平台身份配置已保存");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "保存失败");
    }
  };

  return (
    <div className="space-y-6 text-xs">
      {message && <p className="rounded border border-amber-300 bg-amber-50 px-2 py-1 text-amber-800">{message}</p>}

      <section className="space-y-2 rounded border border-border p-3">
        <p className="text-sm font-medium">OIDC / 企业 SSO 配置</p>
        <div className="grid gap-2 md:grid-cols-3">
          <input value={oidc.name} onChange={(e) => setOidc({ ...oidc, name: e.target.value })} placeholder="名称" className="rounded border border-border px-2 py-1" aria-label="OIDC 名称" />
          <input value={oidc.issuer} onChange={(e) => setOidc({ ...oidc, issuer: e.target.value })} placeholder="Issuer URL" className="rounded border border-border px-2 py-1" aria-label="Issuer" />
          <input value={oidc.client_id} onChange={(e) => setOidc({ ...oidc, client_id: e.target.value })} placeholder="Client ID" className="rounded border border-border px-2 py-1" aria-label="Client ID" />
          <input type="password" value={oidc.client_secret ?? ""} onChange={(e) => setOidc({ ...oidc, client_secret: e.target.value })} placeholder={secretSet ? "已设置（留空保持）" : "Client Secret"} className="rounded border border-border px-2 py-1" aria-label="Client Secret" />
          <input value={oidc.redirect_uri} onChange={(e) => setOidc({ ...oidc, redirect_uri: e.target.value })} placeholder="Redirect URI" className="rounded border border-border px-2 py-1 md:col-span-2" aria-label="Redirect URI" />
          <select value={oidc.token_auth_method} onChange={(e) => setOidc({ ...oidc, token_auth_method: e.target.value as OIDCProviderConfig["token_auth_method"] })} className="rounded border border-border px-2 py-1" aria-label="Token 认证方式">
            <option value="client_secret_basic">client_secret_basic</option>
            <option value="client_secret_post">client_secret_post</option>
            <option value="none">none (PKCE)</option>
          </select>
          <select value={oidc.provisioning_mode} onChange={(e) => setOidc({ ...oidc, provisioning_mode: e.target.value as OIDCProviderConfig["provisioning_mode"] })} className="rounded border border-border px-2 py-1" aria-label="首次登录策略">
            <option value="auto_create">自动创建成员</option>
            <option value="bind_only">仅绑定已有成员</option>
            <option value="reject">拒绝</option>
          </select>
          <select value={oidc.max_auto_role} onChange={(e) => setOidc({ ...oidc, max_auto_role: e.target.value })} className="rounded border border-border px-2 py-1" aria-label="自动角色上限">
            {["viewer", "member", "billing", "admin"].map((role) => <option key={role} value={role}>{role}</option>)}
          </select>
          <select value={oidc.default_role} onChange={(e) => setOidc({ ...oidc, default_role: e.target.value })} className="rounded border border-border px-2 py-1" aria-label="默认角色">
            {["viewer", "member", "billing", "admin"].map((role) => <option key={role} value={role}>{role}</option>)}
          </select>
          <label className="flex items-center gap-1"><input type="checkbox" checked={oidc.enabled} onChange={(e) => setOidc({ ...oidc, enabled: e.target.checked })} />启用 SSO</label>
          <textarea value={roleMappingText} onChange={(e) => setRoleMappingText(e.target.value)} placeholder='[{"claim":"groups","contains":"admins","role":"admin"}]' className="min-h-16 rounded border border-border p-2 font-mono md:col-span-3" aria-label="角色映射" />
        </div>
        <button type="button" onClick={() => void saveOidc()} className="rounded border border-border px-3 py-1">保存 OIDC 配置</button>
      </section>

      {policy && (
        <section className="space-y-2 rounded border border-border p-3">
          <p className="text-sm font-medium">登录策略与会话回查</p>
          <div className="flex flex-wrap gap-3">
            <label className="flex items-center gap-1"><input type="checkbox" checked={policy.enforce_sso} onChange={(e) => setPolicy({ ...policy, enforce_sso: e.target.checked })} />强制 SSO</label>
            <label className="flex items-center gap-1"><input type="checkbox" checked={policy.allow_local_password} onChange={(e) => setPolicy({ ...policy, allow_local_password: e.target.checked })} />允许普通成员本地密码</label>
            <label className="flex items-center gap-1"><input type="checkbox" checked={policy.allow_local_admin_fallback} onChange={(e) => setPolicy({ ...policy, allow_local_admin_fallback: e.target.checked })} />保留本机管理员紧急回退</label>
            <label className="flex items-center gap-1"><input type="checkbox" checked={policy.recheck_strict} onChange={(e) => setPolicy({ ...policy, recheck_strict: e.target.checked })} />IdP 不可用时严格拒绝</label>
            <label>回查周期（秒）<input type="number" min={30} max={3600} value={policy.session_recheck_seconds} onChange={(e) => setPolicy({ ...policy, session_recheck_seconds: Number(e.target.value) })} className="ml-1 w-20 rounded border border-border px-1" /></label>
          </div>
          <button type="button" onClick={() => void savePolicy()} className="rounded border border-border px-3 py-1">保存登录策略</button>
        </section>
      )}

      <section className="space-y-2 rounded border border-border p-3">
        <p className="text-sm font-medium">成员外部身份绑定</p>
        <div className="flex flex-wrap gap-2">
          <input value={bindMember} onChange={(e) => setBindMember(e.target.value)} placeholder="成员 ID" className="w-48 rounded border border-border px-2 py-1" aria-label="绑定成员 ID" />
          <input value={bindSubject} onChange={(e) => setBindSubject(e.target.value)} placeholder="OIDC subject" className="w-48 rounded border border-border px-2 py-1" aria-label="绑定 subject" />
          <button type="button" onClick={() => void bindIdentity({ member_id: bindMember, subject: bindSubject }).then(() => refresh())} className="rounded border border-border px-2 py-1">手动绑定</button>
        </div>
        {identities.map((item) => (
          <p key={item.id} className="flex flex-wrap items-center gap-2">
            <span>{item.username ?? item.member_id} · {item.subject.slice(0, 16)} · {item.email ?? "-"} · {item.status}</span>
            <button type="button" onClick={() => void unbindIdentity(item.id).then(() => refresh())} className="underline">解绑</button>
          </p>
        ))}
      </section>

      <section className="space-y-2 rounded border border-border p-3">
        <p className="text-sm font-medium">签发者密钥</p>
        <div className="flex flex-wrap gap-2">
          <input value={issuerName} onChange={(e) => setIssuerName(e.target.value)} placeholder="名称" className="w-32 rounded border border-border px-2 py-1" aria-label="签发者名称" />
          <input value={issuerTtl} onChange={(e) => setIssuerTtl(e.target.value)} placeholder="最大 TTL" className="w-24 rounded border border-border px-2 py-1" aria-label="签发者最大 TTL" />
          <input value={issuerModels} onChange={(e) => setIssuerModels(e.target.value)} placeholder="允许模型" className="w-40 rounded border border-border px-2 py-1" aria-label="签发者允许模型" />
          <button type="button" onClick={() => void addIssuer()} className="rounded border border-border px-2 py-1">创建签发者</button>
        </div>
        {newIssuerSecret && <p className="break-all rounded bg-sidebar p-2 font-mono">签发者明文（仅显示一次）：{newIssuerSecret}</p>}
        {issuers.map((issuer) => (
          <p key={issuer.id} className="flex flex-wrap items-center gap-2">
            <span>{issuer.name} · {issuer.key_prefix} · maxTTL {issuer.max_ttl_seconds}s · {issuer.status} · 级联 {issuer.cascade_derived ? "开" : "关"}</span>
            <button type="button" onClick={() => void updateIssuer(issuer.id, { cascade_derived: !issuer.cascade_derived }).then(() => refresh())} className="underline">切换级联</button>
            <button type="button" onClick={() => void revokeIssuer(issuer.id).then(() => refresh())} className="underline">撤销</button>
          </p>
        ))}
      </section>

      <section className="space-y-2 rounded border border-border p-3">
        <p className="text-sm font-medium">短时 Key</p>
        <div className="flex flex-wrap gap-2">
          <input value={keyName} onChange={(e) => setKeyName(e.target.value)} placeholder="名称" className="w-32 rounded border border-border px-2 py-1" aria-label="短时 Key 名称" />
          <input value={keyTtl} onChange={(e) => setKeyTtl(e.target.value)} placeholder="TTL 秒" className="w-24 rounded border border-border px-2 py-1" aria-label="短时 Key TTL" />
          <input value={keyModels} onChange={(e) => setKeyModels(e.target.value)} placeholder="允许模型" className="w-40 rounded border border-border px-2 py-1" aria-label="短时 Key 允许模型" />
          <button type="button" onClick={() => void addKey()} className="rounded border border-border px-2 py-1">创建短时 Key</button>
          <button type="button" onClick={() => void bulkRevokeKeys({ source: "oidc" }).then(() => refresh())} className="rounded border border-border px-2 py-1">撤销全部 OIDC 短时 Key</button>
        </div>
        {newKeySecret && <p className="break-all rounded bg-sidebar p-2 font-mono">短时 Key 明文（仅显示一次）：{newKeySecret}</p>}
        <div className="flex flex-wrap gap-2">
          <select value={stateFilter} onChange={(e) => setStateFilter(e.target.value)} className="rounded border border-border px-2 py-1" aria-label="状态筛选">
            <option value="">全部状态</option>
            {["active", "expiring", "expired", "revoked"].map((state) => <option key={state} value={state}>{state}</option>)}
          </select>
          <select value={sourceFilter} onChange={(e) => setSourceFilter(e.target.value)} className="rounded border border-border px-2 py-1" aria-label="来源筛选">
            <option value="">全部来源</option>
            {["issuer", "oidc", "manual"].map((source) => <option key={source} value={source}>{source}</option>)}
          </select>
          <span>即将过期：{expiring.length}</span>
        </div>
        {keys.map((key) => (
          <p key={key.id} className="flex flex-wrap items-center gap-2">
            <span>{key.name} · {key.key_prefix} · {key.source ?? "manual"} · {key.state ?? key.status} · {key.expires_at ?? "永不过期"}</span>
            <button type="button" onClick={() => void rotate(key.id)} className="underline">轮换</button>
            <button type="button" onClick={() => void revokeShortKey(key.id).then(() => refresh())} className="underline">撤销</button>
          </p>
        ))}
      </section>

      {config && (
        <section className="space-y-2 rounded border border-border p-3">
          <p className="text-sm font-medium">平台身份配置（平台管理员）</p>
          <div className="flex flex-wrap gap-2">
            <label>默认 TTL<input type="number" value={config.short_key_default_ttl_seconds} onChange={(e) => setConfig({ ...config, short_key_default_ttl_seconds: Number(e.target.value) })} className="ml-1 w-24 rounded border border-border px-1" /></label>
            <label>最大 TTL<input type="number" value={config.short_key_max_ttl_seconds} onChange={(e) => setConfig({ ...config, short_key_max_ttl_seconds: Number(e.target.value) })} className="ml-1 w-24 rounded border border-border px-1" /></label>
            <label>时钟偏移<input type="number" value={config.oidc_clock_skew_seconds} onChange={(e) => setConfig({ ...config, oidc_clock_skew_seconds: Number(e.target.value) })} className="ml-1 w-20 rounded border border-border px-1" /></label>
            <label className="flex items-center gap-1"><input type="checkbox" checked={config.local_admin_fallback_enabled} onChange={(e) => setConfig({ ...config, local_admin_fallback_enabled: e.target.checked })} />允许本机管理员回退</label>
            <label className="flex items-center gap-1"><input type="checkbox" checked={config.token_exchange_require_jti} onChange={(e) => setConfig({ ...config, token_exchange_require_jti: e.target.checked })} />Token Exchange 要求 jti</label>
          </div>
          <button type="button" onClick={() => void saveConfig()} className="rounded border border-border px-3 py-1">保存平台配置</button>
        </section>
      )}

      <section className="space-y-1 rounded border border-border p-3">
        <p className="flex items-center gap-2 text-sm font-medium">
          身份审计
          <a href={identityAuditExportUrl("csv")} target="_blank" rel="noreferrer" className="text-xs underline">导出 CSV</a>
          <a href={identityAuditExportUrl("json")} target="_blank" rel="noreferrer" className="text-xs underline">导出 JSON</a>
        </p>
        {audit.slice(0, 15).map((event) => (
          <p key={event.id} className="text-text-secondary">
            {event.created_at.slice(0, 19)} · {event.action} · {event.result} · {event.actor_type} · {event.reason ?? ""}
          </p>
        ))}
      </section>
    </div>
  );
}
