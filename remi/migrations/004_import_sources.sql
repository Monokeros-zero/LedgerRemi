CREATE TABLE transaction_sources (
    id TEXT PRIMARY KEY,
    transaction_id TEXT NOT NULL REFERENCES transactions(id),
    batch_id TEXT NOT NULL REFERENCES import_batches(id),
    platform TEXT NOT NULL,
    source_file TEXT NOT NULL,
    source_line INTEGER NOT NULL,
    mapped_fields TEXT NOT NULL,
    unmatched_info TEXT NOT NULL,
    created_seq INTEGER REFERENCES operations(seq),
    modified_seq INTEGER REFERENCES operations(seq)
);
CREATE INDEX transaction_sources_owner ON transaction_sources(transaction_id, created_seq);
CREATE INDEX transaction_merge_source ON transactions(merged_into) WHERE merged_into IS NOT NULL;
