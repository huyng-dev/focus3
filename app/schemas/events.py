"""
Pydantic schemas for the Perspectives Radar feature.
"""

from pydantic import BaseModel, ConfigDict, computed_field
from typing import Optional
from uuid import UUID


# ─── Trending Events (horizontal scroll) ────────────────────────────────────────

class MiniSentiment(BaseModel):
    """Percentage breakdown of stances within an event."""
    critical_pct: float
    objective_pct: float
    supportive_pct: float


class TrendingEventItem(BaseModel):
    """One card in the horizontal "Trending Events" scroll."""
    event_id: UUID
    title: str
    thumbnail_url: Optional[str] = None
    total_articles: int
    mini_sentiment: MiniSentiment


# ─── Event Detail / Radar ───────────────────────────────────────────────────────

class StanceCount(BaseModel):
    """Count + percentage for a single stance."""
    count: int
    percentage: float


class SentimentDistribution(BaseModel):
    """Breakdown of article stances for an event."""
    total: int
    critical: StanceCount
    objective: StanceCount
    supportive: StanceCount


class RadarAggregate(BaseModel):
    """Average radar metrics across all articles in the event."""
    impact: float
    fact: float
    opinion: float
    bias: float
    sensationalism: float


class RepresentativeArticle(BaseModel):
    """Minimal info for the top article of a given stance."""
    source_name: Optional[str] = None
    title: str
    url: str


class RepresentativeArticles(BaseModel):
    """Top article per stance."""
    critical: Optional[RepresentativeArticle] = None
    objective: Optional[RepresentativeArticle] = None
    supportive: Optional[RepresentativeArticle] = None


class RadarDetailResponse(BaseModel):
    """Full response for GET /api/events/{event_id}/perspectives."""
    event_id: UUID
    event_title: str
    sentiment_distribution: SentimentDistribution
    radar_aggregate: RadarAggregate
    representative_articles: RepresentativeArticles
