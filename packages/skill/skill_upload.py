import io
import re
import shutil
import zipfile
from pathlib import Path

from .frontmatter import parse_frontmatter

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
MAX_SINGLE_FILE_BYTES = 10 * 1024 * 1024
MAX_ZIP_ENTRIES = 1000
MAX_COMPRESSION_RATIO = 200
_SAFE_NAME_PATTERN = re.compile(r"^[\w.\-]+$")


class SkillUploadError(RuntimeError):
    """上传包格式不对、缺 SKILL.md、缺合法 name 字段等，message 直接透传给调用方。"""


def _is_safe_member(member: str) -> bool:
    """zip-slip 防护：拒绝绝对路径和含 .. 的条目名（解压前检查，此时目标文件还不存在，
    不能用 execution.py 的 resolve_script_path——那个要求路径已经真实存在才能 strict resolve）。"""
    if member.startswith("/") or member.startswith("\\"):
        return False
    return ".." not in Path(member).parts


def extract_uploaded_skill(file_bytes: bytes, skills_root: Path) -> str:
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise SkillUploadError(f"上传文件超过 {MAX_UPLOAD_BYTES} 字节上限。")

    try:
        zip_file = zipfile.ZipFile(io.BytesIO(file_bytes))
    except zipfile.BadZipFile as error:
        raise SkillUploadError("不是合法的 zip 压缩包。") from error

    entries = zip_file.infolist()
    _validate_zip_entries(entries)

    names = zip_file.namelist()
    if "SKILL.md" not in names:
        raise SkillUploadError("压缩包根目录下没有 SKILL.md。")

    skill_md_content = zip_file.read("SKILL.md").decode("utf-8")
    frontmatter, _ = parse_frontmatter(skill_md_content)
    name = frontmatter.get("name")
    if not isinstance(name, str) or not name.strip():
        raise SkillUploadError("SKILL.md 缺少 YAML frontmatter 里的 name 字段。")
    name = name.strip()
    if not _SAFE_NAME_PATTERN.match(name):
        raise SkillUploadError(f'技能名字 "{name}" 不合法，只能包含字母、数字、点、下划线、连字符。')

    destination = skills_root / name
    if destination.exists():
        raise SkillUploadError(f'本地已存在同名技能 "{name}"。')

    for member in names:
        if not _is_safe_member(member):
            raise SkillUploadError(f'压缩包内的路径 "{member}" 不合法。')

    destination.mkdir(parents=True)
    try:
        zip_file.extractall(destination)
    except Exception:
        # 解压中途失败时不要留下半个技能目录，否则同名技能会一直被认为"已存在"。
        shutil.rmtree(destination, ignore_errors=True)
        raise
    return name


def _validate_zip_entries(entries: list[zipfile.ZipInfo]) -> None:
    """在解压前检查 zip bomb / 超量文件 / 路径条目。"""
    if len(entries) > MAX_ZIP_ENTRIES:
        raise SkillUploadError(
            f"压缩包内文件数量超过上限（{len(entries)} > {MAX_ZIP_ENTRIES}）。"
        )
    total_uncompressed = 0
    for entry in entries:
        if not _is_safe_member(entry.filename):
            raise SkillUploadError(f'压缩包内的路径 "{entry.filename}" 不合法。')
        # 目录条目的 file_size 为 0；仍检查文件名，防止 ../ 目录条目。
        size = int(entry.file_size)
        if size < 0:
            raise SkillUploadError(f'压缩包条目 "{entry.filename}" 的大小不合法。')
        if size > MAX_SINGLE_FILE_BYTES:
            raise SkillUploadError(
                f'压缩包条目 "{entry.filename}" 超过单文件大小上限（{MAX_SINGLE_FILE_BYTES} 字节）。'
            )
        total_uncompressed += size
        if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
            raise SkillUploadError(
                f"压缩包解压后总大小超过上限（{MAX_UNCOMPRESSED_BYTES} 字节）。"
            )
        compressed = int(entry.compress_size)
        if compressed > 0 and size / compressed > MAX_COMPRESSION_RATIO:
            raise SkillUploadError(
                f'压缩包条目 "{entry.filename}" 的压缩比异常（超过 {MAX_COMPRESSION_RATIO}:1），已拒绝。'
            )
