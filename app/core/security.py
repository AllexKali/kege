from datetime import datetime, timedelta, timezone
import secrets
import string
from jose import jwt
from passlib.context import CryptContext
from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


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