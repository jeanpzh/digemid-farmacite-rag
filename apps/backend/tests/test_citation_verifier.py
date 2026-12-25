"""Unit tests for claim-level citation verification (#1)."""

import asyncio

from app.services.citation_verifier import (
    CitationPassage,
    CitationVerifier,
    _BatchJudgeOutput,
    _JudgeItem,
    _strip_citations,
    extract_claim_spans,
)


def test_extract_claim_spans_preserves_offsets_and_handles_spanish_abbreviations():
    answer = (
        "El diclofenaco sódico 10 mg/g (p. ej. gel tópico) se aplica 3 a 4 veces al día [S1]. "
        "La dosis máxima es de 11.6 mg/g en dietilamina [S2]."
    )
    spans = extract_claim_spans(answer)

    assert len(spans) == 2
    assert spans[0].cited_labels == ["S1"]
    assert spans[1].cited_labels == ["S2"]
    assert answer[spans[0].start : spans[0].end] == spans[0].text
    assert answer[spans[1].start : spans[1].end] == spans[1].text


def test_deterministic_flags_missing_and_unknown_citations_without_calling_judge():
    class FailingJudge:
        def with_structured_output(self, *args, **kwargs):
            raise AssertionError("Judge should not be called when no claims have valid labels")

    passages = [
        CitationPassage(
            label="S1",
            chunk_id="chunk-1",
            filename="DICLOFENACO_SODICO_Gel.pdf",
            page=1,
            excerpt="Dosis máxima diaria 16 g de gel.",
        )
    ]
    verifier = CitationVerifier(judge_model=FailingJudge(), judge_model_name="fake-judge")

    report = asyncio.run(
        verifier.verify(
            question="¿Cuál es la dosis máxima?",
            answer=(
                "La dosis máxima diaria de diclofenaco es 16 g de gel. "
                "Está contraindicado en embarazadas en el tercer trimestre [S9]."
            ),
            citations=passages,
        )
    )

    assert [c.verdict for c in report.claims] == ["missing_citation", "unknown_citation"]
    assert report.missing_citation_count == 1
    assert report.unknown_citation_count == 1
    assert report.flagged_count == 2
    assert report.attribution_precision == 0.0
    assert report.claims[0].suggested_label == "S1"


def test_wrong_page_isolation_passes_only_cited_passage_and_suggests_real_page():
    captured_prompts: list[str] = []

    class FakeJudge:
        def with_structured_output(self, schema, **kwargs):
            assert kwargs.get("method") == "function_calling"

            class Runner:
                async def ainvoke(self, prompt_value):
                    prompt_text = prompt_value.to_string()
                    captured_prompts.append(prompt_text)
                    # Verify S1 (the real dosage passage) was NOT leaked into the S2-cited claim!
                    assert "16 g de gel" not in prompt_text.split("Cited passage(s):")[1]
                    return _BatchJudgeOutput(
                        verdicts=[
                            _JudgeItem(
                                index=1,
                                verdict="insufficient_evidence",
                                reason="La página citada [S2] solo trata sobre contraindicaciones y no menciona la dosis máxima.",
                            )
                        ]
                    )

            return Runner()

    passages = [
        CitationPassage(
            label="S1",
            chunk_id="diclo-p1",
            filename="DICLOFENACO_SODICO_Gel.pdf",
            page=1,
            excerpt="Posología: La dosis máxima diaria total de diclofenaco sódico es de 16 g de gel al día.",
        ),
        CitationPassage(
            label="S2",
            chunk_id="diclo-p2",
            filename="DICLOFENACO_SODICO_Gel.pdf",
            page=2,
            excerpt="Contraindicaciones: Hipersensibilidad al principio activo o heridas abiertas.",
        ),
    ]
    verifier = CitationVerifier(judge_model=FakeJudge(), judge_model_name="nova-2-lite")

    report = asyncio.run(
        verifier.verify(
            question="¿Cuál es la dosis máxima de diclofenaco sódico gel?",
            answer="La dosis máxima diaria de diclofenaco sódico gel es de 16 g de gel al día [S2].",
            citations=passages,
        )
    )

    assert len(report.claims) == 1
    claim = report.claims[0]
    assert claim.verdict == "insufficient_evidence"
    assert claim.resolved_chunk_ids == ["diclo-p2"]
    assert claim.suggested_label == "S1"
    assert report.flagged_count == 1
    assert report.attribution_precision == 0.0


def test_judge_failure_marks_claims_explicitly_unchecked():
    class BrokenJudge:
        def with_structured_output(self, schema, **kwargs):
            class Runner:
                async def ainvoke(self, prompt_value):
                    raise RuntimeError("Bedrock unavailable")

            return Runner()

    passages = [
        CitationPassage(
            label="S1",
            chunk_id="c1",
            filename="AMBROXOL 30.pdf",
            page=1,
            excerpt="Ambroxol 30 mg/5 mL reduce la viscosidad del moco.",
        )
    ]
    verifier = CitationVerifier(judge_model=BrokenJudge(), judge_model_name="nova-2-lite")

    report = asyncio.run(
        verifier.verify(
            question="¿Para qué sirve ambroxol?",
            answer="Ambroxol 30 mg/5 mL reduce la viscosidad de las secreciones mucosas [S1].",
            citations=passages,
        )
    )

    assert len(report.claims) == 1
    assert report.claims[0].verdict == "unchecked"
    assert report.unchecked_count == 1
    assert report.flagged_count == 0
    assert report.attribution_precision is None


def test_extract_claim_spans_ignores_bold_titles_that_carry_no_claim():
    card = "**Paracetamol 500 mg Tableta — Dosis máxima diaria (adultos):**\nNo se excederá de 3 g en 24 horas [S1]"
    assert [c.text for c in extract_claim_spans(card)] == ["No se excederá de 3 g en 24 horas [S1]"]

    comparison = "Comparación verificada: **Paracetamol 500 mg** vs **Ibuprofeno 200 mg**.\n\nDosis máxima diaria: 3 g [S1]."
    assert [c.text for c in extract_claim_spans(comparison)] == ["Dosis máxima diaria: 3 g [S1]."]


def test_claim_text_leaves_no_gap_where_a_citation_was() -> None:
    answer = "Puede causar náuseas [S1], vómitos [S2] y sueño intenso [S1][S3]."

    assert _strip_citations(answer) == "Puede causar náuseas, vómitos y sueño intenso."
