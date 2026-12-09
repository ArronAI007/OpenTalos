"use client";

import { useSyncExternalStore } from "react";

import { listTasks, type Task } from "./api";

// 侧栏“最近对话”、首页“最近对话”和任务标题共用同一份任务列表：
// 任何一处重命名/固定/删除/归档后，其他位置立即看到一致结果，而不是各自拉一份。
let tasks: Task[] | null = null;
let inFlight: Promise<void> | null = null;
const listeners = new Set<() => void>();

function emit(): void {
  for (const listener of listeners) listener();
}

export function getTasksSnapshot(): Task[] | null {
  return tasks;
}

export function subscribeTasks(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function replaceTasks(next: Task[]): void {
  tasks = next;
  emit();
}

export function updateTask(updated: Task): void {
  if (tasks === null) return;
  replaceTasks(tasks.map((task) => (task.id === updated.id ? updated : task)));
}

export function updateTaskTitle(taskId: string, title: string): void {
  if (tasks === null) return;
  replaceTasks(tasks.map((task) => (task.id === taskId ? { ...task, title } : task)));
}

export function removeTask(taskId: string): void {
  if (tasks === null) return;
  replaceTasks(tasks.filter((task) => task.id !== taskId));
}

export function loadTasks(force = false): Promise<void> {
  if (!force && (tasks !== null || inFlight)) {
    return inFlight ?? Promise.resolve();
  }
  const request = listTasks()
    .then((next) => {
      replaceTasks(next);
    })
    .catch(() => {
      if (tasks === null) replaceTasks([]);
    })
    .finally(() => {
      if (inFlight === request) inFlight = null;
    });
  inFlight = request;
  return request;
}

// SSR 阶段没有数据；客户端挂载后由调用方触发 loadTasks。
export function useTasks(): Task[] | null {
  return useSyncExternalStore(subscribeTasks, getTasksSnapshot, () => null);
}
