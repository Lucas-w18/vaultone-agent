"""VaultOne as a Harbor agent, for Terminal-Bench and any other Harbor dataset.

    OPENAI_BASE_URL=http://host.docker.internal:8080/v1 OPENAI_API_KEY=none \\
    PYTHONPATH=examples/harbor harbor run -d terminal-bench/terminal-bench-2-1 \\
        -a vaultone_agent:VaultOne -m openai/your-model --ak context_length=65536 -k 1 -n 1

The model is anything that speaks Chat Completions. OPENAI_BASE_URL must be reachable from inside the task's container,
so `localhost` there is the container itself. `--ak wheel=dist/vaultone-X-py3-none-any.whl` tests a build of your own
instead of the released package.

The task's container is the boundary: the rules written here allow every tool. The limits built into the gate stay on:
credential stores (.ssh and the like), instruction files such as AGENTS.md, file tools outside the working folder."""
from __future__ import annotations

import json
import shlex
from pathlib import Path
from typing import Any

from harbor.agents.capabilities import AgentCapabilities
from harbor.agents.installed.base import BaseInstalledAgent, with_prompt_template
from harbor.agents.options import InstalledAgentOptions
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from pydantic import Field

ROOT = "/tmp/vaultone-agent"         # the program, its settings and the task; nothing of it lands in the task's folder
LOGS = "/logs/agent"                 # Harbor collects this folder
RULES = "# The task's container is the boundary\n\n## Do\n- *: *\n\n## Ask\n\n## Never\n"


class VaultOneOptions(InstalledAgentOptions):
    reasoning_effort: str | None = Field(default=None, description="low, medium, high, xhigh or max; left out: the server's default")
    context_length: int = Field(default=131072, description="the model's context window in tokens")
    max_tokens: int = Field(default=16384, description="longest reply in tokens")
    vision: bool = Field(default=False, description="the model takes pictures")
    wheel: str | None = Field(default=None, description="a local wheel to install instead of the released package")


class VaultOne(BaseInstalledAgent):
    capabilities = AgentCapabilities(**{k: True for k in ("atif", "base_url", "reasoning_effort") if k in AgentCapabilities.model_fields})
    options_model = VaultOneOptions
    options: VaultOneOptions

    @staticmethod
    def name() -> str:
        return "vaultone"

    def get_version_command(self) -> str | None:
        return f"{ROOT}/venv/bin/vaultone --version"

    def parse_version(self, stdout: str) -> str:
        return stdout.strip().split()[-1]

    async def install(self, environment: BaseEnvironment) -> None:
        await self.ensure_system_dependencies(environment, ("curl", "bash", "coreutils", "git"))
        wanted = "vaultone" + (f"=={self._version}" if self._version else "")
        await self.exec_as_agent(environment, command=f"mkdir -p {ROOT}/home")
        if self.options.wheel:
            wheel = Path(self.options.wheel).resolve()
            wanted = f"{ROOT}/{wheel.name}"
            await environment.upload_file(wheel, wanted)
        await self.exec_as_agent(environment, command=(
            "set -euo pipefail; command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh; "
            'export PATH="$HOME/.local/bin:$PATH"; '
            f"uv venv -q --clear --python 3.12 {ROOT}/venv && VIRTUAL_ENV={ROOT}/venv uv pip install -q {shlex.quote(wanted)} && "
            f"{self.get_version_command()}"))

    def settings(self, base_url: str) -> dict[str, Any]:
        """models.yaml: one model, and the name of the variable its key is in (never the key itself)."""
        o, model = self.options, self.model_name.split("/", 1)[-1]
        entry = {"provider": "openai", "model": model, "base_url": base_url, "api_key_env": "OPENAI_API_KEY",
                 "context_length": o.context_length, "max_tokens": o.max_tokens, "native_tools": True, "vision": o.vision,
                 "thinking": "separate_field", "thinking_in_history": True, "timeout": 3600}
        return {"default": "task", "models": {"task": {**entry, **({"think": o.reasoning_effort} if o.reasoning_effort else {})}}}

    @with_prompt_template
    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        base_url = self._get_env("OPENAI_BASE_URL")
        if not self.model_name or not base_url:
            raise ValueError("vaultone needs a model (-m openai/name) and OPENAI_BASE_URL, the address of a Chat Completions server")
        for name, text in (("home/models.yaml", json.dumps(self.settings(base_url))), ("home/DELEGATION.md", RULES),   # JSON is YAML too
                           ("task.md", instruction)):
            await self._upload_config_text(environment, content=text, remote_path=f"{ROOT}/{name}", filename=Path(name).name)
        await self.exec_as_agent(environment, env={"OPENAI_API_KEY": self._get_env("OPENAI_API_KEY") or "none"}, command=(
            f'{ROOT}/venv/bin/vaultone --home {ROOT}/home --workspace "$PWD" run --yes --lean --step-cap 100000 '
            f"--trajectory {LOGS}/trajectory.json - < {ROOT}/task.md > {LOGS}/vaultone.txt 2> {LOGS}/vaultone-stderr.txt"))

    def populate_context_post_run(self, context: AgentContext) -> None:
        path = self.logs_dir / "trajectory.json"
        if path.is_file():                           # written after every step, so a run stopped at its time limit has one too
            spent = json.loads(path.read_text(encoding="utf-8"))["final_metrics"]
            context.n_input_tokens, context.n_output_tokens = spent["total_prompt_tokens"], spent["total_completion_tokens"]
