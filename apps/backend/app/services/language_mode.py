"""Cross-lingual Southern Quechua (Cusco-Collao) rewrite and plain-language answer modes (#8)."""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import re
from typing import Any, Literal

from langchain_core.prompts import PromptTemplate
from pydantic import BaseModel, Field

from app.configs.prompts import (
    ANSWER_PROMPT,
    PLAIN_SPANISH_ANSWER_PROMPT,
    QUECHUA_ANSWER_PROMPT,
)
from app.schemas.chat_events import ModelUsage
from app.services.query_router import _select_structured_method, parse_json_reply
from app.services.turn_metrics import (
    current_clock,
    extract_token_usage,
    infer_model_identity,
    stage_if_active,
)

logger = logging.getLogger(__name__)

ResponseLanguage = Literal["es", "quz"]
ReadingLevel = Literal["standard", "plain"]

QUECHUA_DIALECT_LABEL = "Quechua Sureño (Cusco-Collao)"

# High-precision Southern Quechua (Cusco-Collao / Chanka) health & interrogative lexicon.
_QUECHUA_WORD_RE = re.compile(
    r"\b(?:"
    r"hayk['’]?a\w*|imayna\w*|p['’]?unchaw\w*|wawa\w*|wiksayuq\w*|wiksa\w*|"
    r"mana\b|allinchu|allin\b|upyay\w*|upyan\w*|hampi\w*|nanay\w*|nanawan\w*|"
    r"q['’]?aja\w*|q['’]?uñi\w*|chiri\w*|chaki\w*|uma\w*|sunqu\w*|"
    r"warmi\w*|runa\w*|machu\w*|uchuy\w*|iskay\b|kimsa\b|tawa\b|pichqa\b|chunka\b|"
    r"wata\w*|killa\w*|ñuñu\w*|q['’]?asqu\w*|sirk['’]?a\w*|yawarnin\w*|"
    r"atinkichu|atiymanchu|atinmanchu|kawsay\w*|unquy\w*|qhalikay\w*"
    r")\b",
    re.IGNORECASE,
)

# Typical Quechua agglutinative suffixes attached to Spanish loanwords (e.g., "tabletata", "wawaypaq", "embarazopi").
_QUECHUA_SUFFIX_RE = re.compile(
    r"\b[a-záéíóúñ]{4,}(?:ta|paq|chu|manta|wan|kuna|yman|manchu|nqa|rqa)\b",
    re.IGNORECASE,
)

_DOSAGE_TOKEN_RE = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:mg/5\s*ml|mg/ml|mg/g|mg|g|ml|mcg|%|años|meses|kg|gotas)\b",
    re.IGNORECASE,
)

_REWRITE_PROMPT = """Eres un traductor clínico bilingüe especializado en Quechua Sureño (Cusco-Collao / Chanka) y español farmacéutico peruano (DIGEMID).
Convierte la consulta del usuario (en Quechua Sureño o español-quechua mixto) a UNA sola consulta 100% EN ESPAÑOL ESTÁNDAR (sin dejar NINGUNA palabra ni sufijo en quechua como -ta, -paq, -chu, upyay, pikunataq, hayk'a, p'unchaw, hampi) para buscar en insertos oficiales de DIGEMID.

GLOSARIO CLÍNICO QUECHUA SUREÑO -> ESPAÑOL:
- hayk'a / hayk'ata huk p'unchawpi aswan achkata -> dosis máxima diaria / cuánto al día como máximo
- pikunataq mana upyanankuchu / mana upyanachu -> contraindicaciones / quiénes no deben tomar
- upyayta atinmanchu / atinkuchu -> puede tomar / pueden tomar
- churakuyta atinku -> dosis máxima / cuánto se puede aplicar (uso tópico/gel)
- wiksayuq warmi -> mujer embarazada / embarazo
- wawa / wawakuna / wawaypaq -> niños / población pediátrica
- iskay watamanta aswan uchuy wawakuna -> niños menores de 2 años
- hatun runakuna -> adultos
- hampi -> medicamento; nanay -> dolor; chaki -> pie/pierna

REGLAS ESTRICTAS:
1. La salida `spanish_query` DEBE estar 100% en español natural y correcto (cero palabras en quechua).
2. CONSERVA EXACTAMENTE todos los nombres de medicamentos/principios activos (paracetamol, ibuprofeno, diclofenaco, ambroxol, dimenhidrinato, cafeína, etc.), concentraciones y unidades (500 mg, 100 mg/5 ml, 100 mg/ml, 30 mg, 200 mg, 14 años, 2 años, etc.).
3. CONSERVA EXACTAMENTE la polaridad y negaciones ("mana" = "no", contraindicado, evitar).
4. Si la pregunta es incomprensible o no identifica ningún medicamento ni consulta médica, marca needs_clarification=true.
5. Usa la herramienta SpanishQueryRewrite para responder."""


class SpanishQueryRewrite(BaseModel):
    spanish_query: str = Field(
        description="Consulta fiel y clara en español estándar preservando medicamentos, números, unidades, población y negaciones."
    )
    detected_quechua: bool = Field(
        default=True,
        description="True si la pregunta original contiene quechua o mezcla quechua-español.",
    )
    needs_clarification: bool = Field(
        default=False,
        description="True solo si la consulta es incomprensible o carece de medicamento/intención identificable.",
    )
    clarification_message: str = Field(
        default="",
        description="Mensaje breve de aclaración en Quechua Sureño y español si needs_clarification=true.",
    )


@dataclass(frozen=True)
class QueryRewriteResult:
    original_question: str
    spanish_query: str
    was_rewritten: bool
    detected_quechua: bool
    needs_clarification: bool = False
    clarification_message: str = ""
    # The question is still untranslated, so the Spanish safety rules could not read it.
    failed: bool = False


def detect_quechua_signal(text: str) -> bool:
    """Fast deterministic detector for Southern Quechua or mixed Spanish-Quechua queries."""
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    word_hits = _QUECHUA_WORD_RE.findall(cleaned)
    if len(word_hits) >= 2:
        return True
    if len(word_hits) == 1:
        # Single strong Quechua word + Quechua agglutinative suffix or strong unambiguous stem.
        strong = {"hayka", "hayk'a", "hayk’a", "wiksayuq", "p'unchaw", "p’unchaw", "punchaw", "upyay", "hampi", "allinchu", "wawa", "wawakuna", "wawaypaq"}
        if any(w.lower() in strong or w.lower().startswith(("hayk", "wiksayuq", "upyay", "hampi", "wawa")) for w in word_hits):
            return True
        if _QUECHUA_SUFFIX_RE.search(cleaned):
            return True
    return False


def verify_rewrite_preserves_tokens(original: str, rewritten: str) -> str:
    """Ensure every explicit numeric strength/unit from the original query survives rewrite."""
    orig_tokens = _DOSAGE_TOKEN_RE.findall(original or "")
    if not orig_tokens:
        return rewritten
    rewritten_compact = re.sub(r"\s+", "", rewritten.lower()).replace(",", ".")
    missing: list[str] = []
    for tok in orig_tokens:
        tok_compact = re.sub(r"\s+", "", tok.lower()).replace(",", ".")
        if tok_compact not in rewritten_compact:
            missing.append(tok.strip())
    if not missing:
        return rewritten
    return f"{rewritten.strip()} ({', '.join(missing)})"


def select_answer_prompt(
    language: ResponseLanguage = "es",
    reading_level: ReadingLevel = "standard",
) -> PromptTemplate:
    if language == "quz":
        return QUECHUA_ANSWER_PROMPT
    if reading_level == "plain":
        return PLAIN_SPANISH_ANSWER_PROMPT
    return ANSWER_PROMPT


class LanguageModeService:
    """Rewrites Southern Quechua / mixed-language queries into clinical Spanish for DIGEMID retrieval."""

    def __init__(self, model: Any):
        self._model = model
        self._structured_model: Any | None = None

    def _get_structured_model(self) -> Any:
        if self._structured_model is None:
            method, kwargs = _select_structured_method(self._model)
            self._structured_model = self._model.with_structured_output(
                SpanishQueryRewrite, method=method, include_raw=True, **kwargs
            )
        return self._structured_model

    async def rewrite_to_spanish(
        self,
        question: str,
        *,
        history: str = "",
        force: bool = False,
    ) -> QueryRewriteResult:
        cleaned = question.strip()
        is_qu = detect_quechua_signal(cleaned)
        if not cleaned or (not force and not is_qu):
            return QueryRewriteResult(
                original_question=cleaned,
                spanish_query=cleaned,
                was_rewritten=False,
                detected_quechua=is_qu,
            )

        prompt = (
            f"{_REWRITE_PROMPT}\n\n"
            f"Historial reciente:\n{history.strip() or '(sin historial)'}\n\n"
            f"Consulta original del usuario:\n{cleaned}"
        )

        parsed_obj: SpanishQueryRewrite | None = None
        with stage_if_active("language_rewrite"):
            for attempt in range(2):
                try:
                    if attempt == 0:
                        resp = await self._get_structured_model().ainvoke(prompt)
                        self._record_usage(resp["raw"])
                        parsed_obj = SpanishQueryRewrite.model_validate(resp["parsed"])
                    else:
                        schema_json = json.dumps(
                            SpanishQueryRewrite.model_json_schema(), ensure_ascii=False
                        )
                        raw_msg = await self._model.ainvoke(
                            f"{prompt}\n\nDEVUELVE ÚNICAMENTE JSON VÁLIDO sin markdown:\n{schema_json}"
                        )
                        self._record_usage(raw_msg)
                        parsed_obj = parse_json_reply(raw_msg, SpanishQueryRewrite)
                    break
                except Exception as exc:
                    logger.warning("LanguageModeService rewrite attempt %d failed (%s)", attempt + 1, exc)

        if parsed_obj is None or not parsed_obj.spanish_query.strip():
            return QueryRewriteResult(
                original_question=cleaned,
                spanish_query=cleaned,
                was_rewritten=False,
                detected_quechua=is_qu,
                failed=True,
            )

        safe_spanish = verify_rewrite_preserves_tokens(cleaned, parsed_obj.spanish_query.strip())
        return QueryRewriteResult(
            original_question=cleaned,
            spanish_query=safe_spanish,
            was_rewritten=safe_spanish.lower() != cleaned.lower(),
            detected_quechua=bool(parsed_obj.detected_quechua or is_qu),
            needs_clarification=bool(parsed_obj.needs_clarification),
            clarification_message=parsed_obj.clarification_message.strip(),
        )

    def _record_usage(self, raw_message: Any) -> None:
        clock = current_clock.get()
        if clock is None or raw_message is None:
            return
        provider, model_name = infer_model_identity(self._model)
        input_tokens, output_tokens = extract_token_usage(raw_message)
        clock.record_usage(
            ModelUsage(
                stage="router",
                provider=provider,
                model=model_name,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        )
