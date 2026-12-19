"""OS keychain storage for the Anthropic API key (NFR-09).

The API key is never logged, written to config.toml, or saved in reports.
"""

from __future__ import annotations

import os

KEYRING_SERVICE = "interview_companion"
KEYRING_ACCOUNT = "anthropic_api_key"
ENV_VAR = "ANTHROPIC_API_KEY"


def get_api_key(*, allow_env: bool = True) -> str | None:
    """Return API key from OS keychain, or optionally ANTHROPIC_API_KEY env var."""
    try:
        import keyring

        stored = keyring.get_password(KEYRING_SERVICE, KEYRING_ACCOUNT)
        if stored and stored.strip():
            return stored.strip()
    except Exception:
        pass

    if allow_env:
        env_val = os.environ.get(ENV_VAR)
        if env_val and env_val.strip():
            return env_val.strip()
    return None


def set_api_key(api_key: str) -> None:
    import keyring

    cleaned = api_key.strip()
    if not cleaned:
        raise ValueError("API key must not be empty.")
    keyring.set_password(KEYRING_SERVICE, KEYRING_ACCOUNT, cleaned)


def delete_api_key() -> None:
    import keyring

    try:
        keyring.delete_password(KEYRING_SERVICE, KEYRING_ACCOUNT)
    except Exception:
        pass


def has_api_key() -> bool:
    return get_api_key() is not None


def mask_key(api_key: str | None) -> str:
    if not api_key:
        return "(not set)"
    if len(api_key) <= 8:
        return "****"
    return f"{api_key[:4]}...{api_key[-4:]}"
