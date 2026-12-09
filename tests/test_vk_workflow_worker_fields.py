from vk_workflow import create_draft, render_vk_post, _DRAFTS


def test_vk_draft_keeps_owner_phone_and_financial_fields():
    draft_id = create_draft("42", {
        "district": "Центр",
        "street": "ул. Ленина, 10",
        "rooms": "2",
        "price": "18 000 руб./мес.",
        "area": "54 м²",
        "floor": "5",
        "total_floors": "9",
        "deposit": "30000",
        "prepayment": "18000",
        "utilities": "счётчики",
        "owner_phone": "+79990000000",
        "source": "cian",
    })

    post = render_vk_post(_DRAFTS[draft_id])

    assert "💎 18000 ₽" in post
    assert "Общая площадь: 54 м²" in post
    assert "Залог: 30000" in post
    assert "Предоплата: 18000" in post
    assert "Коммунальные платежи: счётчики" in post
    assert "Телефон собственника: +79990000000" in post


def test_vk_post_renders_selected_price_terms_and_special_room_types():
    draft_id = create_draft("42", {
        "district": "Центр",
        "street": "ул. Ленина, 10",
        "rooms": "Дом",
        "price": "30 000",
        "price_type": "За всё",
    })
    _DRAFTS[draft_id]["rooms"] = "Дом"
    _DRAFTS[draft_id]["price_type"] = "За всё"
    post = render_vk_post(_DRAFTS[draft_id])
    assert "🏠 Дом" in post
    assert "💎 30000 ₽ (за всё)" in post
