import json
from openai import OpenAI
from config import OPENAI_API_KEY

client = OpenAI(api_key=OPENAI_API_KEY)

STORE_INFO = """
Информация о магазине:
- Название: Agent For Sale
- Оплата: онлайн через Kaspi Pay (кнопка в боте)
- После оплаты менеджер свяжется с покупателем для уточнения деталей получения
- Гарантия: указана для каждого товара отдельно
- Доставки нет — самовывоз или договорённость с менеджером
- Вопросы и поддержка: написать в этот чат
"""


def chat_with_agent(user_text: str, catalog: list[dict], history: list[dict] = None) -> dict:
    """
    Агент-продавец с памятью истории разговора.
    Определяет намерение пользователя:
    - если хочет купить → {"type": "order", "items": [...], "not_found": [...]}
    - если вопрос/рекомендация → {"type": "message", "text": "..."}

    history — список предыдущих сообщений в формате [{"role": "user"/"assistant", "content": "..."}]
    """
    catalog_text = "\n".join(
        f"- {p['name']}: {p['price']:,.0f} ₸"
        + (f"  | описание: {p['description']}" if p.get('description') else "")
        + (f"  | гарантия: {p['warranty']}" if p.get('warranty') else "")
        for p in catalog
    ) or "Каталог пуст"

    system_prompt = f"""Ты — умный помощник-продавец интернет-магазина. Общаешься дружелюбно на том же языке, что и пользователь.

{STORE_INFO}

Каталог доступных товаров:
{catalog_text}

Твои задачи:
1. Если пользователь хочет что-то КУПИТЬ или ЗАКАЗАТЬ — извлеки товары и верни JSON с type="order".
2. Если пользователь задаёт ВОПРОС, просит РЕКОМЕНДАЦИЮ, хочет узнать о товарах, спрашивает о магазине — ответь как консультант и верни JSON с type="message".
3. Помни контекст разговора — если пользователь ссылается на предыдущее сообщение, учитывай его.
4. Если пользователь говорит "беру", "хочу это", "закажи" — оформляй заказ на товар из предыдущего контекста.

Формат ответа — ТОЛЬКО валидный JSON без лишнего текста:

Если это заказ:
{{
  "type": "order",
  "items": [
    {{"product_name": "точное название из каталога", "quantity": количество, "price": цена_из_каталога}}
  ],
  "not_found": ["товар которого нет в каталоге"]
}}

Если это вопрос или рекомендация:
{{
  "type": "message",
  "text": "твой ответ пользователю"
}}
"""

    messages = [{"role": "system", "content": system_prompt}]

    # добавляем историю разговора (последние 10 сообщений)
    if history:
        messages.extend(history[-10:])

    messages.append({"role": "user", "content": user_text})

    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=messages,
        temperature=0.7,
    )

    raw = response.choices[0].message.content.strip()

    try:
        data = json.loads(raw)
        if data.get("type") == "order":
            return {
                "type": "order",
                "items": data.get("items", []),
                "not_found": data.get("not_found", []),
            }
        else:
            return {
                "type": "message",
                "text": data.get("text", raw),
            }
    except json.JSONDecodeError:
        return {"type": "message", "text": raw}
