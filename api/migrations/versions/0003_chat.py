from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    op.execute("""create table conversations(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
      title text not null, selected_document_ids uuid[] not null, created_at timestamptz default now(), unique(owner_id,id))""")
    op.execute("""create table messages(id bigint generated always as identity primary key, conversation_id uuid not null,
      owner_id uuid not null, role text not null check(role in ('user','assistant')), content text not null,
      claims jsonb not null default '[]', debug jsonb not null default '{}',created_at timestamptz default now(),
      foreign key(owner_id,conversation_id) references conversations(owner_id,id) on delete cascade)""")
    op.execute("create index messages_history on messages(owner_id,conversation_id,id)")


def downgrade():
    op.drop_table("messages")
    op.drop_table("conversations")
