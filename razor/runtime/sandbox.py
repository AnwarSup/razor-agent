"""Isolated execution sandbox for Razor Agent.

Backends:
- SubprocessRunner: default, tempdir + resource limits
- DockerRunner: optional Docker container isolation
- GVisorRunner: optional gVisor (runsc) container isolation
"""

from __future__ import annotations

import os
import shutil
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
                stdout_str = str(e.stdout or "")
                stderr_str = str(e.stderr or "") + "\n[timeout]"
                return SandboxResult(
                    command=command,
                    returncode=124,
                    stdout=stdout_str,
                    stderr=stderr_str,
                    timed_out=True,
                    cwd=str(cwd or workdir),
                    max_memory_mb=self.max_memory_mb,
                    metadata={"restricted_cwd": str(workdir)},
                )


class _ContainerRunner:
    """Base for Docker/gVisor container-based execution.

    Runs commands inside a container with:
    - Network isolation (optional)
    - Memory limits
    - Timeout enforcement
    - Read-only root filesystem with writable temp workdir
    """

    RUNTIME: str = "docker"  # Override in subclasses

    def __init__(
        self,
        image: str = "python:3.12-slim",
        timeout_s: int = 60,
        max_memory_mb: int = 512,
        network_disabled: bool = True,
        read_only: bool = True,
    ):
        self.image = image
        self.timeout_s = timeout_s
        self.max_memory_mb = max_memory_mb
        self.network_disabled = network_disabled
        self.read_only = read_only

    def _check_runtime(self) -> str:
        """Return path to container runtime binary, or raise."""
        runtime = shutil.which(self.RUNTIME)
        if not runtime:
            raise RuntimeError(f"{self.RUNTIME} not found in PATH. Install {self.RUNTIME} first.")
        return runtime

    def run(
        self,
        command: list[str],
        *,
        env: dict[str, str] | None = None,
        stdin_text: str | None = None,
        cwd: str | Path | None = None,
        timeout_s: int | None = None,
    ) -> SandboxResult:
        runtime = self._check_runtime()
        timeout = timeout_s or self.timeout_s

        with tempfile.TemporaryDirectory(prefix="razor-container-") as tmpdir:
            workdir = Path(tmpdir)

            # Write any stdin to a file so the container can read it
            if stdin_text:
                (workdir / ".stdin_input").write_text(stdin_text)

            docker_cmd = [
                runtime, "run", "--rm",
                "--memory", f"{self.max_memory_mb}m",
                "--memory-swap", f"{self.max_memory_mb}m",
                "-v", f"{workdir}:/workspace:rw",
                "-w", "/workspace",
            ]

            if self.network_disabled:
                docker_cmd.append("--network=none")

            if self.read_only:
                docker_cmd.extend(["--read-only", "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m"])

            # Environment variables
            if env:
                for k, v in env.items():
                    docker_cmd.extend(["-e", f"{k}={v}"])

            docker_cmd.append(self.image)
            docker_cmd.extend(command)

            try:
                completed = subprocess.run(
                    docker_cmd,
                    text=True,
                    capture_output=True,
                    timeout=timeout,
                    check=False,
                )
                return SandboxResult(
                    command=command,
                    returncode=completed.returncode,
                    stdout=completed.stdout,
                    stderr=completed.stderr,
                    timed_out=False,
                    cwd=str(workdir),
                    max_memory_mb=self.max_memory_mb,
                    metadata={
                        "runtime": self.RUNTIME,
                        "image": self.image,
                        "network_disabled": self.network_disabled,
                    },
                )
            except subprocess.TimeoutExpired as e:
                stdout_str = str(e.stdout or "")
                stderr_str = str(e.stderr or "") + "\n[timeout]"
                return SandboxResult(
                    command=command,
                    returncode=124,
                    stdout=stdout_str,
                    stderr=stderr_str,
                    timed_out=True,
                    cwd=str(workdir),
                    max_memory_mb=self.max_memory_mb,
                    metadata={"runtime": self.RUNTIME, "image": self.image},
                )


class DockerRunner(_ContainerRunner):
    """Docker-based isolated execution.

    Uses `docker run --rm` with memory limits, network isolation,
    and read-only filesystem by default.

    Args:
        image: Docker image to use (default: python:3.12-slim)
        timeout_s: Command timeout in seconds
        max_memory_mb: Memory limit in MB
        network_disabled: Disable networking inside container
        read_only: Use read-only root filesystem
    """
    RUNTIME = "docker"


class GVisorRunner(_ContainerRunner):
    """gVisor (runsc) based execution for stronger kernel isolation.

    Uses `docker run --runtime=runsc` for sandboxed execution via gVisor.
    Requires gVisor to be installed as a Docker runtime.

    Args:
        image: Docker image to use
        timeout_s: Command timeout in seconds
        max_memory_mb: Memory limit in MB
    """
    RUNTIME = "docker"

    def _make_docker_cmd(self, workdir: Path, env: dict[str, str] | None) -> list[str]:
        """Override to add --runtime=runsc."""
        cmd = [
            self.RUNTIME, "run", "--rm",
            "--runtime=runsc",
            "--memory", f"{self.max_memory_mb}m",
            "--memory-swap", f"{self.max_memory_mb}m",
            "-v", f"{workdir}:/workspace:rw",
            "-w", "/workspace",
        ]
        if self.network_disabled:
            cmd.append("--network=none")
        if self.read_only:
            cmd.extend(["--read-only", "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m"])
        if env:
            for k, v in env.items():
                cmd.extend(["-e", f"{k}={v}"])
        cmd.append(self.image)
        return cmd

    def run(
        self,
        command: list[str],
        *,
        env: dict[str, str] | None = None,
        stdin_text: str | None = None,
        cwd: str | Path | None = None,
        timeout_s: int | None = None,
    ) -> SandboxResult:
        runtime = self._check_runtime()
        timeout = timeout_s or self.timeout_s

        with tempfile.TemporaryDirectory(prefix="razor-gvisor-") as tmpdir:
            workdir = Path(tmpdir)
            if stdin_text:
                (workdir / ".stdin_input").write_text(stdin_text)

            docker_cmd = self._make_docker_cmd(workdir, env)
            docker_cmd.extend(command)

            try:
                completed = subprocess.run(
                    docker_cmd,
                    text=True,
                    capture_output=True,
                    timeout=timeout,
                    check=False,
                )
                return SandboxResult(
                    command=command,
                    returncode=completed.returncode,
                    stdout=completed.stdout,
                    stderr=completed.stderr,
                    timed_out=False,
                    cwd=str(workdir),
                    max_memory_mb=self.max_memory_mb,
                    metadata={"runtime": "gvisor", "image": self.image},
                )
            except subprocess.TimeoutExpired as e:
                stdout_str = str(e.stdout or "")
                stderr_str = str(e.stderr or "") + "\n[timeout]"
                return SandboxResult(
                    command=command,
                    returncode=124,
                    stdout=stdout_str,
                    stderr=stderr_str,
                    timed_out=True,
                    cwd=str(workdir),
                    max_memory_mb=self.max_memory_mb,
                    metadata={"runtime": "gvisor", "image": self.image},
                )
