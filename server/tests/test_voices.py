import json
import random

import numpy as np
import pytest

from voices import PROFILES, Style, VoiceBank, VoiceSpec, apply_acoustics
from voices import audio as au
from voices.acoustics import agc
from voices.bank import Cache, read_specs
from voices.style import FILLERS, script

RATE = 16_000


class FakeEngine:
    name = "fake"

    def __init__(self, native_rate=True, native_emotion=False):
        self.native_rate = native_rate
        self.native_emotion = native_emotion
        self.calls = []

    def render(self, spec, text, rate, emotion):
        self.calls.append((spec.id, text, rate, emotion))
        n = int(0.06 * len(text) * RATE / rate)
        t = np.arange(n) / RATE
        return (0.5 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def spec(id, lang="en", accent="us", engine="fake", weight=1.0, gender="female"):
    return VoiceSpec(id=id, engine=engine, lang=lang, accent=accent, gender=gender, weight=weight)


@pytest.fixture
def bank(tmp_path):
    engine = FakeEngine()
    specs = [spec("a"), spec("b", accent="gb"), spec("c", lang="zh", accent="standard"), spec("z", weight=0.0), spec("x", engine="missing")]
    return VoiceBank(specs, {"fake": engine}, Cache(tmp_path)), engine


def test_plain_style_speaks_the_text_unchanged():
    plan = script("Open the  settings page.", "en", Style(), seed=1)
    assert plan.segments == ("Open the settings page.",) and plan.pauses == ()


def test_disfluency_is_deterministic_and_adds_fillers_and_pauses():
    text = "Open the settings page and turn on dark mode for me please"
    style = Style(disfluency=1.0)
    assert script(text, "en", style, seed=7) == script(text, "en", style, seed=7)
    plans = [script(text, "en", style, seed=s) for s in range(40)]
    words = [p.text.replace(",", " ").split() for p in plans]
    assert sum(any(f in w for f in ("uh", "um", "er")) for w in words) > 30
    assert sum(len(p.segments) > 1 for p in plans) > 15
    assert all(len(p.pauses) == len(p.segments) - 1 and all(x > 0 for x in p.pauses) for p in plans)
    assert all("settings" in p.text and "dark" in p.text for p in plans)


def test_chinese_disfluency_uses_chinese_fillers():
    plans = [script("打开设置，把深色模式打开", "zh", Style(disfluency=1.0), seed=s) for s in range(30)]
    joined = "".join(p.text for p in plans)
    assert any(f in joined for f in FILLERS["zh"])
    assert not any(f" {f}," in joined for f in ("uh", "um"))
    assert all("深色模式" in p.text.replace("，", "") or "深色" in p.text for p in plans)


def test_emotion_without_engine_support_changes_rate_and_pauses():
    hesitant = script("Open the settings page and then the display tab", "en", Style(emotion="hesitant"), seed=3)
    impatient = script("Open the settings page", "en", Style(emotion="impatient"), seed=3)
    assert hesitant.rate < 1.0 < impatient.rate
    native = script("Open the settings page", "en", Style(emotion="impatient"), seed=3, native_emotion=True)
    assert native.rate == 1.0


def test_sample_filters_and_never_picks_zero_weight_voices(bank):
    bank, _ = bank
    rng = random.Random(0)
    assert {bank.sample("en", rng).id for _ in range(50)} == {"a", "b"}
    assert bank.sample("en", rng, accent="gb").id == "b"
    assert bank.sample("en", rng, exclude={"a"}).id == "b"
    assert bank.sample("zh", rng).id == "c"
    with pytest.raises(LookupError):
        bank.sample("en", rng, engine="piper")
    assert bank.get("z").id == "z"
    with pytest.raises(KeyError):
        bank.get("x")


def test_sample_is_reproducible_from_the_rng(bank):
    bank, _ = bank
    first = [bank.sample("en", random.Random(5)).id for _ in range(5)]
    assert first == [bank.sample("en", random.Random(5)).id for _ in range(5)]


def test_synthesize_returns_16k_float_and_caches_segments(bank):
    bank, engine = bank
    voice = bank.get("a")
    audio = voice.synthesize("Open the settings")
    assert audio.dtype == np.float32 and audio.ndim == 1 and len(audio) > RATE // 2
    assert np.max(np.abs(audio)) <= 1.0
    calls = len(engine.calls)
    again = voice.synthesize("Open the settings")
    assert len(engine.calls) == calls and np.allclose(audio, again, atol=1e-4)
    voice.synthesize("Open the settings", Style(rate=1.5))
    assert len(engine.calls) == calls + 1 and engine.calls[-1][2] == 1.5


def test_volume_scales_without_new_synthesis(bank):
    bank, engine = bank
    voice = bank.get("a")
    loud = voice.synthesize("Close it")
    calls = len(engine.calls)
    quiet = voice.synthesize("Close it", Style(volume=0.5))
    assert len(engine.calls) == calls
    assert np.isclose(np.max(np.abs(quiet)), 0.5 * np.max(np.abs(loud)), rtol=0.01)


def test_rate_is_applied_by_stretching_when_the_engine_cannot(tmp_path):
    engine = FakeEngine(native_rate=False)
    bank = VoiceBank([spec("a")], {"fake": engine}, Cache(tmp_path))
    normal = bank.get("a").synthesize("Open the settings page now")
    fast = bank.get("a").synthesize("Open the settings page now", Style(rate=1.5))
    assert all(call[2] == 1.0 for call in engine.calls)
    assert len(engine.calls) == 1
    assert 0.6 < len(fast) / len(normal) < 0.75


def test_spoken_text_matches_what_is_synthesized(bank):
    bank, engine = bank
    voice = bank.get("a")
    style = Style(disfluency=1.0)
    text = "Please open the settings page and turn on dark mode"
    spoken = voice.spoken(text, style)
    voice.synthesize(text, style)
    rendered = " ".join(call[1] for call in engine.calls)
    assert rendered.replace(" ", "") == spoken.replace(" ", "")


def test_load_lists_only_voices_whose_engine_is_available(tmp_path, monkeypatch):
    import voices.engines.piper as piper_engine

    path = tmp_path / "bank.json"
    path.write_text(json.dumps({"voices": [
        {"id": "p", "engine": "piper", "lang": "en", "params": {"model": "en_US-lessac-medium"}},
        {"id": "e", "engine": "nonexistent", "lang": "en"},
    ]}))
    monkeypatch.setattr(piper_engine, "available", lambda: False)
    assert VoiceBank.load(str(path)).voices == []
    monkeypatch.setattr(piper_engine, "available", lambda: True)
    assert [v.id for v in VoiceBank.load(str(path)).voices] == ["p"]


def test_shipped_bank_is_well_formed():
    specs = read_specs()
    ids = [s.id for s in specs]
    assert len(ids) == len(set(ids))
    assert {s.lang for s in specs} >= {"en", "zh"}
    assert all(s.gender in ("female", "male") for s in specs)
    assert all(s.source for s in specs)


def tone(freq, seconds, rate=RATE):
    t = np.arange(int(seconds * rate)) / rate
    return np.sin(2 * np.pi * freq * t).astype(np.float32)


def peak_freq(x, rate=RATE):
    spectrum = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    return np.fft.rfftfreq(len(x), 1 / rate)[np.argmax(spectrum)]


def test_resample_keeps_frequency_and_duration():
    out = au.resample(tone(1000, 1.0, 22050), 22050, RATE)
    assert len(out) == RATE
    assert abs(peak_freq(out) - 1000) < 3


def test_stretch_changes_duration_not_pitch():
    x = tone(300, 2.0)
    fast = au.stretch(x, 1.25)
    assert abs(len(fast) - len(x) / 1.25) < RATE * 0.01
    assert abs(peak_freq(fast) - 300) < 5


@pytest.fixture
def assets(tmp_path):
    rng = np.random.default_rng(0)
    root = tmp_path / "acoustics"
    rirs, noises = [], []
    for i, distance in enumerate((0.5, 1.0, 3.0)):
        h = np.zeros(4000, np.float32)
        h[int(distance / 343 * RATE)] = 1.0
        h += (rng.normal(0, 1, 4000) * np.exp(-np.arange(4000) / (600 * distance)) * 0.2 * distance).astype(np.float32)
        au.write_wav(root / f"rir{i}.wav", h / np.max(np.abs(h)))
        rirs.append({"path": f"rir{i}.wav", "distance": distance, "room": "test"})
    for kind in ("room", "office", "cafe"):
        au.write_wav(root / f"{kind}.wav", (rng.normal(0, 0.1, RATE * 3)).astype(np.float32))
        noises.append({"path": f"{kind}.wav", "kind": kind})
    (root / "index.json").write_text(json.dumps({"rirs": rirs, "noises": noises}))
    return root


def speech_like(seconds=2.0):
    x = tone(200, seconds) * (0.5 + 0.5 * np.sin(2 * np.pi * 3 * np.arange(int(seconds * RATE)) / RATE))
    return np.concatenate([np.zeros(RATE // 2), 0.3 * x, np.zeros(RATE // 2)]).astype(np.float32)


def test_profiles_cover_the_agreed_set():
    assert set(PROFILES) >= {"clean", "laptop_quiet", "laptop_office", "cafe", "far_field"}


def test_clean_is_identity_and_unknown_profile_fails():
    x = speech_like()
    assert np.array_equal(apply_acoustics(x, "clean", random.Random(0)), x)
    with pytest.raises(ValueError):
        apply_acoustics(x, "underwater", random.Random(0))


def test_acoustic_profiles_are_bounded_reproducible_and_ordered(assets):
    x = speech_like()
    out = {p: apply_acoustics(x, p, random.Random(1), assets=assets) for p in PROFILES if p != "clean"}
    for p, y in out.items():
        assert y.dtype == np.float32 and len(y) >= len(x) and np.all(np.isfinite(y)) and np.max(np.abs(y)) <= 1.0, p
        assert np.array_equal(y, apply_acoustics(x, p, random.Random(1), assets=assets)), p
    assert not np.array_equal(out["cafe"], apply_acoustics(x, "cafe", random.Random(2), assets=assets))

    def rms(y, a, b):
        return float(np.sqrt(np.mean(y[int(a * RATE): int(b * RATE)] ** 2)))

    def noise_ratio(y):
        return rms(y, 0.05, 0.45) / rms(y, 0.8, 2.2)

    assert noise_ratio(out["cafe"]) > noise_ratio(out["laptop_office"]) > noise_ratio(out["laptop_quiet"])
    assert rms(out["far_field"], 0.8, 2.2) < 0.4 * rms(out["laptop_quiet"], 0.8, 2.2)


def test_agc_lifts_quiet_speech_towards_the_target():
    x = 0.01 * tone(300, 3.0)
    y = agc(x, target_dbfs=-20.0)
    level = 20 * np.log10(np.sqrt(np.mean(y[2 * RATE:] ** 2)))
    assert -23 < level < -17


def test_piper_voice_synthesizes_real_speech(tmp_path):
    pytest.importorskip("piper_tts")
    bank = VoiceBank.load()
    audio = bank.get("piper-lessac").synthesize("Open the settings.")
    assert audio.dtype == np.float32 and 0.5 < len(audio) / RATE < 4
    assert np.sqrt(np.mean(audio**2)) > 0.01


class FakeResponse:
    def __init__(self, payload: bytes, chunk: int = 333):
        self.payload = payload
        self.chunk = chunk
        self.pos = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n: int = -1) -> bytes:
        end = len(self.payload) if n < 0 else min(len(self.payload), self.pos + n)
        out, self.pos = self.payload[self.pos:end], end
        return out

    def read1(self, n: int) -> bytes:
        return self.read(min(n, self.chunk))


@pytest.fixture
def eleven(tmp_path, monkeypatch):
    from voices.engines import elevenlabs

    key = tmp_path / "api-key"
    key.write_text("test-key\n")
    monkeypatch.setattr(elevenlabs, "KEY_FILE", key)
    monkeypatch.setenv("VOICES_HOME", str(tmp_path / "home"))
    sent = []
    pcm = (0.25 * tone(200, 0.5) * 32767).astype("<i2").tobytes()

    def urlopen(request, timeout=None):
        sent.append({"url": request.full_url, "headers": dict(request.header_items()), "body": json.loads(request.data) if request.data else None})
        return FakeResponse(pcm)

    monkeypatch.setattr(elevenlabs.urllib.request, "urlopen", urlopen)
    return elevenlabs, sent, key


def test_elevenlabs_is_listed_only_with_a_key(eleven, tmp_path):
    elevenlabs, _, key = eleven
    path = tmp_path / "bank.json"
    path.write_text(json.dumps({"voices": [{"id": "el", "engine": "elevenlabs-flash", "lang": "en", "params": {"voice_id": "abc"}}]}))
    assert [v.id for v in VoiceBank.load(str(path)).voices] == ["el"]
    key.unlink()
    assert VoiceBank.load(str(path)).voices == []


def test_elevenlabs_flash_request_and_decoding(eleven):
    elevenlabs, sent, _ = eleven
    engine = elevenlabs.FlashEngine()
    voice = VoiceSpec(id="el", engine="elevenlabs-flash", lang="zh", params={"voice_id": "abc", "language_code": "zh"})
    audio = engine.render(voice, "打开设置", 1.1, None)
    request = sent[-1]
    assert request["url"] == "https://api.elevenlabs.io/v1/text-to-speech/abc?output_format=pcm_16000"
    assert request["headers"]["Xi-api-key"] == "test-key"
    assert request["body"] == {"text": "打开设置", "model_id": "eleven_flash_v2_5", "voice_settings": {"speed": 1.1}, "language_code": "zh"}
    assert audio.dtype == np.float32 and len(audio) == RATE // 2 and abs(peak_freq(audio) - 200) < 3
    fast = engine.render(voice, "打开设置", 1.5, None)
    assert sent[-1]["body"]["voice_settings"]["speed"] == 1.2
    assert abs(len(fast) - len(audio) / 1.25) < RATE * 0.01


def test_elevenlabs_v3_uses_audio_tags_for_emotion(eleven, tmp_path):
    elevenlabs, sent, _ = eleven
    engine = elevenlabs.V3Engine()
    voice = VoiceSpec(id="el3", engine="elevenlabs-v3", lang="en", params={"voice_id": "xyz", "settings": {"stability": 0.5}})
    engine.render(voice, "Hurry up.", 1.0, "impatient")
    assert sent[-1]["body"] == {"text": "[impatient] Hurry up.", "model_id": "eleven_v3", "voice_settings": {"stability": 0.5}}
    bank = VoiceBank([voice], {"elevenlabs-v3": engine}, Cache(tmp_path / "cache"))
    assert bank.get("el3").spoken("Hurry up.", Style(emotion="impatient")) == "Hurry up."


def test_elevenlabs_stream_yields_whole_samples(eleven):
    elevenlabs, sent, _ = eleven
    engine = elevenlabs.FlashEngine()
    voice = VoiceSpec(id="el", engine="elevenlabs-flash", lang="en", params={"voice_id": "abc"})
    chunks = list(engine.stream(voice, "Hello there"))
    assert sent[-1]["url"].startswith("https://api.elevenlabs.io/v1/text-to-speech/abc/stream?")
    assert len(chunks) > 3 and sum(map(len, chunks)) == RATE // 2


def test_elevenlabs_budget_is_enforced_before_sending(eleven, monkeypatch):
    elevenlabs, sent, _ = eleven
    monkeypatch.setenv("ELEVENLABS_CHAR_BUDGET", "12")
    engine = elevenlabs.FlashEngine()
    voice = VoiceSpec(id="el", engine="elevenlabs-flash", lang="en", params={"voice_id": "abc"})
    engine.render(voice, "Open it", 1.0, None)
    with pytest.raises(RuntimeError):
        engine.render(voice, "Close it now", 1.0, None)
    assert len(sent) == 1 and engine.ledger.used() == 7


def test_prefetch_renders_missing_segments_in_batches(tmp_path):
    class BatchEngine(FakeEngine):
        def __init__(self):
            super().__init__()
            self.batches = []

        def render_batch(self, spec, texts, rate, emotion):
            self.batches.append(list(texts))
            return [self.render(spec, t, rate, emotion) for t in texts]

    engine = BatchEngine()
    bank = VoiceBank([spec("a")], {"fake": engine}, Cache(tmp_path))
    voice = bank.get("a")
    voice.synthesize("Close it")
    texts = ["Close it", "Open the door", "Turn it off", "Go back", "Next one"]
    assert voice.prefetch(texts, batch=2) == 4
    assert [len(b) for b in engine.batches] == [2, 2]
    calls = len(engine.calls)
    for text in texts:
        voice.synthesize(text)
    assert len(engine.calls) == calls
    assert voice.missing_segments("Something new") == ["Something new"]


def test_realism_scoring_splits_error_kinds():
    from voices.realism import score

    s = score("Open the settings page", "open a setting page now", "en")
    assert s.length == 4 and s.errors == 3
    assert s.kinds["insertion"] == 1 and s.kinds["sound_alike"] + s.kinds["substitution"] == 2
    zh = score("撤销刚才的操作", "车校刚才操作", "zh")
    assert zh.kinds["sound_alike"] == 2 and zh.kinds["substitution"] == 0 and zh.kinds["deletion"] == 1
    assert score("打开设置", "打开社区", "zh").kinds["substitution"] == 1
    assert score("你好", "你好。", "zh").errors == 0


def test_realism_statistics():
    from voices.realism import Score, js_divergence, kind_shares, paired_difference, spearman, wilson

    low, high = wilson(5, 50)
    assert 0.04 < low < 0.05 and 0.2 < high < 0.22
    real = [Score(1, 10, {"deletion": 1}) for _ in range(30)]
    synth = [Score(0, 10, {}) for _ in range(30)]
    diff, lo, hi = paired_difference(list(zip(real, synth)))
    assert diff == pytest.approx(-0.1) and lo == pytest.approx(-0.1) and hi == pytest.approx(-0.1)
    shares = kind_shares(real)
    assert shares["deletion"] == 1.0 and js_divergence(shares, shares) == 0.0
    assert spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)


async def test_remote_engine_renders_through_the_server(tmp_path, monkeypatch):
    import asyncio

    from aiohttp.test_utils import TestServer

    import voices.engines.voxcpm as voxcpm
    from voices.serve import make_app

    engine = FakeEngine(native_rate=False, native_emotion=True)
    served = VoiceBank([spec("g", engine="voxcpm2")], {"voxcpm2": engine}, Cache(tmp_path / "server"))
    server = TestServer(make_app(served))
    await server.start_server()
    try:
        path = tmp_path / "bank.json"
        path.write_text(json.dumps({"voices": [{"id": "g", "engine": "voxcpm2", "lang": "en"}]}))
        monkeypatch.setattr(voxcpm, "available", lambda: False)
        monkeypatch.setenv("VOICES_HOME", str(tmp_path / "client"))
        assert (await asyncio.to_thread(VoiceBank.load, str(path))).voices == []
        monkeypatch.setenv("VOICES_SERVER", str(server.make_url("/")))
        bank = await asyncio.to_thread(VoiceBank.load, str(path))
        voice = bank.get("g")
        assert voice._engine.native_emotion and not voice._engine.native_rate
        audio = await asyncio.to_thread(voice.synthesize, "Open the settings")
        assert audio.dtype == np.float32 and len(audio) > RATE // 2
        assert engine.calls[-1][1] == "Open the settings"
    finally:
        await server.close()


def test_elevenlabs_retries_transient_failures_without_charging_twice(eleven, monkeypatch):
    import urllib.error

    elevenlabs, sent, _ = eleven
    real = elevenlabs.urllib.request.urlopen
    failures = [urllib.error.URLError("timed out"), urllib.error.HTTPError("u", 503, "busy", {}, None)]

    def flaky(request, timeout=None):
        if failures:
            raise failures.pop(0)
        return real(request, timeout)

    monkeypatch.setattr(elevenlabs.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(elevenlabs.time, "sleep", lambda s: None)
    engine = elevenlabs.FlashEngine()
    voice = VoiceSpec(id="el", engine="elevenlabs-flash", lang="en", params={"voice_id": "abc"})
    assert len(engine.render(voice, "Open it", 1.0, None)) == RATE // 2
    assert engine.ledger.used() == 7


def test_pregen_line_sources():
    from voices.pregen import read_lines

    common = read_lines("common")
    assert len(common["en"]) >= 20 and len(common["zh"]) >= 20
    tasks = read_lines("tasks")
    assert {"en", "zh"} <= set(tasks) and all(len(set(v)) == len(v) for v in tasks.values())
    assert "Please click the Send button." in tasks["en"]


def test_respelling_fixes_interface_polyphones_only_in_engine_text():
    from voices import pronounce

    assert pronounce.find("请点一下重置按钮，再把第三行删掉") == ["重置", "第三行"]
    assert pronounce.respell("请点一下重置按钮，再把第三行删掉") == "请点一下虫置按钮，再把第三航删掉"
    assert pronounce.respell("这一步很重要") == "这一步很众要"


def test_keyword_check_accepts_homophones_and_rejects_misreadings():
    from voices.check import said, verify

    assert said("重置", "请点一下重置按钮", "zh")
    assert said("重置", "请点一下虫置按钮", "zh")
    assert not said("重置", "请点一下中指按钮", "zh")
    assert not said("第三行", "把第三形删掉", "zh")
    assert said("第三行", "把第三航删掉", "zh")
    assert said("undo", "Undo that.", "en") and not said("undo", "And do that.", "en")
    ok = verify("请点一下重置按钮。", "嗯，请点一下重置按钮", "zh")
    assert ok.passed and ok.keywords == ("重置",) and ok.missing == ()
    bad = verify("请点一下重置按钮。", "请点一下钟之按钮", "zh")
    assert not bad.passed and bad.missing == ("重置",)
    babble = verify("Open the settings page and turn on dark mode", "hello", "en")
    assert not babble.passed and babble.error > 0.34


@pytest.mark.parametrize(
    "lang, text, heard",
    [
        ("en", "Open order number ten forty-seven.", "Open order number 1047."),
        ("en", "one thousand forty-seven", "1,047"),
        ("en", "Push it to ten thirty.", "Push it to 10.30."),
        ("en", "ten oh five", "10:05"),
        ("en", "Star the Q four report.", "Star the Q4 report."),
        ("en", "latte twenty twenty-six", "latte2026"),
        ("en", "Use twenty-four hour time.", "Use 24-hour time."),
        ("en", "two thousand and twenty-six", "2026"),
        ("en", "five million two hundred thousand", "5,200,000"),
        ("en", "the twenty-first of March", "the 21st of March"),
        ("en", "nine and a half percent", "9½%"),
        ("en", "a hundred dollars", "$100"),
        ("en", "View PS four.", "view P.S. 4"),
        ("en", "Delete the Byte Blaze assignee.", "Delete the ByteBlaze assignee."),
        ("en", "Open MediaWiki.", "Open Media Wiki."),
        ("en", "Click on comparables dot A I.", "Click on Comparables.ai."),
        ("zh", "改成二十四小时制。", "改成24小时制。"),
        ("zh", "打开编号一零四七的订单。", "打开编号1047的订单。"),
        ("zh", "把音量调到百分之三十左右。", "把音量调到30%左右。"),
        ("zh", "一万两千零五", "12005"),
        ("zh", "二百五", "250"),
        ("zh", "十点三十", "10:30"),
        ("zh", "停，别再加了。", "停,别在家了。"),
        ("zh", "放到第八行", "放到第巴行"),
        ("zh", "字号改成四十", "字号改成四时。"),
        ("zh", "从 B 三到 D 九", "从B3-D9。"),
        ("en", "from B three to D nine", "From B3-D9."),
    ],
)
def test_the_way_a_recognizer_writes_what_was_said_is_no_fault(lang, text, heard):
    from voices.check import verify

    assert verify(text, heard, lang).error == 0


@pytest.mark.parametrize(
    "lang, text, heard",
    [("en", "thirteen", "30"), ("en", "ten forty-seven", "10 17"), ("en", "one hundred and five", "150"), ("zh", "十三", "30"), ("zh", "上海", "上面")],
)
def test_another_number_or_sound_is_still_a_fault(lang, text, heard):
    from voices.check import verify

    assert verify(text, heard, lang).error > 0


class SeedEngine(FakeEngine):
    stochastic = True

    def render(self, spec, text, rate, emotion):
        self.calls.append((spec.id, text, rate, emotion, spec.params.get("seed", 0)))
        n = int(0.06 * len(text) * RATE)
        return (0.3 * np.sin(2 * np.pi * 220 * np.arange(n) / RATE)).astype(np.float32)


class EchoChecker:
    """Hears the last text the engine rendered, or a misreading when the engine's seed is in `bad_seeds`."""

    name = "echo"

    def __init__(self, engine, bad_seeds=(0,), wrong="中指"):
        self.engine, self.bad_seeds, self.wrong, self.calls = engine, set(bad_seeds), wrong, 0

    def transcribe(self, audio, lang):
        self.calls += 1
        call = self.engine.calls[-1]
        text = call[1]
        return text.replace("重置", self.wrong) if call[-1] in self.bad_seeds else text


def test_self_check_retries_stochastic_engines_and_caches_the_choice(tmp_path):
    engine = SeedEngine()
    checker = EchoChecker(engine)
    bank = VoiceBank([spec("q", lang="zh", accent="standard")], {"fake": engine}, Cache(tmp_path), checker)
    voice = bank.get("q")
    audio, check = voice.render("点一下重置")
    assert check.passed and check.attempts == 2 and check.checker == "echo"
    assert [c[-1] for c in engine.calls] == [0, 1]
    calls, checks = len(engine.calls), checker.calls
    again, same = voice.render("点一下重置")
    assert same == check and np.allclose(again, audio, atol=1e-4)
    assert checker.calls == checks and len(engine.calls) == calls
    assert voice.check("点一下重置") == check


def test_self_check_gives_up_on_deterministic_engines_and_marks_failure(tmp_path):
    engine = FakeEngine()
    checker = EchoChecker(engine, bad_seeds=())
    checker.transcribe = lambda audio, lang: "点一下中指"
    bank = VoiceBank([spec("p", lang="zh", accent="standard")], {"fake": engine}, Cache(tmp_path), checker)
    check = bank.get("p").check("点一下重置")
    assert check.passed is False and check.attempts == 1 and check.missing == ("重置",) and check.heard == "点一下中指"


def test_without_a_checker_nothing_is_checked(tmp_path):
    bank = VoiceBank([spec("a")], {"fake": FakeEngine()}, Cache(tmp_path))
    assert bank.get("a").check("Open it").passed is None


def test_say_switches_voice_or_drops_the_line(tmp_path):
    from voices.bank import Unpronounceable

    engine = FakeEngine()
    heard = {"bad": "点一下中指", "good": "点一下重置"}

    class ByVoice:
        name = "byvoice"

        def transcribe(self, audio, lang):
            return heard[engine.calls[-1][0]]

    bank = VoiceBank([spec("bad", lang="zh", accent="sichuan"), spec("good", lang="zh", accent="sichuan")], {"fake": engine}, Cache(tmp_path), ByVoice())
    said = bank.say(bank.get("bad"), "点一下重置", rng=random.Random(0))
    assert said.voice.id == "good" and said.check.passed and said.spoken == "点一下重置"
    heard["good"] = "点一下中指"
    with pytest.raises(Unpronounceable) as error:
        bank.say(bank.get("bad"), "点一下重置按钮", rng=random.Random(0))
    assert set(error.value.checks) == {"bad", "good"}


def test_respell_param_changes_only_what_the_engine_reads(tmp_path):
    engine = FakeEngine()
    s = VoiceSpec(id="h", engine="fake", lang="zh", accent="standard", gender="female", params={"respell": True})
    voice = VoiceBank([s], {"fake": engine}, Cache(tmp_path)).get("h")
    voice.synthesize("请点一下重置按钮")
    assert engine.calls[-1][1] == "请点一下虫置按钮"
    assert voice.spoken("请点一下重置按钮") == "请点一下重置按钮"
