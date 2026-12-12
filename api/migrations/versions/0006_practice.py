from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade():
    op.execute("""create table quizzes(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        pack_id uuid not null references packs, title text not null, requested_count int not null, shortfall text,
        created_at timestamptz not null default now(), unique(id,owner_id))""")
    op.execute("""create table questions(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        quiz_id uuid not null, kind text not null, difficulty text not null, topic text not null, prompt text not null,
        options jsonb not null, answer_key jsonb not null, rubric jsonb not null, chunk_ids uuid[] not null, excerpts jsonb not null,
        foreign key(quiz_id,owner_id) references quizzes(id,owner_id) on delete cascade, unique(id,quiz_id))""")
    op.execute("""create table attempts(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        quiz_id uuid not null, started_at timestamptz not null default now(),deadline_at timestamptz not null,
        submitted_at timestamptz, score int, submission_id uuid unique,
        foreign key(quiz_id,owner_id) references quizzes(id,owner_id), unique(id,quiz_id))""")
    op.execute("""create table attempt_answers(attempt_id uuid not null,quiz_id uuid not null,question_id uuid not null,
        response text not null,correct boolean not null,feedback jsonb not null, primary key(attempt_id,question_id),
        foreign key(attempt_id,quiz_id) references attempts(id,quiz_id), foreign key(question_id,quiz_id) references questions(id,quiz_id))""")
    op.execute("""create table card_state(card_id uuid primary key references flashcards on delete cascade, owner_id uuid not null references users,
        due_at timestamptz not null default now(),interval_days int not null default 0,ease double precision not null default 2.5,last_rating text)""")
    op.execute("""create table review_events(submission_id uuid primary key,card_id uuid not null references flashcards on delete cascade,
        owner_id uuid not null references users,rating text not null,reviewed_at timestamptz not null,due_at timestamptz not null)""")


def downgrade():
    for name in (
        "review_events",
        "card_state",
        "attempt_answers",
        "attempts",
        "questions",
        "quizzes",
    ):
        op.drop_table(name)
