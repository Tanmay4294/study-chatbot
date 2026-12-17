from alembic import op

revision = "0014"
down_revision = "0013"


def upgrade():
    op.execute(
        """create table revoked_sessions (
        jti text primary key,
        expires_at timestamptz not null,
        revoked_at timestamptz not null default now())"""
    )
    op.execute(
        "create index revoked_sessions_expires_idx on revoked_sessions(expires_at)"
    )


def downgrade():
    op.execute("drop table if exists revoked_sessions")
