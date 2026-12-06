import re

import asyncpg
from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)


class PromoCodeStates(StatesGroup):
    waiting_for_details = State()


def main_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👤 Мой профиль", callback_data="profile")],
        [InlineKeyboardButton(text="🎮 Игры-анимации", callback_data="games")],
        [InlineKeyboardButton(text="🎁 Бонусы и купоны", callback_data="bonuses")],
        [InlineKeyboardButton(text="👥 Реферальная программа", callback_data="referrals")],
    ])


def admin_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎟 Создать промокод", callback_data="admin:new_promo")],
        [InlineKeyboardButton(text="📋 Список промокодов", callback_data="admin:promos")],
        [InlineKeyboardButton(text="🔄 Обновить статистику", callback_data="admin:refresh")],
    ])


def build_router(db, owner_ids: set[int]) -> Router:
    router = Router()

    def is_admin(user_id: int) -> bool:
        return user_id in owner_ids

    async def blocked(message: Message) -> bool:
        user = await db.get(message.from_user.id)
        if user and user["is_banned"]:
            await message.answer("⛔ Доступ к боту ограничен.")
            return True
        return False

    @router.message(CommandStart())
    async def start(message: Message):
        args = (message.text or "").split(maxsplit=1)
        user = await db.register(message.from_user)
        if user["is_banned"]:
            return await message.answer("⛔ Доступ к боту ограничен.")

        if len(args) > 1 and args[1].startswith("ref_"):
            try:
                inviter_id = int(args[1][4:])
                inviter = await db.get(inviter_id)
                if inviter and not inviter["is_banned"]:
                    await db.add_referral(inviter_id, message.from_user.id)
            except ValueError:
                pass

        await message.answer(
            f"✨ Добро пожаловать!\nТвой ID: <code>{user['public_id']}</code>",
            reply_markup=main_menu(),
        )

    @router.message(Command("id"))
    async def get_id(message: Message):
        user = await db.register(message.from_user)
        await message.answer(
            f"Telegram ID: <code>{message.from_user.id}</code>\n"
            f"ID проекта: <code>{user['public_id']}</code>"
        )

    @router.callback_query(F.data == "profile")
    async def profile(callback: CallbackQuery):
        user = await db.get(callback.from_user.id)
        if not user:
            user = await db.register(callback.from_user)
        if user["is_banned"]:
            return await callback.answer("Доступ ограничен.", show_alert=True)
        await callback.message.edit_text(
            "👤 <b>ТВОЙ ПРОФИЛЬ</b>\n"
            f"ID: <code>{user['public_id']}</code>\n"
            f"Имя: {user['first_name']}\n"
            f"Дата регистрации: {user['created_at']:%d.%m.%Y}",
            reply_markup=main_menu(),
        )
        await callback.answer()

    @router.callback_query(F.data == "games")
    async def games(callback: CallbackQuery):
        if await _callback_blocked(db, callback):
            return
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🎲 Кубик", callback_data="game:dice")],
            [InlineKeyboardButton(text="⚽ Футбол", callback_data="game:football")],
            [InlineKeyboardButton(text="🏀 Баскетбол", callback_data="game:basketball")],
            [InlineKeyboardButton(text="🎰 Слоты", callback_data="game:slots")],
            [InlineKeyboardButton(text="⬅️ Главное меню", callback_data="home")],
        ])
        await callback.message.edit_text(
            "Выбери Telegram-анимацию. В этой версии нет ставок и призов.",
            reply_markup=keyboard,
        )
        await callback.answer()

    @router.callback_query(F.data.startswith("game:"))
    async def play_animation(callback: CallbackQuery):
        if await _callback_blocked(db, callback):
            return
        emoji = {
            "game:dice": "🎲",
            "game:football": "⚽",
            "game:basketball": "🏀",
            "game:slots": "🎰",
        }.get(callback.data)
        if not emoji:
            return await callback.answer("Неизвестная игра.", show_alert=True)
        await callback.message.answer_dice(emoji=emoji)
        await callback.answer()

    @router.callback_query(F.data == "home")
    async def home(callback: CallbackQuery):
        await callback.message.edit_text("🏠 <b>Главное меню</b>", reply_markup=main_menu())
        await callback.answer()

    @router.callback_query(F.data == "bonuses")
    async def bonuses(callback: CallbackQuery):
        await callback.answer(
            "Активация промокодов и начисление бонусов пока не включены.",
            show_alert=True,
        )

    @router.callback_query(F.data == "referrals")
    async def referrals(callback: CallbackQuery):
        me = await callback.bot.get_me()
        link = f"https://t.me/{me.username}?start=ref_{callback.from_user.id}"
        count = await db.referral_count(callback.from_user.id)
        await callback.message.edit_text(
            "👥 <b>РЕФЕРАЛЬНАЯ ПРОГРАММА</b>\n"
            f"Приглашено пользователей: <b>{count}</b>\n\n"
            f"Твоя ссылка:\n<code>{link}</code>",
            reply_markup=main_menu(),
        )
        await callback.answer()

    @router.message(Command("admin"))
    async def admin_panel(message: Message):
        if not is_admin(message.from_user.id):
            return await message.answer("⛔ Нет доступа к админ-панели.")
        total, banned_count = await db.stats()
        await message.answer(
            "🛠 <b>АДМИН-ПАНЕЛЬ</b>\n\n"
            f"👥 Пользователей: <b>{total}</b>\n"
            f"🚫 Заблокировано: <b>{banned_count}</b>",
            reply_markup=admin_keyboard(),
        )

    @router.callback_query(F.data == "admin:refresh")
    async def admin_refresh(callback: CallbackQuery):
        if not is_admin(callback.from_user.id):
            return await callback.answer("Недостаточно прав.", show_alert=True)
        total, banned_count = await db.stats()
        await callback.message.edit_text(
            "🛠 <b>АДМИН-ПАНЕЛЬ</b>\n\n"
            f"👥 Пользователей: <b>{total}</b>\n"
            f"🚫 Заблокировано: <b>{banned_count}</b>",
            reply_markup=admin_keyboard(),
        )
        await callback.answer("Обновлено")

    @router.callback_query(F.data == "admin:new_promo")
    async def admin_new_promo(callback: CallbackQuery, state: FSMContext):
        if not is_admin(callback.from_user.id):
            return await callback.answer("Недостаточно прав.", show_alert=True)
        await state.set_state(PromoCodeStates.waiting_for_details)
        await callback.message.answer(
            "🎟 <b>Создание промокода</b>\n"
            "Отправь одной строкой: <code>КОД БОНУС ЛИМИТ</code>\n"
            "Например: <code>START500 500 100</code>\n"
            "Бонус — только запись в каталоге промокодов; пользовательская активация "
            "и начисление баланса в этой версии не реализованы."
        )
        await callback.answer()

    @router.message(PromoCodeStates.waiting_for_details)
    async def save_promo(message: Message, state: FSMContext):
        if not is_admin(message.from_user.id):
            await state.clear()
            return await message.answer("⛔ Нет доступа.")
        parts = (message.text or "").strip().split()
        if len(parts) != 3:
            return await message.answer("Формат: КОД БОНУС ЛИМИТ")
        code = parts[0].upper()
        if not re.fullmatch(r"[A-Z0-9_-]{3,32}", code):
            return await message.answer("Код: 3–32 символа, латиница, цифры, _ или -.")
        try:
            bonus, limit = int(parts[1]), int(parts[2])
        except ValueError:
            return await message.answer("Бонус и лимит должны быть целыми числами.")
        if not (1 <= bonus <= 1_000_000_000 and 1 <= limit <= 1_000_000):
            return await message.answer("Бонус или лимит вне допустимого диапазона.")
        try:
            await db.create_promo(code, bonus, limit, message.from_user.id)
        except asyncpg.UniqueViolationError:
            return await message.answer("Такой промокод уже существует. Введи другой.")
        await db.log_admin_action(message.from_user.id, "create_promo", code)
        await state.clear()
        await message.answer(
            f"✅ Промокод <code>{code}</code> сохранён.\n"
            f"Условный бонус: {bonus}\nЛимит: {limit}"
        )

    @router.callback_query(F.data == "admin:promos")
    async def admin_promos(callback: CallbackQuery):
        if not is_admin(callback.from_user.id):
            return await callback.answer("Недостаточно прав.", show_alert=True)
        rows = await db.list_promos()
        if not rows:
            text = "Промокодов пока нет."
        else:
            lines = [
                f"• <code>{row['code']}</code> — {row['bonus_amount']}; "
                f"{row['uses_count']}/{row['max_uses']}; "
                f"{'активен' if row['is_active'] else 'выключен'}"
                for row in rows
            ]
            text = "🎟 <b>Промокоды</b>\n" + "\n".join(lines)
        await callback.message.answer(text)
        await callback.answer()

    return router


async def _callback_blocked(db, callback: CallbackQuery) -> bool:
    user = await db.get(callback.from_user.id)
    if user and user["is_banned"]:
        await callback.answer("Доступ ограничен.", show_alert=True)
        return True
    return False
