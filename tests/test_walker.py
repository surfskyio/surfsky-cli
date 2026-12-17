import json
import shutil
import subprocess

import pytest

from surfsky_cli import snapshot

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

# h1#title, a#link, input#pass[type=password], input#query, svg#icon[role=img],
# svg#chart[role=img] with a name: all visible, ids unique. Then custom elements with an
# open shadow root: fuse-button#go is one button of its size; #card holds no control, #shell
# a small link, #menu two buttons, #check a checkbox, #field a button beside its own input
HARNESS = r"""
const {script, args} = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const element = (tag, id, props = {}) => ({
  tagName: tag.toUpperCase(), nodeType: 1, id, parentElement: null, innerText: props.text || '',
  type: props.type, value: props.value, href: props.href,
  getAttribute: name => (name === 'role' && props.role) || null,
  getBoundingClientRect: () => ({width: props.size || 10, height: props.size || 10}),
  matches: selector => selector === 'button, a[href]'
    ? ['button', 'a'].includes(tag) : !/^h[1-6]$/.test(tag) && !tag.includes('-'),
  querySelector: () => props.child || null,
  shadowRoot: props.inner ? {querySelectorAll: () => props.inner} : null,
});
const elements = [
  element('h1', 'title', {text: 'Sign in'}),
  element('a', 'link', {text: 'Help', href: 'https://e.test/help'}),
  element('input', 'pass', {type: 'password', value: 'hunter2'}),
  element('input', 'query', {type: 'text', value: 'lisbon'}),
  element('svg', 'icon', {role: 'img'}),
  element('svg', 'chart', {role: 'img', text: 'Sales by month'}),
  element('fuse-button', 'go', {text: 'Search', inner: [element('button', '')]}),
  element('fuse-card', 'card', {text: 'A card', inner: []}),
  element('x-shell', 'shell', {size: 100, inner: [element('a', '', {href: '/'})]}),
  element('x-menu', 'menu', {inner: [element('button', ''), element('button', '')]}),
  element('x-check', 'check', {inner: [element('input', '', {type: 'checkbox'})]}),
  element('x-field', 'field', {inner: [element('button', '')], child: element('input', '')}),
];
globalThis.CSS = {escape: text => text};
globalThis.getComputedStyle = () => ({visibility: 'visible', display: 'block'});
globalThis.document = {
  documentElement: {},
  getElementById: () => null,
  querySelectorAll: selector => selector.startsWith('#')
    ? elements.filter(el => '#' + el.id === selector)
    : selector === '*' ? elements
    : selector.includes('h1') ? elements.filter(el => !el.tagName.includes('-')) : [],
};
console.log(JSON.stringify(eval(script)(...args)));
"""


def walk(*args):
    done = subprocess.run(
        ["node", "-e", HARNESS],
        input=json.dumps({"script": snapshot.SCRIPT, "args": args}),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout)


def test_a_ref_number_means_one_element_whatever_the_filter():
    every = {item["selector"]: item["ref"] for item in walk(500, False, None)["items"]}
    assert every == {
        "#title": 1,
        "#link": 2,
        "#pass": 3,
        "#query": 4,
        "#chart": 5,
        "#go": 6,
    }
    acted_on = {item["selector"]: item["ref"] for item in walk(500, True, None)["items"]}
    assert acted_on == {"#link": 2, "#pass": 3, "#query": 4, "#chart": 5, "#go": 6}
    found = {item["selector"]: item["ref"] for item in walk(500, False, "help")["items"]}
    assert found == {"#link": 2}


def test_one_element_is_read_without_the_rest_of_the_page():
    data = walk(1, False, {"selector": "#link"})
    assert [(item["role"], item["name"]) for item in data["items"]] == [("link", "Help")]


def test_a_password_value_is_not_reported():
    items = {item["selector"]: item for item in walk(500, False, None)["items"]}
    assert items["#query"]["value"] == "lisbon"
    assert items["#pass"]["type"] == "password" and "value" not in items["#pass"]


def test_an_image_without_a_name_is_not_listed():
    items = {item["selector"]: item for item in walk(500, False, None)["items"]}
    assert "#icon" not in items
    assert (items["#chart"]["role"], items["#chart"]["name"]) == ("img", "Sales by month")


def test_a_custom_element_that_wraps_one_button_is_listed_as_a_button():
    data = walk(500, True, None)
    items = {item["selector"]: item for item in data["items"]}
    assert (items["#go"]["role"], items["#go"]["name"]) == ("button", "Search")
    others = ["#card", "#shell", "#menu", "#check", "#field"]
    assert not items.keys() & set(others)
    assert [block["selector"] for block in data["unreachable"]] == others
    again = walk(1, False, {"selector": "#go"})["items"]
    assert [(item["role"], item["name"]) for item in again] == [("button", "Search")]
