"""Shared Telegram/VK text commands for internal team access administration."""
from __future__ import annotations

import shlex
from zoneinfo import ZoneInfo

from team_access import (
    AccessControlError,
    assign_identity,
    is_privileged,
    list_users,
    set_user_active,
    set_user_role,
)
from team_jobs import get_job, list_unknown_jobs, resolve_unknown_job
from listing_history import record_successful_processing

ROLE_LABELS = {
    "admin": "Администратор",
    "moderator": "Модератор",
    "user": "Пользователь",
}
PLATFORM_LABELS = {"telegram": "TG", "vk": "VK"}


def _help() -> str:
    return (
        "Команды управления командой:\n"
        "/team users — список сотрудников\n"
        "/team add <telegram|vk> <ID> [user|moderator|admin] — добавить сотрудника\n"
        "/team link <внутренний_ID> <telegram|vk> <ID> — привязать второй мессенджер\n"
        "/team role <внутренний_ID> <роль> — изменить роль\n"
        "/team disable <внутренний_ID> — отключить доступ\n"
        "/team enable <внутренний_ID> — включить доступ\n\n"
        "/team unknown [количество] — список неопределённых доставок\n"
        "/team resolve <job_UUID> delivered|not_delivered — сверить доставку\n"
        "Перед сверкой проверь целевой чат. Команда не запускает повторную отправку.\n"
        "Admin и Moderator имеют одинаковые права управления."
    )


def is_team_command(text: str) -> bool:
    value = str(text or "").strip().lower()
    return value == "/team" or value.startswith("/team ") or value.startswith("/team@") or value == "команда" or value.startswith("команда ")


def execute_team_command(actor: dict, text: str) -> str:
    """Execute one already-authenticated command; DB operations re-check privileges."""
    raw = str(text or "").strip()
    if raw.lower().startswith("/team@"):
        raw = raw.split(None, 1)[1] if len(raw.split(None, 1)) == 2 else "/team"
        raw = "/team " + raw
    if raw.lower().startswith("/team"):
        raw = raw[5:].strip()
    elif raw.lower().startswith("команда"):
        raw = raw[7:].strip()

    try:
        args = shlex.split(raw)
    except ValueError:
        return "Не удалось разобрать команду. Используйте /team help."

    command = (args[0].lower() if args else "help")
    if command in {"help", "помощь"}:
        return _help()

    if not is_privileged(actor):
        return "Недостаточно прав. Управлять сотрудниками могут только Admin и Moderator."

    try:
        if command in {"users", "list", "список"} and len(args) == 1:
            users = list_users(actor_user_id=int(actor["id"]))
            if not users:
                return "Список сотрудников пока пуст."
            lines = ["Сотрудники команды:"]
            for user in users:
                state = "активен" if user["is_active"] else "отключён"
                role = ROLE_LABELS.get(user["role"], user["role"])
                identities = ", ".join(
                    f"{PLATFORM_LABELS.get(item['platform'], item['platform'])}: {item['platform_user_id']}"
                    for item in user["identities"]
                ) or "нет привязанных аккаунтов"
                lines.append(f"#{user['id']} · {role} · {state} · {identities}")
            return "\n".join(lines)

        if command == "add" and len(args) in {3, 4}:
            platform, platform_id = args[1].lower(), args[2]
            role = args[3].lower() if len(args) == 4 else "user"
            user_id = assign_identity(
                actor_user_id=int(actor["id"]),
                platform=platform,
                platform_user_id=platform_id,
                role=role,
            )
            return f"Сотрудник добавлен. Внутренний ID: #{user_id}. Роль: {ROLE_LABELS[role]}."

        if command == "link" and len(args) == 4:
            target_id = int(args[1])
            platform, platform_id = args[2].lower(), args[3]
            user_id = assign_identity(
                actor_user_id=int(actor["id"]),
                target_user_id=target_id,
                platform=platform,
                platform_user_id=platform_id,
            )
            return f"Аккаунт {PLATFORM_LABELS[platform]}:{platform_id} привязан к сотруднику #{user_id}."

        if command == "role" and len(args) == 3:
            target_id, role = int(args[1]), args[2].lower()
            set_user_role(actor_user_id=int(actor["id"]), target_user_id=target_id, role=role)
            return f"Роль сотрудника #{target_id} изменена: {ROLE_LABELS[role]}."

        if command in {"disable", "enable"} and len(args) == 2:
            target_id = int(args[1])
            active = command == "enable"
            set_user_active(actor_user_id=int(actor["id"]), target_user_id=target_id, active=active)
            return f"Доступ сотрудника #{target_id} {'включён' if active else 'отключён'}."

        if command in {"unknown", "неопределённые"} and len(args) in {1, 2}:
            limit = max(1, min(int(args[1]), 10)) if len(args) == 2 else 5
            jobs = list_unknown_jobs(limit=limit)
            if not jobs:
                return "Неопределённых доставок нет."
            lines = ["Доставки, требующие ручной сверки:"]
            for job in jobs:
                stamp = job.get("updated_at") or job.get("created_at")
                when = (
                    stamp.astimezone(ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y %H:%M МСК")
                    if hasattr(stamp, "astimezone") else str(stamp or "время неизвестно")
                )
                lines.append(
                    f"UUID: {job['id']}\n"
                    f"Кому: {job['destination_platform']}:{job['destination_peer_id']}\n"
                    f"Ссылка: {job['source_url']}\n"
                    f"Обновлено: {when}\n"
                    f"Причина: {str(job.get('error') or 'неизвестна')[:180]}"
                )
            lines.append("После проверки: /team resolve UUID delivered или /team resolve UUID not_delivered.")
            return "\n\n".join(lines)

        if command == "resolve" and len(args) == 3:
            job_id, decision = args[1], args[2].lower()
            if decision not in {"delivered", "not_delivered"}:
                return "Укажи delivered или not_delivered. Повторной отправки здесь нет."
            snapshot = get_job(job_id) if decision == "delivered" else None
            resolved = resolve_unknown_job(job_id, decision=decision, actor_user_id=int(actor["id"]))
            if not resolved:
                return "Задача не найдена в статусе unknown. Возможно, её уже сверили."
            if decision == "delivered":
                if snapshot and snapshot.get("source_url"):
                    try:
                        record_successful_processing(snapshot["source_url"], job_id)
                    except Exception:
                        pass
                return f"Задача {job_id} отмечена как доставленная. Повторной отправки не будет."
            return f"Задача {job_id} отмечена как подтверждённо недоставленная. Отправь исходную ссылку боту ещё раз для новой обработки."


        return "Неизвестная команда или неверные параметры.\n\n" + _help()
    except (AccessControlError, ValueError) as exc:
        return f"Не удалось выполнить команду: {exc}"
    except Exception:
        # Do not expose database/driver details or make Telegram/VK retry a command
        # indefinitely when the database is temporarily unavailable.
        return "Сервис управления временно недоступен. Повторите попытку позже."
