"""Harbor adapter: run the agent inside the task's container, against the LogiBench MCP server.

Harbor imports this class on the host (in Harbor's own Python, so only Harbor and the standard
library may be imported here). It then calls:

    setup(env)  copy quoting/ into the `main` container and pip install the exact runtime
                versions from uv.lock (a newer mcp release changed its client API)
    run(...)    start quoting.scripts.run_real in the container, with the MCP server details
                Harbor read from task.toml ([[environment.mcp_servers]]) and the API key
    then        Harbor runs the LogiBench judge in a separate container (unless verification is off)

Everything run_real writes to /logs/agent appears on the host in the trial's agent/ folder.

    uv run python -m quoting.harbor.prepare_task      # once: Harbor-0.28 copy of the task
    PYTHONPATH=. harbor run -p external/nidaba-courier-pune-kuwait-harbor \\
        --env-file external/nidaba-courier-pune-kuwait-harbor/harbor.env \\
        -a quoting.harbor.agent:FreightAgent -m claude-opus-5-5 [--ak effort=medium]

Free wiring check (no model calls, no judge):
    ... --ak dry_run=true --ak terms=Kuwait --disable-verification
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities
from harbor.agents.options import AgentOptions
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.utils.env import resolve_embedded_env_vars

REPO = Path(__file__).resolve().parents[2]
REMOTE = "/opt/freight"


class FreightOptions(AgentOptions):
    effort: str | None = None   # None: run_real's default
    dry_run: bool = False
    terms: str = ""          # dry run only: comma-separated directory terms


class FreightAgent(BaseAgent):
    capabilities = AgentCapabilities(mcp_servers=True, mcp_http_headers=True)
    options_model = FreightOptions

    @staticmethod
    def name() -> str:
        return "freight-agent"

    def version(self) -> str:
        return "0.1.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        requirements = subprocess.run(
            ["uv", "export", "--no-dev", "--no-hashes", "--no-emit-project", "--no-header"],
            cwd=REPO, check=True, capture_output=True, text=True).stdout
        with tempfile.TemporaryDirectory() as tmp:
            staged = Path(tmp)
            shutil.copytree(REPO / "quoting", staged / "quoting",
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            (staged / "requirements.txt").write_text(requirements)
            await environment.upload_dir(staged, REMOTE)
        result = await environment.exec(
            f"pip install --no-cache-dir --quiet -r {REMOTE}/requirements.txt", timeout_sec=900)
        if result.return_code != 0:
            raise RuntimeError(f"pip install failed:\n{(result.stdout or '')[-2000:]}{result.stderr or ''}")

    async def run(self, instruction: str, environment: BaseEnvironment,
                  context: AgentContext) -> None:
        opts: FreightOptions = self.options or FreightOptions()
        server = next((s for s in self.mcp_servers if s.name == "forwarder_bench"), None)
        if server is None or not server.url:
            raise RuntimeError(f"no forwarder_bench MCP server in task config: {self.mcp_servers}")

        # task.toml headers say "Bearer ${FORWARDER_MCP_TOKEN}"; fill them in the way Harbor does.
        headers = {k: resolve_embedded_env_vars(v, self._get_env) for k, v in server.headers.items()}
        key = self._get_env("ANTHROPIC_API_KEY")
        if not key and not opts.dry_run:
            raise RuntimeError("export ANTHROPIC_API_KEY (or pass --ae ANTHROPIC_API_KEY=...)")

        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
            f.write(instruction)
        await environment.upload_file(f.name, f"{REMOTE}/instruction.md")
        os.unlink(f.name)

        out = str(self.environment_logs_dir)   # /logs/agent: copied to the host after this phase
        args = ["python", "-u", "-m", "quoting.scripts.run_real", "--out", out,
                "--instruction-file", f"{REMOTE}/instruction.md"]
        if self.model_name:
            args += ["--model", self.model_name.split("/")[-1]]
        if opts.effort:
            args += ["--effort", opts.effort]
        if opts.dry_run:
            args += ["--dry-run", "--terms", *[t for t in opts.terms.split(",") if t]]
        command = f"cd {REMOTE} && {shlex.join(args)} > {out}/run.log 2>&1"
        env = {"MCP_URL": server.url, "MCP_HEADERS": json.dumps(headers),
               "PYTHONPATH": REMOTE}
        if key:
            env["ANTHROPIC_API_KEY"] = key
        # The host copy of /logs/agent only appears after this phase, so read files in the container.
        result = await environment.exec(command, env=env, timeout_sec=3500)
        if result.return_code != 0:
            tail = await environment.exec(f"tail -c 3000 {out}/run.log")
            raise RuntimeError(f"the agent failed (exit {result.return_code}):\n{tail.stdout}")
        usage = await environment.exec(f"cat {out}/usage.json")
        if usage.return_code == 0:
            u = json.loads(usage.stdout)
            context.cost_usd = u["cost"]
            context.n_input_tokens = u["input"] + u["cache_read"] + u["cache_write"]
            context.n_cache_tokens = u["cache_read"]
            context.n_output_tokens = u["output"]
