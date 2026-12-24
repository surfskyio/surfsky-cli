import asyncio
import json
import time

import pytest
from surfsky import CDPError

from conftest import HTML, RECORD, STATE
from surfsky_cli import config, session


class ScriptedCDP:
    response_status = 200
    evaluate_result = None

    def __init__(self, targets):
        self.connected = True
        self.commands = []
        self.handlers = {}
        self.targets = targets  # target id → url

    def on(self, event, handler):
        self.handlers[event] = handler

    async def start(self):
        return None

    async def stop(self):
        self.connected = False

    async def post(self, method, params=None, session_id=None):
        result = await self.send(method, params, session_id)
        reply = asyncio.get_running_loop().create_future()
        reply.set_result(result)
        return 0, reply

    async def send(self, method, params=None, session_id=None):
        self.commands.append((method, params, session_id))
        match method:
            case "Target.setAutoAttach":
                for target_id, url in self.targets.items():
                    self.handlers["Target.attachedToTarget"](
                        {
                            "sessionId": f"sess-{target_id}",
                            "targetInfo": {
                                "type": "page",
                                "targetId": target_id,
                                "url": url,
                            },
                        },
                        None,
                    )
            case "Target.getTargetInfo":
                target_id = params["targetId"]
                return {"targetInfo": {"title": "T", "url": self.targets[target_id]}}
            case "Page.handleJavaScriptDialog":
                raise CDPError("No dialog is showing")
            case "Page.navigate" | "Page.reload":
                target_id = session_id.removeprefix("sess-")
                if params:
                    self.targets[target_id] = params["url"]
                for name in ("init", "load"):
                    self.handlers["Page.lifecycleEvent"](
                        {"frameId": target_id, "loaderId": "L1", "name": name},
                        session_id,
                    )
                return {"loaderId": "L1"}
            case "Captcha.solve":
                return {"challenge": "none"}
            case "Page.createIsolatedWorld":
                return {"executionContextId": 1}
            case "Runtime.evaluate":
                if "responseStatus" not in params["expression"]:
                    return {"result": {"value": self.evaluate_result}}
                return {"result": {"type": "number", "value": self.response_status}}
            case "DOM.getDocument":
                return {"root": {"nodeId": 1}}
            case "DOM.querySelector":
                return {"nodeId": 2}
            case "DOM.resolveNode":
                return {"object": {"objectId": "O2"}}
            case "Runtime.callFunctionOn":
                return {"result": {"value": True}}  # the element has focus
            case "DOM.getOuterHTML":
                return {"outerHTML": HTML}
        return {}


class Registry(list):
    def __init__(self, targets):
        super().__init__()
        self.targets = targets

    def __call__(self, ws, **kwargs):
        client = ScriptedCDP(self.targets)
        self.append(client)
        return client

    @property
    def commands(self):
        return [command for client in self for command in client.commands]


@pytest.fixture
def cdp(monkeypatch):
    registry = Registry({"T1": "https://e.test/", "T2": "https://e.test/two"})
    monkeypatch.setattr("surfsky.browser.browser.CDPClient", registry)
    return registry


def test_reconnect_twice_picks_tab_reapplies_blocking_clears_dialog(
    home, cdp, monkeypatch
):
    config.save_session({**RECORD, "block_resources": ["image"], "dialogs": "accept"})
    config.save_state("S1", {**STATE, "target_id": "T2"})
    monkeypatch.setenv("SURFSKY_SESSION", "S1")

    async def once():
        async with session.attached(config.Settings()) as a:
            return a.page.target_id, len(a.browser.pages), await a.page.url()

    assert asyncio.run(once()) == ("T2", 2, "https://e.test/two")
    assert asyncio.run(once()) == ("T2", 2, "https://e.test/two")
    assert len(cdp) == 2 and all(not client.connected for client in cdp)

    enables = [c for c in cdp.commands if c[0] == "Fetch.enable"]
    assert len(enables) == 4  # two pages, two connections
    assert all(
        {"urlPattern": "*", "resourceType": "Image"} in c[1]["patterns"] for c in enables
    )

    dialogs = [c for c in cdp.commands if c[0] == "Page.handleJavaScriptDialog"]
    assert dialogs == [("Page.handleJavaScriptDialog", {"accept": True}, "sess-T2")] * 2

    assert "Runtime.enable" not in [c[0] for c in cdp.commands]  # the SDK's rule holds
    assert config.load_state("S1")["last_used"] > 0


def test_commands_stay_on_the_tab_the_first_one_ran_on(home, cdp, invoke, monkeypatch):
    config.save_session(dict(RECORD))
    monkeypatch.setenv("SURFSKY_SESSION", "S1")
    cdp.targets = {"T1": "https://e.test/"}
    assert invoke("get", "url").stdout == "https://e.test/\n"
    assert config.load_state("S1")["target_id"] == "T1"

    # a click opened a second tab, and Chrome attaches the newer tab first
    cdp.targets = {"T2": "https://e.test/two", "T1": "https://e.test/"}
    assert invoke("get", "url").stdout == "https://e.test/\n"


def test_a_tab_that_is_gone_costs_the_tab_wait_once(home, cdp, invoke, monkeypatch):
    config.save_session(dict(RECORD))
    config.save_state("S1", {"target_id": "T3"})
    monkeypatch.setenv("SURFSKY_SESSION", "S1")
    monkeypatch.setattr(session, "TAB_WAIT", 0.3)
    cdp.targets = {"T1": "https://e.test/"}

    assert invoke("get", "url").stdout == "https://e.test/\n"
    assert config.load_state("S1")["target_id"] == "T1"
    started = time.monotonic()
    assert invoke("get", "url").stdout == "https://e.test/\n"
    assert time.monotonic() - started < session.TAB_WAIT


def test_ref_invalidated_by_navigation(home, cdp, monkeypatch):
    config.save_session(dict(RECORD))
    config.save_state("S1", {**STATE, "refs_url": "https://e.test/old"})
    monkeypatch.setenv("SURFSKY_SESSION", "S1")

    async def resolve():
        async with session.attached(config.Settings()) as a:
            return await session.resolve_target(a, "@1")

    with pytest.raises(session.StaleRef, match="page is now https://e.test/"):
        asyncio.run(resolve())


def test_goto_and_reload_report_the_status(home, cdp, invoke):
    config.save_session(dict(RECORD))
    page = {"ok": True, "url": "https://e.test/new", "title": "T"}
    opened = invoke("--session", "S1", "goto", "e.test/new", "--json")
    assert opened.exit_code == 0, opened.output
    assert json.loads(opened.stdout) == {**page, "navigated": True, "status": 200}
    text = "url: https://e.test/new\ntitle: T\nnavigated: false\nstatus: 200\n"
    for command in (("goto", "e.test/new"), ("reload",)):
        result = invoke("--session", "S1", *command)
        assert (result.exit_code, result.stdout) == (0, text), result.output
    reloaded = invoke("--session", "S1", "reload", "--json")
    assert json.loads(reloaded.stdout) == {**page, "navigated": False, "status": 200}


def test_a_page_with_no_response_has_an_empty_status(home, cdp, invoke, monkeypatch):
    monkeypatch.setattr(ScriptedCDP, "response_status", 0)  # what about:blank reads
    config.save_session(dict(RECORD))
    result = invoke("--session", "S1", "reload")
    assert result.exit_code == 0, result.output
    assert result.stdout == "url: https://e.test/\ntitle: T\nnavigated: false\nstatus: \n"
    data = json.loads(invoke("--session", "S1", "reload", "--json").stdout)
    assert data["ok"] and data["status"] is None


def test_get_and_snapshot_read_the_page(home, cdp, invoke, monkeypatch):
    config.save_session(dict(RECORD))
    link = {"ref": 1, "role": "link", "name": "x", "selector": "a", "href": "/x"}
    found = {"items": [link], "total": 1, "unreachable": []}
    monkeypatch.setattr(ScriptedCDP, "evaluate_result", found)
    for what, printed in (("url", "https://e.test/"), ("title", "T"), ("html", HTML)):
        result = invoke("--session", "S1", "get", what)
        assert (result.exit_code, result.stdout) == (0, f"{printed}\n"), result.output
    result = invoke("--session", "S1", "snapshot")
    assert result.exit_code == 0, result.output
    assert result.stdout == 'url: https://e.test/  title: T\n[@1] link "x" href=/x\n'
    data = json.loads(invoke("--session", "S1", "snapshot", "--json").stdout)
    assert data == {"ok": True, "url": "https://e.test/", "title": "T", **found}


def test_fill_sends_human_input(home, cdp, invoke, monkeypatch):
    config.save_session(dict(RECORD))
    field = {"editable": True, "value": "", "focused": True}
    monkeypatch.setattr(ScriptedCDP, "evaluate_result", field)
    result = invoke("--session", "S1", "fill", "#q", "hello")
    text = "url: https://e.test/\ntitle: T\nnavigated: false\n"
    assert (result.exit_code, result.stdout) == (0, text), result.output
    assert [c[:2] for c in cdp.commands if c[0].startswith("Human.")] == [
        ("Human.click", {"selector": "#q"}),
        ("Human.press", {"key": "ControlOrMeta+a"}),
        ("Human.type", {"text": "hello"}),
    ]


def test_scrape_reads_the_page_of_a_session(home, cdp, invoke):
    config.save_session(dict(RECORD))
    page = {"ok": True, "url": "https://e.test/", "status": 200, "title": "T"}
    markdown = "# Hi\n\nText [x](/x)\n"
    result = invoke("scrape", "--session", "S1", "--json")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {**page, "markdown": markdown}
    result = invoke("scrape", "--session", "S1", "--format", "markdown,links")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {
        **page,
        "markdown": markdown,
        "links": ["https://e.test/x"],
    }
