"""Settings of the machine that takes jobs. Nothing here has a default server: a computer without a configuration (a
developer's laptop with the weights on it) can run `offline` and nothing else."""
from __future__ import annotations

import json
import os
import re
import socket
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

KEY_VARIABLE = "VHRS_STROKE_WORKER_KEY"


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    backend_url: str
    key: str
    name: str
    poll_s: float = 3.0
    heartbeat_s: float = 10.0

    def __repr__(self) -> str:                       # the key never reaches a log
        return f"Config(backend_url={self.backend_url!r}, name={self.name!r})"


def load(path: Path, env: dict[str, str] | None = None) -> Config:
    env = dict(os.environ) if env is None else env
    try:
        raw = json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"{path} not found: copy worker.example.json to it on the machine that is to take jobs") from None
    except ValueError as exc:
        raise ConfigError(f"{path} is not valid JSON: {exc}") from None
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} must hold one JSON object")
    if any(k in raw for k in ("key", "api_key", "worker_key")):
        raise ConfigError(f"the key goes in the environment variable {KEY_VARIABLE}, never in {path.name}")
    url = str(raw.get("backend_url") or "").rstrip("/")
    parts = urlsplit(url)
    local = parts.hostname in ("127.0.0.1", "localhost", "::1")
    if not parts.hostname or not (parts.scheme == "https" or (parts.scheme == "http" and local)):
        raise ConfigError("backend_url must be an https:// address (http only for this computer itself)")
    key = (env.get(KEY_VARIABLE) or "").strip()
    if not key:
        raise ConfigError(f"set the environment variable {KEY_VARIABLE} (the same value as on the backend)")
    name = str(raw.get("name") or socket.gethostname()).strip()
    if not re.fullmatch(r"[\w.\-]{1,80}", name):
        raise ConfigError("name: letters, digits, dot, dash and underscore only, at most 80")
    try:
        poll, beat = float(raw.get("poll_s", 3)), float(raw.get("heartbeat_s", 10))
    except (TypeError, ValueError):
        raise ConfigError("poll_s and heartbeat_s must be numbers") from None
    if not 1 <= poll <= 60 or not 2 <= beat <= 20:
        raise ConfigError("poll_s must be 1..60 and heartbeat_s 2..20 seconds")
    return Config(url, key, name, poll, beat)
