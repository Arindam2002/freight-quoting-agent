"""Make a Harbor-0.28-compatible copy of Sidecar's task, changing one thing only.

Their task.toml writes the MCP bearer token literally in [[environment.mcp_servers]].headers.
Harbor 0.28 refuses that ("must reference credentials as ${VAR}"), reads the folder as an
empty dataset instead, and stops with "Either datasets or tasks must be provided".

This copies the task to <task>-harbor and rewrites only that header to
`Bearer ${FORWARDER_MCP_TOKEN}`. It writes harbor.env next to it with the same token value
(taken from their docker-compose.yaml, where the server reads it), for `--env-file`.
Server, data, events and judge are unchanged. The original folder is never modified.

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
    return copy


if __name__ == "__main__":
    out = prepare(Path(sys.argv[1] if len(sys.argv) > 1 else "external/nidaba-courier-pune-kuwait"))
    print(f"prepared {out}\n  task.toml header now uses ${{{VAR}}}; value in {out / 'harbor.env'}")
