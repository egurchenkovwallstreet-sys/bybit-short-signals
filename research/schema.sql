-- research.db — отдельно от paper_strategy.db
-- Версия признаков: indicators-top100-v1 (см. INDICATORS_TOP100.md)

PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

INSERT OR IGNORE INTO meta (key, value) VALUES
  ('indicators_version', 'indicators-top100-v1'),
  ('mtf_version', 'mtf-overlay-v1');

CREATE TABLE IF NOT EXISTS universe_snapshot (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at_ms INTEGER NOT NULL,
  source TEXT NOT NULL DEFAULT 'bybit_linear_turnover',
  note TEXT
);

CREATE TABLE IF NOT EXISTS universe_symbol (
  snapshot_id INTEGER NOT NULL,
  rank INTEGER NOT NULL,
  symbol TEXT NOT NULL,
  turnover_24h REAL,
  PRIMARY KEY (snapshot_id, symbol),
  FOREIGN KEY (snapshot_id) REFERENCES universe_snapshot(id)
);

-- week: ISO week UTC
CREATE TABLE IF NOT EXISTS job_queue (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  snapshot_id INTEGER NOT NULL,
  symbol TEXT NOT NULL,
  tf TEXT NOT NULL CHECK (tf IN ('5','15','30','60','240')),
  week_id TEXT NOT NULL,
  week_start_ms INTEGER NOT NULL,
  week_end_ms INTEGER NOT NULL,
  priority INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','running','done','failed','skipped')),
  attempts INTEGER NOT NULL DEFAULT 0,
  last_error TEXT,
  created_at_ms INTEGER NOT NULL,
  updated_at_ms INTEGER NOT NULL,
  digested INTEGER NOT NULL DEFAULT 0,
  UNIQUE (snapshot_id, symbol, tf, week_id)
);

CREATE INDEX IF NOT EXISTS idx_job_pending
  ON job_queue (status, priority DESC, week_start_ms, symbol, tf);

-- одна строка = один закрытый бар внутри недели (компактнее чем 100 колонок — JSON blob или side table)
CREATE TABLE IF NOT EXISTS bar_features (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id INTEGER NOT NULL UNIQUE,
  symbol TEXT NOT NULL,
  tf TEXT NOT NULL,
  week_id TEXT NOT NULL,
  bar_open_ms INTEGER NOT NULL,
  features_json TEXT NOT NULL,
  FOREIGN KEY (job_id) REFERENCES job_queue(id)
);

CREATE INDEX IF NOT EXISTS idx_bar_symbol_week
  ON bar_features (symbol, tf, week_id);

-- агрегаты недели (для быстрого анализа без разбора каждого бара)
CREATE TABLE IF NOT EXISTS week_summary (
  job_id INTEGER PRIMARY KEY,
  symbol TEXT NOT NULL,
  tf TEXT NOT NULL,
  week_id TEXT NOT NULL,
  bar_count INTEGER NOT NULL,
  close_start REAL,
  close_end REAL,
  high_max REAL,
  low_min REAL,
  ret_pct REAL,
  summary_json TEXT,
  FOREIGN KEY (job_id) REFERENCES job_queue(id)
);

-- MTF только для якорных job m5: join htf core на каждый m5 бар (опционально, позже)
CREATE TABLE IF NOT EXISTS m5_mtf_features (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id INTEGER NOT NULL,
  bar_open_ms INTEGER NOT NULL,
  htf_json TEXT NOT NULL,
  UNIQUE (job_id, bar_open_ms),
  FOREIGN KEY (job_id) REFERENCES job_queue(id)
);

-- после daily digest: bar_features можно удалить (job_queue.digested=1)

CREATE TABLE IF NOT EXISTS pattern_daily (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  digest_date TEXT NOT NULL,
  symbol TEXT NOT NULL,
  tf TEXT NOT NULL,
  week_id TEXT NOT NULL,
  metrics_json TEXT NOT NULL,
  created_at_ms INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pattern_daily_date
  ON pattern_daily (digest_date, symbol, tf);

CREATE TABLE IF NOT EXISTS rule_candidates (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  rule_key TEXT NOT NULL,
  feature_id TEXT NOT NULL,
  op TEXT NOT NULL,
  threshold REAL NOT NULL,
  tf TEXT NOT NULL,
  horizon TEXT NOT NULL,
  direction TEXT NOT NULL,
  n_total INTEGER NOT NULL,
  p_hit_pct REAL NOT NULL,
  avg_ret_pct REAL NOT NULL,
  week_ids_json TEXT NOT NULL,
  first_seen_ms INTEGER NOT NULL,
  last_seen_ms INTEGER NOT NULL,
  UNIQUE (rule_key)
);

CREATE TABLE IF NOT EXISTS analysis_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at_ms INTEGER NOT NULL,
  action TEXT NOT NULL,
  detail TEXT
);