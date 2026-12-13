from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade():
    op.execute(
        "alter table document_versions drop constraint document_versions_status_check"
    )
    op.execute(
        "alter table document_versions add constraint document_versions_status_check check(status in ('queued','processing','ready','failed','needs_review'))"
    )
    op.execute(
        "alter table document_versions add column ocr_confirmed boolean not null default false"
    )
    op.execute("""create table ocr_pages(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        version_id uuid not null references document_versions on delete cascade, page int not null, image bytea not null,
        width real not null,height real not null, unique(version_id,page))""")
    op.execute("""create table ocr_words(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        page_id uuid not null references ocr_pages on delete cascade, ordinal int not null, original text not null,
        corrected text, bbox jsonb not null, image_bbox jsonb not null, confidence real not null check(confidence between 0 and 1), unique(page_id,ordinal))""")
    op.execute("""create table diagrams(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        collection_id uuid not null references collections on delete cascade,pack_id uuid references packs on delete set null,
        title text not null,kind text not null, graph jsonb not null, svg text not null, outline text not null, created_at timestamptz not null default now())""")
    op.execute("""create table concepts(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        collection_id uuid not null references collections on delete cascade, key text not null,label text not null,
        aliases jsonb not null default '[]',unique(owner_id,collection_id,key))""")
    op.execute("""create table concept_edges(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        collection_id uuid not null references collections on delete cascade,source_id uuid not null references concepts,
        target_id uuid not null references concepts, relation text not null,chunk_id uuid not null references chunks on delete cascade,
        unique(owner_id,collection_id,source_id,target_id,relation,chunk_id),check(source_id<>target_id))""")
    op.execute("""create table concept_merges(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        collection_id uuid not null references collections on delete cascade, keep_id uuid not null, snapshot jsonb not null,
        undone_at timestamptz,created_at timestamptz not null default now())""")


def downgrade():
    for name in (
        "concept_merges",
        "concept_edges",
        "concepts",
        "diagrams",
        "ocr_words",
        "ocr_pages",
    ):
        op.drop_table(name)
    op.drop_column("document_versions", "ocr_confirmed")
    op.execute(
        "update document_versions set status='failed' where status='needs_review'"
    )
    op.execute(
        "alter table document_versions drop constraint document_versions_status_check"
    )
    op.execute(
        "alter table document_versions add constraint document_versions_status_check check(status in ('queued','processing','ready','failed'))"
    )
