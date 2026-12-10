-- Shelfmark 0013: structured IPNs (M9). See docs/M9.md.
-- Existing numbers are preserved: every part moves to ELEC-PRT with the same
-- sequence value, so SK-00007 becomes ELEC-PRT-000007.

ALTER TABLE part ADD COLUMN domain_code TEXT NOT NULL DEFAULT 'ELEC';
ALTER TABLE part ADD COLUMN type_code TEXT NOT NULL DEFAULT 'PRT';
ALTER TABLE part ADD COLUMN seq INTEGER NOT NULL DEFAULT 0;

-- Parse the sequence out of the old "<prefix>-<digits>" form. instr/substr
-- rather than a fixed offset because the prefix is configurable.
UPDATE part
SET seq = CAST(substr(ipn, instr(ipn, '-') + 1) AS INTEGER)
WHERE instr(ipn, '-') > 0;

UPDATE part SET ipn = 'ELEC-PRT-' || printf('%06d', seq) WHERE seq > 0;

-- A row that did not parse keeps seq = 0, and two of those would collide on the
-- unique index below, failing the migration loudly. That is the desired
-- behaviour: a database whose IPNs are not in the expected shape must be fixed
-- by hand, not silently renumbered.
CREATE UNIQUE INDEX part_ipn_seq_idx ON part(domain_code, type_code, seq);

-- The single-row counter gives way to one row per pair. Same table name so the
-- archive table list and every backup keep carrying it.
DROP TABLE ipn_counter;
CREATE TABLE ipn_counter (
  domain_code TEXT NOT NULL,
  type_code TEXT NOT NULL,
  last_value INTEGER NOT NULL CHECK (last_value >= 0),
  PRIMARY KEY (domain_code, type_code)
);
INSERT INTO ipn_counter (domain_code, type_code, last_value)
SELECT 'ELEC', 'PRT', COALESCE(MAX(seq), 0) FROM part;
