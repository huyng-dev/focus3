import os
import json
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional
from sqlalchemy.orm import Session, contains_eager
from google.cloud import texttospeech
from google.api_core.exceptions import GoogleAPIError

from app.models.models import Article, Category, Source, AudioBriefing
from app.core.config import settings
from app.services.ai.processor import openrouter_client

logger = logging.getLogger(__name__)

LANGUAGE_MAP = {
    "vi": "Vietnamese",
    "en": "English"
}


def cleanup_old_audio_files(audio_dir: str) -> None:
    """Keep only the latest briefing file for each required region."""
    try:
        region_files = {
            "vn": [],
            "global": [],
        }
        other_files = []

        for file_name in os.listdir(audio_dir):
            if not file_name.lower().endswith(".mp3"):
                continue
            full_path = os.path.join(audio_dir, file_name)
            if os.path.isfile(full_path):
                lower_name = file_name.lower()
                if lower_name.endswith("_vn.mp3"):
                    region_files["vn"].append(full_path)
                elif lower_name.endswith("_global.mp3"):
                    region_files["global"].append(full_path)
                else:
                    other_files.append(full_path)

        files_to_keep = []

        # Keep the latest file for each region to ensure both endpoints have data.
        for region in ("vn", "global"):
            candidates = region_files[region]
            if not candidates:
                continue
            candidates.sort(key=os.path.getmtime, reverse=True)
            files_to_keep.append(candidates[0])

        # Keep one latest non-region file (if any) for backward compatibility naming.
        if other_files:
            other_files.sort(key=os.path.getmtime, reverse=True)
            files_to_keep.append(other_files[0])

        keep_set = set(files_to_keep)

        # Build delete list from all known files.
        all_files = []
        for region in ("vn", "global"):
            all_files.extend(region_files[region])
        all_files.extend(other_files)

        stale_files = [path for path in all_files if path not in keep_set]

        for stale_path in stale_files:
            try:
                os.remove(stale_path)
                logger.info(f"Removed stale audio file: {stale_path}")
            except Exception as remove_err:
                logger.warning(f"Failed to remove stale audio file {stale_path}: {remove_err}")
    except Exception as cleanup_err:
        logger.warning(f"Audio cleanup skipped due to error: {cleanup_err}")

def generate_daily_briefing(db: Session, region: str = "vn") -> Optional[AudioBriefing]:
    f"""
    Generates a daily podcast-style audio briefing based on the top articles for a given region.
    - Queries top 3 articles per category matching the region (similar to feed logic).
    - Uses OpenRouter to generate a podcast script.
    - Uses gTTS to generate an MP3 file.
    - Saves the MP3 file to the static directory and a record in the database.
    """
    logger.info(f"Starting daily audio briefing generation for region: {region}")
    
    # Preferred time window: articles from the last 24 hours
    time_threshold = datetime.now(timezone.utc) - timedelta(hours=24)
    # Maximum lookback (e.g., last 3 days for audio to keep it fresh)
    max_lookback_threshold = datetime.now(timezone.utc) - timedelta(days=3)

    try:
        categories = db.query(Category).all()
        briefing_payload = []
        
        for category in categories:
            # First attempt: Try to get recent summarized articles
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

            # Second attempt: Fill gaps with older summarized articles if recent ones are fewer than 3
            if len(articles) < 3:
                existing_ids = [a.id for a in articles]
                num_needed = 3 - len(articles)
                
                older_articles = (
                    db.query(Article)
                    .join(Source)
                    .options(contains_eager(Article.source))
                    .filter(
                        Article.category_id == category.id,
                        Article.ai_summary.isnot(None),
                        Article.published_at >= max_lookback_threshold, # Ensure articles are still somewhat recent
                        Article.id.not_in(existing_ids) if existing_ids else True,
                        Source.region == region,
                        Source.is_active == True
                    )
                    .order_by(Article.importance_score.desc())
                    .limit(num_needed)
                    .all()
                )
                articles.extend(older_articles)
            
            if articles:
                category_data = {
                    "category_name": category.name,
                    "articles": []
                }
                for article in articles:
                    summary_points = article.ai_summary.get("summary", []) if isinstance(article.ai_summary, dict) else []
                    category_data["articles"].append({
                        "title": article.title,
                        "summary": summary_points
                    })
                briefing_payload.append(category_data)
                
        if not briefing_payload:
            logger.info("No summarized articles found to generate a briefing.")
            return None
            
        # Host name and language based on region
        host_name = "Phương Mai" if region == "vn" else "James"
        target_lang_label = "Vietnamese" if region == "vn" else "English"
        
        # Step 3.3: Call LLM to generate script
        prompt = f"""
        You are the professional host named "{host_name}" of the Focus3 News Podcast ({region.upper()} Edition).
        Write a 3 to 5-minute script using the provided news summaries.
        CRITICAL: Output the response wrapped in <speak> tags.
        Insert a <break time="800ms"/> when transitioning between different news categories,
        and <break time="400ms"/> between separate news items.
        Use natural, conversational {target_lang_label}.
        DO NOT output any markdown blocks (like ```xml) or non-SSML text.
        
        News Summaries Payload:
        {json.dumps(briefing_payload, ensure_ascii=False, indent=2)}
        """
        
        logger.info("Calling OpenRouter for script generation...")
        try:
            response = openrouter_client.chat.completions.create(
                model="google/gemma-3-27b-it:free",
                messages=[
                    {"role": "user", "content": prompt}
                ],
                temperature=0.4
            )
        except Exception as primary_err:
            logger.warning(f"Primary model failed: {primary_err}. Falling back to google/gemma-3-12b-it:free")
            response = openrouter_client.chat.completions.create(
                model="google/gemma-3-12b-it:free",
                messages=[
                    {"role": "user", "content": prompt}
                ],
                temperature=0.4
            )
        
        script_text = response.choices[0].message.content.strip()
        if not script_text:
            raise ValueError("Empty script generated by OpenRouter")

        # Clean potential markdown wrapping and ensure strict SSML
        # Sometimes models wrap SSML in ```xml or ```ssml blocks
        if script_text.startswith("```"):
            # Remove the first line (```xml or similar) and the last line (```)
            lines = script_text.splitlines()
            if len(lines) > 2:
                script_text = "\n".join(lines[1:-1]).strip()
        
        # Ensure it starts with <speak> and ends with </speak>
        if not script_text.startswith("<speak>"):
            script_text = f"<speak>{script_text}"
        if not script_text.endswith("</speak>"):
            script_text = f"{script_text}</speak>"
            
        logger.info("Script successfully generated. Converting to audio using Google Cloud TTS...")
        
        # Step 3.4 & 3.5: TTS to MP3
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"briefing_{timestamp}_{region}.mp3"
        
        # Ensure directory exists
        audio_dir = os.path.join(os.getcwd(), "app", "static", "audio")
        os.makedirs(audio_dir, exist_ok=True)
        
        filepath = os.path.join(audio_dir, filename)
        
        try:
            voice_params = {
                "vn": {"language_code": "vi-VN", "name": "vi-VN-Wavenet-A"},
                "global": {"language_code": "en-US", "name": "en-US-Wavenet-D"}
            }
            selected_voice = voice_params.get(region, voice_params["vn"])

            client = texttospeech.TextToSpeechClient()
            synthesis_input = texttospeech.SynthesisInput(ssml=script_text)
            
            voice = texttospeech.VoiceSelectionParams(
                language_code=selected_voice["language_code"],
                name=selected_voice["name"]
            )
            
            audio_config = texttospeech.AudioConfig(
                audio_encoding=texttospeech.AudioEncoding.MP3,
                sample_rate_hertz=24000,
                speaking_rate=1.0
            )
            
            response_tts = client.synthesize_speech(
                input=synthesis_input, voice=voice, audio_config=audio_config
            )
            
            with open(filepath, "wb") as out:
                out.write(response_tts.audio_content)
                
            logger.info(f"Audio file saved locally to {filepath}")
        except GoogleAPIError as tts_err:
            logger.error(f"Google Cloud TTS API Error: {tts_err}")
            raise
        except Exception as e:
            logger.error(f"Unexpected error during TTS synthesis: {e}")
            raise
        
        # Step 3.6: Calculate duration & Save to DB
        word_count = len(script_text.split())
        estimated_duration = int(word_count / 130 * 60) # approx 130 WPM
        
        title_prefix = "Bản tin Focus3" if region == "vn" else "Focus3 Global News"
        audio_url = f"/static/audio/{filename}"
        
        briefing_record = AudioBriefing(
            title=f"{title_prefix} - {datetime.now().strftime('%d/%m/%Y')}",
            audio_url=audio_url,
            duration_seconds=estimated_duration,
            region=region
        )
        
        db.add(briefing_record)
        db.commit()
        db.refresh(briefing_record)

        # Keep one latest file per region so both region endpoints remain valid.
        cleanup_old_audio_files(audio_dir=audio_dir)
        
        logger.info(f"Audio briefing generated and saved to DB with ID: {briefing_record.id}")
        return briefing_record
        
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to generate audio briefing: {e}")
        return None
