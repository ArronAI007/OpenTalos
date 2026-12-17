"""Deterministic graders for pure-LLM benchmark answers.

Every grader here is offline and rule-based so the same reply always produces
the same verdict: option-letter extraction (``choice``), final-number
comparison (``numeric``), normalized string checks (``exact`` / ``contains``)
and the official test script for code benchmarks (``code``).

``code`` grading executes model-written Python in a subprocess inside the
task's throwaway workspace, with a hard timeout and a minimal environment. It
never runs inside the evaluation service process.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import unicodedata
from fractions import Fraction
from pathlib import Path

from .domain import EvalTask

_OPTION_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_CODE_TIMEOUT_SECONDS = 20.0

_FENCE = re.compile(r"```[a-zA-Z0-9_+-]*\n(.*?)```", re.DOTALL)
_EXPLICIT_CHOICE = re.compile(
    r"(?:答案|选项|正确选项|answer|choice|option)\s*"
    r"(?:是|为|is|would be|should be|:|\uff1a)?\s*"
    r"[\(\[\uff08\u3010]?\s*([A-Za-z])(?![A-Za-z])",
    re.IGNORECASE,
)
_LETTER_LINE = re.compile(r"^[\(\[\uff08\u3010]?\s*([A-Za-z])\s*[\)\]\uff09\u3011.。:：,，、]?$")
_LETTER_PREFIX = re.compile(r"^[\(\[\uff08\u3010]?\s*([A-Za-z])\s*[\)\]\uff09\u3011.:：、]")
_BOXED = re.compile(r"\\boxed\s*\{((?:[^{}]|\{[^{}]*\})*)\}")
_HASH_ANSWER = re.compile(r"####\s*([^\n]+)")
_EXPLICIT_NUMBER = re.compile(
    r"(?:答案|answer|result)\s*(?:是|为|is|:|\uff1a|=)?\s*([^\n]+)",
    re.IGNORECASE,
)
_NUMBER = re.compile(
    r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?|[-+]?\.\d+"
)
_SIMPLE_FRACTION = re.compile(r"^[-+]?\d+\s*/\s*[-+]?\d+$")


def normalize_text(value: str) -> str:
    text = unicodedata.normalize("NFKC", value)
    return re.sub(r"\s+", " ", text).strip()


def _strip_code_fence(value: str) -> str:
    stripped = value.strip()
    match = _FENCE.search(stripped)
    if match:
        return match.group(1)
    if stripped.startswith("```"):
        # Unterminated fence: drop the opening line.
        lines = stripped.splitlines()
        return "\n".join(lines[1:]) if len(lines) > 1 else ""
    return stripped


def option_letters(count: int | None) -> str:
    if count and 1 <= count <= len(_OPTION_LETTERS):
        return _OPTION_LETTERS[:count]
    return "ABCDEFGHIJ"


def extract_choice(reply: str, choices: int | None = None) -> str | None:
    """Pick the option letter a model answered with, or ``None``."""
    valid = set(option_letters(choices).upper())
    text = unicodedata.normalize("NFKC", reply).strip()
    if not text:
        return None
    fenced = _FENCE.search(text)
    if fenced:
        text = fenced.group(1).strip()

    compact = text.strip().strip("*`_\"'“”").strip()
    if len(compact) == 1 and compact.upper() in valid:
        return compact.upper()

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in reversed(lines):
        match = _LETTER_LINE.match(line.strip("*`_\"'“”"))
        if match and match.group(1).upper() in valid:
            return match.group(1).upper()

    for match in _EXPLICIT_CHOICE.finditer(text):
        letter = match.group(1).upper()
        if letter in valid:
            return letter

    if lines:
        match = _LETTER_PREFIX.match(lines[-1].strip("*`_\"'“”"))
        if match and match.group(1).upper() in valid:
            return match.group(1).upper()
        # Last resort: a standalone capital letter on the final line ("C 正确").
        tokens = [
            token
            for token in re.findall(r"(?<![A-Za-z])([A-Z])(?![A-Za-z])", lines[-1])
            if token in valid
        ]
        if len(set(tokens)) == 1:
            return tokens[0]
    return None


def _parse_number(value: str) -> float | None:
    text = unicodedata.normalize("NFKC", value).strip()
    text = text.replace(",", "").replace("$", "").replace("%", "").strip()
    if _SIMPLE_FRACTION.match(text):
        numerator, denominator = (part.strip() for part in text.split("/"))
        try:
            divisor = float(denominator)
            return float(numerator) / divisor if divisor else None
        except ValueError:
            return None
    matches = _NUMBER.findall(text)
    if not matches:
        return None
    try:
        return float(matches[-1].replace(",", ""))
    except ValueError:
        return None


def extract_number(reply: str) -> float | None:
    """Final numeric answer: ``#### 18`` > ``\\boxed{}`` > explicit > last number."""
    text = unicodedata.normalize("NFKC", reply)
    if not text.strip():
        return None
    for pattern in (_HASH_ANSWER, _BOXED):
        matches = pattern.findall(text)
        if matches:
            value = _parse_number(matches[-1])
            if value is not None:
                return value
    explicit = _EXPLICIT_NUMBER.findall(text)
    if explicit:
        value = _parse_number(explicit[-1])
        if value is not None:
            return value
    return _parse_number(text)


def _normalized(value: str, *, case_sensitive: bool) -> str:
    text = normalize_text(value).strip("\"'“”")
    text = text.rstrip(".")
    text = re.sub(r"\s+", " ", text).strip()
    return text if case_sensitive else text.casefold()


_INLINE_MATH = re.compile(r"\$([^$]+)\$|\\\((.+?)\\\)|\\\[(.+?)\\\]", re.DOTALL)
_LAST_NUMBER = re.compile(r"[-+]?\d+(?:\.\d+)?(?:\s*/\s*[-+]?\d+)?")


def _math_candidates(reply: str) -> list[str]:
    """Answer candidates: boxed / inline math / last line / trailing number."""
    text = unicodedata.normalize("NFKC", reply).strip()
    candidates: list[str] = []
    boxed = _BOXED.findall(text)
    if boxed:
        candidates.append(boxed[-1])
    for groups in _INLINE_MATH.findall(text):
        for group in groups:
            if group:
                candidates.append(group)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if lines:
        last_line = lines[-1]
        candidates.append(last_line)
        numbers = _LAST_NUMBER.findall(last_line)
        if numbers:
            candidates.append(numbers[-1])
        tokens = last_line.split()
        if tokens:
            candidates.append(tokens[-1].strip(".,;:。，；"))
    candidates.append(text)
    return [item for item in candidates if item]


def _normalize_math(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).strip().strip("$`")
    text = re.sub(r"\\[()\[\]]", "", text)
    text = re.sub(r"\\(left|right|displaystyle|textstyle)\b", "", text)
    text = re.sub(r"\\(dfrac|tfrac)\b", r"\\frac", text)
    text = re.sub(r"\\[,;!:]", "", text)
    text = re.sub(r"\\(quad|qquad)\b", " ", text)
    text = re.sub(r"\\cdot\b|\\times\b", "*", text)
    text = re.sub(r"\s+", "", text).lower()
    return text.rstrip(".")


def _math_scalar(normalized: str) -> Fraction | None:
    """Exact rational value of a simple numeric expression, if it has one."""
    match = re.fullmatch(r"[-+]?\d+(?:\.\d+)?", normalized)
    if match:
        return Fraction(normalized)
    match = re.fullmatch(r"[-+]?\d+/\d+", normalized)
    if match:
        return Fraction(normalized)
    match = re.fullmatch(
        r"([-+]?)\\frac\{([^{}]+)\}\{([^{}]+)\}", normalized
    )
    if match:
        numerator = match.group(2)
        denominator = match.group(3)
        if re.fullmatch(r"\d+", numerator) and re.fullmatch(r"\d+", denominator):
            value = Fraction(int(numerator), int(denominator))
            return -value if match.group(1) == "-" else value
    return None


def _math_equivalent(candidate: str, expected: str) -> bool:
    left = _normalize_math(candidate)
    right = _normalize_math(expected)
    if not left or not right:
        return False
    if left == right:
        return True
    left_value = _math_scalar(left)
    right_value = _math_scalar(right)
    if left_value is not None and right_value is not None:
        return left_value == right_value
    return False


def _grade_math(task: EvalTask, reply: str) -> bool:
    expected = task.expected_answer.answer or ""
    return any(
        _math_equivalent(candidate, expected)
        for candidate in _math_candidates(reply)
    )


def _grade_code(task: EvalTask, reply: str, workspace_root: Path | None) -> bool:
    expectation = task.expected_answer
    if workspace_root is None or not expectation.test or not expectation.entry_point:
        return False
    code = _strip_code_fence(reply).strip()
    if not code:
        return False
    # HumanEval grades ``prompt + completion``; the formatted task turn also
    # carries an instruction prefix, so the raw prompt is kept in metadata.
    prompt = str(task.metadata.get("code_prompt") or task.turns[0].content).rstrip()
    program = (
        f"{prompt}\n{code}\n"
        f"{expectation.test}\n"
        f"check({expectation.entry_point})\n"
    )
    script = Path(workspace_root) / "candidate.py"
    try:
        script.write_text(program, encoding="utf-8")
    except OSError:
        return False
    environment = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(workspace_root),
        "PYTHONIOENCODING": "utf-8",
    }
    if getattr(sys, "frozen", False):
        # Packaged desktop builds have no standalone python executable:
        # sys.executable is the OpenTalos bundle binary, which exposes an
        # internal script-runner mode for isolated candidate execution.
        command = [sys.executable, "--internal-python-script", str(script)]
    else:
        command = [sys.executable, "-I", str(script)]
    try:
        completed = subprocess.run(
            command,
            cwd=str(workspace_root),
            env=environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=_CODE_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0


def grade_answer(
    task: EvalTask,
    reply: str | None,
    *,
    completed: bool = True,
    workspace_root: Path | None = None,
) -> bool:
    """Grade a reply with the task's ``expected_answer`` rule."""
    expectation = task.expected_answer
    if expectation.mode is None:
        return False
    if not completed or reply is None:
        return False
    mode = expectation.mode
    if mode == "code":
        return _grade_code(task, reply, workspace_root)
    expected = (expectation.answer or "").strip()
    if mode == "choice":
        letter = extract_choice(reply, len(expectation.choices) or None)
        return letter is not None and letter == expected.upper()
    if mode == "math":
        return _grade_math(task, reply)
    if mode == "numeric":
        got = extract_number(reply)
        if got is None:
            return False
        try:
            target = float(expected)
        except ValueError:
            return False
        tolerance = expectation.tolerance if expectation.tolerance is not None else 1e-4
        allowed = max(tolerance, abs(target) * 1e-6)
        return abs(got - target) <= allowed
    case_sensitive = expectation.case_sensitive
    candidate = _normalized(reply, case_sensitive=case_sensitive)
    want = _normalized(expected, case_sensitive=case_sensitive)
    if mode == "exact":
        if candidate == want:
            return True
        # Industry "exact match": compare the extracted final answer too, so
        # "The answer is Paris." matches "Paris" but "know" still misses "no".
        for option in _math_candidates(reply):
            if _normalized(option, case_sensitive=case_sensitive) == want:
                return True
        return False
    if mode == "contains":
        return want in candidate
    return False


__all__ = [
    "extract_choice",
    "extract_number",
    "grade_answer",
    "normalize_text",
    "option_letters",
]
