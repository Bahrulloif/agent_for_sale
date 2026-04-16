from sqlalchemy.orm import Session
from sqlalchemy import func
from models import Order, OrderItem, Product, Customer
import schemas


# --- Покупатели ---

def get_customer_by_telegram_id(db: Session, telegram_id: str) -> Customer | None:
    return db.query(Customer).filter(Customer.telegram_id == telegram_id).first()


def create_customer(db: Session, telegram_id: str, chat_id: str, name: str, phone: str) -> Customer:
    customer = Customer(telegram_id=telegram_id, chat_id=chat_id, name=name, phone=phone)
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return customer


def update_customer_phone(db: Session, telegram_id: str, phone: str) -> Customer | None:
    customer = get_customer_by_telegram_id(db, telegram_id)
    if customer is None:
        return None
    customer.phone = phone
    db.commit()
    db.refresh(customer)
    return customer


# --- Продукты ---

def create_product(db: Session, product: schemas.ProductCreate) -> Product:
    db_product = Product(**product.model_dump())
    db.add(db_product)
    db.commit()
    db.refresh(db_product)
    return db_product


def get_products(db: Session) -> list[Product]:
    return db.query(Product).filter(Product.is_available == True, Product.stock > 0).all()


def get_all_products(db: Session) -> list[Product]:
    return db.query(Product).all()


def get_product(db: Session, product_id: int) -> Product | None:
    return db.query(Product).filter(Product.id == product_id).first()


def get_product_by_name(db: Session, name: str) -> Product | None:
    # ищем без фильтра по is_available — нужно для списания/возврата любого товара
    return db.query(Product).filter(Product.name == name).first()


def update_product(db: Session, product_id: int, data: schemas.ProductUpdate) -> Product | None:
    db_product = get_product(db, product_id)
    if db_product is None:
        return None
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(db_product, field, value)
    db.commit()
    db.refresh(db_product)
    return db_product


def delete_product(db: Session, product_id: int) -> bool:
    db_product = get_product(db, product_id)
    if db_product is None:
        return False
    db.delete(db_product)
    db.commit()
    return True


def create_order(db: Session, order: schemas.OrderCreate) -> Order:
    total_price = sum(item.quantity * item.price for item in order.items)

    db_order = Order(
        customer_name=order.customer_name,
        telegram_id=order.telegram_id,
        total_price=total_price,
        status="created",
    )
    db.add(db_order)
    db.flush()

    for item in order.items:
        db_item = OrderItem(
            order_id=db_order.id,
            product_name=item.product_name,
            quantity=item.quantity,
            price=item.price,
        )
        db.add(db_item)

        # списываем остаток со склада
        db_product = get_product_by_name(db, item.product_name)
        if db_product and db_product.stock >= item.quantity:
            db_product.stock -= item.quantity
            # если закончился — скрываем от бота
            if db_product.stock == 0:
                db_product.is_available = False

    db.commit()
    db.refresh(db_order)
    return db_order


def cancel_order(db: Session, order_id: int) -> Order | None:
    db_order = get_order(db, order_id)
    if db_order is None or db_order.status == "cancelled":
        return None

    # возвращаем товары на склад
    for item in db_order.items:
        db_product = get_product_by_name(db, item.product_name)
        if db_product:
            db_product.stock += item.quantity
            # восстанавливаем видимость если был скрыт из-за нулевого остатка
            if not db_product.is_available:
                db_product.is_available = True

    db_order.status = "cancelled"
    db.commit()
    db.refresh(db_order)
    return db_order


def get_order(db: Session, order_id: int) -> Order | None:
    return db.query(Order).filter(Order.id == order_id).first()


def get_orders(db: Session, skip: int = 0, limit: int = 100) -> list[Order]:
    return db.query(Order).offset(skip).limit(limit).all()


def update_order_status(db: Session, order_id: int, status: str) -> Order | None:
    db_order = get_order(db, order_id)
    if db_order is None:
        return None
    db_order.status = status
    db.commit()
    db.refresh(db_order)
    return db_order


# --- Аналитика ---

def get_stats(db: Session) -> dict:
    # выручка по оплаченным заказам
    revenue = db.query(func.sum(Order.total_price)).filter(Order.status == "paid").scalar() or 0

    # количество заказов по статусам
    orders_by_status = dict(
        db.query(Order.status, func.count(Order.id))
        .group_by(Order.status)
        .all()
    )

    # продажи по товарам (только из оплаченных заказов)
    sales_by_product = (
        db.query(
            OrderItem.product_name,
            func.sum(OrderItem.quantity).label("total_qty"),
            func.sum(OrderItem.quantity * OrderItem.price).label("total_revenue"),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .filter(Order.status == "paid")
        .group_by(OrderItem.product_name)
        .order_by(func.sum(OrderItem.quantity).desc())
        .all()
    )

    # остатки товаров
    stock = db.query(Product).order_by(Product.stock.asc()).all()

    return {
        "revenue": revenue,
        "orders_by_status": orders_by_status,
        "sales_by_product": sales_by_product,
        "stock": stock,
    }
