import os, time, datetime as dt
import feedparser, requests, trafilatura
from urllib.parse import urlparse
from dotenv import load_dotenv
import psycopg

# -----------------------------
# Why: env keeps secrets/config
# -----------------------------
load_dotenv()
DB_URL = os.getenv("DATABASE_URL")
UA = os.getenv("USER_AGENT", "Newsbot/0.1")

# Simple, polite HTTP session
session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept": "text/html,application/xml;q=0.9"})

# -----------------------------
# Helpers
# -----------------------------
def iso_to_ts(val):
    """
    Robust date parser for feedparser entries.
    Accepts *_parsed (time.struct_time) or string dates. Returns aware UTC datetime or None.
    """
    import datetime as dt
    from email.utils import parsedate_to_datetime

    # feedparser often gives *_parsed as time.struct_time
    try:
        if hasattr(val, "tm_year"):  # time.struct_time
            t = val
            return dt.datetime(t.tm_year, t.tm_mon, t.tm_mday, t.tm_hour, t.tm_min, t.tm_sec, tzinfo=dt.timezone.utc)
    except Exception:
        pass

    # Try RFC2822/ISO strings
    if isinstance(val, str) and val.strip():
        try:
            dt_obj = parsedate_to_datetime(val)
            return dt_obj if dt_obj.tzinfo else dt_obj.replace(tzinfo=dt.timezone.utc)
        except Exception:
            pass

    return None

def clean_html(url, timeout=15):
    """
    Fetch page using our requests session (custom UA), then extract text with trafilatura.
    Returns (title, description, text, lang) or (None, None, None, None).
    """
    try:
        r = session.get(url, timeout=timeout, allow_redirects=True)
        if r.status_code >= 400 or not r.text:
            return None, None, None, None

        # Trafilatura config tuned for recall
        from trafilatura.settings import use_config
        cfg = use_config()
        cfg.set("DEFAULT", "EXTRACTION_TIMEOUT", "0")         # no hard timeout
        cfg.set("DEFAULT", "EXTRACTION_TECHNIQUE", "fast")    # fast/accurate
        cfg.set("DEFAULT", "STRICT_TAGS", "False")

        extracted = trafilatura.extract(
            r.text,
            url=url,
            include_comments=False,
            include_tables=False,
            favor_recall=True,
            with_metadata=True,
            output="json",
            config=cfg,
        )
        if not extracted:
            return None, None, None, None

        import json
        j = json.loads(extracted)
        title = j.get("title")
        desc  = j.get("description")
        text  = j.get("text")
        lang  = j.get("language")
        if text and text.strip():
            return title, desc, text, lang
        return None, None, None, None
    except Exception:
        return None, None, None, None

# -----------------------------
# Core ingestion
# -----------------------------
def fetch_sources(conn):
    with conn.cursor() as cur:
        cur.execute("""
            SELECT id, name, rss_url
            FROM news.source
            WHERE active = TRUE
            ORDER BY id
        """)
        return cur.fetchall()  # [(id, name, rss_url), ...]

def upsert_article(conn, source_id, url, title, author, published_at, category_raw):
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO news.article (source_id, url, title, author, published_at, category_raw, status)
            VALUES (%s, %s, %s, %s, %s, %s, 'fetched')
            ON CONFLICT (url) DO UPDATE
              SET title = COALESCE(EXCLUDED.title, news.article.title),
                  author = COALESCE(EXCLUDED.author, news.article.author),
                  published_at = COALESCE(EXCLUDED.published_at, news.article.published_at)
            RETURNING id
        """, (source_id, url, title, author, published_at, category_raw))
        return cur.fetchone()[0]

def upsert_text(conn, article_id, description, content, lang):
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO news.article_text (article_id, description, content, lang, tokens)
            VALUES (%s, %s, %s, %s, NULL)
            ON CONFLICT (article_id) DO UPDATE
              SET description = EXCLUDED.description,
                  content     = EXCLUDED.content,
                  lang        = EXCLUDED.lang
        """, (article_id, description, content, lang))

def mark_status(conn, article_id, status):
    with conn.cursor() as cur:
        cur.execute("UPDATE news.article SET status=%s WHERE id=%s", (status, article_id))

def process_feed(conn, source_id, name, rss_url, per_source_limit=15, sleep_s=0.7):
    """
    Parse RSS (if present), upsert article rows, fetch + clean HTML, and upsert text.
    Adds simple counters for visibility.
    """
    if not rss_url:
        print(f"- {name}: no RSS (skipping for now)")
        return 0, 0

    print(f"- Fetching {name} ({rss_url})")
    feed = feedparser.parse(rss_url)

    added = parsed = failures = 0

    for entry in feed.entries[:per_source_limit]:
        url = entry.get("link")
        if not url:
            continue

        title = entry.get("title")
        author = (entry.get("author") or None)
        published_at = (
            iso_to_ts(entry.get("published_parsed") or entry.get("updated_parsed"))
            or iso_to_ts(entry.get("published") or entry.get("updated") or "")
        )

        # Fallback: if feed has no date, use "now" so DB isn’t NULL
        if published_at is None:
            import datetime as dt
            published_at = dt.datetime.now(dt.timezone.utc)

        category_raw = (entry.get("category") or None)

        # 1) Upsert the envelope
        try:
            article_id = upsert_article(conn, source_id, url, title, author, published_at, category_raw)
            added += 1
        except Exception:
            conn.rollback()
            # If URL already existed or transient issue, keep going
            continue

        # 2) Fetch & clean full page
        t_title, desc, text, lang = clean_html(url)

        # Fallback: if no full text, keep a short summary from the feed (better than nothing)
        if not text:
            feed_summary = entry.get("summary") or entry.get("description")
            if feed_summary and feed_summary.strip():
                desc = desc or feed_summary
                text = feed_summary

        if text:
            try:
                upsert_text(conn, article_id, desc, text, lang)
                mark_status(conn, article_id, 'parsed')
                parsed += 1
            except Exception:
                conn.rollback()
                failures += 1
        else:
            failures += 1

        time.sleep(sleep_s)  # polite delay

    print(f"  -> {name}: upserted {added}, parsed {parsed}, failed {failures}")
    return added, parsed

def main():
    # Why AUTOCOMMIT? We want each statement permanent even if a later page fails
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        sources = fetch_sources(conn)
        total_added = total_parsed = 0
        for source_id, name, rss_url in sources:
            a, p = process_feed(conn, source_id, name, rss_url)
            total_added += a; total_parsed += p
        print(f"\nDone. Articles upserted: {total_added}, pages parsed+cleaned: {total_parsed}")

if __name__ == "__main__":
    main()