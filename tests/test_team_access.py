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



class _FakeCursor:
    def __init__(self, *, target_role="user", target_active=True, platform_identity=None):
        self.target_role = target_role
        self.target_active = target_active
        self.platform_identity = platform_identity
        self.row = None
        self.statements = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, params=()):
        sql = " ".join(query.split())
        self.statements.append((sql, params))
        if sql.startswith("SELECT id, role, display_name, is_active FROM users"):
            self.row = (1, "admin", "Administrator", True)
        elif sql.startswith("SELECT u.id FROM user_identities"):
            self.row = None
        elif sql.startswith("SELECT role, is_active FROM users"):
            self.row = (self.target_role, self.target_active)
        elif sql.startswith("SELECT id FROM user_identities WHERE user_id"):
            self.row = self.platform_identity
        else:
            self.row = None

    def fetchone(self):
        return self.row


class _FakeDatabase:
    def __init__(self, cursor):
        from contextlib import nullcontext
        self._cursor = cursor
        self.transaction = nullcontext
        self.closed = False

    def cursor(self):
        return self._cursor

    def close(self):
        self.closed = True


def test_assign_identity_links_second_platform_without_changing_role():
    cursor = _FakeCursor(target_role="moderator")
    db = _FakeDatabase(cursor)

    user_id = team_access.assign_identity(
        actor_user_id=1,
        platform="vk",
        platform_user_id=987654,
        target_user_id=42,
        connection=db,
    )

    assert user_id == 42
    sql = [statement for statement, _ in cursor.statements]
    assert any(statement.startswith("INSERT INTO user_identities") for statement in sql)
    assert not any(statement.startswith("UPDATE users") for statement in sql)
    assert db.closed is False


def test_assign_identity_rejects_second_identity_for_same_platform():
    cursor = _FakeCursor(target_role="user", platform_identity=(77,))
    db = _FakeDatabase(cursor)

    with pytest.raises(team_access.AccessControlError, match="already has an identity"):
        team_access.assign_identity(
            actor_user_id=1,
            platform="vk",
            platform_user_id=987654,
            target_user_id=42,
            connection=db,
        )


def test_assign_identity_does_not_allow_identity_relink_to_another_user():
    class ExistingIdentityCursor(_FakeCursor):
        def execute(self, query, params=()):
            sql = " ".join(query.split())
            self.statements.append((sql, params))
            if sql.startswith("SELECT id, role, display_name, is_active FROM users"):
                self.row = (1, "admin", "Administrator", True)
            elif sql.startswith("SELECT u.id FROM user_identities"):
                self.row = (55,)
            else:
                self.row = None

    cursor = ExistingIdentityCursor()
    with pytest.raises(team_access.AccessControlError, match="already linked"):
        team_access.assign_identity(
            actor_user_id=1,
            platform="vk",
            platform_user_id=987654,
            target_user_id=42,
            connection=_FakeDatabase(cursor),
        )



class _LastPrivilegedCursor(_FakeCursor):
    def execute(self, query, params=()):
        sql = " ".join(query.split())
        self.statements.append((sql, params))
        if sql.startswith("SELECT id, role, display_name, is_active FROM users"):
            self.row = (1, "admin", "Administrator", True)
        elif sql.startswith("SELECT role, is_active FROM users"):
            self.row = ("moderator", True)
        elif sql.startswith("SELECT COUNT(*) FROM users"):
            self.row = (0,)
        else:
            self.row = None


@pytest.mark.parametrize(
    "operation",
    [
        lambda: team_access.set_user_role(
            actor_user_id=1, target_user_id=1, role="user",
            connection=_FakeDatabase(_LastPrivilegedCursor()),
        ),
        lambda: team_access.set_user_active(
            actor_user_id=1, target_user_id=1, active=False,
            connection=_FakeDatabase(_LastPrivilegedCursor()),
        ),
    ],
)
def test_cannot_remove_last_privileged_user(operation):
    with pytest.raises(team_access.LastPrivilegedUserError):
        operation()
