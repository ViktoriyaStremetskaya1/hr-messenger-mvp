"""Аналитика: воронки по рассылкам и вакансиям, рекрутеры, динамика по дням, выгрузка в Excel.

Период задаётся днями по Алматы. Воронка рассылок считается по получателям (первое сообщение ушло в период),
воронка вакансий — по откликам (кандидат привязан к вакансии в период).
"""
import io
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Application, Campaign, CampaignRecipient, Candidate, Conversation, Interview, InterviewSlot, Message, User, Vacancy,
)
from app.services import policy

REPLIED_PLUS = ("replied", "booked", "attended", "no_show", "offer", "hired")
BOOKED_PLUS = ("booked", "attended", "no_show", "offer", "hired")
ATTENDED_PLUS = ("attended", "offer", "hired")


@dataclass
class Period:
    start: datetime
    end: datetime  # не включительно
    date_from: date
    date_to: date


def period(date_from: date | None, date_to: date | None) -> Period:
    tz = policy.tz()
    today = datetime.now(UTC).astimezone(tz).date()
    d1 = date_to or today
    d0 = date_from or (d1 - timedelta(days=29))
    if d0 > d1:
        d0, d1 = d1, d0
    return Period(datetime.combine(d0, time(0), tzinfo=tz), datetime.combine(d1 + timedelta(days=1), time(0), tzinfo=tz), d0, d1)


def pct(a: int, b: int) -> float | None:
    return round(a * 100 / b, 1) if b else None


# ---------------- Воронка рассылок ----------------

def _recipient_funnel_cols():
    delivered = func.count(Message.id).filter(Message.status.in_(("delivered", "read")))
    return [
        func.count(CampaignRecipient.id).label("sent"),
        delivered.label("delivered"),
        func.count(Message.id).filter(Message.status == "read").label("read"),
        func.count(CampaignRecipient.replied_at).label("replied"),
        func.count(CampaignRecipient.id).filter(CampaignRecipient.screening_result == "fit").label("fit"),
        func.count(CampaignRecipient.booked_at).label("booked"),
        func.count(CampaignRecipient.attended_at).label("attended"),
    ]


FUNNEL_KEYS = ["sent", "delivered", "read", "replied", "fit", "booked", "attended"]
FUNNEL_LABELS = {"sent": "Отправлено", "delivered": "Доставлено", "read": "Прочитано", "replied": "Ответили",
                 "fit": "Прошли скрининг", "booked": "Записаны", "attended": "Пришли"}


def _recipients_base(p: Period, vacancy_id: int | None, campaign_id: int | None):
    stmt = (select(*_recipient_funnel_cols()).select_from(CampaignRecipient)
            .join(Campaign, Campaign.id == CampaignRecipient.campaign_id)
            .outerjoin(Message, Message.id == CampaignRecipient.message_id)
            .where(CampaignRecipient.status == "sent", CampaignRecipient.processed_at >= p.start, CampaignRecipient.processed_at < p.end))
    if vacancy_id:
        stmt = stmt.where(Campaign.vacancy_id == vacancy_id)
    if campaign_id:
        stmt = stmt.where(Campaign.id == campaign_id)
    return stmt


def _row_to_funnel(row: Any) -> dict[str, Any]:
    d = {k: int(getattr(row, k) or 0) for k in FUNNEL_KEYS}
    d["conv"] = {k: pct(d[k], d["sent"]) for k in FUNNEL_KEYS[1:]}
    d["step"] = {FUNNEL_KEYS[i]: pct(d[FUNNEL_KEYS[i]], d[FUNNEL_KEYS[i - 1]]) for i in range(1, len(FUNNEL_KEYS))}
    return d


async def campaign_funnel(db: AsyncSession, p: Period, vacancy_id: int | None, campaign_id: int | None) -> dict[str, Any]:
    return _row_to_funnel((await db.execute(_recipients_base(p, vacancy_id, campaign_id))).one())


async def by_campaign(db: AsyncSession, p: Period, vacancy_id: int | None) -> list[dict[str, Any]]:
    stmt = _recipients_base(p, vacancy_id, None).add_columns(Campaign.id, Campaign.name, Campaign.vacancy_id, Campaign.status) \
        .group_by(Campaign.id).order_by(Campaign.id.desc())
    vac = {v.id: f"{v.title} · {v.city}" for v in (await db.execute(select(Vacancy))).scalars().all()}
    out = []
    for r in (await db.execute(stmt)).all():
        f = _row_to_funnel(r)
        out.append({"id": r.id, "name": r.name, "vacancy": vac.get(r.vacancy_id or 0), "status": r.status, **f})
    return out


# ---------------- Воронка вакансий (по откликам) ----------------

async def by_vacancy(db: AsyncSession, p: Period, vacancy_id: int | None, recruiter_id: int | None) -> list[dict[str, Any]]:
    attended_iv = select(Interview.application_id).where(Interview.status == "attended").scalar_subquery()
    booked_iv = select(Interview.application_id).where(Interview.status.in_(("booked", "attended", "no_show"))).scalar_subquery()
    stmt = (select(
        Vacancy.id, Vacancy.title, Vacancy.city,
        func.count(Application.id).label("candidates"),
        func.count(Application.id).filter(Application.status.in_(REPLIED_PLUS)).label("replied"),
        func.count(Application.id).filter(Application.screening_result == "fit").label("fit"),
        func.count(Application.id).filter((Application.status.in_(BOOKED_PLUS)) | Application.id.in_(booked_iv)).label("booked"),
        func.count(Application.id).filter((Application.status.in_(ATTENDED_PLUS)) | Application.id.in_(attended_iv)).label("attended"),
        func.count(Application.id).filter(Application.status == "no_show").label("no_show"),
        func.count(Application.id).filter(Application.status.in_(("offer", "hired"))).label("offer"),
        func.count(Application.id).filter(Application.status == "hired").label("hired"),
    ).select_from(Application).join(Vacancy, Vacancy.id == Application.vacancy_id)
        .where(Application.created_at >= p.start, Application.created_at < p.end)
        .group_by(Vacancy.id).order_by(func.count(Application.id).desc()))
    if vacancy_id:
        stmt = stmt.where(Vacancy.id == vacancy_id)
    if recruiter_id:
        stmt = stmt.where(Application.recruiter_id == recruiter_id)
    out = []
    for r in (await db.execute(stmt)).all():
        d = {k: int(getattr(r, k)) for k in ("candidates", "replied", "fit", "booked", "attended", "no_show", "offer", "hired")}
        out.append({"id": r.id, "vacancy": f"{r.title} · {r.city}", **d,
                    "conv": {k: pct(d[k], d["candidates"]) for k in ("replied", "fit", "booked", "attended", "offer", "hired")},
                    "attendance_rate": pct(d["attended"], d["attended"] + d["no_show"])})
    return out


# ---------------- Рекрутеры ----------------

async def by_recruiter(db: AsyncSession, p: Period, vacancy_id: int | None) -> list[dict[str, Any]]:
    users = (await db.execute(select(User).where(User.is_active.is_(True)).order_by(User.full_name))).scalars().all()
    # собеседования в слотах рекрутера за период
    iv = (select(InterviewSlot.recruiter_id.label("uid"),
                 func.count(Interview.id).filter(Interview.status.in_(("booked", "attended", "no_show"))).label("booked"),
                 func.count(Interview.id).filter(Interview.status == "attended").label("attended"),
                 func.count(Interview.id).filter(Interview.status == "no_show").label("no_show"))
          .join(InterviewSlot, InterviewSlot.id == Interview.slot_id)
          .where(InterviewSlot.starts_at >= p.start, InterviewSlot.starts_at < p.end))
    if vacancy_id:
        iv = iv.join(Application, Application.id == Interview.application_id).where(Application.vacancy_id == vacancy_id)
    iv_rows = {r.uid: r for r in (await db.execute(iv.group_by(InterviewSlot.recruiter_id))).all()}
    # сообщения, написанные рекрутером вручную
    msgs = dict((await db.execute(select(Message.sent_by_user_id, func.count()).where(
        Message.sent_by_user_id.isnot(None), Message.created_at >= p.start, Message.created_at < p.end)
        .group_by(Message.sent_by_user_id))).all())
    # время первого ответа: исходящее рекрутера сразу после входящего кандидата
    prev = select(Message.conversation_id, Message.direction, Message.created_at, Message.sent_by_user_id,
                  func.lag(Message.direction).over(partition_by=Message.conversation_id, order_by=(Message.created_at, Message.id)).label("pdir"),
                  func.lag(Message.created_at).over(partition_by=Message.conversation_id, order_by=(Message.created_at, Message.id)).label("pat")
                  ).where(Message.created_at >= p.start - timedelta(days=2), Message.created_at < p.end).subquery()
    resp = dict((await db.execute(select(prev.c.sent_by_user_id, func.percentile_cont(0.5).within_group(
        func.extract("epoch", prev.c.created_at - prev.c.pat))).where(
        prev.c.direction == "out", prev.c.sent_by_user_id.isnot(None), prev.c.pdir == "in", prev.c.created_at >= p.start)
        .group_by(prev.c.sent_by_user_id))).all())
    # результаты по откликам, за которые рекрутер отвечает
    apps_q = (select(Application.recruiter_id, func.count().filter(Application.status.in_(("offer", "hired"))).label("offer"),
                     func.count().filter(Application.status == "hired").label("hired"))
              .where(Application.updated_at >= p.start, Application.updated_at < p.end).group_by(Application.recruiter_id))
    if vacancy_id:
        apps_q = apps_q.where(Application.vacancy_id == vacancy_id)
    apps = {r.recruiter_id: r for r in (await db.execute(apps_q)).all()}
    assigned = dict((await db.execute(select(Conversation.assignee_id, func.count()).where(
        Conversation.last_message_at >= p.start, Conversation.last_message_at < p.end).group_by(Conversation.assignee_id))).all())
    waiting = dict((await db.execute(select(Conversation.assignee_id, func.count()).where(
        Conversation.needs_reply.is_(True)).group_by(Conversation.assignee_id))).all())
    out = []
    for u in users:
        r = iv_rows.get(u.id)
        booked, attended, no_show = (int(r.booked), int(r.attended), int(r.no_show)) if r else (0, 0, 0)
        a = apps.get(u.id)
        row = {"id": u.id, "name": u.full_name, "role": u.role, "dialogs": int(assigned.get(u.id, 0)), "waiting_now": int(waiting.get(u.id, 0)),
               "messages": int(msgs.get(u.id, 0)), "median_response_min": round(resp[u.id] / 60, 1) if resp.get(u.id) is not None else None,
               "booked": booked, "attended": attended, "no_show": no_show, "attendance_rate": pct(attended, attended + no_show),
               "offer": int(a.offer) if a else 0, "hired": int(a.hired) if a else 0}
        if any(row[k] for k in ("dialogs", "messages", "booked", "offer", "waiting_now")):
            out.append(row)
    return out


# ---------------- По дням ----------------

async def daily(db: AsyncSession, p: Period, vacancy_id: int | None, campaign_id: int | None) -> list[dict[str, Any]]:
    tzname = policy.tz().key

    def day(col):
        return func.date(func.timezone(tzname, col))

    async def count_by_day(col, *where):
        stmt = select(day(col).label("d"), func.count()).select_from(CampaignRecipient).join(Campaign, Campaign.id == CampaignRecipient.campaign_id)
        stmt = stmt.where(col >= p.start, col < p.end, *where)
        if vacancy_id:
            stmt = stmt.where(Campaign.vacancy_id == vacancy_id)
        if campaign_id:
            stmt = stmt.where(Campaign.id == campaign_id)
        return dict((await db.execute(stmt.group_by(literal_column("d")))).all())

    sent = await count_by_day(CampaignRecipient.processed_at, CampaignRecipient.status == "sent")
    replied = await count_by_day(CampaignRecipient.replied_at)
    booked = await count_by_day(CampaignRecipient.booked_at)
    attended = await count_by_day(CampaignRecipient.attended_at)
    inbound = dict((await db.execute(select(day(Message.created_at).label("d"), func.count()).where(
        Message.direction == "in", Message.created_at >= p.start, Message.created_at < p.end).group_by(literal_column("d")))).all())
    out = []
    d = p.date_from
    while d <= p.date_to:
        out.append({"date": d.isoformat(), "sent": sent.get(d, 0), "replied": replied.get(d, 0), "booked": booked.get(d, 0),
                    "attended": attended.get(d, 0), "inbound": inbound.get(d, 0)})
        d += timedelta(days=1)
    return out


async def summary(db: AsyncSession, date_from: date | None, date_to: date | None, vacancy_id: int | None = None,
                  campaign_id: int | None = None, recruiter_id: int | None = None) -> dict[str, Any]:
    p = period(date_from, date_to)
    candidates_new = (await db.execute(select(func.count()).select_from(Candidate).where(
        Candidate.created_at >= p.start, Candidate.created_at < p.end))).scalar_one()
    unsub = (await db.execute(select(func.count()).select_from(Candidate).where(
        Candidate.unsubscribed_at >= p.start, Candidate.unsubscribed_at < p.end))).scalar_one()
    return {
        "period": {"from": p.date_from.isoformat(), "to": p.date_to.isoformat()},
        "funnel": await campaign_funnel(db, p, vacancy_id, campaign_id),
        "campaigns": [] if campaign_id else await by_campaign(db, p, vacancy_id),
        "vacancies": await by_vacancy(db, p, vacancy_id, recruiter_id),
        "recruiters": await by_recruiter(db, p, vacancy_id),
        "daily": await daily(db, p, vacancy_id, campaign_id),
        "totals": {"candidates_new": candidates_new, "unsubscribed": unsub},
        "labels": FUNNEL_LABELS,
    }


# ---------------- Excel ----------------

HEADER_FILL = PatternFill("solid", fgColor="E6F4F1")


def _sheet(wb: Workbook, title: str, headers: list[str], rows: list[list[Any]], widths: list[int] | None = None) -> None:
    ws = wb.create_sheet(title)
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = HEADER_FILL
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for r in rows:
        ws.append(r)
    for i, h in enumerate(headers, 1):
        ws.column_dimensions[get_column_letter(i)].width = (widths[i - 1] if widths and i <= len(widths) else max(12, len(h) + 2))
    ws.freeze_panes = "A2"


def _p(v: float | None) -> float | None:
    return None if v is None else v / 100


async def export_xlsx(db: AsyncSession, data: dict[str, Any], filters_text: str) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    f = data["funnel"]
    _sheet(wb, "Сводка", ["Показатель", "Кол-во", "% от отправленных", "% от предыдущего шага"],
           [[FUNNEL_LABELS[k], f[k], _p(f["conv"].get(k)), _p(f["step"].get(k))] for k in FUNNEL_KEYS]
           + [[], ["Новых кандидатов в базе", data["totals"]["candidates_new"]], ["Отписались", data["totals"]["unsubscribed"]],
              [], ["Период", f"{data['period']['from']} — {data['period']['to']}"], ["Фильтры", filters_text]],
           [28, 12, 20, 22])
    _sheet(wb, "Рассылки", ["Рассылка", "Вакансия", "Статус", *[FUNNEL_LABELS[k] for k in FUNNEL_KEYS], "Конверсия в запись", "Конверсия в приход"],
           [[c["name"], c["vacancy"], c["status"], *[c[k] for k in FUNNEL_KEYS], _p(c["conv"]["booked"]), _p(c["conv"]["attended"])]
            for c in data["campaigns"]], [34, 26, 12])
    _sheet(wb, "Вакансии", ["Вакансия", "Откликов", "Ответили", "Прошли скрининг", "Записаны", "Пришли", "Не пришли", "Оффер", "Вышли",
                            "Конверсия в запись", "Конверсия в выход", "Доходимость"],
           [[v["vacancy"], v["candidates"], v["replied"], v["fit"], v["booked"], v["attended"], v["no_show"], v["offer"], v["hired"],
             _p(v["conv"]["booked"]), _p(v["conv"]["hired"]), _p(v["attendance_rate"])] for v in data["vacancies"]], [32])
    _sheet(wb, "Рекрутеры", ["Рекрутер", "Диалогов", "Ждут ответа сейчас", "Сообщений", "Медиана ответа, мин", "Записано на интервью",
                             "Пришли", "Не пришли", "Доходимость", "Оффер", "Вышли"],
           [[r["name"], r["dialogs"], r["waiting_now"], r["messages"], r["median_response_min"], r["booked"], r["attended"], r["no_show"],
             _p(r["attendance_rate"]), r["offer"], r["hired"]] for r in data["recruiters"]], [28])
    _sheet(wb, "По дням", ["Дата", "Отправлено", "Ответили", "Записаны", "Пришли", "Входящих сообщений"],
           [[datetime.fromisoformat(d["date"]).date(), d["sent"], d["replied"], d["booked"], d["attended"], d["inbound"]] for d in data["daily"]])
    for ws in wb.worksheets:
        for row in ws.iter_rows(min_row=2):
            for c in row:
                hdr = ws.cell(1, c.column).value or ""
                if isinstance(c.value, float) and ("%" in hdr or "Конверсия" in hdr or "Доходимость" in hdr):
                    c.number_format = "0.0%"
                if isinstance(c.value, date):
                    c.number_format = "DD.MM.YYYY"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


