"""Missions budget cap and badge achievement tests."""

from app.extensions import db
from app.models.engagement import Mission, UserAchievement
from app.models.user import UserProfile
from app.services.mission_service import (
    check_and_award_achievements,
    claim_mission_reward,
    sync_user_missions,
)


def test_daily_mission_claim_and_achievement_unlock(app, make_user):
    user, _ = make_user()
    login_m = db.session.query(Mission).filter_by(code="DAILY_LOGIN").one()
    sync_user_missions(user.id)

    ok, _ = claim_mission_reward(user.id, login_m.id)
    assert ok is True
    # Double claim blocked
    ok2, _ = claim_mission_reward(user.id, login_m.id)
    assert ok2 is False

    prof = db.session.query(UserProfile).filter_by(user_id=user.id).one()
    prof.lifetime_taps = 1_500
    unlocked = check_and_award_achievements(user.id)
    db.session.commit()
    codes = {a.code for a in unlocked}
    assert "FIRST_TAP" in codes
    assert "TAPS_1K" in codes
    assert db.session.query(UserAchievement).filter_by(user_id=user.id).count() >= 2
