// Cmd+K（macOS）/ Ctrl+K（其他平台）打开任务搜索；带 Alt 的组合留给系统/输入法。
export function isTaskSearchShortcut(event: {
  key: string;
  metaKey: boolean;
  ctrlKey: boolean;
  altKey?: boolean;
}): boolean {
  return (
    event.key.toLowerCase() === "k" &&
    (event.metaKey || event.ctrlKey) &&
    !event.altKey
  );
}
