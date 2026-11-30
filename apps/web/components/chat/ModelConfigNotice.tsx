import Link from "next/link";

import { KeyIcon } from "@/components/ui/icons";

export function ModelConfigNotice({ className = "" }: { className?: string }) {
  return (
    <div
      role="alert"
      className={`flex flex-wrap items-center gap-3 rounded-lg border border-amber-500/35 bg-amber-500/10 px-4 py-3 text-sm text-amber-900 dark:text-amber-100 ${className}`}
    >
      <KeyIcon width={16} height={16} className="shrink-0" />
      <div className="min-w-0 flex-1">
        <p className="font-medium">尚未配置大模型</p>
        <p className="mt-0.5 text-xs opacity-80">
          请先添加并启用聊天模型。配置完成前不会创建或发送消息。
        </p>
      </div>
      <Link
        href="/providers"
        className="rounded-lg border border-amber-500/40 bg-surface px-3 py-1.5 text-xs font-medium text-text hover:bg-sidebar"
      >
        前往供应商配置
      </Link>
    </div>
  );
}
