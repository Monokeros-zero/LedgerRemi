ALTER TABLE categories ADD COLUMN default_division TEXT REFERENCES divisions(id);
UPDATE categories SET default_division = division;
ALTER TABLE categories DROP COLUMN division;
ALTER TABLE divisions DROP COLUMN icon;
