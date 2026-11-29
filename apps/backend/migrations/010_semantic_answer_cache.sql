-- Feature #11: Provenance-aware exact + semantic answer cache with transactional invalidation.

create table if not exists rag.collection_revisions (
    collection text primary key,
    revision bigint not null default 1 check (revision >= 1),
    updated_at timestamptz not null default now()
);

insert into rag.collection_revisions (collection, revision)
values ('digemid', 1)
on conflict (collection) do nothing;

create table if not exists rag.answer_cache (
    id bigint generated always as identity primary key,
    collection text not null,
    pipeline_version text not null,
    collection_revision bigint not null,
    exact_key text not null,
    guard_hash text not null,
    normalized_question text not null,
    question_embedding extensions.vector(1024),
    answer_text text not null,
    citations_json jsonb not null default '[]'::jsonb,
    cited_doc_hashes text[] not null default '{}'::text[],
    hit_count integer not null default 0 check (hit_count >= 0),
    created_at timestamptz not null default now(),
    last_hit_at timestamptz,
    unique (collection, pipeline_version, collection_revision, exact_key)
);

create index if not exists answer_cache_scope_guard_idx
    on rag.answer_cache (collection, pipeline_version, collection_revision, guard_hash);

create index if not exists answer_cache_cited_docs_gin_idx
    on rag.answer_cache using gin (cited_doc_hashes);

alter table rag.collection_revisions enable row level security;
alter table rag.answer_cache enable row level security;

revoke all on rag.collection_revisions from public, anon, authenticated;
revoke all on rag.answer_cache from public, anon, authenticated;
revoke all on sequence rag.answer_cache_id_seq from public, anon, authenticated;
