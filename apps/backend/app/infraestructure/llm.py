from langchain_aws import ChatBedrockConverse
from langchain_groq import ChatGroq

from app.settings import Settings, settings


def _ollama_chat(**kwargs):
    try:
        from langchain_ollama import ChatOllama
    except ImportError as exc:
        raise RuntimeError("Install Ollama support with `uv sync --extra ollama`") from exc

    return ChatOllama(**kwargs)


def create_model(config: Settings = settings):
    if config.chat_provider == "bedrock":
        return ChatBedrockConverse(
            model=config.model_name,
            region_name=config.aws_region,
            credentials_profile_name=config.aws_profile,
            temperature=config.temperature,
            max_tokens=config.max_tokens,
        )
    if config.chat_provider == "ollama":
        return _ollama_chat(
            model=config.model_name,
            base_url=config.ollama_base_url,
            temperature=config.temperature,
        )
    return ChatGroq(
        model=config.model_name,
        temperature=config.temperature,
        max_tokens=config.max_tokens,
        reasoning_format=config.reasoning_format,
        reasoning_effort=config.reasoning_effort,
    )


def _chat_model(config: Settings, provider: str, model: str, max_tokens: int):
    if provider == "bedrock":
        return ChatBedrockConverse(
            model=model,
            region_name=config.aws_region,
            credentials_profile_name=config.aws_profile,
            temperature=0,
            max_tokens=max_tokens,
        )
    if provider == "ollama":
        return _ollama_chat(
            model=model,
            base_url=config.ollama_base_url,
            temperature=0,
        )
    return ChatGroq(
        model=model,
        temperature=0,
        max_tokens=max_tokens,
    )


def create_router_model(config: Settings = settings):
    return _chat_model(
        config, config.resolved_router_provider, config.router_model_name, config.router_max_tokens
    )


def create_judge_model(config: Settings = settings):
    return _chat_model(
        config, config.resolved_eval_provider, config.eval_judge_model, config.eval_judge_max_tokens
    )
