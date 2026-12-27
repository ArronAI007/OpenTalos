"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Composer, type AgentOption } from "./Composer";
import { createTask, listCustomAgents, uploadTaskAttachments } from "@/lib/api";
import { clearDraft, HOME_DRAFT_KEY, readDraft, writeDraft } from "@/lib/draft-storage";
import { stashPendingMessage, takeHomeDraft } from "@/lib/pending-message";
import {
  MODEL_REQUIRED_MESSAGE,
  modelConfigLabel,
  useModelConfig,
} from "@/lib/use-model-config";
import { ModelConfigNotice } from "./ModelConfigNotice";
import { WorkbenchCategories, WorkbenchSuggestions } from "@/components/home/WorkbenchTemplates";
import { WORKBENCH_CATEGORIES } from "@/lib/workbench-templates";
import { formatMessageWithAttachments, type ChatAttachment } from "@/lib/attachments";

export function HomeComposer() {
  const router = useRouter();
  const [draft, setDraft] = useState("");
  const [attachments, setAttachments] = useState<ChatAttachment[]>([]);
  const [draftLoaded, setDraftLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [focusNonce, setFocusNonce] = useState(0);
  // 首页可直接 @ 指定自建 Agent，建任务时按其 id 绑定；null = 默认 Agent
  const [agent, setAgent] = useState<AgentOption | null>(null);
  const [agents, setAgents] = useState<AgentOption[]>([]);
  const [categoryId, setCategoryId] = useState(WORKBENCH_CATEGORIES[0].id);
  const activeCategory =
    WORKBENCH_CATEGORIES.find((category) => category.id === categoryId) ?? WORKBENCH_CATEGORIES[0];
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
    return () => {
      cancelled = true;
    };
  }, []);

  const handleSend = async (text: string, files: ChatAttachment[] = []) => {
    if (busy) return;
    if (!(await modelConfig.ensureConfigured())) {
      setError(MODEL_REQUIRED_MESSAGE);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const task = await createTask(agent?.id);
      await uploadTaskAttachments(task.id, files);
      stashPendingMessage(task.id, formatMessageWithAttachments(text, files));
      setDraft(""); // 仅成功才清空草稿，失败保留输入框内容
      setAttachments([]);
      clearDraft(HOME_DRAFT_KEY);
      router.push(`/t/${task.id}`);
    } catch (error) {
      setError(error instanceof Error ? `发送失败：${error.message}` : "创建任务失败，请检查 API 是否启动");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="w-full">
      {modelConfig.status === "missing" && (
        <ModelConfigNotice className="mx-auto mb-3 w-full max-w-3xl" />
      )}
      {error && (
        <p className="mx-auto mb-2 w-full max-w-3xl px-4 text-xs text-red-500">{error}</p>
      )}
      <div className="mx-auto w-full max-w-3xl">
        <WorkbenchCategories activeId={activeCategory.id} onChange={setCategoryId} />
      </div>
      <Composer
        variant="home"
        modelLabel={modelConfigLabel(modelConfig.status, modelConfig.modelName)}
        modelConfigured={modelConfig.status === "configured"}
        value={draft}
        onChange={setDraft}
        onSend={(text) => void handleSend(text)}
        disabled={busy}
        focusNonce={focusNonce}
        agent={agent}
        agents={agents}
        onSelectAgent={setAgent}
        attachments={attachments}
        onAttachmentsChange={setAttachments}
      />
      <div className="mx-auto w-full max-w-3xl">
        <WorkbenchSuggestions
          category={activeCategory}
          onPick={(template) => {
            setDraft(template.prompt);
            setFocusNonce((n) => n + 1);
          }}
          onStart={(template) => void handleSend(template.prompt)}
        />
      </div>
    </div>
  );
}
