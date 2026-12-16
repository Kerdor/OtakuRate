from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import RatingCriterion, RatingHistory, RatingProfile, RatingProfileCriterion, UserRating
from ..rating import calculate_rating, validate_criteria
from .rating_profiles import profile_weights


def _profile_snapshot(session: Session, profile: RatingProfile | None) -> dict:
    if profile is None:
        return {"legacy": True, "name": "Неизвестный профиль", "criteria": []}
    rows = session.execute(
        select(
            RatingCriterion.key,
            RatingCriterion.name,
            RatingProfileCriterion.weight,
            RatingProfileCriterion.order_index,
            RatingProfileCriterion.enabled,
        )
        .join(RatingProfileCriterion, RatingProfileCriterion.criterion_id == RatingCriterion.id)
        .where(RatingProfileCriterion.profile_id == profile.id)
        .order_by(RatingProfileCriterion.order_index)
    )
    return {
        "id": profile.id,
        "version": profile.version,
        "name": profile.name,
        "profile_key": profile.profile_key,
        "media_type": profile.media_type.value,
        "criteria": [
            {
                "key": key,
                "name": name,
                "weight": weight,
                "order_index": order_index,
                "enabled": enabled,
            }
            for key, name, weight, order_index, enabled in rows
        ],
    }


def _append_history(
    session: Session,
    rating: UserRating,
    *,
    event_type: str,
    profile: RatingProfile | None = None,
) -> RatingHistory:
    if profile is None and rating.rating_profile_id is not None:
        profile = session.get(RatingProfile, rating.rating_profile_id)
    history = RatingHistory(
        user_rating_id=rating.id,
        overall_rating=rating.overall_rating,
        criteria_values=dict(rating.criteria_values or {}),
        review=rating.review,
        rating_profile_id=rating.rating_profile_id,
        rating_profile_version=rating.rating_profile_version,
        profile_snapshot=_profile_snapshot(session, profile),
        event_type=event_type,
    )
    session.add(history)
    session.flush()
    return history


def save_user_rating(
    session: Session,
    *,
    user_id: int,
    title_id: int,
    criteria_values: dict[str, int],
    profile: RatingProfile,
    review: str | None = None,
) -> UserRating:
    weights = profile_weights(session, profile)
    validate_criteria(criteria_values)
    if set(criteria_values) != set(weights):
        raise ValueError("Rating criteria must match the profile.")

    normalized_review = review.strip() if review and review.strip() else None
    overall = calculate_rating(criteria_values, weights)
    rating = session.scalar(
        select(UserRating).where(
            UserRating.user_id == user_id,
            UserRating.title_id == title_id,
        )
    )

    if rating is None:
        rating = UserRating(
            user_id=user_id,
            title_id=title_id,
            overall_rating=overall,
            criteria_values=dict(criteria_values),
            rating_profile_version=profile.version,
            rating_profile_id=profile.id,
            review=normalized_review,
        )
        session.add(rating)
        session.flush()
        _append_history(session, rating, event_type="created", profile=profile)
        return rating

    was_deleted = rating.deleted_at is not None
    changed = (
        rating.overall_rating != overall
        or rating.criteria_values != criteria_values
        or rating.rating_profile_id != profile.id
        or rating.rating_profile_version != profile.version
        or rating.review != normalized_review
        or was_deleted
    )
    if not changed:
        return rating

    rating.overall_rating = overall
    rating.criteria_values = dict(criteria_values)
    rating.rating_profile_version = profile.version
    rating.rating_profile_id = profile.id
    rating.review = normalized_review
    if was_deleted:
        rating.deleted_at = None
    session.flush()
    _append_history(
        session,
        rating,
        event_type="restored" if was_deleted else "updated",
        profile=profile,
    )
    return rating


def delete_user_rating(session: Session, *, user_id: int, rating_id: int) -> UserRating:
    rating = session.scalar(
        select(UserRating).where(
            UserRating.id == rating_id,
            UserRating.user_id == user_id,
        )
    )
    if rating is None:
        raise ValueError("Rating was not found.")
    if rating.deleted_at is not None:
        return rating

    rating.deleted_at = datetime.now(timezone.utc)
    session.flush()
    _append_history(session, rating, event_type="deleted")
    return rating


def get_user_rating_history(
    session: Session,
    *,
    user_id: int,
    rating_id: int,
) -> list[RatingHistory]:
    rating = session.scalar(
        select(UserRating).where(
            UserRating.id == rating_id,
            UserRating.user_id == user_id,
        )
    )
    if rating is None:
        raise ValueError("Rating was not found.")
    return list(
        session.scalars(
            select(RatingHistory)
            .where(RatingHistory.user_rating_id == rating_id)
            .order_by(RatingHistory.created_at.desc(), RatingHistory.id.desc())
        )
    )
