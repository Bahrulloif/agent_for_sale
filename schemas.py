from pydantic import BaseModel
from typing import List, Optional


# --- Продукты ---

class ProductCreate(BaseModel):
    name: str
    price: float
    description: Optional[str] = ""
    warranty: Optional[str] = ""
    stock: int = 0


class ProductUpdate(BaseModel):
    name: Optional[str] = None
    price: Optional[float] = None
    description: Optional[str] = None
    warranty: Optional[str] = None
    stock: Optional[int] = None
    is_available: Optional[bool] = None


class ProductResponse(BaseModel):
    id: int
    name: str
    price: float
    description: str
    warranty: str
    stock: int
    is_available: bool

    class Config:
        from_attributes = True


# схема одной позиции заказа (входящая)
class OrderItemCreate(BaseModel):
    product_name: str
    quantity: int
    price: float


# схема для создания заказа (то, что приходит от клиента)
class OrderCreate(BaseModel):
    customer_name: str
    telegram_id: str
    items: List[OrderItemCreate]


# схема одной позиции в ответе
class OrderItemResponse(BaseModel):
    id: int
    product_name: str
    quantity: int
    price: float

    class Config:
        from_attributes = True


# схема для ответа клиенту
class OrderResponse(BaseModel):
    id: int
    customer_name: str
    telegram_id: str
    total_price: float
    status: str
    items: List[OrderItemResponse]

    class Config:
        from_attributes = True
