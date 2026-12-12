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
import json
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
from .policy import DEFAULT_TIMEOUT_SECONDS

_ROWS_URL = "https://datasets-server.huggingface.co/rows"
_PAGE_SIZE = 100
_LONG_TASK_TIMEOUT = 1800.0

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
    splits: tuple[str, ...] = ()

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
        label="Terminal-Bench 官方任务（original-tasks）",
        mode="record",
        license="Apache-2.0（terminal-bench 仓库）",
        note=(
            "任务来自官方仓库 original-tasks/*/task.yaml；通过率需在容器里跑官方"
            " 测试，本服务只记录运行。"
        ),
        spec=GitSpec(
            repo="https://github.com/laude-institute/terminal-bench.git",
            branch="main",
            patterns=("/original-tasks/*/task.yaml",),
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


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "task"


# --------------------------------------------------------------------------
# Hugging Face sources
# --------------------------------------------------------------------------


async def _fetch_rows(
    client: httpx.AsyncClient,
    dataset: str,
    split: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    offset = 0
    total: int | None = None
    while total is None or offset < total:
        response = await client.get(
            _ROWS_URL,
            params={
                "dataset": dataset,
                "config": "default",
                "split": split,
                "offset": offset,
                "length": _PAGE_SIZE,
            },
        )
        response.raise_for_status()
        payload = response.json()
        if total is None:
            total = int(payload.get("num_rows_total") or 0)
        page = payload.get("rows") or []
        if not page:
            break
        rows.extend(item.get("row") or {} for item in page)
        offset += len(page)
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
    tasks: list[EvalTask] = []
    counts: dict[str, int] = {}
    async with httpx.AsyncClient(timeout=120) as client:
        for split in getattr(source, "splits", ()) or ("test",):
            imported = 0
            for row in await _fetch_rows(client, getattr(source, "dataset", ""), split):
                task = _swe_task(split, row)
                if task is not None:
                    tasks.append(task)
                    imported += 1
            counts[split] = imported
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


def _ensure_checkout(source: DatasetSource, data_dir: Path) -> Path:
    spec = source.git
    if spec is None:
        raise ValueError(f"{source.label}: 没有可下载的仓库来源")
    target = _checkout_root(data_dir, source.benchmark_id)
    if (target / ".git").is_dir():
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
]
