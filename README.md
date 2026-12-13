# surfsky-cli

CLI for [Surfsky](https://surfsky.io), an antidetect cloud browser: scrape a
page in one command, or open a browser session and control it from the shell.

## Install

```sh
uv tool install surfsky-cli    # or pipx / pip; Python 3.12+
```

## Credentials

Get the token and base URL from the [dashboard](https://app.surfsky.io).

```sh
export SURFSKY_API_TOKEN='your-token'
export SURFSKY_API_BASE_URL='your-base-url'
surfsky status    # account limits and proxy traffic
```

`--api-token` and `--base-url` override the environment. The token is never
written to disk; session records go to `~/.surfsky` (`SURFSKY_HOME` moves it).

## Scrape

```sh
surfsky scrape https://example.com --only-main-content
surfsky scrape https://example.com -f markdown,links --json
surfsky scrape https://example.com -f screenshot -o shot.png
surfsky scrape https://example.com --proxy residential --country us
```

Formats: `markdown`, `html`, `raw_html`, `links`, `screenshot`. Without
`--session` the Scraping API handles the request and there is nothing to stop.
`--profile`, `--keep` or a fingerprint flag start a browser for the scrape
instead; `--keep` leaves it running. See `surfsky scrape --help`.

## Sessions

```sh
surfsky session start                 # prints session: <id>
export SURFSKY_SESSION='<id>'         # or --session <id>; a unique prefix works
surfsky goto https://example.com -s   # -s prints a snapshot with @N refs
surfsky click @2 -s
surfsky get text
surfsky session stop
```

A session bills per minute until `session stop` or `--idle-timeout` seconds
without a command (default 300). `session start` takes
`--proxy datacenter|residential|mobile|URL`, `--country`, `--region`, `--city`
and `--os win|mac|android`. Use `surfsky profile create` and
`session start --profile ID` to keep logins between sessions.
`session start --url URL` opens the page through the Scraping API, which picks
a proxy the site accepts and passes challenge pages, and keeps that browser as
the session.

`surfsky --help` lists the other commands.

## Output and exit codes

`--json` (or `SURFSKY_JSON=1`) prints `{"ok": true, ...}` or
`{"ok": false, "error": {...}}` on stdout.

| Exit | Meaning                                      |
| ---- | -------------------------------------------- |
| 1    | error                                        |
| 2    | usage                                        |
| 3    | missing or expired session                   |
| 4    | authentication                               |
| 5    | timeout                                      |
| 6    | target not found or stale `@N`               |
| 7    | quota, plan limit, rate limit, empty balance |
| 8    | connection dropped during an action          |

## Agent skill

`surfsky skill --install` writes the skill to `.claude/skills/surfsky-cli` and
`.agents/skills/surfsky-cli`. Rerun it after upgrading.

## Development

```sh
uv sync --all-groups
uv run pytest -q
```

## License

MIT
