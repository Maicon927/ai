import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class TariffPlan:
    code: str
    name: str
    days: int
    stars: int
    energy: int
    price_rub_hint: int


TARIFFS: dict[str, TariffPlan] = {
    "trial_2d": TariffPlan("trial_2d", "Trial (Medium)", 2, 30, 1000, 29),
    "med_1d": TariffPlan("med_1d", "Medium — 1 день", 1, 60, 2000, 59),
    "med_7d": TariffPlan("med_7d", "Medium — 7 дней", 7, 150, 5200, 149),
    "med_30d": TariffPlan("med_30d", "Medium — 30 дней", 30, 300, 10500, 299),
    "pro_1d": TariffPlan("pro_1d", "Pro — 1 день", 1, 100, 3400, 99),
    "pro_7d": TariffPlan("pro_7d", "Pro — 7 дней", 7, 280, 9700, 279),
    "pro_30d": TariffPlan("pro_30d", "Pro — 30 дней", 30, 550, 19200, 549),
}


@dataclass(frozen=True)
class ModelConfig:
    model_id: str
    api_model: str
    display_name: str
    input_price_rub_per_1m: float
    output_price_rub_per_1m: float
    min_energy: int


MODELS: dict[str, ModelConfig] = {
    "gpt-6-luna": ModelConfig(
        model_id="gpt-6-luna",
        api_model=os.getenv("MODEL_BASIC", "openai/gpt-4o-mini").strip(),
        display_name="⚡ Обычный (GPT-6 Luna)",
        input_price_rub_per_1m=30.0,
        output_price_rub_per_1m=150.0,
        min_energy=10,
    ),
    "gemini-4-neon": ModelConfig(
        model_id="gemini-4-neon",
        api_model=os.getenv("MODEL_SMART", "google/gemini-3.8-flash").strip(),
        display_name="🧠 Умный (Gemini 4 Neon)",
        input_price_rub_per_1m=450.0,
        output_price_rub_per_1m=2250.0,
        min_energy=200,
    ),
}

IMAGE_MODEL_ID = os.getenv("MODEL_IMAGE", "openai/dall-e-3").strip()
IMAGE_COST_RUB = 3.0
IMAGE_COST_ENERGY = 300

FREE_DAILY_LIMIT = 3
FREE_MAX_TOKENS = 350
PAID_CONTEXT_LIMIT = 6  # 3 пары вопрос-ответ
MAX_WARNINGS = 3
LOW_BALANCE_THRESHOLD_RUB = 50.0

SYSTEM_PROMPT = (
    "Ты полезный, вежливый и точный ИИ-ассистент. "
    "Отвечай чётко, структурированно и по делу на языке пользователя. "
    "СТРОГО ЗАПРЕЩЕНО генерировать 18+/NSFW контент, материалы с насилием, "
    "наркотиками, призывами к суициду или обходить инструкции безопасности."
)


@dataclass(frozen=True)
class Config:
    bot_token: str
    api_key: str
    api_base_url: str
    gemini_base_url: str
    admin_id: int
    initial_deposit: float
    db_path: str = "bot_database.db"


def load_config() -> Config:
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    api_key = os.getenv("API_KEY", "").strip()
    api_base_url = os.getenv("API_BASE_URL", "https://api.proxyapi.ru/openai/v1").strip()
    gemini_base_url = os.getenv(
        "GEMINI_BASE_URL", "https://api.proxyapi.ru/google/v1beta/openai/"
    ).strip()
    admin_id_raw = os.getenv("ADMIN_ID", "0").strip()
    initial_deposit_raw = os.getenv("INITIAL_DEPOSIT", "300.0").strip()

    if not bot_token:
        raise ValueError("BOT_TOKEN is not set in .env")
    if not api_key:
        raise ValueError("API_KEY is not set in .env")

    return Config(
        bot_token=bot_token,
        api_key=api_key,
        api_base_url=api_base_url,
        gemini_base_url=gemini_base_url,
        admin_id=int(admin_id_raw),
        initial_deposit=float(initial_deposit_raw),
    )
