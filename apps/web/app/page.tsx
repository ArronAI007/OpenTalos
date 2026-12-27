"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { tabFromSearch, type ChatTab } from "@/lib/chat-tab";
import { HomeComposer } from "@/components/chat/HomeComposer";
import { HomeRecent } from "@/components/chat/HomeRecent";
import { HomeTrace } from "@/components/chat/HomeTrace";
import { OnboardingWizard } from "@/components/onboarding/OnboardingWizard";

export default function Home() {
  const [view, setView] = useState<ChatTab>("chat");

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setView(tabFromSearch(window.location.search));
  }, []);

  // 新对话页不是会话界面：“对话 / 轨迹”只在进入具体会话（/t/<id>）后才出现。
  // /?tab=trace 与 /runs 的兼容跳转仍落到任务轨迹视图，并保留返回新对话的入口。
  if (view === "trace") {
    return (
      <section className="flex h-full min-h-0 flex-col">
        <div className="flex shrink-0 items-center border-b border-border px-4 py-1.5">
          <Link
            href="/"
            className="rounded-md px-3 py-1 text-sm text-text-secondary hover:bg-sidebar hover:text-text"
          >
            返回新对话
          </Link>
        </div>
        <HomeTrace />
      </section>
    );
  }

  return (
    <section className="flex h-full min-h-0 flex-col overflow-y-auto">
      <OnboardingWizard />
      <div className="mx-auto flex w-full max-w-4xl flex-1 flex-col items-center justify-center gap-5 px-4 py-8">
        <div className="px-4 text-center">
          <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">OpenTalos，我帮你</h1>
          <p className="mt-2 text-sm text-text-secondary">从一句话开始，把任务变成可交付的结果</p>
        </div>
        <HomeComposer />
        <HomeRecent />
      </div>
    </section>
  );
}
