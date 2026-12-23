"""Small safety helpers shared by the dashboard and the optional proxy."""

from __future__ import annotations

LOOPBACK_HOSTS = {"127.0.0.1", "localhost"}


def require_loopback(host: str) -> None:
    if host not in LOOPBACK_HOSTS:
        raise ValueError(
            f"CTX only listens on this computer (127.0.0.1 or localhost), not '{host}'. "
            "It is not designed to be reachable from other machines or the internet."
        )


def host_header_ok(header: str | None) -> bool:
    """Reject requests whose Host header is not localhost (blocks DNS-rebinding tricks)."""
    if not header:
        return False
    name = header.rsplit(":", 1)[0] if ":" in header else header
    return name.lower() in LOOPBACK_HOSTS
