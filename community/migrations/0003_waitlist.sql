-- The waitlist on the front page, and the invites that let someone onto the download page.
CREATE TABLE waitlist (
  id INTEGER PRIMARY KEY AUTOINCREMENT,   -- also their place in line
  email TEXT NOT NULL UNIQUE,             -- lower-cased
  build TEXT,                             -- what they'd build first (optional)
  board TEXT,                             -- their dev board (optional)
  printer TEXT,                           -- 'yes' | 'not-yet' | 'no' (optional)
  updates INTEGER NOT NULL DEFAULT 0,     -- also wants occasional progress emails (explicit opt-in)
  source TEXT,                            -- where they came from (?ref= or the referring site), for posts
  token_hash TEXT NOT NULL,               -- their secret "remove me" link, hashed
  ip_hash TEXT,                           -- for rate limiting only; salted, never the address itself
  created INTEGER NOT NULL,
  invited INTEGER                         -- when an invite was made for them
);
CREATE INDEX waitlist_ip ON waitlist (ip_hash, created);

CREATE TABLE invites (
  code_hash TEXT PRIMARY KEY,
  email TEXT,
  note TEXT,
  created INTEGER NOT NULL,
  first_used INTEGER
);
