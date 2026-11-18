import pytest

import team_access


@pytest.mark.parametrize("platform,identity", [
    ("telegram", "8178655915"),
    ("vk", 123456),
])
def test_normalize_identity_accepts_numeric_platform_ids(platform, identity):
    assert team_access._normalize_identity(platform, identity) == (platform, str(identity))


@pytest.mark.parametrize("platform,identity", [
    ("discord", "123"),
    ("telegram", "not-a-number"),
    ("vk", ""),
])
def test_normalize_identity_rejects_invalid_values(platform, identity):
    with pytest.raises(ValueError):
        team_access._normalize_identity(platform, identity)


def test_admin_and_moderator_have_identical_privileged_status():
    assert team_access.is_privileged({"role": "admin", "is_active": True})
    assert team_access.is_privileged({"role": "moderator", "is_active": True})
    assert not team_access.is_privileged({"role": "user", "is_active": True})
    assert not team_access.is_privileged({"role": "admin", "is_active": False})
    assert not team_access.is_privileged(None)


def test_bootstrap_requires_configured_numeric_telegram_id(monkeypatch):
    monkeypatch.delenv("INITIAL_ADMIN_TELEGRAM_ID", raising=False)
    with pytest.raises(ValueError, match="numeric ID"):
        team_access.bootstrap_initial_admin(connection=object())


def test_roles_are_validated_before_database_access():
    with pytest.raises(ValueError, match="role must"):
        team_access.assign_identity(
            actor_user_id=1, platform="telegram", platform_user_id="123",
            role="owner", connection=object(),
        )
