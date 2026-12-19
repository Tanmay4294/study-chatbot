from sqlalchemy import text

from app.db import Session
from app.providers.embed import FakeEmbedder
from worker.reembed import reembed
from test_library import account, ready, upload


def test_reembed_updates_model_and_is_incremental():
    c, owner = account()
    doc = upload(c, "Reembed.txt", b"Flux is transfer per unit area.").json()[
        "document_id"
    ]
    ready(c, doc)
    with Session() as db:
        first = reembed(db, FakeEmbedder(), "fake-updated", owner=owner)
        assert first["versions"] == 1
        assert first["chunks"] >= 1
        model = db.scalar(
            text(
                "select embedding_model from document_versions where document_id=:d and owner_id=:o"
            ),
            {"d": doc, "o": owner},
        )
        assert model == "fake-updated"
        assert reembed(db, FakeEmbedder(), "fake-updated", owner=owner) == {
            "versions": 0,
            "chunks": 0,
        }
        assert reembed(db, FakeEmbedder(), "fake-updated", force=True, owner=owner)[
            "versions"
        ] == 1
