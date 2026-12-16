import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from sqlalchemy import select

from ...database import SessionLocal
from ...models import LibraryEntry, RatingHistory, Title, UserRating
from ..api.dependencies import get_current_user
from ...rating import ANIME_CRITERIA, CRITERION_INFO, MANGA_CRITERIA
from ...services.profile import get_rating_settings

templates = Jinja2Templates(directory="src/otakurate/templates")
router = APIRouter()


@router.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={},
    )


@router.get("/titles/new", response_class=HTMLResponse)
async def new_title(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="new_title.html",
        context={},
    )


@router.get("/rate", response_class=HTMLResponse)
async def rate(request: Request):
    with SessionLocal.begin() as session:
        user = get_current_user(request, session)
        user_id = user.id
        rating_settings = get_rating_settings(session, user_id)
        title_id_value = request.query_params.get("title_id")
        existing_rating_data = {"id": None, "criteria_values": {}, "review": ""}
        if title_id_value and title_id_value.isdigit():
            existing_rating = session.scalar(
                select(UserRating).where(
                    UserRating.user_id == user_id,
                    UserRating.title_id == int(title_id_value),
                    UserRating.deleted_at.is_(None),
                )
            )
            if existing_rating is not None:
                existing_rating_data = {
                    "id": existing_rating.id,
                    "criteria_values": dict(existing_rating.criteria_values or {}),
                    "review": existing_rating.review or "",
                }
    media_type = request.query_params.get("type", "anime")
    if media_type not in {"anime", "manga"}:
        media_type = "anime"
    title = request.query_params.get("title", "Новый тайтл")
    criteria = ANIME_CRITERIA if media_type == "anime" else MANGA_CRITERIA
    rating_data = {
        "media_type": media_type,
        "title": title[:255],
        "rating_id": existing_rating_data["id"],
        "current_values": existing_rating_data["criteria_values"],
        "review": existing_rating_data["review"],
        "criteria": {
            criterion.value: {
                "name": CRITERION_INFO[criterion].name,
                "description": CRITERION_INFO[criterion].description,
                "scores": CRITERION_INFO[criterion].score_descriptions,
                "weight": rating_settings[media_type]["criteria"].get(criterion.value, {}).get("weight", 1.0),
            }
            for criterion in criteria
            if rating_settings[media_type]["criteria"].get(criterion.value, {}).get("enabled", True)
        },
    }
    return templates.TemplateResponse(
        request=request,
        name="rating.html",
        context={"rating_data": json.dumps(rating_data, ensure_ascii=False), "title_id": request.query_params.get("title_id"), "user_id": user_id},
    )

@router.get("/title/{title_id}", response_class=HTMLResponse)
async def title_card(request: Request, title_id: int):
    with SessionLocal.begin() as session:
        user_id = get_current_user(request, session).id
        title = session.get(Title, title_id)
        if title is None:
            raise HTTPException(status_code=404, detail="Title not found.")

        rating = None
        entry = None
        if user_id is not None:
            rating_record = session.scalar(select(UserRating).where(
                UserRating.user_id == user_id,
                UserRating.title_id == title.id,
            ))
            rating = rating_record if rating_record is not None and rating_record.deleted_at is None else None
            entry = session.scalar(select(LibraryEntry).where(LibraryEntry.user_id == user_id, LibraryEntry.title_id == title.id))
        else:
            rating_record = None
        history = []
        if rating_record is not None:
            history = list(session.scalars(
                select(RatingHistory)
                .where(RatingHistory.user_rating_id == rating_record.id)
                .order_by(RatingHistory.created_at.desc(), RatingHistory.id.desc())
            ))

        return templates.TemplateResponse(
            request=request,
            name="title.html",
            context={"title": title, "rating": rating, "rating_history": history, "entry": entry, "user_id": user_id, "criterion_names": {criterion.value: CRITERION_INFO[criterion].name for criterion in (ANIME_CRITERIA if title.media_type.value == "anime" else MANGA_CRITERIA)}},
        )
