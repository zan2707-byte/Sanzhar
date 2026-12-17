import asyncio
import html
import logging
import os
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote

import aiohttp
import aiosqlite
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
REALTOR_NAME = "Адылбеков Санжар"
PHONE_DISPLAY = "+996 999 360 361"
WA_NUMBER = "996999360361"
WA_LINK = f"https://wa.me/{WA_NUMBER}"
TG_USERNAME = os.getenv("REALTOR_TG_USERNAME", "").lstrip("@")

NEWS_QUERY = "недвижимость Кыргызстан"
NEWS_URL = (
    "https://news.google.com/rss/search?q="
    + quote(NEWS_QUERY)
    + "+when:14d&hl=ru&gl=KG&ceid=KG:ru"
)
NEWS_TTL = 30 * 60
_news_cache = {"ts": 0.0, "items": []}

# --- RCP Data ---
RCP_INFO = {
    "name": "Royal Central Park",
    "location": "Бишкек, Кыргызстан",
    "developer": "RCA Living",
    "architect": "Nikken Sekkei (Япония)",
    "landscape": "JCL (Китай)",
    "total_area_ha": 53.5,
    "green_percent": 71,
    "park_area_ha": 27.2,
    "total_build_area_m2": 1_725_000,
    "land_area_m2": 766_290,
    "floors": 35,
    "basement_floors": 3,
    "total_apartments": 3104,
    "stylobate_floors": 3,
    "apartment_types": ["студии", "1-комнатные", "2-комнатные", "3-комнатные"],
    "website": "https://royalcentralpark.kg",
    "phone": "+996 999 360 361",
    "whatsapp": "https://wa.me/996999360361",
}

THE_ESSENCE_INFO = {
    "name": "The Essence",
    "description": "Квартал премиального класса в составе Royal Central Park",
    "area_ha": 3.9,
    "total_build_area_m2": 10_981,
    "density_percent": 28,
    "commercial_area_m2": 26_162,
    "towers": 5,
    "tower_shape": "Y-образная",
    "floors": 35,
    "total_apartments": 3104,
    "apartment_types": {
        "studio": {"name": "Студия", "area_m2": 45, "per_floor": 2, "floors": 18},
        "1br_plus": {"name": "1 спальня + доп. комната", "area_m2": 75, "per_floor": 2, "floors": 18},
        "2br_plus": {"name": "2 спальни + доп. комната", "area_m2": 91.3, "per_floor": 1, "floors": 18},
        "3br_plus": {"name": "3 спальни + доп. комната", "area_m2": 131.9, "per_floor": 2, "floors": 18},
        "3br_large": {"name": "3 спальни (большая)", "area_m2": 145.3, "per_floor": 2, "floors": 18},
    },
    "features": [
        "Панорамное остекление",
        "Двухкамерные энергосберегающие стеклопакета",
        "Коридоры с естественным освещением",
        "Вид на горы Тянь-Шань",
        "Угловые квартиры",
        "Апартаменты с двойным видом (dual view)",
        "Sky-view квартиры",
    ],
    "infrastructure_external": [
        "Торговая галерея и шопхаусы",
        "Площадь Agora (Площадь Света)",
        "Сад Dryad (Священный лес)",
        "Река Стикс (сухой сад для медитации)",
        "Сад золотых яблок Гесперид (фруктовые деревья, зоны BBQ)",
        "Сад Диониса (гастрономия, фестивали, музыка)",
        "Арена Виталис (спортивная зона)",
        "Элизиум Лаунж (зона отдыха)",
        "Vitality Fields (спортивный парк 3500-7000 м²)",
        "Creative Park / Imagination Cove (детская зона 1200-2500 м²)",
        "Community Park",
        "Steppe Garden",
        "Floral Cascade",
        "Light Bridge",
    ],
    "infrastructure_internal": [
        "Закрытая приватная зона для жителей",
        "Тишина, уединённость, индивидуальность",
    ],
    "education": "Система школ полного цикла (национальные + международные стандарты)",
    "medical": "Специализированная медицинская сеть (клиники, комплексные услуги)",
    "office_towers": "2 офисные башни класса А для корпоративных штаб-квартир",
    "architect": "Nikken Sekkei",
    "landscape": "JCL",
    "management": "RCA Living",
}

# --- Database ---
DB_PATH = "rcp_bot.db"

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS leads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT,
                first_name TEXT,
                last_name TEXT,
                service_type TEXT NOT NULL,
                data TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS objects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT,
                price_som INTEGER,
                price_usd INTEGER,
                area_m2 REAL,
                rooms TEXT,
                floor INTEGER,
                total_floors INTEGER,
                photos TEXT,
                status TEXT DEFAULT 'active',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.commit()

# --- States ---
class LeadForm(StatesGroup):
    choosing_service = State()
    fio = State()
    phone = State()
    budget = State()
    preferences = State()
    timeline = State()
    confirm = State()

class MortgageCalc(StatesGroup):
    price = State()
    down_payment = State()
    term_years = State()
    rate = State()

class ObjectView(StatesGroup):
    browsing = State()
    viewing = State()

# --- Keyboards ---
def wa_url(text: str = "") -> str:
    return f"{WA_LINK}?text={quote(text)}" if text else WA_LINK

def main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏘 ОбъектыRoyal Central Park", callback_data="rcp_objects")],
        [InlineKeyboardButton(text="📝 Оставить заявку", callback_data="lead_start")],
        [InlineKeyboardButton(text="🧮 Ипотечный калькулятор", callback_data="mortgage_start")],
        [InlineKeyboardButton(text="📰 Новости недвижимости КР", callback_data="news")],
        [InlineKeyboardButton(text="ℹ️ О проекте RCP", callback_data="rcp_info")],
        [InlineKeyboardButton(text="💎 The Essence", callback_data="essence_info")],
        [InlineKeyboardButton(text="📞 Связаться", callback_data="contacts")],
        [InlineKeyboardButton(text="🟢 Написать в WhatsApp", url=wa_url("Здравствуйте, Санжар!"))],
    ])

def rcp_objects_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏢 The Essence (квартал)", callback_data="obj_essence")],
        [InlineKeyboardButton(text="🏗 Все объекты RCP", callback_data="obj_all")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")],
    ])

def services_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏠 Подбор недвижимости", callback_data="svc:podbor")],
        [InlineKeyboardButton(text="🤝 Продажа по договору", callback_data="svc:prodazha")],
        [InlineKeyboardButton(text="📊 Оценка недвижимости", callback_data="svc:ocenka")],
        [InlineKeyboardButton(text="💬 Консультация — 5000 сом", callback_data="svc:consult")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")],
    ])

def lead_service_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏠 Подбор недвижимости", callback_data="lead_svc:podbor")],
        [InlineKeyboardButton(text="🤝 Продажа недвижимости", callback_data="lead_svc:prodazha")],
        [InlineKeyboardButton(text="📊 Оценка недвижимости", callback_data="lead_svc:ocenka")],
        [InlineKeyboardButton(text="💬 Консультация (5000 сом)", callback_data="lead_svc:consult")],
        [InlineKeyboardButton(text="⬅️ Отмена", callback_data="menu")],
    ])

def back_to_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")],
    ])

def back_to_rcp() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ К объектам RCP", callback_data="rcp_objects")],
        [InlineKeyboardButton(text="🏠 В меню", callback_data="menu")],
    ])

def contacts_menu() -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="🟢 WhatsApp", url=wa_url("Здравствуйте, Санжар!"))]]
    if TG_USERNAME:
        rows.append([InlineKeyboardButton(text="✈️ Telegram", url=f"https://t.me/{TG_USERNAME}")])
    rows.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def mortgage_start_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🧮 Рассчитать", callback_data="mortgage_calc")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")],
    ])

def mortgage_cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="mortgage_start")],
    ])

def lead_confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Отправить", callback_data="lead_submit")],
        [InlineKeyboardButton(text="✏️ Исправить", callback_data="lead_restart")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="menu")],
    ])

# --- News ---
async def fetch_news(limit: int = 6):
    now = time.time()
    if _news_cache["items"] and now - _news_cache["ts"] < NEWS_TTL:
        return _news_cache["items"]
    try:
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(NEWS_URL, headers={"User-Agent": "Mozilla/5.0"}) as resp:
                resp.raise_for_status()
                xml_text = await resp.text()
        root = ET.fromstring(xml_text)
        items = []
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or "").strip()
            if title and link:
                items.append((title, link))
            if len(items) >= limit:
                break
        if items:
            _news_cache.update(ts=now, items=items)
        return items or _news_cache["items"]
    except Exception as e:
        logging.warning("Не удалось получить новости: %s", e)
        return _news_cache["items"]

def back_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Обновить", callback_data="news")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")],
    ])

async def build_news_text() -> str:
    items = await fetch_news()
    if not items:
        return "Не удалось загрузить новости. Попробуйте позже."
    lines = ["📰 <b>Актуальные новости о недвижимости Кыргызстана</b>\n"]
    for title, link in items:
        lines.append(f'• <a href="{html.escape(link, quote=True)}">{html.escape(title)}</a>')
    return "\n".join(lines)

# --- Text Builders ---
def contacts_text() -> str:
    return (
        f"📞 <b>Контакты</b>\n\n"
        f"Риелтор: {REALTOR_NAME}\n"
        f"Телефон / WhatsApp: <code>{PHONE_DISPLAY}</code>\n\n"
        "Нажмите кнопку ниже, чтобы сразу написать в WhatsApp."
    )

def rcp_info_text() -> str:
    i = RCP_INFO
    return (
        f"🏙 <b>{i['name']}</b> — {i['location']}\n\n"
        f"👷 <b>Девелопер:</b> {i['developer']}\n"
        f"🏛 <b>Архитектор:</b> {i['architect']}\n"
        f"🌳 <b>Ландшафтный дизайн:</b> {i['landscape']}\n"
        f"🏢 <b>Управляющая компания:</b> {i['management']}\n\n"
        f"📐 <b>Параметры проекта:</b>\n"
        f"• Общая площадь: <b>{i['total_area_ha']} га</b>\n"
        f"• Зелёные насаждения: <b>{i['green_percent']}%</b> ({i['park_area_ha']} га парка)\n"
        f"• Общая строительная площадь: <b>{i['total_build_area_m2']:,} м²</b>\n"
        f"• Площадь земельного участка: <b>{i['land_area_m2']:,} м²</b>\n"
        f"• Этажность: <b>{i['floors']} этажей</b> + {i['basement_floors']} подземных\n"
        f"• Всего квартир: <b>{i['total_apartments']}</b>\n"
        f"• Типы квартир: {', '.join(i['apartment_types'])}\n\n"
        f"🌐 <b>Сайт:</b> {i['website']}\n"
        f"📞 <b>Телефон:</b> {i['phone']}\n"
        f"🟢 <b>WhatsApp:</b> {i['whatsapp']}"
    )

def essence_info_text() -> str:
    i = THE_ESSENCE_INFO
    apt_lines = []
    for key, v in i['apartment_types'].items():
        apt_lines.append(f"• {v['name']}: ~{v['area_m2']} м², {v['per_floor']} кв./этаж × {v['floors']} этажей")
    apt_text = "\n".join(apt_lines)
    feat_text = "\n".join([f"• {f}" for f in i['features']])
    ext_text = "\n".join([f"• {f}" for f in i['infrastructure_external']])
    int_text = "\n".join([f"• {f}" for f in i['infrastructure_internal']])
    return (
        f"💎 <b>{i['name']}</b> — {i['description']}\n\n"
        f"📐 <b>Параметры квартала:</b>\n"
        f"• Площадь: <b>{i['area_ha']} га</b>\n"
        f"• Общая строительная площадь: <b>{i['total_build_area_m2']:,} м²</b>\n"
        f"• Плотность застройки: <b>{i['density_percent']}%</b>\n"
        f"• Торговые/сервисные площади: <b>{i['commercial_area_m2']:,} м²</b>\n"
        f"• Башен: <b>{i['towers']}</b> ({i['tower_shape']})\n"
        f"• Этажность: <b>{i['floors']} этажей</b>\n"
        f"• Всего квартир: <b>{i['total_apartments']}</b>\n\n"
        f"🏠 <b>Типология квартир:</b>\n{apt_text}\n\n"
        f"✨ <b>Особенности квартир:</b>\n{feat_text}\n\n"
        f"🏞 <b>Внешняя инфраструктура (All-in-One):</b>\n{ext_text}\n\n"
        f"🔐 <b>Внутренняя инфраструктура (только для жителей):</b>\n{int_text}\n\n"
        f"🎓 <b>Образование:</b> {i['education']}\n"
        f"🏥 <b>Медицина:</b> {i['medical']}\n"
        f"🏢 <b>Офисные башни:</b> {i['office_towers']}\n\n"
        f"🏛 Архитектор: {i['architect']} | 🌳 Ландшафт: {i['landscape']} | 🏢 Управление: {i['management']}"
    )

def mortgage_result_text(price: int, down: int, years: int, rate: float) -> str:
    loan = price - down
    monthly_rate = rate / 100 / 12
    months = years * 12
    if monthly_rate > 0:
        payment = loan * monthly_rate * (1 + monthly_rate) ** months / ((1 + monthly_rate) ** months - 1)
    else:
        payment = loan / months
    total_payment = payment * months
    overpay = total_payment - loan
    return (
        f"🧮 <b>Результат расчёта ипотеки</b>\n\n"
        f"💰 Стоимость объекта: <b>{price:,} сом</b>\n"
        f"💵 Первоначальный взнос: <b>{down:,} сом</b> ({down/price*100:.1f}%)\n"
        f"🏦 Сумма кредита: <b>{loan:,} сом</b>\n"
        f"📅 Срок: <b>{years} лет</b> ({months} мес.)\n"
        f"📊 Ставка: <b>{rate}%</b> годовых\n\n"
        f"💸 <b>Ежемесячный платёж: {payment:,.0f} сом</b>\n"
        f"💳 Всего выплат за {years} лет: <b>{total_payment:,.0f} сом</b>\n"
        f"📈 Переплата: <b>{overpay:,.0f} сом</b>"
    )

# --- Router ---
router = Router()

# --- Handlers ---
WELCOME = (
    f"Здравствуйте! 👋\n"
    f"Я бот риелтора <b>{REALTOR_NAME}</b> — менеджера Royal Central Park.\n\n"
    "Помогаю с покупкой, продажей и арендой недвижимости в Бишкеке. "
    "Выберите, что вас интересует:"
)

@router.message(CommandStart())
async def cmd_start(message: Message):
    await message.answer(WELCOME, reply_markup=main_menu())

@router.message(Command("news"))
async def cmd_news(message: Message):
    text = await build_news_text()
    await message.answer(text, reply_markup=back_menu(), disable_web_page_preview=True)

@router.message(Command("contacts"))
async def cmd_contacts(message: Message):
    await message.answer(contacts_text(), reply_markup=contacts_menu())

@router.message(Command("rcp"))
async def cmd_rcp(message: Message):
    await message.answer(rcp_info_text(), reply_markup=back_to_menu())

@router.message(Command("essence"))
async def cmd_essence(message: Message):
    await message.answer(essence_info_text(), reply_markup=back_to_menu())

@router.message(Command("mortgage"))
async def cmd_mortgage(message: Message, state: FSMContext):
    await state.set_state(MortgageCalc.price)
    await message.answer(
        "🧮 <b>Ипотечный калькулятор</b>\n\n"
        "Введите стоимость объекта в сомах (например: 5000000):",
        reply_markup=mortgage_cancel_kb()
    )

@router.callback_query(F.data == "menu")
async def cb_menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text(WELCOME, reply_markup=main_menu())
    await call.answer()

@router.callback_query(F.data == "services")
async def cb_services(call: CallbackQuery):
    await call.message.edit_text("🛎 <b>Услуги</b>\nВыберите услугу:", reply_markup=services_menu())
    await call.answer()

@router.callback_query(F.data == "rcp_objects")
async def cb_rcp_objects(call: CallbackQuery):
    await call.message.edit_text("🏘 <b>Объекты Royal Central Park</b>\nВыберите:", reply_markup=rcp_objects_menu())
    await call.answer()

@router.callback_query(F.data == "rcp_info")
async def cb_rcp_info(call: CallbackQuery):
    await call.message.edit_text(rcp_info_text(), reply_markup=back_to_menu())
    await call.answer()

@router.callback_query(F.data == "essence_info")
async def cb_essence_info(call: CallbackQuery):
    await call.message.edit_text(essence_info_text(), reply_markup=back_to_menu())
    await call.answer()

@router.callback_query(F.data == "obj_essence")
async def cb_obj_essence(call: CallbackQuery):
    await call.message.edit_text(essence_info_text(), reply_markup=back_to_rcp())
    await call.answer()

@router.callback_query(F.data == "obj_all")
async def cb_obj_all(call: CallbackQuery):
    await call.message.edit_text(
        "🏗 <b>Все объекты RCP</b>\n\n"
        "На данный момент в продаже:\n"
        "• The Essence — квартал премиум-класса (35 эт., 3104 кв.)\n"
        "• Остальные этапы — в подготовке\n\n"
        "Для получения актуального прайс-листа и доступных квартир "
        "оставьте заявку или напишите в WhatsApp.",
        reply_markup=back_to_rcp()
    )
    await call.answer()

@router.callback_query(F.data == "news")
async def cb_news(call: CallbackQuery):
    text = await build_news_text()
    try:
        await call.message.edit_text(text, reply_markup=back_menu(), disable_web_page_preview=True)
    except Exception:
        pass
    await call.answer()

@router.callback_query(F.data == "contacts")
async def cb_contacts(call: CallbackQuery):
    await call.message.edit_text(contacts_text(), reply_markup=contacts_menu())
    await call.answer()

@router.callback_query(F.data.startswith("svc:"))
async def cb_service(call: CallbackQuery):
    key = call.data.split(":", 1)[1]
    services = {
        "podbor": ("🏠 Подбор недвижимости", "Подберу квартиру, дом или коммерческое помещение под ваш бюджет и задачи.", "Здравствуйте, Санжар! Интересует подбор недвижимости."),
        "prodazha": ("🤝 Продажа недвижимости по договору", "Продажа вашего объекта на официальных условиях по договору: оценка, реклама, показы, переговоры.", "Здравствуйте, Санжар! Хочу продать недвижимость по договору."),
        "ocenka": ("📊 Оценка недвижимости", "Определю реальную рыночную стоимость вашего объекта с учётом района, состояния и актуальных цен.", "Здравствуйте, Санжар! Нужна оценка недвижимости."),
        "consult": ("💬 Платная консультация — 5000 сом", "Индивидуальная консультация по покупке, продаже или инвестициям в недвижимость.", "Здравствуйте, Санжар! Хочу записаться на платную консультацию (5000 сом)."),
    }
    if key not in services:
        await call.answer()
        return
    title, desc, wa_text = services[key]
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🟢 Заказать в WhatsApp", url=wa_url(wa_text))],
        [InlineKeyboardButton(text="⬅️ К услугам", callback_data="services")],
        [InlineKeyboardButton(text="🏠 В меню", callback_data="menu")],
    ])
    await call.message.edit_text(f"<b>{title}</b>\n\n{desc}", reply_markup=kb)
    await call.answer()

# --- Lead Form ---
@router.callback_query(F.data == "lead_start")
async def cb_lead_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(LeadForm.choosing_service)
    await call.message.edit_text(
        "📝 <b>Оставьте заявку</b>\n\n"
        "Выберите, что вас интересует:",
        reply_markup=lead_service_kb()
    )
    await call.answer()

@router.callback_query(F.data.startswith("lead_svc:"))
async def cb_lead_service(call: CallbackQuery, state: FSMContext):
    svc = call.data.split(":", 1)[1]
    await state.update_data(service_type=svc)
    await state.set_state(LeadForm.fio)
    await call.message.edit_text(
        f"📝 <b>Заявка: {svc}</b>\n\n"
        "Введите ваше <b>ФИО полностью</b>:",
        reply_markup=back_to_menu()
    )
    await call.answer()

@router.message(LeadForm.fio)
async def lead_fio(message: Message, state: FSMContext):
    await state.update_data(fio=message.text.strip())
    await state.set_state(LeadForm.phone)
    await message.answer(
        "📞 Введите ваш <b>номер телефона</b> (в любом формате):",
        reply_markup=back_to_menu()
    )

@router.message(LeadForm.phone)
async def lead_phone(message: Message, state: FSMContext):
    await state.update_data(phone=message.text.strip())
    await state.set_state(LeadForm.budget)
    await message.answer(
        "💰 Укажите ваш <b>бюджет</b> в сомах (примерно):\n"
        "Например: 5000000 или \"от 3 до 7 млн\"",
        reply_markup=back_to_menu()
    )

@router.message(LeadForm.budget)
async def lead_budget(message: Message, state: FSMContext):
    await state.update_data(budget=message.text.strip())
    await state.set_state(LeadForm.preferences)
    await message.answer(
        "🏠 Опишите <b>пожелания</b>:\n"
        "Район, тип недвижимости, кол-во комнат, этажность, сроки и т.д.",
        reply_markup=back_to_menu()
    )

@router.message(LeadForm.preferences)
async def lead_preferences(message: Message, state: FSMContext):
    await state.update_data(preferences=message.text.strip())
    await state.set_state(LeadForm.timeline)
    await message.answer(
        "⏰ Какие <b>сроки</b> планируете?\n"
        "Например: «Срочно, в течение месяца» или «В ближайшие 3-6 месяцев»",
        reply_markup=back_to_menu()
    )

@router.message(LeadForm.timeline)
async def lead_timeline(message: Message, state: FSMContext):
    await state.update_data(timeline=message.text.strip())
    data = await state.get_data()
    
    svc_names = {
        "podbor": "🏠 Подбор недвижимости",
        "prodazha": "🤝 Продажа недвижимости",
        "ocenka": "📊 Оценка недвижимости",
        "consult": "💬 Консультация (5000 сом)",
    }
    svc_name = svc_names.get(data['service_type'], data['service_type'])
    
    summary = (
        f"📋 <b>Проверьте данные заявки:</b>\n\n"
        f"🔹 Услуга: {svc_name}\n"
        f"👤 ФИО: {data['fio']}\n"
        f"📞 Телефон: {data['phone']}\n"
        f"💰 Бюджет: {data['budget']}\n"
        f"🏠 Пожелания: {data['preferences']}\n"
        f"⏰ Сроки: {data['timeline']}\n\n"
        "Всё верно?"
    )
    await state.set_state(LeadForm.confirm)
    await message.answer(summary, reply_markup=lead_confirm_kb())

@router.callback_query(F.data == "lead_submit")
async def cb_lead_submit(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    user = call.from_user
    
    import json
    lead_data = json.dumps({
        "fio": data['fio'],
        "phone": data['phone'],
        "budget": data['budget'],
        "preferences": data['preferences'],
        "timeline": data['timeline'],
    }, ensure_ascii=False)
    
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO leads (user_id, username, first_name, last_name, service_type, data) VALUES (?, ?, ?, ?, ?, ?)",
            (user.id, user.username, user.first_name, user.last_name, data['service_type'], lead_data)
        )
        await db.commit()
    
    # Send to realtor via Telegram (if username set)
    if TG_USERNAME:
        try:
            bot = call.bot
            svc_names = {
                "podbor": "🏠 Подбор недвижимости",
                "prodazha": "🤝 Продажа недвижимости",
                "ocenka": "📊 Оценка недвижимости",
                "consult": "💬 Консультация (5000 сом)",
            }
            svc_name = svc_names.get(data['service_type'], data['service_type'])
            text = (
                f"🆕 <b>Новая заявка от бота</b>\n\n"
                f"🔹 Услуга: {svc_name}\n"
                f"👤 ФИО: {data['fio']}\n"
                f"📞 Телефон: {data['phone']}\n"
                f"💰 Бюджет: {data['budget']}\n"
                f"🏠 Пожелания: {data['preferences']}\n"
                f"⏰ Сроки: {data['timeline']}\n\n"
                f"👤 От: @{user.username or '—'} (ID: {user.id})"
            )
            await bot.send_message(f"@{TG_USERNAME}", text)
        except Exception as e:
            logging.warning("Не удалось отправить уведомление риелтору: %s", e)
    
    await state.clear()
    await call.message.edit_text(
        "✅ <b>Заявка успешно отправлена!</b>\n\n"
        f"Риелтор {REALTOR_NAME} свяжется с вами в ближайшее время.\n\n"
        "Вы также можете написать напрямую в WhatsApp:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🟢 Написать в WhatsApp", url=wa_url("Здравствуйте, Санжар! Оставил заявку через бота."))],
            [InlineKeyboardButton(text="🏠 В меню", callback_data="menu")],
        ])
    )
    await call.answer()

@router.callback_query(F.data == "lead_restart")
async def cb_lead_restart(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb_lead_start(call, state)

# --- Mortgage Calculator ---
@router.callback_query(F.data == "mortgage_start")
async def cb_mortgage_start(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(MortgageCalc.price)
    await call.message.edit_text(
        "🧮 <b>Ипотечный калькулятор</b>\n\n"
        "Введите стоимость объекта в сомах (например: 5000000):",
        reply_markup=mortgage_cancel_kb()
    )
    await call.answer()

@router.callback_query(F.data == "mortgage_calc")
async def cb_mortgage_calc(call: CallbackQuery, state: FSMContext):
    await state.set_state(MortgageCalc.price)
    await call.message.edit_text(
        "🧮 <b>Ипотечный калькулятор</b>\n\n"
        "Введите стоимость объекта в сомах (например: 5000000):",
        reply_markup=mortgage_cancel_kb()
    )
    await call.answer()

@router.message(MortgageCalc.price)
async def mortgage_price(message: Message, state: FSMContext):
    try:
        price = int(message.text.replace(" ", "").replace(",", ""))
        if price <= 0:
            raise ValueError
    except ValueError:
        await message.answer("❌ Введите корректную сумму (число), например: 5000000")
        return
    await state.update_data(price=price)
    await state.set_state(MortgageCalc.down_payment)
    await message.answer(
        f"💰 Стоимость: <b>{price:,} сом</b>\n\n"
        "Введите <b>первоначальный взнос</b> в сомах или процентах:\n"
        "Примеры: 1000000 или 20%",
        reply_markup=mortgage_cancel_kb()
    )

@router.message(MortgageCalc.down_payment)
async def mortgage_down(message: Message, state: FSMContext):
    text = message.text.strip().replace(" ", "")
    data = await state.get_data()
    price = data['price']
    
    try:
        if text.endswith("%"):
            percent = float(text[:-1])
            if not (0 < percent <= 100):
                raise ValueError
            down = int(price * percent / 100)
        else:
            down = int(text.replace(",", ""))
            if not (0 < down < price):
                raise ValueError
    except ValueError:
        await message.answer("❌ Введите корректный первоначальный взнос (число или %), например: 1000000 или 20%")
        return
    
    await state.update_data(down_payment=down)
    await state.set_state(MortgageCalc.term_years)
    await message.answer(
        f"💰 Стоимость: <b>{price:,} сом</b>\n"
        f"💵 Первоначальный взнос: <b>{down:,} сом</b> ({down/price*100:.1f}%)\n\n"
        "Введите <b>срок кредита в годах</b> (например: 15):",
        reply_markup=mortgage_cancel_kb()
    )

@router.message(MortgageCalc.term_years)
async def mortgage_term(message: Message, state: FSMContext):
    try:
        years = int(message.text.strip())
        if not (1 <= years <= 30):
            raise ValueError
    except ValueError:
        await message.answer("❌ Введите корректный срок (1-30 лет)")
        return
    await state.update_data(term_years=years)
    await state.set_state(MortgageCalc.rate)
    data = await state.get_data()
    await message.answer(
        f"💰 Стоимость: <b>{data['price']:,} сом</b>\n"
        f"💵 Первоначальный взнос: <b>{data['down_payment']:,} сом</b>\n"
        f"📅 Срок: <b>{years} лет</b>\n\n"
        "Введите <b>процентную ставку</b> годовых (например: 14.5):",
        reply_markup=mortgage_cancel_kb()
    )

@router.message(MortgageCalc.rate)
async def mortgage_rate(message: Message, state: FSMContext):
    try:
        rate = float(message.text.strip().replace(",", "."))
        if not (0 <= rate <= 50):
            raise ValueError
    except ValueError:
        await message.answer("❌ Введите корректную ставку (0-50%)")
        return
    
    data = await state.get_data()
    result = mortgage_result_text(
        data['price'],
        data['down_payment'],
        data['term_years'],
        rate
    )
    await state.clear()
    await message.answer(result, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Новый расчёт", callback_data="mortgage_start")],
        [InlineKeyboardButton(text="🏠 В меню", callback_data="menu")],
    ]))

# --- Main ---
async def main():
    if not BOT_TOKEN:
        raise SystemExit("Укажите BOT_TOKEN в файле .env (токен от @BotFather)")
    await init_db()
    logging.basicConfig(level=logging.INFO)
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())