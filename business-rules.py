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
    max_tokens=500,
)

BASE_LOGINOM_URL = "https://edu.loginom.dev/lgi/rest/instacart_ws_Zheleznyak_Perelygin_Berger"

SERVICE_URLS = {
    "GetUserHistory": f"{BASE_LOGINOM_URL}/GetUserHistory",
    "GetStatistics": f"{BASE_LOGINOM_URL}/GetStatistics",
    "GetForgottenProducts": f"{BASE_LOGINOM_URL}/GetForgottenProducts",
    "GetFavoriteCategories": f"{BASE_LOGINOM_URL}/GetFavoriteCategories",
}


def _call_loginom(service_name: str, user_id: int, timeout: int = 30) -> tuple[list[dict], bool]:
    """
    Универсальный вызов любого Loginom-сервиса.
    Возвращает (rows, is_available).
    """
    url = SERVICE_URLS[service_name]
    payload = {"Variables": {"user_id": user_id}}
    try:
        response = requests.post(url, json=payload, timeout=timeout)
        response.raise_for_status()
        data = response.json()
        return data.get("DataSet", {}).get("Rows", []) or [], True
    except requests.exceptions.HTTPError as e:
        if e.response.status_code == 404:
            return [], False
        raise


# ==================== СЕРВИС 0: История покупок ====================

def get_user_history(user_id: int) -> tuple[list[dict], bool]:
    rows, is_available = _call_loginom("GetUserHistory", user_id)
    return rows, is_available


def build_products_text(rows: list[dict]) -> str:
    lines = []
    for i, row in enumerate(rows, start=1):
        lines.append(
            f"{i}. {row.get('product_name', '?')} — "
            f"отдел: {row.get('department_rus', '?')}, "
            f"категория: {row.get('aisle', '?')}, "
            f"заказов: {row.get('order_count', 0)}"
        )
    return "\n".join(lines)


def ask_gigachat(user_id: int, products_text: str) -> tuple[str, str]:
    system_prompt = (
        "Ты — персональный помощник покупателя в продуктовом онлайн-магазине. "
        "Твоя задача — анализировать историю покупок клиента и давать ему понятные, "
        "дружелюбные рекомендации прямо в его личном кабинете. "
        "Обращайся к клиенту на «вы», тепло и по-человечески. "
        "Пиши кратко — не более 5–6 предложений."
    )
    user_prompt = (
        f"Вот список товаров, которые клиент покупает чаще всего:\n{products_text}\n\n"
        "Напишите клиенту короткий персональный анализ его покупок. "
        "Начните с того, что вы заметили в его предпочтениях. "
        "Дайте 1–2 дружеских совета — например, что стоит попробовать добавить "
        "или на что обратить внимание. Пишите так, как будто клиент читает это "
        "в своём личном кабинете."
    )
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt),
    ]
    response = llm.invoke(messages)
    return user_prompt, response.content


# ==================== СЕРВИС 1: Статистика (ритм + лучшее время) ====================

def get_statistics(user_id: int) -> tuple[list[dict], bool]:
    """Возвращает статистику: avg_days, min_days, max_days, by_dow, by_hour, dow_labels."""
    rows, is_available = _call_loginom("GetStatistics", user_id)
    return rows, is_available


def build_statistics_text(rows: list[dict]) -> str:
    if not rows:
        return "(нет данных)"
    row = rows[0]  # обычно одна строка со всей статистикой
    avg = row.get("avg_days", "?")
    min_d = row.get("min_days", "?")
    max_d = row.get("max_days", "?")
    return f"Среднее: {avg} дн., минимум: {min_d} дн., максимум: {max_d} дн."


def ask_gigachat_about_statistics(user_id: int, stats_text: str) -> tuple[str, str]:
    system_prompt = (
        "Ты — дружелюбный помощник продуктового онлайн-магазина. "
        "Обращайся на «вы», тепло. Пиши 3–5 предложений."
    )
    user_prompt = (
        f"Вот статистика покупок клиента:\n{stats_text}\n\n"
        "Сделай короткое дружеское наблюдение о ритме его покупок и предложи 1 идею: "
        "когда стоит сделать следующий заказ. Без списков, живым абзацем."
    )
    messages = [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
    response = llm.invoke(messages)
    return user_prompt, response.content


# ==================== СЕРВИС 2: Забытые товары ====================

def get_forgotten_products(user_id: int) -> tuple[list[dict], bool]:
    """Возвращает список товаров, которые клиент давно не заказывал."""
    rows, is_available = _call_loginom("GetForgottenProducts", user_id)
    return rows, is_available


def build_forgotten_text(rows: list[dict]) -> str:
    if not rows:
        return "(список пуст)"
    lines = []
    for i, row in enumerate(rows, start=1):
        name = row.get("product_name", "?")
        since = row.get("since", f"не заказывали {row.get('orders_missing', '?')} раз(а)")
        lines.append(f"{i}. {name} — {since}")
    return "\n".join(lines)


def ask_gigachat_about_forgotten(user_id: int, forgotten_text: str) -> tuple[str, str]:
    system_prompt = (
        "Ты — дружелюбный помощник продуктового онлайн-магазина. "
        "Обращайся на «вы», тепло. Пиши 2–4 предложения."
    )
    user_prompt = (
        f"Вот товары, которые клиент давно не заказывал:\n{forgotten_text}\n\n"
        "Напиши тёплое напоминание: может, стоит добавить их в следующий заказ? "
        "Без списков, живым абзацем."
    )
    messages = [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
    response = llm.invoke(messages)
    return user_prompt, response.content


# ==================== СЕРВИС 3: Любимые категории ====================

def get_favorite_categories(user_id: int) -> tuple[list[dict], bool]:
    """Возвращает список любимых категорий."""
    rows, is_available = _call_loginom("GetFavoriteCategories", user_id)
    return rows, is_available


def build_categories_chart_data(rows: list[dict]) -> dict:
    """Возвращает данные для Chart.js: {labels: [...], data: [...]}."""
    labels = []
    data = []
    for row in rows[:10]:
        name = row.get("department_rus") or row.get("aisle") or row.get("category", "?")
        count = int(row.get("order_count", 0) or 0)
        labels.append(name)
        data.append(count)
    return {"labels": labels, "data": data}


def ask_gigachat_about_categories(user_id: int, categories_text: str) -> tuple[str, str]:
    system_prompt = (
        "Ты — дружелюбный помощник продуктового онлайн-магазина. "
        "Обращайся на «вы», тепло. Пиши 3–5 предложений."
    )
    user_prompt = (
        f"Вот категории, из которых клиент чаще всего берёт товары:\n{categories_text}\n\n"
        "Сделай короткое наблюдение о его пищевых привычках и предложи 1 идею: "
        "какую новую категорию товаров ему стоит попробовать. Без списков, живым абзацем."
    )
    messages = [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
    response = llm.invoke(messages)
    return user_prompt, response.content