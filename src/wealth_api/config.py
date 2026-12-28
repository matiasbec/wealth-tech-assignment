import os

LUNA_MODEL = "openai:gpt-6-luna"
PROVIDER_KEYS = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "google": "GOOGLE_API_KEY",
}


def configured_model() -> str | None:
    model = os.getenv("LLM_MODEL", "").strip() or LUNA_MODEL
    provider, _, name = model.partition(":")
    key = PROVIDER_KEYS.get(provider)
    if not name or not key or not os.getenv(key, "").strip():
        return None
    return model
