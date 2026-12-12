from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade():
    op.execute(
        "alter table questions add column marks int, add column template_question_id uuid"
    )
    op.execute("""create table doc_metadata(document_id uuid primary key references documents on delete cascade,
        owner_id uuid not null references users,title text,authors jsonb not null default '[]',year int,venue text,doi text)""")
    op.execute("""create table topics(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        collection_id uuid not null references collections on delete cascade,name text not null,unique(owner_id,collection_id,name))""")
    op.execute("""create table papers(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        collection_id uuid not null references collections on delete cascade,document_id uuid not null references documents,
        year int not null,unique(owner_id,collection_id,document_id,year))""")
    op.execute("""create table paper_questions(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        paper_id uuid not null references papers on delete cascade,topic_id uuid not null references topics on delete cascade,
        text text not null,marks int,chunk_id uuid not null references chunks on delete cascade,quote text not null,unique(paper_id,chunk_id,quote))""")
    op.execute("""create table syllabus_items(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        collection_id uuid not null references collections on delete cascade,topic text not null,status text not null default 'missing',
        evidence jsonb not null default '[]',user_override text,unique(owner_id,collection_id,topic))""")
    op.execute("""create table notes(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        target_type text not null,target_id text not null,body text not null,created_at timestamptz not null default now())""")
    op.execute("""create table bookmarks(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        target_type text not null,target_id text not null,created_at timestamptz not null default now(),unique(owner_id,target_type,target_id))""")
    op.execute("""create table action_items(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        text text not null,date_text text,due_date date,needs_review boolean not null,chunk_id uuid not null references chunks on delete cascade,
        quote text not null,created_at timestamptz not null default now())""")


def downgrade():
    for table in (
        "action_items",
        "bookmarks",
        "notes",
        "syllabus_items",
        "paper_questions",
        "papers",
        "topics",
        "doc_metadata",
    ):
        op.drop_table(table)
    op.drop_column("questions", "template_question_id")
    op.drop_column("questions", "marks")
