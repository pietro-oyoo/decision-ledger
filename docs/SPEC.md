# Decision Ledger v0.1 - Specification

## Problem
Project decisions live in scattered Markdown notes. An assistant asked "what did we decide?" needs to read them without being able to change them, wander outside them, or take orders from their text.

## Goals
- MCP stdio server with the official SDK; tools: search, read, report conflicts.
- Access limited to `.md` files in one explicitly authorized folder.
- No writing, network, telemetry or commands; content treated as data.
- Configuration and handshake proven with real clients.

## Non-goals (v0.1)
- Editing records, semantic conflict detection, full YAML, HTTP transport, indexing/caching.

## Requirements and acceptance
| Requirement | Acceptance (tested) |
|---|---|
| Explicit root; refuse `/` and the home folder | `test_root_refusals`, `check --root /` exits 2 |
| Path rules: relative, no `..`/`.`/hidden/`//`, `.md` only, no links at any level | `test_read_path_safety` (13 refused paths) |
| Scan skips hidden, links, non-Markdown, files over 1 MB | `test_scan_skips_...` |
| Review fixes: non-UTF-8 name does not stop the server; every output field cleaned of bidi/control characters; hard links refused; folder replaced by a link refused; bounded skipped list and total bytes | `ReviewRegressionTest`, `ReviewRegressionMcpTest` |
| Plain-text search with status/topic filters and limits | `test_search` (regex text is matched literally) |
| Six conflict kinds | `test_conflicts`, demo |
| Never modifies the ledger | `test_ledger_files_are_never_modified`, MCP test snapshot |
| Runtime guard blocks writes, network, processes, outside reads/lists | `test_guard` (13 attempts, child process) |
| Tools read-only annotated; no resources/prompts | `test_mcp` raw handshake |
| Handshakes: raw JSON-RPC initialize, SDK legacy, SDK auto | `test_mcp` |
| Content returned with data notice and unclosable fence; control characters neutralised | `test_mcp`, `test_read_truncates_and_cleans` |
| Claude Code configuration works | manual check recorded in the verification report (`claude mcp list` → Connected) |

## Test strategy
Unit tests for parsing, path safety, search and conflicts; child-process tests for the guard; end-to-end stdio tests against the real server; demo byte-for-byte; manifest check. Everything runs offline (`unshare -n` in the verification), on Python 3.11 and 3.13, SDK 2.3.0 and 2.4.0.
