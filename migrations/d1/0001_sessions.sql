CREATE TABLE IF NOT EXISTS captcha_sessions (
  session_id TEXT PRIMARY KEY,
  tier INTEGER,
  family TEXT,
  credits INTEGER NOT NULL,
  unlocked INTEGER NOT NULL,
  current_problem_id TEXT NOT NULL,
  pinned INTEGER NOT NULL,
  attempts INTEGER NOT NULL,
  last_result TEXT,
  history TEXT NOT NULL,
  created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS generated_bundles (
  problem_id TEXT PRIMARY KEY,
  files_json TEXT NOT NULL,
  hidden INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS rate_limits (
  ip TEXT NOT NULL,
  bucket TEXT NOT NULL,
  window_start REAL NOT NULL,
  count INTEGER NOT NULL,
  PRIMARY KEY (ip, bucket)
);
