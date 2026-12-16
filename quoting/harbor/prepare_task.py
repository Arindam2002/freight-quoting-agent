"""Make a runnable copy of Sidecar's task for Harbor 0.28. Four small fixes, nothing else.

1. task.toml writes the MCP bearer token literally in [[environment.mcp_servers]].headers.
   Harbor 0.28 refuses that ("must reference credentials as ${VAR}"), reads the folder as an
   empty dataset, and stops with "Either datasets or tasks must be provided". The copy uses
   `Bearer ${FORWARDER_MCP_TOKEN}`, with the value (checked against docker-compose.yaml, where
   the server reads it) in harbor.env for `--env-file`.
2. tests/test.sh reads the mailbox state from /artifacts/world.sqlite. Harbor 0.28 restores
   artifacts in the judge's container at their source path, /run-dir/world.sqlite.
3. tests/judge.py reads the reply as content[0]["text"]. The judge model (Opus 5.5) always
   thinks, so content[0] is a thinking block. The copy reads the first text block instead.
4. tests/test.sh leaves the judge's review (its per-item verdicts and reasons) in /tmp, which is
   thrown away. The copy also saves REVIEW.json and SCORE.json to /logs/verifier.

Server, data, events and the judge's logic are unchanged. The original folder is never modified.

    uv run python -m quoting.harbor.prepare_task external/nidaba-courier-pune-kuwait
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

VAR = "FORWARDER_MCP_TOKEN"


def prepare(task: Path) -> Path:
    task = task.resolve()
    copy = task.with_name(task.name + "-harbor")
    if copy.exists():
        shutil.rmtree(copy)
    shutil.copytree(task, copy)

    toml = copy / "task.toml"
    text = toml.read_text()
    pattern = re.compile(r'(Authorization\s*=\s*")Bearer ([^"$]+)(")')
    found = pattern.search(text)
    if not found:
        raise SystemExit("no literal 'Authorization = \"Bearer ...\"' header found in task.toml")
    token = found.group(2)
    toml.write_text(pattern.sub(lambda m: f"{m.group(1)}Bearer ${{{VAR}}}{m.group(3)}", text, count=1))

    compose = (copy / "environment" / "docker-compose.yaml").read_text()
    if token not in compose:
        raise SystemExit("the task.toml token does not match the server's token in docker-compose.yaml")
    (copy / "harbor.env").write_text(f"{VAR}={token}\n")

    test_sh = copy / "tests" / "test.sh"
    script = test_sh.read_text()
    if "cp /artifacts/world.sqlite " not in script:
        raise SystemExit("tests/test.sh no longer copies /artifacts/world.sqlite; check it by hand")
    script = script.replace("cp /artifacts/world.sqlite ", "cp /run-dir/world.sqlite ")
    test_sh.write_text(script.rstrip("\n") + "\ncp /tmp/REVIEW.json /tmp/SCORE.json /logs/verifier/\n")

    judge = copy / "tests" / "judge.py"
    old = '["content"][0]["text"]'
    code = judge.read_text()
    if code.count(old) != 1:
        raise SystemExit("tests/judge.py no longer reads content[0]['text']; check it by hand")
    judge.write_text(code.replace(
        old, '["content"]\ntext = next(b["text"] for b in text if b["type"] == "text")'))
    return copy


if __name__ == "__main__":
    out = prepare(Path(sys.argv[1] if len(sys.argv) > 1 else "external/nidaba-courier-pune-kuwait"))
    print(f"prepared {out}\n  task.toml header now uses ${{{VAR}}}; value in {out / 'harbor.env'}")
