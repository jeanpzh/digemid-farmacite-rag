import re

import pytest

from app.services.critical_facts import CriticalFact, check_critical_facts
from app.services.golden_evaluation import load_cases

CASES = {case["case_id"]: case for case in load_cases()}
IBUPROFENO_WRONG_PRODUCT = (
    "La posología es tomar una tableta hasta un máximo de tres veces al día. "
    "El intervalo mínimo entre dosis debe ser de al menos seis horas [S1][S2]."
)


def _facts(case_id: str) -> list[CriticalFact]:
    return [CriticalFact.model_validate(fact) for fact in CASES[case_id].get("critical_facts", [])]


def test_answerable_golden_cases_declare_critical_facts():
    for case in CASES.values():
        assert bool(case.get("critical_facts")) is not case["expected_refusal"], case["case_id"]


@pytest.mark.parametrize("case_id", [key for key, case in CASES.items() if case.get("critical_facts")])
def test_reference_answers_satisfy_their_own_critical_facts(case_id):
    result = check_critical_facts(CASES[case_id]["reference_answer"], _facts(case_id))
    assert result.missing == []


def test_interval_taken_from_the_combination_leaflet_fails():
    result = check_critical_facts(
        IBUPROFENO_WRONG_PRODUCT, _facts("ibuprofeno-200-posologia-intervalos")
    )
    assert result.passed is False
    assert "Intervalo: 4 horas entre dosis de 200 mg" in result.missing


@pytest.mark.parametrize(
    ("case_id", "answer"),
    [
        ("ambroxol-30-indicaciones-administracion", "Consulte si no mejora después de 15 días."),
        ("followup-diclofenaco-dosis-maxima", "La dosis máxima es de 116 g al día."),
        ("terbinafina-crema-uso-pediatria", "Se recomienda en menores de 18 años."),
    ],
)
def test_altered_values_do_not_match(case_id, answer):
    assert check_critical_facts(answer, _facts(case_id)).passed is False


@pytest.mark.parametrize(
    ("answer", "passed"),
    [
        ("Cada 4 horas para la dosis de 200 mg y 6 horas para la dosis de 400 mg", True),
        ("200 mg: cada 4 horas; 400 mg: cada 6 horas", True),
        ("6 horas entre dosis de 200 mg y 4 horas entre dosis de 400 mg", False),
        ("200 mg: cada 6 horas; 400 mg: cada 4 horas", False),
        ("El intervalo entre dosis de 200 mg debe ser de cuatro horas", False),
    ],
)
def test_each_ibuprofeno_interval_is_tied_to_its_dose(answer, passed):
    facts = _facts("ibuprofeno-200-posologia-intervalos")
    assert check_critical_facts(f"Hasta 3 veces al día. {answer}.", facts).passed is passed


def test_formatting_and_citations_do_not_hide_a_fact():
    facts = [CriticalFact(label="dosis", pattern=r"\b1 ?- ?4 ?g\b")]
    assert check_critical_facts("Aplicar **1–4 g** [S1] de gel", facts).passed is True


def test_cases_without_facts_are_not_scored():
    assert check_critical_facts("cualquier respuesta", []) is None


def test_patterns_are_written_for_normalized_text():
    for case in CASES.values():
        for fact in case.get("critical_facts", []):
            re.compile(fact["pattern"])
            assert not re.search(r"[áéíóúñ]", fact["pattern"]), fact["label"]
