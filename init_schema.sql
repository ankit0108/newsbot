-- Enable pgvector for embeddings
CREATE EXTENSION IF NOT EXISTS vector;

-- Dedicated schema for all newsbot tables
CREATE SCHEMA IF NOT EXISTS news;

-- ----------------------------
-- 1. Sources (publishers)
-- ----------------------------
CREATE TABLE IF NOT EXISTS news.source (
  id            BIGSERIAL PRIMARY KEY,
  name          TEXT NOT NULL,
  homepage_url  TEXT,
  rss_url       TEXT,
  country       TEXT DEFAULT 'AU',
  category_hint TEXT,
  active        BOOLEAN DEFAULT TRUE,
  created_at    TIMESTAMPTZ DEFAULT now()
);

-- ----------------------------
-- 2. Articles (metadata only)
-- ----------------------------
CREATE TABLE IF NOT EXISTS news.article (
  id            BIGSERIAL PRIMARY KEY,
  source_id     BIGINT REFERENCES news.source(id),
  url           TEXT UNIQUE NOT NULL,
  title         TEXT,
  author        TEXT,
  published_at  TIMESTAMPTZ,
  fetched_at    TIMESTAMPTZ DEFAULT now(),
  category_raw  TEXT,
  status        TEXT DEFAULT 'fetched'
);

-- ----------------------------
-- 3. Cleaned text
-- ----------------------------
CREATE TABLE IF NOT EXISTS news.article_text (
  article_id    BIGINT PRIMARY KEY REFERENCES news.article(id) ON DELETE CASCADE,
  description   TEXT,
  content       TEXT,
  lang          TEXT,
  tokens        INT
);

-- ----------------------------
-- 4. Embeddings
-- ----------------------------
CREATE TABLE IF NOT EXISTS news.article_embedding (
  article_id    BIGINT PRIMARY KEY REFERENCES news.article(id) ON DELETE CASCADE,
  embedding     vector(384),
  model         TEXT NOT NULL,
  created_at    TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_article_embedding_vec
ON news.article_embedding USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);

-- ----------------------------
-- 5. Story clusters
-- ----------------------------
CREATE TABLE IF NOT EXISTS news.story_cluster (
  id            BIGSERIAL PRIMARY KEY,
  centroid_vec  vector(384),
  created_at    TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS news.article_cluster (
  article_id    BIGINT PRIMARY KEY REFERENCES news.article(id) ON DELETE CASCADE,
  cluster_id    BIGINT REFERENCES news.story_cluster(id),
  sim_to_centroid REAL
);

-- ----------------------------
-- 6. Categories
-- ----------------------------
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_type t
    JOIN pg_namespace n ON n.oid = t.typnamespace
    WHERE t.typname = 'news_category' AND n.nspname = 'news'
  ) THEN
    CREATE TYPE news.news_category AS ENUM ('sports','lifestyle','music','finance','unknown');
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS news.article_category (
  article_id    BIGINT PRIMARY KEY REFERENCES news.article(id) ON DELETE CASCADE,
  category      news.news_category NOT NULL,
  confidence    REAL CHECK (confidence BETWEEN 0 AND 1)
);

-- ----------------------------
-- 7. Keyword hits
-- ----------------------------
CREATE TABLE IF NOT EXISTS news.keyword_hit (
  article_id    BIGINT REFERENCES news.article(id) ON DELETE CASCADE,
  keyword       TEXT,
  matched       BOOLEAN DEFAULT TRUE,
  weight        REAL DEFAULT 1,
  PRIMARY KEY(article_id, keyword)
);

-- ----------------------------
-- 8. Daily highlights
-- ----------------------------
CREATE TABLE IF NOT EXISTS news.daily_highlight (
  id            BIGSERIAL PRIMARY KEY,
  day           DATE NOT NULL,
  category      news.news_category NOT NULL,
  cluster_id    BIGINT REFERENCES news.story_cluster(id),
  headline      TEXT NOT NULL,
  sources_count INT,
  score         REAL,
  created_at    TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_daily_highlight_day_cat
  ON news.daily_highlight(day, category);

-- ----------------------------
-- 9. Helper views
-- ----------------------------
CREATE OR REPLACE VIEW news.v_cluster_frequency AS
SELECT c.id AS cluster_id,
       COUNT(ac.article_id)        AS articles_in_cluster,
       COUNT(DISTINCT a.source_id) AS sources_involved,
       MIN(a.published_at)         AS first_seen,
       MAX(a.published_at)         AS last_seen
FROM news.story_cluster c
LEFT JOIN news.article_cluster ac ON ac.cluster_id = c.id
LEFT JOIN news.article a ON a.id = ac.article_id
GROUP BY c.id;

-- ----------------------------
-- 10. Performance indexes
-- ----------------------------
CREATE INDEX IF NOT EXISTS idx_article_source
  ON news.article(source_id);

CREATE INDEX IF NOT EXISTS idx_article_published
  ON news.article(published_at);

CREATE INDEX IF NOT EXISTS idx_articlecat_category
  ON news.article_category(category);