import time

import pytest

import llm.llm as llm_mod

CHAIN = "gemini:a,gemini:b,groq:c/d"


class FakeCall:
    """Reemplaza llm._call: cada modelo devuelve un texto o lanza una excepción."""

    def __init__(self, behaviors):
        self.behaviors = behaviors
        self.calls = []

    def __call__(self, provider, model, system, prompt, max_tokens, temperature):
        tag = f"{provider}:{model}"
        self.calls.append((tag, temperature))
        result = self.behaviors[tag]
        if isinstance(result, Exception):
            raise result
        return result

    @property
    def tags(self):
        return [tag for tag, _ in self.calls]


def setup(monkeypatch, behaviors, chain=CHAIN):
    llm_mod._cooldown.clear()
    monkeypatch.setenv("LLM_CHAIN", chain)
    fake = FakeCall(behaviors)
    monkeypatch.setattr(llm_mod, "_call", fake)
    return fake


def test_chain_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("LLM_CHAIN", " gemini:a , groq:openai/gpt-oss-120b ")
    assert llm_mod._chain() == [("gemini", "a"), ("groq", "openai/gpt-oss-120b")]


def test_missing_chain_stops_with_a_clear_message(monkeypatch):
    monkeypatch.delenv("LLM_CHAIN", raising=False)
    with pytest.raises(SystemExit):
        llm_mod._chain()


def test_first_model_answers(monkeypatch):
    fake = setup(monkeypatch, {"gemini:a": "hola"})
    assert llm_mod.generate("s", "p", rounds=1) == "hola"
    assert fake.tags == ["gemini:a"]


def test_falls_back_when_a_model_raises(monkeypatch):
    fake = setup(monkeypatch, {"gemini:a": RuntimeError("404 NOT_FOUND"), "gemini:b": "desde b"})
    assert llm_mod.generate("s", "p", rounds=1) == "desde b"
    assert fake.tags == ["gemini:a", "gemini:b"]


def test_empty_answer_moves_to_the_next_model(monkeypatch):
    setup(monkeypatch, {"gemini:a": "   ", "gemini:b": "ok"})
    assert llm_mod.generate("s", "p", rounds=1) == "ok"


def test_validate_rejection_moves_to_the_next_model(monkeypatch):
    setup(monkeypatch, {"gemini:a": "malo", "gemini:b": "bueno"})
    assert llm_mod.generate("s", "p", rounds=1, validate=lambda t: t == "bueno") == "bueno"


def test_returns_none_when_every_model_fails(monkeypatch):
    setup(monkeypatch, {"gemini:a": RuntimeError("x"), "gemini:b": "", "groq:c/d": None})
    assert llm_mod.generate("s", "p", rounds=1) is None


def test_temperature_is_forwarded(monkeypatch):
    fake = setup(monkeypatch, {"gemini:a": "ok"})
    llm_mod.generate("s", "p", rounds=1, temperature=0.2)
    assert fake.calls == [("gemini:a", 0.2)]


def test_overloaded_model_is_skipped_on_the_next_call(monkeypatch):
    fake = setup(monkeypatch, {"gemini:a": RuntimeError("503 UNAVAILABLE. high demand"), "gemini:b": "ok"})
    llm_mod.generate("s", "p", rounds=1)
    llm_mod.generate("s", "p", rounds=1)
    assert fake.tags == ["gemini:a", "gemini:b", "gemini:b"]


def test_rate_limited_model_is_also_put_in_cooldown(monkeypatch):
    fake = setup(monkeypatch, {"gemini:a": RuntimeError("429 RESOURCE_EXHAUSTED"), "gemini:b": "ok"})
    llm_mod.generate("s", "p", rounds=1)
    llm_mod.generate("s", "p", rounds=1)
    assert fake.tags.count("gemini:a") == 1


def test_permanent_errors_do_not_trigger_cooldown(monkeypatch):
    fake = setup(monkeypatch, {"gemini:a": RuntimeError("404 NOT_FOUND"), "gemini:b": "ok"})
    llm_mod.generate("s", "p", rounds=1)
    llm_mod.generate("s", "p", rounds=1)
    assert fake.tags == ["gemini:a", "gemini:b", "gemini:a", "gemini:b"]


def test_if_every_model_is_cooling_down_it_tries_them_anyway(monkeypatch):
    fake = setup(monkeypatch, {"gemini:a": "ok"}, chain="gemini:a,gemini:b")
    future = time.time() + 999
    llm_mod._cooldown.update({"gemini:a": future, "gemini:b": future})
    assert llm_mod.generate("s", "p", rounds=1) == "ok"
    assert fake.tags[0] == "gemini:a"


def test_odd_unicode_characters_are_normalised(monkeypatch):
    setup(monkeypatch, {"gemini:a": "trade\u2011off\u00a0ok\u202fya"})
    assert llm_mod.generate("s", "p", rounds=1) == "trade-off ok ya"