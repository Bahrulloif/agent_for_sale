from fastapi import FastAPI, Depends, HTTPException, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.middleware.base import BaseHTTPMiddleware
from sqlalchemy.orm import Session
import httpx

from database import SessionLocal, engine, Base
from config import TELEGRAM_BOT_TOKEN
import schemas
import crud


# создаём таблицы в базе (если их нет)
Base.metadata.create_all(bind=engine)

app = FastAPI()


class NgrokHeaderMiddleware(BaseHTTPMiddleware):
    """Добавляет заголовок, чтобы ngrok не показывал страницу предупреждения."""
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["ngrok-skip-browser-warning"] = "1"
        return response

app.add_middleware(NgrokHeaderMiddleware)


# зависимость — открывает сессию на запрос и закрывает после
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.post("/orders", response_model=schemas.OrderResponse)
def create_order(order: schemas.OrderCreate, db: Session = Depends(get_db)):
    return crud.create_order(db, order)


@app.get("/orders", response_model=list[schemas.OrderResponse])
def get_orders(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    return crud.get_orders(db, skip=skip, limit=limit)


@app.get("/orders/{order_id}", response_model=schemas.OrderResponse)
def get_order(order_id: int, db: Session = Depends(get_db)):
    db_order = crud.get_order(db, order_id)
    if db_order is None:
        raise HTTPException(status_code=404, detail="Заказ не найден")
    return db_order


@app.patch("/orders/{order_id}/status", response_model=schemas.OrderResponse)
def update_status(order_id: int, status: str, db: Session = Depends(get_db)):
    db_order = crud.update_order_status(db, order_id, status)
    if db_order is None:
        raise HTTPException(status_code=404, detail="Заказ не найден")
    return db_order


@app.post("/orders/{order_id}/cancel", response_model=schemas.OrderResponse)
def cancel_order(order_id: int, db: Session = Depends(get_db)):
    db_order = crud.cancel_order(db, order_id)
    if db_order is None:
        raise HTTPException(status_code=404, detail="Заказ не найден или уже отменён")
    return db_order


@app.get("/pay/{order_id}", response_class=HTMLResponse)
def payment_page(order_id: int, amount: float = 0, db: Session = Depends(get_db)):
    db_order = crud.get_order(db, order_id)
    if db_order is None:
        raise HTTPException(status_code=404, detail="Заказ не найден")

    items_html = "".join(
        f"<tr><td>{item.product_name}</td><td>{item.quantity}</td>"
        f"<td>{item.quantity * item.price:,.0f} ₸</td></tr>"
        for item in db_order.items
    )

    return f"""
    <!DOCTYPE html>
    <html lang="ru">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Оплата заказа #{order_id}</title>
        <style>
            * {{ box-sizing: border-box; margin: 0; padding: 0; }}
            body {{ font-family: -apple-system, sans-serif; background: #f5f5f5; display: flex; justify-content: center; align-items: center; min-height: 100vh; }}
            .card {{ background: white; border-radius: 16px; padding: 32px; width: 100%; max-width: 420px; box-shadow: 0 4px 24px rgba(0,0,0,0.08); }}
            .logo {{ display: flex; align-items: center; gap: 10px; margin-bottom: 24px; }}
            .logo-icon {{ width: 40px; height: 40px; background: #f14635; border-radius: 10px; display: flex; align-items: center; justify-content: center; color: white; font-weight: bold; font-size: 18px; }}
            .logo-text {{ font-size: 22px; font-weight: 700; color: #f14635; }}
            h2 {{ font-size: 18px; color: #333; margin-bottom: 20px; }}
            table {{ width: 100%; border-collapse: collapse; margin-bottom: 20px; }}
            th {{ text-align: left; padding: 8px 0; font-size: 13px; color: #999; border-bottom: 1px solid #eee; }}
            td {{ padding: 10px 0; font-size: 15px; border-bottom: 1px solid #f5f5f5; }}
            .total {{ display: flex; justify-content: space-between; font-size: 18px; font-weight: 700; margin: 20px 0 28px; padding-top: 12px; border-top: 2px solid #eee; }}
            .btn {{ width: 100%; padding: 16px; background: #f14635; color: white; border: none; border-radius: 12px; font-size: 17px; font-weight: 600; cursor: pointer; transition: background 0.2s; }}
            .btn:hover {{ background: #d63a2a; }}
            .order-id {{ font-size: 13px; color: #999; text-align: center; margin-top: 16px; }}
        </style>
    </head>
    <body>
        <div class="card">
            <div class="logo">
                <div class="logo-icon">K</div>
                <span class="logo-text">Kaspi Pay</span>
            </div>
            <h2>Заказ для {db_order.customer_name}</h2>
            <table>
                <thead><tr><th>Товар</th><th>Кол-во</th><th>Сумма</th></tr></thead>
                <tbody>{items_html}</tbody>
            </table>
            <div class="total">
                <span>Итого</span>
                <span>{db_order.total_price:,.0f} ₸</span>
            </div>
            <form method="POST" action="/pay/{order_id}/confirm">
                <button class="btn" type="submit">Оплатить</button>
            </form>
            <p class="order-id">Заказ #{order_id}</p>
        </div>
    </body>
    </html>
    """


async def send_telegram_notification(chat_id: str, text: str):
    """Отправляет сообщение покупателю в Telegram."""
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    async with httpx.AsyncClient() as client:
        try:
            await client.post(url, json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"})
        except Exception:
            pass  # не прерываем оплату если уведомление не дошло


@app.post("/pay/{order_id}/confirm", response_class=HTMLResponse)
async def payment_confirm(order_id: int, db: Session = Depends(get_db)):
    db_order = crud.update_order_status(db, order_id, "paid")
    if db_order is None:
        raise HTTPException(status_code=404, detail="Заказ не найден")

    # отправляем уведомление покупателю в Telegram
    customer = crud.get_customer_by_telegram_id(db, db_order.telegram_id)
    if customer and customer.chat_id:
        items_text = "\n".join(
            f"• {item.product_name} × {item.quantity} = {item.quantity * item.price:,.0f} ₸"
            for item in db_order.items
        )
        message = (
            f"✅ <b>Оплата прошла успешно!</b>\n\n"
            f"Заказ #{order_id}\n"
            f"{items_text}\n\n"
            f"<b>Итого: {db_order.total_price:,.0f} ₸</b>\n\n"
            f"Мы свяжемся с вами по номеру {customer.phone}"
        )
        await send_telegram_notification(customer.chat_id, message)

    return f"""
    <!DOCTYPE html>
    <html lang="ru">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Оплата прошла успешно</title>
        <style>
            * {{ box-sizing: border-box; margin: 0; padding: 0; }}
            body {{ font-family: -apple-system, sans-serif; background: #f5f5f5; display: flex; justify-content: center; align-items: center; min-height: 100vh; }}
            .card {{ background: white; border-radius: 16px; padding: 40px 32px; width: 100%; max-width: 420px; box-shadow: 0 4px 24px rgba(0,0,0,0.08); text-align: center; }}
            .check {{ font-size: 64px; margin-bottom: 16px; }}
            h2 {{ font-size: 22px; font-weight: 700; color: #2d9e5f; margin-bottom: 10px; }}
            p {{ color: #666; font-size: 15px; line-height: 1.5; }}
            .amount {{ font-size: 28px; font-weight: 700; color: #333; margin: 20px 0; }}
            .order-id {{ font-size: 13px; color: #999; margin-top: 20px; }}
        </style>
    </head>
    <body>
        <div class="card">
            <div class="check">✅</div>
            <h2>Оплата прошла успешно!</h2>
            <p>Спасибо, {db_order.customer_name}!</p>
            <div class="amount">{db_order.total_price:,.0f} ₸</div>
            <p>Ваш заказ подтверждён и передан в обработку.</p>
            <p class="order-id">Заказ #{order_id}</p>
        </div>
    </body>
    </html>
    """


# --- Аналитика ---

@app.get("/admin/stats", response_class=HTMLResponse)
def stats_page(db: Session = Depends(get_db)):
    s = crud.get_stats(db)

    status_labels = {
        "created": ("Новые", "#3b82f6"),
        "waiting_payment": ("Ожидают оплаты", "#f59e0b"),
        "paid": ("Оплачены", "#10b981"),
        "cancelled": ("Отменены", "#ef4444"),
    }

    status_rows = ""
    for key, (label, color) in status_labels.items():
        count = s["orders_by_status"].get(key, 0)
        status_rows += f'<tr><td><span style="color:{color};font-weight:600">{label}</span></td><td>{count}</td></tr>'

    product_rows = ""
    for row in s["sales_by_product"]:
        product_rows += f"""
        <tr>
            <td>{row.product_name}</td>
            <td>{row.total_qty}</td>
            <td>{row.total_revenue:,.0f} ₸</td>
        </tr>"""
    if not product_rows:
        product_rows = '<tr><td colspan="3" style="text-align:center;color:#999;padding:20px">Оплаченных заказов пока нет</td></tr>'

    stock_rows = ""
    for p in s["stock"]:
        color = "#dc2626" if p.stock == 0 else ("#d97706" if p.stock < 5 else "#10b981")
        stock_rows += f"""
        <tr>
            <td>{p.name}</td>
            <td style="font-weight:700;color:{color}">{p.stock}</td>
            <td>{p.price:,.0f} ₸</td>
        </tr>"""
    if not stock_rows:
        stock_rows = '<tr><td colspan="3" style="text-align:center;color:#999;padding:20px">Товаров нет</td></tr>'

    total_orders = sum(s["orders_by_status"].values())

    return f"""
    <!DOCTYPE html>
    <html lang="ru">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Аналитика</title>
        <style>
            * {{ box-sizing: border-box; margin: 0; padding: 0; }}
            body {{ font-family: -apple-system, sans-serif; background: #f5f5f5; padding: 32px; }}
            .nav {{ display: flex; gap: 16px; margin-bottom: 24px; }}
            .nav a {{ color: #2563eb; text-decoration: none; font-size: 14px; font-weight: 500; }}
            .nav a:hover {{ text-decoration: underline; }}
            h1 {{ font-size: 24px; margin-bottom: 24px; color: #333; }}
            .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 16px; margin-bottom: 24px; }}
            .metric {{ background: white; border-radius: 12px; padding: 20px 24px; box-shadow: 0 2px 8px rgba(0,0,0,0.06); }}
            .metric-label {{ font-size: 13px; color: #999; margin-bottom: 6px; }}
            .metric-value {{ font-size: 28px; font-weight: 700; color: #111; }}
            .metric-value.green {{ color: #10b981; }}
            .card {{ background: white; border-radius: 12px; padding: 24px; box-shadow: 0 2px 8px rgba(0,0,0,0.06); margin-bottom: 20px; }}
            h2 {{ font-size: 16px; color: #555; margin-bottom: 16px; }}
            table {{ width: 100%; border-collapse: collapse; }}
            th {{ text-align: left; padding: 8px 12px; font-size: 13px; color: #999; border-bottom: 2px solid #eee; }}
            td {{ padding: 12px; font-size: 14px; border-bottom: 1px solid #f5f5f5; }}
            tr:last-child td {{ border-bottom: none; }}
        </style>
    </head>
    <body>
        <div class="nav">
            <a href="/admin">← Каталог товаров</a>
        </div>

        <h1>Аналитика продаж</h1>

        <div class="grid">
            <div class="metric">
                <div class="metric-label">Выручка (оплачено)</div>
                <div class="metric-value green">{s['revenue']:,.0f} ₸</div>
            </div>
            <div class="metric">
                <div class="metric-label">Всего заказов</div>
                <div class="metric-value">{total_orders}</div>
            </div>
            <div class="metric">
                <div class="metric-label">Оплачено заказов</div>
                <div class="metric-value">{s['orders_by_status'].get('paid', 0)}</div>
            </div>
            <div class="metric">
                <div class="metric-label">Ожидают оплаты</div>
                <div class="metric-value">{s['orders_by_status'].get('waiting_payment', 0)}</div>
            </div>
        </div>

        <div class="card">
            <h2>Статусы заказов</h2>
            <table>
                <thead><tr><th>Статус</th><th>Кол-во</th></tr></thead>
                <tbody>{status_rows}</tbody>
            </table>
        </div>

        <div class="card">
            <h2>Продажи по товарам (оплаченные заказы)</h2>
            <table>
                <thead><tr><th>Товар</th><th>Продано шт.</th><th>Выручка</th></tr></thead>
                <tbody>{product_rows}</tbody>
            </table>
        </div>

        <div class="card">
            <h2>Остатки на складе</h2>
            <table>
                <thead><tr><th>Товар</th><th>Остаток</th><th>Цена</th></tr></thead>
                <tbody>{stock_rows}</tbody>
            </table>
        </div>
    </body>
    </html>
    """


# --- API каталога ---

@app.get("/admin/products", response_model=list[schemas.ProductResponse])
def list_products(db: Session = Depends(get_db)):
    return crud.get_all_products(db)


@app.post("/admin/products", response_model=schemas.ProductResponse)
def create_product(product: schemas.ProductCreate, db: Session = Depends(get_db)):
    return crud.create_product(db, product)


@app.patch("/admin/products/{product_id}", response_model=schemas.ProductResponse)
def update_product(product_id: int, data: schemas.ProductUpdate, db: Session = Depends(get_db)):
    db_product = crud.update_product(db, product_id, data)
    if db_product is None:
        raise HTTPException(status_code=404, detail="Товар не найден")
    return db_product


@app.delete("/admin/products/{product_id}")
def delete_product(product_id: int, db: Session = Depends(get_db)):
    if not crud.delete_product(db, product_id):
        raise HTTPException(status_code=404, detail="Товар не найден")
    return {"ok": True}


# --- HTML-страница админки ---

@app.get("/admin", response_class=HTMLResponse)
def admin_page(db: Session = Depends(get_db)):
    products = crud.get_all_products(db)

    rows = ""
    for p in products:
        status = "✅" if p.is_available else "❌"
        stock_color = "color:#dc2626" if p.stock == 0 else ("color:#d97706" if p.stock < 5 else "")
        rows += f"""
        <tr>
            <td>{p.id}</td>
            <td>{p.name}</td>
            <td>{p.price:,.0f} ₸</td>
            <td>{p.description}</td>
            <td>{p.warranty or '—'}</td>
            <td style="font-weight:600;{stock_color}">{p.stock}</td>
            <td>{status}</td>
            <td>
                <form method="POST" action="/admin/products/{p.id}/toggle" style="display:inline">
                    <button class="btn-sm {'btn-off' if p.is_available else 'btn-on'}">
                        {'Скрыть' if p.is_available else 'Показать'}
                    </button>
                </form>
                <a href="/admin/products/{p.id}/edit" class="btn-sm btn-edit">Изменить</a>
                <form method="POST" action="/admin/products/{p.id}/delete" style="display:inline">
                    <button class="btn-sm btn-del">Удалить</button>
                </form>
            </td>
        </tr>"""

    return f"""
    <!DOCTYPE html>
    <html lang="ru">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Админка — Каталог товаров</title>
        <style>
            * {{ box-sizing: border-box; margin: 0; padding: 0; }}
            body {{ font-family: -apple-system, sans-serif; background: #f5f5f5; padding: 32px; }}
            h1 {{ font-size: 24px; margin-bottom: 24px; color: #333; }}
            .card {{ background: white; border-radius: 12px; padding: 24px; box-shadow: 0 2px 12px rgba(0,0,0,0.07); margin-bottom: 24px; }}
            h2 {{ font-size: 16px; color: #555; margin-bottom: 16px; }}
            table {{ width: 100%; border-collapse: collapse; }}
            th {{ text-align: left; padding: 10px 12px; font-size: 13px; color: #999; border-bottom: 2px solid #eee; }}
            td {{ padding: 12px; font-size: 14px; border-bottom: 1px solid #f5f5f5; vertical-align: middle; }}
            tr:last-child td {{ border-bottom: none; }}
            .form-row {{ display: flex; gap: 12px; flex-wrap: wrap; }}
            input, textarea {{ padding: 10px 12px; border: 1px solid #ddd; border-radius: 8px; font-size: 14px; width: 100%; }}
            .form-group {{ display: flex; flex-direction: column; gap: 6px; flex: 1; min-width: 150px; }}
            label {{ font-size: 13px; color: #666; }}
            .btn {{ padding: 10px 20px; background: #2563eb; color: white; border: none; border-radius: 8px; font-size: 14px; font-weight: 600; cursor: pointer; }}
            .btn:hover {{ background: #1d4ed8; }}
            .btn-sm {{ padding: 5px 10px; border: none; border-radius: 6px; font-size: 12px; cursor: pointer; font-weight: 500; text-decoration: none; display: inline-block; }}
            .btn-off {{ background: #fef3c7; color: #92400e; }}
            .btn-on {{ background: #d1fae5; color: #065f46; }}
            .btn-del {{ background: #fee2e2; color: #991b1b; }}
            .btn-edit {{ background: #eff6ff; color: #1d4ed8; }}
        </style>
    </head>
    <body>
        <div class="nav" style="margin-bottom:16px">
            <a href="/admin/stats" style="color:#2563eb;text-decoration:none;font-size:14px;font-weight:500">📊 Аналитика продаж →</a>
        </div>
        <h1>Каталог товаров</h1>

        <div class="card">
            <h2>Добавить товар</h2>
            <form method="POST" action="/admin/products/add">
                <div class="form-row">
                    <div class="form-group">
                        <label>Название</label>
                        <input name="name" placeholder="Ноутбук" required>
                    </div>
                    <div class="form-group" style="max-width:140px">
                        <label>Цена (₸)</label>
                        <input name="price" type="number" placeholder="150000" required>
                    </div>
                    <div class="form-group" style="max-width:120px">
                        <label>Количество</label>
                        <input name="stock" type="number" placeholder="10" min="0" value="0" required>
                    </div>
                    <div class="form-group">
                        <label>Описание</label>
                        <input name="description" placeholder="Необязательно">
                    </div>
                    <div class="form-group" style="max-width:160px">
                        <label>Гарантия</label>
                        <input name="warranty" placeholder="12 месяцев">
                    </div>
                    <div class="form-group" style="justify-content:flex-end; min-width:auto">
                        <label>&nbsp;</label>
                        <button class="btn" type="submit">Добавить</button>
                    </div>
                </div>
            </form>
        </div>

        <div class="card">
            <h2>Товары в каталоге</h2>
            <table>
                <thead>
                    <tr><th>#</th><th>Название</th><th>Цена</th><th>Описание</th><th>Гарантия</th><th>Кол-во</th><th>Статус</th><th>Действия</th></tr>
                </thead>
                <tbody>
                    {rows if rows else '<tr><td colspan="6" style="text-align:center;color:#999;padding:24px">Товаров пока нет</td></tr>'}
                </tbody>
            </table>
        </div>
    </body>
    </html>
    """


@app.get("/admin/products/{product_id}/edit", response_class=HTMLResponse)
def admin_edit_page(product_id: int, db: Session = Depends(get_db)):
    p = crud.get_product(db, product_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Товар не найден")

    return f"""
    <!DOCTYPE html>
    <html lang="ru">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Редактировать товар</title>
        <style>
            * {{ box-sizing: border-box; margin: 0; padding: 0; }}
            body {{ font-family: -apple-system, sans-serif; background: #f5f5f5; display: flex; justify-content: center; padding: 40px 16px; }}
            .card {{ background: white; border-radius: 16px; padding: 32px; width: 100%; max-width: 480px; box-shadow: 0 4px 24px rgba(0,0,0,0.08); }}
            .back {{ font-size: 14px; color: #2563eb; text-decoration: none; display: inline-block; margin-bottom: 24px; }}
            .back:hover {{ text-decoration: underline; }}
            h1 {{ font-size: 20px; color: #111; margin-bottom: 24px; }}
            .form-group {{ display: flex; flex-direction: column; gap: 6px; margin-bottom: 16px; }}
            label {{ font-size: 13px; color: #555; font-weight: 500; }}
            input {{ padding: 10px 14px; border: 1px solid #ddd; border-radius: 8px; font-size: 15px; width: 100%; }}
            input:focus {{ outline: none; border-color: #2563eb; box-shadow: 0 0 0 3px rgba(37,99,235,0.1); }}
            .btn {{ width: 100%; padding: 13px; background: #2563eb; color: white; border: none; border-radius: 10px; font-size: 15px; font-weight: 600; cursor: pointer; margin-top: 8px; }}
            .btn:hover {{ background: #1d4ed8; }}
        </style>
    </head>
    <body>
        <div class="card">
            <a href="/admin" class="back">← Назад к каталогу</a>
            <h1>Редактировать товар</h1>
            <form method="POST" action="/admin/products/{p.id}/edit">
                <div class="form-group">
                    <label>Название</label>
                    <input name="name" value="{p.name}" required>
                </div>
                <div class="form-group">
                    <label>Цена (₸)</label>
                    <input name="price" type="number" value="{p.price}" required>
                </div>
                <div class="form-group">
                    <label>Количество</label>
                    <input name="stock" type="number" value="{p.stock}" min="0" required>
                </div>
                <div class="form-group">
                    <label>Описание</label>
                    <input name="description" value="{p.description or ''}">
                </div>
                <div class="form-group">
                    <label>Гарантия</label>
                    <input name="warranty" value="{p.warranty or ''}" placeholder="12 месяцев">
                </div>
                <button class="btn" type="submit">Сохранить</button>
            </form>
        </div>
    </body>
    </html>
    """


@app.post("/admin/products/{product_id}/edit")
def admin_edit_product(
    product_id: int,
    name: str = Form(...),
    price: float = Form(...),
    stock: int = Form(...),
    description: str = Form(""),
    warranty: str = Form(""),
    db: Session = Depends(get_db),
):
    crud.update_product(db, product_id, schemas.ProductUpdate(
        name=name,
        price=price,
        stock=stock,
        description=description,
        warranty=warranty,
        is_available=stock > 0,
    ))
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/products/add")
def admin_add_product(
    name: str = Form(...),
    price: float = Form(...),
    stock: int = Form(0),
    description: str = Form(""),
    warranty: str = Form(""),
    db: Session = Depends(get_db),
):
    crud.create_product(db, schemas.ProductCreate(name=name, price=price, stock=stock, description=description, warranty=warranty))
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/products/{product_id}/toggle")
def admin_toggle_product(product_id: int, db: Session = Depends(get_db)):
    p = crud.get_product(db, product_id)
    if p:
        crud.update_product(db, product_id, schemas.ProductUpdate(is_available=not p.is_available))
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/products/{product_id}/delete")
def admin_delete_product(product_id: int, db: Session = Depends(get_db)):
    crud.delete_product(db, product_id)
    return RedirectResponse("/admin", status_code=303)
