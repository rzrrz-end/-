import asyncio
import sqlite3
from datetime import datetime, date
from aiogram import Bot, Dispatcher, types
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import Command
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.state import StatesGroup, State
from aiogram.fsm.context import FSMContext

BOT_TOKEN = ""

bot = Bot(token=BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

# ----- База данных SQLite -----
conn = sqlite3.connect("habits.db", check_same_thread=False)
cursor = conn.cursor()
cursor.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT
)
""")
cursor.execute("""
CREATE TABLE IF NOT EXISTS habits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    name TEXT,
    period TEXT,
    created_at TIMESTAMP
)
""")
cursor.execute("""
CREATE TABLE IF NOT EXISTS habit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    habit_id INTEGER,
    log_date DATE,
    status TEXT   -- 'done' or 'skipped'
)
""")
conn.commit()

# ----- FSM для добавления привычки -----
class AddHabit(StatesGroup):
    waiting_for_name = State()
    waiting_for_period = State()

# ----- Хелперы -----
def get_user_habits(user_id: int):
    cursor.execute("SELECT id, name, period FROM habits WHERE user_id=?", (user_id,))
    return cursor.fetchall()

def add_habit(user_id: int, name: str, period: str):
    cursor.execute("INSERT INTO habits (user_id, name, period, created_at) VALUES (?, ?, ?, ?)",
                   (user_id, name, period, datetime.now()))
    conn.commit()
    return cursor.lastrowid

def log_habit(habit_id: int, status: str):
    today = date.today()
    cursor.execute("SELECT id FROM habit_logs WHERE habit_id=? AND log_date=?", (habit_id, today))
    if cursor.fetchone():
        cursor.execute("UPDATE habit_logs SET status=? WHERE habit_id=? AND log_date=?", (status, habit_id, today))
    else:
        cursor.execute("INSERT INTO habit_logs (habit_id, log_date, status) VALUES (?, ?, ?)",
                       (habit_id, today, status))
    conn.commit()

def get_stats(user_id: int):
    cursor.execute("""
        SELECT h.name, 
               COUNT(CASE WHEN hl.status = 'done' THEN 1 END) as done_count,
               COUNT(hl.log_date) as total
        FROM habits h
        LEFT JOIN habit_logs hl ON h.id = hl.habit_id
        WHERE h.user_id = ?
        GROUP BY h.id
    """, (user_id,))
    return cursor.fetchall()

# ----- Команды -----
@dp.message(Command("start"))
async def start_cmd(message: Message):
    user_id = message.from_user.id
    cursor.execute("INSERT OR IGNORE INTO users (user_id, username, first_name) VALUES (?, ?, ?)",
                   (user_id, message.from_user.username, message.from_user.first_name))
    conn.commit()
    await message.answer(
        "Привет! Я бот-органайзер привычек.\n"
        "/add_habit — добавить привычку\n"
        "/my_habits — список привычек и отметить выполнение\n"
        "/stats — моя статистика"
    )

@dp.message(Command("add_habit"))
async def add_habit_cmd(message: Message, state: FSMContext):
    await message.answer("Напишите название привычки (например: Пить воду)")
    await state.set_state(AddHabit.waiting_for_name)

@dp.message(AddHabit.waiting_for_name)
async def process_habit_name(message: Message, state: FSMContext):
    await state.update_data(name=message.text)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Каждый день", callback_data="period_daily")],
        [InlineKeyboardButton(text="Раз в неделю", callback_data="period_weekly")]
    ])
    await message.answer("Выберите периодичность:", reply_markup=kb)
    await state.set_state(AddHabit.waiting_for_period)

@dp.callback_query(AddHabit.waiting_for_period)
async def process_habit_period(callback: CallbackQuery, state: FSMContext):
    period = callback.data.split("_")[1]  # daily или weekly
    data = await state.get_data()
    name = data.get("name")
    user_id = callback.from_user.id
    add_habit(user_id, name, period)
    await callback.message.edit_text(f"Привычка «{name}» добавлена!")
    await state.clear()
    await callback.answer()

@dp.message(Command("my_habits"))
async def list_habits(message: Message):
    user_id = message.from_user.id
    habits = get_user_habits(user_id)
    if not habits:
        await message.answer("У вас пока нет привычек. Добавьте через /add_habit")
        return
    for hid, name, period in habits:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Выполнено", callback_data=f"done_{hid}"),
             InlineKeyboardButton(text="❌ Пропустить", callback_data=f"skip_{hid}")]
        ])
        await message.answer(f"📌 {name} (период: {period})", reply_markup=kb)

@dp.callback_query(lambda c: c.data.startswith("done_") or c.data.startswith("skip_"))
async def habit_action(callback: CallbackQuery):
    action, hid = callback.data.split("_")
    hid = int(hid)
    status = "done" if action == "done" else "skipped"
    log_habit(hid, status)
    await callback.message.edit_reply_markup(reply_markup=None)  # убираем кнопки
    await callback.message.answer("Записано!")
    await callback.answer()

@dp.message(Command("stats"))
async def show_stats(message: Message):
    stats = get_stats(message.from_user.id)
    if not stats:
        await message.answer("Нет данных для статистики. Добавьте привычки и отмечайте их.")
        return
    text = "📊 *Ваша статистика:*\n\n"
    for name, done_count, total in stats:
        if total == 0:
            percent = 0
        else:
            percent = int(done_count / total * 100)
        bar = "█" * (percent // 10) + "░" * (10 - percent // 10)
        text += f"*{name}*: {bar} {percent}% ({done_count}/{total})\n"
    await message.answer(text, parse_mode="Markdown")

# ----- Запуск -----
async def main():
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
