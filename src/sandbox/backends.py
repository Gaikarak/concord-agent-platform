"""Execution backends.

DockerBackend   - production path. No network, read-only root, all caps dropped, no-new-privileges,
                  cgroup memory/CPU/pids limits, tmpfs scratch, non-root user, optional gVisor (--runtime runsc).
LocalBackend    - DEV ONLY. Separate interpreter in isolated mode, scrubbed env, temp cwd, wall-clock kill,
                  output cap. It CANNOT enforce network egress or memory on Windows; it refuses to run
                  unless explicitly acknowledged."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass


@dataclass
class Result:
    stdout: str
    stderr: str
    exit_code: int
    timed_out: bool
    truncated: bool
    duration_s: float
    backend: str


def _cap(b: bytes, limit: int) -> tuple[str, bool]:
    return b[:limit].decode("utf-8", "replace"), len(b) > limit


def docker_argv(
    image="python:3.12-alpine", mem="128m", cpus="0.5", pids=64, runtime: str | None = None, name=None
) -> list[str]:
    a = [
        "docker",
        "run",
        "--rm",
        "-i",
        "--network",
        "none",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--memory",
        mem,
        "--memory-swap",
        mem,
        "--cpus",
        cpus,
        "--pids-limit",
        str(pids),
        "--ulimit",
        "nofile=64:64",
        "--ulimit",
        "fsize=1048576:1048576",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=16m",
        "--user",
        "65534:65534",
        "-w",
        "/tmp",
    ]
    if runtime:
        a += ["--runtime", runtime]  # e.g. runsc (gVisor)
    if name:
        a += ["--name", name]
    return a + [image, "python", "-I", "-S", "-"]


class DockerBackend:
    name = "docker"

    def __init__(self, image="python:3.12-alpine", runtime=None, mem="128m", cpus="0.5"):
        self.kw = dict(image=image, runtime=runtime, mem=mem, cpus=cpus)

    def run(self, code: str, timeout_s=10.0, max_out=64_000) -> Result:
        cname = f"sbx-{os.getpid()}-{int(time.time() * 1000)}"
        t0 = time.time()
        p = subprocess.Popen(
            docker_argv(name=cname, **self.kw),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            out, err = p.communicate(code.encode(), timeout=timeout_s)
            to = False
        except subprocess.TimeoutExpired:
            subprocess.run(
                ["docker", "kill", cname], capture_output=True
            )  # killing the CLI would NOT stop the container
            p.kill()
            out, err = p.communicate()
            to = True
        o, t1 = _cap(out, max_out)
        e, t2 = _cap(err, max_out)
        return Result(o, e, p.returncode, to, t1 or t2, time.time() - t0, "docker")


class LocalBackend:
    name = "local-dev-only"

    def __init__(self, i_understand_this_is_not_a_sandbox: bool = False):
        if not i_understand_this_is_not_a_sandbox:
            raise RuntimeError(
                "LocalBackend provides NO network or memory isolation; use DockerBackend in production"
            )

    def run(self, code: str, timeout_s=5.0, max_out=64_000) -> Result:
        t0 = time.time()
        with tempfile.TemporaryDirectory() as d:
            env = {
                "PATH": os.environ.get("PATH", ""),
                "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            }  # no secrets inherited
            p = subprocess.Popen(
                [sys.executable, "-I", "-S", "-c", code],
                cwd=d,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
            )
            try:
                out, err = p.communicate(timeout=timeout_s)
                to = False
            except subprocess.TimeoutExpired:
                p.kill()
                out, err = p.communicate()
                to = True
        o, t1 = _cap(out, max_out)
        e, t2 = _cap(err, max_out)
        return Result(o, e, p.returncode, to, t1 or t2, time.time() - t0, "local")
