import review
from kits import list_kits, save_kit_json

POST_DATA = {"file": "svc/auth.guard.ts", "topic": "Serie 4"}


def make_kit(tmp_path, name="Kit_1_a", thread="1/2 hola\n2/2 chau?", warnings=None):
    folder = tmp_path / "content_factory" / name
    folder.mkdir(parents=True, exist_ok=True)
    save_kit_json(str(folder), repo="r", project="p", post_data=POST_DATA,
                  linkedin_post="Un post " * 12, x_thread=thread, warnings=warnings or [])


def answer(monkeypatch, *replies):
    it = iter(replies)
    monkeypatch.setattr("builtins.input", lambda prompt="": next(it))


def statuses():
    return [k["status"] for k in list_kits()]


def test_approve(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    make_kit(tmp_path)
    answer(monkeypatch, "a")
    review.main()
    assert statuses() == ["approved"]


def test_discard(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    make_kit(tmp_path)
    answer(monkeypatch, "d")
    review.main()
    assert statuses() == ["discarded"]


def test_skip_keeps_the_kit_pending(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    make_kit(tmp_path)
    answer(monkeypatch, "s")
    review.main()
    assert statuses() == ["pending"]


def test_quit_stops_the_review(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    make_kit(tmp_path, "Kit_1_a")
    make_kit(tmp_path, "Kit_2_b")
    answer(monkeypatch, "q")
    review.main()
    assert statuses() == ["pending", "pending"]


def test_approving_a_kit_with_warnings_needs_confirmation(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    make_kit(tmp_path, warnings=["cifras inventadas: 60"])
    answer(monkeypatch, "a", "n", "s")      # aprobar -> "no" -> saltar
    review.main()
    assert statuses() == ["pending"]
    answer(monkeypatch, "a", "s")           # aprobar -> "sí"
    review.main()
    assert statuses() == ["approved"]


def test_cannot_approve_a_thread_with_a_tweet_over_280_chars(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    make_kit(tmp_path, thread="1/2 " + "x" * 300 + "\n2/2 fin?")
    answer(monkeypatch, "a", "d")           # aprobar (bloqueado) -> descartar
    review.main()
    assert statuses() == ["discarded"]


def test_editing_the_post_saves_it_and_clears_warnings(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    make_kit(tmp_path, warnings=["aviso"])
    monkeypatch.setattr(review, "edit_text", lambda text: "Post editado por mí")
    answer(monkeypatch, "p", "s")
    review.main()
    kit = list_kits()[0]
    assert kit["linkedin_post"] == "Post editado por mí"
    assert kit["warnings"] == [] and kit["status"] == "pending"


def test_too_long_reports_the_tweet_numbers():
    thread = "1/3 corto\n2/3 " + "x" * 300 + "\n3/3 corto?"
    assert review.too_long(thread) == [2]
    assert review.too_long("1/2 a\n2/2 b?") == []