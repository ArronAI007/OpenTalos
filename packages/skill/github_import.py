import asyncio
import os
import re
import shutil
import tempfile
from pathlib import Path

from .discovery import _extract_description
from .execution import PathValidationError, resolve_script_path
from .models import GithubImportSkipped, GithubSkillCandidate

GITHUB_REPO_URL_PATTERN = re.compile(r"^https://github\.com/[\w.\-]+/[\w.\-]+(?:\.git)?/?$")


class GithubImportError(RuntimeError):
    """repo_url 格式不对、clone 失败等，message 直接透传给调用方（路由层据此选 400 还是 502）。"""


def validate_repo_url(repo_url: str) -> None:
    if not GITHUB_REPO_URL_PATTERN.match(repo_url):
        raise GithubImportError(
            f'"{repo_url}" 不是一个合法的 GitHub 仓库 URL，格式应为 https://github.com/<owner>/<repo>。'
        )


def _contains_symlink(root: Path) -> bool:
    """检测目录树中是否存在符号链接（不跟随链接遍历）。

    克隆来的第三方仓库可能包含指向本机任意文件的 symlink；copytree 默认会跟随链接并把
    目标内容复制进技能目录，随后 read 工具就能把它交给模型。扫描/导入阶段必须拒绝这类树。
    """
    if root.is_symlink():
        return True
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in (*dirnames, *filenames):
            if os.path.islink(os.path.join(dirpath, name)):
                return True
    return False


def scan_repo(repo_dir: Path) -> list[GithubSkillCandidate]:
    candidates = []
    # 用 os.walk(followlinks=False) 而不是 rglob：后者在部分 Python 版本会进入 symlink 目录，
    # 可能把仓库外的 SKILL.md 也扫描进来。
    for dirpath, dirnames, filenames in os.walk(repo_dir, followlinks=False):
        dirnames[:] = sorted(name for name in dirnames if not os.path.islink(os.path.join(dirpath, name)))
        if "SKILL.md" not in filenames:
            continue
        skill_md = Path(dirpath) / "SKILL.md"
        if skill_md.is_symlink():
            continue
        content = skill_md.read_text(encoding="utf-8")
        candidates.append(GithubSkillCandidate(
            relative_path=str(skill_md.parent.relative_to(repo_dir)),
            name=skill_md.parent.name,
            description=_extract_description(content),
        ))
    return candidates


def import_selected(
    repo_dir: Path, relative_paths: list[str], skills_root: Path
) -> tuple[list[str], list[GithubImportSkipped]]:
    imported: list[str] = []
    skipped: list[GithubImportSkipped] = []
    for relative_path in relative_paths:
        try:
            # resolve_script_path 对"不可信相对路径必须落在某个根目录之内"完全通用，
            # repo_dir 在这里就是那个根目录——不需要另写一套路径校验。
            source = resolve_script_path(repo_dir, relative_path)
        except PathValidationError:
            skipped.append(GithubImportSkipped(name=relative_path, reason="非法路径"))
            continue
        name = source.name
        destination = skills_root / name
        if destination.exists():
            skipped.append(GithubImportSkipped(name=name, reason="本地已存在同名技能"))
            continue
        if _contains_symlink(source):
            skipped.append(GithubImportSkipped(name=name, reason="技能目录包含符号链接，已拒绝"))
            continue
        # 防御性 symlinks=True：即使未来 _contains_symlink 的检查被绕过，也不会跟随链接复制目标内容。
        shutil.copytree(source, destination, symlinks=True)
        imported.append(name)
    return imported, skipped


async def clone_repo(repo_url: str, dest: Path) -> None:
    validate_repo_url(repo_url)
    process = await asyncio.create_subprocess_exec(
        "git", "clone", "--depth", "1", repo_url, str(dest),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await process.communicate()
    if process.returncode != 0:
        raise GithubImportError(f"git clone 失败：{stderr.decode(errors='replace').strip()}")


async def scan_github_repo(repo_url: str) -> list[GithubSkillCandidate]:
    with tempfile.TemporaryDirectory() as tmp:
        # .resolve()：macOS 的系统临时目录在 /var/... 下，是 /private/var/... 的符号链接。
        # resolve_script_path 对 skill_dir 做纯文本前缀比对——不先解析这层符号链接，
        # 之后 import_selected 里的路径校验会把合法路径误判成"跳出根目录"。
        tmp_path = Path(tmp).resolve()
        await clone_repo(repo_url, tmp_path)
        return scan_repo(tmp_path)


async def import_github_skills(
    repo_url: str, relative_paths: list[str], skills_root: Path
) -> tuple[list[str], list[GithubImportSkipped]]:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp).resolve()  # 同上，避免符号链接导致路径前缀校验误判。
        await clone_repo(repo_url, tmp_path)
        return import_selected(tmp_path, relative_paths, skills_root)
