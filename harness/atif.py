"""A run as an ATIF trajectory (Harbor's Agent Trajectory Interchange Format), the log that Terminal-Bench, Harbor and
Hugging Face's harness leaderboard read: `vaultone run --trajectory run.json`.

The file is written anew after every step, so a run that is killed at its time limit still leaves a complete record."""
from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from importlib import metadata


def version() -> str:
    try:
        return metadata.version("vaultone")
    except metadata.PackageNotFoundError:
        return "0"


class Recorder:
    def __init__(self, path: str, session: str, model: str, system: str, task: str, effort=None):
        self.path, self.effort = os.path.abspath(path), effort if isinstance(effort, str) else None
        self.doc = {"schema_version": "ATIF-v1.7", "session_id": session, "steps": [],
                    "agent": {"name": "vaultone", "version": version(), "model_name": model}}
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self._step("system", system)
        self._step("user", task)
        self.save()

    def _step(self, source: str, message: str) -> dict:
        s = {"step_id": len(self.doc["steps"]) + 1, "timestamp": datetime.now(UTC).isoformat(), "source": source, "message": message}
        self.doc["steps"].append(s)
        return s

    def event(self, kind: str, data: dict) -> None:
        """Takes the agent loop's events."""
        if kind == "assistant":
            s, usage = self._step("agent", data.get("text") or ""), data.get("usage") or {}
            if data.get("thinking"):
                s["reasoning_content"] = data["thinking"]
            if self.effort:
                s["reasoning_effort"] = self.effort
            if calls := data.get("calls"):
                s["tool_calls"] = [{"tool_call_id": c["id"], "function_name": c["name"], "arguments": c["arguments"]
                                    if isinstance(c["arguments"], dict) else {"unreadable": str(c["arguments"])}} for c in calls]
            counts = {"prompt_tokens": usage.get("input_tokens"), "completion_tokens": usage.get("output_tokens"),
                      "cached_tokens": usage.get("cached_tokens")}
            if counts := {k: v for k, v in counts.items() if v is not None}:
                s["metrics"] = counts
            s["llm_call_count"] = 1
        elif kind == "tool" and self.doc["steps"][-1]["source"] == "agent":
            self.doc["steps"][-1].setdefault("observation", {"results": []})["results"].append(
                {"source_call_id": data["call"]["id"], "content": data.get("content") or ""})
        elif kind == "error":
            self.doc["notes"] = "the run ended on: " + str(data.get("error"))[:500]
        else:
            return
        self.save()

    def save(self) -> None:
        spent = [s.get("metrics") or {} for s in self.doc["steps"]]
        self.doc["final_metrics"] = {"total_steps": len(spent),
                                     "total_prompt_tokens": sum(m.get("prompt_tokens", 0) for m in spent),
                                     "total_completion_tokens": sum(m.get("completion_tokens", 0) for m in spent)}
        with open(self.path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(self.doc, f, ensure_ascii=False)
        os.replace(self.path + ".tmp", self.path)
