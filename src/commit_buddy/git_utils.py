"""Git subprocess wrappers and structured errors for commit-buddy."""

from pathlib import Path
import subprocess


class GitError(Exception):
    """Base exception for git-related failures."""


class GitMissingError(GitError):
    """Raised when the git executable cannot be found."""


class NotAGitRepoError(GitError):
    """Raised when the target directory is not inside a git repository."""


class NothingStagedError(GitError):
    """Raised when no changes are staged for commit."""


def _run_git(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise GitMissingError("`git` executable not found on PATH.") from exc


def ensure_git_repo(cwd: Path | None = None) -> None:
    res = _run_git(["rev-parse", "--is-inside-work-tree"], cwd=cwd)
    if res.returncode != 0 or res.stdout.strip() != "true":
        raise NotAGitRepoError("Not inside a git repository.")


def get_staged_changes(cwd: Path | None = None) -> tuple[str, list[tuple[str, str]]]:
    """Return `(diff_text, [(status, path), ...])` for staged changes."""
    ensure_git_repo(cwd)
    ns = _run_git(["diff", "--cached", "--name-status"], cwd=cwd)
    if ns.returncode != 0:
        raise GitError(ns.stderr.strip() or "Failed to inspect staged files.")

    files: list[tuple[str, str]] = []
    for line in ns.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        status = parts[0][0]  # M, A, D, R...
        path = parts[-1]
        files.append((status, path))

    if not files:
        raise NothingStagedError("No staged changes found. Run `git add` first.")

    diff_res = _run_git(["diff", "--cached", "--no-color"], cwd=cwd)
    if diff_res.returncode != 0:
        raise GitError(diff_res.stderr.strip() or "Failed to read staged diff.")

    return diff_res.stdout, files


def commit_staged(message: str, cwd: Path | None = None) -> str:
    """Run `git commit -m <message>` and return stdout."""
    res = _run_git(["commit", "-m", message], cwd=cwd)
    if res.returncode != 0:
        raise GitError(res.stderr.strip() or res.stdout.strip() or "git commit failed.")
    return res.stdout.strip()
