import os
from dotenv import load_dotenv

load_dotenv()

# базовый URL сервера — для прода заменить на публичный адрес
BASE_URL = os.getenv("BASE_URL", "http://localhost:8000")


def generate_payment_link(order_id: int, amount: float) -> str:
    """
    Генерирует ссылку на мок-страницу оплаты.
    В проде заменяется на реальный Kaspi Pay после регистрации мерчанта.
    """
    return f"{BASE_URL}/pay/{order_id}?amount={amount:.0f}"
