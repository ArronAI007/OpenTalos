"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Composer, type AgentOption } from "./Composer";
import { createTask, listCustomAgents } from "@/lib/api";
import { clearDraft, HOME_DRAFT_KEY, readDraft, writeDraft } from "@/lib/draft-storage";
import { stashPendingMessage, takeHomeDraft } from "@/lib/pending-message";
import {
  MODEL_REQUIRED_MESSAGE,
  useModelConfig,
} from "@/lib/use-model-config";
import { ModelConfigNotice } from "./ModelConfigNotice";

const TEMPLATES = [
  { label: "总结要点", prompt: "请总结下面内容的要点：\n\n" },
  { label: "分析数据", prompt: "请分析下面的数据并给出结论：\n\n" },
  { label: "写周报", prompt: "帮我写一份本周周报，重点包括：\n\n" },
] as const;

export function HomeComposer() {
  const router = useRouter();
  const [draft, setDraft] = useState("");
  const [draftLoaded, setDraftLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [focusNonce, setFocusNonce] = useState(0);
  // 首页可直接 @ 指定自建 Agent，建任务时按其 id 绑定；null = 默认 Agent
  const [agent, setAgent] = useState<AgentOption | null>(null);
  const [agents, setAgents] = useState<AgentOption[]>([]);
  const modelConfig = useModelConfig();

  // 挂载时优先恢复技能详情带来的草稿，其次恢复本地未发送草稿；避免刷新/误跳转丢输入。
  useEffect(() => {
    const pending = takeHomeDraft();
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setDraft(pending ?? readDraft(HOME_DRAFT_KEY));
    if (pending !== null) setFocusNonce((n) => n + 1);
    setDraftLoaded(true);
  }, []);

  useEffect(() => {
    if (!draftLoaded) return;
    writeDraft(HOME_DRAFT_KEY, draft);
  }, [draft, draftLoaded]);

  useEffect(() => {
    let cancelled = false;
    listCustomAgents()
      .then((list) => {
        if (!cancelled) setAgents(list.map((a) => ({ id: a.id, name: a.name })));
      })
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, []);

  const handleSend = async (text: string) => {
    if (busy) return;
    if (!(await modelConfig.ensureConfigured())) {
      setError(MODEL_REQUIRED_MESSAGE);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const task = await createTask(agent?.id);
      stashPendingMessage(task.id, text);
      setDraft(""); // 仅成功才清空草稿，失败保留输入框内容
      clearDraft(HOME_DRAFT_KEY);
      router.push(`/t/${task.id}`);
    } catch {
      setError("创建任务失败，请检查 API 是否启动");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {modelConfig.status === "missing" && (
        <ModelConfigNotice className="mx-auto mb-2 w-full max-w-3xl" />
      )}
      {error && (
        <p className="mx-auto mb-2 w-full max-w-3xl px-4 text-xs text-red-500">{error}</p>
      )}
      {!draft.trim() && (
        <div className="mx-auto mb-2 flex w-full max-w-3xl flex-wrap items-center gap-2 px-4">
          <span className="text-xs text-text-secondary">试试</span>
          {TEMPLATES.map((template) => (
            <button
              key={template.label}
              type="button"
              onClick={() => setDraft(template.prompt)}
              className="rounded-full border border-border bg-surface px-2.5 py-1 text-xs text-text-secondary hover:border-text-secondary hover:text-text"
            >
              {template.label}
            </button>
          ))}
        </div>
      )}
      <Composer
        value={draft}
        onChange={setDraft}
        onSend={(text) => void handleSend(text)}
        disabled={busy}
        focusNonce={focusNonce}
        agent={agent}
        agents={agents}
        onSelectAgent={setAgent}
      />
    </>
  );
}
