ALTER TABLE rules ADD COLUMN account_id TEXT REFERENCES accounts(id);
ALTER TABLE rules ADD COLUMN import_conditions TEXT NOT NULL DEFAULT '{}';
ALTER TABLE rules ADD COLUMN import_direction TEXT;
ALTER TABLE rules ADD COLUMN import_only INTEGER NOT NULL DEFAULT 0;
ALTER TABLE rules ADD COLUMN clear_division INTEGER NOT NULL DEFAULT 0;
ALTER TABLE rules ADD COLUMN deleted INTEGER NOT NULL DEFAULT 0;
CREATE INDEX active_rules_account ON rules(account_id, priority) WHERE deleted=0;
