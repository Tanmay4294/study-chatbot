from app.answers import ChatProvider, answer, parse_claims
from app.ingestion import chunks, encoding


def test_chunking_preserves_unicode_and_page_boundaries():
    rows = list(
        chunks(
            [
                {"page": 1, "text": "café résumé " * 300},
                {"page": 2, "text": "naïve façade " * 300},
            ],
            budget=100,
            overlap=20,
        )
    )
    assert {row["locator"]["page"] for row in rows} == {1, 2}
    assert all("\ufffd" not in row["text"] for row in rows)
    assert all(len(encoding().encode_ordinary(row["text"])) <= 100 for row in rows)


def test_claim_parser_handles_multi_citations_and_uncited_text():
    evidence = [
        dict(id="c1", title="One", locator={"page": 1}, text="First fact."),
        dict(id="c2", title="Two", locator={"page": 2}, text="Second fact."),
    ]
    claims = parse_claims(
        "Fig. 3 shows X [E1][E2]. Uncited sentence.\nNo marker", evidence
    )
    assert len(claims) == 3
    assert claims[0]["text"] == "Fig. 3 shows X."
    assert claims[0]["supported"] is True
    assert claims[0]["chunk_ids"] == ["c1", "c2"]
    assert [claim["supported"] for claim in claims[1:]] == [False, False]


def test_abstention_for_empty_low_score_or_refused_evidence():
    empty = answer(ChatProvider(), "Question?", [], 0)
    assert empty["abstained"] is True
    assert empty["claims"] == []

    evidence = [
        dict(
            id="c1",
            title="Notes",
            locator={"page": 1},
            text="Water boils at 100 degrees Celsius.",
        )
    ]
    assert answer(ChatProvider(), "Question?", [evidence[0] | {"score": 0.1}], 1.0)[
        "abstained"
    ] is True

    class Refusal:
        def complete(self, system, payload):
            return "INSUFFICIENT_EVIDENCE"

    assert answer(Refusal(), "Question?", evidence, 0)["abstained"] is True
