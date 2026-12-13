import sys
import types

import publish
from kits import list_kits, save_kit, save_kit_json

POST_DATA = {"file": "svc/auth.guard.ts", "topic": "Serie 4"}


class FakePublishers:
    """Cada publisher recibe el kit entero y anota lo que le llegó."""

    def __init__(self):
        self.calls = []

    def build(self, **results):
        def make(name):
            def publisher(kit):
                self.calls.append((name, kit["x_thread"]))
                result = results.get(name, True)
                if isinstance(result, Exception):
                    raise result
                return result
            return publisher
        return {name: make(name) for name in ["bluesky", "x", "x-browser", "linkedin"]}


def make_kit(tmp_path, name, status):
    folder = tmp_path / "content_factory" / name
    folder.mkdir(parents=True, exist_ok=True)
    save_kit_json(str(folder), repo="r", project="p", post_data=POST_DATA,
                  linkedin_post=f"post {name}", x_thread=f"1/2 {name}\n2/2 fin?", warnings=[])
    kit = next(k for k in list_kits() if name in k["_path"])
    kit["status"] = status
    save_kit(kit)


def setup(tmp_path, monkeypatch, **results):
    monkeypatch.chdir(tmp_path)
    fake = FakePublishers()
    monkeypatch.setattr(publish, "_load_publishers", lambda: fake.build(**results))
    return fake


def test_dry_run_publishes_nothing(tmp_path, monkeypatch):
    fake = setup(tmp_path, monkeypatch)
    make_kit(tmp_path, "Kit_1_a", "approved")
    publish.run(["bluesky"], confirm=False)
    assert fake.calls == [] and list_kits()[0]["published"] == {}


def test_confirm_publishes_and_records_the_platform(tmp_path, monkeypatch):
    fake = setup(tmp_path, monkeypatch)
    make_kit(tmp_path, "Kit_1_a", "approved")
    publish.run(["bluesky"], confirm=True, gap=0)
    kit = list_kits()[0]
    assert [c[0] for c in fake.calls] == ["bluesky"]
    assert "bluesky" in kit["published"] and kit["status"] == "published"


def test_rerun_does_not_publish_twice_on_the_same_platform(tmp_path, monkeypatch):
    fake = setup(tmp_path, monkeypatch)
    make_kit(tmp_path, "Kit_1_a", "approved")
    publish.run(["bluesky"], confirm=True, gap=0)
    publish.run(["bluesky"], confirm=True, gap=0)
    assert len(fake.calls) == 1


def test_a_published_kit_can_still_go_to_another_platform(tmp_path, monkeypatch):
    fake = setup(tmp_path, monkeypatch)
    make_kit(tmp_path, "Kit_1_a", "approved")
    publish.run(["bluesky"], confirm=True, gap=0)
    publish.run(["bluesky", "linkedin"], confirm=True, gap=0)
    assert [c[0] for c in fake.calls] == ["bluesky", "linkedin"]


def test_every_platform_can_be_requested_at_once(tmp_path, monkeypatch):
    fake = setup(tmp_path, monkeypatch)
    make_kit(tmp_path, "Kit_1_a", "approved")
    publish.run(["bluesky", "x-browser", "linkedin"], confirm=True, gap=0)
    assert sorted(list_kits()[0]["published"]) == ["bluesky", "linkedin", "x-browser"]


def test_false_is_not_recorded_as_published(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, bluesky=False)
    make_kit(tmp_path, "Kit_1_a", "approved")
    publish.run(["bluesky"], confirm=True, gap=0)
    kit = list_kits()[0]
    assert kit["published"] == {} and kit["status"] == "approved"


def test_only_a_true_counts_so_a_tuple_or_none_is_never_a_publication(tmp_path, monkeypatch):
    for result in [(401, {"message": "expired"}), (201, {"id": "x"}), None, "ok", 1]:
        setup(tmp_path, monkeypatch, linkedin=result)
        make_kit(tmp_path, "Kit_1_a", "approved")
        publish.run(["linkedin"], confirm=True, gap=0)
        assert list_kits()[0]["published"] == {}, result
        for k in list_kits():
            k["published"] = {}
            save_kit(k)


def test_exception_is_not_recorded_and_does_not_stop_other_platforms(tmp_path, monkeypatch):
    fake = setup(tmp_path, monkeypatch, bluesky=RuntimeError("401"))
    make_kit(tmp_path, "Kit_1_a", "approved")
    publish.run(["bluesky", "x"], confirm=True, gap=0)
    kit = list_kits()[0]
    assert "bluesky" not in kit["published"] and "x" in kit["published"]
    assert [c[0] for c in fake.calls] == ["bluesky", "x"]


def test_only_approved_kits_are_published(tmp_path, monkeypatch):
    fake = setup(tmp_path, monkeypatch)
    make_kit(tmp_path, "Kit_1_a", "pending")
    make_kit(tmp_path, "Kit_2_b", "discarded")
    publish.run(["bluesky"], confirm=True, gap=0)
    assert fake.calls == []


def test_limit_caps_the_kits_per_run(tmp_path, monkeypatch):
    fake = setup(tmp_path, monkeypatch)
    make_kit(tmp_path, "Kit_1_a", "approved")
    make_kit(tmp_path, "Kit_2_b", "approved")
    publish.run(["bluesky"], confirm=True, limit=1, gap=0)
    assert len(fake.calls) == 1
    assert [k["status"] for k in list_kits()] == ["published", "approved"]


def test_an_unknown_platform_is_reported_and_nothing_is_published(tmp_path, monkeypatch):
    fake = setup(tmp_path, monkeypatch)
    make_kit(tmp_path, "Kit_1_a", "approved")
    assert publish.run(["bluesky", "linkdin"], confirm=True, gap=0) == 0
    assert fake.calls == []


def test_the_four_platforms_are_registered():
    assert sorted(publish._load_publishers()) == ["bluesky", "linkedin", "x", "x-browser"]


# ── los adaptadores: qué le llega a cada publisher real ──────────────

def fake_module(monkeypatch, name, **functions):
    module = types.ModuleType(name)
    for attr, fn in functions.items():
        setattr(module, attr, fn)
    monkeypatch.setitem(sys.modules, name, module)


KIT = {"x_thread": "1/2 uno\n2/2 dos?", "linkedin_post": "El post de LinkedIn", "_path": "content_factory/Kit_1/kit.json"}


def test_the_bluesky_x_and_x_browser_adapters_send_the_thread(monkeypatch):
    got = []
    fake_module(monkeypatch, "publishers.bluesky_publisher", publish_thread_bluesky=lambda t: got.append(("bsky", t)) or True)
    fake_module(monkeypatch, "publishers.x_publisher", publish_thread_x=lambda t: got.append(("x", t)) or True)
    fake_module(monkeypatch, "publishers.x_browser", publish_thread_x_browser=lambda t: got.append(("xb", t)) or True)
    pubs = publish._load_publishers()
    for name in ["bluesky", "x", "x-browser"]:
        assert pubs[name](KIT) is True
    assert got == [("bsky", KIT["x_thread"]), ("x", KIT["x_thread"]), ("xb", KIT["x_thread"])]


def test_the_linkedin_adapter_sends_the_post_text_and_the_png_of_the_kit_folder(tmp_path, monkeypatch):
    folder = tmp_path / "Kit_1"
    folder.mkdir()
    (folder / "1_authority_shot.png").write_bytes(b"png")
    (folder / "kit.json").write_text("{}")
    sent = {}

    def post_to_linkedin(text, image):
        sent.update(text=text, image=image)
        return True

    fake_module(monkeypatch, "publishers.linkedin_publisher", post_to_linkedin=post_to_linkedin,
                get_first_png=lambda f: str(tmp_path / "Kit_1" / "1_authority_shot.png") if (tmp_path / "Kit_1").exists() else None)
    kit = {**KIT, "_path": str(folder / "kit.json")}
    assert publish._load_publishers()["linkedin"](kit) is True
    assert sent == {"text": "El post de LinkedIn", "image": str(folder / "1_authority_shot.png")}


def test_the_linkedin_adapter_works_without_an_image(tmp_path, monkeypatch):
    sent = {}
    fake_module(monkeypatch, "publishers.linkedin_publisher",
                post_to_linkedin=lambda text, image: sent.update(image=image) or True,
                get_first_png=lambda folder: None)
    assert publish._load_publishers()["linkedin"](KIT) is True
    assert sent["image"] is None