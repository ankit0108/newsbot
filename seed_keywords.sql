INSERT INTO news.keyword_hit (article_id, keyword, matched, weight)
SELECT a.id, kw.keyword, TRUE, kw.weight
FROM news.article a
JOIN LATERAL (
  VALUES
    ('breaking', 1.2),
    ('live',     0.6),
    ('final',    0.8),
    ('win',      0.5),
    ('budget',   1.1),
    ('inflation',1.0),
    ('merger',   0.9),
    ('acquired', 0.9)
) AS kw(keyword, weight) ON
  (a.title ILIKE '%'||kw.keyword||'%' OR
   EXISTS (SELECT 1 FROM news.article_text t WHERE t.article_id=a.id AND t.content ILIKE '%'||kw.keyword||'%'))
ON CONFLICT DO NOTHING;