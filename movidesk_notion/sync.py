"""Orchestration: bring the Notion tickets database in line with Movidesk."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from . import tickets as T
from .config import Settings
from .notion import NotionClient
from .state import NotifiedStore
from .telegram import Telegram
from .triage import Triager, alert_line, describe

log = logging.getLogger(__name__)


@dataclass
class Result:
    created: int = 0
    updated: int = 0
    archived: int = 0
    alerts: int = 0
    triaged: int = 0


def run(
    raw_tickets: list[dict],
    notion: NotionClient,
    telegram: Telegram,
    state: NotifiedStore,
    settings: Settings,
    triager: Triager | None = None,
) -> Result:
    index = notion.index_by_ticket(settings.notion_database_id)
    result = Result()
    seen: set[str] = set()

    for raw in raw_tickets:
        t = T.parse(raw)
        if not t.id:
            continue
        seen.add(t.id)

        # a ticket that left the open states → archive its Notion page
        if not t.is_open:
            if t.id in index:
                notion.archive(index[t.id], t.id)
                result.archived += 1
            continue

        # optional AI triage — at most once per ticket, and only when it can change
        # what we do (a new Notion page, or an unassigned ticket not alerted yet)
        triage = None
        needs_triage = (t.unassigned and not state.has(f"{t.id}_sem_responsavel")) or (
            t.fully_assigned and t.id not in index
        )
        if triager and needs_triage and not state.has(f"{t.id}_triado"):
            triage = triager.classify(t)
            state.add(f"{t.id}_triado")
            if triage:
                result.triaged += 1

        # nobody assigned + (keyword in the subject OR AI says critical) → alert once
        if t.unassigned:
            critical = triage is not None and triage.prioridade == "critica"
            tag = f"{t.id}_sem_responsavel"
            if (T.matches_keyword(t.subject, settings.keywords) or critical) and not state.has(tag):
                extra = alert_line(triage) if triage else ""
                telegram.send(T.alert_unassigned(t) + extra)
                state.add(tag)
                result.alerts += 1

        # assigned and has an asset → create / update the Notion page
        if t.fully_assigned:
            props = T.notion_properties(t)
            if t.id in index:
                notion.update(index[t.id], props, t.id)
                result.updated += 1
            else:
                body = f"{describe(triage)}\n\n{t.description}" if triage else t.description
                notion.create(settings.notion_database_id, props, body)
                result.created += 1

            tag = f"{t.id}_atribuicao_completa"
            if not state.has(tag):
                extra = alert_line(triage) if triage else ""
                telegram.send(T.alert_assigned(t) + extra)
                state.add(tag)
                result.alerts += 1

    # Notion pages whose ticket is gone from Movidesk → archive
    for ticket_id, page_id in index.items():
        if ticket_id not in seen:
            notion.archive(page_id, ticket_id)
            result.archived += 1

    log.info(
        "done: %d created, %d updated, %d archived, %d alerts, %d AI-triaged",
        result.created, result.updated, result.archived, result.alerts, result.triaged,
    )
    return result
