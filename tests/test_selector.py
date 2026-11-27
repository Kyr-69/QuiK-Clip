from dropzone_clipper.config import DetectionConfig, WeightsConfig
from dropzone_clipper.selector import derive_hook_text, score_windows
from dropzone_clipper.signals import WordTiming


def test_hook_keywords_boost_wins_over_silent_region() -> None:
    # 120s flat audio, but strong hook keyword phrase around t=70s
    audio_bins = [{"t": float(t), "db": -30.0, "centroid": 1000.0} for t in range(120)]
    words = [
        WordTiming(start=70.0, end=70.3, word="no", prob=0.95),
        WordTiming(start=70.35, end=70.7, word="way", prob=0.95),
        WordTiming(start=71.0, end=71.4, word="clutch", prob=0.95),
    ]
    det = DetectionConfig(
        max_clips=1,
        min_duration_sec=18.0,
        max_duration_sec=30.0,
        pre_padding_sec=2.0,
        post_padding_sec=2.0,
        min_gap_sec=30.0,
        weights=WeightsConfig(audio_zscore=0.35, chat_velocity=0.40, transcript_hooks=0.25),
        snap_to_sentence=False,
    )
    clips = score_windows(
        duration=120.0,
        scenes=[],
        audio_bins=audio_bins,
        words=words,
        clip_len=20.0,
        top_k=1,
        detection=det,
    )
    assert len(clips) == 1
    assert clips[0].start <= 70.0 <= clips[0].end
    assert 18.0 <= (clips[0].end - clips[0].start) <= 30.0


def test_min_gap_sec_enforces_cooldown() -> None:
    # Two nearby peaks at t=30s and t=50s, plus a third peak at t=140s
    audio_bins = []
    for t in range(180):
        db = -35.0
        if 28 <= t <= 32:
            db = -5.0
        elif 48 <= t <= 52:
            db = -6.0
        elif 138 <= t <= 142:
            db = -10.0
        audio_bins.append({"t": float(t), "db": db, "centroid": 1200.0})

    det = DetectionConfig(
        max_clips=2,
        min_duration_sec=18.0,
        max_duration_sec=25.0,
        pre_padding_sec=0.0,
        post_padding_sec=0.0,
        min_gap_sec=45.0,
        snap_to_sentence=False,
    )
    clips = score_windows(
        duration=180.0,
        scenes=[],
        audio_bins=audio_bins,
        words=[],
        clip_len=20.0,
        top_k=2,
        detection=det,
    )
    assert len(clips) == 2
    gap = clips[1].start - clips[0].end
    assert gap >= 45.0


def _make_words(tokens: list[str], start: float = 1.0, step: float = 0.25) -> list[WordTiming]:
    return [
        WordTiming(start=start + i * step, end=start + (i + 1) * step - 0.02, word=tok, prob=0.95)
        for i, tok in enumerate(tokens)
    ]


def test_derive_hook_text_avoids_dangling_fragments() -> None:
    words = _make_words(["You", "want", "Xbox", "or", "PlayStation", "on", "the", "stream."], start=1.0)
    hook = derive_hook_text(words, 0.0, 20.0, detection=DetectionConfig())
    assert hook == "YOU WANT XBOX OR PLAYSTATION"
    assert hook != "YOU WANT XBOX OR"

    words2 = _make_words(["might", "have", "a", "whole", "movie", "film."], start=1.0)
    hook2 = derive_hook_text(words2, 0.0, 20.0, detection=DetectionConfig())
    assert hook2 == "MIGHT HAVE A WHOLE MOVIE FILM"
    assert hook2 != "MIGHT HAVE A WHOLE"

    words3 = _make_words(["No", "way,", "I", "don't", "have", "enough", "V", "bucks."], start=1.0)
    hook3 = derive_hook_text(words3, 0.0, 20.0, detection=DetectionConfig())
    assert hook3 != "NO WAY I DON'T"
    assert hook3 == "I DON'T HAVE ENOUGH V BUCKS"


def test_derive_hook_text_rejects_repetitive_filler_and_short_leftovers() -> None:
    filler_only = _make_words(["Hold", "on,", "hold", "on,", "hold", "on!"], start=1.0)
    assert derive_hook_text(filler_only, 0.0, 20.0, detection=DetectionConfig()) == "WAIT FOR IT"

    mixed = _make_words(["Hold", "on,", "hold", "on!"], start=1.0) + _make_words(
        ["Barack", "Obama", "pulled", "up!"], start=4.0
    )
    hook = derive_hook_text(mixed, 0.0, 20.0, detection=DetectionConfig())
    assert hook == "BARACK OBAMA PULLED UP"

    dangling_short = _make_words(["Crazy", "and", "the"], start=1.0)
    assert derive_hook_text(dangling_short, 0.0, 20.0, detection=DetectionConfig()) == "WAIT FOR IT"
