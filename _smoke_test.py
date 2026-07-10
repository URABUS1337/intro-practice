import sys
import os
import types
import json
from unittest.mock import patch, MagicMock

os.environ.setdefault("GIGA_KEY", "test-fake-key-for-local-smoke-test")

# ---------------------------------------------------------------------------
# 1) Патчим GigaChat ДО того, как app.py динамически загрузит business-rules.py
#    (иначе понадобится реальный ключ и сеть).
# ---------------------------------------------------------------------------
import langchain_gigachat.chat_models as giga_module

class FakeResponse:
    def __init__(self, content):
        self.content = content

class FakeGigaChat:
    def __init__(self, *a, **kw):
        pass
    def invoke(self, messages):
        # messages[-1] — HumanMessage с текстом промпта
        return FakeResponse(f"[фейковый ответ GigaChat на основе: {messages[-1].content[:40]}...]")

giga_module.GigaChat = FakeGigaChat

# ---------------------------------------------------------------------------
# 2) Патчим requests.post — эмулируем три Loginom-сервиса.
#    Специально используем РАЗНЫЕ варианты названий полей для двух сервисов,
#    чтобы проверить, что защитный _pick() в business-rules.py действительно
#    подхватывает разные схемы, а не падает.
# ---------------------------------------------------------------------------
FIXTURES = {
    "GetUserHistory": [
        {"product_name": "Бананы", "department_rus": "Фрукты и овощи", "aisle": "Фрукты", "order_count": 12},
        {"product_name": "Овсяное молоко", "department_rus": "Молочное", "aisle": "Растительное молоко", "order_count": 9},
    ],
    # Вариант А имён полей
    "FrequentlyOrdered": [
        {"product_name": "Бананы", "order_count": 12},
        {"product_name": "Авокадо", "order_count": 10},
        {"product_name": "Йогурт", "order_count": 7},
    ],
    # Вариант Б имён полей (нарочно другой, чтобы проверить fallback _pick)
    "FrequentlyCategories": [
        {"category": "Фрукты и овощи", "total_orders": 30},
        {"category": "Молочное", "total_orders": 18},
        {"category": "Напитки", "total_orders": 11},
    ],
    "UserStatistics": [
        {
            "total_orders": 24, "unique_products": 57, "total_items": 312,
            "avg_days_between_orders": 8.4, "total_reorders": 190,
            "reorder_rate_percent": 61.3, "avg_cart_position": 5.2,
            "most_common_order_day": 0, "avg_order_hour": 11,
        }
    ],
}


def fake_post(url, json=None, timeout=None):
    endpoint = url.rstrip("/").split("/")[-1]
    resp = MagicMock()
    resp.raise_for_status = lambda: None
    resp.json = lambda: {"DataSet": {"Rows": FIXTURES.get(endpoint, [])}}
    return resp


with patch("requests.post", side_effect=fake_post):
    import app as flask_app_module
    from app import app
    import cache_db

    # чистый кэш перед тестом
    cache_db.clear()

    client = app.test_client()

    def check(name, resp, expect_in=None, expect_status=200):
        ok = resp.status_code == expect_status
        body = resp.data.decode()
        if expect_in:
            for needle in expect_in:
                if needle not in body:
                    ok = False
                    print(f"  !! ожидали найти в ответе: {needle!r}")
        status = "OK " if ok else "FAIL"
        print(f"[{status}] {name} (status={resp.status_code})")
        if not ok:
            print(body[:1500])
        return ok

    all_ok = True

    all_ok &= check("GET /", client.get("/"))
    all_ok &= check("POST /login", client.post("/login", data={"user_id": "42"}))

    r = client.get("/history")
    all_ok &= check("GET /history (fresh)", r, expect_in=["Бананы", "свежий расчёт", "фейковый ответ GigaChat"])

    r = client.get("/history")
    all_ok &= check("GET /history (cached)", r, expect_in=["из кэша"])

    r = client.get("/insights")
    body = r.data.decode()
    ok = (
        r.status_code == 200
        and "свежий расчёт" in body
        and '"name": "\\u0411\\u0430\\u043d\\u0430\\u043d\\u044b"' in body   # Бананы, JSON-escaped
        and '"name": "\\u0410\\u0432\\u043e\\u043a\\u0430\\u0434\\u043e"' in body  # Авокадо, JSON-escaped
        and ">24<" in body        # total_orders в карточке статистики
        and "61.3%" in body       # reorder_rate_percent
        and "воскресенье" in body  # most_common_order_day переведён из числа
    )
    print(f"[{'OK ' if ok else 'FAIL'}] GET /insights (fresh + UserStatistics) (status={r.status_code})")
    if not ok:
        print(body[:1500])
    all_ok &= ok

    r = client.get("/insights")
    all_ok &= check("GET /insights (cached)", r, expect_in=["из кэша"])

    r = client.post("/insights")
    all_ok &= check("POST /insights (force refresh)", r, expect_in=["свежий расчёт"])

    all_ok &= check("POST /logout", client.post("/logout"))
    all_ok &= check("GET /history (logged out)", client.get("/history"))
    all_ok &= check("GET /insights (logged out)", client.get("/insights"))

    print()
    print("ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ" if all_ok else "ЕСТЬ ПРОВАЛЕННЫЕ ПРОВЕРКИ")

# ---------------------------------------------------------------------------
# 3) Отдельно проверяем изоляцию ошибок: один сервис падает, другой — нет.
# ---------------------------------------------------------------------------
print("\n--- проверка изоляции ошибок одного сервиса ---")

def fake_post_with_failure(url, json=None, timeout=None):
    endpoint = url.rstrip("/").split("/")[-1]
    if endpoint == "FrequentlyCategories":
        raise ConnectionError("Loginom недоступен (симуляция сбоя)")
    resp = MagicMock()
    resp.raise_for_status = lambda: None
    resp.json = lambda: {"DataSet": {"Rows": FIXTURES.get(endpoint, [])}}
    return resp

with patch("requests.post", side_effect=fake_post_with_failure):
    cache_db.clear()
    client.post("/login", data={"user_id": "7"})
    r = client.get("/insights")
    body = r.data.decode()
    ok = (
        r.status_code == 200
        and "свежий расчёт" in body     # первая карточка отработала
        and "Не удалось получить данные" in body  # вторая показала ошибку
        and "Loginom недоступен" in body
    )
    print(f"[{'OK ' if ok else 'FAIL'}] одна карточка падает, вторая работает, страница не 500")
    if not ok:
        print(body[:2000])
