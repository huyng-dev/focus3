"""
FastAPI endpoints for the Perspectives Radar feature.

GET /api/events/trending          — trending events for horizontal scroll
GET /api/events/{event_id}/perspectives — detail + radar chart data
POST /api/events/cluster          — trigger the clustering backfill
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, func, case, and_
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.models.models import Event, Article, Source
from app.schemas.events import (
    TrendingEventItem,
    MiniSentiment,
    RadarDetailResponse,
    SentimentDistribution,
    StanceCount,
    RadarAggregate,
    RepresentativeArticle,
    RepresentativeArticles,
)
from app.services.clustering import cluster_existing_articles

router = APIRouter()


# ─── Endpoint 1: Trending Events ────────────────────────────────────────────────
@router.get("/trending", response_model=list[TrendingEventItem])
def get_trending_events(db: Session = Depends(get_db)):
    """
    List events that have >= 3 articles, ordered by total_articles descending.

    For each event the response includes:
      - thumbnail_url  → grabbed from the most-recently-published article
      - mini_sentiment → percentage of CRITICAL / OBJECTIVE / SUPPORTIVE articles
    """

    total_col = func.count(Article.id).label("total_articles")
    critical_col = func.count(
        case((Article.stance == "CRITICAL", 1))
    ).label("critical_count")
    objective_col = func.count(
        case((Article.stance == "OBJECTIVE", 1))
    ).label("objective_count")
    supportive_col = func.count(
        case((Article.stance == "SUPPORTIVE", 1))
    ).label("supportive_count")

    # Sub-query: most-recent article per event (for thumbnail)
    latest_article_sq = (
        select(
            Article.event_id,
            Article.thumbnail_url,
            func.row_number()
            .over(partition_by=Article.event_id, order_by=Article.published_at.desc())
            .label("rn"),
        )
        .where(Article.event_id.isnot(None))
        .subquery("latest_article")
    )

    stmt = (
        select(
            Event.id.label("event_id"),
            Event.title,
            latest_article_sq.c.thumbnail_url,
            total_col,
            critical_col,
            objective_col,
            supportive_col,
        )
        .join(Article, Article.event_id == Event.id)
        .outerjoin(
            latest_article_sq,
            and_(
                latest_article_sq.c.event_id == Event.id,
                latest_article_sq.c.rn == 1,
            ),
        )
        .group_by(Event.id, Event.title, latest_article_sq.c.thumbnail_url)
        .having(total_col >= 3)
        .order_by(total_col.desc())
    )

    rows = db.execute(stmt).all()

    results: list[TrendingEventItem] = []
    for row in rows:
        total = row.total_articles or 1  # guard against division by zero
        results.append(
            TrendingEventItem(
                event_id=row.event_id,
                title=row.title,
                thumbnail_url=row.thumbnail_url,
                total_articles=row.total_articles,
                mini_sentiment=MiniSentiment(
                    critical_pct=round(row.critical_count / total * 100, 1),
                    objective_pct=round(row.objective_count / total * 100, 1),
                    supportive_pct=round(row.supportive_count / total * 100, 1),
                ),
            )
        )

    return results


# ─── Endpoint 2: Event Detail & Radar Chart ─────────────────────────────────────
@router.get("/{event_id}/perspectives", response_model=RadarDetailResponse)
def get_event_perspectives(event_id: UUID, db: Session = Depends(get_db)):
    """
    Return aggregated radar metrics and sentiment distribution for a single event,
    plus one representative article per stance.
    """

    # ── Validate event exists ─────────────────────────────────────────────────
    event = db.get(Event, event_id)
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event {event_id} not found.",
        )

    # ── Aggregation query ─────────────────────────────────────────────────────
    agg_stmt = (
        select(
            func.count(Article.id).label("total"),
            func.count(case((Article.stance == "CRITICAL", 1))).label("critical_count"),
            func.count(case((Article.stance == "OBJECTIVE", 1))).label("objective_count"),
            func.count(case((Article.stance == "SUPPORTIVE", 1))).label("supportive_count"),
            func.avg(Article.radar_metrics["impact"].as_float()).label("avg_impact"),
            func.avg(Article.radar_metrics["fact"].as_float()).label("avg_fact"),
            func.avg(Article.radar_metrics["opinion"].as_float()).label("avg_opinion"),
            func.avg(Article.radar_metrics["bias"].as_float()).label("avg_bias"),
            func.avg(Article.radar_metrics["sensationalism"].as_float()).label("avg_sensationalism"),
        )
        .where(Article.event_id == event_id)
    )
    agg = db.execute(agg_stmt).first()

    total = agg.total or 0
    if total == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Event has no articles.",
        )

    # ── Sentiment distribution ────────────────────────────────────────────────
    def _stance_count(count: int) -> StanceCount:
        return StanceCount(
            count=count,
            percentage=round(count / total * 100, 1),
        )

    sentiment = SentimentDistribution(
        total=total,
        critical=_stance_count(agg.critical_count),
        objective=_stance_count(agg.objective_count),
        supportive=_stance_count(agg.supportive_count),
    )

    # ── Radar aggregate ──────────────────────────────────────────────────────
    radar = RadarAggregate(
        impact=round(agg.avg_impact or 0, 1),
        fact=round(agg.avg_fact or 0, 1),
        opinion=round(agg.avg_opinion or 0, 1),
        bias=round(agg.avg_bias or 0, 1),
        sensationalism=round(agg.avg_sensationalism or 0, 1),
    )

    # ── Representative articles (top 1 per stance by importance_score) ──────
    def _top_article_for_stance(stance: str) -> RepresentativeArticle | None:
        stmt = (
            select(Article, Source.name.label("source_name"))
            .outerjoin(Source, Source.id == Article.source_id)
            .where(Article.event_id == event_id, Article.stance == stance)
            .order_by(Article.importance_score.desc())
            .limit(1)
        )
        row = db.execute(stmt).first()
        if row is None:
            return None
        article = row.Article
        return RepresentativeArticle(
            source_name=row.source_name,
            title=article.title,
            url=article.original_url,
        )

    representatives = RepresentativeArticles(
        critical=_top_article_for_stance("CRITICAL"),
        objective=_top_article_for_stance("OBJECTIVE"),
        supportive=_top_article_for_stance("SUPPORTIVE"),
    )

    return RadarDetailResponse(
        event_id=event.id,
        event_title=event.title,
        sentiment_distribution=sentiment,
        radar_aggregate=radar,
        representative_articles=representatives,
    )


# ─── Utility: trigger clustering ────────────────────────────────────────────────
@router.post("/cluster")
def trigger_clustering(db: Session = Depends(get_db)):
    """Manually trigger the article → event clustering backfill."""
    summary = cluster_existing_articles(db)
    return {"message": "Clustering complete.", "summary": summary}
