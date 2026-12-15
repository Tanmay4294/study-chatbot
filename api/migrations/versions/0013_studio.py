from alembic import op

revision = "0013"
down_revision = "0012"


def upgrade():
    op.execute("""create table site_builds(
        id uuid primary key default gen_random_uuid(), owner_id uuid not null references users,
        document_id uuid not null references documents, version_id uuid not null references document_versions,
        spec jsonb not null, status text not null check(status in ('building','ready','failed')),
        html text, error text, created_at timestamptz not null default now())""")
    op.execute(
        "create index site_builds_owner on site_builds(owner_id,created_at desc)"
    )


def downgrade():
    op.drop_table("site_builds")
