"""Structured output, long-chat compression and the memory vault."""
import json
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "gateway"))
import aureon_gateway as gw  # noqa: E402
import features  # noqa: E402

SCHEMA = {"type": "object", "required": ["name", "age"], "additionalProperties": False,
          "properties": {"name": {"type": "string", "minLength": 1}, "age": {"type": "integer", "minimum": 0},
                         "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 3}}}


# ---------------------------------------------------------------- schema
def test_schema_accepts_good_and_names_problems():
    assert features.validate({"name": "ana", "age": 3}, SCHEMA) == []
    errs = features.validate({"name": "", "age": True, "x": 1, "tags": ["a", 2]}, SCHEMA)
    assert any("shorter" in e for e in errs) and any("expected integer" in e for e in errs)
    assert any("unexpected key 'x'" in e for e in errs) and any("tags[1]" in e for e in errs)


def test_check_json_strips_fences_and_rejects_bad_json():
    assert features.check_json('```json\n{"name":"a","age":1}\n```', SCHEMA)[1] == []
    assert features.check_json("not json", SCHEMA)[1][0].startswith("not valid json")


def test_schema_of_reads_openai_format():
    body = {"response_format": {"type": "json_schema", "json_schema": {"name": "p", "schema": SCHEMA}}}
    assert features.schema_of(body) == SCHEMA
    assert features.schema_of({}) is None


def test_pipeline_retries_once_on_bad_json(monkeypatch):
    replies = iter(['{"name": "ana"}', '{"name": "ana", "age": 30}'])
    sent = []

    def fake_post(url, body, **k):
        sent.append(body)
        return {"choices": [{"message": {"content": next(replies)}}]}

    monkeypatch.setattr(gw, "post_json", fake_post)
    cfg = {"upstream": "http://x", "persona": None, "vault": None, "compressor": None}
    body = {"messages": [{"role": "user", "content": "make a person"}],
            "response_format": {"type": "json_schema", "json_schema": {"schema": SCHEMA}}}
    out = gw.chat_pipeline(cfg, body, "u")
    assert out["aureon"]["schema_ok"] is True and len(sent) == 2
    assert "missing 'age'" in sent[1]["messages"][-1]["content"]


# ---------------------------------------------------------------- compression
def long_chat(n=40):
    msgs = [{"role": "system", "content": "you are aureon."}]
    for i in range(n):
        msgs += [{"role": "user", "content": f"fact {i}: " + "x" * 400}, {"role": "assistant", "content": "noted " * 50}]
    return msgs


def test_short_chat_untouched():
    c = features.Compressor(limit=10000, keep=4)
    msgs = long_chat(2)
    assert c(msgs, lambda m: "never called") == (msgs, False)


def test_long_chat_summarized_and_cached():
    calls = []

    def ask(m):
        calls.append(m)
        return "user gave facts 0-35."

    c = features.Compressor(limit=2000, keep=4)
    msgs = long_chat()
    out, squeezed = c(msgs, ask)
    assert squeezed and out[0]["role"] == "system" and "you are aureon." in out[0]["content"]
    assert "summary" in out[0]["content"] and out[-1] == msgs[-1] and len(out) < len(msgs)
    assert out[1]["role"] == "user"  # recent part starts at a user turn
    c(msgs, ask)
    assert len(calls) == 1  # second time comes from the cache


def test_compression_never_splits_tool_call_from_result():
    msgs = long_chat(20) + [{"role": "user", "content": "go"},
                            {"role": "assistant", "content": "", "tool_calls": [{"id": "1"}]},
                            {"role": "tool", "content": "r"}, {"role": "assistant", "content": "done"}]
    out, _ = features.Compressor(limit=1000, keep=2)(msgs, lambda m: "s")
    roles = [m["role"] for m in out]
    assert roles[1] == "user" and "tool" in roles and roles.index("tool") > roles.index("assistant")


# ---------------------------------------------------------------- vault
@pytest.fixture()
def vault(tmp_path):
    return features.Vault(str(tmp_path / "mem"), "a long enough test secret")


def test_vault_roundtrip_and_encryption(vault, tmp_path):
    vault.add("alice", "my dog is called max")
    vault.add("alice", "i prefer short answers")
    assert [n["text"] for n in vault.list("alice")] == ["my dog is called max", "i prefer short answers"]
    raw = b"".join(p.read_bytes() for p in (tmp_path / "mem").iterdir())
    assert b"max" not in raw and b"short answers" not in raw  # stored encrypted
    assert vault.recall("alice", "what is my dog called?") == ["my dog is called max"]


def test_vault_users_are_separate(vault):
    vault.add("alice", "secret plan alpha")
    assert vault.list("bob") == [] and vault.recall("bob", "secret plan") == []


def test_vault_file_cannot_be_moved_to_another_user(vault, tmp_path):
    vault.add("alice", "alice note")
    folder = tmp_path / "mem"
    a = vault._path("alice")
    a.replace(vault._path("bob"))  # attacker renames alice's file to bob's
    with pytest.raises(Exception):
        vault.list("bob")  # bound to alice by associated data, so it won't decrypt for bob


def test_vault_delete_and_clear(vault):
    n = vault.add("u", "one")
    vault.add("u", "two")
    assert vault.delete("u", n["id"]) and [x["text"] for x in vault.list("u")] == ["two"]
    vault.clear("u")
    assert vault.list("u") == []


def test_vault_rejects_weak_key(tmp_path):
    with pytest.raises(ValueError):
        features.Vault(str(tmp_path), "short")


def test_pipeline_recalls_memory_only_when_asked(monkeypatch, vault):
    sent = []
    monkeypatch.setattr(gw, "post_json", lambda url, body, **k: sent.append(body) or {"choices": [{"message": {"content": "ok"}}]})
    vault.add("u", "my favourite colour is gold")
    cfg = {"upstream": "http://x", "persona": None, "vault": vault, "compressor": None}
    gw.chat_pipeline(cfg, {"messages": [{"role": "user", "content": "what colour do i like?"}]}, "u")
    assert "gold" not in json.dumps(sent[-1])
    out = gw.chat_pipeline(cfg, {"messages": [{"role": "user", "content": "what colour do i like?"}], "memory": True}, "u")
    assert "gold" in sent[-1]["messages"][0]["content"] and out["aureon"]["memories_used"] == 1
