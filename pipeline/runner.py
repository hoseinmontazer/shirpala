import argparse
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from .config import DAILY_MAX_POSTS, ORIGINAL_POSTS_PER_RUN, SCHEDULE_TIME, SCHEDULE_TIMES, RUN_ON_STARTUP, SLOT_CATCHUP_MAX_HOURS, AUDIT_MIN_SCORE, TTS_ENABLED, LLM_PROVIDER, TELEGRAM_ENABLED, TELEGRAM_SEND_QUIZ, DB_PATH
from .db import init_db, get_stats, get_published_counts_by_source, get_fetched_candidates, slot_already_started, mark_slot_started
from .fetcher import fetch_new_articles, select_diverse_articles, enrich_with_source_metadata
from .translator import translate_article
from .original_generator import pick_next_original_topics, generate_original_post
from .quiz_generator import generate_daily_quiz
from .auditor import audit_and_clean_post
from .publisher import publish_post
from .audio_generator import generate_post_audio
from .transcriber import transcribe_audio_file
from .cover_generator import resolve_post_covers, backfill_all_covers
from .telegram_publisher import broadcast_to_telegram, send_telegram_quiz, test_telegram_connection

def _process_prepared_post(
    translation: Dict[str, Any],
    source_url: str,
    article_id: Optional[int],
    image_url: str,
    enable_tts: bool,
) -> Tuple[bool, bool]:
    """Audit, synthesize audio, resolve relevant cover images, publish to Hugo, and broadcast to Telegram."""
    print("[Step 3/5] Running Quality & Schema Audit...")
    is_approved, score, audited_post, audit_notes = audit_and_clean_post(
        post_data=translation,
        source_url=source_url,
        min_score=AUDIT_MIN_SCORE,
    )
    # Preserve optional metadata (e.g. hook, telegram_bullets, code_snippet, content_kind)
    post_format = translation.get("content_kind") or audited_post.get("content_kind") or "deep_dive"
    audited_post["content_kind"] = post_format
    if isinstance(translation.get("fa"), dict) and isinstance(audited_post.get("fa"), dict):
        for extra_k in ("hook", "telegram_bullets", "code_snippet", "audio_script"):
            if translation["fa"].get(extra_k) and not audited_post["fa"].get(extra_k):
                audited_post["fa"][extra_k] = translation["fa"][extra_k]
    if isinstance(translation.get("en"), dict) and isinstance(audited_post.get("en"), dict):
        if translation["en"].get("audio_script") and not audited_post["en"].get("audio_script"):
            audited_post["en"]["audio_script"] = translation["en"]["audio_script"]

    for note in audit_notes:
        print(f"  • {note}")

    audio_urls = {}
    slug = audited_post.get("slug", "post")
    if enable_tts and is_approved:
        print("[Step 4/5] Generating Audio Podcast versions...")
        if "fa" in audited_post:
            fa_input = dict(audited_post["fa"])
            fa_input["slug"] = slug
            fa_input["source_name"] = audited_post.get("source_name", "")
            try:
                audio_urls["fa"] = generate_post_audio(fa_input, lang="fa")
            except Exception as e:
                print(f"⚠️ FA Audio generation warning: {e}")

        if "en" in audited_post:
            en_input = dict(audited_post["en"])
            en_input["slug"] = slug
            en_input["source_name"] = audited_post.get("source_name", "")
            try:
                audio_urls["en"] = generate_post_audio(en_input, lang="en")
            except Exception as e:
                print(f"⚠️ EN Audio generation warning: {e}")
    else:
        print("[Step 4/5] Audio generation skipped (TTS disabled or post not approved).")

    # Resolve/download source image OR generate topic-aware per-post cover BEFORE publishing
    cover_info: Dict[str, Any] = {}
    try:
        _fa_meta = audited_post.get("fa") or {}
        _en_meta = audited_post.get("en") or {}
        cover_info = resolve_post_covers(
            slug=slug,
            fa_title=_fa_meta.get("title", ""),
            en_title=_en_meta.get("title", ""),
            tags=_fa_meta.get("tags", []) or [],
            post_format=post_format,
            source_name=audited_post.get("source_name", ""),
            image_url=image_url,
        )
    except Exception as _e:
        print(f"⚠️ Cover generation warning: {_e}")

    print(f"[Step 5/5] Publishing to Hugo (Approved: {is_approved}, Score: {score}/100, Format: {post_format})...")
    result_files = publish_post(
        post_data=audited_post,
        is_approved=is_approved,
        audit_score=score,
        audit_notes=audit_notes,
        article_id=article_id,
        audio_url=audio_urls,
        cover_urls={"fa": cover_info.get("fa_cover"), "en": cover_info.get("en_cover")},
    )

    if is_approved:
        if isinstance(result_files, dict):
            fa_aud = f" [FA Audio: {audio_urls.get('fa')}]" if audio_urls.get("fa") else ""
            en_aud = f" [EN Audio: {audio_urls.get('en')}]" if audio_urls.get("en") else ""
            print(f"🎉 Successfully Published Bilingual Article ({slug}):")
            print(f"   • FA: {result_files['fa'].name}{fa_aud}")
            print(f"   • EN: {result_files['en'].name}{en_aud}")
        else:
            print(f"🎉 Successfully Published: {result_files.name}")

        try:
            broadcast_to_telegram(
                post_data=audited_post,
                audio_urls=audio_urls,
                slug=slug,
                image_url=image_url,
                cover_image=cover_info.get("telegram_image"),
            )
        except Exception as e:
            print(f"⚠️ Telegram broadcast warning: {e}")
        return True, False

    if isinstance(result_files, dict):
        print(f"⚠️ Flagged as Drafts: {result_files['fa'].name}, {result_files['en'].name}")
    else:
        print(f"⚠️ Flagged as Draft for Manual Review: {result_files.name}")
    return False, True


def run_pipeline(
    limit: int = DAILY_MAX_POSTS,
    enable_tts: bool = TTS_ENABLED,
    send_quiz: bool = True,
    skip_original: bool = False,
):
    """Execute one complete cycle of original authoring, fetching, translating, auditing, and publishing."""
    print("=" * 60)
    print(f"🚀 Shirpala Pipeline Started at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"📋 Config: Provider={LLM_PROVIDER}, Daily Limit={limit}, Original Quota={ORIGINAL_POSTS_PER_RUN}, Min Audit Score={AUDIT_MIN_SCORE}, TTS={enable_tts}")
    print("=" * 60)

    init_db()

    published_count = 0
    flagged_count = 0
    processed_count = 0

    # Part A: Original high-engagement posts (A vs B / 3AM War Story + 2-host podcast)
    orig_quota = 0 if skip_original else min(max(0, ORIGINAL_POSTS_PER_RUN), limit)
    original_topics = pick_next_original_topics(limit=orig_quota) if orig_quota > 0 else []
    for topic in original_topics:
        processed_count += 1
        print("-" * 50)
        print(f"Authoring Original ({topic['kind']}): {topic['title']}")
        try:
            translation = generate_original_post(topic)
            pub, flg = _process_prepared_post(
                translation=translation,
                source_url="",
                article_id=translation.get("article_id"),
                image_url="",
                enable_tts=enable_tts,
            )
            published_count += int(pub)
            flagged_count += int(flg)
        except Exception as e:
            print(f"❌ Original generation error: {e}")

    # Part B: Diverse external engineering articles for remaining daily slots
    remaining_quota = max(0, limit - len(original_topics))
    if remaining_quota > 0:
        print("\n[Step 1/5] Fetching new articles from configured sources...")
        new_articles = fetch_new_articles(limit_per_source=2)
        backlog_articles = enrich_with_source_metadata(get_fetched_candidates(limit=40))
        candidates = new_articles + backlog_articles
        if candidates:
            published_counts = get_published_counts_by_source()
            selected_articles = select_diverse_articles(
                candidates,
                limit=remaining_quota,
                published_counts=published_counts,
                max_per_source=1,
            )
            print(f"✅ Selected {len(selected_articles)} diverse article(s) for remaining slots.\n")

            for idx, article in enumerate(selected_articles, 1):
                processed_count += 1
                print("-" * 50)
                print(f"Processing ({idx}/{len(selected_articles)}): {article['title']}")
                print(f"Source: {article['source_name']} | URL: {article['url']}")

                print("[Step 2/5] Translating and adapting into Persian & English...")
                try:
                    translation = translate_article(article)
                except Exception as e:
                    print(f"❌ Translation error: {e}")
                    continue

                image_url = article.get("image_url") or ""
                if not image_url and article.get("url"):
                    from .fetcher import extract_article_image
                    image_url = extract_article_image(article["url"])

                pub, flg = _process_prepared_post(
                    translation=translation,
                    source_url=article["url"],
                    article_id=article.get("article_id"),
                    image_url=image_url,
                    enable_tts=enable_tts,
                )
                published_count += int(pub)
                flagged_count += int(flg)
        else:
            print("ℹ️ No new unread articles found across sources.")

    # Part C: Interactive Telegram Technical Quiz (sendPoll)
    if TELEGRAM_ENABLED and TELEGRAM_SEND_QUIZ and send_quiz:
        try:
            quiz = generate_daily_quiz()
            if quiz:
                send_telegram_quiz(
                    question=quiz["question"],
                    options=quiz["options"],
                    correct_option_id=quiz["correct_option_id"],
                    explanation=quiz.get("explanation", ""),
                )
        except Exception as e:
            print(f"⚠️ Daily quiz warning: {e}")

    print("\n" + "=" * 60)
    print("📊 Pipeline Execution Summary:")
    print(f"  • Processed: {processed_count}")
    print(f"  • Published (Live): {published_count}")
    print(f"  • Flagged (Draft): {flagged_count}")
    print("=" * 60)

def run_scheduled_daemon(schedule_times: Optional[List[str]] = None):
    """Run the pipeline across several UTC time slots each day (spread publishing).

    - First slot publishes the day's original post; every other slot one source post.
    - Last slot also sends the daily quiz.
    - Slots are tracked per-date in the DB, so a container restart never double-posts.
    - Missed slots (container was down) catch up on the next tick, same day.
    """
    if not schedule_times:
        schedule_times = SCHEDULE_TIMES or [SCHEDULE_TIME]
    schedule_times = sorted({t.strip() for t in schedule_times if t.strip()})
    last_idx = len(schedule_times) - 1
    print(f"⏰ Shirpala Multi-Slot Daemon active: {', '.join(schedule_times)} UTC "
          f"({len(schedule_times)} posts/day + daily quiz).")
    init_db()
    try:
        backfill_all_covers(fetch_remote=False)
    except Exception as e:
        print(f"⚠️ Startup cover backfill warning: {e}")

    if RUN_ON_STARTUP:
        print("Running startup warm-up (1 source post, no original, no quiz)...")
        try:
            run_pipeline(limit=1, skip_original=True, send_quiz=False)
        except Exception as e:
            print(f"❌ Startup warm-up error: {e}")

    while True:
        now = datetime.utcnow()
        now_minutes = now.hour * 60 + now.minute
        today = now.strftime("%Y-%m-%d")
        for idx, slot in enumerate(schedule_times):
            try:
                sh, sm = (int(x) for x in slot.split(":"))
            except ValueError:
                print(f"⚠️ Ignoring malformed slot time: {slot}")
                continue
            if sh * 60 + sm > now_minutes:
                continue
            slot_key = f"{today}-{idx}"
            if slot_already_started(slot_key, DB_PATH):
                continue
            age_hours = (now_minutes - (sh * 60 + sm)) / 60.0
            if age_hours > SLOT_CATCHUP_MAX_HOURS:
                print(f"⏭️ Slot {idx + 1}/{len(schedule_times)} at {slot} UTC is {age_hours:.1f}h old — dropping (no catch-up).")
                mark_slot_started(slot_key, DB_PATH)
                continue
            print(f"\n⏰ Slot {idx + 1}/{len(schedule_times)} due at {slot} UTC "
                  f"(now {now.strftime('%H:%M')} UTC) — running.")
            mark_slot_started(slot_key, DB_PATH)
            try:
                run_pipeline(
                    limit=1,
                    skip_original=(idx != 0),
                    send_quiz=(idx == last_idx),
                )
            except Exception as e:
                print(f"❌ Scheduled slot error: {e}")
            break  # re-scan from the top after a slot run
        time.sleep(30)

def audit_single_file(file_path_str: str):
    """Audit an existing markdown file in the content directory."""
    path = Path(file_path_str)
    if not path.exists():
        print(f"❌ File not found: {path}")
        sys.exit(1)

    raw_text = path.read_text(encoding="utf-8")
    body = raw_text
    title = path.stem
    desc = ""
    tags = []

    if raw_text.startswith("+++"):
        parts = raw_text.split("+++", 2)
        if len(parts) >= 3:
            fm_text, body = parts[1], parts[2]
            for line in fm_text.splitlines():
                if line.startswith("title ="):
                    title = line.split("=", 1)[1].strip().strip('"\'')
                elif line.startswith("description ="):
                    desc = line.split("=", 1)[1].strip().strip('"\'')
    elif raw_text.startswith("---"):
        parts = raw_text.split("---", 2)
        if len(parts) >= 3:
            fm_text, body = parts[1], parts[2]
            for line in fm_text.splitlines():
                if line.startswith("title:"):
                    title = line.split(":", 1)[1].strip().strip('"\'')
                elif line.startswith("link:"):
                    desc = line.split(":", 1)[1].strip().strip('"\'')

    post_data = {
        "title": title,
        "description": desc,
        "slug": path.stem,
        "tags": tags,
        "categories": ["Tech"],
        "content_markdown": body
    }

    is_approved, score, cleaned, notes = audit_and_clean_post(post_data)
    print(f"\n🔍 Audit Report for {path.name}:")
    print(f"Score: {score}/100 | Approved: {is_approved}")
    for n in notes:
        print(f"  • {n}")

def show_stats():
    """Display statistics from SQLite."""
    init_db()
    stats = get_stats()
    print("\n📊 Shirpala Pipeline Database Statistics:")
    if not stats:
        print("  (Database is empty. No articles processed yet.)")
    else:
        for status, count in stats.items():
            print(f"  • {status}: {count}")

def main():
    parser = argparse.ArgumentParser(description="Shirpala Daily Automated Ingestion & Publishing Pipeline")
    subparsers = parser.add_subparsers(dest="command")

    # Command: run
    run_parser = subparsers.add_parser("run", help="Run the pipeline once")
    run_parser.add_argument("--limit", type=int, default=DAILY_MAX_POSTS, help="Maximum posts to process")
    run_parser.add_argument("--no-tts", action="store_true", help="Disable audio TTS generation")

    # Command: schedule (daemon)
    sched_parser = subparsers.add_parser("schedule", help="Run continuously across daily time slots")
    sched_parser.add_argument("--time", type=str, default=None, help="Daily time in HH:MM UTC (single slot)")
    sched_parser.add_argument("--times", type=str, default=None, help="Comma-separated HH:MM UTC slots, e.g. 08:30,11:30,14:30,17:00,18:00")

    # Command: audit-file
    audit_parser = subparsers.add_parser("audit-file", help="Audit an existing markdown file")
    audit_parser.add_argument("file", type=str, help="Path to markdown file")

    # Command: transcribe
    trans_parser = subparsers.add_parser("transcribe", help="Transcribe an audio file using Whisper")
    trans_parser.add_argument("audio_file", type=str, help="Path to audio file")
    trans_parser.add_argument("--lang", type=str, default=None, help="Language code (e.g. en, fa)")

    # Command: stats
    subparsers.add_parser("stats", help="Show pipeline database statistics")

    # Command: telegram-test
    subparsers.add_parser("telegram-test", help="Test Telegram Bot credentials and channel message delivery")

    # Command: backfill-covers
    bf_parser = subparsers.add_parser("backfill-covers", help="Generate/attach covers for existing posts missing featuredImage")
    bf_parser.add_argument("--fetch-remote", action="store_true", help="Attempt downloading remote og:image via proxy before generating covers")

    args = parser.parse_args()

    if args.command == "run" or args.command is None:
        limit = getattr(args, "limit", DAILY_MAX_POSTS)
        enable_tts = not getattr(args, "no_tts", False)
        run_pipeline(limit=limit, enable_tts=enable_tts)
    elif args.command == "schedule":
        if getattr(args, "times", None):
            times = [t for t in args.times.split(",") if t.strip()]
        elif getattr(args, "time", None):
            times = [args.time]
        else:
            times = None  # fall back to config SCHEDULE_TIMES / SCHEDULE_TIME
        run_scheduled_daemon(times)
    elif args.command == "audit-file":
        audit_single_file(args.file)
    elif args.command == "transcribe":
        text = transcribe_audio_file(Path(args.audio_file), language=args.lang)
        if text:
            print("\n📝 Transcription:")
            print(text)
    elif args.command == "stats":
        show_stats()
    elif args.command == "telegram-test":
        test_telegram_connection()
    elif args.command == "backfill-covers":
        backfill_all_covers(fetch_remote=getattr(args, "fetch_remote", False))

if __name__ == "__main__":
    main()
