ALTER TABLE categories ADD COLUMN icon TEXT NOT NULL DEFAULT 'tag';

CREATE TABLE divisions (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    icon TEXT NOT NULL,
    color TEXT NOT NULL,
    sort_order INTEGER NOT NULL,
    created_seq INTEGER REFERENCES operations(seq),
    modified_seq INTEGER REFERENCES operations(seq)
);
