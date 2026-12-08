import asyncio
import logging
import sqlite3
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

logging.basicConfig(level=logging.INFO)
TOKEN = "YOUR_BOT_TOKEN_HERE"
ADMIN_ID = 123456789

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())
router = Router()
dp.include_router(router)

def init_db():
    conn = sqlite3.connect("poizon_shop.db")
    cursor = conn.cursor()
    cursor.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value REAL)")
    cursor.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('cny_rate', 13.5)")
    cursor.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('commission', 1000)")
    cursor.execute('''CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, username TEXT,
        category TEXT, price_cny REAL, total_rub REAL, size TEXT,
        product_link TEXT, status TEXT)''')
    conn.commit()
    conn.close()

def get_setting(key: str) -> float:
    conn = sqlite3.connect("poizon_shop.db")
    cursor = conn.cursor()
    cursor.execute("SELECT value FROM settings WHERE key = ?", (key,))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else 0.0

def update_setting(key: str, value: float):
    conn = sqlite3.connect("poizon_shop.db")
    cursor = conn.cursor()
    cursor.execute("UPDATE settings SET value = ? WHERE key = ?", (value, key))
    conn.commit()
    conn.close()

class OrderState(StatesGroup):
    waiting_for_category = State()
    waiting_for_price = State()
    waiting_for_link = State()
    waiting_for_size = State()

class AdminState(StatesGroup):
    waiting_for_new_rate = State()

def main_menu_kb(is_admin: bool = False):
    buttons = [
        [InlineKeyboardButton(text="🧮 Калькулятор и заказ", callback_data="calc")],
        [InlineKeyboardButton(text="📦 Мои заказы", callback_data="my_orders")],
        [InlineKeyboardButton(text="ℹ️ О сервисе и доставке", callback_data="about")],
    ]
    if is_admin:
        buttons.append([InlineKeyboardButton(text="⚙️ Админ-панель", callback_data="admin_panel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def categories_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👟 Обувь (доставка ~1200₽)", callback_data="cat_shoes")],
        [InlineKeyboardButton(text="🧥 Верхняя одежда (доставка ~1500₽)", callback_data="cat_outerwear")],
        [InlineKeyboardButton(text="👕 Одежда / Худи (доставка ~900₽)", callback_data="cat_clothes")],
        [InlineKeyboardButton(text="🎒 Аксессуары (доставка ~600₽)", callback_data="cat_accessories")],
        [InlineKeyboardButton(text="↩️ В главное меню", callback_data="main_menu")],
    ])

@router.message(Command("start"))
async def cmd_start(message: Message):
    is_admin = message.from_user.id == ADMIN_ID
    rate = get_setting("cny_rate")
    text = (f"👋 Привет, *{message.from_user.first_name}*!\n"
            f"Я помощник для расчета стоимости и заказа с **Poizon (Dewu)**.\n"
            f"📊 Актуальный курс юаня (CNY): *{rate} ₽*")
    await message.answer(text, parse_mode="Markdown", reply_markup=main_menu_kb(is_admin))

@router.callback_query(F.data == "calc")
async def cb_calc(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("🧮 **Шаг 1 из 4:** Выберите категорию товара:",
                                     parse_mode="Markdown", reply_markup=categories_kb())
    await callback.answer()

@router.callback_query(F.data.startswith("cat_"))
async def cb_category(callback: CallbackQuery, state: FSMContext):
    cat_map = {"cat_shoes": ("Обувь", 1200), "cat_outerwear": ("Верхняя одежда", 1500),
               "cat_clothes": ("Одежда", 900), "cat_accessories": ("Аксессуары", 600)}
    cat_name, delivery_price = cat_map[callback.data]
    await state.update_data(category=cat_name, delivery=delivery_price)
    await state.set_state(OrderState.waiting_for_price)
    await callback.message.edit_text(f"📦 Категория: *{cat_name}*\n💰 **Шаг 2 из 4:** Введите цену в юанях (¥):",
                                     parse_mode="Markdown")
    await callback.answer()

@router.message(OrderState.waiting_for_price)
async def process_price(message: Message, state: FSMContext):
    try:
        price_cny = float(message.text.replace(",", "."))
        if price_cny <= 0: raise ValueError
    except ValueError:
        await message.answer("⚠️ Введите корректное положительное число:")
        return
    await state.update_data(price_cny=price_cny)
    await state.set_state(OrderState.waiting_for_link)
    await message.answer("🔗 **Шаг 3 из 4:** Отправьте ссылку на товар с Poizon:", parse_mode="Markdown")

@router.message(OrderState.waiting_for_link)
async def process_link(message: Message, state: FSMContext):
    await state.update_data(product_link=message.text)
    await state.set_state(OrderState.waiting_for_size)
    await message.answer("📏 **Шаг 4 из 4:** Укажите размер товара:", parse_mode="Markdown")

@router.message(OrderState.waiting_for_size)
async def process_size(message: Message, state: FSMContext):
    await state.update_data(size=message.text)
    data = await state.get_data()
    rate, commission = get_setting("cny_rate"), get_setting("commission")
    total_rub = (data["price_cny"] * rate) + data["delivery"] + commission
    await state.update_data(total_rub=total_rub)
    text = (f"📊 **Расчет стоимости:**\n• Категория: {data['category']}\n"
            f"• Цена: ¥{data['price_cny']} | Доставка: {data['delivery']} ₽ | Комиссия: {commission} ₽\n"
            f"💵 Итого к оплате: *{int(total_rub)} ₽*")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Оформить заказ", callback_data="confirm_order")],
        [InlineKeyboardButton(text="🔄 Начать заново", callback_data="calc")]])
    await message.answer(text, parse_mode="Markdown", reply_markup=kb)

@router.callback_query(F.data == "confirm_order")
async def cb_confirm_order(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    user = callback.from_user
    conn = sqlite3.connect("poizon_shop.db")
    cursor = conn.cursor()
    cursor.execute("INSERT INTO orders (user_id, username, category, price_cny, total_rub, size, product_link, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (user.id, user.username or user.first_name, data["category"], data["price_cny"], data["total_rub"], data["size"], data["product_link"], "💳 Ожидает оплаты"))
    order_id = cursor.lastrowid
    conn.commit()
    conn.close()
    await callback.message.edit_text(f"🎉 **Заказ №{order_id} успешно оформлен!**", parse_mode="Markdown")
    await state.clear()
    await callback.answer()

async def main():
    init_db()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
