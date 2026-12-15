from alembic import op

revision = "0011"
down_revision = "0010"


def upgrade():
    op.execute(
        "alter table document_versions add column attempts int not null default 0"
    )
    op.execute("alter table messages add column idempotency_key text")
    op.execute(
        """create unique index messages_idempotency_idx
        on messages(owner_id, conversation_id, idempotency_key)
        where idempotency_key is not null and role = 'assistant'"""
    )


def downgrade():
    op.execute("drop index if exists messages_idempotency_idx")
    op.execute("alter table messages drop column if exists idempotency_key")
    op.execute("alter table document_versions drop column if exists attempts")
