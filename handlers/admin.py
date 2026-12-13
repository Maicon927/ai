import asyncio
import logging
from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from config import Config, TARIFFS
from database import Database
from keyboards.inline import admin_menu_kb, cancel_kb
from services.ai_service import AIService

logger = logging.getLogger(__name__)
router = Router()


class AdminStates(StatesGroup):
    waiting_grant = State()
    waiting_ban = State()
    waiting_broadcast = State()


def is_admin(user_id: int, config: Config) -> bool:
    return user_id == config.admin_id


async def build_admin_text(db: Database, config: Config) -> str:
    stats = await db.get_admin_stats(config.initial_deposit)
    maint = await db.is_maintenance_mode()
    maint_str = "🔴 ВКЛ (Пауза API)" if maint else "🟢 ВЫКЛ"

    top_lines = "\n".join(
        f"  • <code>{u['user_id']}</code>: {u['reqs']} запр."
        for u in stats["top_users"]
    ) or "  • Нет данных"

    return (
        f"🛠 <b>Админ-панель</b>\n\n"
        f"💳 <b>Финансы API:</b>\n"
        f"• Депозит старт: <b>{config.initial_deposit:.2f} ₽</b>\n"
        f"• Потрачено API: <b>{stats['total_api_spent_rub']:.2f} ₽</b>\n"
        f"• Остаток API: <b>{stats['remaining_balance']:.2f} ₽</b>\n"
        f"• Stars (всего / сегодня): <b>{stats['total_stars']} ⭐ / {stats['today_stars']} ⭐</b>\n"
        f"• Долг Энергии на руках: <b>{stats['total_energy_debt']} ⚡</b>\n\n"
        f"👥 <b>Пользователи:</b>\n"
        f"• Всего: <b>{stats['total_users']}</b> | Новых сегодня: <b>{stats['new_today']}</b>\n"
        f"• Активных платных: <b>{stats['active_paid']}</b>\n"
        f"• Топ-3 за сегодня:\n{top_lines}\n\n"
        f"⚙️ Техработы: <b>{maint_str}</b>"
    )


@router.message(Command("models"))
async def cmd_models(
    message: Message, ai_service: AIService, config: Config
) -> None:
    if not is_admin(message.from_user.id, config):
        return
    parts = (message.text or "").split(maxsplit=1)
    query = parts[1].strip().lower() if len(parts) > 1 else ""
    try:
        resp = await ai_service.client.models.list()
        ids = sorted(m.id for m in resp.data)
        if query:
            ids = [mid for mid in ids if query in mid.lower()]
        preview = "\n".join(f"• <code>{mid}</code>" for mid in ids[:60]) or "Ничего не найдено."
        await message.answer(
            f"📋 <b>Модели ({len(ids)})</b> (<code>{ai_service.client.base_url}</code>):\n\n{preview}",
            parse_mode="HTML",
        )
    except Exception as e:
        await message.answer(f"❌ Не удалось получить список моделей: <code>{e}</code>", parse_mode="HTML")


@router.message(Command("admin"))
async def cmd_admin(
    message: Message, db: Database, config: Config, state: FSMContext
) -> None:
    if not is_admin(message.from_user.id, config):
        return
    await state.clear()
    maint = await db.is_maintenance_mode()
    text = await build_admin_text(db, config)
    await message.answer(
        text, reply_markup=admin_menu_kb(maint), parse_mode="HTML"
    )


@router.callback_query(F.data == "admin:stats")
async def cb_admin_stats(
    callback: CallbackQuery, db: Database, config: Config
) -> None:
    if not is_admin(callback.from_user.id, config):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    maint = await db.is_maintenance_mode()
    text = await build_admin_text(db, config)
    await callback.message.edit_text(
        text, reply_markup=admin_menu_kb(maint), parse_mode="HTML"
    )
    await callback.answer("Обновлено")


@router.callback_query(F.data == "admin:toggle_maint")
async def cb_toggle_maint(
    callback: CallbackQuery, db: Database, config: Config
) -> None:
    if not is_admin(callback.from_user.id, config):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    current = await db.is_maintenance_mode()
    await db.set_maintenance_mode(not current)
    maint = not current
    text = await build_admin_text(db, config)
    await callback.message.edit_text(
        text, reply_markup=admin_menu_kb(maint), parse_mode="HTML"
    )
    await callback.answer("Режим техработ переключён.")


@router.callback_query(F.data == "admin:cancel")
async def cb_admin_cancel(
    callback: CallbackQuery, db: Database, config: Config, state: FSMContext
) -> None:
    if not is_admin(callback.from_user.id, config):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    await state.clear()
    maint = await db.is_maintenance_mode()
    text = await build_admin_text(db, config)
    await callback.message.edit_text(
        text, reply_markup=admin_menu_kb(maint), parse_mode="HTML"
    )
    await callback.answer("Действие отменено")


@router.callback_query(F.data == "admin:grant")
async def cb_admin_grant(
    callback: CallbackQuery, config: Config, state: FSMContext
) -> None:
    if not is_admin(callback.from_user.id, config):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    await state.set_state(AdminStates.waiting_grant)
    tariff_list = ", ".join(TARIFFS.keys())
    await callback.message.answer(
        "🎁 <b>Выдача тарифа или энергии</b>\n\n"
        "Отправьте в формате:\n"
        "• <code>user_id tariff_code</code> (например: <code>123456 med_7d</code>)\n"
        "• <code>user_id энергия</code> (например: <code>123456 500</code>)\n\n"
        f"Доступные тарифы: <code>{tariff_list}</code>",
        reply_markup=cancel_kb("admin:cancel"),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(AdminStates.waiting_grant, F.text)
async def process_admin_grant(
    message: Message, db: Database, config: Config, state: FSMContext
) -> None:
    if not is_admin(message.from_user.id, config):
        return
    parts = message.text.strip().split()
    if len(parts) != 2 or not parts[0].isdigit():
        await message.answer("❌ Неверный формат. Пример: <code>123456 500</code> или <code>123456 med_7d</code>", parse_mode="HTML")
        return

    target_id = int(parts[0])
    arg = parts[1]

    if arg in TARIFFS:
        plan = TARIFFS[arg]
        ok = await db.grant_tariff_or_energy(
            target_id, tariff_code=plan.code, energy=plan.energy, days=plan.days
        )
        msg = f"✅ Пользователю <code>{target_id}</code> выдан тариф <b>{plan.name}</b> (+{plan.energy} ⚡)."
    elif arg.lstrip("-").isdigit():
        energy = int(arg)
        ok = await db.grant_tariff_or_energy(target_id, energy=energy)
        msg = f"✅ Пользователю <code>{target_id}</code> начислено <b>{energy} ⚡</b>."
    else:
        await message.answer("❌ Неизвестный тариф или число энергии.")
        return

    await state.clear()
    if not ok:
        await message.answer("❌ Пользователь не найден в БД.")
    else:
        await message.answer(msg, parse_mode="HTML")


@router.callback_query(F.data == "admin:ban")
async def cb_admin_ban(
    callback: CallbackQuery, config: Config, state: FSMContext
) -> None:
    if not is_admin(callback.from_user.id, config):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    await state.set_state(AdminStates.waiting_ban)
    await callback.message.answer(
        "🔨 Отправьте <code>user_id</code> для переключения статуса бана:",
        reply_markup=cancel_kb("admin:cancel"),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(AdminStates.waiting_ban, F.text)
async def process_admin_ban(
    message: Message, db: Database, config: Config, state: FSMContext
) -> None:
    if not is_admin(message.from_user.id, config):
        return
    if not message.text.strip().isdigit():
        await message.answer("❌ Введите числовой user_id.")
        return

    target_id = int(message.text.strip())
    user = await db.get_user(target_id)
    await state.clear()
    if not user:
        await message.answer("❌ Пользователь не найден.")
        return

    new_ban = not bool(user["is_banned"])
    await db.set_ban_status(target_id, new_ban)
    status_str = "заблокирован 🚫" if new_ban else "разблокирован ✅"
    await message.answer(f"Пользователь <code>{target_id}</code> {status_str}.", parse_mode="HTML")


@router.callback_query(F.data == "admin:broadcast")
async def cb_admin_broadcast(
    callback: CallbackQuery, config: Config, state: FSMContext
) -> None:
    if not is_admin(callback.from_user.id, config):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    await state.set_state(AdminStates.waiting_broadcast)
    await callback.message.answer(
        "📢 Отправьте текст рассылки для всех пользователей:",
        reply_markup=cancel_kb("admin:cancel"),
    )
    await callback.answer()


@router.message(AdminStates.waiting_broadcast, F.text)
async def process_admin_broadcast(
    message: Message, bot: Bot, db: Database, config: Config, state: FSMContext
) -> None:
    if not is_admin(message.from_user.id, config):
        return
    await state.clear()
    user_ids = await db.get_all_user_ids()
    sent = 0
    failed = 0
    for uid in user_ids:
        try:
            await bot.send_message(uid, message.text)
            sent += 1
            await asyncio.sleep(0.05)
        except Exception:
            failed += 1

    await message.answer(
        f"📢 Рассылка завершена.\n✅ Доставлено: <b>{sent}</b>\n❌ Ошибок: <b>{failed}</b>",
        parse_mode="HTML",
    )
