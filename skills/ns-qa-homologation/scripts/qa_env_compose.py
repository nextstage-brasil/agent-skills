#!/usr/bin/env python3
"""Structural facts of a resolved compose model (`docker compose config --no-interpolate --format json`). Pure.

Reads only what the environment cache may hold: service names, roles, container ports and how the host port is
published, fixed container names, healthcheck URL paths, build Dockerfiles, external volumes / networks.
`environment` / `env_file` content is never read (the resolved model may carry values from env files).
Also builds the run's override file and classifies `docker compose up` failures (references/env-discovery.md).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

ROLES = ("frontend", "api", "database", "cache", "worker", "other")
EPHEMERAL, ENV, FIXED = "ephemeral", "env", "fixed"
# qa-env `up` error prefix when the recipe (not the product) failed: "recipe: <signature>: <detail>".
RECIPE_PREFIX = "recipe: "
# `ports: !override` / `container_name: !reset` need Compose 2.24.4+.
MIN_OVERRIDE_VERSION = (2, 24, 4)
SERVICE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_VARIABLE = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)")
_PORT_NUMBER = re.compile(r"^[0-9]{1,5}$")
_HEALTH_URL = re.compile(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0)(?::([0-9]{1,5}))?(/[A-Za-z0-9._~/-]*)")
_VERSION = re.compile(r"([0-9]+)\.([0-9]+)\.([0-9]+)")
# Name / image tokens per role: generic infrastructure names, first match wins (order of _ROLE_RULES).
_DATABASE = frozenset({"db", "database", "postgres", "postgresql", "postgis", "mysql", "mariadb", "mongo", "mongodb",
                       "mssql", "sqlserver", "oracle", "cockroach", "cockroachdb", "clickhouse", "timescaledb",
                       "couchdb", "cassandra", "neo4j"})
_CACHE = frozenset({"redis", "memcached", "valkey", "keydb", "dragonfly", "cache"})
_SUPPORT = frozenset({"rabbitmq", "kafka", "zookeeper", "nats", "mailhog", "mailpit", "minio", "elasticsearch",
                      "opensearch", "localstack", "kibana", "jaeger", "prometheus", "grafana", "adminer", "pgadmin",
                      "phpmyadmin", "selenium"})
_WORKER = frozenset({"worker", "workers", "queue", "scheduler", "cron", "consumer", "job", "jobs"})
_API = frozenset({"api", "backend", "back", "server", "gateway", "graphql"})
_FRONTEND = frozenset({"frontend", "front", "web", "ui", "client", "spa", "app", "nginx", "portal", "site"})
# `docker compose up` stderr -> recipe signature (the recipe, not the product, is wrong). Order: most specific first.
_SIGNATURES = (
    ("override_refused", re.compile(r"!override|!reset|unknown tag|unsupported tag|cannot unmarshal !", re.I)),
    ("unknown_service", re.compile(r"no such service|service \S+ (?:is )?not found|refers to undefined service", re.I)),
    ("port_in_use", re.compile(r"port is already allocated|address already in use|bind: address", re.I)),
    ("missing_file", re.compile(r"unable to prepare context|failed to read dockerfile|failed to solve: .*not found|"
                                r"no such file or directory|couldn't find env file|not found: .*\.ya?ml", re.I)),
    ("invalid_compose",
     re.compile(r"additional propert|validating .* is invalid|yaml: |invalid compose project", re.I)),
)


@dataclass(frozen=True)
class Port:
    container: int
    mode: str  # ephemeral | env | fixed
    protocol: str = "tcp"
    variable: str | None = None  # mode env: host port variable the driver sets

    def as_dict(self) -> dict:
        data = {"container_port": self.container, "mode": self.mode, "protocol": self.protocol}
        if self.variable:
            data["env"] = self.variable
        return data


@dataclass
class Service:
    name: str
    role: str
    image: str | None
    ports: list[Port] = field(default_factory=list)
    container_name_fixed: bool = False
    build_context: str | None = None
    dockerfile: str | None = None
    health_path: tuple[int, str] | None = None  # (container port, path) from an HTTP healthcheck

    def http_port(self) -> int | None:
        tcp = [port.container for port in self.ports if port.protocol == "tcp"]
        if self.health_path and self.health_path[0] in tcp:
            return self.health_path[0]
        return tcp[0] if tcp else None

    def as_dict(self) -> dict:
        return {"name": self.name, "role": self.role, "ports": [port.as_dict() for port in self.ports],
                "container_name_fixed": self.container_name_fixed}


@dataclass
class ComposeFacts:
    services: list[Service] = field(default_factory=list)
    shared: list[dict] = field(default_factory=list)  # external volumes / networks: never run-owned
    problems: list[str] = field(default_factory=list)  # structural facts the driver cannot use

    def service(self, name: str) -> Service | None:
        return next((item for item in self.services if item.name == name), None)

    def override_reasons(self) -> list[str]:
        reasons = []
        for service in self.services:
            reasons.extend(f"{service.name} publishes fixed host port for {port.container}"
                           for port in service.ports if port.mode == FIXED)
            if service.container_name_fixed:
                reasons.append(f"{service.name} has a fixed container_name")
        return reasons


def _split_outside_braces(text: str) -> list[str]:
    parts, depth, current = [], 0, ""
    for char in text:
        if char == "{":
            depth += 1
        elif char == "}":
            depth = max(depth - 1, 0)
        if char == ":" and depth == 0:
            parts.append(current)
            current = ""
            continue
        current += char
    return [*parts, current]


def _mode(published: object) -> tuple[str, str | None]:
    text = "" if published is None else str(published).strip()
    if text in ("", "0"):
        return EPHEMERAL, None
    variable = _VARIABLE.search(text)
    if variable:
        return ENV, variable.group(1)
    return FIXED, None


def _port(entry: object) -> Port | str:
    """Port, or why the entry cannot be used (container port not a number)."""
    if isinstance(entry, dict):
        target, published, protocol = entry.get("target"), entry.get("published"), entry.get("protocol") or "tcp"
    elif isinstance(entry, (str, int)):
        text, _, protocol = str(entry).partition("/")
        parts = _split_outside_braces(text)
        target, published = parts[-1], parts[-2] if len(parts) > 1 else None
        protocol = protocol or "tcp"
    else:
        return f"unreadable port entry {entry!r}"
    target_text = str(target).split("-")[0].strip() if target is not None else ""
    if not _PORT_NUMBER.match(target_text):
        return f"container port {target!r} is not a number"
    mode, variable = _mode(published)
    return Port(int(target_text), mode, str(protocol).lower(), variable)


def _tokens(text: str) -> set[str]:
    return {token for token in re.split(r"[^a-z0-9]+", text.lower()) if token}


def _image_name(image: object) -> str:
    if not isinstance(image, str):
        return ""
    return PurePosixPath(image.split("@")[0].split(":")[0]).name


def classify_role(name: str, image: str | None, has_ports: bool, has_build: bool) -> str:
    image_tokens = _tokens(_image_name(image))
    name_tokens = _tokens(name)
    if image_tokens & _DATABASE:
        return "database"
    if image_tokens & _CACHE:
        return "cache"
    if image_tokens & _SUPPORT or name_tokens & _SUPPORT:
        return "other"
    if name_tokens & _DATABASE:
        return "database"
    if name_tokens & _CACHE:
        return "cache"
    if name_tokens & _WORKER:
        return "worker"
    if not has_ports:
        return "worker" if has_build else "other"
    if name_tokens & _API:
        return "api"
    if name_tokens & _FRONTEND:
        return "frontend"
    return "other"


def _health_path(service: dict) -> tuple[int, str] | None:
    test = (service.get("healthcheck") or {}).get("test")
    text = " ".join(str(part) for part in test) if isinstance(test, list) else str(test or "")
    match = _HEALTH_URL.search(text)
    if not match:
        return None
    return int(match.group(1) or 80), match.group(2)


def _build(service: dict) -> tuple[str | None, str | None]:
    build = service.get("build")
    if isinstance(build, str):
        return build, None
    if isinstance(build, dict):
        context = build.get("context")
        dockerfile = build.get("dockerfile")
        return (context if isinstance(context, str) else None), (dockerfile if isinstance(dockerfile, str) else None)
    return None, None


def _shared(model: dict) -> list[dict]:
    shared = []
    for kind, section in (("volume", "volumes"), ("network", "networks")):
        for key, value in sorted((model.get(section) or {}).items()):
            if isinstance(value, dict) and value.get("external"):
                shared.append({"kind": kind, "name": str(value.get("name") or key)})
    return shared


def parse_config(model: object) -> ComposeFacts:
    """Facts of a resolved compose model (dict from `config --format json`)."""
    facts = ComposeFacts()
    if not isinstance(model, dict) or not isinstance(model.get("services"), dict):
        facts.problems.append("compose model has no services")
        return facts
    for name, service in sorted(model["services"].items()):
        if not SERVICE_NAME.match(name) or not isinstance(service, dict):
            facts.problems.append(f"service name {name!r} unusable")
            continue
        ports = []
        for entry in service.get("ports") or []:
            port = _port(entry)
            if isinstance(port, str):
                facts.problems.append(f"{name}: {port}")
            else:
                ports.append(port)
        context, dockerfile = _build(service)
        image = service.get("image") if isinstance(service.get("image"), str) else None
        facts.services.append(Service(
            name=name, role=classify_role(name, image, bool(ports), context is not None), image=image, ports=ports,
            container_name_fixed=bool(service.get("container_name")), build_context=context, dockerfile=dockerfile,
            health_path=_health_path(service),
        ))
    facts.shared = _shared(model)
    return facts


def _quoted(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _port_spec(port: Port) -> str:
    published = f"${{{port.variable}}}:" if port.mode == ENV and port.variable else ""
    return f"{published}{port.container}/{port.protocol}"


def override_yaml(facts: ComposeFacts) -> str | None:
    """Run override: fixed host ports -> ephemeral, fixed container_name -> removed. None = not needed."""
    lines = []
    for service in facts.services:
        fixed_port = any(port.mode == FIXED for port in service.ports)
        if not fixed_port and not service.container_name_fixed:
            continue
        lines.append(f"  {service.name}:")
        if fixed_port:
            lines.append("    ports: !override")
            lines.extend(f"      - {_quoted(_port_spec(port))}" for port in service.ports)
        if service.container_name_fixed:
            lines.append("    container_name: !reset null")
    if not lines:
        return None
    header = "# Generated by ns-qa-homologation qa_env_auto.py for one run. Do not edit.\nservices:\n"
    return header + "\n".join(lines) + "\n"


def version_tuple(text: object) -> tuple[int, int, int] | None:
    match = _VERSION.search(text) if isinstance(text, str) else None
    return tuple(int(part) for part in match.groups()) if match else None


def failure_signature(stderr: str) -> str | None:
    """Recipe signature of a failed `docker compose up` (None = not a recipe problem: ENV triage)."""
    return next((name for name, pattern in _SIGNATURES if pattern.search(stderr or "")), None)
