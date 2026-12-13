from alembic import op

revision = "0010"
down_revision = "0009"


def upgrade():
    op.execute("""alter table packs add column parent_id uuid references packs,
        add column root_id uuid references packs, add column current_revision_id uuid references packs,
        add column revision_no int not null default 1, add column model_version text not null default 'legacy-unknown'""")
    op.execute("update packs set current_revision_id=id where status='ready'")
    op.execute(
        "create unique index pack_successor on packs(parent_id) where parent_id is not null and status<>'failed'"
    )
    op.execute("""alter table pack_sections add column model_version text not null default 'legacy-unknown',
        add column generation_settings jsonb not null default '{}'""")
    op.execute("""create table section_deps(section_id uuid references pack_sections on delete cascade,
        chunk_fingerprint text not null, primary key(section_id,chunk_fingerprint))""")
    op.execute("""insert into section_deps select distinct s.id,encode(sha256(convert_to(u->>'text','UTF8')),'hex')
        from pack_sections s join packs p on p.id=s.pack_id cross join lateral jsonb_array_elements(p.source_snapshot) u
        where (u->>'id')::uuid=any(s.chunk_ids)""")
    op.execute("""create table section_refs(pack_id uuid references packs on delete cascade,section_id uuid references pack_sections,
        ordinal int not null,chunk_ids uuid[] not null,excerpts jsonb not null, primary key(pack_id,section_id))""")
    op.execute("""create view revision_sections as select id,pack_id,kind,ordinal,title,body,chunk_ids,excerpts from pack_sections
        union all select s.id,r.pack_id,s.kind,r.ordinal,s.title,s.body,r.chunk_ids,r.excerpts from section_refs r join pack_sections s on s.id=r.section_id""")
    op.execute("""create table chapter_outputs(pack_id uuid references packs on delete cascade,signature text not null,
        result jsonb not null, primary key(pack_id,signature))""")
    op.execute("""create table daily_usage(owner_id uuid references users,day date not null,kind text not null,amount bigint not null,
        primary key(owner_id,day,kind))""")
    op.execute("""create table comparisons(id uuid primary key default gen_random_uuid(),owner_id uuid not null references users,
        versions jsonb not null,result jsonb not null,created_at timestamptz not null default now())""")
    op.execute("""create table worker_metrics(kind text primary key,failures bigint not null default 0,
        runs bigint not null default 0,seconds double precision not null default 0)""")

    op.execute("""create function collect_job_metrics() returns trigger language plpgsql as $$
        declare elapsed double precision := 0;
        begin
        if new.status is distinct from old.status and new.status in ('failed','ready') then
            if tg_table_name='document_versions' then elapsed=extract(epoch from clock_timestamp()-old.updated_at); end if;
            insert into worker_metrics(kind,failures,runs,seconds) values(tg_table_name,(new.status='failed')::int,1,elapsed)
            on conflict(kind) do update set failures=worker_metrics.failures+excluded.failures,
            runs=worker_metrics.runs+1,seconds=worker_metrics.seconds+excluded.seconds;
        end if;
        return new; end $$""")
    op.execute(
        "insert into worker_metrics(kind) values('packs'),('document_versions'),('audio_jobs')"
    )
    for table in ("packs", "document_versions", "audio_jobs"):
        op.execute(
            f"create trigger measure_jobs after update of status on {table} for each row execute function collect_job_metrics()"
        )


def downgrade():
    op.execute("drop function collect_job_metrics() cascade")
    for table in ("worker_metrics", "comparisons", "daily_usage", "chapter_outputs"):
        op.drop_table(table)
    op.execute("drop view revision_sections")
    op.drop_table("section_refs")
    op.drop_table("section_deps")
    op.execute("alter table pack_sections drop model_version,drop generation_settings")
    op.execute(
        "alter table packs drop parent_id,drop root_id,drop current_revision_id,drop revision_no,drop model_version"
    )
