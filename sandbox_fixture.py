"""Exercise an inert, offline Docker fixture and retain its lifecycle events."""

import json
import subprocess
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

IMAGE = "nginxinc/nginx-unprivileged@sha256:b5047b9b76845eac124358373c6852377c52e4b05834a47647e955dd91cb8f1e"
READY_FILE = "/work/ready"
MARKER = "/work/marker"


def docker(config, *args, check=True):
    # An empty CLI config prevents automatic injection of user proxy credentials.
    return subprocess.run(
        ["docker", "--config", config, *args],
        timeout=20, check=check, capture_output=True, text=True,
    )


def wait_ready(config, name, timeout):
    deadline = time.monotonic() + timeout
    while True:
        probe = docker(config, "exec", name, "test", "-f", READY_FILE, check=False)
        if probe.returncode == 0:
            return
        if probe.returncode != 1 or probe.stderr:
            probe.check_returncode()
        if time.monotonic() >= deadline:
            raise TimeoutError("fixture readiness timed out")
        time.sleep(0.1)


def check_isolation(config, name):
    details = json.loads(docker(config, "inspect", "--type", "container", name).stdout)[0]
    host = details["HostConfig"]
    if not (
        host["NetworkMode"] == "none"
        and not host["PortBindings"]
        and not details["Mounts"]
        and host["ReadonlyRootfs"]
        and details["Config"]["User"] == "101:101"
        and "ALL" in host["CapDrop"]
        and not host["Privileged"]
    ):
        raise RuntimeError("unexpected fixture isolation settings")
    docker(config, "exec", name, "sh", "-ec",
           'test "$(ls /sys/class/net)" = lo && test ! -e /var/run/docker.sock && test "$(id -u)" = 101')


def run_fixture(directory=Path("data/lifecycle"), *, readiness_timeout=5):
    name = "breakpoint-fixture-" + uuid.uuid4().hex
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (name + ".jsonl")
    with tempfile.TemporaryDirectory() as config, path.open("x", encoding="utf-8") as log:
        def record(event, **fields):
            entry = {"time": datetime.now(timezone.utc).isoformat(), "event": event, **fields}
            print(json.dumps(entry), file=log, flush=True)

        record("starting", container=name, fixture_version=1, image=IMAGE)
        state = "failed"
        try:
            docker(config, "create", "--pull=never", "--name", name,
                   "--network=none", "--read-only", "--user=101:101",
                   "--cap-drop=ALL", "--security-opt=no-new-privileges",
                   "--memory=64m", "--cpus=0.5", "--pids-limit=32",
                   "--tmpfs", "/work:rw,noexec,nosuid,nodev,size=1m,mode=1777",
                   "--entrypoint=/bin/sh", IMAGE, "-ec", "touch /work/ready && exec sleep 60")
            docker(config, "start", name)
            record("started")
            wait_ready(config, name, readiness_timeout)
            record("ready")
            check_isolation(config, name)
            record("isolation_verified")
            docker(config, "exec", name, "test", "!", "-e", MARKER)
            record("marker_absent")
            docker(config, "exec", name, "touch", MARKER)
            docker(config, "exec", name, "test", "-f", MARKER)
            record("marker_verified")
            state = "passed"
        except Exception as error:
            record("error", kind=type(error).__name__)
            raise
        finally:
            try:
                removal = docker(config, "rm", "--force", "--volumes", name, check=False)
                if removal.returncode and "No such container" not in removal.stderr:
                    removal.check_returncode()
            except Exception:
                record("finished", state="cleanup_failed")
                raise
            record("finished", state=state, cleaned=True)
    return path


if __name__ == "__main__":
    try:
        print(run_fixture())
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.stderr.strip() or str(error))
