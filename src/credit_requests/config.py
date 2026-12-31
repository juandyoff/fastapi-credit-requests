from decimal import Decimal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: SecretStr
    jwt_secret: SecretStr = Field(min_length=32)
    analyst_limit: Decimal = Field(default=Decimal("20000"), gt=0)
    max_payment_to_income: Decimal = Field(default=Decimal("0.30"), gt=0, le=1)
    log_level: str = "INFO"
