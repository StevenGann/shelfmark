-- Shelfmark 0012: assemblies, and the obsolete flag on a stock move (M8).

-- Set when the part was retired at the moment of the move. Nothing is blocked;
-- the flag is how "we restocked a retired part" becomes a query, and the note
-- is where the reason lives if anyone gave one.
ALTER TABLE stock_move ADD COLUMN obsolete_part INTEGER NOT NULL DEFAULT 0;

CREATE TABLE assembly_revision (
  id INTEGER PRIMARY KEY,
  part_id INTEGER NOT NULL REFERENCES part(id) ON DELETE CASCADE,
  label TEXT NOT NULL,                 -- 'A', 'B', or whatever the operator types
  note TEXT,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (part_id, label)
);

CREATE TABLE assembly_line (
  id INTEGER PRIMARY KEY,
  revision_id INTEGER NOT NULL REFERENCES assembly_revision(id) ON DELETE CASCADE,
  component_id INTEGER NOT NULL REFERENCES part(id) ON DELETE RESTRICT,
  quantity INTEGER NOT NULL CHECK (quantity > 0),   -- per one assembly
  refdes TEXT,                                      -- 'R1,R2' or NULL
  note TEXT,
  created_at TEXT NOT NULL,
  UNIQUE (revision_id, component_id, refdes)
);

CREATE INDEX assembly_revision_part_idx ON assembly_revision(part_id);
CREATE INDEX assembly_line_revision_idx ON assembly_line(revision_id);
CREATE INDEX assembly_line_component_idx ON assembly_line(component_id);
