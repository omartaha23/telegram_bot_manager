import asyncio
import os
from dotenv import load_dotenv
load_dotenv()  # يحمّل المتغيرات من ملف .env تلقائياً - لازم يكون أول شي قبل قراءة أي env var

from aiogram import Bot, Dispatcher, types, F, Router
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
# للتوسع الأفقي الحقيقي (أكثر من نسخة بوت) بدّل السطر يلي فوق بـ:
# from aiogram.fsm.storage.redis import RedisStorage
# storage = RedisStorage.from_url(os.environ["REDIS_URL"])
# مش لازم لـ 100 ألف طالب على نسخة وحدة، بس منيح تعرفها.
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from aiohttp import web

import db

TOKEN = os.getenv("Telegram_BOT_TOKEN")
if not TOKEN:
    raise ValueError("خطأ بمتحول البيئة: Telegram_BOT_TOKEN")
ADMIN_ID = os.getenv("ADMIN_ID", "700998040")

storage = MemoryStorage()
bot = Bot(token=TOKEN)
dp = Dispatcher(storage=storage)
router = Router()
dp.include_router(router)


class Reg(StatesGroup):
    choosing_faculty = State()
    choosing_year = State()
    entering_student_id = State()
    entering_full_name = State()
    entering_phone = State()
    choosing_department = State()
    confirming = State()


# ============================================================
# /register - أول خطوة: اختيار الكلية (ديناميكي من الداتابيس)
# ============================================================
@router.message(Command("register"))
async def start_register(message: types.Message, state: FSMContext):
    if message.chat.type != "private":
        return

    if await db.is_registered(message.from_user.id):
        await message.answer("أنت مسجل مسبقًا بالبوت، لا يمكنك إعادة التسجيل.")
        return

    faculties = await db.list_active_faculties()
    if not faculties:
        await message.answer("لا توجد كليات مفعّلة حالياً. حاول لاحقاً.")
        return

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f["name_ar"], callback_data=f"faculty_{f['id']}")]
        for f in faculties
    ])
    await state.set_state(Reg.choosing_faculty)
    await message.answer("اختر كليتك:", reply_markup=kb)


@router.callback_query(Reg.choosing_faculty, F.data.startswith("faculty_"))
async def choose_faculty(callback: types.CallbackQuery, state: FSMContext):
    faculty_id = int(callback.data.split("_")[1])
    faculty = await db.get_faculty(faculty_id)
    if not faculty:
        await callback.answer("كلية غير موجودة.", show_alert=True)
        return

    await state.update_data(faculty_id=faculty_id, faculty_name=faculty["name_ar"])

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"السنة {i}", callback_data=f"year_{i}")]
        for i in range(1, faculty["total_years"] + 1)
    ])
    await state.set_state(Reg.choosing_year)
    await callback.message.edit_text(f"الكلية: {faculty['name_ar']}\nاختر سنتك الدراسية:", reply_markup=kb)
    await callback.answer()


@router.callback_query(Reg.choosing_year, F.data.startswith("year_"))
async def choose_year(callback: types.CallbackQuery, state: FSMContext):
    if await db.is_registered(callback.from_user.id):
        await callback.answer("أنت مسجل مسبقًا بالبوت، لا يمكنك إعادة التسجيل.", show_alert=True)
        await state.clear()
        return

    year = int(callback.data.split("_")[1])
    await state.update_data(year=year)
    await state.set_state(Reg.entering_student_id)
    await callback.message.edit_text("أرسل رقمك الجامعي:")
    await callback.answer()


@router.message(Reg.entering_student_id)
async def get_student_id(message: types.Message, state: FSMContext):
    student_id = message.text.strip()
    if not student_id.isdigit():
        await message.answer("أدخل رقماً جامعيًا صحيحاً:")
        return

    data = await state.get_data()
    if await db.student_id_taken(data["faculty_id"], student_id, message.from_user.id):
        await message.answer("هذا الرقم الجامعي مسجل بالفعل من حساب آخر بنفس الكلية.")
        return

    await state.update_data(student_id=student_id)
    await state.set_state(Reg.entering_full_name)
    await message.answer("أرسل اسمك الثلاثي:")


@router.message(Reg.entering_full_name)
async def get_full_name(message: types.Message, state: FSMContext):
    await state.update_data(full_name=message.text.strip())
    await state.set_state(Reg.entering_phone)
    await message.answer("أرسل رقم هاتفك:")


@router.message(Reg.entering_phone)
async def get_phone(message: types.Message, state: FSMContext):
    phone = message.text.strip()
    if not (phone.startswith("09") and len(phone) == 10 and phone.isdigit()):
        await message.answer("رقم الهاتف غير صحيح. حاول مجدداً:")
        return
    await state.update_data(phone=phone)

    data = await state.get_data()
    faculty = await db.get_faculty(data["faculty_id"])

    if data["year"] in faculty["department_years"] and faculty["departments"]:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=d, callback_data=f"department_{d}")]
            for d in faculty["departments"]
        ])
        await state.set_state(Reg.choosing_department)
        await message.answer("اختر اختصاصك:", reply_markup=kb)
    else:
        await send_confirmation(message.from_user.id, message.chat.id, state)


@router.callback_query(Reg.choosing_department, F.data.startswith("department_"))
async def save_department(callback: types.CallbackQuery, state: FSMContext):
    department = callback.data.replace("department_", "")
    await state.update_data(department=department)
    await send_confirmation(callback.from_user.id, callback.message.chat.id, state)
    await callback.answer(f"اخترت الاختصاص: {department}")


async def send_confirmation(telegram_id: int, chat_id: int, state: FSMContext):
    data = await state.get_data()
    await state.set_state(Reg.confirming)

    confirm_text = (
        f"تأكيد بياناتك:\n\n"
        f"الكلية: {data['faculty_name']}\n"
        f"السنة: {data['year']}\n"
        f"الرقم الجامعي: {data['student_id']}\n"
        f"الاسم: {data['full_name']}\n"
        f"الهاتف: {data['phone']}\n"
    )
    if "department" in data:
        confirm_text += f"الاختصاص: {data['department']}\n"

    kb_confirm = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="تأكيد البيانات", callback_data="confirm_data")],
        [InlineKeyboardButton(text="إعادة التسجيل", callback_data="edit_data")]
    ])
    await bot.send_message(chat_id=chat_id, text=confirm_text, reply_markup=kb_confirm, protect_content=True)


@router.callback_query(Reg.confirming, F.data == "confirm_data")
async def confirm_data(callback: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    telegram_id = callback.from_user.id

    if await db.is_registered(telegram_id):
        await callback.answer("أنت مسجل مسبقًا.", show_alert=True)
        await state.clear()
        return

    faculty_id = data["faculty_id"]
    year = data["year"]
    department = data.get("department")

    group = await db.get_group(faculty_id, year, None)
    buttons = []
    if group:
        invite = await bot.create_chat_invite_link(chat_id=group["chat_id"], member_limit=1)
        buttons.append([InlineKeyboardButton(text="🔗 دخول الغروب العام", url=invite.invite_link)])

    if department:
        dept_group = await db.get_group(faculty_id, year, department)
        if dept_group:
            dept_invite = await bot.create_chat_invite_link(chat_id=dept_group["chat_id"], member_limit=1)
            buttons.append([InlineKeyboardButton(text=f"🔗 دخول غروب ال{department}", url=dept_invite.invite_link)])

    await db.save_registration(
        telegram_id=telegram_id,
        username=callback.from_user.username,
        faculty_id=faculty_id,
        year=year,
        student_id=data["student_id"],
        full_name=data["full_name"],
        phone=data["phone"],
        department=department,
    )

    kb_invite = InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None
    await callback.message.edit_text("تم تسجيلك بنجاح!", reply_markup=kb_invite, protect_content=True)
    await state.clear()
    await callback.answer()


@router.callback_query(F.data == "edit_data")
async def edit_data(callback: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("لإعادة التسجيل اضغط: /register")
    await callback.answer()


# ============================================================
# /chooseyear - الانضمام لغروب سنة سابقة
# ============================================================
@router.message(Command("chooseyear"))
async def choose_year_command(message: types.Message):
    if message.chat.type != "private":
        return

    student = await db.get_student(message.from_user.id)
    if not student:
        await message.answer("أنت غير مسجل. الرجاء التسجيل أولاً عبر /register")
        return

    found_year = student["year"]
    available_years = list(range(1, found_year))
    if not available_years:
        await message.answer("لا توجد سنوات أصغر يمكنك اختيارها 😅")
        return

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"السنة {y}", callback_data=f"choose_year_{student['faculty_id']}_{y}")]
        for y in available_years
    ])
    await message.answer(
        f"مرحباً {student['full_name']}\nأنت مسجل في السنة {found_year}\n"
        f"اختر السنة التي ترغب بالانضمام إلى الغروب الخاص بها:",
        reply_markup=kb
    )


@router.callback_query(F.data.startswith("choose_year_"))
async def choose_year_selected(callback: types.CallbackQuery):
    await callback.answer()
    _, _, faculty_id_str, year_str = callback.data.split("_")
    faculty_id, selected_year = int(faculty_id_str), int(year_str)
    telegram_id = callback.from_user.id

    if await db.has_chosen_year(telegram_id, faculty_id, selected_year):
        await callback.message.edit_text("لقد اخترت هذه السنة سابقاً لا يمكنك اختيارها مرة أخرى.")
        return

    group = await db.get_group(faculty_id, selected_year, None)
    if not group:
        await callback.message.edit_text("لم يتم العثور على غروب هذه السنة.")
        return

    await db.save_year_choice(telegram_id, faculty_id, selected_year)

    invite = await bot.create_chat_invite_link(chat_id=group["chat_id"], member_limit=1)
    buttons = [[InlineKeyboardButton(text="🔗 دخول الغروب العام", url=invite.invite_link)]]

    student = await db.get_student(telegram_id)
    if student and student["department"]:
        dept_group = await db.get_group(faculty_id, selected_year, student["department"])
        if dept_group:
            dept_invite = await bot.create_chat_invite_link(chat_id=dept_group["chat_id"], member_limit=1)
            buttons.append([InlineKeyboardButton(
                text=f"🔗 دخول غروب ال{student['department']}", url=dept_invite.invite_link)])

    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await callback.message.edit_text(f"تم تسجيل اختيارك للسنة {selected_year}", reply_markup=kb, protect_content=True)


@router.message()
async def fallback(message: types.Message):
    if message.chat.type == "private":
        await message.answer("ابدأ التسجيل بإرسال /register.")


async def send_reminder():
    while True:
        await asyncio.sleep(48 * 60 * 60)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Reset Timer", url="https://justrunmy.app/panel/application/34687/")]
        ])
        await bot.send_message(chat_id=ADMIN_ID, text="⚠️ تذكير: لازم تعمل Reset Timer للبوت!", reply_markup=kb)


# ============================================================
# وضع التشغيل: webhook (افتراضي، أخف بكتير على VPS بموارد محدودة زي Lite)
# أو polling (للتجربة المحلية بدون دومين/HTTPS - عدّل RUN_MODE=polling بالـ .env)
# ============================================================
RUN_MODE = os.getenv("RUN_MODE", "webhook")

WEBHOOK_PATH = "/webhook"
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")
WEBAPP_HOST = "0.0.0.0"
WEBAPP_PORT = int(os.getenv("PORT", "8080"))
WEBHOOK_BASE_URL = os.getenv("WEBHOOK_BASE_URL", "")  # مثال: https://mybot.example.com


async def on_startup(bot: Bot):
    await db.init_pool()
    asyncio.create_task(send_reminder())
    if RUN_MODE == "webhook":
        await bot.set_webhook(
            url=f"{WEBHOOK_BASE_URL}{WEBHOOK_PATH}",
            secret_token=WEBHOOK_SECRET or None,
            drop_pending_updates=True,
        )
    print(f"University Bot is working now 🤖 (mode: {RUN_MODE})")


async def on_shutdown(bot: Bot):
    if RUN_MODE == "webhook":
        await bot.delete_webhook()
    await db.close_pool()


def run_webhook():
    """
    وضع الإنتاج. بيحتاج دومين مع HTTPS يوصله (أي VPS + Caddy/Nginx كافيين، أو
    منصة زي Render/Fly.io بتعطيك HTTPS جاهز). خفيف جداً على CPU/RAM لأنه ما في
    عملية "استعلام مستمر" (polling) شغالة طول الوقت.
    """
    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)

    app = web.Application()
    SimpleRequestHandler(
        dispatcher=dp, bot=bot, secret_token=WEBHOOK_SECRET or None
    ).register(app, path=WEBHOOK_PATH)
    setup_application(app, dp, bot=bot)
    web.run_app(app, host=WEBAPP_HOST, port=WEBAPP_PORT)


async def run_polling():
    """للتجربة المحلية بس - ما في حاجة لدومين أو HTTPS."""
    await db.init_pool()
    print("University Bot is working now 🤖 (mode: polling)")
    try:
        asyncio.create_task(send_reminder())
        await dp.start_polling(bot)
    finally:
        await db.close_pool()


if __name__ == "__main__":
    if RUN_MODE == "webhook":
        if not WEBHOOK_BASE_URL:
            raise ValueError(
                "لازم تحدد WEBHOOK_BASE_URL بالـ .env (رابط الدومين HTTPS)، "
                "أو خلي RUN_MODE=polling للتجربة المحلية بدون دومين."
            )
        run_webhook()
    else:
        asyncio.run(run_polling())
