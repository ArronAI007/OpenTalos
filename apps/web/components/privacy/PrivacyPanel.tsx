"use client";

import { useEffect, useState } from "react";

import { Switch } from "@/components/ui/Switch";
import {
  deletePrivacyRule,
  getPrivacySettings,
  listPrivacyRules,
  savePrivacyRule,
  testPrivacy,
  updatePrivacySettings,
  type PrivacyRule,
  type PrivacySettings,
} from "@/lib/m7-api";

type Notice = { kind: "ok" | "error"; text: string } | null;

export function PrivacyPanel({ embedded = false }: { embedded?: boolean }) {
  const [loading, setLoading] = useState(true);
  const [privacy, setPrivacy] = useState<PrivacySettings | null>(null);
  const [rules, setRules] = useState<PrivacyRule[]>([]);
  const [sampleText, setSampleText] = useState("alice@example.com");
  const [result, setResult] = useState<string | null>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    Promise.all([getPrivacySettings(), listPrivacyRules()])
      .then(([nextPrivacy, nextRules]) => {
        if (cancelled) return;
        setPrivacy(nextPrivacy);
        setRules(nextRules);
      })
      .catch((err) => {
        if (!cancelled) {
          setNotice({ kind: "error", text: err instanceof Error ? err.message : "隐私设置加载失败" });
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const update = async (patch: Partial<PrivacySettings>) => {
    if (!privacy) return;
    const next = { ...privacy, ...patch };
    setPrivacy(next);
    setBusy(true);
    setNotice(null);
    try {
      setPrivacy(await updatePrivacySettings(patch));
    } catch (err) {
      setPrivacy(privacy);
      setNotice({ kind: "error", text: err instanceof Error ? err.message : "保存失败" });
    } finally {
      setBusy(false);
    }
  };

  const mask = async () => {
    setBusy(true);
    setNotice(null);
    try {
      setResult((await testPrivacy(sampleText)).text);
    } catch (err) {
      setNotice({ kind: "error", text: err instanceof Error ? err.message : "测试失败" });
    } finally {
      setBusy(false);
    }
  };

  const removeRule = async (id: string) => {
    try {
      await deletePrivacyRule(id);
      setRules((prev) => prev.filter((rule) => rule.id !== id));
    } catch (err) {
      setNotice({ kind: "error", text: err instanceof Error ? err.message : "删除规则失败" });
    }
  };

  if (loading) return <p className="text-sm text-text-secondary">正在加载隐私设置…</p>;
  if (!privacy) {
    return (
      <p role="alert" className="text-sm text-red-500">
        {notice?.kind === "error" ? notice.text : "隐私设置不可用"}
      </p>
    );
  }

  const containerCls = embedded ? "space-y-4" : "mx-auto max-w-4xl space-y-4 p-6";
  return (
    <div className={containerCls}>
      {!embedded && (
        <div>
          <h1 className="text-xl font-semibold">隐私与脱敏</h1>
          <p className="mt-1 text-sm text-text-secondary">在请求离开本机前检测并替换敏感信息。</p>
        </div>
      )}
      {notice && (
        <p
          role={notice.kind === "error" ? "alert" : "status"}
          className={`text-sm ${notice.kind === "error" ? "text-red-500" : "text-emerald-600"}`}
        >
          {notice.text}
        </p>
      )}
      <section className="rounded-xl border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-medium">启用本地隐私脱敏</h2>
            <p className="mt-1 text-xs text-text-secondary">在发送到模型前屏蔽邮箱、手机号、密钥等敏感信息。</p>
          </div>
          <Switch
            label="启用隐私脱敏"
            checked={privacy.enabled}
            onChange={(enabled) => void update({ enabled })}
          />
        </div>
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-sm">脱敏失败时阻止请求</p>
            <p className="mt-1 text-xs text-text-secondary">默认 fail-closed，避免敏感信息在异常时泄漏。</p>
          </div>
          <Switch
            label="脱敏失败时阻止请求"
            checked={privacy.fail_closed}
            onChange={(fail_closed) => void update({ fail_closed })}
          />
        </div>
        <div className="mt-4">
          <label className="text-sm" htmlFor="privacy-never-mask">永不脱敏内容（每行一条）</label>
          <textarea
            id="privacy-never-mask"
            value={privacy.never_mask.join("\n")}
            onChange={(event) => setPrivacy({ ...privacy, never_mask: event.target.value.split("\n") })}
            onBlur={() => void update({ never_mask: privacy.never_mask })}
            rows={3}
            className="mt-2 w-full rounded-lg border border-border bg-background px-3 py-2 text-sm"
          />
        </div>
      </section>

      <section className="rounded-xl border border-border bg-surface p-4">
        <h2 className="text-sm font-medium">测试脱敏</h2>
        <textarea
          value={sampleText}
          onChange={(event) => setSampleText(event.target.value)}
          rows={3}
          aria-label="测试文本"
          className="mt-2 w-full rounded-lg border border-border bg-background px-3 py-2 text-sm"
        />
        <button
          type="button"
          disabled={busy}
          onClick={() => void mask()}
          className="mt-2 rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar disabled:opacity-50"
        >
          测试脱敏
        </button>
        {result !== null && (
          <pre className="mt-3 overflow-x-auto rounded-lg bg-sidebar p-3 text-xs">{result}</pre>
        )}
      </section>

      <section className="rounded-xl border border-border bg-surface p-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-medium">自定义规则</h2>
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void savePrivacyRule({
                id: `example-${Date.now()}`,
                pattern: "EXAMPLE-[0-9]+",
                action: "mask",
                title: "示例编号",
              })
                .then((rule) => setRules((prev) => [rule, ...prev]))
                .catch((err) => setNotice({ kind: "error", text: err instanceof Error ? err.message : "保存失败" }))
            }
            className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar"
          >
            添加示例规则
          </button>
        </div>
        {rules.length === 0 ? (
          <p className="mt-3 text-xs text-text-secondary">还没有自定义脱敏规则。</p>
        ) : (
          <ul className="mt-3 space-y-2">
            {rules.map((rule) => (
              <li key={rule.id} className="flex items-center gap-2 rounded-lg border border-border px-3 py-2 text-xs">
                <span className="font-medium">{rule.title || rule.pattern}</span>
                <code className="truncate text-text-secondary">{rule.pattern}</code>
                <span className="ml-auto rounded-full bg-sidebar px-2 py-0.5">{rule.action}</span>
                <button
                  type="button"
                  onClick={() => void removeRule(rule.id)}
                  className="rounded px-1.5 py-0.5 text-red-500 hover:bg-sidebar"
                >
                  删除
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
