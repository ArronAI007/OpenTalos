"use client";

import { useEffect, use, useMemo, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { MessageList } from "@/components/chat/MessageList";
import { AgentTrace } from "@/components/chat/AgentTrace";
import { Composer, type AgentOption } from "@/components/chat/Composer";
import { TaskArtifactsPanel } from "@/components/artifacts/TaskArtifactsPanel";
import { extractArtifacts } from "@/lib/artifacts";
import { formatMessageWithAttachments, type ChatAttachment } from "@/lib/attachments";
import {
  stashPendingMessage,
  takePendingMessage,
} from "@/lib/pending-message";
import {
  getProjectFile,
  getTask,
  listCustomAgents,
  listProjectFiles,
  listTaskAttachments,
  searchKnowledge,
  updateTask,
  uploadTaskAttachments,
  type KnowledgeChunk,
  type ProjectFileMeta,
  type TaskAttachmentMeta,
} from "@/lib/api";
import { formatKnowledgeContext, uniqueKnowledgeSourceNames } from "@/lib/knowledge";
import { tabFromSearch, hrefForTab, type ChatTab } from "@/lib/chat-tab";
import { clearDraft, readDraft, taskDraftKey, writeDraft } from "@/lib/draft-storage";
import { useChat } from "@/lib/use-chat";
import {
  MODEL_REQUIRED_MESSAGE,
  useModelConfig,
} from "@/lib/use-model-config";
import { ModelConfigNotice } from "@/components/chat/ModelConfigNotice";
import { SessionMonitor } from "@/components/sessions/SessionMonitor";

export default function TaskPage({ params }: { params: Promise<{ taskId: string }> }) {
  const { taskId } = use(params);
  // key=taskId：切换任务时整棵子树重挂载，旧任务的 busy/messages/流闭包随卸载废弃，
  // 杜绝跨任务事件串台与历史覆盖竞态（A 的流仍在后台跑到结束——Phase 1 接受的取舍）。
  return <TaskChat key={taskId} taskId={taskId} />;
}

function TaskChat({ taskId }: { taskId: string }) {
  const { messages, busy, send, stop, deleteTurn, respondToApproval, regenerate } = useChat(taskId);
  const modelConfig = useModelConfig();
  // Composer 受控化：编辑操作把气泡内容回填进输入框；提交后清空由父负责（受控模式自清职责在父）。
  const [draft, setDraft] = useState("");
  const [attachments, setAttachments] = useState<ChatAttachment[]>([]);
  const [uploadedFiles, setUploadedFiles] = useState<TaskAttachmentMeta[]>([]);
  const [projectId, setProjectId] = useState<string | null>(null);
  const [projectFiles, setProjectFiles] = useState<ProjectFileMeta[]>([]);
  const [knowledgeSources, setKnowledgeSources] = useState<KnowledgeChunk[]>([]);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [draftLoaded, setDraftLoaded] = useState(false);
  const [modelError, setModelError] = useState<string | null>(null);
  // 回填后聚焦的触发计数：同一内容再次编辑也要重新聚焦，用 nonce 而非直接比对 draft
  const [focusNonce, setFocusNonce] = useState(0);
  // 用户自建 Agent 的绑定（默认 Agent 为 null）；取不到只是不显示标签，不影响对话
  const [agent, setAgent] = useState<AgentOption | null>(null);
  // 可 @ 选择的自建 Agent 列表
  const [agents, setAgents] = useState<AgentOption[]>([]);
  const router = useRouter();
  const pathname = usePathname();
  const [view, setView] = useState<ChatTab>("chat");
  const [showArtifacts, setShowArtifacts] = useState(true);
  const artifacts = useMemo(() => extractArtifacts(messages), [messages]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setView(tabFromSearch(window.location.search));
  }, []);

  const selectTab = (tab: ChatTab) => {
    setView(tab);
    router.replace(hrefForTab(pathname, tab), { scroll: false });
  };

  // 任务草稿按 taskId 持久化：切换任务或刷新后仍可继续写；发送成功才清空。
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setDraft(readDraft(taskDraftKey(taskId)));
    setDraftLoaded(true);
  }, [taskId]);

  useEffect(() => {
    if (!draftLoaded) return;
    writeDraft(taskDraftKey(taskId), draft);
  }, [draft, draftLoaded, taskId]);

  useEffect(() => {
    let cancelled = false;
    listTaskAttachments(taskId)
      .then((files) => {
        if (!cancelled) setUploadedFiles(files);
      })
      .catch(() => undefined);
    getTask(taskId)
      .then((task) => {
        if (cancelled) return;
        setAgent(task.agent_id && task.agent_name ? { id: task.agent_id, name: task.agent_name } : null);
        setProjectId(task.project_id ?? null);
        if (task.project_id) {
          void listProjectFiles(task.project_id)
            .then((files) => {
              if (!cancelled) setProjectFiles(files);
            })
            .catch(() => undefined);
        } else {
          setProjectFiles([]);
        }
      })
      .catch(() => undefined);
    listCustomAgents()
      .then((list) => {
        if (!cancelled) setAgents(list.map((a) => ({ id: a.id, name: a.name })));
      })
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, [taskId]);

  // 换绑/解绑 Agent：PATCH 任务后按服务端返回的 agent_name 落状态，失败保持原绑定不变。
  const handleSelectAgent = (next: AgentOption | null) => {
    void updateTask(taskId, { agent_id: next?.id ?? null })
      .then((task) =>
        setAgent(task.agent_id && task.agent_name ? { id: task.agent_id, name: task.agent_name } : null),
      )
      .catch(() => undefined);
  };

  // 首页首发消息交接：先取（取即删）再发，StrictMode 双跑 effect 时第二次 take 返回 null，
  // 不会重复发送。send 引用稳定（useCallback 仅依赖 taskId），列入 deps 满足 exhaustive-deps。
  useEffect(() => {
    if (modelConfig.status === "loading") return;
    const pending = takePendingMessage(taskId);
    if (!pending) return;
    if (modelConfig.status === "missing") {
      // Keep the first message for this task until a model is configured.
      stashPendingMessage(taskId, pending);
      return;
    }
    void send(pending);
  }, [modelConfig.status, taskId, send]);

  const ensureModelReady = async (): Promise<boolean> => {
    const ready = await modelConfig.ensureConfigured();
    setModelError(ready ? null : MODEL_REQUIRED_MESSAGE);
    return ready;
  };

  const handleSend = async (text: string, files: ChatAttachment[] = []) => {
    if (!(await ensureModelReady())) return;
    let chunks: KnowledgeChunk[] = [];
    if (text.trim()) {
      try {
        chunks = await searchKnowledge(text, { taskId, projectId });
      } catch {
        chunks = [];
      }
    }
    setKnowledgeSources(chunks);
    const attachmentMessage = formatMessageWithAttachments(text, files);
    const knowledgeContext = formatKnowledgeContext(chunks);
    const outgoing = [knowledgeContext, attachmentMessage].filter(Boolean).join("\n\n");
    try {
      if (files.length > 0) {
        await uploadTaskAttachments(taskId, files);
        setUploadError(null);
        setUploadedFiles(await listTaskAttachments(taskId));
      }
    } catch (error) {
      setUploadError(error instanceof Error ? `附件上传失败：${error.message}` : "附件上传失败，请重试");
      return;
    }
    setDraft(""); // 受控提交父层清空（与 HomeComposer 同一范式）
    setAttachments([]);
    clearDraft(taskDraftKey(taskId));
    void send(outgoing);
  };

  const handleReferenceProjectFile = async (file: ProjectFileMeta) => {
    if (!projectId) return;
    const attachmentId = `project:${file.id}`;
    if (attachments.some((item) => item.id === attachmentId)) return;
    try {
      const detail = await getProjectFile(projectId, file.id);
      setAttachments((prev) => [
        ...prev,
        {
          id: attachmentId,
          name: detail.name,
          size: detail.size,
          type: detail.mime_type,
          content: detail.content,
        },
      ]);
      setUploadError(null);
    } catch {
      setUploadError(`引用项目文件失败：${file.name}`);
    }
  };

  const handleEditUser = (content: string) => {
    setDraft(content);
    setFocusNonce((n) => n + 1);
  };

  return (
    // 滚动容器（MessageList 的 ol）铺满整个内容区：鼠标在右侧区域任意处都能滚动对话。
    // 列宽约束下放到各消息行与 Composer 外壳，视觉与原先 max-w-3xl 居中完全一致。
    <section className="flex h-full flex-col">
      <div
        role="tablist"
        aria-label="对话视图"
        className="flex shrink-0 items-center justify-between gap-1 border-b border-border px-4 py-1.5"
      >
        <div className="flex items-center gap-1">
          {(["chat", "trace"] as const).map((id) => (
            <button
              key={id}
              type="button"
              role="tab"
              onClick={() => selectTab(id)}
              aria-selected={view === id}
              className={`rounded-md px-3 py-1 text-sm ${view === id ? "bg-sidebar font-medium text-text" : "text-text-secondary hover:bg-sidebar hover:text-text"}`}
            >
              {id === "chat" ? "对话" : "轨迹"}
            </button>
          ))}
        </div>
        {view === "chat" && (
          <button
            type="button"
            onClick={() => setShowArtifacts((value) => !value)}
            aria-expanded={showArtifacts}
            className="rounded-md px-2 py-1 text-xs text-text-secondary hover:bg-sidebar hover:text-text"
          >
            产物{artifacts.length > 0 ? ` (${artifacts.length})` : ""}
          </button>
        )}
      </div>
      {modelConfig.status === "missing" && (
        <div className="mx-auto w-full max-w-3xl shrink-0 px-4 pt-4">
          <ModelConfigNotice />
        </div>
      )}
      {modelError && (
        <p
          role="alert"
          className="mx-auto w-full max-w-3xl shrink-0 px-4 pt-2 text-xs text-red-500"
        >
          {modelError}
        </p>
      )}
      {uploadError && (
        <p
          role="alert"
          className="mx-auto w-full max-w-3xl shrink-0 px-4 pt-2 text-xs text-red-500"
        >
          {uploadError}
        </p>
      )}
      {view === "chat" ? (
        <div className="flex min-h-0 flex-1">
          <div className="flex min-w-0 flex-1 flex-col">
            <MessageList
              messages={messages}
              taskId={taskId}
              busy={busy}
              onEditUser={handleEditUser}
              onDeleteTurn={(messageId) => void deleteTurn(messageId)}
              onPickSuggestion={(text) => {
                void ensureModelReady().then((ready) => {
                  if (ready) void send(text);
                });
              }}
              onApproval={(approvalId, approved) => void respondToApproval(approvalId, approved)}
              onRegenerate={(messageId) => {
                void ensureModelReady().then((ready) => {
                  if (ready) void regenerate(messageId);
                });
              }}
            />
            {knowledgeSources.length > 0 && (
              <div className="mx-auto w-full max-w-3xl px-4 pb-1 text-xs text-text-secondary">
                知识库引用：
                {uniqueKnowledgeSourceNames(knowledgeSources).map((name, index, names) => (
                  <span key={name} title={knowledgeSources.find((item) => item.name === name)?.content}>
                    {name}{index < names.length - 1 ? "、" : ""}
                  </span>
                ))}
              </div>
            )}
            {projectFiles.length > 0 && (
              <div className="mx-auto flex w-full max-w-3xl flex-wrap items-center gap-1.5 px-4 pb-1 text-xs text-text-secondary">
                <span>项目文件：</span>
                {projectFiles.map((file) => (
                  <button
                    key={file.id}
                    type="button"
                    onClick={() => void handleReferenceProjectFile(file)}
                    title={`引用 ${file.name}`}
                    className="max-w-[14rem] truncate rounded-full border border-border bg-surface px-2 py-0.5 hover:border-text-secondary hover:text-text"
                  >
                    + {file.name}
                  </button>
                ))}
              </div>
            )}
            <div className="mx-auto w-full max-w-3xl">
              <Composer
                onSend={(text) => void handleSend(text)}
                disabled={busy}
                onStop={stop}
                value={draft}
                onChange={setDraft}
                focusNonce={focusNonce}
                agent={agent}
                agents={agents}
                onSelectAgent={handleSelectAgent}
                attachments={attachments}
                onAttachmentsChange={setAttachments}
              />
            </div>
          </div>
          {showArtifacts && (
            <TaskArtifactsPanel
              messages={messages}
              taskId={taskId}
              uploadedFiles={uploadedFiles}
              onClose={() => setShowArtifacts(false)}
            />
          )}
        </div>
      ) : (
        <>
          {/* 轨迹就是本次 Agent 会话的关键信息：session 状态/用量/能力/事件与轮次轨迹同屏。 */}
          <SessionMonitor taskId={taskId} />
          <AgentTrace messages={messages} busy={busy} />
        </>
      )}
    </section>
  );
}
