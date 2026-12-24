import asyncio
import inspect

import pytest

from conftest import FakeBrowser, FakePage

FAKE_ONLY = {
    "spec",
    "calls",
    "handlers",
    "fire",
    "acted",
    "commit",
    "typed",
    "status_code",
    "evaluate_result",
    "counts",
    "after_click_url",
    "navigates",
    "challenge_result",
    "field",
    "focus_steals",
    "focus_misses",
    "check_error",
}


def kind(member):
    if inspect.iscoroutinefunction(member):
        return "coroutine function"
    return "function" if inspect.isfunction(member) else "data"


def test_fakes_match_the_sdk():
    page = FakePage()
    wrong = []
    for fake in (page, FakeBrowser(page), page.keyboard, page.mouse, page.cdp):
        for name, member in {**vars(type(fake)), **vars(fake)}.items():
            if name.startswith("_") or name in FAKE_ONLY:
                continue
            real = (
                kind(getattr(fake.spec, name)) if hasattr(fake.spec, name) else "missing"
            )
            if kind(member) != real:
                wrong.append(f"{type(fake).__name__}.{name}: {kind(member)}, SDK: {real}")
    assert not wrong


def test_recorder_refuses_what_the_sdk_lacks():
    page = FakePage()
    asyncio.run(page.hover("#go"))
    assert page.called("hover") == [("hover", ("#go",), {})]
    cdp = FakeBrowser(page).cdp
    for fake, name in ((page, "double_click"), (page, "closed"), (cdp, "goto")):
        with pytest.raises(AttributeError, match=name):
            getattr(fake, name)
