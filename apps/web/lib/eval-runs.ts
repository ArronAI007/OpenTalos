// 评估任务在服务端后台运行，页面卸载（切换左侧栏）不会中断它。
// 因此"进行中的任务"必须能从服务端重新发现，而不是只靠页面内的局部状态。
import type { AgentEvalRunSummary } from "./agenteval-api";

export function isActiveRun(run: { status: string }): boolean {
  return run.status === "queued" || run.status === "running";
}

/**
 * 用服务端最新列表刷新已跟踪的运行，并补上在页面之外启动 / 仍在进行的运行。
 * 已完成的条目保留在列表里，进度条需要"已完成 N / 总计 M"的计数。
 */
export function mergeActiveRuns(
  current: AgentEvalRunSummary[],
  serverRuns: AgentEvalRunSummary[]
): AgentEvalRunSummary[] {
  const byId = new Map(serverRuns.map((run) => [run.id, run]));
  const refreshed = current.map((run) => byId.get(run.id) ?? run);
  const known = new Set(refreshed.map((run) => run.id));
  const discovered = serverRuns.filter(
    (run) => isActiveRun(run) && !known.has(run.id)
  );
  return discovered.length ? [...refreshed, ...discovered] : refreshed;
}

/** 一批任务从"有进行中"变为"全部结束"时返回 true，用于刷新排行榜。 */
export function batchSettled(
  previousInFlight: ReadonlySet<string>,
  nextInFlight: readonly { id: string }[]
): boolean {
  return previousInFlight.size > 0 && nextInFlight.length === 0;
}

/**
 * 按给定时间字段倒序（最新的在最上面），时间缺失 / 非法的行放到最后。
 */
export function sortByTimeDesc<T>(
  rows: readonly T[],
  getTime: (row: T) => string | null | undefined
): T[] {
  return [...rows].sort((left, right) => {
    const a = sortableTime(getTime(left));
    const b = sortableTime(getTime(right));
    if (a === b) return 0;
    // 没有时间的结果排在最下面，而不是被当成"最早"。
    if (a === null) return 1;
    if (b === null) return -1;
    return b - a;
  });
}

/**
 * 评估结果按最近运行时间倒序展示。
 * 排名列仍是通过率排名，两者是不同维度：这里只决定行的先后顺序。
 */
export function sortByRecentRun<
  T extends { last_run_at: string | null | undefined },
>(rows: readonly T[]): T[] {
  return sortByTimeDesc(rows, (row) => row.last_run_at);
}

function sortableTime(value: string | null | undefined): number | null {
  if (!value) return null;
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? null : parsed;
}
