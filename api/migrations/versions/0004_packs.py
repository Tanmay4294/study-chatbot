from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    op.execute("""create table packs (id uuid primary key default gen_random_uuid(), owner_id uuid not null references users,
        conversation_id uuid, collection_id uuid references collections on delete set null, title text not null,
        job_key text not null unique, status text not null check(status in ('queued','running','ready','failed')),
        settings jsonb not null, error text, created_at timestamptz not null default now(),
        foreign key(owner_id,conversation_id) references conversations(owner_id,id))""")
    op.execute("""create table pack_sections (id uuid primary key default gen_random_uuid(), pack_id uuid not null references packs on delete cascade,
        kind text not null, ordinal int not null, title text not null, body text not null, chunk_ids uuid[] not null,
        source_fingerprint text not null, prompt_version text not null, unique(pack_id,kind,ordinal))""")
    op.execute("""create table flashcards (id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        pack_id uuid not null references packs on delete cascade, question text not null, answer text not null,
        chunk_ids uuid[] not null, difficulty text not null, state text not null default 'new')""")


def downgrade():
    op.drop_table("flashcards")
    op.drop_table("pack_sections")
    op.drop_table("packs")
