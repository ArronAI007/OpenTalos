"use client";

import { ModelControlPlane } from "@/components/providers/ModelControlPlane";

export default function ProvidersPage() {
  return (
    <section className="p-6">
      <h1 className="mb-2 text-xl font-semibold">供应商</h1>
      <p className="mb-6 text-sm text-text-secondary">
        统一管理聊天、Embedding、Gateway 和路由所需的 Provider 账号与模型。
      </p>
      <ModelControlPlane />
    </section>
  );
}
