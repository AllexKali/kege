from datetime import datetime, timedelta, timezone
import asyncio
import os
import secrets
import string
from concurrent.futures import ThreadPoolExecutor

from jose import jwt
from passlib.context import CryptContext

from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


# bcrypt — CPU-bound (≈0.25 с на хеш). Вызов синхронной функции прямо в
# async-эндпоинте блокирует event loop воркера: одновременный вход целого
# класса (30 учеников за одним NAT) на несколько секунд останавливает API,
# и остальные запросы (в том числе сохранение ответов) падают по таймауту.
#
# Отдельный пул (а не общий threadpool Starlette) нужен по двум причинам:
#   * вход класса не выедает потоки, которые нужны файловым операциям;
#   * число одновременно работающих bcrypt ограничено ядрами, иначе 30
#     потоков конкурируют за CPU и event loop всё равно получает большие
#     паузы (проверено: при 30 потоках пауза ~0.8 с, при пуле — ~0.02 с).
_PASSWORD_WORKERS = max(2, min(4, os.cpu_count() or 2))
_password_executor = ThreadPoolExecutor(
    max_workers=_PASSWORD_WORKERS,
    thread_name_prefix="kege-password",
)


async def _run_password_task(func, *args):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_password_executor, func, *args)


async def verify_password_async(plain_password: str, hashed_password: str) -> bool:
    return await _run_password_task(verify_password, plain_password, hashed_password)


async def get_password_hash_async(password: str) -> str:
    return await _run_password_task(get_password_hash, password)


def generate_password(
    length: int = 10,
    digits: bool = True,
    lowercase: bool = True,
    uppercase: bool = True,
    symbols: bool = False,
) -> str:
    """
    Генерирует пароль по выбранным критериям (наборы символов и длина).

    Гарантирует хотя бы один символ из каждого выбранного набора.
    Использует криптостойкий генератор `secrets`.
    """
    pools = []
    if lowercase:
        pools.append(string.ascii_lowercase)
    if uppercase:
        pools.append(string.ascii_uppercase)
    if digits:
        pools.append(string.digits)
    if symbols:
        pools.append("!@#$%^&*()-_=+")
    if not pools:
        pools = [string.ascii_lowercase]

    length = max(int(length), len(pools))

    chars = [secrets.choice(pool) for pool in pools]
    alphabet = "".join(pools)
    while len(chars) < length:
        chars.append(secrets.choice(alphabet))

    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)

def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt