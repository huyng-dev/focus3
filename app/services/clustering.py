"""
Clustering service for the Perspectives Radar feature.

Groups articles into events based on cosine similarity of their content embeddings
using pgvector, and backfills mock stance + radar_metrics for UI rendering.
"""

import random
import logging
import numpy as np
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.models import Article, Event

logger = logging.getLogger(__name__)

# ─── Constants ──────────────────────────────────────────────────────────────────
COSINE_DISTANCE_THRESHOLD = 0.15
STANCES = ["CRITICAL", "OBJECTIVE", "SUPPORTIVE"]
RADAR_KEYS = ["impact", "fact", "opinion", "bias", "sensationalism"]


def _random_radar_metrics() -> dict:
    """Generate mock radar metrics with values 0-100."""
    return {key: random.randint(0, 100) for key in RADAR_KEYS}


def _random_stance() -> str:
    """Pick a random stance label."""
    return random.choice(STANCES)


def _recalculate_event_embedding(db: Session, event: Event) -> None:
    """
    Recalculate the event embedding as the mean of all its articles' embeddings.
    Uses numpy for vector averaging, then writes back through raw SQL
    to avoid ORM serialisation issues with pgvector.
    """
    stmt = (
        select(Article.content_embedding)
        .where(
            Article.event_id == event.id,
            Article.content_embedding.isnot(None),
        )
    )
    rows = db.execute(stmt).scalars().all()

    if not rows:
        return

    vectors = [np.array(row, dtype=np.float64) for row in rows]
    avg_vector = np.mean(vectors, axis=0).astype(float).tolist()

    # Use text() to set the vector directly — avoids type-coercion issues
    db.execute(
        text("UPDATE events SET event_embedding = CAST(:emb AS vector) WHERE id = :eid"),
        {"emb": str(avg_vector), "eid": str(event.id)},
    )


def _find_closest_event(
    db: Session,
    embedding: list,
    threshold: float = COSINE_DISTANCE_THRESHOLD,
) -> Event | None:
    """
    Query the events table for the nearest event by cosine distance.
    Returns the Event if within threshold, otherwise None.

    Uses pgvector's `<=>` (cosine distance) operator.
    """
    # Ensure embedding is a plain list of floats (no numpy types)
    clean_emb = [float(x) for x in embedding]

    result = db.execute(
        text(
            """
            SELECT id, (event_embedding <=> CAST(:emb AS vector)) AS distance
            FROM events
            WHERE event_embedding IS NOT NULL
            ORDER BY distance ASC
            LIMIT 1
            """
        ),
        {"emb": str(clean_emb)},
    ).first()

    if result is None or result.distance > threshold:
        return None

    return db.get(Event, result.id)


# ─── Main entry point ──────────────────────────────────────────────────────────
def cluster_existing_articles(db: Session) -> dict:
    """
    One-shot backfill: assign every un-clustered article to an Event,
    creating new events as needed.

    Returns a summary dict with counts for logging / API confirmation.
    """
    # 1. Fetch articles that are unassigned and have an embedding
    stmt = (
        select(Article)
        .where(
            Article.event_id.is_(None),
            Article.content_embedding.isnot(None),
        )
        .order_by(Article.published_at.asc())  # oldest first → stable clustering
    )
    articles = db.execute(stmt).scalars().all()

    if not articles:
        logger.info("clustering: no un-clustered articles found.")
        return {"processed": 0, "new_events": 0, "assigned_to_existing": 0}

    logger.info("clustering: processing %d articles …", len(articles))

    new_events_count = 0
    assigned_existing_count = 0

    for article in articles:
        embedding = list(article.content_embedding)
        # Clean embedding for SQL
        clean_emb = [float(x) for x in embedding]

        # 2. Try to find a close event
        closest_event = _find_closest_event(db, clean_emb)

        if closest_event is not None:
            # ── Assign to existing event ──────────────────────────────────
            article.event_id = closest_event.id
            assigned_existing_count += 1
            # Flush so the recalculation query picks up the new article
            db.flush()
            _recalculate_event_embedding(db, closest_event)
        else:
            # ── Create a brand-new event ──────────────────────────────────
            new_event = Event(title=f"Event: {article.title[:450]}")
            db.add(new_event)
            db.flush()  # populate new_event.id

            article.event_id = new_event.id

            # Set event embedding = article embedding via raw SQL
            db.execute(
                text("UPDATE events SET event_embedding = CAST(:emb AS vector) WHERE id = :eid"),
                {"emb": str(clean_emb), "eid": str(new_event.id)},
            )
            new_events_count += 1

        # 3. Backfill mock stance & radar metrics
        article.stance = _random_stance()
        article.radar_metrics = _random_radar_metrics()

    db.commit()

    summary = {
        "processed": len(articles),
        "new_events": new_events_count,
        "assigned_to_existing": assigned_existing_count,
    }
    logger.info("clustering: done — %s", summary)
    return summary
