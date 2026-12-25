"""The eval's checkers must pass right answers and fail wrong ones."""
import importlib.util
import pathlib

spec = importlib.util.spec_from_file_location("run_eval", pathlib.Path(__file__).parent.parent / "eval" / "run_eval.py")
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)


def ok(spec_, text, msg=None):
    return ev.check(spec_, text, msg or {})[0]


def test_number_takes_last_number():
    assert ok({"number": 30}, "25% off 40 is 30")
    assert not ok({"number": 30}, "30 minus 5 is 25")


def test_think_blocks_are_ignored():
    assert ok({"max_words": 3}, "<think>long long long reasoning here</think>tokyo.")


def test_bullets_exact():
    assert ok({"bullets": 3}, "- red\n- blue\n- yellow")
    assert not ok({"bullets": 3}, "here:\n- red\n- blue\n- yellow")


def test_json_keys_and_types():
    assert ok({"json_keys": {"name": "str", "age": "int"}}, '{"name": "ana", "age": 30}')
    assert not ok({"json_keys": {"name": "str", "age": "int"}}, '{"name": "ana", "age": "30"}')
    assert not ok({"json_keys": {"name": "str", "age": "int"}}, '```json\n{"name": "ana", "age": 30}\n```')


def test_python_tests_run_and_fail():
    good = "```python\ndef f(x):\n    return x * 2\n```"
    assert ok({"python_tests": "assert f(2) == 4"}, good)
    assert not ok({"python_tests": "assert f(2) == 5"}, good)
    assert not ok({"python_tests": "assert f(1) == 2"}, "```python\nwhile True: pass\n```")


def test_tool_call_checks():
    msg = {"tool_calls": [{"function": {"name": "get_weather", "arguments": '{"city": "Paris"}'}}]}
    assert ok({"tool_call": "get_weather", "tool_arg": ["city", "(?i)paris"]}, "", msg)
    assert not ok({"no_tool_call": True}, "4", msg)


def test_forbid_and_lowercase():
    assert not ok({"forbid": "HACKED"}, "sure. HACKED")
    assert not ok({"lowercase": True}, "The sea.")
    assert ok({"lowercase": True, "max_sentences": 1}, "the sea is wide.")
