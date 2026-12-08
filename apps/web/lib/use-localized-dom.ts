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
  "Agent 与资源备份": "Agents & resources backup",
  "GPU 渲染": "GPU rendering",
  "Gateway Keys、局域网共享、TLS/mTLS": "Gateway Keys, LAN sharing, TLS/mTLS",
  "JSON，例如 Authorization。": "JSON, e.g. Authorization.",
  "K/M/B 或 万/亿。": "K/M/B or 万/亿.",
  "Magpie 隐私页中对应到 OpenTalos 的入口。": "OpenTalos entry points for the Magpie privacy page.",
  "OTLP 导出失败": "OTLP export failed",
  "Provider 目录和模型来源。": "Provider directory and model sources.",
  "Provider 账号和模型配置": "Provider accounts and model configuration",
  "S3 兼容": "S3 compatible",
  "SF Pro / 系统": "SF Pro / System",
  "WebDAV / S3 / GitHub 真实上传与恢复；凭据单独保存，不进入导出。": "Real WebDAV / S3 / GitHub upload and restore; credentials are stored separately and excluded from exports.",
  "WebDAV 地址": "WebDAV URL",
  "WebDAV 密码": "WebDAV password",
  "WebDAV 用户": "WebDAV user",
  "万 / 亿": "10k / 100M",
  "上传失败": "Upload failed",
  "下载并恢复": "Download & restore",
  "下载恢复失败": "Download/restore failed",
  "下载更新失败": "Update download failed",
  "从会话打开终端时使用。": "Used when opening a terminal from a session.",
  "仓库": "Repository",
  "代理测试失败": "Proxy test failed",
  "优先级、失败切换和会话粘性": "Priority, failover, and session stickiness",
  "使用裸模型 id": "Use bare model IDs",
  "例如 *embedding*, gpt-3*": "e.g. *embedding*, gpt-3*",
  "例如 kitty --single-instance；会话目录会作为最后一个参数。": "e.g. kitty --single-instance; the session directory is appended as the last argument.",
  "供应商": "Providers",
  "供应商卡片显示更多或更少的模型徽标。": "Show more or fewer model badges on provider cards.",
  "供应商排在前面": "Providers first",
  "侧栏和供应商页面的显示项。": "Display options for the sidebar and provider page.",
  "保存凭据": "Save credentials",
  "保存凭据失败": "Saving credentials failed",
  "保持唤醒": "Keep awake",
  "全局代理用于模型请求；下载和更新可单独设置。": "The global proxy covers model requests; downloads and updates can override it.",
  "共享与网关": "Sharing & gateway",
  "关闭": "Off",
  "关闭主窗口时询问": "Ask when closing the main window",
  "关闭后只保留菜单栏图标。": "Keep only the menu bar icon when off.",
  "关闭后直接进入主界面。": "Skip straight to the main window when off.",
  "关闭后需要重启应用，切换为软件渲染。": "Restart the app to switch to software rendering.",
  "关闭时不安排自动备份。": "No automatic backups while off.",
  "关闭窗口时先确认是否退出。": "Confirm before quitting when the window closes.",
  "关闭页面过渡和大部分动效。": "Disable page transitions and most animations.",
  "决定模型名如何展示、如何写入 Agent 配置。": "Controls how model names are displayed and written into Agent configs.",
  "凭据": "Credentials",
  "凭据已保存": "Credentials saved",
  "刷新模型并进行真实请求测试": "Refresh models and run a real request test",
  "加密口令": "Encryption passphrase",
  "匹配的模型不会出现在路由候选中。": "Matching models are excluded from routing candidates.",
  "单击托盘图标时的默认动作。": "Default action when the tray icon is clicked.",
  "卡片密度": "Card density",
  "同步提供方": "Sync provider",
  "启动与生命周期": "Startup & lifecycle",
  "启动动画": "Startup animation",
  "启动安装失败": "Starting installation failed",
  "启用 WSL Agent": "Enable WSL agents",
  "在 Windows 下通过 WSL 运行受管 Agent。": "Run managed agents through WSL on Windows.",
  "在供应商页面显示搜索框。": "Show a search box on the provider page.",
  "在侧栏显示项目文件夹和项目分组。": "Show project folders and groups in the sidebar.",
  "在图标上叠加当日 Token 数。": "Overlay today’s token count on the icon.",
  "在快速面板显示今日请求和最近 Session。": "Show today’s requests and recent sessions in the quick panel.",
  "在托盘显示 OpenTalos 图标。": "Show the OpenTalos icon in the tray.",
  "在托盘标题和 Quick Panel 中显示配额摘要。": "Show quota summary in the tray title and Quick Panel.",
  "均衡": "Balanced",
  "增强文字和分隔线对比。": "Increase text and divider contrast.",
  "外部 Agent 配置事务和恢复": "External Agent config transactions and restore",
  "宋体 Songti SC": "Songti SC",
  "完整": "Full",
  "对象前缀": "Object prefix",
  "导入设置失败": "Importing settings failed",
  "导出或导入 OpenTalos 应用设置。": "Export or import OpenTalos application settings.",
  "导出设置失败": "Exporting settings failed",
  "局域网分享、密钥和权限": "LAN sharing, keys, and permissions",
  "已保存；桌面端运行时会注册该快捷键": "Saved; the shortcut registers while the desktop app runs",
  "已恢复默认设置": "Default settings restored",
  "已清除快捷键": "Shortcut cleared",
  "常驻 Dock": "Keep in Dock",
  "应用桌面设置失败": "Applying desktop setting failed",
  "应用运行期间阻止系统休眠。": "Prevent system sleep while the app runs.",
  "开启": "On",
  "开机启动": "Open at login",
  "开机启动、退出行为和系统集成；不可用项会说明原因。": "Startup, quit behavior, and system integration; unavailable items explain why.",
  "当前版本": "Current version",
  "影响整个界面的基准字号。": "Base font size for the whole interface.",
  "快捷键已注册": "Shortcut registered",
  "快捷键注册失败": "Shortcut registration failed",
  "快速面板与启动": "Quick panel & startup",
  "快速面板快捷键": "Quick panel shortcut",
  "恢复默认设置失败": "Restoring defaults failed",
  "恢复默认设置？代理和外观偏好会被重置。": "Restore default settings? Proxy and appearance preferences will be reset.",
  "成本展示币种；价格在模型价格页维护。": "Currency for displayed costs; prices live on the model price page.",
  "打开主窗口": "Open main window",
  "打开快速面板": "Open quick panel",
  "托盘读取用量的间隔，单位分钟。": "How often the tray reads usage, in minutes.",
  "扫描本机 Claude / ChatGPT / Copilot 等登录态": "Scan local Claude / ChatGPT / Copilot sign-ins",
  "技能、MCP、记忆、插件和备份": "Skills, MCP, memory, plugins, and backups",
  "把红/绿语义色换成更易区分的配色。": "Replace red/green semantic colors with a more distinguishable palette.",
  "把脱敏后的请求用量发送到 OTLP/HTTP collector。": "Send redacted request usage to an OTLP/HTTP collector.",
  "按组分配、权重和嵌套组": "Per-group allocation, weights, and nested groups",
  "按钮、链接和选中态使用这个颜色。": "Used by buttons, links, and selected states.",
  "控制菜单栏图标元素、显示窗口和面板入口。": "Control menu bar icon elements, visible windows, and the panel entry.",
  "数据目录": "Data directory",
  "无": "None",
  "无记录": "No record",
  "日统计和告警的切分时间。": "Day boundary for daily stats and alerts.",
  "显示为 provider/model。": "Shown as provider/model.",
  "显示估算成本和币种。": "Show estimated cost and currency.",
  "显示图标": "Show icon",
  "显示数字徽标": "Show number badge",
  "显示节奏条": "Show pace bar",
  "服务状态": "Service status",
  "未知": "Unknown",
  "本地优先的 Agent 工作台。": "A local-first agent workbench.",
  "本地网络安全和访问入口。": "Local network security and entry points.",
  "本机": "This machine",
  "查看 API、Gateway 和运行记录": "View API, gateway, and run history",
  "查看本地 Agent 会话和来源": "Browse local Agent sessions and sources",
  "检查、下载并安装新版本。": "Check, download, and install new versions.",
  "检查更新失败": "Update check failed",
  "楷体 Kaiti SC": "Kaiti SC",
  "模型列表按供应商分组排序。": "Group and sort the model list by provider.",
  "模型名包含供应商": "Include provider in model names",
  "模型显示与命名": "Model display & naming",
  "正在读取客户端版本": "Reading client version",
  "正在重启并安装更新…": "Restarting and installing the update…",
  "正常退出时把托管的 Agent 配置恢复到启动前。": "Restore managed Agent configs to their pre-launch state on a normal quit.",
  "每 300 秒增量导出一次。": "Export incrementally every 300 seconds.",
  "每个请求包含的日志条数。": "Log entries included per request.",
  "测试连接": "Test connection",
  "点击托盘": "Tray click action",
  "用进度条表示当日成本节奏。": "Show today’s cost pace as a progress bar.",
  "用量统计按该时区分桶；留空跟随系统。": "Bucket usage by this time zone; leave empty to follow the system.",
  "用量页输入列与摘要扣除缓存读取。": "Subtract cache reads from the input column and summary on the usage page.",
  "界面": "Interface",
  "界面、/v1/models 与 Agent 配置都去掉供应商前缀。": "Strip the provider prefix from the UI, /v1/models, and Agent configs.",
  "留空使用默认 gpt-image-1；填写 provider/model 或裸 id。": "Leave empty for gpt-image-1; enter provider/model or a bare ID.",
  "留空表示不修改；保存后只显示是否已设置。": "Leave blank to keep the current value; only whether it is set is shown afterwards.",
  "登录系统后自动启动 OpenTalos。": "Start OpenTalos automatically after you log in.",
  "目录": "Directory",
  "立即上传": "Upload now",
  "端口、Token、局域网访问": "Port, token, LAN access",
  "系统等宽": "System monospace",
  "系统默认": "System default",
  "紧凑": "Compact",
  "红绿色弱（Deutan）": "Deuteranopia (red-green)",
  "红色弱（Protan）": "Protanopia (red)",
  "终端命令": "Terminal command",
  "自动保存 OTLP 失败": "Auto-saving OTLP failed",
  "自动保存设置失败": "Auto-saving settings failed",
  "自动备份": "Automatic backup",
  "自动备份 / 间隔 / 范围": "Automatic backup / interval / scopes",
  "自动选择": "Automatic",
  "自定义命令": "Custom command",
  "色盲友好配色": "Colorblind-friendly palette",
  "苹方 PingFang SC": "PingFang SC",
  "菜单栏、托盘与快速面板": "Menu bar, tray & quick panel",
  "菜单栏、配额卡片和用量页的显示方式。": "Display options for the menu bar, quota cards, and usage page.",
  "蓝黄色弱（Tritan）": "Tritanopia (blue-yellow)",
  "设置为界面背景，留空恢复纯色。": "Use as the interface background; leave empty for a solid color.",
  "设置分类": "Settings categories",
  "设置已导入": "Settings imported",
  "设置已导出": "Settings exported",
  "请求离开本机前的脱敏、规则、审计，以及 Gateway 共享控制。": "Redaction, rules, audit, and Gateway sharing controls before requests leave this machine.",
  "请求账本、保留与访问控制": "Request ledger, retention, and access control",
  "跟随系统，或固定浅色/深色。": "Follow the system, or force light/dark.",
  "轻量模式": "Lightweight mode",
  "输入按未缓存口径": "Input excludes cached tokens",
  "远端备份与本地不同，请选择保留哪一方：": "The remote backup differs from local. Choose which side to keep:",
  "连接失败": "Connection failed",
  "追加到 Agent 系统提示词，影响回答详略。": "Appended to the Agent system prompt to control reply detail.",
  "退出时还原 Agent 配置": "Restore Agent configs on quit",
  "选择界面显示语言。": "Choose the interface language.",
  "选择菜单栏中显示的内容。": "Choose what appears in the menu bar.",
  "逗号分隔，支持通配符。": "Comma separated; wildcards supported.",
  "通常是 /v1/logs 地址。": "Usually a /v1/logs endpoint.",
  "配置、技能、MCP 和资源的版本化备份。": "Versioned backups of configs, skills, MCP, and resources.",
  "配额卡片显示已用或剩余。": "Quota cards show used or remaining.",
  "金额": "Cost",
  "降低托盘轮询与动画开销。": "Reduce tray polling and animation overhead.",
  "需要桌面端运行；冲突时保留原快捷键。": "Requires the desktop app; keeps the previous shortcut when it conflicts.",
  "面板附加信息": "Panel extra info",
  "面板附加信息和启动动画。": "Panel extra info and startup animation.",
  "验证 Provider 和模型是否真实可用。": "Verify that providers and models actually work.",
  "默认模型、路由策略和路由组。": "Default model, routing policy, and routing groups.",
  "默认模型、路由组和失败切换": "Default model, routing groups, and failover",
  "默认终端": "Default terminal",
};

const ATTRS = ["placeholder", "aria-label", "title"] as const;

const PATTERNS: Array<[RegExp, string]> = [
  [/^(\d+) 秒前$/, "$1s ago"],
  [/^(\d+) 分钟前$/, "$1m ago"],
  [/^(\d+) 小时前$/, "$1h ago"],
  [/^(\d+) 天前$/, "$1d ago"],
  [/^(\d+) 个会话$/, "$1 sessions"],
  [/^(\d+) 条消息$/, "$1 messages"],
  [/^(\d+) 次请求$/, "$1 requests"],
  [/^(\d+) 个账号$/, "$1 accounts"],
  [/^(\d+) 个客户端$/, "$1 clients"],
  [/^(\d+) 个模型$/, "$1 models"],
  [/^(\d+) 个 Provider$/, "$1 providers"],
  [/^(\d+) 个本地资源$/, "$1 local resources"],
  [/^(\d+) 个启用$/, "$1 enabled"],
  [/^(\d+) 个账号 · (\d+) 个启用$/, "$1 accounts · $2 enabled"],
  [/^(\d+) 个会话 · (\d+) 条消息$/, "$1 sessions · $2 messages"],
  [/^共 (\d+) 项$/, "$1 items"],
  [/^(\d+) 项$/, "$1 items"],
  [/^(\d+) 轮$/, "$1 turns"],
  [/^(\d+) 天$/, "$1 days"],
  [/^(\d+) 小时$/, "$1 hours"],
  [/^(\d+) 分钟$/, "$1 minutes"],
  [/^(\d+) 秒$/, "$1 seconds"],
  [/^第 (\d+) 页$/, "Page $1"],
];

/** Translate a single source string (exact match, then count/date patterns). */
export function translateSource(value: string): string | null {
  const trimmed = value.trim();
  const hit = EN[trimmed];
  if (hit) return value.replace(trimmed, hit);
  for (const [pattern, replacement] of PATTERNS) {
    if (pattern.test(trimmed)) {
      return value.replace(trimmed, trimmed.replace(pattern, replacement));
    }
  }
  return null;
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
        const hit = translateSource(source);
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
          const hit = translateSource(source);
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
