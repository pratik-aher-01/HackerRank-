"""Read only pilot settings. No shell evaluation, interpolation or global env changes."""
import os
from pathlib import Path
import re

CODE = Path(__file__).resolve().parents[1]
KEYS = {"gemini": "GEMINI_API_KEY", "nvidia": "NVIDIA_API_KEY"}
MAX_CALLS = 6


class ConfigurationError(Exception):
    """Only fixed diagnostics and whitelisted variable names, never their values."""


def setting(name):
    if name not in (*KEYS.values(), "VISION_FREE_PROVIDER", "VISION_REQUEST_LIMIT"):
        raise ConfigurationError("Unknown pilot setting")
    if name in os.environ:
        return os.environ[name]
    for path in (CODE / ".env", CODE.parent / ".env"):
        try:
            lines = path.read_text(encoding="utf-8-sig").splitlines()
        except FileNotFoundError:
            continue
        except (UnicodeError, OSError):
            raise ConfigurationError("Cannot read local .env as UTF-8") from None
        found = None
        for line in lines:
            k, sep, value = line.strip().removeprefix("export ").partition("=")
            if not sep or k.strip() != name:
                continue
            if found is not None:
                raise ConfigurationError(f"Duplicate {name} in .env")
            value = value.strip()
            if value.startswith(("'", '"')):
                quoted = re.fullmatch(r"""(['"])(.*?)\1\s*(?:#.*)?""", value)
                if not quoted:
                    raise ConfigurationError(f"Invalid quotes for {name} in .env")
                found = quoted[2]
            else:
                found = re.split(r"\s+#", value, maxsplit=1)[0].rstrip()
        if found is not None:
            return found
    return ""


def request_limit():
    value = setting("VISION_REQUEST_LIMIT") or "0"
    if value not in {str(n) for n in range(MAX_CALLS + 1)}:
        raise ConfigurationError(f"VISION_REQUEST_LIMIT must be 0 through {MAX_CALLS}")
    return int(value)


def credential(provider):
    if setting("VISION_FREE_PROVIDER") != provider:
        raise ConfigurationError(f"Free access not confirmed for {provider}. Check VISION_FREE_PROVIDER")
    name = KEYS[provider]
    key = setting(name)
    if not key:
        raise ConfigurationError(f"{name} is missing or empty")
    if (not key.isascii() or not key.isprintable() or any(c.isspace() for c in key)
            or any(c in key for c in "\"'<>")):
        raise ConfigurationError(f"{name} contains invalid characters or whitespace")
    return key
