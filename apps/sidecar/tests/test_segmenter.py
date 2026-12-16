import numpy as np

from app.stt.segmenter import SR, Segmenter


def tone(ms, amp=4000):
    t = np.arange(int(SR * ms / 1000)) / SR
    return (amp * np.sin(2 * np.pi * 220 * t)).astype(np.int16)


def silence(ms, amp=30):
    rng = np.random.default_rng(0)
    return rng.integers(-amp, amp, int(SR * ms / 1000)).astype(np.int16)


def test_splits_utterances_on_silence():
    s = Segmenter()
    audio = np.concatenate([silence(1000), tone(1500), silence(1200), tone(800), silence(1200)])
    out = []
    # Feed in uneven chunks like the client does.
    for i in range(0, len(audio), 2731):
        out += s.feed(audio[i : i + 2731].tobytes())
    assert len(out) == 2
    a, b = out
    assert 800 <= a.start_ms <= 1000 and a.end_ms > 2400
    assert b.start_ms > a.end_ms


def test_drops_short_blips():
    s = Segmenter()
    out = s.feed(np.concatenate([silence(500), tone(200), silence(1500)]).tobytes())
    assert out == []


def test_cuts_long_monologue_and_flush():
    s = Segmenter(max_ms=3000)
    out = s.feed(np.concatenate([silence(300), tone(7000)]).tobytes())
    out += s.flush()
    assert len(out) >= 2
    assert all(u.end_ms - u.start_ms <= 3100 for u in out[:-1])


def test_US_04_clean_text_drops_hallucinations_and_foreign_scripts():
    from app.stt.engine import clean_text

    assert clean_text("字幕by索兰娅") == ""
    assert clean_text("ლოლოლოოოოოო") == ""
    assert clean_text("Cảm ơn các bạn đã theo dõi") == ""
    assert clean_text("Cứ đi con mẹ nhá mai. Vào đi.") == "Cứ đi con mẹ nhá mai. Vào đi."
    assert clean_text("How would you design a cache?") == "How would you design a cache?"
