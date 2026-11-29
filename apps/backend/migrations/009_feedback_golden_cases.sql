-- Feature #3: User feedback intake and human-reviewed golden regression case queue.

create table if not exists rag.feedback_drafts (
    id bigint generated always as identity primary key,
    turn_id text not null unique,
    fingerprint text not null,
    report_count integer not null default 1 check (report_count >= 1),
    status text not null default 'draft' check (status in ('draft', 'approved', 'rejected')),
    reason_category text not null check (
        reason_category in (
            'wrong_source',
            'wrong_dosage',
            'missing_evidence',
            'unsafe_or_misleading',
            'other'
        )
    ),
    user_comment text not null default '',
    question text not null,
    redacted_question text not null,
    pii_redactions jsonb not null default '[]'::jsonb,
    observed_answer text not null,
    observed_citations jsonb not null default '[]'::jsonb,
    case_category text not null default 'standalone' check (
        case_category in ('standalone', 'followup', 'multi_medicine', 'out_of_domain')
    ),
    expected_refusal boolean not null default false,
    expected_sources jsonb not null default '[]'::jsonb,
    reference_answer text not null default '',
    rejection_reason text,
    dataset_split text not null default 'regression_feedback',
    promoted_case_id text unique,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    reviewed_at timestamptz
);

create index if not exists feedback_drafts_status_created_idx
    on rag.feedback_drafts (status, created_at desc);

create index if not exists feedback_drafts_fingerprint_status_idx
    on rag.feedback_drafts (fingerprint, status);

alter table rag.feedback_drafts enable row level security;
revoke all on rag.feedback_drafts from public, anon, authenticated;
revoke all on sequence rag.feedback_drafts_id_seq from public, anon, authenticated;
