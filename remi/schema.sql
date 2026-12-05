PRAGMA foreign_keys = ON;
PRAGMA user_version = 1;
CREATE TABLE owner (id INTEGER PRIMARY KEY CHECK (id = 1), username TEXT NOT NULL);
CREATE TABLE ledger (id INTEGER PRIMARY KEY CHECK (id = 1), owner_id INTEGER NOT NULL REFERENCES owner(id), device_id TEXT NOT NULL);
CREATE TABLE operations (
    seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, device_id TEXT NOT NULL,
    entity TEXT NOT NULL, target_id TEXT NOT NULL, action TEXT NOT NULL,
    changes TEXT NOT NULL, created_at INTEGER NOT NULL
);
CREATE TABLE accounts (
    id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, type TEXT NOT NULL,
    opening INTEGER NOT NULL, created_seq INTEGER REFERENCES operations(seq), modified_seq INTEGER REFERENCES operations(seq)
);
CREATE TABLE categories (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, parent_id TEXT REFERENCES categories(id), direction TEXT NOT NULL,
    division TEXT NOT NULL, months INTEGER NOT NULL DEFAULT 0,
    created_seq INTEGER REFERENCES operations(seq), modified_seq INTEGER REFERENCES operations(seq)
);
CREATE UNIQUE INDEX category_name ON categories(direction, coalesce(parent_id, ''), name);
CREATE TABLE rules (
    id TEXT PRIMARY KEY, pattern TEXT NOT NULL, mode TEXT NOT NULL, priority INTEGER NOT NULL,
    category_id TEXT REFERENCES categories(id), division TEXT, months INTEGER,
    created_seq INTEGER REFERENCES operations(seq), modified_seq INTEGER REFERENCES operations(seq)
);
CREATE TABLE budgets (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, period TEXT NOT NULL, amount INTEGER NOT NULL CHECK (amount > 0),
    start_date TEXT NOT NULL, end_date TEXT, category_ids TEXT NOT NULL, divisions TEXT NOT NULL, account_ids TEXT NOT NULL,
    carry INTEGER NOT NULL, enabled INTEGER NOT NULL,
    created_seq INTEGER REFERENCES operations(seq), modified_seq INTEGER REFERENCES operations(seq)
);
CREATE TABLE import_batches (
    id TEXT PRIMARY KEY, platform TEXT NOT NULL, source_file TEXT NOT NULL, report TEXT NOT NULL,
    created_seq INTEGER REFERENCES operations(seq), modified_seq INTEGER REFERENCES operations(seq)
);
CREATE TABLE transactions (
    id TEXT PRIMARY KEY, direction TEXT NOT NULL CHECK(direction IN ('expense','income','transfer')),
    amount INTEGER NOT NULL CHECK(amount > 0), occurred_at INTEGER NOT NULL, timezone_offset INTEGER NOT NULL,
    account_id TEXT NOT NULL REFERENCES accounts(id), category_id TEXT REFERENCES categories(id), division TEXT,
    merchant TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', platform TEXT NOT NULL DEFAULT 'manual',
    platform_id TEXT NOT NULL DEFAULT '', merchant_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('actual','virtual','excluded')),
    reimbursement TEXT NOT NULL DEFAULT 'none', reimbursement_for TEXT REFERENCES transactions(id),
    transfer_group TEXT, transfer_side INTEGER CHECK(transfer_side IN (-1,1)),
    adjustment INTEGER NOT NULL DEFAULT 0, disposal_for TEXT REFERENCES transactions(id),
    source_file TEXT NOT NULL DEFAULT '', source_line INTEGER, batch_id TEXT REFERENCES import_batches(id),
    raw_amount TEXT NOT NULL DEFAULT '', original_category TEXT NOT NULL DEFAULT '', fingerprint TEXT,
    budget_id TEXT REFERENCES budgets(id), recurrence TEXT, recurrence_day INTEGER,
    recurrence_parent TEXT UNIQUE REFERENCES transactions(id), recurrence_paused INTEGER NOT NULL DEFAULT 0,
    deleted INTEGER NOT NULL DEFAULT 0, merged_into TEXT REFERENCES transactions(id),
    created_seq INTEGER REFERENCES operations(seq), modified_seq INTEGER REFERENCES operations(seq),
    CHECK((direction = 'transfer' AND transfer_group IS NOT NULL AND transfer_side IS NOT NULL) OR
          (direction <> 'transfer' AND transfer_group IS NULL AND transfer_side IS NULL))
);
CREATE UNIQUE INDEX transfer_side ON transactions(transfer_group, transfer_side);
CREATE INDEX transaction_time ON transactions(occurred_at);
CREATE INDEX transaction_source ON transactions(platform, account_id, platform_id);
CREATE INDEX transaction_merchant_source ON transactions(platform, account_id, merchant_id);
CREATE INDEX transaction_fingerprint ON transactions(fingerprint);
CREATE INDEX transaction_category_recent ON transactions(category_id, created_seq DESC)
    WHERE deleted=0 AND merged_into IS NULL AND status='actual';
CREATE INDEX transaction_account_recent ON transactions(created_seq DESC)
    WHERE platform='manual' AND deleted=0 AND merged_into IS NULL AND adjustment=0 AND coalesce(transfer_side,-1)=-1;
CREATE TABLE refunds (
    id TEXT PRIMARY KEY, transaction_id TEXT NOT NULL REFERENCES transactions(id),
    amount INTEGER NOT NULL CHECK(amount > 0), occurred_at INTEGER NOT NULL, note TEXT NOT NULL DEFAULT '',
    deleted INTEGER NOT NULL DEFAULT 0,
    created_seq INTEGER REFERENCES operations(seq), modified_seq INTEGER REFERENCES operations(seq)
);
CREATE TABLE amortizations (
    id TEXT PRIMARY KEY REFERENCES transactions(id), months INTEGER NOT NULL CHECK(months > 0),
    custom TEXT NOT NULL, ended_month TEXT, deleted INTEGER NOT NULL DEFAULT 0,
    created_seq INTEGER REFERENCES operations(seq), modified_seq INTEGER REFERENCES operations(seq)
);
CREATE TABLE fingerprint_aliases (
    id TEXT PRIMARY KEY, transaction_id TEXT NOT NULL REFERENCES transactions(id),
    created_seq INTEGER REFERENCES operations(seq), modified_seq INTEGER REFERENCES operations(seq)
);
CREATE TABLE import_templates (
    id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, headers TEXT NOT NULL, mapping TEXT NOT NULL,
    created_seq INTEGER REFERENCES operations(seq), modified_seq INTEGER REFERENCES operations(seq)
);
CREATE TABLE import_pending (
    id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES import_batches(id), payload TEXT NOT NULL,
    candidates TEXT NOT NULL, resolution TEXT, transaction_id TEXT REFERENCES transactions(id),
    created_seq INTEGER REFERENCES operations(seq), modified_seq INTEGER REFERENCES operations(seq)
);
CREATE TABLE rule_runs (
    id TEXT PRIMARY KEY, changes TEXT NOT NULL, undone INTEGER NOT NULL DEFAULT 0,
    created_seq INTEGER REFERENCES operations(seq), modified_seq INTEGER REFERENCES operations(seq)
);
CREATE TABLE settings (
    id TEXT PRIMARY KEY, amortization_hint INTEGER NOT NULL,
    created_seq INTEGER REFERENCES operations(seq), modified_seq INTEGER REFERENCES operations(seq)
);
