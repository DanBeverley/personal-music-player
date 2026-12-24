"""Shared keys for chart, release and structured provider matching."""
import re
import unicodedata
from typing import Any


def provider_text(value: Any) -> str:
    return " ".join(str(value or "").strip().split())


def provider_identity(value: Any) -> str:
    normalized = unicodedata.normalize("NFKD", provider_text(value).casefold())
    normalized = "".join(
        character
        for character in normalized
        if not unicodedata.combining(character)
    )
    return " ".join(re.sub(r"[^a-z0-9]+", " ", normalized).split())
