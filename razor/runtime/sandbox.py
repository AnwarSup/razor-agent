"""Isolated execution sandbox for Razor Agent."""

from __future__ import annotations

import os
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class SandboxResult:
    command: list[str]
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False
    cwd: str = ""
    max_memory_mb: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class SubprocessRunner:
    """Run scripts/tools inside a temporary restricted working directory."""

    def __init__(self, timeout_s: int = 30, max_memory_mb: int | None = 256):
        self.timeout_s = timeout_s
        self.max_memory_mb = max_memory_mb

    def _apply_memory_limit(self) -> None:
        if self.max_memory_mb is None:
            return
        try:
            import resource  # Unix-only
            limit = self.max_memory_mb * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        except Exception:
            # Non-Unix or restricted env: graceful fallback, no hard fail
            return

    def run(
        self,
        command: list[str],
        *,
        env: dict[str, str] | None = None,
        stdin_text: str | None = None,
        cwd: str | Path | None = None,
        timeout_s: int | None = None,
    ) -> SandboxResult:
        timeout = timeout_s or self.timeout_s
        with tempfile.TemporaryDirectory(prefix="razor-sandbox-") as tmpdir:
            workdir = Path(tmpdir)
            proc_env = os.environ.copy()
            if env:
                proc_env.update(env)
            proc_env["TMPDIR"] = tmpdir
            proc_env["TEMP"] = tmpdir
            proc_env["TMP"] = tmpdir

            try:
                self._validate_command(command)
                completed = subprocess.run(
                    command,
                    input=stdin_text,
                    text=True,
                    capture_output=True,
                    cwd=str(cwd or workdir),
                    env=proc_env,
                    timeout=timeout,
                    preexec_fn=self._apply_memory_limit if os.name == "posix" else None,
                    check=False,
                )
                return SandboxResult(
                    command=command,
                    returncode=completed.returncode,
                    stdout=completed.stdout,
                    stderr=completed.stderr,
                    timed_out=False,
                    cwd=str(cwd or workdir),
                    max_memory_mb=self.max_memory_mb,
                    metadata={"restricted_cwd": str(workdir)},
                )
            except subprocess.TimeoutExpired as e:
                return SandboxResult(
                    command=command,
                    returncode=124,
                    stdout=e.stdout or "",
                    stderr=(e.stderr or "") + "\n[timeout]",
                    timed_out=True,
                    cwd=str(cwd or workdir),
                    max_memory_mb=self.max_memory_mb,
                    metadata={"restricted_cwd": str(workdir)},
                )


    def _validate_command(self, command: list[str]) -> None:
        """Strict mode: only allow whitelisted binaries or fail."""
        import os as _os
        strict = _os.environ.get("RAZOR_SANDBOX_STRICT", "0") == "1"
        if not strict:
            return
        if not command:
            raise ValueError("Empty command not allowed")
        allowed = {"python3","python","bash","sh","ls","cat","echo","pwd","mkdir","rm","touch","chmod","git","curl","wget","jq","sed","awk","grep","find","tar","zip","unzip","base64","openssl","node","npm","npx","cargo","go"}
        exe = command[0]
        basename = _os.path.basename(exe)
        if exe.startswith("/") and basename not in allowed:
            raise ValueError(f"Command not whitelisted (abs path): {basename}")
        if basename not in allowed:
            raise ValueError(f"Command not whitelisted: {basename}")

class DockerRunner:
    """Future backend: isolated Docker-based execution."""

    def run(self, *args: Any, **kwargs: Any) -> SandboxResult:
        raise NotImplementedError("DockerRunner not implemented yet")
