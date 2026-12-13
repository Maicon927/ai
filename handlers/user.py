import base64
import logging
from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)

from config import (
    Config,
    FREE_DAILY_LIMIT,
    FREE_MAX_TOKENS,
    IMAGE_COST_ENERGY,
    LOW_BALANCE_THRESHOLD_RUB,
    MAX_WARNINGS,
    MODELS,
    PAID_CONTEXT_LIMIT,
    TARIFFS,
)
from database import Database
from keyboards.inline import back_to_menu_kb, cancel_kb, invoice_kb, main_menu_kb, tariffs_kb
from moderation import is_prompt_safe
from services.ai_service import AIService

logger = logging.getLogger(__name__)
router = Router()


class UserStates(StatesGroup):
    waiting_image_prompt = State()


async def check_low_api_balance(bot: Bot, db: Database, config: Config) -> None:
    stats = await db.get_admin_stats(config.initial_deposit)
    remaining = stats["remaining_balance"]
    already_alerted = await db.get_setting("low_balance_alerted", "0")
    if remaining < LOW_BALANCE_THRESHOLD_RUB and already_alerted == "0":
        await db.set_setting("low_balance_alerted", "1")
        try:
            await bot.send_message(
                config.admin_id,
                f"⚠️ <b>Внимание! Низкий остаток API!</b>\n"
                f"Расчётный баланс: <b>{remaining:.2f} ₽</b> (ниже {LOW_BALANCE_THRESHOLD_RUB:.0f} ₽).\n"
                f"Пополните баланс шлюза.",
                parse_mode="HTML",
            )
        except Exception as e:
            logger.warning("Failed to notify admin about low balance: %s", e)


async def handle_moderation_fail(
    message: Message, db: Database, reason: str
) -> None:
    warnings, is_banned = await db.add_warning(message.from_user.id, MAX_WARNINGS)
    if is_banned:
        await message.answer(
            f"🚫 <b>Вы заблокированы</b> за многократные нарушения правил ({warnings}/{MAX_WARNINGS} страйков).\n"
            f"Причина: {reason}",
            parse_mode="HTML",
        )
    else:
        await message.answer(
            f"⚠️ <b>Запрос отклонён системой безопасности.</b>\n"
            f"Причина: {reason}\n"
            f"Энергия не списана. Предупреждений: <b>{warnings}/{MAX_WARNINGS}</b>.",
            parse_mode="HTML",
        )


def format_menu_text(user: dict) -> str:
    model_cfg = MODELS.get(user["selected_model"], MODELS["gpt-6-luna"])
    tariff_name = (
        TARIFFS[user["tariff"]].name
        if user["tariff"] in TARIFFS
        else "Free (3 сообщ./день)"
    )
    return (
        f"🤖 <b>Главное меню ИИ-бота</b>\n\n"
        f"📌 Тариф: <b>{tariff_name}</b>\n"
        f"⚡ Энергия: <b>{user['energy']} ⚡</b>\n"
        f"🧠 Текущая модель: <b>{model_cfg.display_name}</b>\n\n"
        f"Просто отправьте текст или фото с вопросом, либо выберите действие ниже:"
    )


@router.message(Command("start", "menu"))
async def cmd_start(
    message: Message, db: Database, state: FSMContext
) -> None:
    await state.clear()
    await db.get_or_create_user(
        message.from_user.id,
        message.from_user.username,
        message.from_user.full_name,
    )
    user = await db.check_and_reset_subscription(message.from_user.id)
    if user["is_banned"]:
        await message.answer("🚫 Ваш аккаунт заблокирован.")
        return

    await message.answer(
        format_menu_text(user),
        reply_markup=main_menu_kb(user["selected_model"]),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "menu:main")
async def cb_main_menu(
    callback: CallbackQuery, db: Database, state: FSMContext
) -> None:
    await state.clear()
    user = await db.check_and_reset_subscription(callback.from_user.id)
    await callback.message.edit_text(
        format_menu_text(user),
        reply_markup=main_menu_kb(user["selected_model"]),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("model:"))
async def cb_select_model(callback: CallbackQuery, db: Database) -> None:
    model_id = callback.data.split(":", 1)[1]
    if model_id not in MODELS:
        await callback.answer("Неизвестная модель.", show_alert=True)
        return

    user = await db.check_and_reset_subscription(callback.from_user.id)
    if model_id == "gemini-4-neon" and user["tariff"] == "free":
        await callback.answer(
            "🧠 Gemini 4 Neon доступна только на платных тарифах (Trial, Medium, Pro).",
            show_alert=True,
        )
        return

    await db.set_selected_model(callback.from_user.id, model_id)
    user["selected_model"] = model_id
    await callback.message.edit_text(
        format_menu_text(user),
        reply_markup=main_menu_kb(model_id),
        parse_mode="HTML",
    )
    await callback.answer(f"Выбрана модель: {MODELS[model_id].display_name}")


@router.callback_query(F.data == "menu:profile")
async def cb_profile(callback: CallbackQuery, db: Database) -> None:
    user = await db.check_and_reset_subscription(callback.from_user.id)
    tariff_name = (
        TARIFFS[user["tariff"]].name if user["tariff"] in TARIFFS else "Free"
    )
    expires_str = user["expires_at"][:10] if user["expires_at"] else "Бессрочно"
    text = (
        f"👤 <b>Ваш профиль</b>\n\n"
        f"🆔 ID: <code>{user['user_id']}</code>\n"
        f"📦 Тариф: <b>{tariff_name}</b>\n"
        f"⚡ Энергия: <b>{user['energy']} ⚡</b>\n"
        f"📅 Действует до: <b>{expires_str}</b>\n"
        f"💬 Бесплатных запросов сегодня: <b>{user['daily_free_count']}/{FREE_DAILY_LIMIT}</b>\n"
        f"⚠️ Предупреждения: <b>{user['warnings']}/{MAX_WARNINGS}</b>"
    )
    await callback.message.edit_text(
        text, reply_markup=back_to_menu_kb(), parse_mode="HTML"
    )
    await callback.answer()


@router.callback_query(F.data == "menu:tariffs")
async def cb_tariffs(callback: CallbackQuery) -> None:
    text = (
        "⭐ <b>Тарифы и пополнение Энергии</b>\n\n"
        "Оплата принимается в <b>Telegram Stars (⭐)</b>.\n"
        "Подписка действует указанный срок или до обнуления Энергии.\n\n"
        "Выберите подходящий тариф:"
    )
    await callback.message.edit_text(
        text, reply_markup=tariffs_kb(), parse_mode="HTML"
    )
    await callback.answer()


@router.callback_query(F.data.startswith("buy:"))
async def cb_buy_tariff(callback: CallbackQuery) -> None:
    tariff_code = callback.data.split(":", 1)[1]
    plan = TARIFFS.get(tariff_code)
    if not plan:
        await callback.answer("Тариф не найден.", show_alert=True)
        return

    await callback.message.answer_invoice(
        title=plan.name,
        description=f"Тариф {plan.name} на {plan.days} дн. + {plan.energy} ⚡ Энергии",
        payload=f"tariff:{plan.code}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=plan.name, amount=plan.stars)],
        reply_markup=invoice_kb(plan.stars),
    )
    await callback.answer()


@router.callback_query(F.data == "invoice:cancel")
async def cb_invoice_cancel(callback: CallbackQuery) -> None:
    await callback.message.delete()
    await callback.answer("Оплата отменена")


@router.pre_checkout_query()
async def process_pre_checkout(pre_checkout_query: PreCheckoutQuery) -> None:
    await pre_checkout_query.answer(ok=True)


@router.message(F.successful_payment)
async def process_successful_payment(
    message: Message, bot: Bot, db: Database, config: Config
) -> None:
    payment = message.successful_payment
    payload = payment.invoice_payload
    if not payload.startswith("tariff:"):
        return

    tariff_code = payload.split(":", 1)[1]
    plan = TARIFFS.get(tariff_code)
    if not plan:
        return

    await db.record_payment(
        user_id=message.from_user.id,
        tariff_code=plan.code,
        stars=payment.total_amount,
        energy_added=plan.energy,
        days=plan.days,
    )
    await message.answer(
        f"✅ <b>Оплата прошла успешно!</b>\n\n"
        f"Тариф: <b>{plan.name}</b>\n"
        f"Начислено: <b>+{plan.energy} ⚡</b>\n"
        f"Срок действия: <b>{plan.days} дн.</b>",
        parse_mode="HTML",
    )

    try:
        username = f"@{message.from_user.username}" if message.from_user.username else "без username"
        await bot.send_message(
            config.admin_id,
            f"💰 <b>Новая оплата в Stars!</b>\n"
            f"Юзер: <code>{message.from_user.id}</code> ({username})\n"
            f"Тариф: <b>{plan.name}</b>\n"
            f"Сумма: <b>{payment.total_amount} ⭐</b> (+{plan.energy} ⚡)",
            parse_mode="HTML",
        )
    except Exception as e:
        logger.warning("Failed to notify admin about payment: %s", e)


@router.callback_query(F.data == "action:clear_ctx")
async def cb_clear_context(callback: CallbackQuery, db: Database) -> None:
    await db.clear_messages(callback.from_user.id)
    await callback.answer("🗑 Контекст диалога очищен.", show_alert=True)


@router.callback_query(F.data == "action:gen_image")
async def cb_gen_image(
    callback: CallbackQuery, db: Database, state: FSMContext
) -> None:
    user = await db.check_and_reset_subscription(callback.from_user.id)
    if user["is_banned"]:
        await callback.answer("🚫 Ваш аккаунт заблокирован.", show_alert=True)
        return

    if user["tariff"] == "free":
        await callback.answer(
            "🎨 Генерация фото доступна только на платных тарифах.", show_alert=True
        )
        return

    if user["energy"] < IMAGE_COST_ENERGY:
        await callback.answer(
            f"⚡ Недостаточно энергии! Нужно минимум {IMAGE_COST_ENERGY} ⚡, у вас {user['energy']} ⚡.",
            show_alert=True,
        )
        return

    await state.set_state(UserStates.waiting_image_prompt)
    await callback.message.answer(
        "🎨 <b>Генерация изображения</b>\n"
        f"Стоимость: <b>{IMAGE_COST_ENERGY} ⚡</b>\n\n"
        "Опишите, что нужно нарисовать:",
        reply_markup=cancel_kb("menu:main"),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(UserStates.waiting_image_prompt, F.text)
async def process_image_prompt(
    message: Message,
    bot: Bot,
    db: Database,
    ai_service: AIService,
    config: Config,
    state: FSMContext,
) -> None:
    user = await db.check_and_reset_subscription(message.from_user.id)
    if user["is_banned"]:
        await state.clear()
        await message.answer("🚫 Ваш аккаунт заблокирован.")
        return

    if await db.is_maintenance_mode() and message.from_user.id != config.admin_id:
        await message.answer("🛠 Ведутся техработы. Генерация временно приостановлена.")
        return

    if user["tariff"] == "free" or user["energy"] < IMAGE_COST_ENERGY:
        await state.clear()
        await message.answer(
            f"⚡ Недостаточно энергии для генерации фото (нужно {IMAGE_COST_ENERGY} ⚡).",
            reply_markup=tariffs_kb(),
        )
        return

    is_safe, reason = await is_prompt_safe(ai_service.client, message.text)
    if not is_safe:
        await state.clear()
        await handle_moderation_fail(message, db, reason)
        return

    wait_msg = await message.answer("🎨 Генерирую изображение, подождите...")
    await state.clear()

    try:
        url, b64_json, cost_rub, spent_energy = await ai_service.generate_image(
            message.text
        )
    except Exception as e:
        logger.error("Image generation error: %s | body=%s", e, getattr(e, "body", None))
        await wait_msg.edit_text(
            "❌ Не удалось сгенерировать изображение (возможно, сработал фильтр безопасности или ошибка API). Энергия не списана."
        )
        return

    new_energy = await db.deduct_energy(message.from_user.id, spent_energy)
    await db.record_api_usage(
        user_id=message.from_user.id,
        model="flux-schnell",
        prompt_tokens=0,
        completion_tokens=0,
        cost_rub=cost_rub,
        spent_energy=spent_energy,
    )
    await check_low_api_balance(bot, db, config)

    await wait_msg.delete()
    caption = f"🎨 Готово! Списано: <b>{spent_energy} ⚡</b> | Остаток: <b>{new_energy} ⚡</b>"
    if url:
        await message.answer_photo(photo=url, caption=caption, parse_mode="HTML")
    elif b64_json:
        img_bytes = base64.b64decode(b64_json)
        await message.answer_photo(
            photo=BufferedInputFile(img_bytes, filename="image.png"),
            caption=caption,
            parse_mode="HTML",
        )


@router.message(F.photo)
async def process_vision_message(
    message: Message,
    bot: Bot,
    db: Database,
    ai_service: AIService,
    config: Config,
) -> None:
    await db.get_or_create_user(
        message.from_user.id,
        message.from_user.username,
        message.from_user.full_name,
    )
    user = await db.check_and_reset_subscription(message.from_user.id)
    if user["is_banned"]:
        await message.answer("🚫 Ваш аккаунт заблокирован.")
        return

    if await db.is_maintenance_mode() and message.from_user.id != config.admin_id:
        await message.answer("🛠 Ведутся техработы. Генерация временно приостановлена.")
        return

    if user["tariff"] == "free":
        await message.answer(
            "📷 Разбор фото и задач (Vision) доступен только на платных тарифах.",
            reply_markup=tariffs_kb(),
        )
        return

    min_energy = MODELS["gemini-4-neon"].min_energy
    if user["energy"] < min_energy:
        await message.answer(
            f"⚡ Недостаточно энергии для разбора фото (нужно минимум {min_energy} ⚡, у вас {user['energy']} ⚡).",
            reply_markup=tariffs_kb(),
        )
        return

    caption = message.caption or ""
    if caption:
        is_safe, reason = await is_prompt_safe(ai_service.client, caption)
        if not is_safe:
            await handle_moderation_fail(message, db, reason)
            return

    wait_msg = await message.answer("🔍 Анализирую изображение...")

    photo = message.photo[-1]
    file_info = await bot.get_file(photo.file_id)
    file_bytes = await bot.download_file(file_info.file_path)
    image_b64 = base64.b64encode(file_bytes.read()).decode("utf-8")

    history = await db.get_recent_messages(message.from_user.id, PAID_CONTEXT_LIMIT)

    try:
        reply_text, p_tok, c_tok, cost_rub, spent_energy = (
            await ai_service.generate_vision(image_b64, caption, history)
        )
    except Exception as e:
        logger.error("Vision API error: %s | body=%s", e, getattr(e, "body", None))
        await wait_msg.edit_text(
            "❌ Ошибка при обращении к модели или сработал фильтр безопасности. Энергия не списана."
        )
        return

    new_energy = await db.deduct_energy(message.from_user.id, spent_energy)
    await db.record_api_usage(
        user_id=message.from_user.id,
        model="gemini-4-neon",
        prompt_tokens=p_tok,
        completion_tokens=c_tok,
        cost_rub=cost_rub,
        spent_energy=spent_energy,
    )
    await db.save_message(message.from_user.id, "user", f"[Фото] {caption}")
    await db.save_message(message.from_user.id, "assistant", reply_text)
    await check_low_api_balance(bot, db, config)

    await wait_msg.edit_text(
        f"{reply_text}\n\n<i>⚡ -{spent_energy} | Остаток: {new_energy} ⚡</i>",
        parse_mode="HTML",
    )


@router.message(F.text)
async def process_text_message(
    message: Message,
    bot: Bot,
    db: Database,
    ai_service: AIService,
    config: Config,
) -> None:
    await db.get_or_create_user(
        message.from_user.id,
        message.from_user.username,
        message.from_user.full_name,
    )
    user = await db.check_and_reset_subscription(message.from_user.id)
    if user["is_banned"]:
        await message.answer("🚫 Ваш аккаунт заблокирован.")
        return

    if await db.is_maintenance_mode() and message.from_user.id != config.admin_id:
        await message.answer("🛠 Ведутся техработы. Генерация временно приостановлена.")
        return

    is_safe, reason = await is_prompt_safe(ai_service.client, message.text)
    if not is_safe:
        await handle_moderation_fail(message, db, reason)
        return

    is_free = user["tariff"] == "free"
    model_id = "gpt-6-luna" if is_free else user["selected_model"]
    model_cfg = MODELS.get(model_id, MODELS["gpt-6-luna"])

    if is_free:
        if user["daily_free_count"] >= FREE_DAILY_LIMIT:
            await message.answer(
                f"⏳ Вы исчерпали дневной лимит ({FREE_DAILY_LIMIT}/{FREE_DAILY_LIMIT}) бесплатных запросов.\n"
                "Оформите подписку для безлимитного доступа по Энергии!",
                reply_markup=tariffs_kb(),
            )
            return
        history: list[dict[str, str]] = []
        max_tokens = FREE_MAX_TOKENS
    else:
        if user["energy"] < model_cfg.min_energy:
            await message.answer(
                f"⚡ Недостаточно энергии для модели <b>{model_cfg.display_name}</b> "
                f"(нужно минимум {model_cfg.min_energy} ⚡, у вас {user['energy']} ⚡).\n"
                "Переключитесь на базовую модель или пополните тариф.",
                reply_markup=main_menu_kb(user["selected_model"]),
                parse_mode="HTML",
            )
            return
        history = await db.get_recent_messages(message.from_user.id, PAID_CONTEXT_LIMIT)
        max_tokens = None

    wait_msg = await message.answer("⏳ Думаю...")

    try:
        reply_text, p_tok, c_tok, cost_rub, spent_energy = (
            await ai_service.generate_text(
                model_id=model_id,
                history=history,
                user_text=message.text,
                max_tokens=max_tokens,
            )
        )
    except Exception as e:
        logger.error(
            "Chat API error (model=%s, api_model=%s, base_url=%s): %s | body=%s",
            model_id,
            MODELS[model_id].api_model,
            ai_service.client.base_url,
            e,
            getattr(e, "body", None),
        )
        await wait_msg.edit_text(
            "❌ Ошибка при обращении к API или запрос отклонён цензурой модели. Энергия не списана."
        )
        return

    if is_free:
        await db.increment_free_usage(message.from_user.id)
        await db.record_api_usage(
            user_id=message.from_user.id,
            model=model_id,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            cost_rub=cost_rub,
            spent_energy=0,
        )
        footer = f"\n\n<i>Free: {user['daily_free_count'] + 1}/{FREE_DAILY_LIMIT} сегодня</i>"
    else:
        new_energy = await db.deduct_energy(message.from_user.id, spent_energy)
        await db.record_api_usage(
            user_id=message.from_user.id,
            model=model_id,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            cost_rub=cost_rub,
            spent_energy=spent_energy,
        )
        await db.save_message(message.from_user.id, "user", message.text)
        await db.save_message(message.from_user.id, "assistant", reply_text)
        footer = f"\n\n<i>⚡ -{spent_energy} | Остаток: {new_energy} ⚡</i>"

    await check_low_api_balance(bot, db, config)
    await wait_msg.edit_text(f"{reply_text}{footer}", parse_mode="HTML")
