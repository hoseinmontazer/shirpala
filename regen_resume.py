"""Resume FA audio regeneration — skips posts whose mp3 was already regenerated
after the resume marker (mtime newer than marker file)."""
import re
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, "/app")

POSTS_DIR = Path("/app/blog/content/fa/posts")
AUDIO_DIR = Path("/app/blog/static/audio/posts")
MARKER = Path("/tmp/regen-resume-marker")  # mtime = resume point


def parse_frontmatter(text: str) -> dict:
    m = re.match(r"^\+\+\+\n(.*?)\n\+\+\+\n", text, re.S)
    if not m:
        return {}
    fm = m.group(1)
    data = {}
    for key in ("title", "description", "link", "author"):
        km = re.search(rf'^{key} = "(.*)"$', fm, re.M)
        if km:
            data[key] = km.group(1)
    sm = re.search(r'^audio_script = """\n(.*?)\n"""', fm, re.S | re.M)
    if sm:
        data["audio_script"] = sm.group(1)
    return data


def main() -> None:
    from pipeline.audio_generator import generate_post_audio

    marker_mtime = MARKER.stat().st_mtime if MARKER.exists() else 0
    files = sorted(POSTS_DIR.glob("*.md"))
    total = len(files)
    ok = skipped = failed = 0
    print(f"Resume: {total} posts, skipping those regenerated after marker", flush=True)

    for i, f in enumerate(files, 1):
        slug = f.stem
        mp3 = AUDIO_DIR / f"{slug}-fa.mp3"
        if mp3.exists() and mp3.stat().st_mtime > marker_mtime:
            skipped += 1
            continue

        text = f.read_text(encoding="utf-8")
        fm = parse_frontmatter(text)
        if not fm.get("title"):
            print(f"[{i}/{total}] SKIP {slug} (no frontmatter)", flush=True)
            skipped += 1
            continue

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
                print(f"[{i}/{total}] OK {slug}", flush=True)
                ok += 1
            else:
                print(f"[{i}/{total}] FAIL {slug}", flush=True)
                failed += 1
        except Exception as e:
            print(f"[{i}/{total}] ERROR {slug}: {e}", flush=True)
            traceback.print_exc()
            failed += 1
        time.sleep(2)

    print(f"\nDONE: ok={ok} skipped={skipped} failed={failed} of {total}", flush=True)


if __name__ == "__main__":
    main()