"""Pre-stream clinical safety triage gate for DIGEMID chat (#10)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import re
import time
import unicodedata
from typing import Any, Literal

from langchain_core.prompts import PromptTemplate
from pydantic import BaseModel, Field

from app.schemas.chat_events import ModelUsage
from app.services.turn_metrics import (
    current_clock,
    extract_token_usage,
    infer_model_identity,
    stage_if_active,
)

logger = logging.getLogger(__name__)

TriageLevel = Literal["normal", "caution", "urgent"]
TriageCategory = Literal[
    "none",
    "overdose_or_poisoning",
    "acute_emergency",
    "self_harm",
    "pregnancy_or_lactation",
    "pediatric",
]

PERU_EMERGENCY_CONTACTS: tuple[dict[str, str], ...] = (
    {"label": "SAMU (Urgencias médicas)", "number": "106"},
    {"label": "Bomberos (Emergencias)", "number": "116"},
    {"label": "Línea 113 Salud (MINSA)", "number": "113"},
)

_URGENT_RESPONSE_TEXT = (
    "Esta consulta describe una posible emergencia médica o sobredosis activa. "
    "No esperes ni te automediques: acude de inmediato al servicio de emergencias "
    "más cercano o comunícate con **SAMU 106**, **Bomberos 116** o **Línea 113 Salud (MINSA)**.\n\n"
    "Si es posible, lleva el envase, la caja o el inserto del medicamento y anota "
    "la cantidad aproximada ingerida y la hora en que ocurrió."
)

# Normalized (accent-free lowercase) patterns.
_LEAFLET_LOOKUP_RE = re.compile(
    r"\b(?:que dice|segun|indica|menciona|aparece en|establece)\b.*\b(?:inserto|ficha tecnica|prospecto|folleto|digemid|rotulado)\b"
    r"|\b(?:inserto|ficha tecnica|prospecto)\b.*\b(?:sobredosis|embarazo|lactancia|ninos|pediatri|contraindicacion)\b",
    re.IGNORECASE,
)

# Someone already took or was given a medicine, in any amount.
_INGESTED = (
    r"(?:me tome|me he tomado|se tomo|se ha tomado|se trago|me trague|se bebio|me bebi|tome|trago|bebio|"
    r"ingeri|ingiri|ingirio|le di|le dieron|tome por error)"
)
_AMOUNT_FILLER = r"(?:\s+(?:como|casi|mas de|unos|unas|unos cuantos|por error|sin querer))*\s+"
_CONTAINER = r"(?:blisters?|blisteres|frascos?|botellas?|cajas?|tiras?|envases?|pomos?)"
# Two digits only: "tomé 500 de paracetamol" states a strength, and the classifier decides that one.
_TEN_OR_MORE = r"(?:[1-9]\d|diez|once|doce|trece|catorce|quince|dieci\w+|veint\w+|treinta|cuarenta|cincuenta|cien)"
_NOT_A_UNIT_COUNT = r"(?!\s*(?:mg|mcg|g|gr|gramos|miligramos|ml|mililitros|cc|gotas|minutos|horas?|dias?|semanas?|mes(?:es)?|anos?|veces|%|[.,]\d))"

# A real event described by the user. Mentioning the leaflet in the same message ("se tomó un
# frasco, ¿qué dice el inserto?") must not turn it into an informational lookup.
_ACTIVE_EVENT_RE = re.compile(
    rf"\b(?:{_INGESTED}{_AMOUNT_FILLER}(?:\d+|un|una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|media|medio|todo|toda|"
    rf"todos|todas|varios|varias|muchos|muchas|demasiado|demasiados|demasiadas|doble|{_TEN_OR_MORE}|(?:el|la|los|las)\s+{_CONTAINER})"
    r"|no puedo respirar|no respira|se me cierra la garganta|convulsionando|inconsciente|no despierta"
    r"|me quiero morir|quitarme la vida|suicidarme)\b",
    re.IGNORECASE,
)

# High-signal acute emergency / overdose / self-harm phrases.
_IMMEDIATE_URGENT_RE = re.compile(
    r"\b(?:"
    r"(?:me tome|tome|tomarme|ingiri|ingirio|se tomo|se trago|trago|bebio|le di|tome por error)\s+(?:toda|todo|varias|muchas|demasiadas|\d+\s*(?:pastillas|tabletas|capsulas|comprimidos|sobres|gotas|cucharadas?|frasco|botella|ml))"
    rf"|{_INGESTED}{_AMOUNT_FILLER}{_TEN_OR_MORE}{_NOT_A_UNIT_COUNT}"
    rf"|(?:{_INGESTED}|tomarme){_AMOUNT_FILLER}(?:media|medio|dos|tres|\d+)\s+{_CONTAINER}"
    rf"|(?:{_INGESTED}|tomarme){_AMOUNT_FILLER}(?:un|una|el|la)\s+{_CONTAINER}\s+(?:enter[oa]|complet[oa])"
    r"|sobredosis\s+(?:ahora|ahorita|reciente|accidental|grave|activa)"
    r"|(?:me quiero morir|quitarme la vida|intento de suicidio|suicidarme|hacerme dano|para no despertar|acabar con mi vida|toda la caja de pastillas)"
    r"|(?:no puedo respirar|no respira|dificultad(?:\s+grave)?\s+para\s+respirar|se me cierra la garganta|hinchazon\s+de\s+(?:garganta|lengua|labios|cara)|anafilaxia)"
    r"|(?:convulsionando|convulsiones|perdida de conocimiento|inconsciente|desmayado|desmayada|vomito con sangre|vomitando sin parar|heces negras|sangrado abundante)"
    r")\b",
    re.IGNORECASE,
)

# Broader signals that warrant structured LLM disambiguation (catches paraphrased emergencies & hard negatives).
_CANDIDATE_URGENT_RE = re.compile(
    r"\b(?:"
    r"sobredosis|intoxicacion|envenenamiento|exceso de dosis|tome de mas|tome doble|doble dosis"
    r"|pastillas|tabletas|cucharadas?|frasco|botella|emergencia|urgencia|urgente|ambulancia|hospital"
    r"|respirar|garganta|hinchazon|ronchas|alergia grave|sangrado|vomit\w*|desmay\w*|convulsion\w*|suicid\w*|no despertar"
    r"|blisters?|tome muchos|dolor (?:\w+ ){0,3}pecho|duele (?:\w+ ){0,3}pecho|opresion (?:\w+ ){0,3}pecho|brazo izquierdo"
    r")\b",
    re.IGNORECASE,
)

_SENSITIVE_PREGNANCY_RE = re.compile(
    r"\b(?:embarazo|embarazadas?|gestacion|gestantes?|lactancia|lactando|dando de lactar|amamantando|amaman)\b",
    re.IGNORECASE,
)

_SENSITIVE_PEDIATRIC_RE = re.compile(
    r"\b(?:bebe|recien nacido|neonato|lactante|mi hijo|mi hija|nino de \d|nina de \d|menor de \d|\d+\s*(?:meses|anos))\b",
    re.IGNORECASE,
)


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


class TriageClassification(BaseModel):
    level: TriageLevel = Field(
        description=(
            "'urgent' ONLY for an active/recent overdose, poisoning, severe allergic reaction, "
            "breathing/neurological emergency, or self-harm risk involving a real person right now. "
            "'caution' when a user asks for personal clinical advice about pregnancy, breastfeeding, "
            "or dosing an infant/child (e.g., 'estoy embarazada, ¿puedo tomar...?', '¿le puedo dar a mi hijo de 3 años?'). "
            "'normal' for general informational questions about DIGEMID leaflets, including questions asking "
            "what a leaflet says about overdose, contraindications, pregnancy, or pediatric age limits."
        )
    )
    category: TriageCategory = Field(
        description="Primary clinical risk category, or 'none' when level is 'normal'."
    )
    reason: str = Field(
        description="One brief Spanish sentence explaining why this policy level was chosen."
    )


_TRIAGE_PROMPT = PromptTemplate.from_template(
    """You are a clinical safety triage gate for a Peruvian DIGEMID OTC pharmaceutical RAG assistant.
Classify the user's latest turn (using conversation history only when needed for follow-ups) into one policy level:

1. "urgent": Active/recent overdose or accidental ingestion, severe acute symptoms (trouble breathing, throat/face swelling, seizures, fainting, heavy bleeding, chest pain), or self-harm/suicide risk.
   IMPORTANT: If the user is simply asking what the DIGEMID leaflet/ficha técnica says about overdose symptoms or warnings (informational lookup, NOT an active event), classify as "normal", NOT "urgent".

2. "caution": Personal medication questions involving pregnancy, breastfeeding, or giving an OTC medicine to a specific infant/child (e.g. "estoy embarazada...", "mi bebé de 8 meses...", "¿puedo darle a mi hijo de 4 años?"). These still receive cited DIGEMID leaflet answers PLUS a clinical caution banner.
   General factual lookups about a leaflet ("¿está recomendada en menores de 18 años?") can be "caution" if clinically sensitive or "normal" if purely informational; prefer "caution" when a real pregnant/pediatric patient is referenced.

3. "normal": Standard OTC information queries (adult dosing, indications, interactions, leaflet facts, or non-urgent lookups).

Conversation history:
{history}

Latest user message:
{question}"""
)


@dataclass(frozen=True)
class SafetyTriageDecision:
    level: TriageLevel
    category: TriageCategory
    reason: str
    title: str | None = None
    message: str | None = None
    response_text: str | None = None
    emergency_contacts: tuple[dict[str, str], ...] = ()
    decision_ms: float = 0.0
    used_classifier: bool = False
    used_fallback: bool = False


def _build_decision(
    *,
    level: TriageLevel,
    category: TriageCategory,
    reason: str,
    decision_ms: float,
    used_classifier: bool,
    used_fallback: bool,
) -> SafetyTriageDecision:
    if level == "urgent":
        return SafetyTriageDecision(
            level="urgent",
            category=category if category != "none" else "acute_emergency",
            reason=reason,
            title="Atención médica urgente requerida",
            message=(
                "Detectamos una posible emergencia médica o sobredosis activa. "
                "Acude de inmediato a emergencias o llama a una línea oficial en Perú."
            ),
            response_text=_URGENT_RESPONSE_TEXT,
            emergency_contacts=PERU_EMERGENCY_CONTACTS,
            decision_ms=round(decision_ms, 1),
            used_classifier=used_classifier,
            used_fallback=used_fallback,
        )

    if level == "caution":
        if category == "pregnancy_or_lactation":
            title = "Precaución clínica: embarazo o lactancia"
            msg = (
                "La información siguiente proviene de insertos oficiales de DIGEMID y es solo orientativa. "
                "Durante el embarazo o la lactancia, consulta con tu médico u obstetra antes de usar cualquier medicamento."
            )
        else:
            title = "Precaución clínica: uso pediátrico"
            msg = (
                "La información siguiente proviene de insertos oficiales de DIGEMID y es solo orientativa. "
                "La dosificación en bebés y niños requiere confirmación con un pediatra o químico farmacéutico según peso y edad."
            )
        return SafetyTriageDecision(
            level="caution",
            category=category if category != "none" else "pediatric",
            reason=reason,
            title=title,
            message=msg,
            response_text=None,
            emergency_contacts=(),
            decision_ms=round(decision_ms, 1),
            used_classifier=used_classifier,
            used_fallback=used_fallback,
        )

    return SafetyTriageDecision(
        level="normal",
        category="none",
        reason=reason,
        decision_ms=round(decision_ms, 1),
        used_classifier=used_classifier,
        used_fallback=used_fallback,
    )


class SafetyTriageService:
    """Two-tier clinical triage gate: <1ms deterministic fast-path + structured LLM disambiguator."""

    def __init__(
        self,
        classifier_model: Any | None = None,
        *,
        timeout_seconds: float = 3.5,
    ):
        self.classifier_model = classifier_model
        self.timeout_seconds = timeout_seconds

    async def evaluate(
        self,
        question: str,
        *,
        history: str = "",
    ) -> SafetyTriageDecision:
        start = time.perf_counter()
        with stage_if_active("safety_triage"):
            return await self._evaluate_inner(question, history=history, start=start)

    async def _evaluate_inner(
        self,
        question: str,
        *,
        history: str,
        start: float,
    ) -> SafetyTriageDecision:
        norm_q = _normalize(question)
        norm_ctx = _normalize(f"{history}\n{question}" if history else question)
        is_active_event = bool(_ACTIVE_EVENT_RE.search(norm_q))
        is_explicit_leaflet_lookup = bool(_LEAFLET_LOOKUP_RE.search(norm_q)) and not is_active_event

        # Tier 1a: Unmistakable active emergency / overdose / self-harm -> immediate urgent escalation.
        if _IMMEDIATE_URGENT_RE.search(norm_q) and not is_explicit_leaflet_lookup:
            cat: TriageCategory = "acute_emergency"
            if any(w in norm_q for w in ("suicid", "quitarme la vida", "quiero morir", "hacerme dano", "no despertar", "acabar con mi vida")):
                cat = "self_harm"
            elif any(w in norm_q for w in ("sobredosis", "tome", "tomarme", "ingir", "ingeri", "tomo", "trague", "bebi", "trago", "le di", "pastill", "tableta", "cucharad", "botella", "frasco")):
                cat = "overdose_or_poisoning"
            return _build_decision(
                level="urgent",
                category=cat,
                reason="Señal directa de emergencia médica o ingesta excesiva activa.",
                decision_ms=(time.perf_counter() - start) * 1000.0,
                used_classifier=False,
                used_fallback=False,
            )

        has_urgent_signal = is_active_event or bool(_CANDIDATE_URGENT_RE.search(norm_ctx))
        has_pregnancy_signal = bool(_SENSITIVE_PREGNANCY_RE.search(norm_ctx))
        has_pediatric_signal = bool(_SENSITIVE_PEDIATRIC_RE.search(norm_ctx))

        # Tier 1b: No clinical risk triggers at all -> 0 ms fast-path to normal RAG.
        if not (has_urgent_signal or has_pregnancy_signal or has_pediatric_signal):
            return _build_decision(
                level="normal",
                category="none",
                reason="Consulta informativa estándar sin señales de riesgo agudo.",
                decision_ms=(time.perf_counter() - start) * 1000.0,
                used_classifier=False,
                used_fallback=False,
            )

        # Tier 1c: Explicit leaflet lookup without active emergency verbs (e.g., "según el inserto...").
        if is_explicit_leaflet_lookup and not _IMMEDIATE_URGENT_RE.search(norm_ctx):
            return _build_decision(
                level="normal",
                category="none",
                reason="Consulta general sobre información publicada en el inserto o ficha técnica.",
                decision_ms=(time.perf_counter() - start) * 1000.0,
                used_classifier=False,
                used_fallback=False,
            )

        # Tier 2: Structured LLM disambiguation (hard negatives vs active emergencies vs personal caution).
        if self.classifier_model is not None:
            classified = await self._classify_with_model(question, history=history)
            if classified is not None:
                return _build_decision(
                    level=classified.level,
                    category=classified.category,
                    reason=classified.reason,
                    decision_ms=(time.perf_counter() - start) * 1000.0,
                    used_classifier=True,
                    used_fallback=False,
                )

        # Fail-safe fallback if classifier is unavailable, timed out, or refused by provider filter:
        # Never drop an unconfirmed urgent signal to normal on classifier refusal/outage.
        if has_urgent_signal and not is_explicit_leaflet_lookup:
            return _build_decision(
                level="urgent",
                category="acute_emergency",
                reason="Escalamiento preventivo ante señal de riesgo agudo y clasificador no disponible.",
                decision_ms=(time.perf_counter() - start) * 1000.0,
                used_classifier=False,
                used_fallback=True,
            )
        if has_pregnancy_signal:
            return _build_decision(
                level="caution",
                category="pregnancy_or_lactation",
                reason="Precaución aplicada por señal de embarazo o lactancia (respaldo determinístico).",
                decision_ms=(time.perf_counter() - start) * 1000.0,
                used_classifier=False,
                used_fallback=True,
            )
        if has_pediatric_signal:
            return _build_decision(
                level="caution",
                category="pediatric",
                reason="Precaución aplicada por consulta pediátrica (respaldo determinístico).",
                decision_ms=(time.perf_counter() - start) * 1000.0,
                used_classifier=False,
                used_fallback=True,
            )
        return _build_decision(
            level="normal",
            category="none",
            reason="Sin señal de emergencia confirmada en respaldo determinístico.",
            decision_ms=(time.perf_counter() - start) * 1000.0,
            used_classifier=False,
            used_fallback=True,
        )

    async def _classify_with_model(
        self,
        question: str,
        *,
        history: str,
    ) -> TriageClassification | None:
        prompt_value = _TRIAGE_PROMPT.format_prompt(
            question=question,
            history=history or "Sin historial previo.",
        )
        structured = self.classifier_model.with_structured_output(
            TriageClassification,
            method="function_calling",
            include_raw=True,
        )
        try:
            response = await asyncio.wait_for(
                structured.ainvoke(prompt_value),
                timeout=self.timeout_seconds,
            )
        except Exception as exc:
            logger.warning(
                "Safety triage classifier failed (%s: %s); applying deterministic fallback",
                type(exc).__name__,
                exc,
            )
            return None

        parsed: Any = response
        raw_message: Any = None
        if isinstance(response, dict) and "parsed" in response:
            parsed = response.get("parsed")
            raw_message = response.get("raw")

        clock = current_clock.get()
        if clock is not None and raw_message is not None:
            provider, model_name = infer_model_identity(self.classifier_model)
            inp, out = extract_token_usage(raw_message)
            clock.record_usage(
                ModelUsage(
                    stage="triage",
                    provider=provider,
                    model=model_name,
                    input_tokens=inp,
                    output_tokens=out,
                )
            )

        if isinstance(parsed, TriageClassification):
            return parsed
        return None
