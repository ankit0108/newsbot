import os
from datetime import date, datetime
from typing import Optional, List, Any, Dict
import numpy as np
from sentence_transformers import SentenceTransformer


from fastapi import FastAPI, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from psycopg_pool import ConnectionPool
from dotenv import load_dotenv

load_dotenv()
DB_URL = os.getenv("DATABASE_URL")
if not DB_URL:
    raise RuntimeError("DATABASE_URL missing")
MODEL_NAME = os.getenv("EMBED_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
model = SentenceTransformer(MODEL_NAME)

pool = ConnectionPool(conninfo=DB_URL, min_size=1, max_size=5, kwargs={"autocommit": True})

app = FastAPI(title="Newsbot Highlights API", version="0.1")

# Allow local dev & your frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten in prod
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)

# ---------- Schemas ----------
class Highlight(BaseModel):
    day: date
    category: str
    cluster_id: int
    headline: str
    sources_count: int
    score: float

class Article(BaseModel):
    id: int
    source: str
    title: Optional[str]
    author: Optional[str]
    url: str
    published_at: Optional[datetime]

class ClusterDetails(BaseModel):
    cluster_id: int
    headline: str
    category: Optional[str]
    sources_count: int
    score: Optional[float]
    articles: List[Article]

# ---------- Helpers ----------
def parse_day(day_str: Optional[str]) -> date:
    if not day_str:
        return date.today()
    try:
        return date.fromisoformat(day_str)
    except Exception:
        raise HTTPException(status_code=400, detail="day must be YYYY-MM-DD")

def embed_query(text: str) -> list[float]:
    vec = emb_model.encode([text], normalize_embeddings=True)[0].astype(np.float32)
    return vec.tolist()

# ---------- Endpoints ----------
@app.get("/health")
def health() -> Dict[str, Any]:
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT 1")
        return {"ok": True}

@app.get("/highlights", response_model=List[Highlight])
def get_highlights(
    day: Optional[str] = Query(None, description="YYYY-MM-DD; defaults to today"),
    category: Optional[str] = Query(None, description="sports|lifestyle|music|finance|unknown"),
    limit: int = Query(5, ge=1, le=50)
):
    d = parse_day(day)
    params = [d]
    where = ["day = %s"]
    if category:
        where.append("category = %s")
        params.append(category)

    sql = f"""
        SELECT day, category::text, cluster_id, headline, COALESCE(sources_count,0), COALESCE(score,0)
        FROM news.daily_highlight
        WHERE {' AND '.join(where)}
        ORDER BY category, score DESC
        LIMIT %s
    """
    params.append(limit)

    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
        return [
            Highlight(
                day=row[0], category=row[1], cluster_id=row[2],
                headline=row[3], sources_count=row[4], score=float(row[5])
            )
            for row in rows
        ]

@app.get("/cluster/{cluster_id}", response_model=ClusterDetails)
def get_cluster(cluster_id: int):
    with pool.connection() as conn, conn.cursor() as cur:
        # 1) Try to read cluster metadata from daily_highlight
        cur.execute("""
            SELECT
                headline,
                category::text AS category,
                COALESCE(sources_count, 0) AS sources_count,
                COALESCE(score, 0)          AS score
            FROM news.daily_highlight
            WHERE cluster_id = %s
            ORDER BY day DESC, score DESC
            LIMIT 1
        """, (cluster_id,))
        row = cur.fetchone()

        if row:
            headline, category, sources_count, score = row
        else:
            # 2) Fallback if this cluster was never highlighted
            cur.execute("""
                SELECT (ARRAY_AGG(a.title ORDER BY a.published_at ASC NULLS LAST))[1] AS headline
                FROM news.article_cluster ac
                JOIN news.article a ON a.id = ac.article_id
                WHERE ac.cluster_id = %s
            """, (cluster_id,))
            r2 = cur.fetchone()
            if not r2 or not r2[0]:
                raise HTTPException(status_code=404, detail="Cluster not found")
            headline = r2[0]
            category = None
            sources_count = 0
            score = None

        # 3) Articles in the cluster
        cur.execute("""
            SELECT a.id, s.name, a.title, a.author, a.url, a.published_at
            FROM news.article_cluster ac
            JOIN news.article a ON a.id = ac.article_id
            JOIN news.source s  ON s.id = a.source_id
            WHERE ac.cluster_id = %s
            ORDER BY a.published_at DESC NULLS LAST, a.id DESC
        """, (cluster_id,))
        arts = [
            Article(id=r[0], source=r[1], title=r[2], author=r[3], url=r[4], published_at=r[5])
            for r in cur.fetchall()
        ]

        return ClusterDetails(
            cluster_id=cluster_id,
            headline=headline,
            category=category,
            sources_count=sources_count,
            score=float(score) if score is not None else None,
            articles=arts
        )

from fastapi import Body

class QAResult(BaseModel):
    query: str
    time_window_days: int
    clusters: list[ClusterDetails]

@app.post("/ask", response_model=QAResult)
def ask(
    question: str = Body(..., embed=True, description="User question"),
    category: str | None = Query(None, description="Optional category filter"),
    days: int = Query(3, ge=1, le=30, description="Look back this many days"),
    k: int = Query(5, ge=1, le=10, description="Top clusters to return")
):
    """
    RAG pivot:
    1) Embed query
    2) ANN search over story_cluster.centroid_vec
    3) Restrict to clusters with articles in last N days (and optional category)
    4) Return clusters with articles + snippets for the UI/LLM
    """
    qvec = embed_query(question)

    # Find top-k nearest clusters by centroid (cosine distance)
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT id, 1 - (centroid_vec <=> %s::vector) AS sim
            FROM news.story_cluster
            ORDER BY centroid_vec <=> %s::vector
            LIMIT %s
        """, (qvec, qvec, k))
        cluster_rows = cur.fetchall()
        if not cluster_rows:
            return QAResult(query=question, time_window_days=days, clusters=[])

        cluster_ids = [r[0] for r in cluster_rows]
        sim_map = {r[0]: float(r[1]) for r in cluster_rows}

        # Optional category filter: keep only clusters with that majority category
        category_filter_sql = ""
        category_params: list = []
        if category:
            category_filter_sql = """
              AND EXISTS (
                 SELECT 1
                 FROM news.article_cluster ac2
                 JOIN news.article_category acat ON acat.article_id = ac2.article_id
                 WHERE ac2.cluster_id = ac.cluster_id
                   AND acat.category::text = %s
              )
            """
            category_params.append(category)

        # Look back last N days
        cur.execute(f"""
            WITH recent_articles AS (
              SELECT ac.cluster_id, a.id AS article_id, a.title, a.author, a.url, a.published_at, s.name AS source
              FROM news.article_cluster ac
              JOIN news.article a ON a.id = ac.article_id
              JOIN news.source s  ON s.id = a.source_id
              WHERE ac.cluster_id = ANY(%s)
                AND a.published_at >= (NOW() - INTERVAL '%s day')
            ),
            rep_head AS (
              SELECT ra.cluster_id,
                     (ARRAY_AGG(ra.title ORDER BY ra.published_at ASC NULLS LAST))[1] AS headline
              FROM recent_articles ra
              GROUP BY ra.cluster_id
            )
            SELECT ra.cluster_id, ra.article_id, ra.title, ra.author, ra.url, ra.published_at, ra.source,
                   COALESCE(dh.headline, rh.headline) AS cluster_headline,
                   dh.category::text AS category,
                   dh.sources_count, dh.score
            FROM recent_articles ra
            LEFT JOIN rep_head rh ON rh.cluster_id = ra.cluster_id
            LEFT JOIN LATERAL (
                SELECT headline, category, sources_count, score
                FROM news.daily_highlight dh
                WHERE dh.cluster_id = ra.cluster_id
                ORDER BY dh.day DESC, dh.score DESC
                LIMIT 1
            ) dh ON TRUE
            WHERE 1=1
              {category_filter_sql}
            ORDER BY ra.cluster_id, ra.published_at DESC NULLS LAST, ra.article_id DESC
        """, ([cluster_ids], days, *category_params))

        rows = cur.fetchall()
        if not rows:
            return QAResult(query=question, time_window_days=days, clusters=[])

        # Pull snippets
        article_ids = [r[1] for r in rows]
        cur.execute("""
            SELECT article_id, COALESCE(SUBSTRING(content FOR 500), '') AS snippet
            FROM news.article_text
            WHERE article_id = ANY(%s)
        """, (article_ids,))
        snips = dict(cur.fetchall())

        # Assemble clusters
        by_cluster: dict[int, dict] = {}
        for (cid, aid, title, author, url, published_at, source, cluster_headline, cat, scount, score) in rows:
            if cid not in by_cluster:
                by_cluster[cid] = {
                    "meta": {
                        "cluster_id": cid,
                        "headline": cluster_headline or "(untitled)",
                        "category": cat or None,
                        "sources_count": scount or 0,
                        "score": float(score) if score is not None else None,
                        "sim": sim_map.get(cid, 0.0),
                    },
                    "articles": []
                }

            by_cluster[cid]["articles"].append(Article(
                id=aid, source=source, title=title, author=author, url=url, published_at=published_at
            ))

        clusters: list[ClusterDetails] = []
        for cid, data in by_cluster.items():
            meta = data["meta"]
            arts = data["articles"]
            # attach snippet into titles for downstream LLM/UI
            for a in arts:
                a.title = a.title  # keep title
            clusters.append(ClusterDetails(
                cluster_id=meta["cluster_id"],
                headline=meta["headline"],
                category=meta["category"],
                sources_count=meta["sources_count"],
                score=meta["score"],
                articles=arts
            ))

        # Sort by similarity (and score as tie-breaker) for better answers
        clusters.sort(key=lambda c: (by_cluster[c.cluster_id]["meta"]["sim"], c.score or 0.0), reverse=True)
        return QAResult(query=question, time_window_days=days, clusters=clusters)