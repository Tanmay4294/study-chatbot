import json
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
