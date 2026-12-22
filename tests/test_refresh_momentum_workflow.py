"""Security-boundary checks for the momentum refresh workflow."""
import ast
import re
from pathlib import Path


WORKFLOW = (Path(__file__).parents[1] / ".github" / "workflows"
            / "refresh_momentum.yml").read_text(encoding="utf-8")
PRIVILEGED_HELPER = (Path(__file__).parents[1] / "scripts"
                     / "momentum_artifact.py")
CONFIG = Path(__file__).parents[1] / "src" / "config.py"


def _job(name: str, next_name: str | None = None) -> str:
    start = WORKFLOW.index(f"  {name}:")
    end = WORKFLOW.index(f"  {next_name}:", start) if next_name else len(WORKFLOW)
    return WORKFLOW[start:end]


def test_package_installers_have_no_sensitive_authority():
    collect = _job("collect", "generate")
    validate = _job("validate", "propose")

    for job in (collect, validate):
        assert "python -m pip install" in job
        assert "permissions:\n      contents: read" in job
        assert "persist-credentials: false" in job
        assert "contents: write" not in job
        assert "pull-requests: write" not in job
        assert "GEMINI_API_KEY" not in job
        assert "GH_TOKEN" not in job


def test_secret_job_installs_no_package_index_code():
    generate = _job("generate", "validate")

    assert "environment: production" in generate
    assert "GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}" in generate
    assert "permissions:\n      contents: read" in generate
    assert "persist-credentials: false" in generate
    assert "pip install" not in generate
    assert "requirements" not in generate
    assert "python -m scripts.momentum_artifact generate" in generate


def test_privileged_helper_imports_only_repository_and_stdlib():
    stdlib_roots = {
        "__future__", "argparse", "ast", "collections", "enum", "http", "json",
        "os", "pathlib", "re", "ssl", "typing", "urllib",
    }
    for path in (PRIVILEGED_HELPER, CONFIG):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        imports = {
            alias.name.split(".", 1)[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.Import)
            for alias in node.names
        }
        imports.update(
            (node.module or "").split(".", 1)[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
        )
        allowed = stdlib_roots | ({"src"} if path == PRIVILEGED_HELPER else set())
        assert imports <= allowed
        if path == PRIVILEGED_HELPER:
            repository_imports = {
                node.module for node in ast.walk(tree)
                if isinstance(node, ast.ImportFrom)
                and (node.module or "").startswith("src")
            }
            assert repository_imports == {"src.config"}


def test_writer_installs_nothing_and_retains_no_credential():
    writer = _job("propose")

    assert "contents: write" in writer
    assert "pull-requests: write" in writer
    assert "persist-credentials: false" in writer
    assert "pip install" not in writer
    assert "requirements" not in writer
    assert "python -m scripts.momentum_artifact apply" in writer
    assert "git add src/config.py" in writer
    assert "git add ." not in writer


def test_writer_uses_ephemeral_leased_push_authentication():
    writer = _job("propose")

    assert 'GIT_CONFIG_KEY_0="http.https://github.com/.extraheader"' in writer
    assert 'GIT_CONFIG_VALUE_0="AUTHORIZATION: basic $BASIC_AUTH"' in writer
    assert "unset GIT_CONFIG_COUNT GIT_CONFIG_KEY_0 GIT_CONFIG_VALUE_0" in writer
    assert "x-access-token:${GH_TOKEN}@" not in writer
    assert "git push --force " not in writer
    assert 'REMOTE_TIP="$(git ls-remote --refs origin "$REMOTE_REF"' in writer
    assert 'LEASE="$REMOTE_REF:$REMOTE_TIP"' in writer
    assert 'git push --force-with-lease="$LEASE" origin "HEAD:$REMOTE_REF"' in writer


def test_same_day_branch_must_be_safe_to_replace():
    writer = _job("propose")

    assert "git fetch --no-tags origin" in writer
    assert "Remote branch changed while it was being inspected" in writer
    assert 'git show -s --format=%an "$REMOTE_TIP"' in writer
    assert 'git show -s --format=%P "$REMOTE_TIP" | wc -w' in writer
    assert 'git diff-tree --no-commit-id --name-only -r "$REMOTE_TIP"' in writer
    assert 'git merge-base --is-ancestor "$REMOTE_PARENT" HEAD' in writer


def test_artifacts_stay_outside_privileged_workspaces():
    generate = _job("generate", "validate")
    writer = _job("propose")

    assert "path: ${{ runner.temp }}/momentum-headlines" in generate
    assert "path: ${{ runner.temp }}/momentum-candidate" in writer
    assert "github.workspace" not in generate
    assert "github.workspace" not in writer
    assert re.search(r"actions/download-artifact@[0-9a-f]{40}(?=\s|$)", generate)
    assert re.search(r"actions/download-artifact@[0-9a-f]{40}(?=\s|$)", writer)


def test_writer_waits_for_read_only_validation():
    validate = _job("validate", "propose")
    writer = _job("propose")

    assert "ruff check src/ main.py scripts/ tests/" in validate
    assert "\n          mypy\n" in validate
    assert "pytest -q" in validate
    assert "needs: [generate, validate]" in writer
    assert "needs.validate.result == 'success'" in writer
