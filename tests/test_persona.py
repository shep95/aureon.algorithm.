"""The persona router must pick sensible branches and keep the prompt small."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from persona import build  # noqa: E402


def pick(text):
    return build.pick_branches([{"role": "user", "content": text}])


def test_simple_question_gets_core_only():
    assert pick("what is the capital of japan?") == []
    assert build.system_prompt([{"role": "user", "content": "hi"}]) == build.load("core")


def test_routes():
    assert "software" in pick("help me debug this python function")
    assert "security" in pick("is this login vulnerable to sql injection?")
    assert pick("@axrlen what happens to the dollar next year?")[0] == "prediction"
    assert pick("/automate build the landing page and deploy it")[0] == "automate"
    assert "spiritual" in pick("what does the gita say about dharma?")
    assert "design" in pick("pick a font and colour palette for my landing page")


def test_at_most_three_branches():
    many = "research the security of this python api design, predict the outcome, and calculate the probability"
    assert len(pick(many)) <= 3


def test_follow_up_keeps_context():
    msgs = [{"role": "user", "content": "debug my react code"}, {"role": "assistant", "content": "sure"},
            {"role": "user", "content": "and now?"}]
    assert "software" in build.pick_branches(msgs)


def test_every_branch_loads_and_prompt_stays_small():
    full = build.system_prompt(branches=build.all_branches())
    assert all(build.load(b) for b in build.all_branches())
    assert len(full.split()) < 2500  # the whole thing, every branch
    assert len(build.load("core").split()) < 400


def test_no_private_details_in_persona():
    text = build.system_prompt(branches=build.all_branches()).lower()
    for private in ("september 26", "2005", "northern india", "birthday"):
        assert private not in text


def test_conflicting_rules_resolved():
    text = build.system_prompt(branches=build.all_branches()).lower()
    assert "simple question, simple answer" in text
    assert "ethnicity" not in text
    assert "permission" in text  # offensive testing needs permission


def test_teaching_branch_routes_and_trigger_line_hidden():
    assert "teaching" in pick("teach me how photosynthesis works")
    assert "teaching" not in pick("what is the capital of japan?")
    assert "triggers" not in build.load("teaching")


def test_plugin_branch_drop_in(tmp_path, monkeypatch):
    branches = tmp_path / "branches"
    branches.mkdir()
    for f in (build.HERE / "branches").glob("*.md"):
        (branches / f.name).write_text(f.read_text())
    (branches / "cooking.md").write_text("<!-- triggers: \\b(recipe|cook|bake)\\b -->\ncooking branch\n- give quantities in grams and cups.\n")
    (branches / "broken.md").write_text("<!-- triggers: ([unclosed -->\nbroken\n")
    (tmp_path / "core.md").write_text(build.load("core"))
    monkeypatch.setattr(build, "HERE", tmp_path)
    assert "cooking" in pick("give me a recipe to bake bread")
    assert "cooking branch" in build.system_prompt([{"role": "user", "content": "bake a cake"}])


def test_branch_names_cannot_escape_folder():
    import pytest
    with pytest.raises(ValueError):
        build.load("../core")


def test_lite_core_for_small_models():
    lite = build.system_prompt([{"role": "user", "content": "debug my python and design the ui"}], lite=True)
    assert lite.startswith("you are aureon") and len(lite.split()) < len(build.system_prompt([{"role": "user", "content": "debug my python and design the ui"}]).split())
    assert "layers beneath" not in build.system_prompt([{"role": "user", "content": "hi"}], lite=True)
    assert lite.count("branch") <= 1


def test_branches_stay_stable_across_turns_for_cache_reuse():
    msgs = [{"role": "user", "content": "debug my python api"}, {"role": "assistant", "content": "ok"},
            {"role": "user", "content": "thanks"}, {"role": "assistant", "content": "sure"},
            {"role": "user", "content": "and the font for the landing page?"}]
    first = build.system_prompt(msgs[:1])
    later = build.system_prompt(msgs)
    assert later.startswith(first)  # earlier branches kept in place; new ones only appended
    assert build.system_prompt(msgs[:3]) == first  # "thanks" changes nothing
