from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade():
    op.execute(
        "alter table packs add column source_snapshot jsonb not null default '[]'"
    )
    op.execute(
        "alter table packs add column updated_at timestamptz not null default now()"
    )
    op.execute(
        "alter table pack_sections add column excerpts jsonb not null default '[]'"
    )
    op.execute("alter table flashcards add column excerpts jsonb not null default '[]'")


def downgrade():
    op.drop_column("flashcards", "excerpts")
    op.drop_column("pack_sections", "excerpts")
    op.drop_column("packs", "updated_at")
    op.drop_column("packs", "source_snapshot")
