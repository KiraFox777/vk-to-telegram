import team_commands


def test_regular_user_cannot_list_or_manage_users(monkeypatch):
    monkeypatch.setattr(
        team_commands, "list_users",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("must not query user list")),
    )
    actor = {"id": 7, "role": "user", "is_active": True}
    assert "Недостаточно прав" in team_commands.execute_team_command(actor, "/team users")


def test_privileged_user_can_list_users(monkeypatch):
    monkeypatch.setattr(team_commands, "list_users", lambda **kwargs: [
        {
            "id": 2, "role": "moderator", "is_active": True,
            "identities": [{"platform": "vk", "platform_user_id": "12345"}],
        }
    ])
    actor = {"id": 1, "role": "admin", "is_active": True}
    result = team_commands.execute_team_command(actor, "/team users")
    assert "#2" in result
    assert "VK: 12345" in result
    assert "Модератор" in result


def test_moderator_can_add_admin_identity(monkeypatch):
    captured = {}
    def assign(**kwargs):
        captured.update(kwargs)
        return 9
    monkeypatch.setattr(team_commands, "assign_identity", assign)
    actor = {"id": 3, "role": "moderator", "is_active": True}
    result = team_commands.execute_team_command(actor, "/team add telegram 987654 admin")
    assert captured == {
        "actor_user_id": 3,
        "platform": "telegram",
        "platform_user_id": "987654",
        "role": "admin",
    }
    assert "#9" in result
    assert "Администратор" in result


def test_link_command_attaches_second_platform(monkeypatch):
    captured = {}
    def assign(**kwargs):
        captured.update(kwargs)
        return kwargs["target_user_id"]
    monkeypatch.setattr(team_commands, "assign_identity", assign)
    actor = {"id": 3, "role": "admin", "is_active": True}
    result = team_commands.execute_team_command(actor, "/team link 9 vk 7654321")
    assert captured["target_user_id"] == 9
    assert captured["platform"] == "vk"
    assert captured["platform_user_id"] == "7654321"
    assert "привязан" in result


def test_role_and_access_commands_call_access_layer(monkeypatch):
    calls = []
    monkeypatch.setattr(team_commands, "set_user_role", lambda **kwargs: calls.append(("role", kwargs)))
    monkeypatch.setattr(team_commands, "set_user_active", lambda **kwargs: calls.append(("active", kwargs)))
    actor = {"id": 1, "role": "moderator", "is_active": True}
    assert "изменена" in team_commands.execute_team_command(actor, "/team role 4 user")
    assert "отключён" in team_commands.execute_team_command(actor, "/team disable 4")
    assert "включён" in team_commands.execute_team_command(actor, "/team enable 4")
    assert calls[0][1]["role"] == "user"
    assert calls[1][1]["active"] is False
    assert calls[2][1]["active"] is True


def test_help_available_to_regular_user():
    actor = {"id": 7, "role": "user", "is_active": True}
    assert "/team add" in team_commands.execute_team_command(actor, "/team help")


def test_database_outage_returns_safe_message(monkeypatch):
    def unavailable(**kwargs):
        raise RuntimeError("database credentials must not be exposed")
    monkeypatch.setattr(team_commands, "list_users", unavailable)
    actor = {"id": 1, "role": "admin", "is_active": True}
    result = team_commands.execute_team_command(actor, "/team users")
    assert result == "Сервис управления временно недоступен. Повторите попытку позже."
    assert "credentials" not in result


def test_regular_user_cannot_inspect_unknown_deliveries(monkeypatch):
    monkeypatch.setattr(
        team_commands, "list_unknown_jobs",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("must not inspect jobs")),
    )
    actor = {"id": 7, "role": "user", "is_active": True}
    assert "Недостаточно прав" in team_commands.execute_team_command(actor, "/team unknown")


def test_privileged_user_can_list_unknown_deliveries(monkeypatch):
    monkeypatch.setattr(team_commands, "list_unknown_jobs", lambda **kwargs: [{
        "id": "job-uuid", "destination_platform": "telegram",
        "destination_peer_id": "123", "source_url": "https://www.avito.ru/item/1",
        "updated_at": None, "created_at": None, "error": "timeout",
    }])
    actor = {"id": 1, "role": "moderator", "is_active": True}
    result = team_commands.execute_team_command(actor, "/team unknown")
    assert "job-uuid" in result
    assert "timeout" in result
    assert "not_delivered" in result


def test_resolve_delivered_updates_history_without_resending(monkeypatch):
    calls = []
    monkeypatch.setattr(team_commands, "get_job", lambda job_id: {"source_url": "https://www.avito.ru/item/1"})
    monkeypatch.setattr(team_commands, "resolve_unknown_job", lambda *a, **k: calls.append((a, k)) or True)
    monkeypatch.setattr(team_commands, "record_successful_processing", lambda *a: calls.append(("history", a)))
    actor = {"id": 1, "role": "admin", "is_active": True}
    result = team_commands.execute_team_command(actor, "/team resolve 12345678-1234-5678-1234-123456789abc delivered")
    assert "доставленная" in result
    assert calls[0][1]["decision"] == "delivered"
    assert calls[1][0] == "history"


def test_resolve_not_delivered_requires_new_user_message(monkeypatch):
    calls = []
    monkeypatch.setattr(team_commands, "resolve_unknown_job", lambda *a, **k: calls.append((a, k)) or True)
    actor = {"id": 1, "role": "moderator", "is_active": True}
    result = team_commands.execute_team_command(actor, "/team resolve 12345678-1234-5678-1234-123456789abc not_delivered")
    assert "отправь исходную ссылку" in result
    assert calls[0][1]["decision"] == "not_delivered"
