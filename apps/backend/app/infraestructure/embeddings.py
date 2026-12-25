from langchain_aws import BedrockEmbeddings
from langchain_core.embeddings import Embeddings

from app.settings import Settings, settings


def create_embedding_service(config: Settings = settings) -> Embeddings:
    if config.embedding_provider == "bedrock":
        return BedrockEmbeddings(
            model_id=config.embedding_model,
            region_name=config.aws_region,
            credentials_profile_name=config.aws_profile,
            dimensions=config.embedding_dimension,
            normalize=True,
        )
    try:
        from langchain_ollama import OllamaEmbeddings
    except ImportError as exc:
        raise RuntimeError("Install Ollama support with `uv sync --extra ollama`") from exc

    return OllamaEmbeddings(
        model=config.embedding_model,
        base_url=config.ollama_base_url,
    )
