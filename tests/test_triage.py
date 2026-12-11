import json
from types import SimpleNamespace

import anthropic
import httpx2

from movidesk_notion.state import NotifiedStore
from movidesk_notion.sync import run
from movidesk_notion.tickets import parse
from movidesk_notion.triage import Triage, Triager

from test_sync import FakeNotion, FakeTelegram, settings, ticket


# --- Triager.classify, with a fake Anthropic client (no network) -------------

class FakeMessages:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


def fake_client(messages):
    return SimpleNamespace(beta=SimpleNamespace(messages=messages))


def reply(payload, stop_reason="end_turn"):
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return SimpleNamespace(stop_reason=stop_reason, content=[SimpleNamespace(type="text", text=text)])


GOOD = {"categoria": "rede", "prioridade": "critica", "resumo": "Setor de corte sem rede", "acao_sugerida": "Verificar o switch do corte"}


def test_classify_parses_structured_answer():
    msgs = FakeMessages(reply(GOOD))
    tr = Triager(client=fake_client(msgs)).classify(parse(ticket("1", subject="sem rede no corte")))
    assert tr == Triage(**GOOD)
    call = msgs.calls[0]
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert "sem rede no corte" in call["messages"][0]["content"]


def test_classify_returns_none_on_refusal():
    tr = Triager(client=fake_client(FakeMessages(reply("", stop_reason="refusal")))).classify(parse(ticket("1")))
    assert tr is None


def test_classify_returns_none_on_off_schema_answer():
    bad = {**GOOD, "prioridade": "urgentissima"}
    assert Triager(client=fake_client(FakeMessages(reply(bad)))).classify(parse(ticket("1"))) is None


def test_classify_returns_none_when_api_fails():
    err = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    assert Triager(client=fake_client(FakeMessages(error=err))).classify(parse(ticket("1"))) is None


# --- sync.run with a fake triager ---------------------------------------------

class FakeTriager:
    def __init__(self, triage):
        self.triage, self.calls = triage, []

    def classify(self, t):
        self.calls.append(t.id)
        return self.triage


def test_critical_unassigned_ticket_alerts_even_without_keyword(tmp_path):
    tg = FakeTelegram()
    raw = ticket("7", owner=False, assets=(), subject="produção parada")  # no keyword
    run([raw], FakeNotion(), tg, NotifiedStore(str(tmp_path / "s.json")), settings(tmp_path), FakeTriager(Triage(**GOOD)))
    assert len(tg.sent) == 1
    assert "🔥 IA: critica" in tg.sent[0]


def test_non_critical_unassigned_without_keyword_stays_quiet(tmp_path):
    tg = FakeTelegram()
    low = Triage(**{**GOOD, "prioridade": "baixa"})
    raw = ticket("7", owner=False, assets=(), subject="dúvida sobre planilha")
    run([raw], FakeNotion(), tg, NotifiedStore(str(tmp_path / "s.json")), settings(tmp_path), FakeTriager(low))
    assert tg.sent == []


def test_new_page_gets_ai_summary_and_ticket_is_triaged_once(tmp_path):
    captured = []

    class Notion(FakeNotion):
        def create(self, db, properties, description):
            super().create(db, properties, description)
            captured.append(description)

    triager = FakeTriager(Triage(**GOOD))
    store = NotifiedStore(str(tmp_path / "s.json"))
    run([ticket("1")], Notion(), FakeTelegram(), store, settings(tmp_path), triager)
    run([ticket("1")], Notion(existing={"1": "p1"}), FakeTelegram(), store, settings(tmp_path), triager)

    assert captured[0].startswith("🤖 Triagem IA")
    assert captured[0].endswith("abertura")  # original description kept
    assert triager.calls == ["1"]  # second run: page exists, no new API call


def test_sync_without_triager_is_unchanged(tmp_path):
    tg = FakeTelegram()
    raw = ticket("7", owner=False, assets=(), subject="produção parada")
    run([raw], FakeNotion(), tg, NotifiedStore(str(tmp_path / "s.json")), settings(tmp_path))
    assert tg.sent == []
