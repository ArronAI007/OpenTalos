"use client";

import { useEffect, useState } from "react";

import { HomeComposer } from "@/components/chat/HomeComposer";
import { HomeTrace } from "@/components/chat/HomeTrace";
import { RunsPanel } from "@/components/runs/RunsPanel";

type HomeView = "chat" | "trace" | "runs";

export default function Home() {
  const [view, setView] = useState<HomeView>("chat");

  useEffect(() => {
    const requested = new URLSearchParams(window.location.search).get("tab");
    if (requested === "trace" || requested === "runs") {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setView(requested);
    }
  }, []);
  return (
    <section className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 items-center gap-1 border-b border-border px-4 py-1.5">
        {(["chat", "trace", "runs"] as const).map((id) => (
          <button
            key={id}
            type="button"
            onClick={() => setView(id)}
            aria-current={view === id ? "page" : undefined}
            className={`rounded-md px-3 py-1 text-sm ${view === id ? "bg-sidebar font-medium text-text" : "text-text-secondary hover:bg-sidebar hover:text-text"}`}
          >
            {id === "chat" ? "对话" : id === "trace" ? "轨迹" : "运行记录"}
          </button>
        ))}
      </div>
      {view === "chat" ? (
        <>
          <div className="flex flex-1 flex-col items-center justify-center gap-4">
            <h1 className="text-2xl font-semibold">给 OpenTalos 一个任务</h1>
            <p className="text-sm text-text-secondary">直接在下方输入，发送即开始</p>
          </div>
          <HomeComposer />
        </>
      ) : view === "trace" ? (
        <HomeTrace />
      ) : (
        <div className="min-h-0 flex-1 overflow-y-auto">
          <RunsPanel />
        </div>
      )}
    </section>
  );
}
