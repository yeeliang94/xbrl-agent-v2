"""Where the server listens, and which names mean this machine only."""
from __future__ import annotations

import ipaddress
import os

DEFAULT_HOST, DEFAULT_PORT = "127.0.0.1", 8100


def bind_host() -> str:
    """HOST from `.env`. Blank, as `.env.example` ships it, means this machine only: to the network layer an
    empty address means every network the machine is on."""
    return os.environ.get("HOST", "").strip() or DEFAULT_HOST


def bind_port() -> int:
    return int(os.environ.get("PORT", "").strip() or DEFAULT_PORT)


def is_loopback(host: str) -> bool:
    """True for a name or address only this machine can reach."""
    host = host.strip().strip("[]").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return (getattr(address, "ipv4_mapped", None) or address).is_loopback


def host_name(header: str) -> str:
    """A Host header without its port: `localhost:5174` -> `localhost`, `[::1]:8100` -> `::1`."""
    if header.startswith("["):
        return header[1:].split("]", 1)[0]
    return header.rsplit(":", 1)[0] if header.count(":") == 1 else header
