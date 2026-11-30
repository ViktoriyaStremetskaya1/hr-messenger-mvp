import io
import time
from datetime import UTC, datetime, timedelta

from openpyxl import load_workbook
from sqlalchemy import update

from app.models import InterviewSlot, Message
from app.wamock.main import store as mock_store
from tests.wa_helpers import button_reply, list_reply, quick_reply, status, text_msg
from tests.wa_helpers import post_webhook as _post


async def post(client, payload):
    for m in payload["entry"][0]["changes"][0]["value"].get("messages", []):
        mock_store.chat(m["from"])["last_inbound"] = time.time()
    return await _post(client, payload)


async def tap(client, wa, title):
    m = [x for x in mock_store.chats[wa]["messages"] if x.get("rows") or x.get("buttons")][-1]
    if m.get("rows"):
        r = next(x for x in m["rows"] if x["title"] == title)
        return await post(client, list_reply(wa, r["id"], title))
    b = next(x for x in m["buttons"] if x["title"] == title)
    if b.get("quick"):
        return await post(client, quick_reply(wa, title))
    return await post(client, button_reply(wa, b["id"], title))


async def setup_flow(admin, users, db):
    await admin.patch("/api/settings", json={"working_hours": {"start": "00:00", "end": "23:59", "days": [1, 2, 3, 4, 5, 6, 7]}})
    await admin.post("/api/templates/sync")
    vac = (await admin.post("/api/vacancies", json={"title": "Операционист", "city": "Алматы", "office_address": "пр. Абая, 10"})).json()
    phones = ["77015551001", "77015551002", "77015551003"]
    cands = []
    for i, ph in enumerate(phones):
        c = (await admin.post("/api/candidates", json={"full_name": f"Тест Кандидат{i}", "phone": "+" + ph, "vacancy_id": vac["id"]})).json()
        await admin.patch(f"/api/candidates/{c['id']}", json={"language": "ru"})
        cands.append(c)
    from app.services.policy import tz
    day = (datetime.now(UTC).astimezone(tz()) + timedelta(days=2)).date().isoformat()
    await admin.post("/api/slots/bulk", json={"recruiter_id": users["recruiter"].id, "vacancy_id": vac["id"], "date": day,
                                             "start": "10:00", "end": "11:00", "duration_min": 30})
    sc = (await admin.post("/api/scenarios/from-library", json={"key": "offer"})).json()
    camp = (await admin.post("/api/campaigns", json={"name": "Ноябрь", "scenario_id": sc["id"], "vacancy_id": vac["id"],
                                                      "segment": {"vacancy_ids": [vac["id"]]}})).json()
    await admin.post(f"/api/campaigns/{camp['id']}/launch")
    # все доставлены, двое прочитали, один ответил и прошёл до записи, второй ответил «нет»
    for i, ph in enumerate(phones):
        wamid = mock_store.chats[ph]["messages"][0]["id"]
        await post(admin, status(wamid, "read" if i < 2 else "delivered", ph))
    await tap(admin, phones[0], "Да, интересно")
    for t in ("Да", "Да", "До 1 года", "В течение недели"):
        await tap(admin, phones[0], t)
    slot_title = [x for x in mock_store.chats[phones[0]]["messages"] if x.get("rows")][-1]["rows"][0]["title"]
    await tap(admin, phones[0], slot_title)
    await tap(admin, phones[1], "Нет, спасибо")
    return vac, cands, camp, phones


async def test_summary_funnels(admin, recruiter, users, db):
    vac, cands, camp, phones = await setup_flow(admin, users, db)
    # собеседование прошло — отмечаем явку
    await db.execute(update(InterviewSlot).values(starts_at=datetime.now(UTC) - timedelta(minutes=30)))
    await db.commit()
    iv = (await admin.get(f"/api/candidates/{cands[0]['id']}/interviews")).json()[0]
    assert (await recruiter.patch(f"/api/interviews/{iv['id']}", json={"status": "attended"})).status_code == 200

    s = (await recruiter.get("/api/analytics/summary")).json()
    f = s["funnel"]
    assert [f[k] for k in ("sent", "delivered", "read", "replied", "fit", "booked", "attended")] == [3, 3, 2, 2, 1, 1, 1]
    assert f["conv"]["replied"] == 66.7 and f["step"]["read"] == 66.7
    assert s["campaigns"][0]["name"] == "Ноябрь" and s["campaigns"][0]["booked"] == 1
    v = s["vacancies"][0]
    assert v["candidates"] == 3 and v["replied"] == 2 and v["fit"] == 1 and v["booked"] == 1 and v["attended"] == 1
    assert v["attendance_rate"] == 100.0
    rec = next(r for r in s["recruiters"] if r["id"] == users["recruiter"].id)
    assert rec["booked"] == 1 and rec["attended"] == 1 and rec["attendance_rate"] == 100.0
    today = s["daily"][-1]
    assert today["sent"] == 3 and today["replied"] == 2 and today["booked"] == 1 and today["attended"] == 1
    assert len(s["daily"]) == 30
    assert s["totals"]["candidates_new"] == 3


async def test_filters_and_period(admin, users, db):
    vac, cands, camp, phones = await setup_flow(admin, users, db)
    other = (await admin.post("/api/vacancies", json={"title": "Кассир", "city": "Астана"})).json()
    s = (await admin.get("/api/analytics/summary", params={"vacancy_id": other["id"]})).json()
    assert s["funnel"]["sent"] == 0 and s["vacancies"] == []
    s = (await admin.get("/api/analytics/summary", params={"campaign_id": camp["id"]})).json()
    assert s["funnel"]["sent"] == 3 and s["campaigns"] == []
    old = (datetime.now(UTC) - timedelta(days=60)).date().isoformat()
    s = (await admin.get("/api/analytics/summary", params={"date_from": old, "date_to": old})).json()
    assert s["funnel"]["sent"] == 0 and len(s["daily"]) == 1


async def test_recruiter_response_time(admin, recruiter, users, db):
    await post(admin, text_msg("77015552001", "Здравствуйте, есть вакансия?", name="Асель"))
    cand = (await admin.get("/api/inbox")).json()["items"][0]["candidate_id"]
    await recruiter.post(f"/api/candidates/{cand}/messages", json={"kind": "text", "text": "Здравствуйте! Да, есть."})
    # ответ «через 12 минут»
    await db.execute(update(Message).where(Message.direction == "in").values(created_at=datetime.now(UTC) - timedelta(minutes=12)))
    await db.commit()
    s = (await admin.get("/api/analytics/summary")).json()
    rec = next(r for r in s["recruiters"] if r["id"] == users["recruiter"].id)
    assert rec["messages"] == 1 and 11.5 <= rec["median_response_min"] <= 12.5 and rec["dialogs"] == 1


async def test_export_xlsx(admin, recruiter, users, db):
    await setup_flow(admin, users, db)
    assert (await recruiter.get("/api/analytics/export.xlsx")).status_code == 403
    r = await admin.get("/api/analytics/export.xlsx")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxmlformats")
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Сводка", "Рассылки", "Вакансии", "Рекрутеры", "По дням"]
    ws = wb["Сводка"]
    assert ws["A2"].value == "Отправлено" and ws["B2"].value == 3
    assert ws["A5"].value == "Ответили" and ws["B5"].value == 2 and ws["C5"].number_format == "0.0%"
    assert wb["Рассылки"]["A2"].value == "Ноябрь"
    # телефонов в выгрузке нет
    for sh in wb.worksheets:
        for row in sh.iter_rows(values_only=True):
            assert not any(isinstance(v, str) and "7015551" in v for v in row)
    assert (await admin.get("/api/audit", params={"action": "analytics.export"})).json()["total"] == 1
