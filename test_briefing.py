from app.db.database import SessionLocal
from app.services.ai.audio_briefing import generate_daily_briefing
def test_briefing():
    db = SessionLocal()
    try:
        print("Starting manual briefing generation...")
        result1 = generate_daily_briefing(db, region="vn")
        result2 = generate_daily_briefing(db, region="global")
        if result1:
            print(f"Success! Briefing created: {result1.audio_url}")
        else:
            print("Failed to generate briefing (maybe no articles?)")
        if result2:
            print(f"Success! Briefing created: {result2.audio_url}")
        else:
            print("Failed to generate briefing (maybe no articles?)")
    finally:
        db.close()
if __name__ == "__main__":
    test_briefing()