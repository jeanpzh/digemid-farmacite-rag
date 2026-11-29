-- Feature #5: Versioned structured per-medicine cards with page-level provenance and review workflow.

create table if not exists rag.medicine_cards (
    id bigint generated always as identity primary key,
    collection text not null default 'digemid',
    document_id bigint not null references rag.documents(id) on delete cascade,
    doc_hash text not null,
    filename text not null,
    product_key text not null,
    display_name text not null,
    active_ingredient text not null,
    secondary_ingredients jsonb not null default '[]'::jsonb,
    formulation text not null default '',
    strength text not null default '',
    is_combination boolean not null default false,
    status text not null default 'draft' check (status in ('draft', 'reviewed', 'stale')),
    extractor_version text not null default 'bedrock-medicine-card-v1',
    reviewed_by text,
    reviewed_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (collection, document_id)
);

create table if not exists rag.medicine_card_fields (
    id bigint generated always as identity primary key,
    card_id bigint not null references rag.medicine_cards(id) on delete cascade,
    field_type text not null check (
        field_type in (
            'active_ingredient',
            'max_daily_dose',
            'contraindications',
            'pregnancy',
            'interactions',
            'dosage'
        )
    ),
    population text not null default 'general' check (
        population in ('general', 'adultos', 'pediatrico', 'embarazo', 'lactancia', 'adulto_mayor')
    ),
    status text not null default 'candidate' check (
        status in ('candidate', 'reviewed', 'missing', 'conflicting', 'stale')
    ),
    value_text text,
    numeric_value numeric,
    unit text,
    qualifier text,
    source_document_id bigint not null references rag.documents(id) on delete cascade,
    source_doc_hash text not null,
    source_filename text not null,
    source_page integer not null check (source_page >= 1),
    source_chunk_id text,
    source_excerpt text not null,
    reviewer_note text,
    reviewed_by text,
    reviewed_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (card_id, field_type, population)
);

create index if not exists medicine_cards_lookup_idx
    on rag.medicine_cards (collection, status, active_ingredient);

create index if not exists medicine_cards_doc_hash_idx
    on rag.medicine_cards (collection, doc_hash);

create index if not exists medicine_card_fields_lookup_idx
    on rag.medicine_card_fields (card_id, field_type, status);

alter table rag.medicine_cards enable row level security;
alter table rag.medicine_card_fields enable row level security;

revoke all on rag.medicine_cards from public, anon, authenticated;
revoke all on rag.medicine_card_fields from public, anon, authenticated;
revoke all on sequence rag.medicine_cards_id_seq from public, anon, authenticated;
revoke all on sequence rag.medicine_card_fields_id_seq from public, anon, authenticated;
