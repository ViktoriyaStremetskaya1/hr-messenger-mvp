from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.deps import client_ip, get_current_user, require_roles
from app.models import Campaign, Role, User, Vacancy
from app.services import analytics
from app.services.audit import log_action

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/summary")
async def summary(date_from: date | None = None, date_to: date | None = None, vacancy_id: int | None = None,
                  campaign_id: int | None = None, recruiter_id: int | None = None,
                  db: AsyncSession = Depends(get_session), _: User = Depends(get_current_user)):
    return await analytics.summary(db, date_from, date_to, vacancy_id, campaign_id, recruiter_id)


@router.get("/export.xlsx")
async def export(request: Request, date_from: date | None = None, date_to: date | None = None, vacancy_id: int | None = None,
                 campaign_id: int | None = None, recruiter_id: int | None = None,
                 db: AsyncSession = Depends(get_session), user: User = Depends(require_roles(Role.admin, Role.lead))):
    data = await analytics.summary(db, date_from, date_to, vacancy_id, campaign_id, recruiter_id)
    filters = []
    if vacancy_id and (v := await db.get(Vacancy, vacancy_id)):
        filters.append(f"вакансия: {v.title} · {v.city}")
    if campaign_id and (c := await db.get(Campaign, campaign_id)):
        filters.append(f"рассылка: {c.name}")
    if recruiter_id and (u := await db.get(User, recruiter_id)):
        filters.append(f"рекрутер: {u.full_name}")
    content = await analytics.export_xlsx(db, data, ", ".join(filters) or "нет")
    await log_action(db, user_id=user.id, action="analytics.export", diff={"period": data["period"], "filters": filters}, ip=client_ip(request))
    await db.commit()
    name = f"Аналитика {data['period']['from']} — {data['period']['to']}.xlsx"
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename=\"analytics.xlsx\"; filename*=UTF-8''{quote(name)}"})
