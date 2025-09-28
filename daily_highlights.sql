-- Choose the day you want to materialize (defaults to "today" in DB time)
WITH params AS (
  SELECT (CURRENT_DATE - INTERVAL '1 day')::date AS the_day
),

-- Limit to articles published "today"
today_articles AS (
  SELECT a.id
  FROM news.article a, params p
  WHERE a.published_at IS NOT NULL
),

-- Cluster majority category (by highest-confidence label inside the cluster)
cluster_category AS (
  SELECT ac.cluster_id,
         (ARRAY_AGG(acat.category ORDER BY acat.confidence DESC))[1] AS category
  FROM news.article_cluster ac
  JOIN news.article_category acat ON acat.article_id = ac.article_id
  WHERE ac.article_id IN (SELECT id FROM today_articles)
  GROUP BY ac.cluster_id
),

-- Frequency signals per cluster (how many distinct sources covered it today)
freq AS (
  SELECT c.id AS cluster_id,
         COUNT(DISTINCT a.source_id) AS sources_involved,
         COUNT(ac.article_id)        AS articles_in_cluster,
         MIN(a.published_at)         AS first_seen,
         MAX(a.published_at)         AS last_seen
  FROM news.story_cluster c
  JOIN news.article_cluster ac ON ac.cluster_id = c.id
  JOIN news.article a          ON a.id = ac.article_id
  WHERE a.id IN (SELECT id FROM today_articles)
  GROUP BY c.id
),

-- Keyword boosts aggregated to the cluster
kw AS (
  SELECT ac.cluster_id,
         SUM(kh.weight) AS kw_score
  FROM news.article_cluster ac
  JOIN news.keyword_hit kh ON kh.article_id = ac.article_id
  WHERE ac.article_id IN (SELECT id FROM today_articles)
  GROUP BY ac.cluster_id
),

-- Representative headline (first by time)
rep_head AS (
  SELECT ac.cluster_id,
         (ARRAY_AGG(a.title ORDER BY a.published_at ASC NULLS LAST))[1] AS headline
  FROM news.article_cluster ac
  JOIN news.article a ON a.id = ac.article_id
  WHERE ac.article_id IN (SELECT id FROM today_articles)
  GROUP BY ac.cluster_id
),

-- Final scored set
scored AS (
  SELECT
    f.cluster_id,
    COALESCE(cc.category, 'unknown'::news.news_category) AS category,
    rh.headline,
    f.sources_involved,
    COALESCE(k.kw_score, 0)::real AS kw_score,
    (f.sources_involved * 1.0 + COALESCE(k.kw_score,0))::real AS score
  FROM freq f
  LEFT JOIN cluster_category cc ON cc.cluster_id = f.cluster_id
  JOIN rep_head rh         ON rh.cluster_id = f.cluster_id
  LEFT JOIN kw k           ON k.cluster_id = f.cluster_id
),

-- Keep top N per category (e.g., 5)
ranked AS (
  SELECT s.*,
         ROW_NUMBER() OVER (PARTITION BY s.category ORDER BY s.score DESC, s.sources_involved DESC) AS rk
  FROM scored s
)

-- Upsert into daily_highlight for the chosen day
INSERT INTO news.daily_highlight (day, category, cluster_id, headline, sources_count, score)
SELECT (SELECT the_day FROM params),
       r.category,
       r.cluster_id,
       r.headline,
       r.sources_involved,
       r.score
FROM ranked r
WHERE r.rk <= 5
ON CONFLICT DO NOTHING;