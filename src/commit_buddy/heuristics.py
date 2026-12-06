"""Heuristic conventional commit message generator from unified diffs."""

from pathlib import PurePosixPath
import re

_DOC_EXTS = {".md", ".rst", ".txt", ".adoc"}
_IGNORED_SCOPE_DIRS = {"src", "lib", "app", "tests", "test", "docs", "doc", "projects", "packages"}


def _extract_files_from_diff(diff_text: str) -> list[tuple[str, str]]:
    """Fallback file list extraction when `--diff-file` is used without git name-status."""
    files: list[tuple[str, str]] = []
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            parts = line.split()
            if len(parts) >= 4:
                path = parts[3].removeprefix("b/")
                files.append(("M", path))
    return files


def _infer_scope(paths: list[str]) -> str | None:
    if not paths:
        return None
    split_parts = [PurePosixPath(p.replace("\\", "/")).parts for p in paths]
    # Find deepest common directory, skipping generic top folders
    dirs = [parts[:-1] for parts in split_parts if len(parts) > 1]
    if dirs:
        common: list[str] = []
        for segment_group in zip(*dirs):
            if len(set(segment_group)) == 1:
                common.append(segment_group[0])
            else:
                break
        meaningful = [seg for seg in common if seg.lower() not in _IGNORED_SCOPE_DIRS]
        if meaningful:
            return re.sub(r"[^a-zA-Z0-9_-]", "-", meaningful[-1]).lower()
    if len(paths) == 1:
        stem = PurePosixPath(paths[0]).stem
        if stem and not stem.startswith("."):
            return re.sub(r"[^a-zA-Z0-9_-]", "-", stem).lower()
    return None


def _is_test_file(path: str) -> bool:
    low = path.lower()
    name = PurePosixPath(low).name
    return (
        "/tests/" in f"/{low}"
        or "/test/" in f"/{low}"
        or name.startswith("test_")
        or ".test." in name
        or ".spec." in name
    )


def _is_doc_file(path: str) -> bool:
    low = path.lower()
    name = PurePosixPath(low).name
    return PurePosixPath(low).suffix in _DOC_EXTS or name.startswith("readme") or "/docs/" in f"/{low}"


def _is_ci_or_config(path: str) -> bool:
    low = path.lower()
    name = PurePosixPath(low).name
    return (
        ".github/workflows/" in low
        or name in {"pyproject.toml", "package.json", "package-lock.json", ".gitignore", "tsconfig.json"}
    )


def _extract_subject_hint(diff_text: str, paths: list[str]) -> str:
    added_lines = [
        line[1:].strip()
        for line in diff_text.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    ]
    for line in added_lines:
        m = re.match(r"^(?:async\s+)?(?:def|class|function|export\s+(?:async\s+)?function)\s+([A-Za-z_][A-Za-z0-9_]*)", line)
        if m:
            ident = m.group(1).replace("_", " ")
            return ident[:40]
    if len(paths) == 1:
        return PurePosixPath(paths[0]).name
    if paths:
        return f"{len(paths)} files"
    return "staged changes"


def _truncate_commit(header: str) -> str:
    return header[:72].rstrip()


def suggest_commit_messages(
    diff_text: str,
    name_status: list[tuple[str, str]] | None = None,
) -> list[str]:
    """Return 3 distinct conventional commit suggestions based on diff heuristics."""
    files = name_status if name_status is not None else _extract_files_from_diff(diff_text)
    paths = [p for _, p in files]
    statuses = [s for s, _ in files]
    scope = _infer_scope(paths)
    sc = f"({scope})" if scope else ""

    added = sum(1 for l in diff_text.splitlines() if l.startswith("+") and not l.startswith("+++"))
    removed = sum(1 for l in diff_text.splitlines() if l.startswith("-") and not l.startswith("---"))
    diff_lower = diff_text.lower()
    hint = _extract_subject_hint(diff_text, paths)

    all_docs = bool(paths) and all(_is_doc_file(p) for p in paths)
    all_tests = bool(paths) and all(_is_test_file(p) for p in paths)
    all_ci = bool(paths) and all(_is_ci_or_config(p) for p in paths)
    has_fix_kw = any(kw in diff_lower for kw in ("fix", "bug", "error", "crash", "null", "issue"))
    mostly_new = bool(statuses) and all(s == "A" for s in statuses)

    candidates: list[str] = []

    if all_docs:
        candidates.append(f"docs{sc}: update documentation for {hint}")
        candidates.append(f"docs{sc}: clarify {hint}")
        candidates.append(f"chore{sc}: revise project docs")
    elif all_tests:
        candidates.append(f"test{sc}: add test coverage for {hint}")
        candidates.append(f"test{sc}: update {hint} assertions")
        candidates.append(f"chore{sc}: maintain test suite")
    elif all_ci:
        candidates.append(f"chore{sc}: update project configuration")
        candidates.append(f"ci{sc}: adjust workflow and build settings")
        candidates.append(f"build{sc}: update dependencies or config")
    elif has_fix_kw and not mostly_new:
        candidates.append(f"fix{sc}: resolve issue in {hint}")
        candidates.append(f"fix{sc}: handle edge case in {hint}")
        candidates.append(f"refactor{sc}: harden {hint}")
    elif mostly_new or added > removed * 2:
        candidates.append(f"feat{sc}: add {hint}")
        candidates.append(f"feat{sc}: implement support for {hint}")
        candidates.append(f"chore{sc}: introduce {hint}")
    elif removed > added:
        candidates.append(f"refactor{sc}: simplify {hint}")
        candidates.append(f"chore{sc}: remove unused code in {hint}")
        candidates.append(f"fix{sc}: clean up {hint}")
    else:
        candidates.append(f"feat{sc}: update {hint}")
        candidates.append(f"refactor{sc}: improve {hint}")
        candidates.append(f"fix{sc}: adjust behavior in {hint}")

    # Deduplicate while preserving order and cap at 72 chars
    unique: list[str] = []
    for msg in candidates:
        cleaned = _truncate_commit(msg)
        if cleaned not in unique:
            unique.append(cleaned)
    while len(unique) < 3:
        unique.append(_truncate_commit(f"chore{sc}: update {hint} ({len(unique) + 1})"))
    return unique[:3]
