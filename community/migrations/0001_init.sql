-- Makers sign in with GitHub. key_hash is the SHA-256 of the key their GadgetForge app publishes with.
CREATE TABLE makers (
  login TEXT PRIMARY KEY,
  name TEXT,
  avatar TEXT,
  key_hash TEXT UNIQUE,
  created INTEGER NOT NULL
);

-- One listing per gadget per maker. A listing is shown only once it meets every rule (status 'listed').
CREATE TABLE listings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  maker TEXT NOT NULL REFERENCES makers(login),
  slug TEXT NOT NULL,
  name TEXT NOT NULL,
  brief TEXT,
  blurb TEXT,
  cost REAL,
  complexity TEXT,
  steps INTEGER,
  checks TEXT NOT NULL DEFAULT '[]',     -- [{name, ok}] as GadgetForge ran them on the maker's computer
  parts TEXT NOT NULL DEFAULT '[]',      -- [{name, qty, cost, vendor, url}]
  readings_done INTEGER NOT NULL DEFAULT 0,
  readings_of INTEGER NOT NULL DEFAULT 0,
  built INTEGER NOT NULL DEFAULT 0,
  design_sha TEXT,
  app_version TEXT,
  status TEXT NOT NULL DEFAULT 'draft',  -- draft | listed | hidden
  created INTEGER NOT NULL,
  updated INTEGER NOT NULL,
  UNIQUE (maker, slug)
);
CREATE INDEX listings_status ON listings(status, updated);

CREATE TABLE media (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  listing INTEGER NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,                    -- photo | video
  seconds REAL,
  bytes INTEGER NOT NULL,
  r2key TEXT NOT NULL,
  created INTEGER NOT NULL,
  UNIQUE (listing, name)
);

CREATE TABLE stars (
  listing INTEGER NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
  login TEXT NOT NULL,
  PRIMARY KEY (listing, login)
);

CREATE TABLE reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  listing INTEGER NOT NULL,
  login TEXT,
  reason TEXT NOT NULL,
  created INTEGER NOT NULL
);
