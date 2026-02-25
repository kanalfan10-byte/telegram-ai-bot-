import logging
import asyncio
import replicate

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
    KeyboardButton
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters
)

from deep_translator import GoogleTranslator

# ================== TOKENS ==================
import os

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
REPLICATE_TOKEN = os.environ.get("REPLICATE_TOKEN")

# ================== INIT ==================
logging.basicConfig(level=logging.INFO)
# Используем стандартный Client, он лучше работает через to_thread
replicate_client = replicate.Client(api_token=REPLICATE_TOKEN)

user_states = {}
task_queue = asyncio.Queue()
# ПОСТАВИЛ 10 ВОРКЕРОВ ДЛЯ ПАРАЛЛЕЛЬНОЙ РАБОТЫ
MAX_WORKERS = 10 

# ================== HELPERS ==================
async def get_full_url(file):
    # Формируем полную ссылку, чтобы сервера Replicate могли скачать файл
    return f"https://api.telegram.org/file/bot{TELEGRAM_TOKEN}/{file.file_path}"

async def worker():
    while True:
        task = await task_queue.get()
        try:
            await task()
        except Exception as e:
            logging.error(f"Worker Error: {e}")
        finally:
            task_queue.task_done()

# ================== KEYBOARDS ==================

def reply_menu():
    return ReplyKeyboardMarkup(
        [[KeyboardButton("📋 Меню")]],
        resize_keyboard=True
    )

def inline_main_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🖼 Фото / Редактирование", callback_data="photo_choice")],
        [InlineKeyboardButton("🎬 Видео", callback_data="video")],
        [InlineKeyboardButton("🏃 Motion Control", callback_data="motion")]
    ])

def inline_photo_choice():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🎨 Создать с нуля (текст)", callback_data="photo_gen")],
        [InlineKeyboardButton("✏️ Редактировать фото", callback_data="photo_edit")],
        [InlineKeyboardButton("⬅️ Назад", callback_data="back")]
    ])

def inline_back():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⬅️ Назад", callback_data="back")]
    ])

def inline_result():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔁 Сделать ещё", callback_data="again")],
        [InlineKeyboardButton("⬅️ В меню", callback_data="back")]
    ])

def inline_motion_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⚡ Standard", callback_data="m_std")],
        [InlineKeyboardButton("💎 Pro", callback_data="m_pro")],
        [InlineKeyboardButton("⬅️ Назад", callback_data="back")]
    ])

# ================== START ==================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_states.pop(update.effective_chat.id, None)
    await update.message.reply_text(
        "🚀 Выбери режим:",
        reply_markup=inline_main_menu()
    )
    await update.message.reply_text(
        "Меню всегда доступно 👇",
        reply_markup=reply_menu()
    )

# ================== CALLBACKS ==================
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    chat_id = q.message.chat_id
    await q.answer()

    if q.data == "back":
        user_states.pop(chat_id, None)
        await q.message.reply_text("🏠 Главное меню:", reply_markup=inline_main_menu())
        return

    if q.data == "photo_choice":
        await q.edit_message_text("Выберите тип работы с фото:", reply_markup=inline_photo_choice())
        return

    if q.data == "photo_gen":
        user_states[chat_id] = {"mode": "photo_gen", "step": 1}
        await q.edit_message_text("🎨 Напиши текстом, что хочешь увидеть на фото:", reply_markup=inline_back())
        return

    if q.data == "photo_edit":
        user_states[chat_id] = {"mode": "photo", "step": 1, "images": []}
        await q.edit_message_text("🖼 Пришли ФОТО для редактирования", reply_markup=inline_back())
        return

    if q.data == "again":
        state = user_states.get(chat_id)
        if not state:
            await q.message.reply_text("🏠 Главное меню:", reply_markup=inline_main_menu())
            return
        
        mode = state["mode"]
        if mode == "photo_gen":
             await q.message.reply_text("🎨 Напиши текст для генерации:", reply_markup=inline_back())
        else:
            user_states[chat_id] = {"mode": mode, "step": 1, "images": []}
            await q.message.reply_text("🔄 Пришли новое ФОТО", reply_markup=inline_back())
        return

    if q.data == "video":
        user_states[chat_id] = {"mode": "video", "step": 1}
        await q.edit_message_text("🎬 Пришли ФОТО для видео", reply_markup=inline_back())

    elif q.data == "motion":
        await q.edit_message_text("🏃 Выбери режим Motion Control:", reply_markup=inline_motion_menu())

    elif q.data.startswith("m_"):
        m_mode = "std" if q.data == "m_std" else "pro"
        user_states[chat_id] = {"mode": "motion", "step": 1, "motion_mode": m_mode}
        await q.edit_message_text(f"📸 Пришли ФОТО персонажа ({m_mode.upper()})", reply_markup=inline_back())

# ================== TEXT ==================
async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    text = update.message.text

    if text == "📋 Меню":
        user_states.pop(chat_id, None)
        await update.message.reply_text("🏠 Главное меню:", reply_markup=inline_main_menu())
        return

    state = user_states.get(chat_id)
    if not state: return

    # Режим генерации с нуля
    if state["mode"] == "photo_gen":
        status = await update.message.reply_text("⏳ Задача добавлена в очередь...")
        async def task():
            try:
                await status.edit_text("🍌 Nano Banana рисует...")
                prompt_en = await asyncio.to_thread(GoogleTranslator(source="auto", target="en").translate, text)
                out = await asyncio.to_thread(replicate_client.run, "google/nano-banana", input={"prompt": prompt_en})
                res = out[0] if isinstance(out, list) else out
                await update.message.reply_photo(res, caption=f"✅ {text}", reply_markup=inline_result())
            except Exception as e:
                logging.error(e)
                await update.message.reply_text("❌ Ошибка при генерации.")
            finally: await status.delete()
        await task_queue.put(task)

    # Режим редактирования фото
    elif state["mode"] == "photo" and state.get("step") == 2:
        status = await update.message.reply_text("⏳ Задача в очереди...")
        async def task():
            try:
                await status.edit_text("🔧 Редактирую фото...")
                prompt_en = await asyncio.to_thread(GoogleTranslator(source="auto", target="en").translate, text)
                out = await asyncio.to_thread(replicate_client.run, "google/nano-banana", 
                    input={
                        "prompt": prompt_en,
                        "image_input": state["images"],
                        "aspect_ratio": "match_input_image"
                    }
                )
                res = out[0] if isinstance(out, list) else out
                await update.message.reply_photo(res, caption="✅ Готово!", reply_markup=inline_result())
            finally: await status.delete()
        await task_queue.put(task)

    # Режим видео
    elif state["mode"] == "video" and state.get("step") == 2:
        status = await update.message.reply_text("⏳ Видео в очереди...")
        async def task():
            try:
                await status.edit_text("🎬 Kling генерирует видео...")
                prompt_en = await asyncio.to_thread(GoogleTranslator(source="auto", target="en").translate, text)
                out = await asyncio.to_thread(replicate_client.run, "kwaivgi/kling-v2.5-turbo-pro", 
                    input={"prompt": prompt_en, "start_image": state["images"][0]}
                )
                await update.message.reply_video(out, caption="✅ Видео готово!", reply_markup=inline_result())
            finally: await status.delete()
        await task_queue.put(task)

# ================== MEDIA ==================
async def handle_media(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    state = user_states.get(chat_id)
    if not state: return

    if state["mode"] in ["photo", "video"] and update.message.photo:
        # Берем только одно фото (самое качественное), чтобы не было "ошибки 4 фото"
        f = await update.message.photo[-1].get_file()
        state["images"] = [await get_full_url(f)]
        state["step"] = 2
        msg = "✍️ Что изменить?" if state["mode"] == "photo" else "✍️ Опиши движение для видео"
        await update.message.reply_text(msg, reply_markup=inline_back())

    elif state["mode"] == "motion":
        if state["step"] == 1 and update.message.photo:
            f = await update.message.photo[-1].get_file()
            state["image"] = await get_full_url(f)
            state["step"] = 2
            await update.message.reply_text("🎞 Теперь пришли ВИДЕО движения", reply_markup=inline_back())
        elif state["step"] == 2 and update.message.video:
            status = await update.message.reply_text("⏳ Motion Control в очереди...")
            async def task():
                try:
                    await status.edit_text("🚀 Kling переносит движение...")
                    vf = await update.message.video.get_file()
                    vurl = await get_full_url(vf)
                    out = await asyncio.to_thread(replicate_client.run, "kwaivgi/kling-v2.6-motion-control",
                        input={
                            "mode": state["motion_mode"],
                            "image": state["image"],
                            "video": vurl
                        }
                    )
                    res = out[0] if isinstance(out, list) else out
                    await update.message.reply_video(res, caption="✅ Движение перенесено!", reply_markup=inline_result())
                finally: await status.delete()
            await task_queue.put(task)

# ================== MAIN ==================
def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler))
    app.add_handler(MessageHandler(filters.PHOTO | filters.VIDEO, handle_media))

    loop = asyncio.get_event_loop()
    for _ in range(MAX_WORKERS):
        loop.create_task(worker())

    print(f"✅ Бот запущен! Воркеров: {MAX_WORKERS}")
    app.run_polling()

if __name__ == "__main__":
    main()
