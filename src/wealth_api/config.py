import os

LUNA_MODEL = "openai:gpt-6-luna"
PROVIDER_KEYS = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "google": "GOOGLE_API_KEY",
}


def optional_positive_int(name: str) -> int | None:
    value = os.getenv(name, "").strip()
    if not value:
        return None
    if not value.isdecimal() or int(value) < 1:
        raise RuntimeError(f"{name} must be a positive integer")
    return int(value)


# Read once so the upload check and the OpenAPI schema use the same limit.
MAX_DOCUMENT_BYTES = optional_positive_int("MAX_DOCUMENT_BYTES") or 1_000_000


def configured_model() -> str | None:
    model = os.getenv("LLM_MODEL", "").strip() or LUNA_MODEL
    provider, _, name = model.partition(":")
    key = PROVIDER_KEYS.get(provider)
    if not name or not key or not os.getenv(key, "").strip():
        return None
    return model


def configured_basic_auth() -> tuple[str, str] | None:
    environment = os.getenv("APP_ENV", "production")
    if environment == "local":
        return None
    if environment != "production":
        raise RuntimeError("APP_ENV must be 'local' or 'production'")

    username = os.getenv("BASIC_AUTH_USERNAME", "")
    password = os.getenv("BASIC_AUTH_PASSWORD", "")
    if not username.strip() or ":" in username or not password.strip():
        raise RuntimeError("Set a valid BASIC_AUTH_USERNAME and BASIC_AUTH_PASSWORD")
    return username, password
