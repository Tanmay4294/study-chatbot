from unittest.mock import patch
from uuid import uuid4
import pytest
from app.settings import settings
from app.sites import Content, Entry, SiteSpec, build_site
from test_library import account, upload, ready


def test_model_content_is_text(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    entry = Entry(
        section="notes",
        front="A literal tag",
        back="<script>example</script>",
        evidence=1,
    )
    spec = SiteSpec(document_id=uuid4(), style="glass", sections=["notes"])

    def render():
        with patch("app.sites.structured", return_value=Content(entries=[entry])):
            return build_site(spec, "Title", [{"text": "Example"}])

    html = render()
    assert "&lt;script&gt;example&lt;/script&gt;" in html
    assert "<script>" not in html
    entry.back = "Reference: https://example.org"
    with pytest.raises(ValueError, match="external URL"):
        render()


def test_site_build_isolation_and_limits(monkeypatch):
    client, _ = account()
    other, _ = account()
    doc = upload(
        client, "Source.txt", b"Flux is transfer per unit area. F = ma."
    ).json()["document_id"]
    ready(client, doc)
    spec = {
        "document_id": doc,
        "style": "notebook",
        "sections": ["notes", "diagram", "formulas"],
    }
    monkeypatch.setattr(settings, "daily_site_builds", 1)
    assert other.post("/sites", json=spec).status_code == 404
    response = client.post("/sites", json=spec)
    assert response.status_code == 201, response.text
    url = "/sites/" + response.json()["id"] + "/html"
    page = client.get(url)
    assert (
        '<section id="quiz">' not in page.text
        and "data:image/svg+xml;base64," in page.text
    )
    assert "sandbox allow-scripts" in page.headers["content-security-policy"]
    assert (
        client.get(url + "?download=true")
        .headers["content-disposition"]
        .startswith("attachment")
    )
    assert other.get(url).status_code == 404 and other.get("/sites").json() == []
    assert client.post("/sites", json=spec).status_code == 429
    assert [j["status"] for j in client.get("/sites").json()] == ["ready"]
