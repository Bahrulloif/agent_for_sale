import httpx
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler,
    CallbackQueryHandler, filters, ContextTypes, ConversationHandler,
)

from config import TELEGRAM_BOT_TOKEN
from ai_agent import chat_with_agent
from payment_kaspi import generate_payment_link
from database import SessionLocal
import crud

API_URL = "http://localhost:8000"

# состояния регистрации
ASK_PHONE = 1


def get_db():
    db = SessionLocal()
    try:
        return db
    finally:
        pass  # закрываем вручную после использования


# --- Регистрация ---

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    telegram_id = str(update.message.from_user.id)
    db = SessionLocal()
    try:
        customer = crud.get_customer_by_telegram_id(db, telegram_id)
    finally:
        db.close()

    if customer:
        await update.message.reply_text(
            f"Привет, {customer.name}! Рад снова тебя видеть.\n"
            "Напиши что хочешь заказать."
        )
        return ConversationHandler.END

    # новый пользователь — просим номер телефона
    button = KeyboardButton("Поделиться номером телефона", request_contact=True)
    keyboard = ReplyKeyboardMarkup([[button]], resize_keyboard=True, one_time_keyboard=True)
    await update.message.reply_text(
        f"Привет, {update.message.from_user.first_name}! 👋\n\n"
        "Для оформления заказов нам нужен твой номер телефона.\n"
        "Нажми кнопку ниже:",
        reply_markup=keyboard,
    )
    return ASK_PHONE


async def receive_phone(update: Update, context: ContextTypes.DEFAULT_TYPE):
    contact = update.message.contact
    telegram_id = str(update.message.from_user.id)
    chat_id = str(update.message.chat_id)
    name = update.message.from_user.first_name
    phone = contact.phone_number

    db = SessionLocal()
    try:
        crud.create_customer(db, telegram_id=telegram_id, chat_id=chat_id, name=name, phone=phone)
    finally:
        db.close()

    await update.message.reply_text(
        f"Отлично, {name}! Ты зарегистрирован ✅\n\n"
        "Теперь напиши что хочешь заказать, например:\n"
        "«Хочу 2 ноутбука и 3 мышки»",
        reply_markup=ReplyKeyboardRemove(),
    )
    return ConversationHandler.END


async def not_registered(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Если пользователь пишет текст не поделившись номером."""
    button = KeyboardButton("Поделиться номером телефона", request_contact=True)
    keyboard = ReplyKeyboardMarkup([[button]], resize_keyboard=True, one_time_keyboard=True)
    await update.message.reply_text(
        "Сначала поделись номером телефона для регистрации:",
        reply_markup=keyboard,
    )
    return ASK_PHONE


# --- Обработка заказа ---

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    telegram_id = str(update.message.from_user.id)

    # проверяем регистрацию
    db = SessionLocal()
    try:
        customer = crud.get_customer_by_telegram_id(db, telegram_id)
    finally:
        db.close()

    if not customer:
        button = KeyboardButton("Поделиться номером телефона", request_contact=True)
        keyboard = ReplyKeyboardMarkup([[button]], resize_keyboard=True, one_time_keyboard=True)
        await update.message.reply_text(
            "Сначала зарегистрируйся — нажми /start",
            reply_markup=keyboard,
        )
        return

    user_text = update.message.text

    # история разговора хранится в памяти бота (сбрасывается при перезапуске)
    if "history" not in context.user_data:
        context.user_data["history"] = []
    history = context.user_data["history"]

    try:
        async with httpx.AsyncClient() as client:
            # загружаем каталог
            catalog_response = await client.get(f"{API_URL}/admin/products")
            all_products = catalog_response.json()
            catalog = [p for p in all_products if p["is_available"]]

            if not catalog:
                await update.message.reply_text("Каталог товаров пока пуст. Обратитесь к администратору.")
                return

            # AI определяет намерение и отвечает
            result = chat_with_agent(user_text, catalog, history)

            if result["type"] == "message":
                # сохраняем в историю и отвечаем
                history.append({"role": "user", "content": user_text})
                history.append({"role": "assistant", "content": result["text"]})
                await update.message.reply_text(result["text"])
                return

            items = result["items"]
            not_found = result["not_found"]

            if not items:
                msg = "Не нашёл в каталоге ни одного из запрошенных товаров."
                if not_found:
                    msg += f"\n\nНе найдено: {', '.join(not_found)}"
                msg += "\n\nДоступные товары:\n" + "\n".join(
                    f"• {p['name']} — {p['price']:,.0f} ₸" for p in catalog
                )
                await update.message.reply_text(msg)
                return

            # создаём заказ
            order_payload = {
                "customer_name": customer.name,
                "telegram_id": telegram_id,
                "items": [
                    {"product_name": i["product_name"], "quantity": i["quantity"], "price": i["price"]}
                    for i in items
                ],
            }
            response = await client.post(f"{API_URL}/orders", json=order_payload)
            order = response.json()

            # статус → waiting_payment
            await client.patch(
                f"{API_URL}/orders/{order['id']}/status",
                params={"status": "waiting_payment"},
            )

    except httpx.ConnectError:
        await update.message.reply_text(
            "Сервер недоступен. Убедитесь что запущен:\n"
            "<code>venv/bin/uvicorn main:app --port 8000</code>",
            parse_mode="HTML",
        )
        return
    except Exception as e:
        await update.message.reply_text(f"Ошибка: {e}")
        return

    payment_link = generate_payment_link(order["id"], order["total_price"])

    # сохраняем в историю
    order_summary = ", ".join(f"{i['product_name']} × {i['quantity']}" for i in items)
    history.append({"role": "user", "content": user_text})
    history.append({"role": "assistant", "content": f"Оформил заказ #{order['id']}: {order_summary} на {order['total_price']:,.0f} ₸"})

    # формируем сообщение
    lines = [f"<b>Заказ #{order['id']} принят!</b>\n"]
    lines.append(f"Покупатель: {customer.name} ({customer.phone})\n")
    for item in order["items"]:
        lines.append(f"• {item['product_name']} × {item['quantity']} = {item['quantity'] * item['price']:,.0f} ₸")
    if not_found:
        lines.append(f"\n⚠️ Не найдено в каталоге: {', '.join(not_found)}")
    lines.append(f"\n<b>Итого: {order['total_price']:,.0f} ₸</b>")

    # кнопка "Оплатить" через callback — работает с localhost
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("💳 Оплатить", callback_data=f"pay_{order['id']}")
    ]])

    await update.message.reply_text("\n".join(lines), parse_mode="HTML", reply_markup=keyboard)


# --- Callback: нажатие кнопки "Оплатить" ---

async def handle_pay_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    order_id = int(query.data.split("_")[1])

    db = SessionLocal()
    try:
        order = crud.get_order(db, order_id)
        total_price = order.total_price
    finally:
        db.close()

    payment_link = generate_payment_link(order_id, total_price)

    # заменяем callback-кнопку на URL-кнопку с публичной ссылкой
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("💳 Перейти к оплате", url=payment_link)
    ]])
    await query.edit_message_reply_markup(reply_markup=keyboard)


# --- Запуск бота ---

def run_bot():
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()

    # ConversationHandler для регистрации
    conv = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            ASK_PHONE: [
                MessageHandler(filters.CONTACT, receive_phone),
                MessageHandler(filters.TEXT & ~filters.COMMAND, not_registered),
            ],
        },
        fallbacks=[CommandHandler("start", start)],
    )

    app.add_handler(conv)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.add_handler(CallbackQueryHandler(handle_pay_callback, pattern=r"^pay_\d+$"))

    print("Бот запущен. Нажми Ctrl+C для остановки.")
    app.run_polling()


if __name__ == "__main__":
    run_bot()
