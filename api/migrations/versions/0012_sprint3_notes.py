from alembic import op

revision = "0012"
down_revision = "0011"


def upgrade():
    op.execute("alter table messages add column notes jsonb")
    op.execute("alter table pack_sections add column notes jsonb")
    op.execute(
        """create or replace view revision_sections as
        select id,pack_id,kind,ordinal,title,body,chunk_ids,excerpts,notes from pack_sections
        union all
        select s.id,r.pack_id,s.kind,r.ordinal,s.title,s.body,r.chunk_ids,r.excerpts,s.notes
        from section_refs r join pack_sections s on s.id=r.section_id"""
    )


def downgrade():
    op.execute("drop view if exists revision_sections")
    op.execute(
        """create view revision_sections as
        select id,pack_id,kind,ordinal,title,body,chunk_ids,excerpts from pack_sections
        union all
        select s.id,r.pack_id,s.kind,r.ordinal,s.title,s.body,r.chunk_ids,r.excerpts
        from section_refs r join pack_sections s on s.id=r.section_id"""
    )
    op.execute("alter table pack_sections drop column if exists notes")
    op.execute("alter table messages drop column if exists notes")
