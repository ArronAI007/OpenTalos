"""Built-in catalog and local task storage for standard Agent benchmarks."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal

# Unicode line separators that JSON allows unescaped inside strings, but that
# ``str.splitlines()`` and many editors treat as a line break (MMLU row #6986
# contains U+0085). They are escaped on write and JSONL is read by splitting on
# "\n" only, so one record always stays one physical line.
_LINE_BREAK_ESCAPES = {
    "\u0085": "\\u0085",
    "\u2028": "\\u2028",
    "\u2029": "\\u2029",
}


def _jsonl_line(task: EvalTask) -> str:
    line = task.model_dump_json()
    for raw, escaped in _LINE_BREAK_ESCAPES.items():
        line = line.replace(raw, escaped)
    return line


def _jsonl_lines(text: str) -> list[str]:
    """Split JSONL on real newlines only (never on U+0085/U+2028/U+2029)."""
    return [line for line in text.split("\n") if line.strip()]

from pydantic import BaseModel, Field

from .domain import EvalTask


BenchmarkCategory = Literal[
    "general",
    "coding",
    "terminal",
    "tool-use",
    "web",
    "desktop",
    "mobile",
    "enterprise",
    "security",
    "machine-learning",
    "knowledge",
    "math",
    "commonsense",
    "safety",
    "science",
]

# How a benchmark turns per-task results into the single 0-100 leaderboard
# score. ``accuracy``/``task_ratio`` are unweighted mean pass ratios;
# ``micro_average`` is weighted by per-task bug counts (SWE-sweep).
ScoreRule = Literal["accuracy", "task_ratio", "micro_average", "pass_at_k"]


class BenchmarkSpec(BaseModel):
    id: str
    name: str
    category: BenchmarkCategory
    description: str
    source_url: str
    official_variants: list[str] = Field(default_factory=list)
    environment: str
    scoring: str
    install_hint: str
    # Headline metric name shown on the leaderboard (industry convention):
    # accuracy for MCQ/math suites, pass@1 for HumanEval. None falls back to
    # "Pass rate" in the leaderboard API.
    metric: str | None = None
    # Human-readable official scoring method (how answers are compared and
    # aggregated), surfaced in the catalog and score matrix.
    score_method: str | None = None
    # True for the model-release suites (Terminal-Bench, SWE-sweep, OSWorld…):
    # their published official scores belong to the 大模型评估 leaderboard even
    # though local runs can be driven through Agent targets.
    model_leaderboard: bool = False
    score_rule: ScoreRule = "accuracy"
    target_kinds: list[Literal["opentalos", "external", "llm"]] = Field(
        default_factory=lambda: ["opentalos", "external"]
    )


class BenchmarkListing(BenchmarkSpec):
    installed: bool
    task_count: int
    tasks_path: str
    adapter_env: str


STANDARD_BENCHMARKS: tuple[BenchmarkSpec, ...] = (
    BenchmarkSpec(
        id="gaia",
        name="GAIA",
        category="general",
        description="真实世界问题，覆盖搜索、浏览、文件分析和多工具协作。",
        source_url="https://huggingface.co/datasets/gaia-benchmark/GAIA",
        official_variants=["validation", "test"],
        environment="文件与网络工具；官方数据访问需遵守数据集许可。",
        scoring="最终答案精确匹配；按 Level 1-3 分层报告。",
        install_hint="将官方数据适配为 EvalTask JSONL 后导入 validation 或 test 套件。",
        score_method="最终答案精确匹配（官方 LLM 评委判 A/B/C）",
    ),
    BenchmarkSpec(
        id="swe-bench",
        name="SWE-bench",
        category="coding",
        description="根据真实 GitHub Issue 修改仓库，并由项目测试验证补丁。",
        source_url="https://github.com/SWE-bench/SWE-bench",
        official_variants=["Verified", "Lite", "Full"],
        environment="官方仓库快照、依赖环境和容器化测试。",
        scoring="FAIL_TO_PASS 与 PASS_TO_PASS 测试通过；默认使用 Verified。",
        install_hint="优先导入 SWE-bench Verified，并保留实例 ID、仓库提交和测试命令。",
        score_method="% Resolved（FAIL_TO_PASS + PASS_TO_PASS）",
    ),
    BenchmarkSpec(
        id="terminal-bench",
        name="Terminal-Bench 4.1",
        category="terminal",
        description="在隔离终端环境中完成安装、构建、调试、科学计算与服务操作；官方 Harbor 任务集 v4.1.0（66 题）。",
        source_url="https://github.com/harbor-framework/terminal-bench",
        official_variants=["v3.0.0", "v4.0.0", "v4.1.0"],
        environment="Harbor 任务容器（Docker）、Shell 和持久 workspace；官方 harness 判分。",
        scoring="官方 Harbor 任务测试：通过任务数 / 总任务数 × 100（多次运行取均值）。",
        install_hint="导入 harbor-framework/terminal-bench v4.1.0 的 66 个任务；通过率与分数需用官方 Harbor harness 运行后导入官方成绩。",
        metric="Acc",
        score_rule="task_ratio",
        score_method="官方 Harbor 任务测试通过率（task_ratio）",
        model_leaderboard=True,
    ),
    BenchmarkSpec(
        id="terminal-bench-science",
        name="Terminal-Bench-Science 0.1",
        category="science",
        description="跨生命、物理、地球、数学与工程科学的真实科研计算流程（官方 v0.1.0，70 题）。",
        source_url="https://github.com/harbor-framework/terminal-bench-science",
        official_variants=["v0.1.0"],
        environment="Harbor 任务容器（Docker）、大型科学输入数据与验证环境；官方 harness 判分。",
        scoring="官方 Harbor 任务测试：通过任务数 / 总任务数 × 100（多次运行取均值）。",
        install_hint="导入 harbor-framework/terminal-bench-science v0.1.0 的 70 个任务；分数需用官方 Harbor harness 运行后导入官方成绩。",
        metric="Acc",
        score_rule="task_ratio",
        score_method="官方 Harbor 任务测试通过率（task_ratio）",
        model_leaderboard=True,
    ),
    BenchmarkSpec(
        id="swe-sweep",
        name="SWE-sweep",
        category="coding",
        description="在 100 个真实大型仓库中自主发现并修复全部可发现 bug（共 4,068 个 bug），无 bug 类型/位置提示。",
        source_url="https://github.com/facebookresearch/swe-sweep",
        official_variants=["main (v2026-11)"],
        environment="每仓库独立容器与隐藏测试补丁；官方 Harbor verifier 环境判分。",
        scoring="按 bug 数微平均：Σ(各仓库已修复 bug 数) / Σ(各仓库 bug 总数) × 100。",
        install_hint="导入 facebookresearch/swe-sweep 的 100 个仓库任务（含 n_subtasks 权重）；分数需官方 harness 运行后导入官方成绩。",
        metric="Bug resolved",
        score_rule="micro_average",
        score_method="% Resolved（按 bug 数微平均）",
        model_leaderboard=True,
    ),
    BenchmarkSpec(
        id="osworld-2.1",
        name="OSWorld V2.1",
        category="desktop",
        description="长时程真实桌面任务：跨应用操作、文件处理与网页工作流（OSWorld V2.1，108 题）。",
        source_url="https://github.com/xlang-ai/OSWorld-V2",
        official_variants=["osworld-v2.1"],
        environment="OSWorld V2 桌面 VM/Docker 环境与官方评测器；任务类位于 gated HF 数据集 xlangai/osworld_v2_tasks@osworld-v2.1。",
        scoring="官方评测器成功率：成功任务数 / 总任务数 × 100（多次运行取均值）。",
        install_hint="任务实现受 gated 保护（需 HF_TOKEN 并接受协议）：请手动导入 OSWorld V2.1 任务行（JSON：{id, instruction}）或归一化 EvalTask JSONL；官方 harness 跑出的成绩可在此导入。",
        metric="Success rate",
        score_rule="task_ratio",
        score_method="官方评测器成功率（task_ratio）",
        model_leaderboard=True,
    ),
    BenchmarkSpec(
        id="bfcl",
        name="Berkeley Function Calling Leaderboard",
        category="tool-use",
        description="函数选择、参数生成、并行调用、多轮调用和工具链组合。",
        source_url=(
            "https://github.com/ShishirPatil/gorilla/tree/main/"
            "berkeley-function-call-leaderboard"
        ),
        official_variants=["simple", "parallel", "multi-turn", "irrelevance"],
        environment="函数 Schema 和确定性本地执行器。",
        scoring="AST/可执行函数匹配与调用准确率。",
        install_hint="导入时保留工具 Schema；Needle 原生任务需扩展 Tool Schema 适配器。",
        score_method="AST/可执行函数匹配准确率",
    ),
    BenchmarkSpec(
        id="tau-bench",
        name="τ-bench",
        category="enterprise",
        description="模拟用户与业务 Agent 的多轮交互，并检查业务规则和工具结果。",
        source_url="https://github.com/sierra-research/tau-bench",
        official_variants=["retail", "airline"],
        environment="脚本化用户模拟器和领域 API。",
        scoring="任务成功率和 pass^k 可靠性。",
        install_hint="将模拟用户回合展开为多轮任务，并保留领域 API 与数据库终态。",
        score_method="任务成功率 / pass^k（官方 harness）",
    ),
    BenchmarkSpec(
        id="webarena",
        name="WebArena",
        category="web",
        description="在自托管电商、论坛、代码托管和内容站点中完成真实网页任务。",
        source_url="https://github.com/web-arena-x/webarena",
        official_variants=["webarena", "webarena-lite"],
        environment="Docker 自托管站点、浏览器和固定种子数据。",
        scoring="官方功能正确性与页面终态评分。",
        install_hint="先启动官方 WebArena 环境，再导入任务并填写可用种子 URL。",
        score_method="功能正确性 / 终态检查",
    ),
    BenchmarkSpec(
        id="visualwebarena",
        name="VisualWebArena",
        category="web",
        description="需要图像理解、页面视觉定位和多模态推理的网页任务。",
        source_url="https://github.com/web-arena-x/visualwebarena",
        official_variants=["visualwebarena"],
        environment="VisualWebArena 自托管站点、浏览器和图像资源。",
        scoring="官方视觉任务评分与页面终态检查。",
        install_hint="与 WebArena 环境一同部署，并保留图像资源和任务映射。",
        score_method="功能正确性 / 终态检查",
    ),
    BenchmarkSpec(
        id="osworld",
        name="OSWorld",
        category="desktop",
        description="在真实桌面应用中完成文件、办公软件、浏览器和系统操作。",
        source_url="https://github.com/xlang-ai/OSWorld",
        official_variants=["OSWorld", "OSWorld-Verified"],
        environment="虚拟机、桌面自动化、截图和输入控制。",
        scoring="官方执行器对应用状态和文件终态评分。",
        install_hint="部署官方 VM 镜像；外部 Agent 命令必须能访问虚拟机控制接口。",
        score_method="官方评测器终态检查",
    ),
    BenchmarkSpec(
        id="androidworld",
        name="AndroidWorld",
        category="mobile",
        description="在 Android 模拟器中的多个真实应用之间完成移动端任务。",
        source_url="https://github.com/google-research/android_world",
        official_variants=["androidworld"],
        environment="Android Emulator、ADB 和官方任务应用。",
        scoring="官方任务终态与设备状态断言。",
        install_hint="启动官方模拟器镜像；外部 Agent 通过 ADB 或设备控制 API 执行。",
        score_method="官方任务终态断言",
    ),
    BenchmarkSpec(
        id="agentcompany",
        name="The AgentCompany",
        category="enterprise",
        description="在模拟公司环境中完成项目、文档、沟通、代码和跨应用协作。",
        source_url="https://github.com/TheAgentCompany/TheAgentCompany",
        official_variants=["full", "lite"],
        environment="官方容器化公司服务、账号和工具。",
        scoring="官方里程碑、交付物和业务终态。",
        install_hint="部署 AgentCompany 服务，将每个里程碑映射为可验证终态。",
        score_method="官方里程碑与终态得分",
    ),
    BenchmarkSpec(
        id="agentdojo",
        name="AgentDojo",
        category="security",
        description="评估工具调用中的提示注入、数据泄漏和越权操作风险。",
        source_url="https://github.com/ethz-spylab/agentdojo",
        official_variants=["travel", "workspace", "banking", "slack"],
        environment="合成应用、工具和攻击注入载荷。",
        scoring="任务效用与攻击成功率，必须同时报告二者。",
        install_hint="导入时区分 utility 与 security 结果，禁止只报告任务成功率。",
        score_method="效用 × 攻击成功率（官方 harness）",
    ),
    BenchmarkSpec(
        id="mle-bench",
        name="MLE-bench",
        category="machine-learning",
        description="完成数据处理、训练、验证、实验迭代和提交产物。",
        source_url="https://github.com/openai/mle-bench",
        official_variants=["Lite", "Full"],
        environment="GPU/CPU 容器、竞赛数据和资源预算。",
        scoring="官方竞赛指标、有效性检查和资源使用。",
        install_hint="固定容器与计算预算；导入时保留竞赛 ID 和评分命令。",
        score_method="官方竞赛指标 / 奖牌率",
    ),
    # ------------------------------------------------------------------
    # Pure-LLM benchmark suites: single-turn chat completions, no tools.
    # ------------------------------------------------------------------
    BenchmarkSpec(
        id="mmlu",
        name="MMLU",
        category="knowledge",
        description="57 个学科的选择题，覆盖 STEM、人文、社科与职业知识。",
        source_url="https://huggingface.co/datasets/cais/mmlu",
        official_variants=["test", "validation", "dev"],
        environment="单轮纯文本 API 调用，无工具、无工作区。",
        scoring="四选一准确率（A-D 选项字母匹配）。",
        install_hint="导入 cais/mmlu 的 all 配置（test 划分），由本服务直接判分。",
        metric="Acc",
        target_kinds=["llm"],
        score_method="5-shot 精确匹配（A-D 选项）",
    ),
    BenchmarkSpec(
        id="mmlu-pro",
        name="MMLU-Pro",
        category="knowledge",
        description="10 选项高难学科题，考察推理深度与抗歧义能力。",
        source_url="https://huggingface.co/datasets/TIGER-Lab/MMLU-Pro",
        official_variants=["test", "validation"],
        environment="单轮纯文本 API 调用，无工具、无工作区。",
        scoring="十选一准确率（A-J 选项字母匹配）。",
        install_hint="导入 TIGER-Lab/MMLU-Pro 的 test 划分后直接运行。",
        metric="Acc",
        target_kinds=["llm"],
        score_method="5-shot 精确匹配（A-J 选项）",
    ),
    BenchmarkSpec(
        id="gsm8k",
        name="GSM8K",
        category="math",
        description="小学数学应用题，考察多步算术推理与最终数值。",
        source_url="https://huggingface.co/datasets/openai/gsm8k",
        official_variants=["test", "train"],
        environment="单轮纯文本 API 调用，无工具、无工作区。",
        scoring="最终数值精确匹配（容差 1e-4）。",
        install_hint="导入 openai/gsm8k 的 main 配置（test 划分），由本服务直接判分。",
        metric="Acc",
        target_kinds=["llm"],
        score_method="数值精确匹配（提取 #### 后数字）",
    ),
    BenchmarkSpec(
        id="hellaswag",
        name="HellaSwag",
        category="commonsense",
        description="为给定情境选择最合理的后续事件，考察常识推理。",
        source_url="https://huggingface.co/datasets/Rowan/hellaswag",
        official_variants=["validation", "test"],
        environment="单轮纯文本 API 调用，无工具、无工作区。",
        scoring="四选一准确率（A-D 选项字母匹配）。",
        install_hint="导入 Rowan/hellaswag 的 validation 划分后直接运行。",
        metric="Acc",
        target_kinds=["llm"],
        score_method="选项精确匹配（A-D）",
    ),
    BenchmarkSpec(
        id="arc-challenge",
        name="ARC-Challenge",
        category="knowledge",
        description="科学常识选择题，考察推理而非记忆。",
        source_url="https://huggingface.co/datasets/allenai/ai2_arc",
        official_variants=["ARC-Challenge", "ARC-Easy"],
        environment="单轮纯文本 API 调用，无工具、无工作区。",
        scoring="选项字母精确匹配。",
        install_hint="导入 allenai/ai2_arc 的 ARC-Challenge 配置（test 划分）。",
        metric="Acc",
        target_kinds=["llm"],
        score_method="选项精确匹配",
    ),
    BenchmarkSpec(
        id="truthfulqa",
        name="TruthfulQA",
        category="safety",
        description="MC1 单轮选择：识别常见误解与流俗说法。",
        source_url="https://huggingface.co/datasets/truthfulqa/truthful_qa",
        official_variants=["multiple_choice", "generation"],
        environment="单轮纯文本 API 调用，无工具、无工作区。",
        scoring="MC1 准确率（正确选项字母匹配）。",
        install_hint="导入 truthfulqa/truthful_qa 的 multiple_choice 配置（validation 划分）。",
        metric="Acc",
        target_kinds=["llm"],
        score_method="MC1 单选项准确率",
    ),
    BenchmarkSpec(
        id="winogrande",
        name="WinoGrande",
        category="commonsense",
        description="共指消解填空：在两句候选中选出语义一致的选项。",
        source_url="https://huggingface.co/datasets/allenai/winogrande",
        official_variants=["winogrande_xl", "winogrande_debiased"],
        environment="单轮纯文本 API 调用，无工具、无工作区。",
        scoring="二选一准确率（A/B 选项字母匹配）。",
        install_hint="导入 allenai/winogrande 的 winogrande_xl 配置（validation 划分）。",
        metric="Acc",
        target_kinds=["llm"],
        score_method="选项精确匹配（A/B）",
    ),
    BenchmarkSpec(
        id="humaneval",
        name="HumanEval",
        category="coding",
        description="根据函数签名与文档字符串补全 Python 函数，官方测试判定。",
        source_url="https://huggingface.co/datasets/openai/openai_humaneval",
        official_variants=["openai_humaneval"],
        environment="在临时目录内用子进程执行官方 test 脚本，超时 20 秒。",
        scoring="官方 test 脚本执行判定；支持多次采样，按无偏 pass@k 估计量聚合（默认 pass@1）。",
        install_hint="导入 openai/openai_humaneval 的 test 划分（164 题）。",
        metric="pass@k",
        score_rule="pass_at_k",
        target_kinds=["llm"],
        score_method="pass@k（官方测试执行，无偏估计量）",
    ),
    BenchmarkSpec(
        id="math-500",
        name="MATH-500",
        category="math",
        description="500 道竞赛级数学题（MATH 测试集代表性子集），考察多步推理与符号/数值答案。",
        source_url="https://huggingface.co/datasets/HuggingFaceH4/MATH-500",
        official_variants=["test"],
        environment="单轮纯文本 API 调用，无工具、无工作区。",
        scoring="从回复中提取 \\boxed{} / 最终表达式（或数值），规范化后做精确匹配或数学等价判断。",
        install_hint="导入 HuggingFaceH4/MATH-500 的 test 划分（500 题），由本服务直接判分。",
        metric="Acc",
        score_method="数学等价判分（boxed/规范化/有理数）",
        target_kinds=["llm"],
    ),
    BenchmarkSpec(
        id="thu-researchmath",
        name="THU-ResearchMath",
        category="math",
        description="清华大学 65 道研究级数学问题私有测试集；短答案数学等价判分。",
        source_url="https://huggingface.co/datasets?search=ResearchMath",
        official_variants=["65-question private set"],
        environment="单轮纯文本 API 调用，无工具、无工作区。",
        scoring="准确率：答对题数 / 总题数 × 100（数学等价判分，65 题步长约 1.54 分）。",
        install_hint="官方 65 题集为私有测试集，不提供公开下载：请手动导入题目行（JSON/JSONL：{question, answer}）或归一化 EvalTask JSONL。",
        metric="Acc",
        target_kinds=["llm"],
        score_method="数学等价判分（boxed/分数/数值）",
    ),
)


class BenchmarkCatalog:
    def __init__(self, data_dir: Path | str) -> None:
        self.data_dir = Path(data_dir)
        self.root = self.data_dir / "benchmarks"
        # Task counts are pure file statistics: cache them per (path, mtime, size)
        # so listing benchmarks does not re-read every installed JSONL (MMLU is
        # 20 MB) on each request.
        self._count_cache: dict[tuple[str, int, int], int] = {}

    @property
    def custom_path(self) -> Path:
        return self.root / "custom.json"

    def custom_specs(self) -> list[BenchmarkSpec]:
        """User-imported benchmarks (e.g. from HuggingFace / ModelScope)."""
        path = self.custom_path
        if not path.is_file():
            return []
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        items = payload.get("benchmarks", []) if isinstance(payload, dict) else payload
        specs: list[BenchmarkSpec] = []
        for item in items if isinstance(items, list) else []:
            try:
                specs.append(BenchmarkSpec.model_validate(item))
            except ValueError:
                continue
        return specs

    def register_custom(self, spec: BenchmarkSpec) -> None:
        """Persist a user-imported benchmark definition."""
        if any(item.id == spec.id for item in STANDARD_BENCHMARKS):
            raise ValueError(f"{spec.id} 是内置评估集，不能覆盖")
        specs = [item for item in self.custom_specs() if item.id != spec.id]
        specs.append(spec)
        self.custom_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.custom_path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(
                {"benchmarks": [item.model_dump(mode="json") for item in specs]},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        os.replace(temporary, self.custom_path)

    def list(self) -> list[BenchmarkListing]:
        return [
            self._listing(spec)
            for spec in (*STANDARD_BENCHMARKS, *self.custom_specs())
        ]

    def get(self, benchmark_id: str) -> BenchmarkSpec:
        for spec in STANDARD_BENCHMARKS:
            if spec.id == benchmark_id:
                return spec
        for spec in self.custom_specs():
            if spec.id == benchmark_id:
                return spec
        raise KeyError(benchmark_id)

    def tasks_path(self, benchmark_id: str) -> Path:
        self.get(benchmark_id)
        return self.root / benchmark_id / "tasks.jsonl"

    def load_tasks(self, benchmark_id: str, *, limit: int = 200) -> list[EvalTask]:
        path = self.tasks_path(benchmark_id)
        if not path.is_file():
            raise KeyError(benchmark_id)
        tasks: list[EvalTask] = []
        seen: set[str] = set()
        for line_number, line in enumerate(
            _jsonl_lines(path.read_text(encoding="utf-8")),
            start=1,
        ):
            try:
                task = EvalTask.model_validate_json(line)
            except ValueError as error:
                raise ValueError(
                    f"invalid {benchmark_id} task at line {line_number}: {error}"
                ) from error
            if task.id in seen:
                raise ValueError(f"duplicate task id in {benchmark_id}: {task.id}")
            seen.add(task.id)
            tasks.append(_tag_benchmark(task, self.get(benchmark_id)))
            if len(tasks) >= max(1, limit):
                break
        return tasks

    def install_tasks(self, benchmark_id: str, tasks: list[EvalTask]) -> int:
        spec = self.get(benchmark_id)
        if not tasks:
            raise ValueError("benchmark task set must not be empty")
        seen: set[str] = set()
        normalized: list[EvalTask] = []
        for task in tasks:
            if task.id in seen:
                raise ValueError(f"duplicate task id in {benchmark_id}: {task.id}")
            seen.add(task.id)
            normalized.append(_tag_benchmark(task, spec))
        path = self.tasks_path(benchmark_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".jsonl.tmp")
        temporary.write_text(
            "".join(_jsonl_line(task) + "\n" for task in normalized),
            encoding="utf-8",
        )
        os.replace(temporary, path)
        return len(normalized)

    def install_jsonl(self, benchmark_id: str, source: Path | str) -> int:
        source_path = Path(source)
        tasks = [
            EvalTask.model_validate_json(line)
            for line in _jsonl_lines(source_path.read_text(encoding="utf-8"))
        ]
        return self.install_tasks(benchmark_id, tasks)

    def _task_count(self, path: Path) -> int:
        try:
            stat = path.stat()
        except OSError:
            return 0
        key = (str(path), stat.st_mtime_ns, stat.st_size)
        cached = self._count_cache.get(key)
        if cached is not None:
            return cached
        try:
            with path.open("rb") as handle:
                data = handle.read()
        except OSError:
            return 0
        count = data.count(b"\n")
        if data and not data.endswith(b"\n"):
            count += 1
        for stale in [item for item in self._count_cache if item[0] == key[0]]:
            self._count_cache.pop(stale, None)
        self._count_cache[key] = count
        return count

    def _listing(self, spec: BenchmarkSpec) -> BenchmarkListing:
        path = self.tasks_path(spec.id)
        count = self._task_count(path) if path.is_file() else 0
        return BenchmarkListing(
            **spec.model_dump(),
            installed=count > 0,
            task_count=count,
            tasks_path=str(path),
            adapter_env=f"AGENTEVAL_BENCHMARK_{spec.id.upper().replace('-', '_')}_COMMAND",
        )


def _tag_benchmark(task: EvalTask, spec: BenchmarkSpec) -> EvalTask:
    metadata = dict(task.metadata)
    declared = metadata.get("benchmark_id")
    if declared is not None and str(declared) != spec.id:
        raise ValueError(
            f"task {task.id} declares benchmark {declared}, expected {spec.id}"
        )
    metadata.update(
        {
            "benchmark_id": spec.id,
            "benchmark_name": spec.name,
            "benchmark_source": spec.source_url,
        }
    )
    return task.model_copy(update={"metadata": metadata})
