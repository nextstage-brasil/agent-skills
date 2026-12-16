#!/usr/bin/env python3
"""Offline stand-in for `docker` (tests only): answers the calls discovery and qa_env_auto.py make.

State (containers, volumes, images) in $FAKE_DOCKER_STATE/state.json; every call appended to calls.jsonl with
the env vars the driver sets. Knobs: FAKE_COMPOSE_CONFIG (model JSON file), FAKE_COMPOSE_VERSION,
FAKE_CONFIG_FAIL, FAKE_UP_EXIT + FAKE_UP_STDERR, FAKE_EXEC_STDOUT, FAKE_HEALTH.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

STATE_DIR = Path(os.environ["FAKE_DOCKER_STATE"])
STATE = STATE_DIR / "state.json"


def _state() -> dict:
    return json.loads(STATE.read_text()) if STATE.is_file() else {"containers": {}, "volumes": {}, "images": {}}


def _save(state: dict) -> None:
    STATE.write_text(json.dumps(state))


def _log(argv: list[str]) -> None:
    ports = {key: value for key, value in os.environ.items() if key.endswith("_PORT")}
    with (STATE_DIR / "calls.jsonl").open("a") as handle:
        handle.write(json.dumps({"argv": argv, "env": ports}) + "\n")


def _model() -> dict:
    return json.loads(Path(os.environ["FAKE_COMPOSE_CONFIG"]).read_text())


def _compose(args: list[str]) -> int:
    project, files = None, []
    while args and args[0].startswith("-"):
        flag, value = args[0], args[1]
        args = args[2:]
        if flag == "-p":
            project = value
        elif flag == "-f":
            files.append(value)
    sub, rest = args[0], args[1:]
    state = _state()
    if sub == "version":
        print(os.environ.get("FAKE_COMPOSE_VERSION", "2.29.1"))
        return 0
    if sub == "config":
        if os.environ.get("FAKE_CONFIG_FAIL"):
            print(os.environ["FAKE_CONFIG_FAIL"], file=sys.stderr)
            return 1
        print(json.dumps(_model()))
        return 0
    if sub == "up":
        if os.environ.get("FAKE_UP_EXIT", "0") != "0":
            print(os.environ.get("FAKE_UP_STDERR", "boom"), file=sys.stderr)
            return int(os.environ["FAKE_UP_EXIT"])
        for name, service in _model()["services"].items():
            state["containers"][f"{project}-{name}-1"] = project
            if service.get("build"):
                state["images"][f"{project}-{name}:latest"] = project
        state["volumes"][f"{project}_data"] = project
        _save(state)
        return 0
    if sub == "ps":
        print("\n".join(name for name, owner in state["containers"].items() if owner == project))
        return 0
    if sub == "port":
        print(f"0.0.0.0:{40000 + int(rest[1]) % 1000}")
        return 0
    if sub == "exec":
        print(os.environ.get("FAKE_EXEC_STDOUT", ""))
        return 0
    return 2


def _label_project(args: list[str]) -> str:
    return next(arg.rsplit("=", 1)[1] for arg in args if arg.startswith("label=com.docker.compose.project="))


def main(argv: list[str]) -> int:
    _log(argv)
    if argv[0] == "compose":
        return _compose(argv[1:])
    state = _state()
    group = {"container": "containers", "volume": "volumes", "image": "images"}
    if argv[0] in group and argv[1] == "ls":
        project = _label_project(argv)
        print("\n".join(name for name, owner in state[group[argv[0]]].items() if owner == project))
        return 0
    if argv[0] in group and argv[1] == "inspect":
        return 0 if argv[2] in state[group[argv[0]]] else 1
    if argv[0] in group and argv[1] == "rm":
        state[group[argv[0]]].pop(argv[-1], None)
        _save(state)
        return 0
    if argv[0] == "inspect":
        print(os.environ.get("FAKE_HEALTH", "healthy"))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
