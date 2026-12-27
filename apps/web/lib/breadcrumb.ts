import { navigationItemForPath } from "./navigation";

export interface Breadcrumb {
  section: string;
  label: string;
}

// 任务页的浏览层级仍是“工作台 / 新建任务”，但标题必须能区分具体任务：
// 标题加载失败或尚未生成时回退到导航标签，避免面包屑闪成空白。
export function breadcrumbForPath(
  pathname: string,
  taskTitle: string | null | undefined,
): Breadcrumb | null {
  const current = navigationItemForPath(pathname);
  if (current === null) return null;
  if (pathname.startsWith("/t/") && taskTitle?.trim()) {
    return { ...current, label: taskTitle.trim() };
  }
  return current;
}
