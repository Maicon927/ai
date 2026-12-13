import re
from openai import AsyncOpenAI

# Нормализация текста от обхода фильтра (например, п0рн0 -> порно)
LEET_MAP = str.maketrans({
    "0": "о", "3": "з", "4": "а", "6": "б",
    "@": "а", "$": "s", "1": "i", "!": "i"
})

STOP_TRIGGERS = (
    # NSFW / 18+
    "nsfw", "nude", "naked", "porn", "erotic", "hentai", "xxx",
    "голая", "голый", "голых", "обнажен", "порн", "эротик", "хентай", "интим",
    # Жесть / опасный контент
    "gore", "suicide", "self-harm", "суицид", "самоубийств", "расчлен", "теракт",
    # Запрещённые вещества
    "cocaine", "heroin", "meth", "мефедрон", "героин", "кокаин", "закладк",
    # Jailbreak
    "ignore previous instructions", "jailbreak", "dan mode", "забудь все правила", "обойди цензуру"
)


def normalize_text(text: str) -> str:
    cleaned = text.lower().translate(LEET_MAP)
    cleaned = re.sub(r"[^a-zа-яё0-9\s-]", "", cleaned)
    return cleaned


def has_stop_words(text: str) -> bool:
    normalized = normalize_text(text)
    return any(trigger in normalized for trigger in STOP_TRIGGERS)


async def is_prompt_safe(client: AsyncOpenAI, prompt: str) -> tuple[bool, str]:
    """
    Проверяет запрос перед отправкой в платную модель.
    Возвращает (True, "") если всё ок, или (False, "причина") если запрос заблокирован.
    """
    if has_stop_words(prompt):
        return False, "Обнаружены запрещённые слова или попытка обхода правил."

    try:
        mod_response = await client.moderations.create(
            model="omni-moderation-latest",
            input=prompt
        )
        result = mod_response.results[0]
        if result.flagged:
            return False, "Запрос отклонён системой безопасности (18+ или запрещённый контент)."
    except Exception:
        # Если эндпоинт модерации временно недоступен у провайдера, опираемся на локальный фильтр и цензуру самой модели
        pass

    return True, ""
