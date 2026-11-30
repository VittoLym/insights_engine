import publish
from kits import list_kits, save_kit, save_kit_json

POST_DATA = {"file": "svc/auth.guard.ts", "topic": "Serie 4"}


class FakePublishers:
    def __init__(self):
        self.calls = []

    def build(self, bluesky_result=True, x_result=True):
        def bluesky(text):
            self.calls.append(("bluesky", text))
            if isinstance(bluesky_result, Exception):
                raise bluesky_result
            return bluesky_result

        def x(text):
            self.calls.append(("x", text))
            if isinstance(x_result, Exception):
                raise x_result
            return x_result

        return {"bluesky": bluesky, "x": x}


def make_kit(tmp_path, name, status):
    folder = tmp_path / "content_factory" / name
    folder.mkdir(parents=True, exist_ok=True)
    save_kit_json(str(folder), repo="r", project="p", post_data=POST_DATA,
                  linkedin_post="post", x_thread=f"1/2 {name}\n2/2 fin?", warnings=[])
    kit = [k for k in list_kits() if name in k["_path"]][0]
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
    assert fake.calls == []
    assert list_kits()[0]["published"] == {}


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
    publish.run(["bluesky", "x"], confirm=True, gap=0)
    assert [c[0] for c in fake.calls] == ["bluesky", "x"]


def test_false_result_is_not_recorded_as_published(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, bluesky_result=False)
    make_kit(tmp_path, "Kit_1_a", "approved")
    publish.run(["bluesky"], confirm=True, gap=0)
    kit = list_kits()[0]
    assert kit["published"] == {} and kit["status"] == "approved"


def test_exception_is_not_recorded_and_does_not_stop_other_platforms(tmp_path, monkeypatch):
    fake = setup(tmp_path, monkeypatch, bluesky_result=RuntimeError("401"))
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