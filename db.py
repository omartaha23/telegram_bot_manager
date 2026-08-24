"""
طبقة الوصول لقاعدة البيانات.
بديل get_sheets() القديمة: بدل ما نفتح اتصال جديد كل مرة (auth + open spreadsheet + open worksheet)
عندنا Connection Pool واحد بيتفتح مرة وحدة عند إقلاع البوت وبيتشارك بين كل الطلبات.

ملاحظة لو عم تستخدم Supabase أو Neon (Free Tier):
استخدم رابط "Connection pooling" / "Transaction mode" (PgBouncer) يلي بيوفروه بالـ dashboard،
مش الرابط المباشر - هيك ما بتصطدم بحد أقصى عدد اتصالات الخطة المجانية حتى لو مئات
الطلاب عم يسجلوا بنفس الدقيقة. لما تستخدم PgBouncer بوضع transaction، لازم تعطّل
الـ prepared statements caching متاع asyncpg (statement_cache_size=0) لأنه PgBouncer
بهاد الوضع ما بيدعمها.
"""
import asyncpg
import os

_pool: asyncpg.Pool | None = None


async def init_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(
            dsn=os.environ["DATABASE_URL"],
            min_size=1,
            max_size=int(os.getenv("DB_POOL_MAX_SIZE", "10")),
            # مهم مع PgBouncer (Supabase/Neon pooled connection) - بدونها بتطلع أخطاء
            # "prepared statement already exists" تحت الحمل
            statement_cache_size=0,
            command_timeout=10,
        )
    return _pool


async def close_pool():
    global _pool
    if _pool:
        await _pool.close()
        _pool = None


def get_pool() -> asyncpg.Pool:
    if _pool is None:
        raise RuntimeError("Pool مش مفعّل - نادي init_pool() أول شي بال main()")
    return _pool


# ---------------------- الكليات ----------------------

async def list_active_faculties():
    pool = get_pool()
    return await pool.fetch(
        "SELECT id, code, name_ar, total_years, department_years, departments "
        "FROM faculties WHERE is_active = TRUE ORDER BY name_ar"
    )


async def get_faculty(faculty_id: int):
    pool = get_pool()
    return await pool.fetchrow(
        "SELECT id, code, name_ar, total_years, department_years, departments "
        "FROM faculties WHERE id = $1", faculty_id
    )


async def get_faculty_by_code(code: str):
    pool = get_pool()
    return await pool.fetchrow(
        "SELECT id, code, name_ar, total_years, department_years, departments "
        "FROM faculties WHERE code = $1 AND is_active = TRUE", code
    )


# ---------------------- التسجيل ----------------------

async def is_registered(telegram_id: int) -> bool:
    pool = get_pool()
    row = await pool.fetchrow("SELECT 1 FROM students WHERE telegram_id = $1", telegram_id)
    return row is not None


async def student_id_taken(faculty_id: int, student_id: str, exclude_telegram_id: int) -> bool:
    pool = get_pool()
    row = await pool.fetchrow(
        "SELECT telegram_id FROM students WHERE faculty_id = $1 AND student_id = $2",
        faculty_id, student_id
    )
    if row is None:
        return False
    return row["telegram_id"] != exclude_telegram_id


async def save_registration(telegram_id: int, username: str | None, faculty_id: int,
                             year: int, student_id: str, full_name: str,
                             phone: str, department: str | None):
    pool = get_pool()
    await pool.execute(
        """
        INSERT INTO students (telegram_id, username, faculty_id, year, student_id,
                               full_name, phone, department)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
        ON CONFLICT (telegram_id) DO NOTHING
        """,
        telegram_id, username, faculty_id, year, student_id, full_name, phone, department
    )


async def get_student(telegram_id: int):
    pool = get_pool()
    return await pool.fetchrow(
        "SELECT * FROM students WHERE telegram_id = $1", telegram_id
    )


# ---------------------- اختيار سنوات سابقة ----------------------

async def has_chosen_year(telegram_id: int, faculty_id: int, year: int) -> bool:
    pool = get_pool()
    row = await pool.fetchrow(
        "SELECT 1 FROM year_choices WHERE telegram_id=$1 AND faculty_id=$2 AND chosen_year=$3",
        telegram_id, faculty_id, year
    )
    return row is not None


async def save_year_choice(telegram_id: int, faculty_id: int, year: int):
    pool = get_pool()
    await pool.execute(
        """
        INSERT INTO year_choices (telegram_id, faculty_id, chosen_year)
        VALUES ($1, $2, $3)
        ON CONFLICT (telegram_id, faculty_id, chosen_year) DO NOTHING
        """,
        telegram_id, faculty_id, year
    )


# ---------------------- الغروبات ----------------------

async def get_group(faculty_id: int, year: int, department: str | None = None):
    pool = get_pool()
    return await pool.fetchrow(
        "SELECT chat_id FROM groups WHERE faculty_id=$1 AND year=$2 AND department IS NOT DISTINCT FROM $3",
        faculty_id, year, department
    )
