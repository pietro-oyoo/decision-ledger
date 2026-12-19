# Decision Ledger 0.1.0 - Limits / Limiti

## English

- **The runtime guard is not an OS sandbox.** It is a Python audit hook: it stops Python-level writes, network calls, process creation and reads outside the folder, but native code (C extensions, `ctypes`) can bypass it. For strong isolation run the server under an operating-system sandbox or a dedicated user with read access to the folder only.
- **Prompt injection is reduced, not removed.** Results are framed as data and the server instructions say so, but a model can still be influenced by text it reads. Keep untrusted documents out of the authorized folder, or review answers that rely on them.
- **The guard allows reads of the Python installation** (standard library, site-packages, the package itself), which the server needs to run. It does not allow reads of the current working directory unless it is part of the installation.
- **Conflict detection is structural.** It compares ids, statuses, topics and `supersedes` links; it does not understand the meaning of two decisions. Two contradictory decisions on topics spelled differently are not detected.
- **Plain front matter only** (`key: value` lines), not full YAML: lists, multi-line values and nested keys are not supported.
- **Size limits:** 5,000 Markdown files, 20,000 folder entries and 64 MB of Markdown per scan; 1 MB per file (bigger files are listed as skipped); 64 KB of content per `read_decision`; 100 search results; 200-character queries; at most 200 skipped entries listed one by one (the rest are counted). The folder is re-scanned on every call: fine for hundreds of records, slow for very large folders.
- **Files with several hard links are not read** (a hard link could point to a file outside the folder); file names that are not valid UTF-8 are skipped and reported without the name.
- **Folders are walked through descriptors opened without following links**, so a folder swapped for a link while the server reads is refused. This relies on `dir_fd` support (Linux, macOS); Windows was not tested.
- **Symbolic links are never followed**, even when they point inside the folder.
- The SDK depends on `opentelemetry-api`; without an SDK and exporter it sends nothing, the server sets `OTEL_SDK_DISABLED=true`, and the guard blocks network calls anyway.
- Tested on Linux with Python 3.11 and 3.13, `mcp` 2.3.0 and 2.4.0, and Claude Code 2.1.353. Claude Desktop and Windows were not tested.

## Italiano

- **Il blocco a runtime non è un sandbox del sistema operativo**: è un audit hook di Python. Ferma scritture, rete, processi e letture fuori dalla cartella a livello Python, ma il codice nativo (estensioni C, `ctypes`) può aggirarlo. Per un isolamento forte usare un sandbox del sistema operativo o un utente dedicato con sola lettura sulla cartella.
- **Il rischio di prompt injection è ridotto, non eliminato**: i risultati sono marcati come dati, ma un modello può comunque essere influenzato dal testo che legge. Non mettere nella cartella autorizzata documenti non affidabili.
- **Rilevamento dei conflitti solo strutturale** (ID, stato, tema, `supersedes`): non capisce il significato delle decisioni; temi scritti in modo diverso non vengono confrontati.
- **Front matter semplice** (`chiave: valore`), non YAML completo.
- **Limiti di dimensione:** per ogni lettura della cartella 5.000 file Markdown, 20.000 voci e 64 MB in tutto; 1 MB per file, 64 KB per lettura, 100 risultati, query di 200 caratteri; la cartella viene riletta a ogni chiamata.
- **File con più collegamenti fisici (hard link) non vengono letti**; nomi non validi in UTF-8 vengono saltati e segnalati senza il nome.
- **Le cartelle sono percorse tramite descrittori aperti senza seguire collegamenti**: una cartella sostituita da un collegamento durante la lettura viene rifiutata. Windows non è stato provato.
- **I collegamenti simbolici non vengono mai seguiti.**
- Provato su Linux con Python 3.11 e 3.13, `mcp` 2.3.0 e 2.4.0 e Claude Code 2.1.353. Claude Desktop e Windows non sono stati provati.
