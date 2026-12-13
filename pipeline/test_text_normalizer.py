"""Regression checks for Persian TTS pronunciation normalization."""

import re

from pipeline.text_normalizer import (
    EN_SPEAK_MARKER_RE,
    KNOWLY_SPOKEN,
    PODCAST_SPOKEN,
    PODCASTS_SPOKEN,
    normalize_for_latin_g2p,
    normalize_for_tigel_tts,
    normalize_mixed_persian_english_text,
    split_hybrid_speech_segments,
)


def _n(text: str) -> str:
    return normalize_mixed_persian_english_text(text, enable_auto_learning=False)


def _latin_outside_en_markers(text: str):
    return re.search(r"[A-Za-z]", EN_SPEAK_MARKER_RE.sub("", text or ""))


def test_podcast_and_server_vocalization():
    out = _n("این پادکست درباره سرورها و پادکست‌ها است")
    assert PODCAST_SPOKEN in out
    assert PODCASTS_SPOKEN in out
    assert "پادکست" not in out
    assert "پادکاست" not in out
    assert "سِروِر" in out
    segs = split_hybrid_speech_segments(out)
    assert ("en", "podcast") in segs
    assert ("en", "podcasts") in segs


def test_node_morphology_and_ninety_protection():
    out = _n("نودهایی که خراب شدند و p99 برابر نود درصد بود و نود و نه میلی‌ثانیه")
    assert "گره‌هایی" in out or "گره\u200cهایی" in out
    assert "پی نود و نه" in out
    assert "نود درصد" in out
    assert "نود و نه" in out
    assert "پی گره" not in out
    assert "گره درصد" not in out


def test_version_spacing_not_glued():
    out = _n("محدودیت‌های v1 و از v1.35 کوبرنتیز")
    assert "هایورژن" not in out
    assert "ازنسخه" not in out
    assert "1. 35" not in out
    assert "ممیز" in out
    # Digits should be spoken as Persian words for Piper
    assert "یک" in out
    assert "سی و پنج" in out or "سی‌و‌پنج" in out or "سی و پنج" in out


def test_bare_persian_version_decimal_not_split():
    out = _n("پیش از نسخه 1.35 کوبرنتیز")
    assert "1. 35" not in out
    assert "ممیز" in out


def test_digits_spoken_for_piper():
    out = _n("با 99 درصد و 12 پاد")
    assert "نود و نه" in out
    assert "دوازده" in out
    assert "99" not in out


def test_cluster_spellings_and_devops():
    out = _n("کلستر و کلاستر و DevOps و دوآپس")
    assert "کِلاستِر" in out
    assert "دِواپس" in out
    assert "کلستر" not in out.replace("کِلاستِر", "")


def test_brand_not_nawli():
    out = _n("به Knowly خوش آمدید در blog.knowly.ir")
    assert KNOWLY_SPOKEN in out
    assert "ناولی" not in out
    assert "نولی" not in out
    assert "نُولی" not in out
    assert f"بلاگ {KNOWLY_SPOKEN}" in out
    assert "blog.knowly" not in out.lower()
    assert PODCAST_SPOKEN in _n("پادکاست فنی نولی")
    assert KNOWLY_SPOKEN in _n("پادکاست فنی نولی")
    assert _n("پادکست فنی Knowly") == f"{PODCAST_SPOKEN} فنی {KNOWLY_SPOKEN}"


def test_kubernetes_terms():
    out = _n("Kubelet on the Node runs the Pod in the Cluster")
    assert "کیوب‌لِت" in out
    assert "گره" in out
    assert "پاد" in out
    assert "کِلاستِر" in out


def test_english_parentheticals_stripped():
    out = _n("ایزوله‌سازی (Isolation) و حافظه (Memory) در cgroup v2")
    assert "Isolation" not in out
    assert "Memory" not in out
    assert not _latin_outside_en_markers(out)
    assert "سی‌گروپ" in out


def test_no_latin_left_for_piper():
    out = _n(
        "برای مهندسان SRE و DevOps، kubelet روی Node با Pod و Deployment "
        "و StatefulSet در Kubernetes مهم است. همچنین File Capabilities و User Namespaces."
    )
    assert not _latin_outside_en_markers(out), out
    assert "اس‌آر‌ای" in out or "اس‌آر" in out
    assert "دِواپس" in out
    assert "کیوب‌لِت" in out


def test_hybrid_en_markers_survive_purge():
    out = _n("پادکست Knowly برای مهندسان")
    assert PODCAST_SPOKEN in out
    assert KNOWLY_SPOKEN in out
    assert not _latin_outside_en_markers(out)
    assert split_hybrid_speech_segments(out) == [
        ("en", "podcast"),
        ("en", "Knowly"),
        ("fa", " برای مهندسان"),
    ]


if __name__ == "__main__":
    test_podcast_and_server_vocalization()
    test_node_morphology_and_ninety_protection()
    test_version_spacing_not_glued()
    test_bare_persian_version_decimal_not_split()
    test_digits_spoken_for_piper()
    test_cluster_spellings_and_devops()
    test_brand_not_nawli()
    test_kubernetes_terms()
    test_english_parentheticals_stripped()
    test_no_latin_left_for_piper()
    test_hybrid_en_markers_survive_purge()
    print("All text_normalizer pronunciation regressions passed.")


def test_foreign_script_glitch_is_repaired_or_dropped():
    from pipeline.text_normalizer import normalize_for_tigel_tts

    out = normalize_for_tigel_tts("یک پ이프‌لاین دو مرحله‌ای")
    assert "پایپ" in out
    assert not re.search(r"[가-힯一-鿿]", out)

    out2 = normalize_for_tigel_tts("این سرویس 한글 و 漢字 را نمی‌خواند")
    assert not re.search(r"[가-힯一-鿿]", out2)
    assert "سرویس" in out2

    out3 = _n("یک پ이프‌لاین")
    assert not re.search(r"[가-힯]", out3)


def test_episode_spelling_for_tigel():
    from pipeline.text_normalizer import normalize_for_tigel_tts

    out = normalize_for_tigel_tts("در این اپیزود و اپیزودهای بعدی. Episode 3 و episodes")
    assert "اپیزود" not in out
    assert out.count("ایپیسود") >= 3
    assert "ایپیسودهای" in out or "ایپیسود‌های" in out or "ایپیسود های" in out
    assert not re.search(r"[A-Za-z]", out)


def test_kalbod_shekafi_gets_zwnj_and_keeps_its_letters_for_tigels_damma_rule():
    from pipeline.text_normalizer import normalize_for_tigel_tts

    for src in ("کالبدشکافی عمیق", "کالبد شکافی عمیق", "کالبد\u200cشکافی عمیق", "کالبدشکافی‌ها"):
        assert normalize_for_tigel_tts(src).startswith("کالبد\u200cشکافی"), src
    # plain «کالبد» is untouched so the kalbod-persian rule still matches it
    assert normalize_for_tigel_tts("کالبد معماری").startswith("کالبد معماری")


def test_latin_g2p_mode_keeps_english_terms_but_still_speaks_numbers():
    out = normalize_for_latin_g2p("روی ClickHouse با eventual consistency و 340ms، p99 روی 50 نود و GROUP BY")
    for term in ("ClickHouse", "eventual consistency", "GROUP BY"):
        assert term in out
    assert "سیصد و چهل میلی‌ثانیه" in out
    assert "پنجاه گره" in out  # cluster node -> «گره», number ninety is protected
    assert "پی نود و نه" in out


def test_tigel_mode_still_respells_latin_terms():
    # The default (Tigel /api/speak) cleaner must be unchanged by the Latin mode.
    out = normalize_for_tigel_tts("روی ClickHouse اجرا کردیم")
    assert "ClickHouse" not in out and not re.search(r"[A-Za-z]", out)


def test_latin_g2p_preserves_x509_bigo_versions_and_tech_terms():
    out = normalize_for_latin_g2p(
        "کوبرنتیز نسخه ۱.۳۷ با گواهی X.509، نسخه v1alpha2، Derived Attributes، "
        "DrainInProgress و RedisSearch هزینه را از O(n^2) به O(1) رساند."
    )
    assert "نسخه یک ممیز سی و هفت" in out
    assert "X پانصد و نه" in out
    assert "وی یک آلفا دو" in out
    assert "Derived Attributes" in out
    assert "DrainInProgress" in out
    assert "RedisSearch" in out
    assert "O n squared" in out
    assert "O یک" in out
