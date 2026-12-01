"""Database-backed access control for the internal Telegram/VK bot.

No connection is opened on import. All mutating operations are transactional.
"""
from __future__ import annotations

import os
from typing import Any

from database import connect

PLATFORMS = frozenset({"telegram", "vk"})
ROLES = frozenset({"admin", "moderator", "user"})
PRIVILEGED_ROLES = ("admin", "moderator")
_BOOTSTRAP_LOCK_ID = 731904221


def _invalidate_authorization_cache() -> None:
    # Local import avoids a module cycle; cross-process caches expire within
    # the short configured TTL.
    try:
        from team_ingress import invalidate_authorization_cache
        invalidate_authorization_cache()
    except ImportError:
        pass


class AccessControlError(RuntimeError):
    """Base exception for access-control failures."""


class NotAuthorized(AccessControlError):
    """The actor is not allowed to perform this operation."""


class BootstrapError(AccessControlError):
    """The initial administrator cannot safely be bootstrapped."""


class LastPrivilegedUserError(AccessControlError):
    """The operation would remove the last full-access account."""


def _normalize_identity(platform: str, platform_user_id: str | int) -> tuple[str, str]:
    platform = str(platform or "").strip().lower()
    identity = str(platform_user_id or "").strip()
    if platform not in PLATFORMS:
        raise ValueError("platform must be telegram or vk")
    if not identity.isdigit():
        raise ValueError("platform_user_id must be a numeric ID")
    return platform, identity


def resolve_user(platform: str, platform_user_id: str | int, *, connection=None):
    """Return an active internal user row, or None for unknown/inactive identities."""
    platform, identity = _normalize_identity(platform, platform_user_id)
    own_connection = connection is None
    db = connection or connect()
    try:
        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT u.id, u.role, u.display_name, u.is_active
                FROM user_identities AS i
                JOIN users AS u ON u.id = i.user_id
                WHERE i.platform = %s AND i.platform_user_id = %s
                """,
                (platform, identity),
            )
            row = cursor.fetchone()
        if row is None or not row[3]:
            return None
        return {"id": row[0], "role": row[1], "display_name": row[2], "is_active": row[3]}
    finally:
        if own_connection:
            db.close()


def is_privileged(user: dict[str, Any] | None) -> bool:
    return bool(user and user.get("is_active") and user.get("role") in PRIVILEGED_ROLES)


def require_privileged(actor_user_id: int, *, cursor) -> dict[str, Any]:
    cursor.execute(
        "SELECT id, role, display_name, is_active FROM users WHERE id = %s FOR UPDATE",
        (actor_user_id,),
    )
    row = cursor.fetchone()
    if row is None or not row[3] or row[1] not in PRIVILEGED_ROLES:
        raise NotAuthorized("Admin or moderator role is required")
    return {"id": row[0], "role": row[1], "display_name": row[2], "is_active": row[3]}


def bootstrap_initial_admin(*, connection=None, telegram_user_id: str | int | None = None) -> int:
    """Create the first admin only on an empty installation; safe to repeat for that identity.

    This is an explicit CLI/setup operation, never called from application startup.
    """
    configured_id = telegram_user_id or os.getenv("INITIAL_ADMIN_TELEGRAM_ID", "")
    platform, identity = _normalize_identity("telegram", configured_id)
    own_connection = connection is None
    db = connection or connect()
    try:
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", (_BOOTSTRAP_LOCK_ID,))
                cursor.execute(
                    """
                    SELECT u.id, u.role, u.is_active
                    FROM user_identities i JOIN users u ON u.id = i.user_id
                    WHERE i.platform = %s AND i.platform_user_id = %s
                    """,
                    (platform, identity),
                )
                existing = cursor.fetchone()
                cursor.execute("SELECT COUNT(*) FROM users")
                user_count = cursor.fetchone()[0]

                if existing:
                    if user_count == 1 and existing[1] == "admin" and existing[2]:
                        return existing[0]
                    raise BootstrapError("Configured identity already exists; refusing privilege changes")
                if user_count:
                    raise BootstrapError("Users already exist; initial admin bootstrap is disabled")

                cursor.execute(
                    "INSERT INTO users (role, display_name) VALUES ('admin', 'Initial administrator') RETURNING id"
                )
                user_id = cursor.fetchone()[0]
                cursor.execute(
                    """
                    INSERT INTO user_identities (user_id, platform, platform_user_id)
                    VALUES (%s, %s, %s)
                    """,
                    (user_id, platform, identity),
                )
                cursor.execute(
                    """
                    INSERT INTO audit_log (actor_user_id, action, target_user_id, details)
                    VALUES (%s, 'bootstrap_initial_admin', %s, jsonb_build_object('platform', %s::text))
                    """,
                    (user_id, user_id, platform),
                )
                return user_id
    finally:
        if own_connection:
            db.close()


def assign_identity(
    *, actor_user_id: int, platform: str, platform_user_id: str | int,
    role: str | None = None, display_name: str | None = None,
    target_user_id: int | None = None, connection=None,
) -> int:
    """Create a user or attach a platform identity to an existing user.

    Omitting role preserves an existing user's role. target_user_id is used
    when linking a second platform identity to an already registered person.
    """
    platform, identity = _normalize_identity(platform, platform_user_id)
    if role is not None:
        role = str(role).strip().lower()
        if role not in ROLES:
            raise ValueError("role must be admin, moderator or user")
    own_connection = connection is None
    db = connection or connect()
    try:
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", (_BOOTSTRAP_LOCK_ID,))
                require_privileged(actor_user_id, cursor=cursor)
                cursor.execute(
                    """
                    SELECT u.id FROM user_identities i
                    JOIN users u ON u.id = i.user_id
                    WHERE i.platform = %s AND i.platform_user_id = %s
                    FOR UPDATE OF u
                    """,
                    (platform, identity),
                )
                existing = cursor.fetchone()

                if existing:
                    user_id = existing[0]
                    if target_user_id is not None and target_user_id != user_id:
                        raise AccessControlError("Platform identity is already linked to another user")
                    cursor.execute(
                        "SELECT role, is_active FROM users WHERE id = %s FOR UPDATE",
                        (user_id,),
                    )
                    old_user = cursor.fetchone()
                    if role is not None:
                        if old_user[1] and old_user[0] in PRIVILEGED_ROLES and role not in PRIVILEGED_ROLES:
                            _ensure_another_privileged(cursor, user_id)
                        cursor.execute(
                            "UPDATE users SET role = %s, display_name = COALESCE(%s, display_name), updated_at = NOW() WHERE id = %s",
                            (role, display_name, user_id),
                        )
                        action = "update_user_role"
                    elif display_name is not None:
                        cursor.execute(
                            "UPDATE users SET display_name = %s, updated_at = NOW() WHERE id = %s",
                            (display_name, user_id),
                        )
                        action = "update_user_profile"
                    else:
                        action = "confirm_user_identity"
                elif target_user_id is not None:
                    cursor.execute(
                        "SELECT role, is_active FROM users WHERE id = %s FOR UPDATE",
                        (target_user_id,),
                    )
                    target = cursor.fetchone()
                    if target is None:
                        raise AccessControlError("Target user not found")
                    cursor.execute(
                        "SELECT id FROM user_identities WHERE user_id = %s AND platform = %s",
                        (target_user_id, platform),
                    )
                    if cursor.fetchone():
                        raise AccessControlError("Target user already has an identity for this platform")
                    if role is not None and target[1] and target[0] in PRIVILEGED_ROLES and role not in PRIVILEGED_ROLES:
                        _ensure_another_privileged(cursor, target_user_id)
                    if role is not None or display_name is not None:
                        cursor.execute(
                            "UPDATE users SET role = COALESCE(%s, role), display_name = COALESCE(%s, display_name), updated_at = NOW() WHERE id = %s",
                            (role, display_name, target_user_id),
                        )
                    user_id = target_user_id
                    cursor.execute(
                        """
                        INSERT INTO user_identities (user_id, platform, platform_user_id)
                        VALUES (%s, %s, %s)
                        """,
                        (user_id, platform, identity),
                    )
                    action = "link_user_identity"
                else:
                    new_role = role or "user"
                    cursor.execute(
                        "INSERT INTO users (role, display_name) VALUES (%s, %s) RETURNING id",
                        (new_role, display_name),
                    )
                    user_id = cursor.fetchone()[0]
                    cursor.execute(
                        """
                        INSERT INTO user_identities (user_id, platform, platform_user_id)
                        VALUES (%s, %s, %s)
                        """,
                        (user_id, platform, identity),
                    )
                    action = "create_user_identity"

                cursor.execute(
                    """
                    INSERT INTO audit_log (actor_user_id, action, target_user_id, details)
                    VALUES (%s, %s, %s, jsonb_build_object('platform', %s::text, 'platform_user_id', %s::text, 'role', %s::text))
                    """,
                    (actor_user_id, action, user_id, platform, identity, role),
                )
                return user_id
    finally:
        _invalidate_authorization_cache()
        if own_connection:
            db.close()


def set_user_role(*, actor_user_id: int, target_user_id: int, role: str, connection=None) -> None:
    role = str(role or "").strip().lower()
    if role not in ROLES:
        raise ValueError("role must be admin, moderator or user")
    own_connection = connection is None
    db = connection or connect()
    try:
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", (_BOOTSTRAP_LOCK_ID,))
                require_privileged(actor_user_id, cursor=cursor)
                cursor.execute("SELECT role, is_active FROM users WHERE id = %s FOR UPDATE", (target_user_id,))
                target = cursor.fetchone()
                if target is None:
                    raise AccessControlError("User not found")
                if target[1] and target[0] in PRIVILEGED_ROLES and role not in PRIVILEGED_ROLES:
                    _ensure_another_privileged(cursor, target_user_id)
                cursor.execute("UPDATE users SET role = %s, updated_at = NOW() WHERE id = %s", (role, target_user_id))
                _audit(cursor, actor_user_id, "change_user_role", target_user_id, {"role": role})
    finally:
        _invalidate_authorization_cache()
        if own_connection:
            db.close()


def set_user_active(*, actor_user_id: int, target_user_id: int, active: bool, connection=None) -> None:
    own_connection = connection is None
    db = connection or connect()
    try:
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", (_BOOTSTRAP_LOCK_ID,))
                require_privileged(actor_user_id, cursor=cursor)
                cursor.execute("SELECT role, is_active FROM users WHERE id = %s FOR UPDATE", (target_user_id,))
                target = cursor.fetchone()
                if target is None:
                    raise AccessControlError("User not found")
                if target[1] and not active and target[0] in PRIVILEGED_ROLES:
                    _ensure_another_privileged(cursor, target_user_id)
                cursor.execute("UPDATE users SET is_active = %s, updated_at = NOW() WHERE id = %s", (bool(active), target_user_id))
                _audit(cursor, actor_user_id, "activate_user" if active else "deactivate_user", target_user_id, {})
    finally:
        _invalidate_authorization_cache()
        if own_connection:
            db.close()



def list_users(*, actor_user_id: int, connection=None) -> list[dict[str, Any]]:
    """List team accounts and linked platform identities for a privileged actor."""
    own_connection = connection is None
    db = connection or connect()
    try:
        with db.transaction():
            with db.cursor() as cursor:
                require_privileged(actor_user_id, cursor=cursor)
                cursor.execute(
                    """
                    SELECT u.id, u.role, u.is_active, u.display_name,
                           i.platform, i.platform_user_id
                    FROM users u
                    LEFT JOIN user_identities i ON i.user_id = u.id
                    ORDER BY u.id, i.platform
                    """
                )
                rows = cursor.fetchall()
        users: dict[int, dict[str, Any]] = {}
        for row in rows:
            user_id, role, active, display_name, platform, platform_user_id = row
            item = users.setdefault(user_id, {
                "id": user_id,
                "role": role,
                "is_active": active,
                "display_name": display_name,
                "identities": [],
            })
            if platform and platform_user_id:
                item["identities"].append({
                    "platform": platform,
                    "platform_user_id": platform_user_id,
                })
        return list(users.values())
    finally:
        if own_connection:
            db.close()

def _ensure_another_privileged(cursor, target_user_id: int) -> None:
    cursor.execute(
        """
        SELECT COUNT(*) FROM users
        WHERE is_active = TRUE AND role IN ('admin', 'moderator') AND id <> %s
        """,
        (target_user_id,),
    )
    if cursor.fetchone()[0] < 1:
        raise LastPrivilegedUserError("Cannot remove the last active admin/moderator")


def _audit(cursor, actor_user_id: int, action: str, target_user_id: int, details: dict) -> None:
    import json
    cursor.execute(
        """
        INSERT INTO audit_log (actor_user_id, action, target_user_id, details)
        VALUES (%s, %s, %s, %s::jsonb)
        """,
        (actor_user_id, action, target_user_id, json.dumps(details, ensure_ascii=False)),
    )


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Internal team bot access administration")
    parser.add_argument("command", choices=("bootstrap-admin",))
    args = parser.parse_args(argv)
    if args.command == "bootstrap-admin":
        user_id = bootstrap_initial_admin()
        print(f"Initial administrator is ready (internal user id: {user_id})")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
