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

    # IA (WhatsApp AI, Pharmacy AI). Sans clé : moteur de démonstration à règles, sans appel externe.
    ANTHROPIC_API_KEY: str | None = None
    AI_MODEL: str = "claude-opus-5-5"
    AI_EFFORT: str = "low"            # conversations courtes : low suffit ; monter à medium si besoin

    # WhatsApp Business. Meta Cloud API : jeton d'accès, secret de l'app (signature des webhooks),
    # jeton de vérification choisi lors de l'abonnement au webhook.
    WHATSAPP_VERIFY_TOKEN: str | None = None
    WHATSAPP_APP_SECRET: str | None = None
    WHATSAPP_ACCESS_TOKEN: str | None = None
    WHATSAPP_GRAPH_URL: str = "https://graph.facebook.com/v23.0"
    # Modèle WhatsApp approuvé (en-tête document) pour envoyer les rapports planifiés hors fenêtre de 24 h.
    WHATSAPP_REPORT_TEMPLATE: str | None = None
    WHATSAPP_REPORT_TEMPLATE_LANG: str = "fr"
    # Modèle WhatsApp approuvé (une variable {{1}} dans le corps) pour les alertes hors fenêtre de 24 h.
    WHATSAPP_ALERT_TEMPLATE: str | None = None

    # Rapports planifiés. Sans SMTP_HOST, les envois e-mail sont simulés (statut « démo »).
    SCHEDULER_ENABLED: bool = True    # boucle intégrée à l'API ; mettre false si un cron lance scripts.run_due_reports
    SCHEDULER_INTERVAL_SECONDS: int = 60
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_FROM: str = "NEURYNEX Pharmacy <rapports@neurynex.local>"
    SMTP_STARTTLS: bool = True
    SMTP_SSL: bool = False

    # Paiements mobiles à la caisse. Sans identifiants marchands : mode démonstration (aucun appel externe).
    # MonCash (Digicel) : client_id et secret du portail business, MONCASH_MODE = sandbox | live.
    MONCASH_CLIENT_ID: str | None = None
    MONCASH_CLIENT_SECRET: str | None = None
    MONCASH_MODE: str = "sandbox"
    # NatCash (Natcom) : identifiants fournis par Natcom à la signature du contrat marchand.
    NATCASH_PARTNER_CODE: str | None = None
    NATCASH_PRIVATE_KEY: str | None = None
    NATCASH_FUNCTION_CODE: str | None = None
    NATCASH_USERNAME: str | None = None
    NATCASH_PASSWORD: str | None = None
    NATCASH_MODE: str = "sandbox"
    # Adresse publique de l'API (retour NatCash, page de retour MonCash), ex. https://api.mapharmacie.ht
    PUBLIC_API_URL: str | None = None
    MOBILE_PAYMENT_TIMEOUT_MINUTES: int = 10


settings = Settings()
