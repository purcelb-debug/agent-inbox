import pytest

from agent_inbox.db import TaskStore


def test_update_rejects_unknown_columns(tmp_path):
    store = TaskStore(tmp_path / "t.db")
    task = store.create("x")
    with pytest.raises(ValueError, match="Can't update"):
        store.update(task.id, **{"text = 'hacked'; --": 1})


def test_citations_round_trip(tmp_path):
    store = TaskStore(tmp_path / "t.db")
    task = store.create("x")
    updated = store.update(task.id, citations=["https://a.example", "https://b.example"])
    assert updated.citations == ["https://a.example", "https://b.example"]


def test_data_survives_a_new_store(tmp_path):
    TaskStore(tmp_path / "t.db").create("remember me")
    assert TaskStore(tmp_path / "t.db").list()[0].text == "remember me"
