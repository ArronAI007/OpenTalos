"use client";

import { ModelControlPlane } from "@/components/providers/ModelControlPlane";

export default function ProvidersPage() {
  return (
    <section className="p-6">
      <p className="mb-6 text-sm text-text-secondary">
        统一管理聊天、Embedding、Gateway 和路由所需的 Provider 账号与模型。
      </p>
      <ModelControlPlane />
    </section>
  );
}
