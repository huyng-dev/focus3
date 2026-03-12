import sys
import os

# Make sure Python can recognize the root directory of the project
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sqlalchemy.orm import Session
from app.db.database import SessionLocal
from app.models.models import Category, Source

# 1. English Categories (Source of Truth)
CATEGORIES = [
    {"slug": "technology", "name": "Technology"},
    {"slug": "finance", "name": "Finance & Business"},
    {"slug": "ai-robotics", "name": "AI & Robotics"},
]

# 2. Global Sources (Labeled for Perspective Radar)
SOURCES = [
    # ==========================================
    # CATEGORY: TECHNOLOGY
    # ==========================================
    {
        "name": "Ars Technica",
        "base_url": "https://arstechnica.com",
        "trust_score": 9.5,
        "slant": "analytical",
        "region": "global",
        "language": "en"
    },
    {
        "name": "TechCrunch",
        "base_url": "https://techcrunch.com",
        "trust_score": 8.5,
        "slant": "analytical",
        "region": "global",
        "language": "en"
    },
    {
        "name": "The Verge",
        "base_url": "https://www.theverge.com",
        "trust_score": 8.0,
        "slant": "populist",
        "region": "global",
        "language": "en"
    },

    # ==========================================
    # CATEGORY: FINANCE & BUSINESS
    # ==========================================
    {
        "name": "CNBC",
        "base_url": "https://www.cnbc.com",
        "trust_score": 8.5,
        "slant": "objective",
        "region": "global",
        "language": "en"
    },
    {
        "name": "Yahoo Finance",
        "base_url": "https://finance.yahoo.com",
        "trust_score": 8.0,
        "slant": "populist",
        "region": "global",
        "language": "en"
    },
    {
        "name": "MarketWatch",
        "base_url": "https://www.marketwatch.com",
        "trust_score": 8.5,
        "slant": "analytical",
        "region": "global",
        "language": "en"
    },

    # ==========================================
    # CATEGORY: AI & ROBOTICS
    # ==========================================
    {
        "name": "MIT Technology Review",
        "base_url": "https://www.technologyreview.com",
        "trust_score": 9.5,
        "slant": "academic",
        "region": "global",
        "language": "en"
    },
    {
        "name": "IEEE Spectrum",
        "base_url": "https://spectrum.ieee.org",
        "trust_score": 9.5,
        "slant": "objective",
        "region": "global",
        "language": "en"
    },
    {
        "name": "Artificial Intelligence News",
        "base_url": "https://www.artificialintelligence-news.com",
        "trust_score": 8.0,
        "slant": "analytical",
        "region": "global",
        "language": "en"
    }
]

def seed_database():
    db: Session = SessionLocal()
    try:
        print("Seeding Categories (English)...")
        for cat_data in CATEGORIES:
            existing_cat = db.query(Category).filter(Category.slug == cat_data["slug"]).first()
            if not existing_cat:
                new_cat = Category(**cat_data)
                db.add(new_cat)
            else:
                # Update name if it was previously saved differently
                existing_cat.name = cat_data["name"]

        print("Seeding Sources (Global)...")
        for source_data in SOURCES:
            existing_source = db.query(Source).filter(Source.base_url == source_data["base_url"]).first()
            if not existing_source:
                new_source = Source(**source_data)
                db.add(new_source)
            else:
                # Update metadata for existing sources to ensure consistency
                existing_source.trust_score = source_data["trust_score"]
                existing_source.slant = source_data["slant"]
                existing_source.region = source_data["region"]
                existing_source.language = source_data["language"]

        # Commit entire transaction
        db.commit()
        print("✅ Completed seeding global data for Focus3 system.")

    except Exception as e:
        db.rollback()
        print(f"❌ Transaction error during seeding: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    seed_database()
