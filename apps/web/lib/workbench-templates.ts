export interface WorkbenchTemplate {
  id: string;
  title: string;
  description: string;
  example: string;
  prompt: string;
  accent: string;
}

export interface WorkbenchCategory {
  id: string;
  title: string;
  templates: WorkbenchTemplate[];
}

export const WORKBENCH_CATEGORIES: WorkbenchCategory[] = [
  {
    id: "doc",
    title: "创作文档",
    templates: [
      {
        id: "doc-rewrite",
        title: "文档改写",
        description: "润色、重写或调整文档结构和语气",
        example: "把这份文档改得更清晰、更有说服力",
        prompt: "请在不改变事实的前提下改写下面的文档，使结构更清晰、表达更简洁：\n\n原文：",
        accent: "bg-violet-500/10 text-violet-600 dark:text-violet-300",
      },
      {
        id: "meeting-actions",
        title: "会议纪要转待办",
        description: "把会议记录整理成结论、决策和可执行待办",
        example: "把会议纪要整理成结论和待办清单",
        prompt: "请把下面的会议记录整理成：1) 核心结论 2) 关键决策 3) 待办事项（负责人/截止时间/优先级）：\n\n会议记录：",
        accent: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-300",
      },
    ],
  },
  {
    id: "data",
    title: "分析数据",
    templates: [
      {
        id: "data-analysis",
        title: "数据分析表格",
        description: "分析数据并输出表格与可复用的结论",
        example: "分析这份数据并列出关键结论",
        prompt: "请分析下面的数据，给出关键结论、异常点，并用 Markdown 表格列出结果：\n\n数据：",
        accent: "bg-amber-500/10 text-amber-600 dark:text-amber-300",
      },
      {
        id: "model-compare",
        title: "多模型对比",
        description: "从正确性、可读性和成本角度对比不同模型输出",
        example: "对比几个模型输出并给出选择建议",
        prompt: "请对比下面多个模型的输出，从正确性、完整性、清晰度和成本角度给出选择建议：\n\n输出：",
        accent: "bg-rose-500/10 text-rose-600 dark:text-rose-300",
      },
    ],
  },
  {
    id: "code",
    title: "代码开发",
    templates: [
      {
        id: "code-repo",
        title: "代码仓库助手",
        description: "理解代码、排查问题并给出修改建议",
        example: "帮我理解这个仓库并给出修改建议",
        prompt: "请作为代码仓库助手，先阅读相关文件，再分析问题并给出最小可行修改建议：\n\n问题/需求：",
        accent: "bg-sky-500/10 text-sky-600 dark:text-sky-300",
      },
    ],
  },
  {
    id: "research",
    title: "调研分析",
    templates: [
      {
        id: "research-report",
        title: "调研报告",
        description: "围绕主题做结构化调研，输出背景、发现与建议",
        example: "做一份结构清晰的调研报告",
        prompt: "请围绕以下主题做一份结构化调研报告，包含背景、关键发现、对比、风险与建议：\n\n主题：",
        accent: "bg-indigo-500/10 text-indigo-600 dark:text-indigo-300",
      },
      {
        id: "knowledge-qa",
        title: "知识库问答",
        description: "基于项目文件和本地知识库回答并标注来源",
        example: "基于项目资料回答一个问题并标注来源",
        prompt: "请基于我的项目文件和知识库资料回答下面的问题，并在答案中用 [来源：文件名] 标注引用：\n\n问题：",
        accent: "bg-teal-500/10 text-teal-600 dark:text-teal-300",
      },
    ],
  },
];

export const WORKBENCH_TEMPLATES: WorkbenchTemplate[] = WORKBENCH_CATEGORIES.flatMap(
  (category) => category.templates,
);
