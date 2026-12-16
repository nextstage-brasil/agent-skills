#!/usr/bin/env python3
"""Providers of the generic qa-env driver (qa_env_auto.py): compose, fixed_url, slot. Stdlib only.

Each provider reads only the environment cache (data, never generated code) and runs argv lists. Every resource
it creates embeds the run namespace qa-<run_id>; `Outcome.register` refuses anything else, so `down` can only
ever remove what this run created (references/qa-env-contract.md -> Run ownership).
"""

from __future__ import annotations

import re
import socket
import sys
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from qa_common import RESOURCE_ID_PATTERN, embeds_run_id, load_json, write_json_atomic, write_text_atomic
from qa_env_cache import LOCAL_DIR
from qa_env_compose import (
    ENV,
    MIN_OVERRIDE_VERSION,
    RECIPE_PREFIX,
    failure_signature,
    override_yaml,
    parse_config,
    version_tuple,
)
from qa_env_shell import Compose, HttpProbe, Result, Shell, compose_version

OVERRIDE_FILE = f"{LOCAL_DIR}/qa-env-override.yml"
PORTS_FILE = f"{LOCAL_DIR}/qa-env-ports.json"
_DATA_SOURCES = ("real", "db_fixture")
_COMMIT = re.compile(r'"commit"\s*:\s*"([0-9a-f]{7,40})"|^([0-9a-f]{7,40})$')
_STATE_FORMAT = "{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}"
_HEALTHY = ("healthy", "running")


class EnvFailure(Exception):
    """Operation failed: ok false, exit 1 (partial state still reported)."""


class EnvRefusal(Exception):
    """Refused before changing anything: ok false, exit 2 (contract break -> stall)."""


@dataclass
class Call:
    run_id: str
    ref: str | None = None
    prefix: str | None = None

    @property
    def namespace(self) -> str:
        return f"qa-{self.run_id.lower()}"


@dataclass
class Outcome:
    """Payload pieces of one qa-env call (rendered by qa_env_auto.py)."""

    run_id: str
    urls: list[dict] = field(default_factory=list)
    created: list[dict] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)
    data: list[dict] = field(default_factory=list)
    commit: str | None = None
    unowned: list[str] = field(default_factory=list)

    def register(self, kind: str, resource_id: str) -> None:
        if not re.match(RESOURCE_ID_PATTERN, resource_id) or not embeds_run_id(resource_id, self.run_id):
            self.unowned.append(f"{kind}:{resource_id}")
            return
        entry = {"kind": kind, "id": resource_id}
        if entry not in self.created:
            self.created.append(entry)

    def add_url(self, name: str, url: str) -> None:
        self.urls.append({"name": name, "url": url})

    def add_check(self, name: str, ok: bool, detail: str) -> None:
        self.checks.append({"name": name, "ok": ok, "detail": detail[:200]})


def log(message: str) -> None:
    print(f"qa-env: {message}", file=sys.stderr)


def _last_line(result: Result) -> str:
    return (result.stderr.strip().splitlines() or result.stdout.strip().splitlines() or ["no output"])[-1][:200]


def parse_seed_lines(stdout: str) -> tuple[list[dict], list[str]]:
    """(data entries from `entity<TAB>ref<TAB>real|db_fixture` lines, other lines for stderr)."""
    data, other = [], []
    for line in stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and all(parts) and parts[2] in _DATA_SOURCES:
            data.append({"entity": parts[0], "ref": parts[1], "data_source": parts[2]})
        elif line.strip():
            other.append(line)
    return data, other


@dataclass
class Context:
    repo: Path
    cache: dict
    call: Call
    shell: Shell
    http: HttpProbe


class Provider(ABC):
    def __init__(self, context: Context):
        self.ctx = context
        self.elapsed: int | None = None  # seconds the last successful up took

    @property
    def command_dir(self) -> Path:
        return self.ctx.repo

    @abstractmethod
    def up(self, out: Outcome) -> None: ...

    @abstractmethod
    def collect(self, out: Outcome) -> None: ...

    @abstractmethod
    def health(self, out: Outcome) -> None: ...

    @abstractmethod
    def info(self, out: Outcome) -> None: ...

    @abstractmethod
    def remove(self, kind: str, resource_id: str) -> bool: ...

    def _host_argv(self, argv: list[str]) -> list[str]:
        program = argv[0]
        if "/" not in program:
            return list(argv)
        path = (self.command_dir / program).resolve()
        if not path.is_file() or not path.is_relative_to(self.command_dir.resolve()):
            raise EnvFailure(f"script {program} not found inside the run checkout")
        return [str(path), *argv[1:]]

    def _command_env(self) -> dict:
        return {"QA_RUN_ID": self.ctx.call.run_id, "QA_DATA_PREFIX": self.ctx.call.prefix or ""}

    def run_command(self, kind: str) -> Result:
        command = self.ctx.cache["commands"][kind]
        if command is None:
            raise EnvFailure(f"no {kind} command in the environment cache (answer commands.{kind})")
        return self.ctx.shell.run(self._host_argv(command["argv"]), cwd=self.command_dir, env=self._command_env())

    def seed(self, out: Outcome) -> None:
        result = self.run_command("seed")
        data, other = parse_seed_lines(result.stdout)
        for line in other:
            log(line)
        if not result.ok:
            raise EnvFailure(f"seed command failed: {_last_line(result)}")
        out.data.extend(data)

    def reset(self, out: Outcome) -> None:
        result = self.run_command("reset")
        if not result.ok:
            raise EnvFailure(f"reset command failed: {_last_line(result)}")
        self.collect(out)
        self.seed(out)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class ComposeProvider(Provider):
    """One compose project per run (qa-<run_id>) built from a git worktree at --ref; host ports isolated."""

    @property
    def worktree_id(self) -> str:
        return f".worktrees/{self.ctx.call.namespace}"

    @property
    def worktree(self) -> Path:
        return self.ctx.repo / self.worktree_id

    @property
    def command_dir(self) -> Path:
        return self.worktree

    def _ports(self) -> dict:
        path = self.worktree / PORTS_FILE
        data = load_json(path) if path.is_file() else {}
        return data if isinstance(data, dict) else {}

    def compose(self) -> Compose:
        files = list(self.ctx.cache["compose"]["files"])
        if (self.worktree / OVERRIDE_FILE).is_file():
            files.append(OVERRIDE_FILE)
        env = tuple((name, str(port)) for name, port in sorted(self._ports().items()))
        return Compose(self.ctx.shell, self.worktree, tuple(files), self.ctx.call.namespace, env)

    def _checkout(self, out: Outcome) -> None:
        if not self.worktree.is_dir():
            result = self.ctx.shell.run(["git", "-C", str(self.ctx.repo), "worktree", "add", "--detach",
                                         self.worktree_id, self.ctx.call.ref])
            if not result.ok:
                raise EnvFailure(f"git worktree add {self.worktree_id} {self.ctx.call.ref} failed: "
                                 f"{_last_line(result)}")
        out.register("worktree", self.worktree_id)

    def _isolate(self) -> None:
        """Override (fixed host ports / container_name) + reserved host ports for env-mode ports."""
        bare = Compose(self.ctx.shell, self.worktree, tuple(self.ctx.cache["compose"]["files"]))
        try:
            facts = parse_config(bare.model())
        except ValueError as exc:
            raise EnvFailure(f"{RECIPE_PREFIX}{failure_signature(str(exc)) or 'invalid_compose'}: {exc}") from exc
        wanted = {item["service"] for item in self.ctx.cache["urls"] + self.ctx.cache["health"]}
        commands = self.ctx.cache["commands"].values()
        wanted |= {command["service"] for command in commands if command and command["service"]}
        missing = sorted(name for name in wanted if facts.service(name) is None)
        if missing:
            raise EnvFailure(f"{RECIPE_PREFIX}unknown_service: {', '.join(missing)} not in the compose files at --ref")
        local = self.worktree / LOCAL_DIR
        local.mkdir(parents=True, exist_ok=True)
        override = override_yaml(facts)
        if override:
            version = version_tuple(compose_version(self.ctx.shell))
            if version is None or version < MIN_OVERRIDE_VERSION:
                raise EnvRefusal(f"Docker Compose {'.'.join(map(str, MIN_OVERRIDE_VERSION))}+ needed to isolate this "
                                 "run (fixed host port or container_name): update Docker Compose")
            if self.ctx.shell.run(["git", "-C", str(self.worktree), "check-ignore", "-q", OVERRIDE_FILE]).code != 0:
                raise EnvRefusal(f"{OVERRIDE_FILE} is not git-ignored: run qa_env_discover.py check first")
            write_text_atomic(self.worktree / OVERRIDE_FILE, override)
        ports = self._ports()
        for service in facts.services:
            for port in service.ports:
                if port.mode == ENV and port.variable and port.variable not in ports:
                    ports[port.variable] = _free_port()
        write_json_atomic(self.worktree / PORTS_FILE, ports)

    def up(self, out: Outcome) -> None:
        started = time.monotonic()
        self._checkout(out)
        self._isolate()
        result = self.compose().run("up", "-d", "--build")
        log(result.stderr.strip()[-2000:])
        if not result.ok:
            signature = failure_signature(result.stderr)
            prefix = f"{RECIPE_PREFIX}{signature}: " if signature else ""
            raise EnvFailure(f"{prefix}docker compose up failed: {_last_line(result)}")
        self.collect(out)
        self._urls(out)
        out.commit = self._commit()
        self.elapsed = int(time.monotonic() - started)

    def collect(self, out: Outcome) -> None:
        if self.worktree.is_dir():
            out.register("worktree", self.worktree_id)
        else:
            return
        compose = self.compose()
        label = f"label=com.docker.compose.project={self.ctx.call.namespace}"
        listings = (
            ("container", compose.run("ps", "-a", "--format", "{{.Name}}")),
            ("volume", self.ctx.shell.run(["docker", "volume", "ls", "-q", "--filter", label])),
            ("image", self.ctx.shell.run(["docker", "image", "ls", "--filter", label, "--format",
                                          "{{.Repository}}:{{.Tag}}"])),
        )
        for kind, result in listings:
            for name in result.stdout.split() if result.ok else []:
                out.register(kind, name)

    def _published(self, service: str, port: int) -> str:
        result = self.compose().run("port", service, str(port))
        host_port = result.stdout.strip().rsplit(":", 1)[-1] if result.ok else ""
        if not host_port.isdigit():
            raise EnvFailure(f"{service} port {port} not published")
        return f"http://localhost:{host_port}"

    def _urls(self, out: Outcome) -> None:
        for item in self.ctx.cache["urls"]:
            out.add_url(item["name"], self._published(item["service"], item["port"]))

    def _commit(self) -> str:
        result = self.ctx.shell.run(["git", "-C", str(self.worktree), "rev-parse", "HEAD"])
        if not result.ok:
            raise EnvFailure("git rev-parse HEAD failed in the run worktree")
        return result.stdout.strip()

    def health(self, out: Outcome) -> None:
        listing = self.compose().run("ps", "-a", "--format", "{{.Name}}")
        for name in listing.stdout.split() if listing.ok else []:
            state = self.ctx.shell.run(["docker", "inspect", "-f", _STATE_FORMAT, name])
            status = state.stdout.strip() if state.ok else "missing"
            out.add_check(name, status in _HEALTHY, status)
        for item in self.ctx.cache["health"]:
            url = self._published(item["service"], item["port"]) + item["path"]
            code = self.ctx.http.status(url)
            out.add_check(item["name"], code == item["expect"], f"GET {item['path']} -> {code or 'unreachable'}")

    def info(self, out: Outcome) -> None:
        self._urls(out)
        out.commit = self._commit()

    def run_command(self, kind: str) -> Result:
        command = self.ctx.cache["commands"][kind]
        if command is None or command["service"] is None:
            return super().run_command(kind)
        flags = [arg for name, value in self._command_env().items() for arg in ("-e", f"{name}={value}")]
        return self.compose().run("exec", "-T", *flags, command["service"], *command["argv"])

    def remove(self, kind: str, resource_id: str) -> bool:
        shell = self.ctx.shell
        if kind == "worktree":
            if not (self.ctx.repo / resource_id).is_dir():
                return True
            return shell.run(["git", "-C", str(self.ctx.repo), "worktree", "remove", resource_id]).ok  # never --force
        docker = {"container": ("container", "rm", "-f"), "volume": ("volume", "rm"), "image": ("image", "rm")}
        if kind not in docker:
            return False
        if not shell.run(["docker", kind, "inspect", resource_id]).ok:
            return True  # already gone = removed (idempotent)
        return shell.run(["docker", *docker[kind], resource_id]).ok


class FixedUrlProvider(Provider):
    """Environment deployed by someone else for this run: creates and removes nothing."""

    def _urls(self, out: Outcome) -> None:
        for item in self.ctx.cache["fixed_url"]["urls"]:
            out.add_url(item["name"], item["url"])

    def up(self, out: Outcome) -> None:
        self._urls(out)

    def collect(self, out: Outcome) -> None:
        return None

    def health(self, out: Outcome) -> None:
        for item in self.ctx.cache["fixed_url"]["urls"]:
            code = self.ctx.http.status(item["url"])
            out.add_check(item["name"], code is not None and 200 <= code < 400, f"HTTP {code or 'none'}")

    def info(self, out: Outcome) -> None:
        self._urls(out)
        body = self.ctx.http.body(self.ctx.cache["fixed_url"]["version_url"])
        if body is None:
            raise EnvFailure("version URL unreachable")
        match = _COMMIT.search("".join(body.split()))
        if not match:
            raise EnvFailure("version URL returned no commit")
        out.commit = match.group(1) or match.group(2)

    def remove(self, kind: str, resource_id: str) -> bool:
        log("fixed_url creates no resources")
        return False


class SlotProvider(Provider):
    """Isolated slot of the project's stack tool, named qa-<run_id>; TSV outputs as in templates/qa-env.template.sh."""

    def _stack(self, *args: str) -> Result:
        argv = self._host_argv(self.ctx.cache["slot"]["stack"])
        return self.ctx.shell.run([*argv, *args], cwd=self.ctx.repo)

    def _rows(self, *args: str) -> list[list[str]]:
        result = self._stack(*args)
        return [line.split("\t") for line in result.stdout.splitlines() if line.strip()] if result.ok else []

    def up(self, out: Outcome) -> None:
        result = self._stack("create", self.ctx.call.namespace, "--ref", self.ctx.call.ref)
        if not result.ok:
            raise EnvFailure(f"stack create failed: {_last_line(result)}")
        self.collect(out)
        self.info(out)

    def collect(self, out: Outcome) -> None:
        for row in self._rows("resources", self.ctx.call.namespace):
            if len(row) >= 2:
                out.register(row[0], row[1])

    def health(self, out: Outcome) -> None:
        for row in self._rows("health", self.ctx.call.namespace):
            if row and row[0]:
                out.add_check(row[0], len(row) > 1 and row[1] == "ok", row[2] if len(row) > 2 else "")

    def info(self, out: Outcome) -> None:
        for row in self._rows("urls", self.ctx.call.namespace):
            if len(row) >= 2:
                out.add_url(row[0], row[1])
        if not out.urls:
            raise EnvFailure("stack urls returned nothing")
        result = self._stack("commit", self.ctx.call.namespace)
        if not result.ok or not result.stdout.strip():
            raise EnvFailure("stack commit failed")
        out.commit = result.stdout.strip()

    def remove(self, kind: str, resource_id: str) -> bool:
        return self._stack("remove", self.ctx.call.namespace, kind, resource_id).ok


PROVIDERS = {"compose": ComposeProvider, "fixed_url": FixedUrlProvider, "slot": SlotProvider}


def provider_for(context: Context) -> Provider:
    return PROVIDERS[context.cache["provider"]](context)
