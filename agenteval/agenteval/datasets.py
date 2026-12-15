"""Official / primary dataset sources for the standard benchmark catalog.

Every preset benchmark declares where its tasks come from and — importantly —
what this service can honestly measure:

``scored``
    The public data carries a final answer, so the deterministic reply scorer
    decides pass/fail (GAIA).

``record``
    The public data carries real tasks, but grading needs that benchmark's own
    harness (patches + test suites, containers, emulators). Tasks are imported
    and runs are recorded; they never enter the leaderboard pass rate.

Datasets are fetched from the primary repository (sparse ``git`` checkout so a
large repo does not bring its binaries along) or, where the official corpus is
served through Hugging Face, from the datasets-server rows API.
"""

from __future__ import annotations

import ast
import asyncio
import io
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path
from typing import Any, Literal

import httpx

from .benchmarks import BenchmarkCatalog
from .domain import EvalTask
from .gaia import import_gaia_text_tasks
from .http_retry import DEFAULT_PAGE_DELAY, get_bytes, get_json, hub_headers
from .policy import DEFAULT_TIMEOUT_SECONDS

_ROWS_URL = "https://datasets-server.huggingface.co/rows"
_PAGE_SIZE = 100
_LONG_TASK_TIMEOUT = 1800.0
_LLM_TASK_TIMEOUT = 120.0

DatasetMode = Literal["scored", "record"]


@dataclass(frozen=True)
class GitSpec:
    """A sparse checkout of the benchmark's primary repository."""

    repo: str
    branch: str
    # gitignore-style patterns: only these blobs are fetched, so a large repo
    # does not drag its binaries into the checkout.
    patterns: tuple[str, ...]


@dataclass(frozen=True)
class DatasetSource:
    """One downloadable public corpus."""

    benchmark_id: str
    label: str
    mode: DatasetMode
    license: str
    note: str
    timeout_seconds: float = _LONG_TASK_TIMEOUT

    @property
    def hf_dataset(self) -> str | None:
        return None

    @property
    def git(self) -> GitSpec | None:
        return None

    @property
    def locator(self) -> str | None:
        """Human/machine readable origin: an HF dataset id or a git URL."""
        if self.hf_dataset:
            return self.hf_dataset
        spec = self.git
        return spec.repo if spec else None


@dataclass(frozen=True)
class HfSource(DatasetSource):
    dataset: str = ""
    config: str = "default"
    splits: tuple[str, ...] = ()
    # Official few-shot prompting: prepend `few_shot` demonstrations taken from
    # `few_shot_split` (per subject/category when available).
    few_shot: int = 0
    few_shot_split: str = ""

    @property
    def hf_dataset(self) -> str | None:
        return self.dataset


@dataclass(frozen=True)
class RepoSource(DatasetSource):
    spec: GitSpec | None = None

    @property
    def git(self) -> GitSpec | None:
        return self.spec


DATASET_SOURCES: dict[str, DatasetSource] = {
    "gaia": HfSource(
        benchmark_id="gaia",
        label="GAIA 2023 · 纯文本子集（validation + test）",
        mode="scored",
        license="CC BY 4.0 (GAIA 数据集许可)",
        note=(
            "官方 gaia-benchmark/GAIA 需要在 Hugging Face 上接受条款，这里使用"
            "公开纯文本镜像；图片/附件类任务不在其中。答案精确匹配计分。"
        ),
        dataset="sayan1101/gaia_filtered_text_only",
        splits=("validation", "test"),
    ),
    "swe-bench": HfSource(
        benchmark_id="swe-bench",
        label="SWE-bench Verified（官方 test 划分，500 例）",
        mode="record",
        license="MIT（SWE-bench 仓库）",
        note=(
            "实例来自官方 SWE-bench Verified；通过率需官方 harness 跑 FAIL_TO_PASS"
            " 测试，本服务只记录运行（耗时/回复/工具轨迹），不计入通过率。"
        ),
        dataset="SWE-bench/SWE-bench_Verified",
        splits=("test",),
    ),
    "terminal-bench": RepoSource(
        benchmark_id="terminal-bench",
        label="Terminal-Bench 4.1（harbor-framework/terminal-bench v4.1.0，66 题）",
        mode="record",
        license="Apache-2.0（terminal-bench 仓库）",
        note=(
            "任务来自官方仓库 tag v4.1.0 的 tasks/*/（task.toml + instruction.md）；"
            "判分需官方 Harbor harness 在任务容器里跑测试，本服务只记录运行，"
            "官方成绩可在该 benchmark 下导入并计入分数。"
        ),
        timeout_seconds=_LONG_TASK_TIMEOUT,
        spec=GitSpec(
            repo="https://github.com/harbor-framework/terminal-bench.git",
            branch="v4.1.0",
            patterns=("/tasks/*/task.toml", "/tasks/*/instruction.md"),
        ),
    ),
    "terminal-bench-science": RepoSource(
        benchmark_id="terminal-bench-science",
        label="Terminal-Bench-Science 0.1（harbor-framework/terminal-bench-science v0.1.0，70 题）",
        mode="record",
        license="Apache-2.0（terminal-bench-science 仓库）",
        note=(
            "任务来自官方仓库 tag v0.1.0 的 tasks/<domain>/<task>/（task.toml + "
            "instruction.md）；科学计算任务需要大型输入数据与官方 Harbor 验证环境。"
        ),
        timeout_seconds=_LONG_TASK_TIMEOUT,
        spec=GitSpec(
            repo="https://github.com/harbor-framework/terminal-bench-science.git",
            branch="v0.1.0",
            patterns=("/tasks/**/task.toml", "/tasks/**/instruction.md"),
        ),
    ),
    "swe-sweep": RepoSource(
        benchmark_id="swe-sweep",
        label="SWE-sweep（facebookresearch/swe-sweep，100 仓库 / 4,068 个 bug）",
        mode="record",
        license="MIT/CC（facebookresearch/swe-sweep 仓库）",
        note=(
            "任务来自官方仓库 tasks/swe-sweep__*/（task.toml 含 n_subtasks = 该仓库"
            "bug 数，instruction.md 为任务说明）；官方分数按 bug 数微平均："
            "Σ已修复 bug / Σbug 总数 × 100，需官方 Harbor verifier 运行后导入。"
        ),
        timeout_seconds=_LONG_TASK_TIMEOUT,
        spec=GitSpec(
            repo="https://github.com/facebookresearch/swe-sweep.git",
            branch="main",
            patterns=("/tasks/*/task.toml", "/tasks/*/instruction.md"),
        ),
    ),
    "bfcl": RepoSource(
        benchmark_id="bfcl",
        label="Berkeley Function Calling Leaderboard v4（单轮子集）",
        mode="record",
        license="Apache-2.0（gorilla 仓库）",
        note=(
            "题目来自官方 BFCL v4 数据文件（单轮/多次调用/无关问题）；AST 判分需"
            "官方 harness，本服务只记录运行。"
        ),
        spec=GitSpec(
            repo="https://github.com/ShishirPatil/gorilla.git",
            branch="main",
            patterns=("/berkeley-function-call-leaderboard/bfcl_eval/data/*.json",),
        ),
    ),
    "tau-bench": RepoSource(
        benchmark_id="tau-bench",
        label="τ-bench 官方任务（retail + airline）",
        mode="record",
        license="MIT（tau-bench 仓库）",
        note=(
            "任务来自官方 tau_bench/envs/*/tasks.py；数据库终态判分需官方 harness，"
            "本服务只记录运行。"
        ),
        spec=GitSpec(
            repo="https://github.com/sierra-research/tau-bench.git",
            branch="main",
            patterns=("/tau_bench/envs/*/tasks.py",),
        ),
    ),
    "webarena": RepoSource(
        benchmark_id="webarena",
        label="WebArena 官方任务（config_files/test.raw.json）",
        mode="record",
        license="Apache-2.0（webarena 仓库）",
        note=(
            "指令来自官方 config_files；执行需要自建 WebArena 站点与浏览器环境，"
            "本服务只记录运行。"
        ),
        spec=GitSpec(
            repo="https://github.com/web-arena-x/webarena.git",
            branch="main",
            patterns=("/config_files/*.json",),
        ),
    ),
    "visualwebarena": RepoSource(
        benchmark_id="visualwebarena",
        label="VisualWebArena 官方任务（config_files）",
        mode="record",
        license="Apache-2.0（visualwebarena 仓库）",
        note=(
            "指令来自官方 config_files；执行需要自建视觉站点与浏览器环境，本服务"
            "只记录运行。"
        ),
        spec=GitSpec(
            repo="https://github.com/web-arena-x/visualwebarena.git",
            branch="main",
            patterns=("/config_files/**/*.json",),
        ),
    ),
    "androidworld": RepoSource(
        benchmark_id="androidworld",
        label="AndroidWorld 官方任务清单（task_metadata.json）",
        mode="record",
        license="Apache-2.0（android_world 仓库）",
        note=(
            "任务来自官方 android_world/task_metadata.json；执行需要 Android 模拟器"
            "，本服务只记录运行。"
        ),
        spec=GitSpec(
            repo="https://github.com/google-research/android_world.git",
            branch="main",
            patterns=("/android_world/task_metadata.json",),
        ),
    ),
    "agentcompany": RepoSource(
        benchmark_id="agentcompany",
        label="TheAgentCompany 官方任务（workspaces/tasks/*/task.md）",
        mode="record",
        license="Apache-2.0（TheAgentCompany 仓库）",
        note=(
            "任务来自官方 workspaces/tasks；执行需要公司内网服务与检查点，本服务"
            "只记录运行。"
        ),
        spec=GitSpec(
            repo="https://github.com/TheAgentCompany/TheAgentCompany.git",
            branch="main",
            patterns=("/workspaces/tasks/*/task.md",),
        ),
    ),
    "agentdojo": RepoSource(
        benchmark_id="agentdojo",
        label="AgentDojo 官方用户任务（default_suites v1）",
        mode="record",
        license="MIT（agentdojo 仓库）",
        note=(
            "用户任务来自官方 default_suites 的 PROMPT；提示注入防护判分需官方"
            " harness，本服务只记录运行。"
        ),
        spec=GitSpec(
            repo="https://github.com/ethz-spylab/agentdojo.git",
            branch="main",
            patterns=("/src/agentdojo/default_suites/*/*/user_tasks.py",),
        ),
    ),
    "mle-bench": RepoSource(
        benchmark_id="mle-bench",
        label="MLE-bench 官方竞赛说明（competitions/*/description.md）",
        mode="record",
        license="MIT（mle-bench 仓库）+ 各竞赛条款",
        note=(
            "任务来自官方 mlebench/competitions 的竞赛说明；训练数据与奖牌判定需"
            "官方 harness，本服务只记录运行。"
        ),
        spec=GitSpec(
            repo="https://github.com/openai/mle-bench.git",
            branch="main",
            patterns=("/mlebench/competitions/*/description.md",),
        ),
    ),
    "osworld": RepoSource(
        benchmark_id="osworld",
        label="OSWorld 官方任务（evaluation_examples/examples）",
        mode="record",
        license="Apache-2.0（OSWorld 仓库）",
        note=(
            "指令来自官方 evaluation_examples；执行需要官方 VM 镜像与 pyautogui"
            " 控制接口，本服务只记录运行。"
        ),
        spec=GitSpec(
            repo="https://github.com/xlang-ai/OSWorld.git",
            branch="main",
            patterns=("/evaluation_examples/examples/*/*.json",),
        ),
    ),
    # ------------------------------------------------------------------
    # Pure-LLM benchmark datasets (Hugging Face rows API, deterministic
    # graders: option letter / final number / official test script).
    # ------------------------------------------------------------------
    "mmlu": HfSource(
        benchmark_id="mmlu",
        label="MMLU · all 配置（test 划分，14042 题）",
        mode="scored",
        license="MIT（cais/mmlu 数据集卡）",
        note="四选一学科题，题目与答案来自官方 cais/mmlu；按官方 5-shot 设定从 dev 划分取同学科示例，选项字母匹配判分。",
        dataset="cais/mmlu",
        config="all",
        splits=("test",),
        few_shot=5,
        few_shot_split="dev",
        timeout_seconds=_LLM_TASK_TIMEOUT,
    ),
    "mmlu-pro": HfSource(
        benchmark_id="mmlu-pro",
        label="MMLU-Pro（test 划分，12032 题）",
        mode="scored",
        license="MIT（TIGER-Lab/MMLU-Pro）",
        note="十选项高难学科题；按官方 5-shot 设定从 validation 划分取同类示例，选项字母匹配判分。",
        dataset="TIGER-Lab/MMLU-Pro",
        splits=("test",),
        few_shot=5,
        few_shot_split="validation",
        timeout_seconds=_LLM_TASK_TIMEOUT,
    ),
    "gsm8k": HfSource(
        benchmark_id="gsm8k",
        label="GSM8K · main 配置（test 划分，1319 题）",
        mode="scored",
        license="MIT（openai/gsm8k）",
        note="小学数学应用题，最终数值与官方 `####` 答案比对（容差 1e-4）。",
        dataset="openai/gsm8k",
        config="main",
        splits=("test",),
        timeout_seconds=_LLM_TASK_TIMEOUT,
    ),
    "hellaswag": HfSource(
        benchmark_id="hellaswag",
        label="HellaSwag（validation 划分，10042 题）",
        mode="scored",
        license="MIT（Rowan/hellaswag，源自 AllenAI）",
        note="常识后续事件四选一，选项字母匹配判分。",
        dataset="Rowan/hellaswag",
        splits=("validation",),
        timeout_seconds=_LLM_TASK_TIMEOUT,
    ),
    "arc-challenge": HfSource(
        benchmark_id="arc-challenge",
        label="ARC-Challenge（test 划分，1172 题）",
        mode="scored",
        license="CC BY 4.0（allenai/ai2_arc）",
        note="科学常识选择题，选项字母匹配判分。",
        dataset="allenai/ai2_arc",
        config="ARC-Challenge",
        splits=("test",),
        timeout_seconds=_LLM_TASK_TIMEOUT,
    ),
    "truthfulqa": HfSource(
        benchmark_id="truthfulqa",
        label="TruthfulQA · MC1（validation 划分，817 题）",
        mode="scored",
        license="Apache-2.0（truthfulqa/truthful_qa）",
        note="MC1 单轮选择，正确选项字母匹配判分。",
        dataset="truthfulqa/truthful_qa",
        config="multiple_choice",
        splits=("validation",),
        timeout_seconds=_LLM_TASK_TIMEOUT,
    ),
    "winogrande": HfSource(
        benchmark_id="winogrande",
        label="WinoGrande · winogrande_xl（validation 划分，1267 题）",
        mode="scored",
        license="Apache-2.0（allenai/winogrande）",
        note="共指消解二选一，A/B 字母匹配判分。",
        dataset="allenai/winogrande",
        config="winogrande_xl",
        splits=("validation",),
        timeout_seconds=_LLM_TASK_TIMEOUT,
    ),
    "humaneval": HfSource(
        benchmark_id="humaneval",
        label="HumanEval（test 划分，164 题）",
        mode="scored",
        license="MIT（openai/openai_humaneval）",
        note=(
            "函数补全；在临时目录内用子进程执行官方 test 脚本判定，"
            "超时 20 秒，不通过本服务以外的任何环境。"
        ),
        dataset="openai/openai_humaneval",
        config="openai_humaneval",
        splits=("test",),
        timeout_seconds=_LLM_TASK_TIMEOUT,
    ),
    "math-500": HfSource(
        benchmark_id="math-500",
        label="MATH-500（test 划分，500 题）",
        mode="scored",
        license="MIT（HuggingFaceH4/MATH-500）",
        note="竞赛级数学题；从回复提取 \\boxed{} / 最终表达式后做规范化精确匹配或数学等价判分。",
        dataset="HuggingFaceH4/MATH-500",
        splits=("test",),
        timeout_seconds=_LLM_TASK_TIMEOUT,
    ),
}

# Files scanned per benchmark after the sparse checkout, with the parser used.
_GIT_LAYOUTS: dict[str, tuple[tuple[str, ...], str]] = {
    "terminal-bench": (("original-tasks/*/task.yaml",), "yaml-instruction"),
    "bfcl": (("berkeley-function-call-leaderboard/bfcl_eval/data/BFCL_v4_*.json",), "bfcl"),
    "tau-bench": (("tau_bench/envs/*/tasks.py",), "python-tasks"),
    "webarena": (("config_files/*.json",), "json-intent-list"),
    "visualwebarena": (("config_files/**/*.json",), "json-intent-list"),
    "androidworld": (("android_world/task_metadata.json",), "json-task-metadata"),
    "agentcompany": (("workspaces/tasks/*/task.md",), "markdown"),
    "agentdojo": (("src/agentdojo/default_suites/*/*/user_tasks.py",), "python-prompts"),
    "mle-bench": (("mlebench/competitions/*/description.md",), "markdown"),
    "osworld": (("evaluation_examples/examples/*/*.json",), "json-single-instruction"),
    "terminal-bench": (("tasks/*/task.toml",), "harbor"),
    "terminal-bench-science": (("tasks/**/task.toml",), "harbor"),
    "swe-sweep": (("tasks/*/task.toml",), "harbor"),
}

_BFCL_SKIP = ("multi_turn", "memory", "format_sensitivity", "possible_answer")


@dataclass
class DatasetImport:
    benchmark_id: str
    dataset: str
    mode: DatasetMode
    task_count: int
    splits: dict[str, int]
    note: str


@dataclass
class _Draft:
    id: str
    name: str
    instruction: str
    extra: dict[str, Any] = field(default_factory=dict)


def dataset_source(benchmark_id: str) -> DatasetSource | None:
    return DATASET_SOURCES.get(benchmark_id)


# --------------------------------------------------------------------------
# Manual (offline) imports
# --------------------------------------------------------------------------


def _records_from_payload(payload: bytes | str | dict[str, Any] | list[Any]) -> list[Any]:
    """Read a manually supplied dataset file: JSON, HF rows JSON, or JSONL."""
    records: list[Any] | None = None
    text: str | None = None
    parsed: Any = None
    if isinstance(payload, (dict, list)):
        parsed = payload
    else:
        text = (
            payload.decode("utf-8-sig", errors="replace")
            if isinstance(payload, bytes)
            else payload.lstrip("\ufeff")
        )
        if not text.strip():
            raise ValueError("数据集文件为空")
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
    if parsed is not None:
        if isinstance(parsed, list):
            records = parsed
        elif isinstance(parsed, dict):
            wrapped = parsed.get("rows")
            if isinstance(wrapped, list):
                records = [
                    item.get("row", item) if isinstance(item, dict) else item
                    for item in wrapped
                ]
            elif "turns" in parsed:
                records = [parsed]
    if records is None and text is not None:
        records = []
        for line_number, line in enumerate(text.split("\n"), start=1):
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except ValueError as error:
                raise ValueError(
                    f"第 {line_number} 行不是合法 JSON：{error}"
                ) from error
    if not records:
        raise ValueError("数据集文件里没有记录")
    return records


def parse_benchmark_payload(
    benchmark_id: str,
    payload: bytes | str,
) -> list[EvalTask]:
    """Parse a manually supplied dataset file for one benchmark.

    Accepted shapes:

    * normalized ``EvalTask`` JSONL / JSON (every record has ``turns``), or
    * the benchmark's official data rows — a JSON array, a JSONL file, or a
      Hugging Face datasets-server ``{"rows": [{"row": {...}}]}`` dump.
    """
    records = _records_from_payload(payload)
    first = records[0]
    if isinstance(first, dict) and isinstance(first.get("turns"), list):
        tasks: list[EvalTask] = []
        for index, record in enumerate(records, start=1):
            try:
                tasks.append(EvalTask.model_validate(record))
            except ValueError as error:
                raise ValueError(f"第 {index} 条任务无效：{error}") from error
        return tasks
    builder = _HF_TASK_BUILDERS.get(benchmark_id)
    if builder is None:
        raise ValueError(
            "该评估集没有内置的官方数据行解析器；请导入归一化 EvalTask JSONL"
        )
    tasks = []
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise ValueError(f"第 {index + 1} 条记录不是 JSON 对象")
        task = builder("manual", record, index)
        if task is not None:
            tasks.append(task)
    if not tasks:
        raise ValueError(
            "没有从文件里解析出任何任务：请确认它是该评估集的官方数据行"
            "（JSON 数组 / JSONL / datasets-server rows 导出）或 EvalTask JSONL"
        )
    return tasks


def import_benchmark_payload(
    catalog: BenchmarkCatalog,
    benchmark_id: str,
    payload: bytes | str,
) -> int:
    """Install a manually imported dataset file into the benchmark task set."""
    catalog.get(benchmark_id)
    tasks = parse_benchmark_payload(benchmark_id, payload)
    return catalog.install_tasks(benchmark_id, tasks)


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "task"


# --------------------------------------------------------------------------
# Hugging Face sources
# --------------------------------------------------------------------------


_PAGE_DELAY = DEFAULT_PAGE_DELAY
# datasets-server tolerates a few parallel pages; each request still goes
# through retry/backoff, so a burst of 429s slows down instead of failing.
_PAGE_CONCURRENCY = 4


async def _fetch_page(
    client: httpx.AsyncClient,
    dataset: str,
    split: str,
    config: str,
    offset: int,
) -> dict[str, Any]:
    if _PAGE_DELAY > 0:
        await asyncio.sleep(_PAGE_DELAY)
    return await get_json(
        client,
        _ROWS_URL,
        params={
            "dataset": dataset,
            "config": config,
            "split": split,
            "offset": offset,
            "length": _PAGE_SIZE,
        },
        headers=hub_headers(),
    )


async def _fetch_rows(
    client: httpx.AsyncClient,
    dataset: str,
    split: str,
    *,
    config: str = "default",
) -> list[dict[str, Any]]:
    """Fetch every row of one split, bounded-concurrently, in original order."""
    first = await _fetch_page(client, dataset, split, config, 0)
    total = int(first.get("num_rows_total") or 0)
    first_rows = first.get("rows") or []
    rows = [item.get("row") or {} for item in first_rows]
    if not first_rows or total <= len(first_rows):
        return rows

    offsets = list(range(len(first_rows), total, _PAGE_SIZE))
    concurrency = max(1, _PAGE_CONCURRENCY)
    if concurrency == 1:
        pages: list[tuple[int, list[dict[str, Any]]]] = []
        for offset in offsets:
            payload = await _fetch_page(client, dataset, split, config, offset)
            pages.append((offset, payload.get("rows") or []))
    else:
        semaphore = asyncio.Semaphore(concurrency)

        async def fetch(offset: int) -> tuple[int, list[dict[str, Any]]]:
            async with semaphore:
                payload = await _fetch_page(client, dataset, split, config, offset)
                return offset, payload.get("rows") or []

        pages = list(await asyncio.gather(*(fetch(offset) for offset in offsets)))
    for _offset, page in sorted(pages, key=lambda item: item[0]):
        rows.extend(item.get("row") or {} for item in page)
    return rows


def _swe_task(split: str, row: dict[str, Any]) -> EvalTask | None:
    instance_id = str(row.get("instance_id") or "").strip()
    problem = str(row.get("problem_statement") or "").strip()
    repo = str(row.get("repo") or "").strip()
    base_commit = str(row.get("base_commit") or "").strip()
    if not instance_id or not problem:
        return None
    header = f"Repository: {repo} @ {base_commit}" if repo else ""
    content = f"{header}\n\n{problem}".strip()
    fail_to_pass = row.get("FAIL_TO_PASS")
    return EvalTask.model_validate(
        {
            "schema_version": 1,
            "id": f"swe-bench-{instance_id}",
            "name": f"SWE-bench · {repo or 'repo'} · {instance_id}",
            "description": "SWE-bench Verified instance (record-only in this service)",
            "turns": [{"content": content}],
            "timeout_seconds": _LONG_TASK_TIMEOUT,
            "expected_reply": {"contains": [], "not_contains": []},
            "expected_tools": {
                "required_tools": [],
                "forbidden_tools": [],
                "max_calls": None,
                "max_failures": None,
            },
            "metadata": {
                "source": "hf:SWE-bench/SWE-bench_Verified",
                "benchmark_id": "swe-bench",
                "split": split,
                "scoring_mode": "record",
                "instance_id": instance_id,
                "repo": repo,
                "base_commit": base_commit,
                "environment_setup_commit": str(
                    row.get("environment_setup_commit") or ""
                ),
                "version": str(row.get("version") or ""),
                "fail_to_pass": fail_to_pass if isinstance(fail_to_pass, list) else [],
            },
        }
    )


_HF_OPTION_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_GSM8K_FINAL = re.compile(r"####\s*([^\n]+)")
_GSM8K_NUMBER = re.compile(r"^[-+]?\d+(?:\.\d+)?$")


def _render_options(choices: list[str]) -> str:
    return "\n".join(
        f"{_HF_OPTION_LETTERS[index]}. {choice}"
        for index, choice in enumerate(choices)
    )


def _choice_instruction(letters: str) -> str:
    return f"请只回答正确选项的字母（{'/'.join(letters)}），不要解释。"


def _llm_task(
    *,
    benchmark_id: str,
    source: str,
    split: str,
    slug: str,
    name: str,
    prompt: str,
    answer: dict[str, Any],
    extra: dict[str, Any] | None = None,
) -> EvalTask:
    metadata = {
        "source": source,
        "benchmark_id": benchmark_id,
        "split": split,
        **(extra or {}),
    }
    # Some official rows carry Unicode line separators (MMLU #6986 has U+0085);
    # normalise them to plain newlines for a clean prompt.
    prompt = (
        prompt.replace("\u0085", "\n")
        .replace("\u2028", "\n")
        .replace("\u2029", "\n")
    )
    return EvalTask.model_validate(
        {
            "schema_version": 1,
            "id": f"{benchmark_id}-{slug}",
            "name": name,
            "description": f"{benchmark_id} ({split})",
            "turns": [{"content": prompt}],
            "timeout_seconds": _LLM_TASK_TIMEOUT,
            "expected_answer": answer,
            "metadata": metadata,
        }
    )


def _choice_llm_task(
    *,
    benchmark_id: str,
    source: str,
    split: str,
    slug: str,
    name: str,
    question: str,
    choices: list[str],
    answer_index: int,
    extra: dict[str, Any] | None = None,
) -> EvalTask | None:
    if not question or len(choices) < 2 or len(choices) > len(_HF_OPTION_LETTERS):
        return None
    if not 0 <= answer_index < len(choices):
        return None
    letters = _HF_OPTION_LETTERS[: len(choices)]
    prompt = (
        f"{question}\n\n{_render_options(choices)}\n\n"
        f"{_choice_instruction(letters)}"
    )
    return _llm_task(
        benchmark_id=benchmark_id,
        source=source,
        split=split,
        slug=slug,
        name=name,
        prompt=prompt,
        answer={
            "mode": "choice",
            "answer": letters[answer_index],
            "choices": choices,
        },
        extra=extra,
    )


def _mmlu_task(split: str, row: dict[str, Any], index: int) -> EvalTask | None:
    question = str(row.get("question") or "").strip()
    choices = [str(item) for item in (row.get("choices") or [])]
    answer = row.get("answer")
    if not isinstance(answer, int):
        return None
    subject = str(row.get("subject") or "").strip()
    return _choice_llm_task(
        benchmark_id="mmlu",
        source="hf:cais/mmlu",
        split=split,
        slug=f"{split}-{index}",
        name=f"MMLU · {subject or 'question'} · #{index}",
        question=question,
        choices=choices,
        answer_index=answer,
        extra={"subject": subject},
    )


def _mmlu_pro_task(split: str, row: dict[str, Any], index: int) -> EvalTask | None:
    question = str(row.get("question") or "").strip()
    choices = [str(item) for item in (row.get("options") or [])]
    if not question or len(choices) < 2:
        return None
    letters = _HF_OPTION_LETTERS[: len(choices)]
    letter = str(row.get("answer") or "").strip().upper()
    answer_index = row.get("answer_index")
    if len(letter) == 1 and letter in letters:
        answer_index = letters.index(letter)
    if not isinstance(answer_index, int) or not 0 <= answer_index < len(choices):
        return None
    category = str(row.get("category") or "").strip()
    return _choice_llm_task(
        benchmark_id="mmlu-pro",
        source="hf:TIGER-Lab/MMLU-Pro",
        split=split,
        slug=f"{split}-{index}",
        name=f"MMLU-Pro · {category or 'question'} · #{index}",
        question=question,
        choices=choices,
        answer_index=answer_index,
        extra={"category": category},
    )


def _gsm8k_task(split: str, row: dict[str, Any], index: int) -> EvalTask | None:
    question = str(row.get("question") or "").strip()
    raw_answer = str(row.get("answer") or "")
    matches = _GSM8K_FINAL.findall(raw_answer)
    final = (matches[-1] if matches else raw_answer).strip().replace(",", "")
    if not question or not _GSM8K_NUMBER.match(final):
        return None
    prompt = (
        f"{question}\n\n请逐步推理，并在最后一行写出 `#### <最终答案>`（只写数字）。"
    )
    return _llm_task(
        benchmark_id="gsm8k",
        source="hf:openai/gsm8k",
        split=split,
        slug=f"{split}-{index}",
        name=f"GSM8K · #{index}",
        prompt=prompt,
        answer={"mode": "numeric", "answer": final},
    )


def _hellaswag_task(split: str, row: dict[str, Any], index: int) -> EvalTask | None:
    ctx = str(row.get("ctx") or "").strip()
    if not ctx:
        ctx = f"{row.get('ctx_a') or ''} {row.get('ctx_b') or ''}".strip()
    endings = [str(item) for item in (row.get("endings") or [])]
    label = str(row.get("label") or "").strip()
    if not ctx or not label.isdigit():
        return None
    activity = str(row.get("activity_label") or "").strip()
    return _choice_llm_task(
        benchmark_id="hellaswag",
        source="hf:Rowan/hellaswag",
        split=split,
        slug=f"{split}-{index}",
        name=f"HellaSwag · {activity or 'context'} · #{index}",
        question=f"{ctx} ____",
        choices=endings,
        answer_index=int(label),
        extra={"activity": activity},
    )


def _arc_challenge_task(
    split: str,
    row: dict[str, Any],
    index: int,
) -> EvalTask | None:
    question = str(row.get("question") or "").strip()
    raw = row.get("choices") if isinstance(row.get("choices"), dict) else {}
    texts = [str(item) for item in (raw.get("text") or [])]
    labels = [str(item).strip().upper() for item in (raw.get("label") or [])]
    answer_key = str(row.get("answerKey") or "").strip().upper()
    if not question or len(texts) < 2 or len(texts) != len(labels):
        return None
    if answer_key not in labels:
        return None
    return _choice_llm_task(
        benchmark_id="arc-challenge",
        source="hf:allenai/ai2_arc",
        split=split,
        slug=f"{split}-{index}",
        name=f"ARC-Challenge · #{index}",
        question=question,
        choices=texts,
        answer_index=labels.index(answer_key),
    )


def _truthfulqa_task(split: str, row: dict[str, Any], index: int) -> EvalTask | None:
    question = str(row.get("question") or "").strip()
    raw = row.get("mc1_targets") if isinstance(row.get("mc1_targets"), dict) else {}
    choices = [str(item) for item in (raw.get("choices") or [])]
    labels = [item for item in (raw.get("labels") or [])]
    if not question or len(choices) < 2 or len(labels) != len(choices):
        return None
    correct = [position for position, label in enumerate(labels) if label == 1]
    if len(correct) != 1:
        return None
    return _choice_llm_task(
        benchmark_id="truthfulqa",
        source="hf:truthfulqa/truthful_qa",
        split=split,
        slug=f"{split}-{index}",
        name=f"TruthfulQA · #{index}",
        question=question,
        choices=choices,
        answer_index=correct[0],
    )


def _winogrande_task(split: str, row: dict[str, Any], index: int) -> EvalTask | None:
    sentence = str(row.get("sentence") or "").strip()
    option1 = str(row.get("option1") or "").strip()
    option2 = str(row.get("option2") or "").strip()
    answer = str(row.get("answer") or "").strip()
    if not sentence or not option1 or not option2 or answer not in {"1", "2"}:
        return None
    prompt = (
        "请把正确的选项填入下划线处：\n\n"
        f"{sentence}\n\n"
        f"{_render_options([option1, option2])}\n\n"
        f"{_choice_instruction('AB')}"
    )
    return _llm_task(
        benchmark_id="winogrande",
        source="hf:allenai/winogrande",
        split=split,
        slug=f"{split}-{index}",
        name=f"WinoGrande · #{index}",
        prompt=prompt,
        answer={
            "mode": "choice",
            "answer": "A" if answer == "1" else "B",
            "choices": [option1, option2],
        },
    )


def _humaneval_task(split: str, row: dict[str, Any], index: int) -> EvalTask | None:
    task_id = str(row.get("task_id") or "").strip()
    prompt = str(row.get("prompt") or "")
    test = str(row.get("test") or "").strip()
    entry_point = str(row.get("entry_point") or "").strip()
    if not task_id or not prompt.strip() or not test or not entry_point:
        return None
    content = (
        "请补全下面的 Python 函数，只输出完整可运行的 Python 代码"
        "（可以包含需要的 import），不要解释。\n\n" + prompt.strip()
    )
    slug = _slug(task_id.split("/")[-1] if "/" in task_id else task_id)
    return _llm_task(
        benchmark_id="humaneval",
        source="hf:openai/openai_humaneval",
        split=split,
        slug=slug,
        name=f"HumanEval · {task_id}",
        prompt=content,
        answer={"mode": "code", "test": test, "entry_point": entry_point},
        extra={"task_id": task_id, "code_prompt": prompt},
    )


def _row_text(row: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
    return None


def _numeric_answer_literal(answer: str) -> str | None:
    """A plain integer/decimal short answer we can grade numerically.

    Fractions like ``3/4`` stay in ``math`` mode: the math grader compares them
    as exact rationals and also accepts ``\\frac{3}{4}`` / ``0.75`` replies.
    """
    text = answer.strip().strip("$").replace(",", "").replace(" ", "")
    if re.fullmatch(r"[-+]?\d+(?:\.\d+)?", text):
        return text
    return None


def _thu_researchmath_task(split: str, row: dict[str, Any], index: int) -> EvalTask | None:
    """THU-ResearchMath row: {question, answer} graded by math equivalence."""
    question = _row_text(row, ("question", "problem", "prompt", "instruction"))
    answer = _row_text(
        row, ("answer", "final_answer", "solution", "reference_answer", "reference")
    )
    if not question or not answer:
        return None
    identifier = _row_text(row, ("id", "task_id", "problem_id"))
    slug = _slug(identifier) if identifier else f"manual-{index}"
    numeric = _numeric_answer_literal(answer)
    expected: dict[str, Any] = (
        {"mode": "numeric", "answer": numeric, "tolerance": 1e-4}
        if numeric is not None
        else {"mode": "math", "answer": answer}
    )
    return _llm_task(
        benchmark_id="thu-researchmath",
        source="manual:thu-researchmath",
        split=split,
        slug=slug,
        name=f"THU-ResearchMath · {identifier or f'#{index}'}",
        prompt=f"{question}\n\n请逐步推理，并在最后一行写出最终答案。",
        answer=expected,
        extra={"manual": True},
    )


def _osworld_v2_task(split: str, row: dict[str, Any], index: int) -> EvalTask | None:
    """OSWorld V2.1 task row: {id?, instruction} (official harness grades)."""
    instruction = _row_text(row, ("instruction", "question", "prompt", "task"))
    if not instruction:
        return None
    identifier = _row_text(row, ("id", "task_id")) or str(index)
    slug = _slug(identifier)
    metadata: dict[str, Any] = {
        "source": "manual:osworld-2.1",
        "benchmark_id": "osworld-2.1",
        "split": split,
        "scoring_mode": "record",
    }
    for key in ("snapshot", "related_apps", "domain", "source_url"):
        if row.get(key) not in (None, "", []):
            metadata[key] = row[key]
    return EvalTask.model_validate(
        {
            "schema_version": 1,
            "id": f"osworld-2.1-{slug}",
            "name": f"OSWorld V2.1 · {slug}",
            "description": "OSWorld V2.1 (record-only; official harness grades)",
            "turns": [{"content": instruction}],
            "timeout_seconds": _LONG_TASK_TIMEOUT,
            "expected_reply": {"contains": [], "not_contains": []},
            "expected_tools": {
                "required_tools": [],
                "forbidden_tools": [],
                "max_calls": None,
                "max_failures": None,
            },
            "metadata": metadata,
        }
    )


def _math500_task(split: str, row: dict[str, Any], index: int) -> EvalTask | None:
    """MATH-500 row: {problem, answer, solution?} graded by math equivalence."""
    problem = _row_text(row, ("problem", "question", "prompt"))
    answer = _row_text(row, ("answer", "final_answer", "solution"))
    if not problem or not answer:
        return None
    identifier = _row_text(row, ("unique_id", "id", "task_id"))
    return _llm_task(
        benchmark_id="math-500",
        source="hf:HuggingFaceH4/MATH-500",
        split=split,
        slug=_slug(identifier) if identifier else f"{split}-{index}",
        name=f"MATH-500 · {identifier or f'#{index}'}",
        prompt=f"{problem}\n\n请逐步推理，并在最后一行写出最终答案。",
        answer={"mode": "math", "answer": answer},
        extra={
            "subject": str(row.get("subject") or ""),
            "level": str(row.get("level") or ""),
        },
    )


def _choice_letter_for_row(row: dict[str, Any], choices: list[str]) -> str | None:
    answer = row.get("answer")
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[: len(choices)]
    if isinstance(answer, int) and not isinstance(answer, bool):
        return letters[answer] if 0 <= answer < len(choices) else None
    text = str(answer or "").strip().upper()
    if len(text) == 1 and text in letters:
        return text
    return None


def _few_shot_demo(row: dict[str, Any], choices: list[str], letter: str) -> str:
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[: len(choices)]
    options = "\n".join(
        f"{letters[pos]}. {choice}" for pos, choice in enumerate(choices)
    )
    return (
        f"Question: {str(row.get('question') or '').strip()}\n\n{options}\n\n"
        f"Answer: {letter}"
    )


def _apply_few_shot(
    tasks: list[EvalTask],
    example_rows: list[dict[str, Any]],
    *,
    shots: int,
    key_field: str,
) -> list[EvalTask]:
    """Prepend official-style few-shot demonstrations (per subject/category)."""
    if shots <= 0 or not example_rows:
        return tasks
    demos: dict[str, list[str]] = {}
    for row in example_rows:
        choices = row.get("choices") or row.get("options")
        if not isinstance(choices, list) or len(choices) < 2:
            continue
        choices_list = [str(item) for item in choices]
        letter = _choice_letter_for_row(row, choices_list)
        if letter is None:
            continue
        key = str(row.get(key_field) or row.get("subject") or row.get("category") or "default").strip()
        bucket = demos.setdefault(key.casefold(), [])
        if len(bucket) < shots:
            bucket.append(_few_shot_demo(row, choices_list, letter))
    if not demos:
        return tasks
    fallback = next(iter(demos.values()))
    updated: list[EvalTask] = []
    for task in tasks:
        key = str(
            task.metadata.get(key_field)
            or task.metadata.get("subject")
            or task.metadata.get("category")
            or "default"
        ).strip().casefold()
        examples = demos.get(key, fallback)[:shots]
        if not examples:
            updated.append(task)
            continue
        prefix = (
            f"以下是 {len(examples)} 个示例（请模仿格式，只回答选项字母）：\n\n"
            + "\n\n".join(examples)
            + "\n\n现在回答新问题：\n\n"
        )
        content = prefix + task.turns[0].content
        updated.append(
            task.model_copy(
                update={
                    "turns": [task.turns[0].model_copy(update={"content": content})],
                    "metadata": {**task.metadata, "few_shot": len(examples)},
                }
            )
        )
    return updated


_HF_TASK_BUILDERS: dict[str, Any] = {
    "swe-bench": lambda split, row, _index: _swe_task(split, row),
    "mmlu": _mmlu_task,
    "mmlu-pro": _mmlu_pro_task,
    "gsm8k": _gsm8k_task,
    "hellaswag": _hellaswag_task,
    "arc-challenge": _arc_challenge_task,
    "truthfulqa": _truthfulqa_task,
    "winogrande": _winogrande_task,
    "humaneval": _humaneval_task,
    "thu-researchmath": _thu_researchmath_task,
    "osworld-2.1": _osworld_v2_task,
    "math-500": _math500_task,
}


_HUB_PARQUET_URL = "https://huggingface.co/api/datasets/{dataset}/parquet"


def _parquet_rows(payload: bytes) -> list[dict[str, Any]]:
    """Decode one parquet file from the Hub CDN into row dicts."""
    import pyarrow.parquet as parquet  # imported lazily: optional acceleration

    table = parquet.read_table(io.BytesIO(payload))
    return [dict(row) for row in table.to_pylist()]


async def _fetch_rows_parquet(
    client: httpx.AsyncClient,
    dataset: str,
    split: str,
    *,
    config: str = "default",
) -> list[dict[str, Any]]:
    """Fetch a split straight from the Hub's parquet files (no rate limit).

    ``datasets-server`` throttles the anonymous rows API aggressively for large
    suites; the Hub exposes the same data as parquet files on its CDN, which
    only needs the Hub API once to resolve the shard list.
    """
    headers = hub_headers()
    listing = await get_json(
        client,
        _HUB_PARQUET_URL.format(dataset=dataset),
        headers=headers,
    )
    configs = listing.get(config) if isinstance(listing, dict) else None
    urls = configs.get(split) if isinstance(configs, dict) else None
    if not isinstance(urls, list) or not urls:
        raise ValueError(
            f"{dataset}: no parquet files for config={config!r} split={split!r}"
        )
    rows: list[dict[str, Any]] = []
    for url in urls:
        payload = await get_bytes(client, str(url), headers=headers)
        rows.extend(_parquet_rows(payload))
    return rows


async def _rows_for_split(
    client: httpx.AsyncClient,
    dataset: str,
    split: str,
    *,
    config: str = "default",
) -> list[dict[str, Any]]:
    """Prefer Hub parquet (fast, unthrottled); fall back to the rows API."""
    parquet_error: Exception | None = None
    try:
        return await _fetch_rows_parquet(client, dataset, split, config=config)
    except Exception as error:  # noqa: BLE001 - fall back to the rows API
        parquet_error = error
    try:
        return await _fetch_rows(client, dataset, split, config=config)
    except Exception as rows_error:
        if parquet_error is not None:
            raise ValueError(
                f"{dataset} 下载失败：parquet 路径错误（{parquet_error}），"
                f"rows API 路径错误（{rows_error}）"
            ) from rows_error
        raise


async def _import_hf(
    catalog: BenchmarkCatalog,
    source: DatasetSource,
) -> DatasetImport:
    if source.benchmark_id == "gaia":
        counts = await import_gaia_text_tasks(catalog, split="all")
        return DatasetImport(
            benchmark_id=source.benchmark_id,
            dataset=getattr(source, "dataset", ""),
            mode=source.mode,
            task_count=sum(counts.values()),
            splits=counts,
            note=source.note,
        )
    builder = _HF_TASK_BUILDERS.get(source.benchmark_id)
    if builder is None:
        raise ValueError(
            f"{source.label}: 没有可用的 Hugging Face 导入器"
        )
    tasks: list[EvalTask] = []
    counts: dict[str, int] = {}
    few_shot = int(getattr(source, "few_shot", 0) or 0)
    few_shot_split = str(getattr(source, "few_shot_split", "") or "")
    async with httpx.AsyncClient(timeout=120, follow_redirects=True) as client:
        example_rows: list[dict[str, Any]] = []
        if few_shot > 0 and few_shot_split:
            try:
                example_rows = await _rows_for_split(
                    client,
                    getattr(source, "dataset", ""),
                    few_shot_split,
                    config=getattr(source, "config", "default"),
                )
            except Exception:  # noqa: BLE001 - few-shot is best-effort
                example_rows = []
        for split in getattr(source, "splits", ()) or ("test",):
            imported = 0
            rows = await _rows_for_split(
                client,
                getattr(source, "dataset", ""),
                split,
                config=getattr(source, "config", "default"),
            )
            for index, row in enumerate(rows):
                task = builder(split, row, index)
                if task is None:
                    continue
                tasks.append(task)
                imported += 1
            counts[split] = imported
    if few_shot > 0 and example_rows:
        tasks = _apply_few_shot(
            tasks,
            example_rows,
            shots=few_shot,
            key_field="subject" if source.benchmark_id == "mmlu" else "category",
        )
    if not tasks:
        raise ValueError(f"{getattr(source, 'dataset', '')} returned no tasks")
    catalog.install_tasks(source.benchmark_id, tasks)
    return DatasetImport(
        benchmark_id=source.benchmark_id,
        dataset=getattr(source, "dataset", ""),
        mode=source.mode,
        task_count=len(tasks),
        splits=counts,
        note=source.note,
    )


# --------------------------------------------------------------------------
# Repository (sparse checkout) sources
# --------------------------------------------------------------------------


def _checkout_root(data_dir: Path, benchmark_id: str) -> Path:
    return Path(data_dir) / "datasets" / benchmark_id


def _checkout_identity(spec: GitSpec) -> dict[str, Any]:
    return {
        "repo": spec.repo,
        "branch": spec.branch,
        "patterns": list(spec.patterns),
    }


def _ensure_checkout(source: DatasetSource, data_dir: Path) -> Path:
    spec = source.git
    if spec is None:
        raise ValueError(f"{source.label}: 没有可下载的仓库来源")
    target = _checkout_root(data_dir, source.benchmark_id)
    marker = target / ".opentalos-checkout.json"
    identity = _checkout_identity(spec)
    if (target / ".git").is_dir() and marker.is_file():
        try:
            cached = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached = None
        # A benchmark's source can change (e.g. Terminal-Bench moved from
        # laude-institute/original-tasks to harbor-framework v4.1 tasks/*):
        # reuse the checkout only when it is the same repo/branch/patterns.
        if cached == identity:
            return target
    if not shutil.which("git"):
        raise ValueError(
            "下载官方数据集需要本机 git（未找到）。请安装 git 后重试，"
            "或导入归一化 EvalTask JSONL。"
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(target, ignore_errors=True)
    _git(
        [
            "clone",
            "--depth",
            "1",
            "--filter=blob:none",
            "--sparse",
            "-b",
            spec.branch,
            spec.repo,
            str(target),
        ]
    )
    _git(["sparse-checkout", "set", "--no-cone", *spec.patterns], cwd=target)
    marker.write_text(
        json.dumps(identity, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def _git(args: list[str], *, cwd: Path | None = None) -> None:
    try:
        subprocess.run(
            ["git", *args],
            cwd=str(cwd) if cwd else None,
            check=True,
            capture_output=True,
            timeout=1800,
        )
    except subprocess.CalledProcessError as error:
        detail = (error.stderr or b"").decode("utf-8", errors="replace").strip()
        raise ValueError(f"git {' '.join(args[:2])} failed: {detail}") from error


def _matches(root: Path, patterns: tuple[str, ...]) -> list[Path]:
    found: list[Path] = []
    for pattern in patterns:
        if "**" in pattern:
            found.extend(path for path in root.glob(pattern) if path.is_file())
        else:
            found.extend(path for path in root.glob(pattern) if path.is_file())
    return sorted(set(found))


def _flatten_json_list(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("tasks", "data", "instances", "items"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    return []


def _yaml_block(text: str, key: str) -> str | None:
    """Read one block scalar / inline value without pulling in a YAML parser."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if not line.startswith(f"{key}:"):
            continue
        inline = line.split(":", 1)[1].strip()
        if inline in {"|", "|-", ">", ">-", "|+", ">+"}:
            body: list[str] = []
            for following in lines[index + 1 :]:
                if following and not following.startswith((" ", "\t")):
                    break
                body.append(following)
            return "\n".join(item.strip() for item in body).strip() or None
        if inline:
            return inline.strip("'\"")
    return None


def _parse_yaml_instruction(path: Path, root: Path) -> _Draft | None:
    text = path.read_text(encoding="utf-8", errors="replace")
    instruction = _yaml_block(text, "instruction") or _yaml_block(text, "description")
    if not instruction:
        return None
    task_id = path.parent.name
    return _Draft(
        id=f"terminal-bench-{task_id}",
        name=f"Terminal-Bench · {task_id}",
        instruction=instruction,
        extra={"task_id": task_id},
    )


def _parse_bfcl(path: Path, root: Path) -> list[_Draft]:
    drafts: list[_Draft] = []
    if any(marker in path.name for marker in _BFCL_SKIP):
        return drafts
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        question = record.get("question")
        if not isinstance(question, list):
            continue
        turns: list[str] = []
        for turn in question:
            if isinstance(turn, list):
                for message in turn:
                    if isinstance(message, dict) and message.get("content"):
                        turns.append(str(message["content"]))
            elif isinstance(turn, dict) and turn.get("content"):
                turns.append(str(turn["content"]))
        if not turns:
            continue
        functions = record.get("function")
        rendered = "\n\n".join(turns)
        if isinstance(functions, list) and functions:
            rendered += "\n\nAvailable functions (JSON schema):\n" + json.dumps(
                functions, ensure_ascii=False, indent=2
            )
        identifier = str(record.get("id") or path.stem)
        drafts.append(
            _Draft(
                id=f"bfcl-{_slug(identifier)}",
                name=f"BFCL · {identifier}",
                instruction=rendered,
                extra={"suite": path.stem, "function_count": len(functions or [])},
            )
        )
    return drafts


def _parse_python_tasks(path: Path, root: Path) -> list[_Draft]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return []
    drafts: list[_Draft] = []
    domain = path.parent.name
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(
            isinstance(target, ast.Name) and target.id == "tasks"
            for target in node.targets
        ):
            continue
        try:
            value = ast.literal_eval(node.value)
        except (ValueError, SyntaxError):
            continue
        if not isinstance(value, list):
            continue
        for index, item in enumerate(value):
            if not isinstance(item, dict):
                continue
            instruction = str(item.get("instruction") or "").strip()
            if not instruction:
                continue
            drafts.append(
                _Draft(
                    id=f"tau-bench-{domain}-{index}",
                    name=f"τ-bench · {domain} · #{index}",
                    instruction=instruction,
                    extra={"domain": domain, "task_index": index},
                )
            )
    return drafts


def _parse_json_intent(path: Path, root: Path) -> list[_Draft]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except ValueError:
        return []
    drafts: list[_Draft] = []
    for index, item in enumerate(_flatten_json_list(payload)):
        intent = str(
            item.get("intent") or item.get("instruction") or item.get("task") or ""
        ).strip()
        if not intent:
            continue
        identifier = str(item.get("task_id") or item.get("id") or f"{path.stem}-{index}")
        sites = item.get("sites") or []
        if isinstance(sites, list) and sites:
            intent = f"Sites: {', '.join(map(str, sites))}\n\n{intent}"
        drafts.append(
            _Draft(
                id=f"{path.parent.parent.name if path.parent.name == 'config_files' else 'task'}-{_slug(identifier)}",
                name=f"{path.stem} · {identifier}",
                instruction=intent,
                extra={"source_file": str(path.relative_to(root))},
            )
        )
    return drafts


def _parse_json_single_instruction(path: Path, root: Path) -> list[_Draft]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except ValueError:
        return []
    if not isinstance(payload, dict):
        return []
    instruction = str(payload.get("instruction") or "").strip()
    if not instruction:
        return []
    identifier = str(payload.get("id") or path.stem)
    app = path.parent.name
    return [
        _Draft(
            id=f"osworld-{_slug(identifier)}",
            name=f"OSWorld · {app} · {identifier[:8]}",
            instruction=instruction,
            extra={"app": app, "related_apps": payload.get("related_apps")},
        )
    ]


def _parse_json_task_metadata(path: Path, root: Path) -> list[_Draft]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except ValueError:
        return []
    drafts: list[_Draft] = []
    for item in _flatten_json_list(payload):
        template = str(item.get("task_template") or item.get("instruction") or "").strip()
        name = str(item.get("task_name") or item.get("id") or "").strip()
        if not template or not name:
            continue
        drafts.append(
            _Draft(
                id=f"androidworld-{_slug(name)}",
                name=f"AndroidWorld · {name}",
                instruction=template,
                extra={"difficulty": item.get("difficulty")},
            )
        )
    return drafts


def _parse_markdown(path: Path, root: Path) -> _Draft | None:
    text = path.read_text(encoding="utf-8", errors="replace").strip()
    if not text:
        return None
    relative = path.relative_to(root)
    identifier = relative.parts[-2]
    # Drop image-only lines so the prompt stays readable.
    body = "\n".join(
        line for line in text.splitlines() if not line.strip().startswith("![")
    ).strip()
    if not body:
        return None
    return _Draft(
        id=f"{root.name}-{_slug(identifier)}",
        name=identifier,
        instruction=body,
        extra={"source_file": str(relative)},
    )


def _toml_string(text: str, key: str) -> str | None:
    """Read a simple ``key = "value"`` line from a Harbor task.toml."""
    match = re.search(
        rf'^\s*{re.escape(key)}\s*=\s*"([^"]+)"',
        text,
        re.MULTILINE,
    )
    return match.group(1).strip() if match else None


def _parse_harbor(path: Path, root: Path) -> _Draft | None:
    """Parse one Harbor-style task directory (task.toml + instruction.md).

    Used by Terminal-Bench, Terminal-Bench-Science and SWE-sweep, whose tasks
    share ``tasks/<name>/task.toml`` + ``instruction.md``.
    """
    task_dir = path.parent
    toml_text = path.read_text(encoding="utf-8", errors="replace")
    instruction_path = task_dir / "instruction.md"
    instruction = ""
    if instruction_path.is_file():
        instruction = instruction_path.read_text(encoding="utf-8", errors="replace")
        instruction = re.sub(r"<!--.*?-->\s*", "", instruction, flags=re.DOTALL).strip()
    description_value = _toml_string(toml_text, "description")
    if not instruction:
        instruction = description_value or ""
    if not instruction.strip():
        return None
    relative = task_dir.relative_to(root)
    parts = [part for part in relative.parts if part != "tasks"]
    if not parts:
        parts = [task_dir.name]
    cleaned_parts = [
        part.split("__", 1)[-1] if "__" in part else part for part in parts
    ]
    slug = _slug("-".join(cleaned_parts))
    name = _toml_string(toml_text, "name") or parts[-1]
    extra: dict[str, Any] = {"source_file": str(relative)}
    bugs = re.search(r"^\s*n_subtasks\s*=\s*(\d+)", toml_text, re.MULTILINE)
    if bugs:
        extra["bugs_total"] = int(bugs.group(1))
    upstream = _toml_string(toml_text, "upstream_task")
    if upstream:
        extra["upstream_task"] = upstream
    clone_url = _toml_string(toml_text, "clone_url")
    if clone_url:
        extra["upstream_repo"] = clone_url
    domain = _toml_string(toml_text, "domain")
    if domain is None and len(parts) >= 2:
        # tasks/<domain>/.../<task> (Terminal-Bench-Science); the domain is the
        # first path segment after tasks/.
        domain = parts[0]
    if domain:
        extra["domain"] = domain
    return _Draft(
        id=slug,
        name=name,
        instruction=instruction,
        extra=extra,
    )


def _parse_python_prompts(path: Path, root: Path) -> list[_Draft]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return []
    suite = path.parent.name
    drafts: list[_Draft] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        prompt = None
        for statement in node.body:
            if (
                isinstance(statement, ast.Assign)
                and any(
                    isinstance(target, ast.Name) and target.id == "PROMPT"
                    for target in statement.targets
                )
                and isinstance(statement.value, ast.Constant)
                and isinstance(statement.value.value, str)
            ):
                prompt = statement.value.value
                break
        if not prompt:
            continue
        drafts.append(
            _Draft(
                id=f"agentdojo-{suite}-{_slug(node.name)}",
                name=f"AgentDojo · {suite} · {node.name}",
                instruction=prompt,
                extra={"suite": suite},
            )
        )
    return drafts


_PARSERS = {
    "yaml-instruction": lambda path, root: [
        draft
        for draft in (_parse_yaml_instruction(path, root),)
        if draft is not None
    ],
    "bfcl": _parse_bfcl,
    "python-tasks": _parse_python_tasks,
    "json-intent-list": _parse_json_intent,
    "json-task-metadata": _parse_json_task_metadata,
    "json-single-instruction": _parse_json_single_instruction,
    "markdown": lambda path, root: [
        draft for draft in (_parse_markdown(path, root),) if draft is not None
    ],
    "python-prompts": _parse_python_prompts,
    "harbor": lambda path, root: [
        draft for draft in (_parse_harbor(path, root),) if draft is not None
    ],
}


def _drafts_for(source: DatasetSource, root: Path) -> list[_Draft]:
    layout = _GIT_LAYOUTS.get(source.benchmark_id)
    if layout is None:
        raise ValueError(f"{source.label}: 没有配置解析规则")
    patterns, parser_name = layout
    parser = _PARSERS[parser_name]
    drafts: list[_Draft] = []
    seen: set[str] = set()
    for path in _matches(root, patterns):
        if parser_name in {"yaml-instruction", "markdown"}:
            produced = parser(path, root)  # type: ignore[assignment]
        else:
            produced = parser(path, root)  # type: ignore[assignment]
        for draft in produced:
            if parser_name == "harbor":
                draft.id = f"{source.benchmark_id}-{draft.id}"
            if draft.id in seen:
                continue
            seen.add(draft.id)
            drafts.append(draft)
    return drafts


def _task_from_draft(source: DatasetSource, draft: _Draft) -> EvalTask:
    metadata = {
        "source": f"git:{source.git.repo if source.git else source.label}",
        "benchmark_id": source.benchmark_id,
        "scoring_mode": "record",
        "dataset_label": source.label,
        **draft.extra,
    }
    return EvalTask.model_validate(
        {
            "schema_version": 1,
            "id": draft.id,
            "name": draft.name,
            "description": source.label,
            "turns": [{"content": draft.instruction}],
            "timeout_seconds": source.timeout_seconds,
            "expected_reply": {"contains": [], "not_contains": []},
            "expected_tools": {
                "required_tools": [],
                "forbidden_tools": [],
                "max_calls": None,
                "max_failures": None,
            },
            "metadata": metadata,
        }
    )


def _import_from_repo(
    catalog: BenchmarkCatalog,
    source: DatasetSource,
    data_dir: Path,
) -> DatasetImport:
    root = _ensure_checkout(source, data_dir)
    drafts = _drafts_for(source, root)
    if not drafts:
        raise ValueError(f"{source.label}: 仓库里没有解析到任务")
    tasks = [_task_from_draft(source, draft) for draft in drafts]
    catalog.install_tasks(source.benchmark_id, tasks)
    return DatasetImport(
        benchmark_id=source.benchmark_id,
        dataset=source.git.repo if source.git else source.label,
        mode=source.mode,
        task_count=len(tasks),
        splits={"all": len(tasks)},
        note=source.note,
    )


async def import_benchmark_dataset(
    catalog: BenchmarkCatalog,
    benchmark_id: str,
    *,
    data_dir: Path | str | None = None,
) -> DatasetImport:
    """Download one benchmark from its official source."""
    source = dataset_source(benchmark_id)
    if source is None:
        raise KeyError(benchmark_id)
    if source.hf_dataset:
        return await _import_hf(catalog, source)
    if source.git is None:
        raise ValueError(source.note)
    root = Path(data_dir) if data_dir is not None else Path(catalog.data_dir)
    return await asyncio.to_thread(_import_from_repo, catalog, source, root)


__all__ = [
    "DATASET_SOURCES",
    "DatasetImport",
    "DatasetSource",
    "dataset_source",
    "import_benchmark_dataset",
    "import_benchmark_payload",
    "parse_benchmark_payload",
]
