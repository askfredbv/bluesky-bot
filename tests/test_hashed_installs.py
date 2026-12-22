"""Production installs verify every package file against a committed hash."""
import re
from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_workflows_install_lockfiles_with_require_hashes():
    lines = [
        line.strip()
        for wf in (ROOT / ".github" / "workflows").glob("*.yml")
        for line in wf.read_text(encoding="utf-8").replace("\\\n", " ").splitlines()
        if re.search(r"pip install .*-r\s+requirements", line)
    ]
    assert lines
    assert all("--require-hashes" in line for line in lines), lines


def test_every_pin_has_a_hash():
    for name in ("requirements.txt", "requirements-dev.txt"):
        text = (ROOT / name).read_text(encoding="utf-8").replace("\r\n", "\n")
        blocks = re.split(r"\n(?=\S)", text.strip())
        pins = [block for block in blocks if "==" in block.splitlines()[0]]
        assert pins
        assert all("--hash=sha256:" in block for block in pins), name
