"""Suite-wide hooks.

★ The phase / milestone files record outcomes with a module-level ``check(name, status, note)``
that appends to ``results`` and prints ``[FAIL]`` -- and never raises. Run as a script, their
``main()`` counts the FAILs and exits 1. Run under pytest, nothing read ``results``, so a test
whose every ``check`` recorded FAIL still PASSED. One of them (a full-suite subprocess rerun)
recursed into itself that way: each level timed out, recorded FAIL, and passed, and on Windows
the timeout killed only the venv launcher, leaving the real interpreter running -- every suite
run left a tail of orphaned full-suite runs eating memory.

``pytest_runtest_call`` below closes that for every such file at once: whatever a test appended
to its module's ``results`` with status ``FAIL`` fails the test, with the recorded name and note.

``live_llm`` tests call the real provider with the key in ``claw.toml`` and write real
``~/.claw`` state; they run only with ``CLAW_LIVE_LLM=1``.
"""
from __future__ import annotations

import os

import pytest


def pytest_collection_modifyitems(config, items):
    if os.environ.get("CLAW_LIVE_LLM", "").strip().lower() in {"1", "true", "yes", "on"}:
        return
    skip = pytest.mark.skip(reason="live LLM test: set CLAW_LIVE_LLM=1 (calls the real provider, writes ~/.claw)")
    for item in items:
        if "live_llm" in item.keywords:
            item.add_marker(skip)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    module = getattr(item, "module", None)
    results = getattr(module, "results", None)
    if not isinstance(results, list):
        return (yield)
    fail = getattr(module, "FAIL", "FAIL")
    before = len(results)
    outcome = yield
    failed = [r for r in results[before:] if isinstance(r, tuple) and len(r) >= 2 and r[1] == fail]
    if failed:
        lines = "\n".join(f"  {r[0]}" + (f" -- {r[2]}" if len(r) > 2 and r[2] else "") for r in failed)
        pytest.fail(f"{len(failed)} check(s) recorded FAIL:\n{lines}", pytrace=False)
    return outcome
