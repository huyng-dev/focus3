import os
import sys

# Ensure the app directory is in the python path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from app.db.database import SessionLocal
from app.services.clustering import cluster_existing_articles

def main():
    print("Starting manual clustering process...")
    db = SessionLocal()
    try:
        summary = cluster_existing_articles(db)
        print("-" * 30)
        print("Clustering Complete!")
        print(f"Total articles processed: {summary['processed']}")
        print(f"New events created:       {summary['new_events']}")
        print(f"Assigned to existing:     {summary['assigned_to_existing']}")
        print("-" * 30)
    except Exception as e:
        print(f"Error during clustering: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    main()
