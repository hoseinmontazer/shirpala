"""Regenerate FA podcast audio for ALL published posts.

For each FA post markdown:
  - extract frontmatter (title, description, audio_script, slug)
  - rebuild post_data and call generate_post_audio(lang='fa')
  - overwrite /app/blog/static/audio/posts/<slug>-fa.mp3
Posts are processed sequentially with a short pause; failures are logged and skipped.
"""
import re
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, "/app")

POSTS_DIR = Path("/app/blog/content/fa/posts")
AUDIO_DIR = Path("/app/blog/static/audio/posts")


def parse_frontmatter(text: str) -> dict:
    """Minimal TOML frontmatter parser for the fields we need."""
    m = re.match(r"^\+\+\+\n(.*?)\n\+\+\+\n", text, re.S)
    if not m:
        return {}
    fm = m.group(1)
    data = {}
    # title / description / link / author are plain quoted strings
    for key in ("title", "description", "link", "author"):
        km = re.search(rf'^{key} = "(.*)"$', fm, re.M)
        if km:
            data[key] = km.group(1)
    # audio_script is a triple-quoted multiline string
    sm = re.search(r'^audio_script = """\n(.*?)\n"""', fm, re.S | re.M)
    if sm:
        data["audio_script"] = sm.group(1)
    return data


def main() -> None:
    from pipeline.audio_generator import generate_post_audio

    files = sorted(POSTS_DIR.glob("*.md"))
    total = len(files)
    ok, skipped, failed = 0, 0, 0
    print(f"Regenerating FA audio for {total} posts...", flush=True)

    for i, f in enumerate(files, 1):
        slug = f.stem
        text = f.read_text(encoding="utf-8")
        fm = parse_frontmatter(text)
        if not fm.get("title"):
            print(f"[{i}/{total}] SKIP {slug} (no frontmatter)", flush=True)
            skipped += 1
            continue

        # body = everything after the closing +++
        body = text.split("\n+++\n", 1)[-1].strip()
        post_data = {
            "slug": slug,
            "title": fm.get("title", ""),
            "description": fm.get("description", ""),
            "content_markdown": body,
            "audio_script": fm.get("audio_script", ""),
        }

        try:
            out = generate_post_audio(post_data, lang="fa", output_dir=AUDIO_DIR)
            if out:
                print(f"[{i}/{total}] OK {slug} -> {Path(out).name}", flush=True)
                ok += 1
            else:
                print(f"[{i}/{total}] FAIL {slug} (generate_post_audio returned None)", flush=True)
                failed += 1
        except Exception as e:
            print(f"[{i}/{total}] ERROR {slug}: {e}", flush=True)
            traceback.print_exc()
            failed += 1
        time.sleep(2)  # be gentle with the TTS service

    print(f"\nDONE: ok={ok} skipped={skipped} failed={failed} of {total}", flush=True)


if __name__ == "__main__":
    main()