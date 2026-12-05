CREATE TABLE import_identities (
    id TEXT PRIMARY KEY,
    transaction_id TEXT NOT NULL REFERENCES transactions(id),
    platform TEXT NOT NULL,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    platform_id TEXT NOT NULL,
    merchant_id TEXT NOT NULL,
    occurred_at INTEGER NOT NULL,
    amount INTEGER NOT NULL,
    direction TEXT NOT NULL,
    created_seq INTEGER REFERENCES operations(seq),
    modified_seq INTEGER REFERENCES operations(seq)
);
CREATE INDEX import_identity_tuple ON import_identities(occurred_at, amount, direction);
CREATE INDEX import_identity_platform ON import_identities(platform, account_id, platform_id) WHERE platform_id<>'';
CREATE INDEX import_identity_merchant ON import_identities(platform, account_id, merchant_id) WHERE merchant_id<>'';
CREATE INDEX import_identity_owner ON import_identities(transaction_id);
