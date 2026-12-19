# Decision Ledger

A small **read-only MCP server** (stdio, official Python SDK `mcp` 2.x) that lets Claude search and read the Markdown decision records in **one folder you authorize**, and report contradictions between them.

- Three tools, all marked read-only: `search_decisions`, `read_decision`, `report_conflicts`.
- Only `.md` files below the authorized folder. No absolute paths, no `..`, no hidden files or folders, no symbolic links, no files with several hard links. Folders are opened one by one without following links, so a folder swapped for a link mid-read is refused.
- No writing, no network, no telemetry, no commands. Besides the path checks, a runtime guard (Python audit hook) refuses file writes, network calls, new processes and reads outside the folder for the whole server process.
- File content is returned as **data, not instructions**: every tool result starts with a notice and puts the file text inside a code fence that the text cannot close; the server instructions tell the model not to follow requests written in the records.

## Quick start

```bash
pip install .                       # installs the `decision-ledger` command and the MCP SDK
decision-ledger demo --out ledger-demo
decision-ledger check --root ledger-demo/TEST_FITTIZIO_registro
```

The demo builds an artificial ledger (`TEST_FITTIZIO_...` only) with every kind of conflict and writes example tool outputs; the same files are in [`samples/`](samples/). `check` prints the conflict report without MCP (exit `0` no conflicts, `1` conflicts, `2` error).

Requires Python 3.11+ and `mcp>=2.3,<3` (tested with 2.3.0 and 2.4.0).

## Record format

One decision per Markdown file, with a front matter block:

```markdown
---
id: TF-004
title: TEST_FITTIZIO_title
topic: TEST_FITTIZIO_topic_B
status: accepted          # proposed | accepted | rejected | superseded
date: 2026-01-10
supersedes: TF-003        # optional, comma-separated ids
---

Free text.
```

`report_conflicts` lists: `duplicate_id`, `multiple_accepted` (one topic, several accepted decisions that do not supersede each other; topics compared case-insensitively), `dangling_supersedes`, `replaced_but_accepted`, `supersede_cycle` (two records that supersede each other) and `invalid_record` (no front matter, missing id/topic, unknown status).

## Install in Claude

The server is started by the client; it needs the **absolute path** of the folder to authorize.

### Claude Code (tested)

```bash
claude mcp add decision-ledger -- /absolute/path/to/venv/bin/decision-ledger serve --root /absolute/path/to/decisions
claude mcp list        # should show: decision-ledger ... Connected
```

This was verified with Claude Code 2.1.353, offline: `claude mcp list` reports the server as connected. With `--scope project` the entry goes into a shared `.mcp.json`, and Claude Code shows it as *pending approval* until you start `claude` in that folder and approve it.

### Claude Desktop (not tested here)

Add to `claude_desktop_config.json` (Settings → Developer → Edit Config) and restart Claude Desktop:

```json
{
  "mcpServers": {
    "decision-ledger": {
      "command": "/absolute/path/to/venv/bin/decision-ledger",
      "args": ["serve", "--root", "/absolute/path/to/decisions"]
    }
  }
}
```

On Windows use the path of `decision-ledger.exe` in the virtual environment's `Scripts` folder. The runtime guard and the tests were only run on Linux.

## Protocol checks

The tests start the real server process and talk to it over stdio three ways: a raw JSON-RPC `initialize` (protocol `2025-06-18`), the SDK client forced to the legacy handshake, and the SDK client in its default mode (2026 discovery). They check the tool list and annotations, empty resources and prompts, a refused path, an unknown tool, and that the ledger files are unchanged afterwards. All of this runs with no network.

## Limits

See [LIMITS.md](LIMITS.md). Most important: the guard is defence in depth inside Python, not an operating-system sandbox; marking content as data reduces prompt-injection risk but cannot remove it.

## Development

```bash
python -m unittest discover -s tests -t .
```

---

## Guida rapida (italiano)

Decision Ledger è un piccolo **server MCP in sola lettura** (stdio, SDK Python ufficiale) che permette a Claude di cercare e leggere le decisioni scritte in Markdown dentro **una sola cartella autorizzata** e di segnalare i conflitti (ID duplicati, più decisioni accettate sullo stesso tema, sostituzioni verso ID inesistenti o circolari, record non validi). Non scrive, non usa la rete, non invia telemetria, non esegue comandi e non legge fuori dalla cartella: oltre ai controlli sui percorsi, un blocco a runtime rifiuta queste operazioni per tutto il processo. I contenuti dei file vengono restituiti come dati, non come istruzioni.

```bash
pip install .
decision-ledger demo --out demo-registro
claude mcp add decision-ledger -- /percorso/assoluto/venv/bin/decision-ledger serve --root /percorso/assoluto/decisioni
claude mcp list
```

Limiti in [LIMITS.md](LIMITS.md).

## License

MIT, © 2026 Studio OYOO. See [LICENSE](LICENSE). Depends on the MCP Python SDK (`mcp`, MIT license) and its dependencies.
