import json

import pytest

import gemini_adp


def tweets_json(*texts):
    return json.dumps({"tweets": list(texts)})


class CapturedCall:
    """Reemplaza gemini_adp.generate y guarda con qué se llamó."""

    def __init__(self, result):
        self.result = result
        self.system = self.prompt = None
        self.kwargs = {}

    def __call__(self, system, prompt, **kwargs):
        self.system, self.prompt, self.kwargs = system, prompt, kwargs
        return self.result


# ── parse_thread_json ────────────────────────────────────────────────

def test_parse_thread_accepts_valid_json():
    assert gemini_adp.parse_thread_json(tweets_json("a", "b", "c")) == ["a", "b", "c"]


def test_parse_thread_accepts_json_inside_code_fences():
    raw = "```json\n" + tweets_json("a", "b", "c") + "\n```"
    assert gemini_adp.parse_thread_json(raw) == ["a", "b", "c"]


@pytest.mark.parametrize("raw", [
    tweets_json("a", "b"),                                   # muy pocos tweets
    tweets_json("a" * 300, "b", "c"),                        # un tweet demasiado largo
    tweets_json("a", "b", "c", "d", "e", "f", "g", "h"),     # demasiados tweets
    "**Tweet 1** hola",                                      # texto libre
    '{"otra_clave": 1}',                                     # sin la clave "tweets"
    "",
])
def test_parse_thread_rejects_bad_output(raw):
    assert gemini_adp.parse_thread_json(raw) is None


# ── generate_x_thread ────────────────────────────────────────────────

def test_thread_is_numbered_in_the_format_the_publishers_expect(monkeypatch):
    monkeypatch.setattr(gemini_adp, "generate", CapturedCall(tweets_json("uno", "dos", "tres?")))
    assert gemini_adp.generate_x_thread("Serie", "Un post") == "1/3 uno\n2/3 dos\n3/3 tres?"


def test_thread_is_none_when_every_model_fails(monkeypatch):
    monkeypatch.setattr(gemini_adp, "generate", CapturedCall(None))
    assert gemini_adp.generate_x_thread("Serie", "Un post") is None


def test_thread_validator_rejects_overlong_tweets(monkeypatch):
    call = CapturedCall(tweets_json("a", "b", "c"))
    monkeypatch.setattr(gemini_adp, "generate", call)
    gemini_adp.generate_x_thread("Serie", "Un post")
    validate = call.kwargs["validate"]
    assert validate(tweets_json("a", "b", "c")) is True
    assert validate(tweets_json("a" * 300, "b", "c")) is False


# ── is_valid_output / post_ok ────────────────────────────────────────

def test_short_text_is_not_valid():
    assert gemini_adp.is_valid_output("hola") is False


def test_text_that_starts_like_an_api_error_is_not_valid():
    assert gemini_adp.is_valid_output("Error 503: " + "x" * 100) is False


def test_posts_about_503_or_rate_limits_are_valid():
    text = "When the upstream returns a 503 I retry with backoff, and a rate limit header tells me when to try again. " * 2
    assert gemini_adp.is_valid_output(text) is True


GOOD = "In my order service every request goes through an auth guard that checks the session table. " * 2
WEIGHING = GOOD + "I am weighing whether to introduce a local cache."


def test_post_with_an_invented_intention_is_rejected():
    assert gemini_adp.post_ok(WEIGHING, "Me preocupa el costo por request") is False
    assert gemini_adp.post_ok(WEIGHING, None) is False


def test_intention_is_allowed_when_the_note_states_it():
    assert gemini_adp.post_ok(WEIGHING, "Estoy evaluando agregar un cache local") is True


def test_clean_post_passes():
    assert gemini_adp.post_ok(GOOD, "Me preocupa el costo por request") is True


# ── refine_post ──────────────────────────────────────────────────────

def refine(monkeypatch, **overrides):
    call = CapturedCall("Un post " * 20)
    monkeypatch.setattr(gemini_adp, "generate", call)
    args = dict(topic="Serie 4", snippet="const a = 1;", file_path="order-service/src/auth.guard.ts",
                project="Scalable_ecommerce_api", author_note="Me preocupa el costo por request")
    args.update(overrides)
    gemini_adp.refine_post(**args)
    return call


def test_prompt_carries_project_file_and_note(monkeypatch):
    call = refine(monkeypatch)
    assert "Scalable_ecommerce_api" in call.prompt
    assert "order-service/src/auth.guard.ts" in call.prompt
    assert "Me preocupa el costo por request" in call.prompt


def test_persona_does_not_pretend_to_be_a_ten_year_senior(monkeypatch):
    call = refine(monkeypatch)
    assert "10+ years" not in call.system
    assert "You are a senior" not in call.system


def test_code_fence_follows_the_file_extension(monkeypatch):
    assert "```typescript" in refine(monkeypatch).prompt
    assert "```python" in refine(monkeypatch, file_path="app/service.py").prompt


def test_prompt_says_when_there_is_no_note(monkeypatch):
    assert "(none given)" in refine(monkeypatch, author_note=None).prompt


def test_generation_is_conservative_and_validates_intentions(monkeypatch):
    call = refine(monkeypatch)
    assert call.kwargs["temperature"] <= 0.5
    assert call.kwargs["validate"](WEIGHING) is False