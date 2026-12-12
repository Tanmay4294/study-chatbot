from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    for table in ("folders", "tags", "collections"):
        parent = (
            ", parent_id uuid references folders on delete set null"
            if table == "folders"
            else ""
        )
        op.execute(f"""create table {table} (id uuid primary key default gen_random_uuid(),
            owner_id uuid not null references users, name text not null {parent})""")
    op.execute("""create table documents (id uuid primary key default gen_random_uuid(),
        owner_id uuid not null references users, title text not null, filename text not null, mime text not null,
        folder_id uuid references folders on delete set null, current_version_id uuid,
        created_at timestamptz not null default now(), deleted_at timestamptz)""")
    op.execute("""create table document_versions (id uuid primary key default gen_random_uuid(),
        document_id uuid not null references documents, owner_id uuid not null references users,
        version_no int not null default 1, unique(document_id,version_no),
        status text not null check(status in ('queued','processing','failed','ready')),
        sha256 text not null, storage_path text not null, error text, embedding_model text, embedding_dim int,
        ocr_pages jsonb not null default '[]', created_at timestamptz not null default now(),
        updated_at timestamptz not null default now())""")
    op.execute(
        "alter table documents add foreign key(current_version_id) references document_versions"
    )
    op.execute("""create table chunks (id uuid primary key, owner_id uuid not null references users,
        document_id uuid not null references documents, version_id uuid not null references document_versions,
        ordinal int not null, unique(version_id,ordinal), locator jsonb not null, chapter text, section text,
        text text not null, embedding vector(384) not null,
        tsv tsvector generated always as (to_tsvector('english',text)) stored)""")
    op.execute("create index chunks_owner_idx on chunks(owner_id,document_id)")
    op.execute("create index chunks_tsv_idx on chunks using gin(tsv)")
    op.execute(
        "create index chunks_emb_idx on chunks using hnsw(embedding vector_cosine_ops)"
    )
    for table, field, target in (
        ("document_tags", "tag_id", "tags"),
        ("collection_documents", "collection_id", "collections"),
    ):
        op.execute(f"""create table {table} (document_id uuid references documents on delete cascade,
            {field} uuid references {target} on delete cascade, primary key(document_id,{field}))""")


def downgrade():
    for table in (
        "document_tags",
        "collection_documents",
        "chunks",
        "document_versions",
        "documents",
        "folders",
        "tags",
        "collections",
    ):
        op.execute(f"drop table {table} cascade")
