from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade():
    op.execute("""create table audio_jobs (
        id uuid primary key default gen_random_uuid(), owner_id uuid not null references users,
        title text not null, kind text not null, script jsonb not null,
        status text not null default 'queued', segments_total int not null, segments_done int not null default 0,
        ends jsonb not null default '[]', error text, created_at timestamptz not null default now())""")
    op.execute("create index audio_jobs_owner on audio_jobs(owner_id,created_at desc)")
    op.execute("""create table audio_segments (key text primary key, owner_id uuid not null references users,
        chars int not null, day date not null)""")
    op.execute("create index audio_segments_usage on audio_segments(owner_id,day)")


def downgrade():
    op.drop_table("audio_segments")
    op.drop_table("audio_jobs")
