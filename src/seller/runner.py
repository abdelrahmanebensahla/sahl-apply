"""Runs the applier's headless command (aihawk-batch) for one person's folder, and reads its JSON answer."""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from seller.config import Settings

TIMEOUTS = {"setup": 600, "search": 3600, "apply": 6 * 3600, "blocked": 120, "answer": 120}


class BatchError(Exception):
    """The applier failed: its last lines of output say why."""


class Runner(Protocol):
    def __call__(self, home: Path, *args: str) -> dict[str, Any]: ...


@dataclass(frozen=True)
class Batch:
    settings: Settings

    def __call__(self, home: Path, *args: str) -> dict[str, Any]:
        env = {**os.environ, **self.settings.model_env}
        if self.settings.aihawk_library:
            env["AIHAWK_LIBRARY"] = self.settings.aihawk_library
        env.pop("AIHAWK_HOME", None)  # --home says which folder: never the operator's own
        command = [self.settings.aihawk_batch, "--home", str(home), *args]
        try:
            done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                                  timeout=TIMEOUTS.get(args[0], 3600), check=False)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise BatchError(f"{args[0]}: {error}") from error
        lines = [line for line in done.stdout.splitlines() if line.strip()]
        if done.returncode != 0 or not lines:
            tail = "\n".join((done.stderr or done.stdout).strip().splitlines()[-5:])
            raise BatchError(f"{args[0]} failed ({done.returncode}): {tail}")
        try:
            return json.loads(lines[-1])
        except json.JSONDecodeError as error:
            raise BatchError(f"{args[0]}: unreadable answer {lines[-1][:200]!r}") from error
