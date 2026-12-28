from pydantic_ai.settings import ModelSettings

from wealth_api.config import LUNA_MODEL


def model_settings(model: str, *, max_tokens: int, timeout: float) -> ModelSettings:
    settings = ModelSettings()
    if model.startswith("openai:"):
        from pydantic_ai.models.openai import OpenAIResponsesModelSettings

        options = OpenAIResponsesModelSettings(openai_store=False)
        if model == LUNA_MODEL:
            options["openai_reasoning_effort"] = "none"
        settings = options
    settings["max_tokens"] = max_tokens
    settings["request_timeout"] = timeout
    settings["max_retries"] = 0
    return settings
