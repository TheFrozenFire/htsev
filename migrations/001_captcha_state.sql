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
  created_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS generated_bundles (
  problem_id TEXT PRIMARY KEY,
  files_json TEXT NOT NULL
);
