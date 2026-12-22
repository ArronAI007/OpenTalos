"use client";

import { useCallback, useEffect, useState } from "react";

import {
  createMember,
  createTenant,
  deleteMember,
  listAudit,
  listMembers,
  listTenants,
  logout,
  updateMember,
  type AuditEntry,
  type BillingPrincipal,
  type Tenant,
} from "@/lib/billing-api";

const ROLES = ["owner", "admin", "billing", "member", "viewer"] as const;

export function MembersPanel({
  principal,
  onPrincipalChange,
}: {
  principal: BillingPrincipal;
  onPrincipalChange: (principal: BillingPrincipal | null) => void;
}) {
  const canManageMembers = principal.permissions.includes("members.manage");
  const isPlatformAdmin = principal.permissions.includes("platform.manage");
  const [members, setMembers] = useState<BillingPrincipal["member"][]>([]);
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<(typeof ROLES)[number]>("member");
  const [tenantName, setTenantName] = useState("");
  const [tenantOwner, setTenantOwner] = useState("");
  const [tenantPassword, setTenantPassword] = useState("");
  const [message, setMessage] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setMembers((await listMembers()).members);
    setAudit((await listAudit(50)).audit);
    if (isPlatformAdmin) setTenants((await listTenants()).tenants);
  }, [isPlatformAdmin]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh().catch((error) => setMessage(error instanceof Error ? error.message : "加载失败"));
  }, [refresh]);

  const addMember = async () => {
    try {
      await createMember({ username: username.trim(), display_name: displayName.trim(), password, role });
      setUsername("");
      setDisplayName("");
      setPassword("");
      await refresh();
      setMessage("成员已创建");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "创建失败");
    }
  };

  const changeRole = async (memberId: string, nextRole: string) => {
    try {
      await updateMember(memberId, { role: nextRole });
      await refresh();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "更新失败");
    }
  };

  const toggleStatus = async (member: BillingPrincipal["member"]) => {
    try {
      await updateMember(member.id, { status: member.status === "active" ? "disabled" : "active" });
      await refresh();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "更新失败");
    }
  };

  const resetPassword = async (memberId: string) => {
    if (!password) {
      setMessage("先在上方输入新密码");
      return;
    }
    try {
      await updateMember(memberId, { password });
      setPassword("");
      setMessage("密码已重置");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "重置失败");
    }
  };

  const removeMember = async (memberId: string) => {
    try {
      await deleteMember(memberId);
      await refresh();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "删除失败");
    }
  };

  const addTenant = async () => {
    try {
      await createTenant({
        name: tenantName.trim(),
        owner_username: tenantOwner.trim(),
        owner_password: tenantPassword,
      });
      setTenantName("");
      setTenantOwner("");
      setTenantPassword("");
      await refresh();
      setMessage("租户已创建");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "创建租户失败");
    }
  };

  const signOut = async () => {
    try {
      await logout();
    } finally {
      onPrincipalChange(null);
    }
  };

  return (
    <div className="space-y-4 text-xs">
      {message && <p className="text-amber-700">{message}</p>}
      <p className="text-text-secondary">
        当前租户：{principal.tenant.name} · 角色 {principal.role}
        {principal.local ? "（本机管理员）" : ""}
        {!principal.local && (
          <button type="button" onClick={() => void signOut()} className="ml-2 underline">退出登录</button>
        )}
      </p>
      {isPlatformAdmin && (
        <div className="space-y-2 rounded border border-border p-2">
          <p className="font-medium">租户</p>
          <p>{tenants.map((tenant) => `${tenant.name}（${tenant.currency}，${tenant.status}）`).join(" · ") || "暂无"}</p>
          <div className="flex flex-wrap gap-2">
            <input value={tenantName} onChange={(e) => setTenantName(e.target.value)} placeholder="租户名称" className="w-36 rounded border border-border px-2 py-1" aria-label="租户名称" />
            <input value={tenantOwner} onChange={(e) => setTenantOwner(e.target.value)} placeholder="owner 用户名" className="w-36 rounded border border-border px-2 py-1" aria-label="租户 owner 用户名" />
            <input type="password" value={tenantPassword} onChange={(e) => setTenantPassword(e.target.value)} placeholder="owner 密码" className="w-36 rounded border border-border px-2 py-1" aria-label="租户 owner 密码" />
            <button type="button" onClick={() => void addTenant()} className="rounded border border-border px-2 py-1">创建租户</button>
          </div>
        </div>
      )}
      <div className="space-y-2 rounded border border-border p-2">
        <p className="font-medium">成员管理</p>
        {canManageMembers && (
          <div className="flex flex-wrap gap-2">
            <input value={username} onChange={(e) => setUsername(e.target.value)} placeholder="用户名" className="w-32 rounded border border-border px-2 py-1" aria-label="成员用户名" />
            <input value={displayName} onChange={(e) => setDisplayName(e.target.value)} placeholder="显示名" className="w-28 rounded border border-border px-2 py-1" aria-label="成员显示名" />
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="密码（创建/重置用）" className="w-40 rounded border border-border px-2 py-1" aria-label="成员密码" />
            <select value={role} onChange={(e) => setRole(e.target.value as (typeof ROLES)[number])} className="rounded border border-border px-2 py-1" aria-label="成员角色">
              {ROLES.map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
            <button type="button" disabled={!username.trim() || !password} onClick={() => void addMember()} className="rounded border border-border px-2 py-1 disabled:opacity-40">添加成员</button>
          </div>
        )}
        {members.map((member) => (
          <div key={member.id} className="flex flex-wrap items-center gap-2 border-t border-border/50 py-1">
            <span>{member.username}（{member.display_name}）</span>
            {canManageMembers ? (
              <>
                <select value={member.role} onChange={(e) => void changeRole(member.id, e.target.value)} className="rounded border border-border px-1 py-0.5" aria-label={`角色 ${member.username}`}>
                  {ROLES.map((value) => <option key={value} value={value}>{value}</option>)}
                </select>
                <span>{member.status}</span>
                <button type="button" onClick={() => void toggleStatus(member)} className="underline">{member.status === "active" ? "停用" : "启用"}</button>
                <button type="button" onClick={() => void resetPassword(member.id)} className="underline">重置密码</button>
                <button type="button" onClick={() => void removeMember(member.id)} className="underline">删除</button>
              </>
            ) : (
              <span>{member.role} · {member.status}</span>
            )}
          </div>
        ))}
      </div>
      <div className="space-y-1 rounded border border-border p-2">
        <p className="font-medium">最近审计</p>
        {audit.slice(0, 10).map((entry) => (
          <p key={entry.id} className="text-text-secondary">
            {entry.created_at.slice(0, 19)} · {entry.action}
          </p>
        ))}
      </div>
    </div>
  );
}
