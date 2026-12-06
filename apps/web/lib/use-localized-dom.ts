"use client";

import { useEffect, useRef, type RefObject } from "react";

export type Language = "zh" | "en";

const EN: Record<string, string> = {
  "常规": "General",
  "额度": "Allowance",
  "网络与共享": "Network & sharing",
  "模型": "Models",
  "隐私": "Privacy",
  "可观测性": "Observability",
  "同步与备份": "Sync & backup",
  "关于": "About",
  "设置": "Settings",
  "界面语言": "Interface language",
  "简体中文": "Simplified Chinese",
  "主题": "Theme",
  "跟随系统": "Follow system",
  "浅色": "Light",
  "深色": "Dark",
  "明暗": "Appearance",
  "强调色": "Accent color",
  "恢复默认": "Restore default",
  "字号": "Text size",
  "小": "Small",
  "标准": "Normal",
  "大": "Large",
  "减少动画": "Reduce motion",
  "对比度": "Contrast",
  "增强": "More",
  "背景图片 URL": "Background image URL",
  "界面字体": "Interface font",
  "代码字体": "Code font",
  "侧栏与页头": "Sidebar & header",
  "显示项目切换": "Show project switcher",
  "显示供应商搜索": "Show provider search",
  "菜单栏/托盘显示额度": "Show allowance in menu bar",
  "菜单栏/托盘显示金额": "Show cost in menu bar",
  "额度显示": "Allowance display",
  "已用": "Used",
  "剩余": "Remaining",
  "币种": "Currency",
  "一天从几点开始": "Day starts at",
  "数字单位": "Number units",
  "刷新": "Refresh",
  "刷新方式": "Refresh mode",
  "自动": "Automatic",
  "仅手动": "Manual only",
  "刷新间隔": "Refresh interval",
  "菜单栏与高级": "Menu bar & advanced",
  "菜单栏窗口": "Menu bar windows",
  "菜单栏刷新间隔": "Menu bar refresh",
  "菜单栏显示 Logo": "Show logos in menu bar",
  "菜单栏显示 Magpie 图标": "Show Magpie icon",
  "菜单栏显示 Claude Logo": "Show Claude logo",
  "菜单栏显示 Pace": "Show pace",
  "菜单栏显示金额": "Show cost",
  "菜单栏显示数字": "Show numbers",
  "汇总币种": "Total currency",
  "额度卡详情": "Allowance card details",
  "In 不计缓存": "In excludes cache",
  "时区": "Time zone",
  "提醒": "Alerts",
  "启用提醒": "Enable alerts",
  "每日成本": "Daily cost",
  "每日 Token": "Daily tokens",
  "额度剩余 %": "Allowance remaining %",
  "低余额阈值": "Low balance threshold",
  "重置提醒": "Reset reminder",
  "提前": "Before",
  "任务完成提醒": "Task done alert",
  "延迟": "Delay",
  "立即": "Immediately",
  "Webhook URL": "Webhook URL",
  "代理": "Proxy",
  "全局代理": "Global proxy",
  "插件下载代理": "Plugin download proxy",
  "应用更新代理": "App update proxy",
  "测试代理": "Test proxy",
  "更新与共享": "Updates & sharing",
  "更新来源": "Update source",
  "自动会先试官网，再回退 GitHub。": "Tries the website first, then GitHub.",
  "启动时检查更新": "Check for updates on launch",
  "高级网络": "Advanced network",
  "GitHub Token": "GitHub token",
  "命名代理 JSON": "Named proxies JSON",
  "模型 ID 不带 Provider": "Bare model IDs",
  "模型来源": "Model sources",
  "Agent 与资源": "Agents & resources",
  "模型高级": "Advanced models",
  "图片": "Images",
  "图片模型": "Image model",
  "图片生成工具": "Image generation tool",
  "Web 搜索": "Web search",
  "搜索模型": "Search model",
  "搜索 Key": "Search keys",
  "快速检查": "Quick check",
  "模型检查": "Model check",
  "运行健康": "Runtime health",
  "回复": "Replies",
  "回复风格": "Reply style",
  "简洁": "Concise",
  "详细": "Detailed",
  "路由": "Routing",
  "默认聊天模型": "Default chat model",
  "路由设置": "Routing settings",
  "路由组": "Routing groups",
  "禁用模型": "Disabled models",
  "禁用规则": "Disabled rules",
  "名称前显示 Provider": "Provider before name",
  "模型 ID 作为名称": "Model ID as name",
  "模型名称中显示 Provider": "Show provider in model names",
  "供应商目录": "Provider directory",
  "隐私与共享": "Privacy & sharing",
  "隐私与脱敏": "Privacy & redaction",
  "安全与共享": "Security & sharing",
  "本地优先": "Local first",
  "可观测性与审计": "Observability & audit",
  "运行记录": "Run history",
  "用量账本": "Usage ledger",
  "更多隐私控制": "More privacy controls",
  "订阅账号发现": "Subscription discovery",
  "Agent 会话历史": "Agent session history",
  "Gateway 请求记录": "Gateway request log",
  "OTLP 导出": "OTLP export",
  "启用后台导出": "Enable background export",
  "批量大小": "Batch size",
  "请求头": "Headers",
  "立即导出": "Export now",
  "账本": "Ledger",
  "用量页": "Usage",
  "设置备份": "Settings backup",
  "导出设置 JSON": "Export settings JSON",
  "导入设置 JSON": "Import settings JSON",
  "恢复默认设置": "Reset settings",
  "同步服务": "Sync service",
  "同步方式": "Sync method",
  "未启用": "Disabled",
  "备份归档": "Backup archive",
  "应用更新": "App update",
  "检查更新": "Check for updates",
  "下载更新": "Download update",
  "重启并安装": "Restart & install",
  "关于 OpenTalos": "About OpenTalos",
  "显示": "Display",
  "高级": "Advanced",
  "对话": "Chat",
  "会话": "Conversations",
  "资源库": "Library",
  "订阅": "Subscriptions",
  "用量": "Usage",
  "工作台": "Workbench",
  "使用": "Use",
  "观测": "Observability",
};

const ATTRS = ["placeholder", "aria-label", "title"] as const;

function translated(value: string): string | null {
  const trimmed = value.trim();
  const hit = EN[trimmed];
  if (!hit) return null;
  return value.replace(trimmed, hit);
}

export function useLocalizedDom(
  rootRef: RefObject<HTMLElement | null>,
  language: Language
) {
  const originalsRef = useRef(new WeakMap<Text, string>());
  const attrOriginalsRef = useRef(new WeakMap<Element, Map<string, string>>());

  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const originals = originalsRef.current;
    const attrOriginals = attrOriginalsRef.current;

    const translateText = (node: Text) => {
      if (!originals.has(node)) originals.set(node, node.data);
      const source = originals.get(node) ?? node.data;
      if (language === "en") {
        const hit = translated(source);
        if (hit !== null) node.data = hit;
      } else {
        node.data = source;
      }
    };

    const translateElement = (element: Element) => {
      if (["SCRIPT", "STYLE", "CODE", "PRE", "TEXTAREA"].includes(element.tagName)) return;
      if (element.closest("[data-no-i18n]")) return;
      for (const attr of ATTRS) {
        const value = element.getAttribute(attr);
        if (!value) continue;
        let stored = attrOriginals.get(element);
        if (!stored) {
          stored = new Map();
          attrOriginals.set(element, stored);
        }
        if (!stored.has(attr)) stored.set(attr, value);
        const source = stored.get(attr) ?? value;
        if (language === "en") {
          const hit = translated(source);
          if (hit !== null) element.setAttribute(attr, hit);
        } else {
          element.setAttribute(attr, source);
        }
      }
    };

    const walk = (node: Node) => {
      if (node.nodeType === Node.TEXT_NODE) {
        translateText(node as Text);
        return;
      }
      if (node.nodeType !== Node.ELEMENT_NODE) return;
      const element = node as Element;
      if (element.closest("[data-no-i18n]")) return;
      translateElement(element);
      element.childNodes.forEach(walk);
    };

    walk(root);
    if (language !== "en") return;
    const observer = new MutationObserver((mutations) => {
      for (const mutation of mutations) {
        mutation.addedNodes.forEach(walk);
      }
    });
    observer.observe(root, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, [rootRef, language]);
}
