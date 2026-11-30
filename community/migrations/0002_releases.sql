-- Every GadgetForge release built from main, kept for good. The archive is in R2 at rel/<version>/<file>; sha256 is
-- computed by the site from the bytes it stored, and the plugin's launcher checks every download against it.
-- A release is never replaced; a bad one is marked withdrawn (it stays listed and downloadable, but is never
-- offered as the latest).
CREATE TABLE releases (
  version TEXT PRIMARY KEY,         -- <year>.<month>.<day>.<build number>
  build INTEGER NOT NULL UNIQUE,    -- the GitHub run number: the order releases were made in
  file TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  bytes INTEGER NOT NULL,
  commit_sha TEXT NOT NULL,
  subject TEXT,
  created INTEGER NOT NULL,
  withdrawn INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX releases_latest ON releases (withdrawn, build DESC);
