import math
from typing import Any
from openai import AsyncOpenAI

from config import (
    IMAGE_COST_ENERGY,
    IMAGE_COST_RUB,
    IMAGE_MODEL_ID,
    MODELS,
    SYSTEM_PROMPT,
)


class AIService:
    def __init__(
        self, api_key: str, base_url: str, gemini_base_url: str | None = None
    ) -> None:
        self.client = AsyncOpenAI(api_key=api_key, base_url=base_url)
        self.gemini_client = AsyncOpenAI(
            api_key=api_key, base_url=gemini_base_url or base_url
        )

    def _get_client(self, model_id: str) -> AsyncOpenAI:
        if model_id == "gemini-4-neon":
            return self.gemini_client
        return self.client

    @staticmethod
    def calculate_cost(
        model_id: str, prompt_tokens: int, completion_tokens: int
    ) -> tuple[float, int]:
        model_cfg = MODELS[model_id]
        cost_rub = (prompt_tokens / 1_000_000 * model_cfg.input_price_rub_per_1m) + (
            completion_tokens / 1_000_000 * model_cfg.output_price_rub_per_1m
        )
        spent_energy = max(1, math.ceil(cost_rub * 100))
        return cost_rub, spent_energy

    async def generate_text(
        self,
        model_id: str,
        history: list[dict[str, str]],
        user_text: str,
        max_tokens: int | None = None,
    ) -> tuple[str, int, int, float, int]:
        messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        messages.extend(history)
        messages.append({"role": "user", "content": user_text})

        api_model = MODELS[model_id].api_model
        kwargs: dict[str, Any] = {
            "model": api_model,
            "messages": messages,
        }
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens

        response = await self._get_client(model_id).chat.completions.create(**kwargs)
        reply_text = response.choices[0].message.content or ""

        usage = response.usage
        prompt_tokens = usage.prompt_tokens if usage else 0
        completion_tokens = usage.completion_tokens if usage else 0
        cost_rub, spent_energy = self.calculate_cost(
            model_id, prompt_tokens, completion_tokens
        )
        return reply_text, prompt_tokens, completion_tokens, cost_rub, spent_energy

    async def generate_vision(
        self,
        image_base64: str,
        caption: str,
        history: list[dict[str, str]],
    ) -> tuple[str, int, int, float, int]:
        model_id = "gemini-4-neon"
        messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        messages.extend(history)
        messages.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": caption or "Опиши изображение и помоги с задачей."},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"},
                    },
                ],
            }
        )

        response = await self._get_client(model_id).chat.completions.create(
            model=MODELS[model_id].api_model,
            messages=messages,
        )
        reply_text = response.choices[0].message.content or ""

        usage = response.usage
        prompt_tokens = usage.prompt_tokens if usage else 0
        completion_tokens = usage.completion_tokens if usage else 0
        cost_rub, spent_energy = self.calculate_cost(
            model_id, prompt_tokens, completion_tokens
        )
        return reply_text, prompt_tokens, completion_tokens, cost_rub, spent_energy

    async def generate_image(self, prompt: str) -> tuple[str | None, str | None, float, int]:
        """
        Возвращает (image_url, b64_json, cost_rub, spent_energy).
        """
        response = await self.client.images.generate(
            model=IMAGE_MODEL_ID,
            prompt=prompt,
            n=1,
            size="1024x1024",
        )
        data = response.data[0]
        return data.url, getattr(data, "b64_json", None), IMAGE_COST_RUB, IMAGE_COST_ENERGY
