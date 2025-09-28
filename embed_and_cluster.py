import os
import math
import numpy as np
from typing import List, Tuple

from dotenv import load_dotenv
import psycopg
from sentence_transformers import SentenceTransformer

load_dotenv()
DB_URL = os.getenv("DATABASE_URL")
MODEL_NAME = os.getenv("EMBED_MODEL", "sentence-transformers/all-MiniLM-L6-v2")

# Threshold for "same story"
SIM_THRESHOLD = float(os.getenv("SIM_THRESHOLD", 0.82))

model = SentenceTransformer(MODEL_NAME)

def fetch_unembedded_articles(conn) -> List[Tuple[int, str, str]]:
    """
    Return (article_id, title, content) for parsed articles that have no embedding yet.
    """
    with conn.cursor() as cur:
        cur.execute("""
            SELECT a.id, COALESCE(a.title, ''), COALESCE(t.content, '')
            FROM news.article a
            JOIN news.article_text t ON t.article_id = a.id
            LEFT JOIN news.article_embedding e ON e.article_id = a.id
            WHERE a.status = 'parsed'
              AND e.article_id IS NULL
            ORDER BY a.id
            LIMIT 500
        """)
        return cur.fetchall()

def upsert_embedding(conn, article_id: int, vec: np.ndarray):
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO news.article_embedding (article_id, embedding, model)
            VALUES (%s, %s, %s)
            ON CONFLICT (article_id) DO UPDATE
              SET embedding = EXCLUDED.embedding,
                  model     = EXCLUDED.model
        """, (article_id, vec.tolist(), MODEL_NAME))

def find_best_cluster(conn, vec: np.ndarray):
    """
    Returns (cluster_id, similarity) for the nearest centroid, or (None, 0.0) if none exist.
    We use cosine distance operator <=> and convert to similarity = 1 - distance.
    """
    with conn.cursor() as cur:
        cur.execute("""
            SELECT id, 1 - (centroid_vec <=> %s::vector) AS sim
            FROM news.story_cluster
            ORDER BY centroid_vec <=> %s::vector
            LIMIT 1
        """, (vec.tolist(), vec.tolist()))
        row = cur.fetchone()
        if not row:
            return None, 0.0
        return row[0], float(row[1])

def create_cluster(conn, vec: np.ndarray) -> int:
    with conn.cursor() as cur:
        cur.execute("INSERT INTO news.story_cluster (centroid_vec) VALUES (%s) RETURNING id", (vec.tolist(),))
        return cur.fetchone()[0]

def attach_article_to_cluster(conn, article_id: int, cluster_id: int, sim: float):
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO news.article_cluster (article_id, cluster_id, sim_to_centroid)
            VALUES (%s, %s, %s)
            ON CONFLICT (article_id) DO UPDATE
              SET cluster_id = EXCLUDED.cluster_id,
                  sim_to_centroid = EXCLUDED.sim_to_centroid
        """, (article_id, cluster_id, sim))

def refresh_centroid(conn, cluster_id: int):
    """
    Recompute centroid as the mean of member embeddings (pgvector supports avg(vector)).
    """
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE news.story_cluster c
            SET centroid_vec = sub.avg_vec
            FROM (
              SELECT AVG(e.embedding) AS avg_vec
              FROM news.article_cluster ac
              JOIN news.article_embedding e ON e.article_id = ac.article_id
              WHERE ac.cluster_id = %s
            ) sub
            WHERE c.id = %s
        """, (cluster_id, cluster_id))

def embed_text(title: str, content: str) -> np.ndarray:
    # Concise representation: title + first ~1200 chars to stay near 512 tokens
    text = (title or "").strip()
    body = (content or "").strip()
    if body:
        body = body[:1200]
        text = f"{title.strip()}\n\n{body}" if title else body
    emb = model.encode([text], normalize_embeddings=True)[0]  # cosine-friendly
    return emb.astype(np.float32)

def process_batch(conn):
    items = fetch_unembedded_articles(conn)
    if not items:
        print("No unembedded parsed articles found.")
        return 0, 0, 0

    embedded = attached = created = 0

    for article_id, title, content in items:
        vec = embed_text(title, content)
        upsert_embedding(conn, article_id, vec)
        embedded += 1

        cluster_id, sim = find_best_cluster(conn, vec)
        if cluster_id is None or sim < SIM_THRESHOLD:
            # new story
            cluster_id = create_cluster(conn, vec)
            created += 1
            sim_to_centroid = 1.0  # identical to its own centroid
        else:
            sim_to_centroid = sim

        attach_article_to_cluster(conn, article_id, cluster_id, sim_to_centroid)
        # light centroid refresh (cheap enough; for scale, batch this)
        refresh_centroid(conn, cluster_id)
        attached += 1

    return embedded, attached, created

def main():
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        e, a, c = process_batch(conn)
        print(f"Done. Embedded: {e}, attached: {a}, new clusters: {c}")

if __name__ == "__main__":
    main()