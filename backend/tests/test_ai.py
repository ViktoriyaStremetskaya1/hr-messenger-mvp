import time
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.models import Message
from app.services import ai
from app.wamock.main import store as mock_store
from tests.wa_helpers import post_webhook as _post
from tests.wa_helpers import quick_reply, text_msg

WA = "77015553001"


class FakeProvider:
    """Заглушка модели: отвечает по ключевым словам сообщения кандидата."""

    def __init__(self):
        self.calls: list[str] = []
        self.answers: dict[str, dict] = {}

    async def complete(self, system, user):
        self.calls.append(user)
        msg = user.split("<candidate_message>")[-1]
        for key, ans in self.answers.items():
            if key in msg:
                base = {"intent": "other", "option_id": None, "number": None, "answer_found": False, "faq_answer": None, "language": "ru"}
                return {**base, **ans}
        return None


@pytest.fixture
async def fake(admin):
    p = FakeProvider()
    ai.set_provider_override(p)
    await admin.patch("/api/settings", json={"feature_flags": {"ai": True},
                                             "working_hours": {"start": "00:00", "end": "23:59", "days": [1, 2, 3, 4, 5, 6, 7]}})
    yield p
    ai.set_provider_override(None)


async def post(client, payload):
    for m in payload["entry"][0]["changes"][0]["value"].get("messages", []):
        mock_store.chat(m["from"])["last_inbound"] = time.time()
    return await _post(client, payload)


def out_texts():
    return [m["text"] for m in mock_store.chats[WA]["messages"] if m["dir"] == "out"]


async def start_offer(admin):
    await admin.post("/api/templates/sync")
    vac = (await admin.post("/api/vacancies", json={
        "title": "Операционист", "city": "Алматы", "schedule": "5/2, 09:00–18:00", "salary_from": 250000, "salary_to": 320000,
        "office_address": "пр. Абая, 10", "faq": [{"q": "Есть обучение?", "a": "Да, оплачиваемое обучение 2 недели."}]})).json()
    cand = (await admin.post("/api/candidates", json={"full_name": "Ахметова Айгуль", "phone": "+" + WA, "vacancy_id": vac["id"]})).json()
    await admin.patch(f"/api/candidates/{cand['id']}", json={"language": "ru"})
    sc = (await admin.post("/api/scenarios/from-library", json={"key": "offer"})).json()
    await admin.post(f"/api/candidates/{cand['id']}/scenario", json={"scenario_id": sc["id"], "vacancy_id": vac["id"]})
    await post(admin, quick_reply(WA, "Да, интересно"))
    return vac, cand


async def state(client, cid):
    return (await client.get(f"/api/candidates/{cid}/conversation")).json()


async def test_free_text_mapped_to_button(admin, fake):
    vac, cand = await start_offer(admin)
    fake.answers["вполне устраивает"] = {"intent": "answer_option", "option_id": "yes"}
    await post(admin, text_msg(WA, "ну да, вполне устраивает, на метро 15 минут"))
    assert out_texts()[-1].startswith("График работы")  # засчитано «Да» — следующий вопрос
    st = await state(admin, cand["id"])
    assert st["scenario"]["answers"]["city_ok"] == "Да"
    # в модель ушли факты вакансии, вопрос и варианты
    call = fake.calls[-1]
    assert "Зарплата: от 250000 до 320000 тенге" in call and "yes: Да" in call and "Офис находится по адресу" in call


async def test_question_answered_from_card_then_options_again(admin, fake, db):
    vac, cand = await start_offer(admin)
    fake.answers["сколько платят"] = {"intent": "question", "answer_found": True,
                                      "faq_answer": "Зарплата от 250 000 до 320 000 тенге, график 5/2 с 9:00 до 18:00."}
    await post(admin, text_msg(WA, "А сколько платят?"))
    texts = out_texts()
    assert texts[-2] == "Зарплата от 250 000 до 320 000 тенге, график 5/2 с 9:00 до 18:00."
    assert texts[-1].startswith("Офис находится")  # вопрос повторён с кнопками
    st = await state(admin, cand["id"])
    assert st["scenario"]["current_node"] == "s_city" and st["conversation"]["mode"] == "bot"
    ai_msgs = [m for m in st["messages"] if m["payload"].get("ai")]
    assert len(ai_msgs) == 1
    # после вопроса можно спокойно ответить кнопкой — непонятым ответом это не считалось
    await post(admin, text_msg(WA, "Да"))
    assert out_texts()[-1].startswith("График работы")


async def test_invented_numbers_are_blocked(admin, fake, db):
    vac, cand = await start_offer(admin)
    fake.answers["премия"] = {"intent": "question", "answer_found": True, "faq_answer": "Да, премия 50 000 тенге каждый квартал."}
    await post(admin, text_msg(WA, "А премия есть?"))
    texts = out_texts()
    assert not any("премия 50 000" in t for t in texts)
    assert texts[-2] == "Хороший вопрос! Уточню у рекрутера и вернусь с ответом."
    st = await state(admin, cand["id"])
    hold = [m for m in st["messages"] if m["payload"].get("ai_handoff")][0]
    assert "числа не из карточки" in hold["payload"]["ai_handoff"]
    item = (await admin.get("/api/inbox")).json()["items"][0]
    assert item["needs_reply"] is True and item["mode"] == "bot"  # рекрутер увидит, бот продолжает сценарий


async def test_unknown_answer_goes_to_recruiter(admin, fake):
    vac, cand = await start_offer(admin)
    fake.answers["форма"] = {"intent": "question", "answer_found": False}
    await post(admin, text_msg(WA, "Нужна ли форма одежды?"))
    assert out_texts()[-2].startswith("Хороший вопрос! Уточню у рекрутера")
    assert (await admin.get("/api/inbox")).json()["items"][0]["needs_reply"] is True


async def test_question_outside_scenario(admin, fake):
    await admin.post("/api/templates/sync")
    vac = (await admin.post("/api/vacancies", json={"title": "Кассир", "city": "Астана", "faq": [{"q": "Есть обучение?", "a": "Да, 2 недели."}]})).json()
    cand = (await admin.post("/api/candidates", json={"full_name": "Сериков Арман", "phone": "+" + WA, "vacancy_id": vac["id"]})).json()
    fake.answers["обучение"] = {"intent": "question", "answer_found": True, "faq_answer": "Да, обучение длится 2 недели."}
    await post(admin, text_msg(WA, "Здравствуйте, а обучение есть?"))
    assert out_texts()[-1] == "Да, обучение длится 2 недели."
    item = (await admin.get("/api/inbox")).json()["items"][0]
    assert item["needs_reply"] is False
    assert (await admin.get("/api/audit", params={"action": "ai.answer"})).json()["total"] == 1
    # не вопрос — ИИ молчит, ждём рекрутера
    fake.answers["перезвоните"] = {"intent": "other"}
    await post(admin, text_msg(WA, "перезвоните мне пожалуйста"))
    assert out_texts()[-1] == "Да, обучение длится 2 недели."
    assert (await admin.get("/api/inbox")).json()["items"][0]["needs_reply"] is True
    assert cand


async def test_pii_not_sent_to_model(admin, fake):
    vac, cand = await start_offer(admin)
    fake.answers["звоните"] = {"intent": "other"}
    await post(admin, text_msg(WA, "Звоните на 8 777 123 45 67 или пишите aigul@mail.kz, ИИН 900101300123"))
    call = fake.calls[-1]
    assert "123 45" not in call and "aigul@mail.kz" not in call and "900101300123" not in call
    assert "Ахметова" not in call and "Айгуль" not in call


async def test_disabled_flag_or_model_error_falls_back(admin, fake):
    vac, cand = await start_offer(admin)
    # модель недоступна (None) — обычный повторный вопрос
    await post(admin, text_msg(WA, "что-то непонятное"))
    assert out_texts()[-1] == "Пожалуйста, выберите один из вариантов 👇"
    # некорректный option_id от модели не принимается
    fake.answers["странно"] = {"intent": "answer_option", "option_id": "maybe"}
    await post(admin, text_msg(WA, "странно"))
    assert out_texts()[-1] == "Пожалуйста, выберите один из вариантов 👇"
    # флаг выключен — модель не вызывается
    n = len(fake.calls)
    await admin.patch("/api/settings", json={"feature_flags": {"ai": False}})
    await post(admin, text_msg(WA, "ещё вопрос"))
    assert len(fake.calls) == n


async def test_number_in_words(admin, fake):
    await admin.post("/api/templates/sync")
    graph = {"start": "lang", "nodes": {
        "lang": {"type": "language", "next": "exp"},
        "exp": {"type": "question", "text": {"ru": "Сколько лет опыта работы с клиентами?"}, "var": "years", "expect": "number", "next": "c"},
        "c": {"type": "condition", "rules": [{"var": "years", "op": "gte", "value": 1, "next": "ok"}], "else": "no"},
        "ok": {"type": "end", "text": {"ru": "Отлично!"}}, "no": {"type": "end", "text": {"ru": "Спасибо!"}}}}
    sc = (await admin.post("/api/scenarios", json={"name": "Опыт", "graph": graph})).json()
    cand = (await admin.post("/api/candidates", json={"full_name": "Ким Дана", "phone": "+" + WA})).json()
    await admin.patch(f"/api/candidates/{cand['id']}", json={"language": "ru"})
    await post(admin, text_msg(WA, "Здравствуйте"))
    await admin.post(f"/api/candidates/{cand['id']}/scenario", json={"scenario_id": sc["id"]})
    fake.answers["пару лет"] = {"intent": "answer_number", "number": 2}
    await post(admin, text_msg(WA, "где-то пару лет"))
    assert out_texts()[-1] == "Отлично!"
    assert (await state(admin, cand["id"]))["scenario"]["answers"]["years"] == "2"


# ---------- запрос к Claude API (без сети) ----------

async def test_claude_provider_request_shape(monkeypatch):
    monkeypatch.setattr(ai.get_settings(), "anthropic_api_key", "sk-test")
    p = ai.ClaudeProvider()
    captured = {}

    async def fake_create(**kw):
        captured.update(kw)
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text='{"intent": "other", "option_id": null, '
                               '"number": null, "answer_found": false, "faq_answer": null, "language": "ru"}')])

    monkeypatch.setattr(p.client.beta.messages, "create", fake_create)
    out = await p.complete("sys", "user text")
    assert out["intent"] == "other"
    assert captured["model"] == "claude-opus-5-5"
    assert captured["fallbacks"] == "default" and captured["betas"] == ["server-side-fallback-2026-07-01"]
    assert captured["output_config"]["format"]["type"] == "json_schema" and captured["output_config"]["effort"] == "low"
    assert "thinking" not in captured  # на Opus 5.5 мышление не отключается — регулируем effort

    async def refusal(**kw):
        return SimpleNamespace(stop_reason="refusal", content=[])

    monkeypatch.setattr(p.client.beta.messages, "create", refusal)
    assert await p.complete("sys", "x") is None


def test_no_key_means_no_provider(monkeypatch):
    monkeypatch.setattr(ai.get_settings(), "anthropic_api_key", "")
    ai.set_provider_override(None)
    assert ai.provider() is None


async def test_ai_status_endpoint(recruiter, admin):
    s = (await recruiter.get("/api/ai/status")).json()
    assert s["model"] == "claude-opus-5-5" and s["enabled"] is False and "configured" in s
