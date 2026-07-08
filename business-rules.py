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



LOGINOM_URL = "https://edu.loginom.dev/lgi/rest/instacart_ws_Zheleznyak_Perelygin_Berger/GetUserHistory"
USER_ID = 1
payload = {
    "Variables": {
        "user_id": USER_ID
    }
}
def get_user_history(user_id: int):

    response = requests.post(LOGINOM_URL, json=payload, timeout=30)
    response.raise_for_status()
    response.raise_for_status()
    rows = response.json()["DataSet"]["Rows"]
    ## если необходимо преобразовать ответ сервиса в датафрейм, используйте конструкцию ниже
    df = pd.DataFrame(rows)
    df.head(10)

def build_products_text(rows):
    lines = []
    for i, row in enumerate(rows, start=1):
        lines.append(
            f"{i}. {row['product_name']} — "
            f"отдел: {row['department_rus']}, "
            f"категория: {row['aisle']}, "
            f"заказов: {row['order_count']}"
        )
    products_text = "\n".join(lines)
    print(products_text)

def ask_gigachat(user_id: int, products_text: str):
    system_prompt = """Ты — персональный помощник покупателя в продуктовом онлайн-магазине.
    Твоя задача — анализировать историю покупок клиента и давать ему понятные,
    дружелюбные рекомендации прямо в его личном кабинете.
    Обращайся к клиенту на "вы", тепло и по-человечески.
    Пиши кратко — не более 5–6 предложений."""
    user_prompt = f"""Вот список товаров, которые клиент покупает чаще всего:{products_text} 
    Напишите клиенту короткий персональный анализ его покупок.
    Начните с того, что вы заметили в его предпочтениях.
    Дайте 1–2 дружеских совета — например, что стоит попробовать добавить
    или на что обратить внимание. Пишите так, как будто клиент читает это
    в своём личном кабинете."""

    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt)
    ]

    response = llm.invoke(messages)

    print("\n" + "="*70)
    print("🎯 ПЕРСОНАЛЬНЫЕ РЕКОМЕНДАЦИИ ДЛЯ КЛИЕНТА")
    print("="*70)
    print(response.content)
    print("="*70)