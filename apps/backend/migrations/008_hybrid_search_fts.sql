-- Hybrid search support: Spanish full-text search + normalized literal search
-- for strengths, salts, units, and regulatory/registration identifiers.

CREATE OR REPLACE FUNCTION rag.normalize_literal_text(raw text)
RETURNS text
LANGUAGE sql
IMMUTABLE
PARALLEL SAFE
AS $$
    SELECT trim(
        regexp_replace(
            regexp_replace(
                regexp_replace(
                    regexp_replace(
                        regexp_replace(
                            translate(lower(coalesce(raw, '')), 'áéíóúü', 'aeiouu'),
                            '[_]+',
                            ' ',
                            'g'
                        ),
                        '(\d),(\d)',
                        '\1.\2',
                        'g'
                    ),
                    '([a-z])(\d)',
                    '\1 \2',
                    'g'
                ),
                '(\d)(mg|mcg|g|ml|l)(?![a-z])',
                '\1 \2',
                'g'
            ),
            '\s+',
            ' ',
            'g'
        )
    );
$$;

ALTER TABLE rag.langchain_embeddings
    ADD COLUMN IF NOT EXISTS content_tsv tsvector GENERATED ALWAYS AS (
        setweight(
            to_tsvector(
                'spanish',
                rag.normalize_literal_text(
                    regexp_replace(coalesce(langchain_metadata->>'filename', ''), '\.pdf$', '', 'i')
                )
            ),
            'A'
        )
        ||
        setweight(
            to_tsvector('spanish', rag.normalize_literal_text(content)),
            'B'
        )
    ) STORED;

ALTER TABLE rag.langchain_embeddings
    ADD COLUMN IF NOT EXISTS literal_text text GENERATED ALWAYS AS (
        rag.normalize_literal_text(
            regexp_replace(coalesce(langchain_metadata->>'filename', ''), '\.pdf$', '', 'i')
            || ' '
            || content
        )
    ) STORED;

CREATE INDEX IF NOT EXISTS langchain_embeddings_content_tsv_gin_idx
    ON rag.langchain_embeddings
    USING gin (content_tsv);

CREATE INDEX IF NOT EXISTS langchain_embeddings_literal_trgm_gin_idx
    ON rag.langchain_embeddings
    USING gin (literal_text public.gin_trgm_ops);
