import requests
import pandas as pd
import os
from dotenv import load_dotenv
from langchain_gigachat.chat_models import GigaChat
from langchain_core.messages import SystemMessage, HumanMessage

load_dotenv()
api_key = os.getenv("GIGA_KEY")
if not api_key:
    raise ValueError("Ключ GIGA_KEY не найден в .env")

llm = GigaChat(
    credentials=api_key,
    model="GigaChat-2",
    verify_ssl_certs=False,
    temperature=0.3,
    max_tokens=500
)

BASE_LOGINOM_URL = "https://edu.loginom.dev/lgi/rest/instacart_ws_Zheleznyak_Perelygin_Berger"


def _call_loginom_service(endpoint: str, user_id: int, timeout: int = 30) -> list:
    """Универсальный вызов REST-сервиса Loginom проекта instacart_ws_...

    Все три сервиса (GetUserHistory, FrequentlyOrdered, FrequentlyCategories)
    опубликованы в одном формате: POST {"Variables": {"user_id": ...}} →
    {"DataSet": {"Rows": [...]}}.

    ВАЖНО (был баг): раньше payload собирался один раз на уровне модуля с
    захардкоженным USER_ID = 1 и игнорировал переданный user_id. Теперь
    payload формируется отдельно на каждый вызов с реальным user_id.
    """
    url = f"{BASE_LOGINOM_URL}/{endpoint}"
    payload = {"Variables": {"user_id": user_id}}
    response = requests.post(url, json=payload, timeout=timeout)
    response.raise_for_status()
    data = response.json()
    return data.get("DataSet", {}).get("Rows", [])


def _pick(row: dict, *keys, default=None):
    """Достаёт первое присутствующее и непустое поле из списка кандидатов.

    Мы не видели живого ответа FrequentlyOrdered/FrequentlyCategories, поэтому
    вместо жёсткого row['exact_field_name'] (что уронило бы сервис при
    малейшем расхождении в названии поля) перебираем правдоподобные варианты.
    Если реальное имя поля отличается от всех кандидатов — допишите его сюда,
    остальной код и шаблоны трогать не нужно.
    """
    for k in keys:
        if k in row and row[k] not in (None, ""):
            return row[k]
    return default


# ---------------------------------------------------------------------------
# Сервис "Мои покупки" (Модуль 2, без изменений в логике — только починка
# багов: раньше функции ничего не возвращали, из-за чего /history всегда
# показывал "Loginom вернул пустой список товаров").
# ---------------------------------------------------------------------------

def get_user_history(user_id: int) -> list:
    return _call_loginom_service("GetUserHistory", user_id)


def build_products_text(rows: list) -> str:
    lines = []
    for i, row in enumerate(rows, start=1):
        name = _pick(row, "product_name", "product", "name", default="—")
        department = _pick(row, "department_rus", "department", default="—")
        aisle = _pick(row, "aisle", "category", default="—")
        order_count = _pick(row, "order_count", "orders_count", "count", default=0)
        lines.append(
            f"{i}. {name} — отдел: {department}, категория: {aisle}, заказов: {order_count}"
        )
    return "\n".join(lines)


def ask_gigachat(user_id: int, products_text: str):
    system_prompt = """Ты — персональный помощник покупателя в продуктовом онлайн-магазине.
    Твоя задача — анализировать историю покупок клиента и давать ему понятные,
    дружелюбные рекомендации прямо в его личном кабинете.
    Обращайся к клиенту на "вы", тепло и по-человечески.
    Пиши кратко — не более 5–6 предложений."""

    user_prompt = f"""Вот список товаров, которые клиент покупает чаще всего:
{products_text}

Напишите клиенту короткий персональный анализ его покупок.
Начните с того, что вы заметили в его предпочтениях.
Дайте 1–2 дружеских совета — например, что стоит попробовать добавить
или на что обратить внимание. Пишите так, как будто клиент читает это
в своём личном кабинете."""

    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt),
    ]
    response = llm.invoke(messages)
    # Раньше здесь ничего не возвращалось (только print) — app.py падал
    # с ValueError на распаковке "prompt_text, recommendation = ...".
    return user_prompt, response.content


# ---------------------------------------------------------------------------
# Сервис "Часто заказываемые товары" (FrequentlyOrdered)
# ---------------------------------------------------------------------------

def get_frequently_ordered(user_id: int, limit: int = 8) -> list:
    """Возвращает список [{"name": ..., "count": ...}, ...], отсортированный
    по убыванию частоты, максимум `limit` позиций (для читаемого графика)."""
    rows = _call_loginom_service("FrequentlyOrdered", user_id)
    items = []
    for row in rows:
        name = _pick(row, "product_name", "product", "name", "item_name")
        count = _pick(row, "order_count", "orders_count", "count", "frequency",
                       "total_orders", default=0)
        if name is None:
            continue
        items.append({"name": name, "count": count})
    items.sort(key=lambda x: x["count"], reverse=True)
    return items[:limit]


def ask_gigachat_frequently_ordered(items: list) -> str:
    if not items:
        return "Пока недостаточно данных, чтобы выделить любимые товары."

    lines = "\n".join(f"- {it['name']} (заказов: {it['count']})" for it in items)
    system_prompt = """Ты — персональный помощник покупателя в продуктовом онлайн-магазине.
    Обращайся к клиенту на "вы", тепло и по-человечески. Пиши кратко — 3–4 предложения."""
    user_prompt = f"""Вот товары, которые клиент заказывает чаще всего:
{lines}

Напишите короткий дружелюбный комментарий: что вы заметили в его привычных
покупках, и один совет — например, добавить сопутствующий товар."""
    messages = [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
    response = llm.invoke(messages)
    return response.content


# ---------------------------------------------------------------------------
# Сервис "Часто заказываемые категории" (FrequentlyCategories)
# ---------------------------------------------------------------------------

def get_frequently_categories(user_id: int, limit: int = 8) -> list:
    """Возвращает список [{"name": ..., "count": ...}, ...] по категориям/
    отделам, отсортированный по убыванию."""
    rows = _call_loginom_service("FrequentlyCategories", user_id)
    items = []
    for row in rows:
        name = _pick(row, "category_rus", "category", "department_rus",
                      "department", "aisle_rus", "aisle", "name")
        count = _pick(row, "order_count", "orders_count", "count", "frequency",
                       "total_orders", default=0)
        if name is None:
            continue
        items.append({"name": name, "count": count})
    items.sort(key=lambda x: x["count"], reverse=True)
    return items[:limit]


def ask_gigachat_frequently_categories(items: list) -> str:
    if not items:
        return "Пока недостаточно данных, чтобы выделить любимые категории."

    lines = "\n".join(f"- {it['name']} (заказов: {it['count']})" for it in items)
    system_prompt = """Ты — персональный помощник покупателя в продуктовом онлайн-магазине.
    Обращайся к клиенту на "вы", тепло и по-человечески. Пиши кратко — 3–4 предложения."""
    user_prompt = f"""Вот категории товаров, которые клиент заказывает чаще всего:
{lines}

Напишите короткий дружелюбный комментарий о его вкусах и, если уместно,
предложите заглянуть в соседнюю категорию, которую он редко берёт."""
    messages = [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
    response = llm.invoke(messages)
    return response.content
