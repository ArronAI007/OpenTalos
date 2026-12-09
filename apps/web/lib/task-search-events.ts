// 首页“全部任务”与侧栏搜索弹窗没有父子关系：用原生事件解耦，避免为一次打开动作引入全局状态。
export const OPEN_TASK_SEARCH_EVENT = "opentalos:open-task-search";

export function requestTaskSearch(): void {
  window.dispatchEvent(new Event(OPEN_TASK_SEARCH_EVENT));
}
