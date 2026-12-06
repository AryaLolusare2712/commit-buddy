"""Tests for commit-buddy using temporary git repositories and mocked LLM calls."""

import io
import json
from pathlib import Path
import subprocess

from commit_buddy.cli import main
from commit_buddy.heuristics import suggest_commit_messages
from commit_buddy.llm import suggest_with_llm


def _init_temp_repo(path: Path) -> None:
    subprocess.run(["git", "init"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True)


def test_heuristics_docs_tests_fix_and_feat():
    docs = suggest_commit_messages("diff --git a/README.md b/README.md\n+hello\n", [("M", "README.md")])
    assert docs[0].startswith("docs")

    tests = suggest_commit_messages(
        "diff --git a/tests/test_app.py b/tests/test_app.py\n+def test_ok(): pass\n",
        [("A", "tests/test_app.py")],
    )
    assert tests[0].startswith("test")

    fix = suggest_commit_messages(
        "diff --git a/src/billing/tax.py b/src/billing/tax.py\n-    x = 1\n+    # fix bug\n+    x = 2\n",
        [("M", "src/billing/tax.py")],
    )
    assert fix[0].startswith("fix(billing):")

    feat = suggest_commit_messages(
        "diff --git a/src/billing/export.py b/src/billing/export.py\n+def export_csv():\n+    pass\n",
        [("A", "src/billing/export.py")],
    )
    assert feat[0].startswith("feat(billing):")
    assert len(feat) == 3
    assert all(len(m) <= 72 for m in feat)


def test_non_git_dir_and_nothing_staged(tmp_path: Path, capsys):
    # Not a git repo
    assert main(["--cwd", str(tmp_path), "--dry-run"]) == 1
    assert "Not inside a git repository" in capsys.readouterr().err

    # Empty git repo with nothing staged
    _init_temp_repo(tmp_path)
    assert main(["--cwd", str(tmp_path), "--dry-run"]) == 1
    assert "No staged changes" in capsys.readouterr().err


def test_dry_run_and_yes_commit_in_temp_repo(tmp_path: Path):
    _init_temp_repo(tmp_path)
    target = tmp_path / "app.py"
    target.write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
    subprocess.run(["git", "add", "app.py"], cwd=tmp_path, check=True)

    # Dry run does not create a commit
    printed: list[str] = []
    assert main(["--cwd", str(tmp_path), "--dry-run"], print_fn=printed.append) == 0
    assert len(printed) == 3
    log_before = subprocess.run(["git", "log"], cwd=tmp_path, capture_output=True, text=True)
    assert log_before.returncode != 0  # no commits yet

    # --yes commits using first suggestion
    assert main(["--cwd", str(tmp_path), "--yes"], print_fn=lambda _: None) == 0
    log_after = subprocess.run(["git", "log", "-1", "--pretty=%s"], cwd=tmp_path, check=True, capture_output=True, text=True)
    assert log_after.stdout.strip().startswith("feat")


def test_interactive_pick_edit_and_quit(tmp_path: Path):
    _init_temp_repo(tmp_path)
    f = tmp_path / "notes.md"
    f.write_text("# Title\n", encoding="utf-8")
    subprocess.run(["git", "add", "notes.md"], cwd=tmp_path, check=True)

    # Quit leaves commit uncommitted
    assert main(["--cwd", str(tmp_path)], input_fn=lambda _: "q", print_fn=lambda _: None) == 0
    assert subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True).returncode != 0

    # Edit lets user provide custom message
    answers = iter(["e", "docs: add initial notes"])
    assert main(["--cwd", str(tmp_path)], input_fn=lambda _: next(answers), print_fn=lambda _: None) == 0
    msg = subprocess.run(["git", "log", "-1", "--pretty=%s"], cwd=tmp_path, check=True, capture_output=True, text=True)
    assert msg.stdout.strip() == "docs: add initial notes"


def test_llm_mode_mocked_and_fallback(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key-never-logged")

    class FakeResponse(io.BytesIO):
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=15):
        assert req.headers.get("X-goog-api-key") == "dummy-key-never-logged"
        body = {
            "candidates": [{
                "content": {
                    "parts": [{"text": '["fix(auth): reject null bytes", "fix(auth): validate token", "refactor(auth): clean verify_token"]'}]
                }
            }]
        }
        return FakeResponse(json.dumps(body).encode("utf-8"))

    res = suggest_with_llm("diff --git a/a.py b/a.py\n+x=1\n", cwd=tmp_path, opener=fake_urlopen)
    assert res[0] == "fix(auth): reject null bytes"

    # Error in LLM mode falls back gracefully to heuristics without leaking key
    def failing_llm(diff, cwd):
        raise RuntimeError("LLM request failed: URLError")

    sample = Path(__file__).resolve().parent.parent / "examples" / "sample.diff"
    printed: list[str] = []
    code = main(["--diff-file", str(sample), "--llm"], print_fn=printed.append, llm_fn=failing_llm)
    assert code == 0
    err = capsys.readouterr().err
    assert "Falling back to local heuristics" in err
    assert "dummy-key-never-logged" not in err
    assert len(printed) == 3
