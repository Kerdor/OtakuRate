from sqlalchemy import select

from otakurate.database import SessionLocal
from otakurate.domain.enums import MediaType
from otakurate.models import (
    RatingCriterion,
    RatingProfile,
    RatingProfileCriterion,
    LibraryEntry,
    Title,
    User,
    UserList,
    UserRating,
)
from otakurate.services.user_ratings import (
    delete_user_rating,
    get_user_rating_history,
    save_user_rating,
)
from otakurate.services.library import LibraryFilters, filter_library
from otakurate.services.profile import get_profile_summary


def _rating_fixture(session):
    user = User(username="history-user")
    title = Title(title="History title", media_type=MediaType.ANIME)
    session.add_all([user, title])
    session.flush()

    profile = RatingProfile(
        user_id=user.id,
        media_type=MediaType.ANIME,
        profile_key="test",
        name="Test profile",
        version=1,
        is_default=False,
    )
    story = RatingCriterion(key="story", name="Сюжет")
    characters = RatingCriterion(key="characters", name="Персонажи")
    session.add_all([profile, story, characters])
    session.flush()
    session.add_all([
        RatingProfileCriterion(
            profile_id=profile.id,
            criterion_id=story.id,
            weight=2,
            order_index=0,
            enabled=True,
        ),
        RatingProfileCriterion(
            profile_id=profile.id,
            criterion_id=characters.id,
            weight=1,
            order_index=1,
            enabled=True,
        ),
    ])
    session.flush()
    return user, title, profile


def test_rating_history_records_creation_and_ignores_noop_save():
    with SessionLocal() as session:
        user, title, profile = _rating_fixture(session)
        values = {"story": 8, "characters": 9}

        rating = save_user_rating(
            session,
            user_id=user.id,
            title_id=title.id,
            criteria_values=values,
            profile=profile,
            review=" Хорошо ",
        )
        session.flush()
        assert rating.review == "Хорошо"
        assert rating.rating_profile_id == profile.id

        first_history = get_user_rating_history(
            session,
            user_id=user.id,
            rating_id=rating.id,
        )
        assert len(first_history) == 1
        assert first_history[0].event_type == "created"
        assert first_history[0].profile_snapshot["name"] == "Test profile"
        assert first_history[0].profile_snapshot["criteria"][0]["weight"] == 2

        save_user_rating(
            session,
            user_id=user.id,
            title_id=title.id,
            criteria_values=values,
            profile=profile,
            review="Хорошо",
        )
        assert len(get_user_rating_history(
            session,
            user_id=user.id,
            rating_id=rating.id,
        )) == 1


def test_rating_history_tracks_updates_delete_and_restore():
    with SessionLocal() as session:
        user, title, profile = _rating_fixture(session)
        rating = save_user_rating(
            session,
            user_id=user.id,
            title_id=title.id,
            criteria_values={"story": 7, "characters": 8},
            profile=profile,
        )
        rating_id = rating.id

        save_user_rating(
            session,
            user_id=user.id,
            title_id=title.id,
            criteria_values={"story": 8, "characters": 8},
            profile=profile,
            review="Изменил мнение",
        )
        delete_user_rating(session, user_id=user.id, rating_id=rating_id)
        assert rating.deleted_at is not None

        history = get_user_rating_history(
            session,
            user_id=user.id,
            rating_id=rating_id,
        )
        assert [item.event_type for item in reversed(history)] == [
            "created",
            "updated",
            "deleted",
        ]
        assert history[0].review is not None

        restored = save_user_rating(
            session,
            user_id=user.id,
            title_id=title.id,
            criteria_values={"story": 9, "characters": 8},
            profile=profile,
            review="Вернул оценку",
        )
        assert restored.id == rating_id
        assert restored.deleted_at is None
        history = get_user_rating_history(
            session,
            user_id=user.id,
            rating_id=rating_id,
        )
        assert [item.event_type for item in reversed(history)] == [
            "created",
            "updated",
            "deleted",
            "restored",
        ]


def test_history_is_scoped_to_rating_owner():
    with SessionLocal() as session:
        user, title, profile = _rating_fixture(session)
        rating = save_user_rating(
            session,
            user_id=user.id,
            title_id=title.id,
            criteria_values={"story": 8, "characters": 8},
            profile=profile,
        )
        other_user = User(username="other-history-user")
        session.add(other_user)
        session.flush()

        try:
            get_user_rating_history(
                session,
                user_id=other_user.id,
                rating_id=rating.id,
            )
        except ValueError:
            pass
        else:
            raise AssertionError("A different user must not read this rating history")


def test_profile_version_change_creates_history_snapshot():
    with SessionLocal() as session:
        user, title, profile = _rating_fixture(session)
        rating = save_user_rating(
            session,
            user_id=user.id,
            title_id=title.id,
            criteria_values={"story": 8, "characters": 9},
            profile=profile,
        )

        next_profile = RatingProfile(
            user_id=user.id,
            media_type=MediaType.ANIME,
            profile_key="test",
            name="Updated profile",
            version=2,
            is_default=False,
        )
        session.add(next_profile)
        session.flush()
        criterion_rows = session.scalars(
            select(RatingCriterion).where(RatingCriterion.key.in_(["story", "characters"]))
        ).all()
        criterion_ids = {row.key: row.id for row in criterion_rows}
        session.add_all([
            RatingProfileCriterion(
                profile_id=next_profile.id,
                criterion_id=criterion_ids["story"],
                weight=3,
                order_index=0,
                enabled=True,
            ),
            RatingProfileCriterion(
                profile_id=next_profile.id,
                criterion_id=criterion_ids["characters"],
                weight=1,
                order_index=1,
                enabled=True,
            ),
        ])
        session.flush()

        save_user_rating(
            session,
            user_id=user.id,
            title_id=title.id,
            criteria_values={"story": 8, "characters": 9},
            profile=next_profile,
        )
        history = get_user_rating_history(
            session,
            user_id=user.id,
            rating_id=rating.id,
        )
        assert [item.event_type for item in reversed(history)] == ["created", "updated"]
        assert history[0].profile_snapshot["name"] == "Updated profile"
        assert history[0].profile_snapshot["version"] == 2


def test_soft_deleted_rating_is_excluded_from_statistics_and_library_filters():
    with SessionLocal() as session:
        user, title, profile = _rating_fixture(session)
        user_list = UserList(
            user_id=user.id,
            media_type=MediaType.ANIME,
            name="Watched",
            system_key="watched",
            is_system=True,
        )
        session.add(user_list)
        session.flush()
        session.add(LibraryEntry(
            user_id=user.id,
            title_id=title.id,
            list_id=user_list.id,
        ))
        rating = save_user_rating(
            session,
            user_id=user.id,
            title_id=title.id,
            criteria_values={"story": 9, "characters": 9},
            profile=profile,
        )
        session.flush()

        assert get_profile_summary(session, user.id)["rating_count"] == 1
        assert filter_library(
            session,
            user_id=user.id,
            filters=LibraryFilters(min_rating=8),
        )

        delete_user_rating(session, user_id=user.id, rating_id=rating.id)

        assert get_profile_summary(session, user.id)["rating_count"] == 0
        assert get_profile_summary(session, user.id)["average_rating"] is None
        assert filter_library(
            session,
            user_id=user.id,
            filters=LibraryFilters(min_rating=8),
        ) == []
