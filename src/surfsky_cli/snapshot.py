import contextlib
import json
import re
from collections import Counter
from typing import Any
from weakref import WeakKeyDictionary

import anyio
from surfsky import Page, SurfskyError

# Read the DOM in the SDK's isolated context; resolve refs through CSS selectors.
# ponytail: accessible names are approximated here; switch to
# Accessibility.getFullAXTree if agents misidentify elements.
SCRIPT = r"""(limit, interactive, find) => {
  const INTERACTIVE = 'a[href], button, input, select, textarea, summary, [role], '
    + '[contenteditable=""], [contenteditable="true"]';
  const selector = INTERACTIVE + ', h1, h2, h3, h4, h5, h6';
  const only = find && find.selector;  // one element, for a check of its ref
  const INPUT_ROLES = {checkbox: 'checkbox', radio: 'radio', submit: 'button', button: 'button',
    reset: 'button', image: 'button', range: 'slider', file: 'file', search: 'searchbox'};
  const roleOf = el => {
    const tag = el.tagName.toLowerCase();
    const role = el.getAttribute('role');
    if (role) return role;
    if (/^h[1-6]$/.test(tag)) return 'heading';
    if (tag === 'a') return 'link';
    if (tag === 'button' || tag === 'summary') return 'button';
    if (tag === 'select') return 'combobox';
    if (tag === 'textarea') return 'textbox';
    if (tag === 'input') return INPUT_ROLES[(el.type || 'text').toLowerCase()] || 'textbox';
    if (el.isContentEditable) return 'textbox';
    return tag;
  };
  const text = el => (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 100);
  const nameOf = el => {
    const label = el.getAttribute('aria-label');
    if (label) return label.trim();
    const ids = el.getAttribute('aria-labelledby');
    if (ids) {
      const named = ids.split(/\s+/).map(id => document.getElementById(id)).filter(Boolean).map(text).join(' ').trim();
      if (named) return named;
    }
    if (el.labels && el.labels.length) return text(el.labels[0]);
    if (el.tagName === 'INPUT' && ['submit', 'button', 'reset'].includes(el.type)) return el.value;
    return el.placeholder || text(el) || el.title || el.alt || '';
  };
  const unique = id => document.querySelectorAll('#' + CSS.escape(id)).length === 1;
  const cssPath = el => {
    const parts = [];
    for (let node = el; node && node.nodeType === 1 && node !== document.documentElement; node = node.parentElement) {
      if (node.id && unique(node.id)) {
        parts.unshift('#' + CSS.escape(node.id));
        return parts.join(' > ');
      }
      let part = node.tagName.toLowerCase();
      const siblings = node.parentElement
        ? Array.from(node.parentElement.children).filter(s => s.tagName === node.tagName) : [];
      if (siblings.length > 1) part += ':nth-of-type(' + (siblings.indexOf(node) + 1) + ')';
      parts.unshift(part);
    }
    return parts.join(' > ');
  };
  const visible = el => {
    const box = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return box.width > 0 && box.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
  };
  const needles = (only ? '' : find || '').toLowerCase().split('|').map(s => s.trim()).filter(Boolean);
  const matches = item => {
    const text = [item.role, item.name, item.href || '', item.selector].join(' ').toLowerCase();
    return !needles.length || needles.some(needle => text.includes(needle));
  };
  const NATIVE = 'button, a[href], input, select, textarea';
  // a design-system button: a custom element whose open shadow root is one button or link of its size
  const wrappedControl = el => {
    if (!el.shadowRoot || !el.tagName.includes('-') || el.querySelector(NATIVE)) return null;
    const inside = el.shadowRoot.querySelectorAll(NATIVE);
    if (inside.length !== 1 || !inside[0].matches('button, a[href]')) return null;
    const host = el.getBoundingClientRect(), inner = inside[0].getBoundingClientRect();
    return inner.width * inner.height * 2 >= host.width * host.height ? inside[0] : null;
  };
  // a form's control named matches hides the form's own method, so no el.matches on every element
  const native = new Set(document.querySelectorAll(selector));
  const listed = only ? document.querySelectorAll(only)
    : Array.from(document.querySelectorAll('*')).filter(el => native.has(el) || wrappedControl(el));
  const items = [];
  let ref = 0, total = 0;
  for (const el of listed) {
    if ((el.tagName === 'INPUT' && el.type === 'hidden') || !visible(el)) continue;
    const roleAttr = el.getAttribute('role');
    if (roleAttr === 'presentation' || roleAttr === 'none') continue;
    if (roleAttr === 'img' && !nameOf(el)) continue;  // an icon: nothing to act on or read
    ref++;  // before any filter: a number means one element whatever the filter
    const control = wrappedControl(el) || el;
    if (interactive && control === el && !el.matches(INTERACTIVE)) continue;
    const role = roleAttr || roleOf(control);
    const item = {ref, role, name: nameOf(el), selector: cssPath(el)};
    if (/^H[1-6]$/.test(el.tagName)) item.level = Number(el.tagName[1]);
    if (control.tagName === 'A' && control.href) item.href = control.href;
    if (typeof el.name === 'string' && el.name) item.input_name = el.name;
    const field = ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName)
      && !['submit', 'button', 'reset', 'checkbox', 'radio'].includes(el.type);
    if (field) {
      if (el.tagName === 'INPUT') item.type = el.type;
      if (el.value && el.type !== 'password') item.value = String(el.value).slice(0, 100);
    }
    if (role === 'checkbox' || role === 'radio') item.checked = !!el.checked;
    if (el.tagName === 'SELECT') item.options = Array.from(el.options).slice(0, 20).map(o => o.value);
    if (control.disabled) item.disabled = true;
    if (!matches(item)) continue;
    total++;
    if (items.length < limit) items.push(item);
  }
  const unreachable = [];
  if (only) return {items, total, unreachable};
  for (const frame of document.querySelectorAll('iframe')) {
    if (visible(frame)) unreachable.push({kind: 'iframe', src: frame.src || '', selector: cssPath(frame)});
  }
  for (const el of document.querySelectorAll('*')) {
    if (el.shadowRoot && visible(el) && !wrappedControl(el)) unreachable.push({kind: 'shadow', tag: el.tagName.toLowerCase(), selector: cssPath(el)});
  }
  return {items, total, unreachable};
}"""

DEFAULT_LIMIT = 500
KEYS = ("href", "type", "input_name", "value", "checked", "options", "disabled")


async def take(
    page: Page,
    *,
    limit: int = DEFAULT_LIMIT,
    interactive: bool = False,
    find: str | None = None,
) -> dict[str, Any]:
    data = await page.evaluate(SCRIPT, limit, interactive, find)
    for item in data["items"]:
        base, mark, query = item.get("href", "").partition("?")
        if len(query) > 40:
            item["href"] = f"{base}{mark}{query[:40]}..."
    return data


async def role_and_name(page: Page, selector: str) -> list[list[str]]:
    """Role and name of what `selector` now leads to, read without walking the page."""
    data = await page.evaluate(SCRIPT, 1, False, {"selector": selector})
    return [
        [item["role"], item.get("name", "")]
        for item in data["items"]
        if item["selector"] == selector
    ]


def save_refs(
    state: dict[str, Any],
    target_id: str,
    url: str,
    data: dict[str, Any],
    *,
    merge: bool = False,
) -> None:
    """Replace the saved refs; `merge` keeps those of the same tab and URL."""
    same_page = (state.get("refs_target_id"), state.get("refs_url")) == (target_id, url)
    kept = state.get("refs") if merge and same_page else None
    names = state.get("ref_names") if kept else None
    state["refs"] = (kept or {}) | {
        str(item["ref"]): item["selector"] for item in data["items"]
    }
    state["ref_names"] = (names or {}) | {
        str(item["ref"]): [item["role"], item.get("name", "")] for item in data["items"]
    }
    state["refs_target_id"] = target_id
    state["refs_url"] = url
    state["unreachable"] = len(data.get("unreachable") or [])


def quote(value: Any) -> str:
    # JSON escapes ASCII line breaks and leaves the Unicode ones
    return re.sub(r"\s", " ", json.dumps(value, ensure_ascii=False))


def token(value: Any) -> str:
    """A str bare when it cannot be read as more than one field or row, else quoted."""
    plain = isinstance(value, str) and value.isprintable() and value
    return value if plain and not re.search(r'[\s"]', value) else quote(value)


def render_items(data: dict[str, Any]) -> str:
    lines = []
    for item in data["items"]:
        head = f"[@{item['ref']}] {token(item['role'])} {quote(item.get('name', ''))}"
        if item.get("level"):
            head += f" (h{item['level']})"
        extra = " ".join(f"{key}={token(item[key])}" for key in KEYS if key in item)
        lines.append(f"{head} {extra}".rstrip())
    blocks = []
    for block in data.get("unreachable") or []:
        what = (
            f"src={token(block['src'])}"
            if block["kind"] == "iframe"
            else f"<{block['tag']}> shadow root"
        )
        blocks.append(f"[--] {block['kind']} {what} (content not reachable)")
    lines += [row if n == 1 else f"{row} x{n}" for row, n in Counter(blocks).items()]
    missing = data["total"] - len(data["items"])
    if missing > 0:
        lines.append(f"({missing} more; raise --limit)")
    return "\n".join(lines)


def render(data: dict[str, Any]) -> str:
    title = " ".join(data["title"].split())
    return f"url: {data['url']}  title: {title}\n" + render_items(data)


NAVIGATION_START_WAIT = 0.3  # an action's navigation starts within this, or not at all
LOAD_WAIT = 10.0
POLL = 0.05
# per CDP connection: frame id -> what its newest navigation has reached
_navigations: WeakKeyDictionary[Any, dict[str, set[str]]] = WeakKeyDictionary()


def watch(page: Page) -> None:
    """Record the page's navigations from here on; call before the action."""
    cdp = page.cdp
    if (frames := _navigations.get(cdp)) is None:
        frames = _navigations[cdp] = {}

        def started(event: dict[str, Any], session_id: str | None) -> None:
            frames[event["frameId"]] = {"started"}

        def committed(event: dict[str, Any], session_id: str | None) -> None:
            frames.setdefault(event["frame"]["id"], set()).add("committed")

        def stopped(event: dict[str, Any], session_id: str | None) -> None:
            frames.setdefault(event["frameId"], set()).add("stopped")

        cdp.on("Page.frameStartedLoading", started)
        cdp.on("Page.frameNavigated", committed)
        cdp.on("Page.frameStoppedLoading", stopped)
    frames.pop(page.target_id, None)


async def wait_for_load(page: Page) -> None:
    """Wait up to 10 s for the navigation an action started; return early when none did."""
    frames = _navigations.get(page.cdp)
    if frames is None:
        await anyio.sleep(NAVIGATION_START_WAIT)
        with contextlib.suppress(SurfskyError):
            await page.wait_for_load_state("load", timeout=LOAD_WAIT)
        return

    async def reached(*phases: str) -> None:
        while frames.get(page.target_id, set()).isdisjoint(phases):
            await anyio.sleep(POLL)

    with anyio.move_on_after(NAVIGATION_START_WAIT) as start:
        await reached("started")
    if start.cancelled_caught:
        return
    with anyio.move_on_after(LOAD_WAIT):
        await reached("committed", "stopped")
        if "stopped" not in frames[page.target_id]:
            with contextlib.suppress(SurfskyError):
                await page.wait_for_load_state("load", timeout=LOAD_WAIT)
    frames.pop(page.target_id, None)


async def after_action(
    page: Page, *, limit: int = DEFAULT_LIMIT, interactive: bool = False
) -> dict[str, Any]:
    for _ in range(3):
        await wait_for_load(page)
        url = await page.url()
        data = await take(page, limit=limit, interactive=interactive)
        if await page.url() == url:
            break
    else:
        data["note"] = "the page was still navigating; the snapshot may be incomplete"
    return data
