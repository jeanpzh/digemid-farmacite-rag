from app.infraestructure.llm import create_judge_model
from app.services._multiquery_retriever import MultiqueryRetriever
from app.services.chat import ChatService
from app.services.context_builder import ContextBuilder
from app.services.language_mode import LanguageModeService
from app.services.lexical_retriever import LexicalRetriever
from app.services.medicine_card_store import MedicineCardStore
from app.services.medicine_comparison import MedicineComparisonService
from app.services.query_generator import QueryGenerator
from app.services.query_router import QueryRouter
from app.services.reranker import BedrockReranker
from app.services.response_generator import ResponseGenerator
from app.services.safety_triage import SafetyTriageService
from app.services.semantic_cache import SemanticAnswerCache
from app.services.vector_retriever import VectorRetriever
from app.settings import RetrievalMode, settings

# Bump when retrieval, card routing or the answer prompt change, so answers cached under the
# old rules are not replayed.
ANSWER_POLICY_VERSION = "dose-safety-v1"


def create_retriever(
    vector_store,
    metadata_engine=None,
    *,
    router_model=None,
    max_distance: float = settings.retrieval_max_distance,
    min_results: int = settings.retrieval_min_results,
    expansion_max_queries: int = settings.retrieval_expansion_max_queries,
    retrieval_mode: RetrievalMode = settings.retrieval_mode,
    reranker=None,
) -> MultiqueryRetriever:
    """Build shared retrieval. Omitting the router model enables direct search."""
    use_lexical = retrieval_mode in ("hybrid", "hybrid_rerank") and metadata_engine is not None
    vector_k = settings.hybrid_candidate_limit if use_lexical else 5

    lexical_retriever = (
        LexicalRetriever(
            db_engine=metadata_engine,
            collection=settings.vector_collection,
            k=settings.hybrid_candidate_limit,
        )
        if use_lexical
        else None
    )

    effective_reranker = reranker
    if effective_reranker is None and retrieval_mode == "hybrid_rerank":
        effective_reranker = BedrockReranker(
            model_id=settings.reranker_model,
            region_name=settings.reranker_region,
            shortlist_size=settings.reranker_shortlist_size,
            timeout_seconds=settings.reranker_timeout_seconds,
            credentials_profile_name=settings.aws_profile,
        )

    return MultiqueryRetriever(
        vector_retriever=VectorRetriever(
            vector_store,
            k=vector_k,
            collection=settings.vector_collection,
            metadata_engine=metadata_engine,
        ),
        lexical_retriever=lexical_retriever,
        reranker=effective_reranker,
        query_router=QueryRouter(model=router_model) if router_model is not None else None,
        queries_generator=QueryGenerator(model=router_model) if router_model is not None else None,
        retrieval_mode=retrieval_mode,
        rrf_k=settings.hybrid_rrf_k,
        candidate_limit=settings.hybrid_candidate_limit,
        reranker_shortlist_size=settings.reranker_shortlist_size,
        max_distance=max_distance,
        min_results=min_results,
        max_results=settings.retrieval_max_results,
        expansion_max_queries=expansion_max_queries,
    )


def create_chat_service(
    model,
    vector_store,
    metadata_engine=None,
    router_model=None,
    *,
    max_distance: float = settings.retrieval_max_distance,
    min_results: int = settings.retrieval_min_results,
    expansion_max_queries: int = settings.retrieval_expansion_max_queries,
    retrieval_mode: RetrievalMode = settings.retrieval_mode,
    reranker=None,
    use_cache: bool = True,
    use_medicine_cards: bool = True,
    use_comparison: bool = True,
) -> ChatService:
    effective_router_model = router_model or model
    retriever = create_retriever(
        vector_store=vector_store,
        metadata_engine=metadata_engine,
        router_model=effective_router_model,
        max_distance=max_distance,
        min_results=min_results,
        expansion_max_queries=expansion_max_queries,
        retrieval_mode=retrieval_mode,
        reranker=reranker,
    )
    response_generator = ResponseGenerator(model=model)

    answer_cache = (
        SemanticAnswerCache(
            db_engine=metadata_engine,
            embedding_service=getattr(vector_store, "embeddings", None),
            collection=settings.vector_collection,
            pipeline_version=(
                f"{settings.chat_provider}:{settings.model_name}:{retrieval_mode}:"
                f"{settings.reranker_model}:{ANSWER_POLICY_VERSION}"
            ),
            semantic_max_distance=settings.semantic_cache_max_distance,
            enabled=settings.semantic_cache_enabled,
        )
        if use_cache and metadata_engine is not None and settings.semantic_cache_enabled
        else None
    )

    medicine_card_store = (
        MedicineCardStore(
            db_engine=metadata_engine,
            collection=settings.vector_collection,
            enabled=settings.medicine_cards_enabled,
        )
        if use_medicine_cards and metadata_engine is not None and settings.medicine_cards_enabled
        else None
    )

    medicine_comparison = (
        MedicineComparisonService(
            db_engine=metadata_engine,
            card_store=medicine_card_store
            or MedicineCardStore(
                db_engine=metadata_engine,
                collection=settings.vector_collection,
                enabled=settings.medicine_cards_enabled,
            ),
            model=model,
            collection=settings.vector_collection,
            enabled=settings.medicine_comparison_enabled,
        )
        if use_comparison and metadata_engine is not None and settings.medicine_comparison_enabled
        else None
    )

    quechua_model = model
    quechua_streamer = None
    if settings.chat_provider == "bedrock":
        try:
            quechua_model = create_judge_model()
            quechua_streamer = ResponseGenerator(model=quechua_model)
        except Exception:
            quechua_model = model
            quechua_streamer = None

    return ChatService(
        context_formatter=ContextBuilder(),
        document_retriever=retriever,
        answer_streamer=response_generator,
        safety_triage=SafetyTriageService(classifier_model=effective_router_model),
        answer_cache=answer_cache,
        medicine_card_store=medicine_card_store,
        medicine_comparison=medicine_comparison,
        language_mode=LanguageModeService(model=quechua_model),
        quechua_answer_streamer=quechua_streamer,
    )
