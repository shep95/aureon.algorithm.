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
