import asyncio
import unicodedata
from typing import Any

from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever

from app.services.hybrid_fusion import reciprocal_rank_fusion, stable_chunk_id
from app.services.product_isolation import isolate_requested_products
from app.services.query_router import QueryRoute
from app.services.turn_metrics import stage_if_active
from app.settings import RetrievalMode, settings

INTENT_SEARCH_HINTS: dict[str, str] = {
    "maximum_dose": "dosis máxima diaria posología",
    "dosage": "posología dosis administración",
    "pediatric_dose": "dosis niños pediátrico posología",
    "contraindications": "contraindicaciones advertencias",
    "adverse_effects": "efectos adversos reacciones secundarias",
    "interactions": "interacciones otros medicamentos",
    "indications": "indicaciones terapéuticas uso",
    "pregnancy": "embarazo lactancia",
    "overdose": "sobredosis intoxicación",
}


def _normalize_for_match(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _document_search_text(document: Document) -> str:
    filename = str(document.metadata.get("filename") or "")
    return _normalize_for_match(f"{filename} {document.page_content}")


def find_missing_medicines(
    medicines: list[str],
    results: list[tuple[Document, float]],
) -> list[str]:
    if not medicines:
        return []
    haystacks = [_document_search_text(doc) for doc, _ in results]
    missing: list[str] = []
    for medicine in medicines:
        needle = _normalize_for_match(medicine).strip()
        if not needle:
            continue
        if not any(needle in haystack for haystack in haystacks):
            missing.append(medicine)
    return missing


def build_targeted_queries(
    route: QueryRoute,
    missing_medicines: list[str],
    *,
    already_searched: set[str],
    max_queries: int,
) -> list[str]:
    candidates: list[str] = []
    intent_hint = INTENT_SEARCH_HINTS.get(route.intent, "")
    for medicine in missing_medicines:
        query = f"{medicine} {intent_hint}".strip() if intent_hint else f"{medicine} {route.search_query}".strip()
        if query and query not in already_searched and query not in candidates:
            candidates.append(query)
        if len(candidates) >= max_queries:
            break
    return candidates[:max_queries]


class MultiqueryRetriever(BaseRetriever):
    vector_retriever: Any
    lexical_retriever: Any = None
    reranker: Any = None
    queries_generator: Any = None
    query_router: Any = None
    retrieval_mode: RetrievalMode = "vector"
    rrf_k: int = settings.hybrid_rrf_k
    candidate_limit: int = settings.hybrid_candidate_limit
    reranker_shortlist_size: int = settings.reranker_shortlist_size
    max_distance: float = settings.retrieval_max_distance
    min_results: int = settings.retrieval_min_results
    max_results: int = settings.retrieval_max_results
    expansion_max_queries: int = settings.retrieval_expansion_max_queries

    @property
    def _uses_lexical(self) -> bool:
        return self.retrieval_mode in ("hybrid", "hybrid_rerank") and self.lexical_retriever is not None

    @property
    def _uses_reranker(self) -> bool:
        return self.retrieval_mode == "hybrid_rerank" and self.reranker is not None

    def get_unique_union(
        self, results: list[tuple[Document, float]]
    ) -> list[tuple[Document, float]]:
        unique_results: dict[str, tuple[Document, float]] = {}
        for document, distance in results:
            key = stable_chunk_id(document)
            previous = unique_results.get(key)
            if previous is None or distance < previous[1]:
                unique_results[key] = (document, distance)
        return sorted(unique_results.values(), key=lambda result: result[1])

    def _filter_results(
        self, results: list[tuple[Document, float]]
    ) -> list[tuple[Document, float]]:
        return [
            result
            for result in self.get_unique_union(results)
            if result[1] <= self.max_distance
        ]

    def _merge_lexical(
        self, results: list[tuple[Document, float]]
    ) -> list[tuple[Document, float]]:
        unique_results: dict[str, tuple[Document, float]] = {}
        for document, score in results:
            key = stable_chunk_id(document)
            previous = unique_results.get(key)
            if previous is None or score > previous[1]:
                unique_results[key] = (document, score)
        return sorted(unique_results.values(), key=lambda result: result[1], reverse=True)

    async def _search_branches(
        self, queries: list[str]
    ) -> tuple[list[tuple[Document, float]], list[tuple[Document, float]]]:
        if not self._uses_lexical:
            vector_results = await self.vector_retriever.retrieve_with_scores(queries)
            return vector_results, []

        vector_results, lexical_results = await asyncio.gather(
            self.vector_retriever.retrieve_with_scores(queries),
            self.lexical_retriever.retrieve_with_scores(queries),
        )
        return vector_results, lexical_results

    async def _combine_candidates(
        self,
        question: str,
        vector_results: list[tuple[Document, float]],
        lexical_results: list[tuple[Document, float]],
        *,
        resolved_query: str = "",
    ) -> list[tuple[Document, float]]:
        # Always enforce the cosine distance gate strictly inside the vector branch.
        filtered_vector = self._filter_results(vector_results)
        merged_lexical = self._merge_lexical(lexical_results)

        # Vector rows carry no filename until enriched. Isolation runs before fusion so
        # displaced products do not use up the candidate budget.
        await self.vector_retriever.enrich_documents([doc for doc, _ in filtered_vector])
        filtered_vector, merged_lexical = isolate_requested_products(
            question,
            filtered_vector,
            merged_lexical,
            resolved_query=resolved_query,
        )
        if not self._uses_lexical:
            return filtered_vector

        budget = max(self.max_results, self.candidate_limit, self.reranker_shortlist_size)
        with stage_if_active("fusion"):
            fused = reciprocal_rank_fusion(
                filtered_vector,
                merged_lexical,
                k=self.rrf_k,
                limit=budget,
            )
        return [(candidate.document, candidate.rrf_score) for candidate in fused]

    async def _finalize_documents(
        self,
        query: str,
        ranked_pairs: list[tuple[Document, float]],
    ) -> list[Document]:
        if not ranked_pairs:
            return []

        if self._uses_reranker:
            shortlist_cap = max(self.max_results, self.reranker_shortlist_size)
            shortlist = [doc for doc, _ in ranked_pairs[:shortlist_cap]]
            enriched_shortlist = await self.vector_retriever.enrich_documents(shortlist)
            reranked = await self.reranker.rerank(
                query,
                enriched_shortlist,
                top_n=self.max_results,
            )
            return reranked.documents

        selected = [doc for doc, _ in ranked_pairs[: self.max_results]]
        return await self.vector_retriever.enrich_documents(selected)

    async def _retrieve_with_router(
        self,
        query: str,
        history: str = "",
    ) -> list[Document]:
        route: QueryRoute = await self.query_router.route(query, history=history)
        primary_query = route.search_query or query

        # Pass 1: single focused search from the validated router output.
        all_vector, all_lexical = await self._search_branches([primary_query])
        combined = await self._combine_candidates(
            query, all_vector, all_lexical, resolved_query=primary_query
        )

        # Deterministic coverage check: expand at most once if coverage is incomplete.
        missing_medicines = find_missing_medicines(route.medicines, combined)
        needs_expansion = bool(missing_medicines) or len(combined) < self.min_results

        if needs_expansion and self.expansion_max_queries > 0:
            searched = {primary_query}
            expansion_queries = build_targeted_queries(
                route,
                missing_medicines,
                already_searched=searched,
                max_queries=self.expansion_max_queries,
            )
            remaining_slots = self.expansion_max_queries - len(expansion_queries)
            if remaining_slots > 0 and len(combined) < self.min_results:
                if self.queries_generator is not None:
                    generated = await self.queries_generator.generate_queries(
                        primary_query,
                        history=history,
                    )
                    for candidate in generated:
                        if candidate and candidate not in searched and candidate not in expansion_queries:
                            expansion_queries.append(candidate)
                        if len(expansion_queries) >= self.expansion_max_queries:
                            break
                elif query.strip() and query.strip() not in searched and query.strip() not in expansion_queries:
                    expansion_queries.append(query.strip())

            if expansion_queries:
                extra_vector, extra_lexical = await self._search_branches(
                    expansion_queries[: self.expansion_max_queries]
                )
                all_vector = [*all_vector, *extra_vector]
                all_lexical = [*all_lexical, *extra_lexical]
                combined = await self._combine_candidates(
                    query, all_vector, all_lexical, resolved_query=primary_query
                )

        return await self._finalize_documents(primary_query, combined)

    async def _retrieve_documents(
        self,
        query: str,
        history: str = "",
    ) -> list[Document]:
        if self.query_router is not None:
            return await self._retrieve_with_router(query, history=history)

        queries = [query]
        if self.queries_generator is not None:
            generated_queries = await self.queries_generator.generate_queries(
                query,
                history=history,
            )
            queries = list(dict.fromkeys([query, *generated_queries]))
        all_vector, all_lexical = await self._search_branches(queries)
        combined = await self._combine_candidates(query, all_vector, all_lexical)
        return await self._finalize_documents(query, combined)

    def _get_relevant_documents(
        self,
        query: str,
        *,
        history: str = "",
        run_manager: Any,
    ) -> list[Document]:
        return asyncio.run(self._retrieve_documents(query, history=history))

    async def _aget_relevant_documents(
        self,
        query: str,
        *,
        history: str = "",
        run_manager: Any,
    ) -> list[Document]:
        return await self._retrieve_documents(query, history=history)
