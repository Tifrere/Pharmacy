from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    APP_NAME: str = "NEURYNEX Pharmacy API"
    ENV: str = "dev"

    DATABASE_URL: str = "postgresql+psycopg://neurynex:neurynex_dev@db:5432/neurynex_pharmacy"
    REDIS_URL: str = "redis://redis:6379/0"

    JWT_SECRET: str = "change-me-in-prod"
    JWT_ALG: str = "HS256"
    ACCESS_TOKEN_MINUTES: int = 30
    REFRESH_TOKEN_DAYS: int = 14

    CORS_ORIGINS: list[str] = ["http://localhost:3000"]

    # Tableau de bord : fuseau de la pharmacie (Haïti) et devise de base
    PHARMACY_TIMEZONE: str = "America/Port-au-Prince"
    BASE_CURRENCY: str = "HTG"
    # Taux utilisé tant qu'aucun taux du jour n'a été saisi (1 USD = N HTG)
    DEFAULT_HTG_PER_USD: float = 131.0


settings = Settings()
