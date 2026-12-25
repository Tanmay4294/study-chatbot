import json
from contextlib import nullcontext

import httpx
import pytest
from fastapi import HTTPException
from uuid import uuid4

from pydantic import SecretStr

from app.answers import stream_answer, stream_notes
from app.notes import NoteDoc, Point
from app.providers.llm import OpenAICompatibleLLM
from app.routers.visual import Edge, Graph, Node, render_diagram
from app.settings import settings
from app.sites import Content, Entry, SiteSpec, build_site


def test_remote_provider_streams_notes_diagram_and_site(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "llm_model", "gemini-flash-latest")
    monkeypatch.setattr(settings, "llm_api_key", SecretStr("test-provider-key"))
    evidence = [
        dict(
            id="chunk-1",
            title="Notes",
            locator={"page": 1},
            text="Water boils at 100 degrees Celsius at sea level.",
            score=2.0,
        )
    ]

    class StreamResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def raise_for_status(self):
            return None

        def iter_lines(self):
            return iter(
                [
                    'data: {"choices":[{"delta":{"content":"Water boils at "}}]}',
                    "",
                    'data: {"choices":[{"delta":{"content":"100 degrees Celsius [E1]."}}]}',
                    "data: [DONE]",
                ]
            )

    stream_calls = []

    def fake_stream(url, *, headers, json, timeout):
        stream_calls.append((url, headers, json))
        return StreamResponse()

    monkeypatch.setattr("app.providers.llm.llm_stream", fake_stream)
    events = list(stream_answer(OpenAICompatibleLLM(), "Boiling point?", evidence, 0.5))
    final = events[-1][1]
    assert final["abstained"] is False
    assert "100 degrees Celsius" in final["claims"][0]["text"]
    assert final["claims"][0]["chunk_ids"] == ["chunk-1"]
    assert stream_calls[0][0] == (
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    )
    assert stream_calls[0][1]["Authorization"] == "Bearer test-provider-key"
    assert stream_calls[0][2]["stream"] is True

    class CompleteResponse:
        is_success = True

        def raise_for_status(self):
            return None

        def json(self):
            note = NoteDoc(
                title="Boiling point",
                one_line=Point(
                    text="Water boils at 100 degrees Celsius.", evidence=[1]
                ),
                key_points=[
                    Point(text="Boiling happens at sea level.", evidence=[1])
                ],
            )
            return {
                "choices": [{"message": {"content": json.dumps(note.model_dump())}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 10},
            }

    complete_calls = []

    def fake_post(url, *, headers, json, timeout):
        complete_calls.append((url, headers, json))
        return CompleteResponse()

    monkeypatch.setattr("app.providers.llm.llm_post", fake_post)
    note_events = list(stream_notes(OpenAICompatibleLLM(), "Boiling point?", evidence, 0.5))
    notes = note_events[-1][1]["notes"]
    assert note_events[-1][1]["abstained"] is False
    assert notes["key_points"][0]["chunk_ids"] == ["chunk-1"]
    assert complete_calls[0][2]["response_format"] == {"type": "json_object"}

    chunk_id = uuid4()
    document_id = uuid4()
    chunks = [
        dict(
            id=chunk_id,
            document_id=document_id,
            title="Notes",
            text="Water boils at 100 degrees Celsius at sea level.",
            chapter=None,
            section=None,
        )
    ]
    graph = Graph(
        kind="mindmap",
        nodes=[Node(id="water", label="Water"), Node(id="boil", label="Boiling")],
        edges=[Edge(source="water", target="boil", label="boils at", chunk_id=chunk_id)],
    )
    monkeypatch.setattr(
        "app.routers.visual.structured", lambda *args, **kwargs: graph
    )
    monkeypatch.setattr(
        "app.routers.visual.to_svg", lambda validated: "<svg>Water to Boiling</svg>"
    )
    rendered, svg, outline = render_diagram(chunks, "mindmap", "Boiling")
    assert rendered.edges[0].chunk_id == chunk_id
    assert "Water" in svg and "Water → Boiling (boils at)" in outline

    monkeypatch.setattr(
        "app.sites.structured",
        lambda *args, **kwargs: Content(
            entries=[
                Entry(
                    section="notes",
                    front="Boiling point",
                    back="Water boils at 100 degrees Celsius.",
                    evidence=1,
                )
            ]
        ),
    )
    spec = SiteSpec(
        document_id=document_id, style="glass", sections=["notes", "diagram"]
    )
    html = build_site(spec, "Boiling", chunks)
    assert "Water boils at 100 degrees Celsius." in html
    assert "data:image/svg+xml;base64," in html

@pytest.mark.parametrize("status", [429, 503])
def test_unavailable_model_uses_only_selected_evidence(monkeypatch, status):
    from app.pack_generation import generate_unit
    from app.study import generate, grade

    monkeypatch.setattr(settings, "llm_provider", "gemini")
    rejected = httpx.Response(status, request=httpx.Request("POST", "https://example.test"))
    monkeypatch.setattr("app.providers.llm.llm_post", lambda *a, **kw: rejected)
    monkeypatch.setattr("app.providers.llm.llm_stream", lambda *a, **kw: nullcontext(rejected))
    uid = uuid4()
    row = dict(id=str(uid), title="Water", document_title="Water", locator={"page": 1},
               text="Water boils at one hundred degrees Celsius.", score=1)
    low = {**row, "score": 0, "id": str(uuid4())}
    provider = OpenAICompatibleLLM()
    final = list(stream_answer(provider, "When does water boil?", [low, row], 0.5))[-1][1]
    assert final["claims"][0]["chunk_ids"] == [str(uid)]
    notes = list(stream_notes(provider, "Water", [row], 0.5))[-1][1]["notes"]
    assert notes["key_points"][0]["chunk_ids"] == [str(uid)]
    assert generate_unit("Water", [row]).summary == row["text"]
    questions = generate([row], 10, "easy")
    assert questions and questions[0].chunk_ids == [uid]
    correct, feedback = grade(dict(kind="short", answer_key={"answer": "one hundred degrees"},
                                   rubric=["one hundred", "degrees"], excerpts=[row], chunk_ids=[uid]),
                              "one hundred degrees")
    assert correct and feedback["accuracy"] == 100


def test_notes_preserve_local_quota_error(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")

    def quota(*args, **kwargs):
        raise HTTPException(429, "Daily limit reached")

    monkeypatch.setattr("app.providers.llm.llm_post", quota)
    row = dict(id="1", title="Water", locator={}, text="Water boils at 100 degrees.", score=1)
    with pytest.raises(HTTPException) as error:
        list(stream_notes(OpenAICompatibleLLM(), "Water", [row], 0.5))
    assert error.value.status_code == 429

def test_outage_preserves_studio_and_audio_sources(monkeypatch):
    from types import SimpleNamespace
    from app.audio import podcast

    monkeypatch.setattr(settings, "llm_provider", "gemini")
    rejected = httpx.Response(503, request=httpx.Request("POST", "https://example.test"))
    monkeypatch.setattr("app.providers.llm.llm_post", lambda *a, **kw: rejected)
    chunk = dict(id=uuid4(), document_id=uuid4(), title="Water", chapter=None, section=None,
                 text="The observatory measures rainfall with a tipping bucket gauge.")
    spec = SiteSpec(document_id=chunk["document_id"], style="minimal", sections=["notes", "diagram"])
    html = build_site(spec, "Water", [chunk])
    assert "tipping bucket gauge" in html and "data:image/svg+xml;base64," in html
    turns = podcast("Water", [SimpleNamespace(**chunk)])
    assert turns[-1]["text"] == chunk["text"] and turns[-1]["chunk_ids"] == [str(chunk["id"])]
