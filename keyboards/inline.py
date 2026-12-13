from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from config import TARIFFS


def main_menu_kb(selected_model: str) -> InlineKeyboardMarkup:
    luna_mark = "✅ " if selected_model == "gpt-6-luna" else ""
    neon_mark = "✅ " if selected_model == "gemini-4-neon" else ""

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"{luna_mark}⚡ Обычный (GPT-6 Luna)",
                    callback_data="model:gpt-6-luna",
                ),
                InlineKeyboardButton(
                    text=f"{neon_mark}🧠 Умный (Gemini 4 Neon)",
                    callback_data="model:gemini-4-neon",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🎨 Генерация фото (300 ⚡)",
                    callback_data="action:gen_image",
                )
            ],
            [
                InlineKeyboardButton(text="👤 Профиль", callback_data="menu:profile"),
                InlineKeyboardButton(text="⭐ Тарифы / Энергия", callback_data="menu:tariffs"),
            ],
            [
                InlineKeyboardButton(text="🗑 Сбросить контекст", callback_data="action:clear_ctx"),
            ],
        ]
    )


def tariffs_kb() -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for code, plan in TARIFFS.items():
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{plan.name} — {plan.stars} ⭐ ({plan.energy} ⚡)",
                    callback_data=f"buy:{code}",
                )
            ]
        )
    rows.append([InlineKeyboardButton(text="⬅️ В главное меню", callback_data="menu:main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def back_to_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ В главное меню", callback_data="menu:main")]
        ]
    )


def cancel_kb(callback_data: str = "menu:main") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отмена", callback_data=callback_data)]
        ]
    )


def invoice_kb(stars: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"Оплатить {stars} ⭐", pay=True)],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="invoice:cancel")],
        ]
    )


def admin_menu_kb(maintenance_mode: bool) -> InlineKeyboardMarkup:
    maint_text = "🟢 Выкл техработы" if maintenance_mode else "🔴 Вкл техработы (Пауза API)"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📊 Обновить статистику", callback_data="admin:stats"),
            ],
            [
                InlineKeyboardButton(text="🎁 Выдать тариф / Энергию", callback_data="admin:grant"),
                InlineKeyboardButton(text="🔨 Бан / Разбан", callback_data="admin:ban"),
            ],
            [
                InlineKeyboardButton(text="📢 Рассылка", callback_data="admin:broadcast"),
                InlineKeyboardButton(text=maint_text, callback_data="admin:toggle_maint"),
            ],
        ]
    )
