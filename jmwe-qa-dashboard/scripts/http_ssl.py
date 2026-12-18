"""HTTPS helpers for urllib (corporate proxies, macOS Python CA bundle)."""

from __future__ import annotations

import os
import ssl
import urllib.request
from typing import Optional


def ssl_verify_enabled(env_key: str = "JIRA_SSL_VERIFY") -> bool:
    raw = (os.environ.get(env_key) or "true").strip().lower()
    return raw not in ("0", "false", "no", "off")


def ssl_context(env_key: str = "JIRA_SSL_VERIFY") -> ssl.SSLContext:
    if not ssl_verify_enabled(env_key):
        return ssl._create_unverified_context()

    # Use the OS trust store (macOS Keychain). Avoid certifi-only bundles that
    # ignore corporate roots installed on the machine.
    return ssl.create_default_context()


def urlopen(
    req: urllib.request.Request,
    *,
    timeout: float = 60,
    env_key: str = "JIRA_SSL_VERIFY",
) -> object:
    return urllib.request.urlopen(req, timeout=timeout, context=ssl_context(env_key))


def ssl_hint_from_error(exc: BaseException) -> Optional[str]:
    msg = str(exc)
    if "CERTIFICATE_VERIFY_FAILED" not in msg and "certificate verify failed" not in msg.lower():
        return None
    return (
        "Jira HTTPS failed certificate verification. On macOS, run "
        "“Install Certificates.command” for your Python, or set JIRA_SSL_VERIFY=false in .env "
        "(only if your org uses a TLS-inspecting proxy)."
    )