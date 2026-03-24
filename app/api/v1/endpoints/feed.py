from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session, contains_eager
from sqlalchemy import func
from typing import List
from datetime import datetime, timezone, timedelta

from app.db.database import get_db
from app.models.models import Category, Article, Source
from app.schemas.feed import CategoryFeed

router = APIRouter()

@router.get("", response_model=List[CategoryFeed])
def get_feed(
    region: str = Query("vn", description="Region to filter articles by"),
    hours: int = Query(24, description="Time window in hours to fetch recent articles"),
    db: Session = Depends(get_db)
):
    """
    Get the top 3 articles for each category, formatted for the Bento Grid layout on the frontend.
    Focuses on recent articles (default 24h) with high importance scores.
    """
    # Calculate time thresholds
    time_threshold = datetime.now(timezone.utc) - timedelta(hours=hours)
    # Maximum lookback period (e.g., 7 days) to ensure articles aren't too old
    max_lookback_threshold = datetime.now(timezone.utc) - timedelta(days=7)

    # 2a. Query all active categories
    categories = db.query(Category).all()
    
    # 2b. Initialize empty list for response
    feed_response = []
    
    # 2c. Loop through each category
    for category in categories:
        # First attempt: Query recent articles (last X hours)
        articles = (
            db.query(Article)
            .join(Source)
            .options(contains_eager(Article.source))
            .filter(
                Article.category_id == category.id,
                Article.ai_summary.isnot(None),
                Article.published_at >= time_threshold,
                Source.region == region,
                Source.is_active == True
            )
            .order_by(Article.importance_score.desc())
            .limit(3)
            .all()
        )
        
        # Second attempt: If not enough recent articles, fill up with older articles (but within max_lookback)
        if len(articles) < 3:
            existing_ids = [a.id for a in articles]
            remaining_needed = 3 - len(articles)
            
            older_articles = (
                db.query(Article)
                .join(Source)
                .options(contains_eager(Article.source))
                .filter(
                    Article.category_id == category.id,
                    Article.ai_summary.isnot(None),
                    Article.published_at >= max_lookback_threshold, # Limit how far back we go
                    Article.id.not_in(existing_ids) if existing_ids else True,
                    Source.region == region,
                    Source.is_active == True
                )
                .order_by(Article.importance_score.desc())
                .limit(remaining_needed)
                .all()
            )
            articles.extend(older_articles)
        
        # 2h. If category has articles, append to response
        if articles:
            feed_response.append({
                "id": category.id,
                "slug": category.slug,
                "name": category.name,
                "articles": articles
            })
            
    # 2i. Return the grouped list
    return feed_response
