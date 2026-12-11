# Movidesk → Notion sync

[![CI](https://github.com/AndreiVDS/API-chamados-Notion/actions/workflows/ci.yml/badge.svg)](https://github.com/AndreiVDS/API-chamados-Notion/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![tests](https://img.shields.io/badge/tests-24_passing-6e9f18)
![license](https://img.shields.io/badge/license-MIT-blue)

A Python job that keeps a **Notion database in step with the Movidesk help-desk** and raises
**Telegram alerts** for tickets that need attention. Built to remove manual copy-paste from a
real IT support workflow.

## What it does, each run

1. Pull every open ticket (`Novo`, `Em atendimento`) from **Movidesk**, paging through all results.
2. For a ticket that has an **assignee and a linked asset** → create or update its **Notion**
   page (title, number, requester, assignee, equipment, status, description).
3. For a ticket that is **unassigned, has no asset, and matches a keyword**
   (notebook, meeting room, microphone, …) → send a **Telegram** message, once.
4. **Archive** Notion pages whose ticket has been closed or has left Movidesk, so the board
   stays clean.

Sent alerts are remembered in a small JSON file so nobody gets pinged twice.

### Optional: AI triage with Claude

Set `AI_TRIAGE=true` (plus `ANTHROPIC_API_KEY`) and each **new** ticket is read by Claude, which
suggests a **category, priority, one-line summary and next step**:

- the suggestion is written at the top of the Notion page and added to the Telegram alert;
- an unassigned ticket the model rates **critical** (e.g. "production line without network") is
  alerted even if it matches none of the keywords — the keyword list alone misses those;
- every ticket is classified **at most once** (remembered in the state file), so a cron job
  doesn't pay for the same ticket every run.

Guardrails: the answer is constrained to a JSON schema and validated; the ticket text is treated as
data, not instructions; the model **never assigns, closes or edits** a ticket; and if the API is
down, refuses, or answers off-schema, the sync carries on exactly as without AI.

```mermaid
flowchart LR
  MD["Movidesk API"] -->|open tickets| S["sync.run()"]
  S -->|create / update / archive| N["Notion API"]
  S -->|alert once| TG["Telegram Bot API"]
  S -.->|optional triage| AI["Claude API"]
  ST[("notified.json")] <--> S
```

## Layout

```
movidesk_notion/
  config.py        settings from env + keyword list + validation
  http_client.py   requests.Session with retry + backoff (429/5xx)
  movidesk.py      fetch_open_tickets()
  notion.py        NotionClient: index_by_ticket / create / update / archive
  telegram.py      Telegram.send()
  state.py         NotifiedStore — the "already alerted" file
  tickets.py       pure helpers: parse, keyword match, build properties & messages
  sync.py          run(): tickets -> Notion + Telegram (I/O injected, so it's testable)
  equipamentos.py  run(): mark each asset Ocupado / Disponível from the open tickets
  triage.py        optional Claude triage: structured output, validated, fails safe
main.py            CLI: --mode {chamados,equipamentos}, --dry-run, --state-file, --verbose
tests/             24 tests, no network (the Anthropic client is faked too)
```

## Run

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # fill in the tokens

python main.py            # one sync
python main.py --dry-run  # log what would change, write nothing
```

Schedule it (cron / Task Scheduler) to keep the board live. Config — including the keyword
list (`KEYWORDS`) — is all environment variables; see `.env.example`.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

`sync.run()` takes its Notion / Telegram / state dependencies as arguments, so the tests drive
it with fakes and assert the create / update / archive / alert behaviour without touching the
network.
