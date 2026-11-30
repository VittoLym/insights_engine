import json

from kits import list_kits, save_kit, save_kit_json

POST_DATA = {"file": "svc/auth.guard.ts", "topic": "Serie 4"}


def make_kit(tmp_path, name="Kit_1_a", post="Post único", thread="1/2 a\n2/2 b?", warnings=None):
    folder = tmp_path / "content_factory" / name
    folder.mkdir(parents=True, exist_ok=True)
    save_kit_json(str(folder), repo="https://github.com/x/y", project="y", post_data=POST_DATA,
                  linkedin_post=post, x_thread=thread, warnings=warnings or [])
    return folder


def test_new_kit_starts_pending_with_its_fields(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    make_kit(tmp_path, warnings=["aviso"])
    kit = list_kits()[0]
    assert kit["status"] == "pending"
    assert kit["project"] == "y" and kit["file"] == "svc/auth.guard.ts"
    assert kit["warnings"] == ["aviso"] and kit["published"] == {}


def test_accents_are_stored_readable(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    folder = make_kit(tmp_path, post="Guardo la sesión")
    assert "sesión" in (folder / "kit.json").read_text(encoding="utf-8")


def test_pending_kit_is_overwritten_by_a_new_run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    make_kit(tmp_path, post="viejo")
    make_kit(tmp_path, post="nuevo")
    assert list_kits()[0]["linkedin_post"] == "nuevo"


def test_approved_kit_is_not_overwritten(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    make_kit(tmp_path, post="aprobado")
    kit = list_kits()[0]
    kit["status"] = "approved"
    save_kit(kit)
    make_kit(tmp_path, post="intruso")
    kit = list_kits()[0]
    assert kit["status"] == "approved" and kit["linkedin_post"] == "aprobado"


def test_published_kit_is_not_overwritten(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    make_kit(tmp_path)
    kit = list_kits()[0]
    kit["status"] = "published"
    save_kit(kit)
    make_kit(tmp_path, post="intruso")
    assert list_kits()[0]["status"] == "published"


def test_list_kits_filters_by_status(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    make_kit(tmp_path, "Kit_1_a")
    make_kit(tmp_path, "Kit_2_b")
    second = list_kits()[1]
    second["status"] = "discarded"
    save_kit(second)
    assert len(list_kits(["pending"])) == 1
    assert len(list_kits(["discarded"])) == 1
    assert len(list_kits()) == 2


def test_save_kit_does_not_leak_internal_path_key(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    folder = make_kit(tmp_path)
    save_kit(list_kits()[0])
    assert "_path" not in json.loads((folder / "kit.json").read_text(encoding="utf-8"))


def test_folders_without_kit_json_are_ignored(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "content_factory" / "Kit_viejo").mkdir(parents=True)
    assert list_kits() == []