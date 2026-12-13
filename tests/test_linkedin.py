import contextlib
import io

import pytest
import requests

from publishers import linkedin_publisher as li

REGISTER_OK = {"value": {
    "uploadMechanism": {"com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest": {"uploadUrl": "https://upload.example/abc"}},
    "asset": "urn:li:digitalmediaAsset:XYZ"}}
POST_OK = {"id": "urn:li:share:123"}


class FakeResponse:
    def __init__(self, status=200, data=None, text=""):
        self.status_code, self._data, self.text = status, data, text

    def json(self):
        if self._data is None:
            raise ValueError("no es JSON")
        return self._data


class FakeRequests:
    """Reemplaza al módulo requests: devuelve las respuestas en orden y anota cada pedido."""
    RequestException = requests.RequestException

    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def _next(self, method, url, kwargs):
        self.calls.append((method, url, kwargs))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def post(self, url, **kwargs):
        return self._next("post", url, kwargs)

    def put(self, url, **kwargs):
        return self._next("put", url, kwargs)


def setup(monkeypatch, *responses, token="TOKEN123", urn="urn:li:person:abc"):
    fake = FakeRequests(*responses)
    monkeypatch.setattr(li, "requests", fake)
    monkeypatch.setattr(li, "ACCESS_TOKEN", token)
    monkeypatch.setattr(li, "PERSON_URN", urn)
    return fake


def image(tmp_path):
    path = tmp_path / "1_authority_shot.png"
    path.write_bytes(b"\x89PNG-contenido")
    return str(path)


def captured(fn, *args, **kwargs):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        result = fn(*args, **kwargs)
    return result, buf.getvalue()


# ── el post ──────────────────────────────────────────────────────────

def test_a_text_post_is_sent_with_no_media(monkeypatch):
    fake = setup(monkeypatch, FakeResponse(201, POST_OK))
    status, body = li.publish_linkedin("Hola LinkedIn")
    method, url, kw = fake.calls[0]
    content = kw["json"]["specificContent"]["com.linkedin.ugc.ShareContent"]
    assert (status, body) == (201, POST_OK) and url.endswith("/ugcPosts")
    assert content["shareCommentary"]["text"] == "Hola LinkedIn"
    assert content["shareMediaCategory"] == "NONE" and content["media"] == []
    assert kw["json"]["author"] == "urn:li:person:abc" and kw["json"]["lifecycleState"] == "PUBLISHED"


def test_the_token_goes_in_the_authorization_header(monkeypatch):
    fake = setup(monkeypatch, FakeResponse(201, POST_OK))
    li.publish_linkedin("x")
    assert fake.calls[0][2]["headers"]["Authorization"] == "Bearer TOKEN123"


def test_media_paths_defaults_to_none_without_crashing(monkeypatch):
    setup(monkeypatch, FakeResponse(201, POST_OK))
    assert li.publish_linkedin("sin imagen")[0] == 201


def test_a_post_with_an_image_registers_uploads_then_posts_in_that_order(monkeypatch, tmp_path):
    fake = setup(monkeypatch, FakeResponse(200, REGISTER_OK), FakeResponse(201), FakeResponse(201, POST_OK))
    li.publish_linkedin("con imagen", [image(tmp_path)])
    assert [(m, u.split("/")[-1]) for m, u, _ in fake.calls] == [
        ("post", "assets?action=registerUpload"), ("put", "abc"), ("post", "ugcPosts")]
    put = fake.calls[1][2]
    assert put["data"] == b"\x89PNG-contenido" and put["headers"]["Authorization"] == "Bearer TOKEN123"
    media = fake.calls[2][2]["json"]["specificContent"]["com.linkedin.ugc.ShareContent"]
    assert media["shareMediaCategory"] == "IMAGE"
    assert media["media"] == [{"status": "READY", "media": "urn:li:digitalmediaAsset:XYZ"}]


def test_the_image_is_registered_for_the_right_owner(monkeypatch):
    fake = setup(monkeypatch, FakeResponse(200, REGISTER_OK))
    li.register_upload()
    assert fake.calls[0][2]["json"]["registerUploadRequest"]["owner"] == "urn:li:person:abc"


# ── errores con mensajes claros ──────────────────────────────────────

def test_an_expired_token_says_to_renew_it_when_posting(monkeypatch):
    setup(monkeypatch, FakeResponse(401, {"message": "expired"}))
    with pytest.raises(li.LinkedInError, match="ACCESS_TOKEN"):
        li.publish_linkedin("x")


def test_an_expired_token_says_to_renew_it_when_registering_the_image(monkeypatch, tmp_path):
    setup(monkeypatch, FakeResponse(401, {"serviceErrorCode": 65601, "message": "revoked"}))
    with pytest.raises(li.LinkedInError, match="venció o fue revocado"):
        li.upload_image(image(tmp_path))


def test_a_403_names_the_missing_permission(monkeypatch):
    setup(monkeypatch, FakeResponse(403, {"message": "denied"}))
    with pytest.raises(li.LinkedInError, match="w_member_social"):
        li.publish_linkedin("x")


def test_a_429_says_to_wait(monkeypatch):
    setup(monkeypatch, FakeResponse(429, {}))
    with pytest.raises(li.LinkedInError, match="429"):
        li.publish_linkedin("x")


def test_other_errors_include_the_status_and_the_detail(monkeypatch):
    setup(monkeypatch, FakeResponse(422, {"message": "texto inválido"}))
    with pytest.raises(li.LinkedInError, match="422.*texto inválido"):
        li.publish_linkedin("x")


def test_an_unexpected_register_response_is_a_clear_error_not_a_keyerror(monkeypatch, tmp_path):
    setup(monkeypatch, FakeResponse(200, {"otra": "cosa"}))
    with pytest.raises(li.LinkedInError, match="formato inesperado"):
        li.upload_image(image(tmp_path))


def test_a_failed_image_upload_stops_before_creating_the_post(monkeypatch, tmp_path):
    fake = setup(monkeypatch, FakeResponse(200, REGISTER_OK), FakeResponse(500, {"message": "boom"}))
    with pytest.raises(li.LinkedInError, match="Subir la imagen"):
        li.publish_linkedin("x", [image(tmp_path)])
    assert not [c for c in fake.calls if c[1].endswith("ugcPosts")]


def test_a_200_is_not_enough_to_call_a_post_created(monkeypatch):
    setup(monkeypatch, FakeResponse(200, {}))
    with pytest.raises(li.LinkedInError):
        li.publish_linkedin("x")


# ── lo que usa publish.py ────────────────────────────────────────────

def test_post_to_linkedin_returns_true_only_when_linkedin_creates_the_post(monkeypatch):
    setup(monkeypatch, FakeResponse(201, POST_OK))
    ok, out = captured(li.post_to_linkedin, "Hola")
    assert ok is True and "publicado" in out


def test_post_to_linkedin_returns_exactly_a_boolean(monkeypatch, tmp_path):
    setup(monkeypatch, FakeResponse(401, {}))
    assert li.post_to_linkedin("x")  is False
    setup(monkeypatch, FakeResponse(200, REGISTER_OK), FakeResponse(201), FakeResponse(201, POST_OK))
    assert li.post_to_linkedin("x", image(tmp_path)) is True


@pytest.mark.parametrize("status", [400, 401, 403, 422, 429, 500])
def test_any_error_status_is_a_false_never_a_published_kit(status, monkeypatch):
    setup(monkeypatch, FakeResponse(status, {"message": "no"}))
    ok, out = captured(li.post_to_linkedin, "x")
    assert ok is False and "LinkedIn" in out


def test_an_expired_token_prints_what_to_do(monkeypatch):
    setup(monkeypatch, FakeResponse(401, {"message": "expired"}))
    _, out = captured(li.post_to_linkedin, "x")
    assert "ACCESS_TOKEN" in out


def test_network_errors_do_not_crash_and_are_false(monkeypatch):
    setup(monkeypatch, requests.Timeout("se agotó el tiempo"))
    ok, out = captured(li.post_to_linkedin, "x")
    assert ok is False and "red" in out


def test_a_missing_image_file_is_false_not_a_crash(monkeypatch, tmp_path):
    fake = setup(monkeypatch, FakeResponse(200, REGISTER_OK))
    ok, _ = captured(li.post_to_linkedin, "x", str(tmp_path / "no_existe.png"))
    assert ok is False and not [c for c in fake.calls if c[1].endswith("ugcPosts")]


def test_missing_credentials_are_reported_without_calling_linkedin(monkeypatch):
    fake = setup(monkeypatch, token=None)
    ok, out = captured(li.post_to_linkedin, "x")
    assert ok is False and "ACCESS_TOKEN" in out and fake.calls == []
    fake = setup(monkeypatch, urn=None)
    ok, out = captured(li.post_to_linkedin, "x")
    assert ok is False and "URN_PERSON" in out and fake.calls == []


def test_a_post_over_3000_chars_or_empty_is_rejected_before_calling_linkedin(monkeypatch):
    fake = setup(monkeypatch)
    assert captured(li.post_to_linkedin, "x" * 3001)[0] is False
    assert captured(li.post_to_linkedin, "   ")[0] is False
    assert fake.calls == []


def test_a_post_of_exactly_3000_chars_is_sent(monkeypatch):
    setup(monkeypatch, FakeResponse(201, POST_OK))
    assert captured(li.post_to_linkedin, "x" * 3000)[0] is True


# ── elegir la imagen ─────────────────────────────────────────────────

def test_the_first_png_in_alphabetical_order_is_chosen(tmp_path):
    for name in ["2_architecture.png", "1_authority_shot.png", "linkedin.md", "kit.json"]:
        (tmp_path / name).write_bytes(b"x")
    assert li.get_first_png(str(tmp_path)).endswith("1_authority_shot.png")


def test_no_png_means_none(tmp_path):
    (tmp_path / "linkedin.md").write_text("x")
    assert li.get_first_png(str(tmp_path)) is None


def test_png_detection_ignores_case(tmp_path):
    (tmp_path / "SHOT.PNG").write_bytes(b"x")
    assert li.get_first_png(str(tmp_path)).endswith("SHOT.PNG")