-- EXPANDED AU-FOCUSED SOURCES (multi per category)
-- General / National (classifier will assign categories later)
INSERT INTO news.source (name, homepage_url, rss_url, country, category_hint) VALUES
('ABC News','https://www.abc.net.au/news','https://www.abc.net.au/news/feed/51120/rss.xml','AU',NULL),
('SBS News','https://www.sbs.com.au/news',NULL,'AU',NULL),
('The Guardian Australia','https://www.theguardian.com/au','https://www.theguardian.com/australia-news/rss','AU',NULL),
('9News','https://www.9news.com.au',NULL,'AU',NULL),
('7News','https://7news.com.au',NULL,'AU',NULL),
('news.com.au (National)','https://www.news.com.au',NULL,'AU',NULL),
('The Age','https://www.theage.com.au',NULL,'AU',NULL),
('Sydney Morning Herald','https://www.smh.com.au',NULL,'AU',NULL)
ON CONFLICT DO NOTHING;

-- Finance / Business
INSERT INTO news.source (name, homepage_url, rss_url, country, category_hint) VALUES
('Australian Financial Review','https://www.afr.com',NULL,'AU','finance'),
('ABC Business','https://www.abc.net.au/news/business','https://www.abc.net.au/news/feed/51892/rss.xml','AU','finance'),
('SMH Business','https://www.smh.com.au/business',NULL,'AU','finance'),
('The Age Business','https://www.theage.com.au/business',NULL,'AU','finance'),
('Yahoo Finance AU','https://au.finance.yahoo.com',NULL,'AU','finance'),
('The Market Herald','https://themarketherald.com.au',NULL,'AU','finance')
ON CONFLICT DO NOTHING;

-- Sports
INSERT INTO news.source (name, homepage_url, rss_url, country, category_hint) VALUES
('Fox Sports Australia','https://www.foxsports.com.au','https://www.foxsports.com.au/feed','AU','sports'),
('ESPN Australia','https://www.espn.com.au',NULL,'AU','sports'),
('AFL','https://www.afl.com.au',NULL,'AU','sports'),
('NRL','https://www.nrl.com',NULL,'AU','sports'),
('Cricket Australia','https://www.cricket.com.au',NULL,'AU','sports'),
('ABC Sport','https://www.abc.net.au/news/sport','https://www.abc.net.au/news/feed/52168/rss.xml','AU','sports'),
('The Roar','https://www.theroar.com.au',NULL,'AU','sports')
ON CONFLICT DO NOTHING;

-- Music
INSERT INTO news.source (name, homepage_url, rss_url, country, category_hint) VALUES
('NME Australia','https://www.nme.com/en_au','https://www.nme.com/en_au/feed','AU','music'),
('Rolling Stone AU/NZ','https://au.rollingstone.com','https://au.rollingstone.com/music/music-news/feed/','AU','music'),
('triple j (Music News)','https://www.abc.net.au/triplej',NULL,'AU','music'),
('The Music','https://themusic.com.au',NULL,'AU','music'),
('Tone Deaf','https://tonedeaf.thebrag.com',NULL,'AU','music'),
('Beat Magazine','https://beat.com.au',NULL,'AU','music'),
('Music Feeds','https://musicfeeds.com.au',NULL,'AU','music')
ON CONFLICT DO NOTHING;

-- Lifestyle
INSERT INTO news.source (name, homepage_url, rss_url, country, category_hint) VALUES
('Vogue Australia','https://www.vogue.com.au','https://www.vogue.com.au/rss','AU','lifestyle'),
('GQ Australia','https://www.gq.com.au',NULL,'AU','lifestyle'),
('Marie Claire Australia','https://www.marieclaire.com.au',NULL,'AU','lifestyle'),
('news.com.au Lifestyle','https://www.news.com.au/lifestyle','https://www.news.com.au/content-feeds/lifestyle','AU','lifestyle'),
('Broadsheet (AU)','https://www.broadsheet.com.au',NULL,'AU','lifestyle'),
('Guardian Life & Style (AU)','https://www.theguardian.com/au/lifeandstyle','https://www.theguardian.com/lifeandstyle/rss','AU','lifestyle')
ON CONFLICT DO NOTHING;