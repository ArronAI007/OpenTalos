"use client";

import { useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";

import { tabFromSearch, hrefForTab, type ChatTab } from "@/lib/chat-tab";
import { HomeComposer } from "@/components/chat/HomeComposer";
import { HomeRecent } from "@/components/chat/HomeRecent";
import { HomeTrace } from "@/components/chat/HomeTrace";

export default function Home() {
  const router = useRouter();
  const pathname = usePathname();
  const [view, setView] = useState<ChatTab>("chat");

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setView(tabFromSearch(window.location.search));
  }, []);

  const selectTab = (tab: ChatTab) => {
    setView(tab);
    router.replace(hrefForTab(pathname, tab), { scroll: false });
  };
  return (
    <section className="flex h-full min-h-0 flex-col">
      <div
        role="tablist"
        aria-label="对话视图"
        className="flex shrink-0 items-center gap-1 border-b border-border px-4 py-1.5"
      >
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
      {view === "chat" ? (
        <>
          <div className="flex flex-1 flex-col items-center justify-center gap-4 overflow-y-auto py-6">
            <h1 className="text-2xl font-semibold">给 OpenTalos 一个任务</h1>
            <p className="text-sm text-text-secondary">直接在下方输入，发送即开始</p>
            <HomeRecent />
          </div>
          <HomeComposer />
        </>
      ) : (
        <HomeTrace />
      )}
    </section>
  );
}
