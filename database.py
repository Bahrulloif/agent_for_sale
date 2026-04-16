# импортируем create_engine — он создаёт подключение к базе данных
from sqlalchemy import create_engine

# импортируем sessionmaker — создаёт сессии для работы с БД
from sqlalchemy.orm import sessionmaker

# импортируем declarative_base — нужен для создания моделей таблиц
from sqlalchemy.ext.declarative import declarative_base


# создаём строку подключения к базе
# sqlite:/// — означает что база будет локальным файлом
DATABASE_URL = "sqlite:///./orders.db"


# создаём engine — это объект подключения к базе данных
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False}  # нужно для SQLite
)


# создаём фабрику сессий
# autocommit=False — изменения не сохраняются автоматически
# autoflush=False — не отправляет изменения сразу в БД
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)


# Base — это родительский класс для всех моделей таблиц
Base = declarative_base()

