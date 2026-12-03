import os
import sys
import asyncio
import logging
import qrcode
from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.tl.types import User
from telethon.errors import SessionPasswordNeededError

# UTF-8 chiqishini ta'minlash (Windows terminali xatolarining oldini olish uchun)
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

import config
import ai_handler

# Log sozlamalari
logging.basicConfig(
    format="[%(asctime)s] %(levelname)s: %(message)s",
    level=logging.INFO,
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger("PersonalAssistant")

# Telethon mijozini yaratish
telegram_session = (
    StringSession(config.TELEGRAM_SESSION_STRING)
    if config.TELEGRAM_SESSION_STRING
    else config.SESSION_NAME
)
client = TelegramClient(telegram_session, config.API_ID, config.API_HASH)

# Har bir shaxsiy chat bo'yicha kutish navbati va holati
pending_batches: dict[int, list] = {}
pending_tasks: dict[int, asyncio.Task] = {}
pending_generations: dict[int, int] = {}
last_owner_activity: dict[int, float] = {}


def _get_sender_name(sender, chat_id: int) -> str:
    """Yuboruvchining ko'rinadigan ismini aniqlaydi."""
    if not sender:
        return f"Foydalanuvchi ({chat_id})"
    first_name = getattr(sender, 'first_name', '') or ''
    last_name = getattr(sender, 'last_name', '') or ''
    full_name = f"{first_name} {last_name}".strip()
    if full_name:
        return full_name
    username = getattr(sender, 'username', '')
    return username if username else f"Foydalanuvchi ({chat_id})"


def _is_blocked_bot_or_service(sender, event) -> bool:
    """Yuboruvchi bot, servis akkaunti yoki avtomatlashtirilgan tizim ekanligini qat'iy tekshiradi."""
    if event.chat_id in config.IGNORED_CHAT_IDS:
        return True
    if sender is None or not isinstance(sender, User):
        return True
    if any(
        getattr(sender, flag, False)
        for flag in ("is_self", "bot", "support", "deleted", "scam", "fake")
    ):
        return True

    username = (getattr(sender, "username", "") or "").strip().lower()
    if username and (username in config.IGNORED_USERNAMES or username.endswith("bot")):
        return True

    msg = getattr(event, "message", None)
    if msg is not None:
        if getattr(msg, "via_bot_id", None) is not None:
            return True
        if getattr(msg, "reply_markup", None) is not None:
            return True

    raw_text = (getattr(event, "raw_text", "") or "").strip()
    if raw_text.startswith("/"):
        return True

    return False


async def _resolve_sender(event):
    """Yuboruvchi obyektini ishonchli tarzda oladi (cache bo'lmasa API'dan so'raydi)."""
    sender = None
    try:
        sender = await event.get_sender()
    except Exception as err:
        logger.warning(f"Yuboruvchi ma'lumotlarini olishda ogohlantirish: {err}")

    if sender is None:
        try:
            sender = await event.get_chat()
        except Exception:
            pass

    if sender is None:
        try:
            sender = await client.get_entity(event.chat_id)
        except Exception as err:
            logger.warning(f"Entity olishda ogohlantirish (chat_id={event.chat_id}): {err}")

    return sender


def _format_sender_info(sender, sender_name: str) -> str:
    """Yuboruvchi haqidagi qisqacha profil ma'lumotini tayyorlaydi."""
    username = getattr(sender, "username", None)
    is_contact = bool(getattr(sender, "contact", False))
    parts = [f"Ism: {sender_name}"]
    if username:
        parts.append(f"Username: @{username}")
    parts.append(f"Kontaktlarda: {'Ha' if is_contact else 'Yoq'}")
    return " | ".join(parts)


def _summarize_history_message(msg) -> str:
    """Tarixdagi bitta xabarni qisqa va tushunarli ko'rinishga keltiradi."""
    tags = []
    if getattr(msg, "voice", None) or getattr(msg, "audio", None):
        tags.append("[Ovozli xabar]")
    elif getattr(msg, "video_note", None):
        tags.append("[Dumaloq video]")
    elif getattr(msg, "video", None):
        tags.append("[Video]")
    elif getattr(msg, "photo", None):
        tags.append("[Rasm]")
    elif getattr(msg, "sticker", None):
        tags.append("[Stiker]")
    elif getattr(msg, "document", None):
        tags.append("[Fayl]")

    text = (getattr(msg, "raw_text", "") or "").strip()
    if len(text) > 350:
        text = text[:350] + "..."

    if tags and text:
        return f"{' '.join(tags)} {text}"
    if tags:
        return " ".join(tags)
    return text


async def _fetch_chat_history(chat_id: int, sender_name: str, exclude_ids: set[int]) -> str:
    """Shaxsiy chatdagi oxirgi yozishmalar tarixini (eskidan yangiga) qaytaradi."""
    try:
        messages = await client.get_messages(chat_id, limit=config.HISTORY_LIMIT)
        if not messages:
            return ""

        lines = []
        for msg in reversed(messages):
            if getattr(msg, "id", None) in exclude_ids:
                continue
            summary = _summarize_history_message(msg)
            if not summary:
                continue

            msg_date = getattr(msg, "date", None)
            time_str = msg_date.astimezone().strftime("%Y-%m-%d %H:%M") if msg_date else ""
            author = f"Men ({config.OWNER_NAME})" if getattr(msg, "out", False) else sender_name
            prefix = f"[{time_str}] " if time_str else ""
            lines.append(f"{prefix}{author}: {summary}")

        return "\n".join(lines[-15:])
    except Exception as err:
        logger.warning(f"Suhbat tarixini olishda ogohlantirish (chat_id={chat_id}): {err}")
        return ""


def _is_image_event(event) -> bool:
    """Xabar rasm (photo yoki image document) ekanligini tekshiradi."""
    if event.photo:
        return True
    if event.document and event.file and event.file.mime_type:
        return event.file.mime_type.startswith("image/")
    return False


async def _owner_already_replied(chat_id: int, batch_start_time: float) -> bool:
    """Kutish yoki tahlil jarayonida akkaunt egasi o'zi javob bergan-bermaganini tekshiradi."""
    if last_owner_activity.get(chat_id, 0.0) >= batch_start_time:
        return True
    try:
        latest = await client.get_messages(chat_id, limit=1)
        if latest and latest[0].out:
            return True
    except Exception as err:
        logger.warning(f"Chatdagi oxirgi xabarni tekshirishda ogohlantirish: {err}")
    return False


async def _extract_event_content(event, sender_name: str) -> str:
    """Matn, ovozli xabar, video/dumaloq video yoki rasmdan AI uchun mazmun ajratib oladi."""
    # 1. Ovozli xabar (Voice message) yoki Audio
    if event.voice or event.audio:
        logger.info(f"[{sender_name}] dan ovozli xabar keldi, yuklab olinmoqda...")
        mime_type = event.file.mime_type if (event.file and event.file.mime_type) else "audio/ogg"
        media_bytes = await event.download_media(file=bytes)

        if media_bytes:
            logger.info("Ovoz Gemini orqali yuqori aniqlikda eshitilmoqda...")
            transcription = await ai_handler.transcribe_audio(media_bytes, mime_type=mime_type)
            if transcription.strip():
                content = f"[Audio Transcription: {transcription}]"
            else:
                content = "[Audio Transcription: (Ovoz eshitilmadi yoki bo'sh)]"
            logger.info(f"Ovoz transkripsiyasi: {transcription}")
        else:
            content = "[Audio Transcription: (Ovozni yuklab bo'lmadi)]"

        if event.raw_text:
            content += f"\nIzoh: {event.raw_text.strip()}"
        return content

    # 2. Dumaloq video xabar (Video Note) yoki oddiy Video
    if event.video_note or event.video:
        media_type_label = "dumaloq video xabar (video note)" if event.video_note else "video"
        logger.info(f"[{sender_name}] dan {media_type_label} keldi, yuklab olinmoqda...")
        mime_type = event.file.mime_type if (event.file and event.file.mime_type) else "video/mp4"
        media_bytes = await event.download_media(file=bytes)

        if media_bytes:
            logger.info("Video Gemini orqali yuqori aniqlikda ko'rilmoqda va ovozi eshitilmoqda...")
            analysis = await ai_handler.analyze_video_note(media_bytes, mime_type=mime_type)
            if analysis.strip():
                content = f"[{media_type_label.capitalize()} tahlili]:\n{analysis}"
            else:
                content = f"[{media_type_label.capitalize()}: (Videoni tahlil qilishda xatolik bo'ldi)]"
            logger.info(f"Video tahlil natijasi:\n{analysis}")
        else:
            content = f"[{media_type_label.capitalize()}: (Videoni yuklab bo'lmadi)]"

        if event.raw_text:
            content += f"\nIzoh: {event.raw_text.strip()}"
        return content

    # 3. Rasm (Photo yoki rasm hujjat)
    if _is_image_event(event):
        logger.info(f"[{sender_name}] dan rasm keldi, yuklab olinmoqda...")
        mime_type = (
            event.file.mime_type
            if (event.file and event.file.mime_type and event.file.mime_type.startswith("image/"))
            else "image/jpeg"
        )
        media_bytes = await event.download_media(file=bytes)

        if media_bytes:
            logger.info("Rasm Gemini orqali yuqori aniqlikda tahlil qilinmoqda...")
            analysis = await ai_handler.analyze_image(media_bytes, mime_type=mime_type)
            if analysis.strip():
                content = f"[Rasm tahlili]:\n{analysis}"
            else:
                content = "[Rasm: (Rasmni tahlil qilishda xatolik bo'ldi)]"
            logger.info(f"Rasm tahlil natijasi:\n{analysis}")
        else:
            content = "[Rasm: (Rasmni yuklab bo'lmadi)]"

        if event.raw_text:
            content += f"\nIzoh: {event.raw_text.strip()}"
        return content

    # 4. Oddiy matnli xabar
    if event.raw_text:
        text = event.raw_text.strip()
        logger.info(f"Matnli xabar: {text}")
        return text

    return ""


async def _delayed_reply(chat_id: int, generation: int, batch_start_time: float):
    """Belgilangan kutish vaqtidan so'ng, agar egasi javob bermagan bo'lsa, AI javobini yuboradi."""
    try:
        await asyncio.sleep(config.REPLY_DELAY_SECONDS)

        if pending_generations.get(chat_id) != generation:
            return

        batch = pending_batches.pop(chat_id, [])
        pending_tasks.pop(chat_id, None)
        if not batch:
            return

        last_event, sender_name, sender = batch[-1]

        if await _owner_already_replied(chat_id, batch_start_time):
            logger.info(f"[{sender_name}] chatiga egasi o'zi javob berdi, avtomatik javob yuborilmadi.")
            return

        contents = []
        exclude_ids = set()
        for ev, s_name, _ in batch:
            msg_id = getattr(ev, "id", None)
            if msg_id is not None:
                exclude_ids.add(msg_id)
            part = await _extract_event_content(ev, s_name)
            if part.strip():
                contents.append(part.strip())

        combined_content = "\n\n".join(contents)
        if not combined_content.strip():
            logger.info("Xabarda matn yoki audio/video/rasm mavjud emas, javob berilmadi.")
            return

        chat_history = await _fetch_chat_history(chat_id, sender_name, exclude_ids)
        sender_info = _format_sender_info(sender, sender_name)

        async with client.action(chat_id, 'typing'):
            try:
                await client.send_read_acknowledge(chat_id, last_event.message)
            except Exception:
                pass

            reply_text = await ai_handler.generate_reply(
                sender_name=sender_name,
                message_content=combined_content,
                chat_history=chat_history,
                sender_info=sender_info,
            )

        if reply_text == "NO_REPLY":
            logger.info(f"[{sender_name}] avtomat/bot deb aniqlandi, javob yuborilmadi.")
            return

        if await _owner_already_replied(chat_id, batch_start_time):
            logger.info(f"Javob tayyorlanayotganda [{sender_name}] chatiga egasi yozdi, AI javobi bekor qilindi.")
            return

        if reply_text:
            await last_event.reply(reply_text)
            logger.info(f"Javob yuborildi [{sender_name}]: {reply_text}")

    except asyncio.CancelledError:
        logger.info(f"Kutish taymeri bekor qilindi (chat_id={chat_id}).")
    except Exception as e:
        logger.error(f"Xabarga ishlov berishda xatolik yuz berdi: {e}", exc_info=True)

async def login_with_qr(tg_client):
    """
    QR-kod orqali Telegram akkauntga tez va oson ulanish.
    SMS yoki kod kutish talab qilinmaydi.
    """
    qr_path = "telegram_qr.png"
    qr_login = await tg_client.qr_login()
    
    img = qrcode.make(qr_login.url)
    img.save(qr_path)
    
    print("\n" + "=" * 60)
    print("📲 TELEGRAM QR-KOD ORQALI KIRISH")
    print("=" * 60)
    print("1. Telefoningizda Telegram ilovasini oching")
    print("2. Sozlamalar (Settings) -> Qurilmalar (Devices) bo'limiga kiring")
    print("3. 'Qurilmani ulash' (Link Desktop Device) tugmasini bosing")
    print("4. Ekranda ochilgan 'telegram_qr.png' rasmidagi QR-kodni skanerlang")
    print("=" * 60 + "\n")
    
    try:
        os.startfile(qr_path)
    except Exception:
        logger.info(f"QR-kod fayli: {os.path.abspath(qr_path)}")

    user = None
    while not user:
        try:
            user = await qr_login.wait()
        except asyncio.TimeoutError:
            logger.info("QR-kod yangilanmoqda...")
            await qr_login.recreate()
            img = qrcode.make(qr_login.url)
            img.save(qr_path)
        except SessionPasswordNeededError:
            print("\nIkki bosqichli autentifikatsiya paroli talab qilinadi.")
            password = input("Iltimos, Telegram parolingizni kiriting: ")
            user = await tg_client.sign_in(password=password)
            break

    if os.path.exists(qr_path):
        try:
            os.remove(qr_path)
        except Exception:
            pass

    return user

async def ensure_authorized():
    """
    Foydalanuvchi akkauntini tekshirish va avtorizatsiya qilish.
    """
    await client.connect()
    if not await client.is_user_authorized():
        if os.getenv("RENDER") or config.TELEGRAM_SESSION_STRING:
            raise RuntimeError(
                "Telegram session topilmadi. Render uchun TELEGRAM_SESSION_STRING "
                "environment variable sozlang."
            )
        print("\n" + "-" * 50)
        print("Telegram akkauntga kirish usulini tanlang:")
        print("1. QR-kod orqali (Tavsiya etiladi - kod/SMS kutish shart emas!)")
        print("2. Telefon raqam orqali")
        print("-" * 50)
        
        choice = input("Tanlovingiz (1 yoki 2, standart: 1): ").strip()
        if choice == "2":
            await client.start()
        else:
            await login_with_qr(client)
    else:
        logger.info("Telegram akkaunt sessiyasi tasdiqlangan.")

@client.on(events.NewMessage(outgoing=True, func=lambda e: e.is_private))
async def handle_outgoing_private_message(event):
    """
    Akkaunt egasi o'zi yozganida shu chat uchun kutilayotgan avtomatik javobni bekor qilish.
    """
    chat_id = event.chat_id
    last_owner_activity[chat_id] = asyncio.get_running_loop().time()
    pending_generations[chat_id] = pending_generations.get(chat_id, 0) + 1
    pending_batches.pop(chat_id, None)

    existing_task = pending_tasks.pop(chat_id, None)
    if existing_task and not existing_task.done():
        existing_task.cancel()
        logger.info(f"Egasi o'zi xabar yozdi (chat_id={chat_id}), kutilayotgan AI javob bekor qilindi.")


@client.on(events.NewMessage(incoming=True, func=lambda e: e.is_private))
async def handle_incoming_private_message(event):
    """
    Shaxsiy yozishmalarga kelgan matn, ovozli, dumaloq video va rasm xabarlarni qabul qilish.
    """
    try:
        # O'zimiz yuborgan xabarlarni e'tiborsiz qoldirish
        if event.out:
            return

        # Yuboruvchi ma'lumotlarini ishonchli olish va bot/servislarni filtrlash
        sender = await _resolve_sender(event)
        if _is_blocked_bot_or_service(sender, event):
            logger.info(f"Bot yoki ruxsat etilmagan chat e'tiborsiz qoldirildi (ID: {event.chat_id}).")
            return

        chat_id = event.chat_id
        sender_name = _get_sender_name(sender, chat_id)
        logger.info(
            f"Yangi xabar keldi | Yuboruvchi: {sender_name} (ID: {chat_id}) | "
            f"{config.REPLY_DELAY_SECONDS} soniya kutilmoqda..."
        )

        # Xabarni navbatga qo'shish va kutish taymerini yangilash
        batch = pending_batches.setdefault(chat_id, [])
        batch.append((event, sender_name, sender))

        generation = pending_generations.get(chat_id, 0) + 1
        pending_generations[chat_id] = generation

        existing_task = pending_tasks.pop(chat_id, None)
        if existing_task and not existing_task.done():
            existing_task.cancel()

        batch_start_time = asyncio.get_running_loop().time()
        pending_tasks[chat_id] = asyncio.create_task(
            _delayed_reply(chat_id, generation, batch_start_time)
        )

    except Exception as e:
        logger.error(f"Xabarni navbatga qo'yishda xatolik yuz berdi: {e}", exc_info=True)


async def main():
    logger.info("Telegram Personal Assistant ishga tushirilmoqda...")
    logger.info(f"Egasi: {config.OWNER_NAME} ({config.OWNER_OCCUPATION})")
    logger.info(f"Ish vaqti: {config.OWNER_WORK_HOURS}")
    logger.info(f"Javob berishdan oldingi kutish vaqti: {config.REPLY_DELAY_SECONDS} soniya")

    health_server = await _start_health_server()

    # Telegram mijozini avtorizatsiya qilish
    await ensure_authorized()

    me = await client.get_me()
    logger.info(f"Muvaffaqiyatli ulandi! Akkaunt: {me.first_name} (@{me.username}) | Telefon: +{me.phone}")
    logger.info("Keluvchi xabarlar kutilmoqda... (To'xtatish uchun Ctrl+C bosing)")

    try:
        await client.run_until_disconnected()
    finally:
        health_server.close()
        await health_server.wait_closed()


async def _health_handler(reader, writer):
    """Render/UptimeRobot uchun minimal health endpoint."""
    try:
        await reader.read(2048)
        response = (
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n"
            "Content-Length: 2\r\n"
            "Connection: close\r\n\r\n"
            "OK"
        )
        writer.write(response.encode("ascii"))
        await writer.drain()
    finally:
        writer.close()
        await writer.wait_closed()


async def _start_health_server():
    port = int(os.getenv("PORT", "10000"))
    server = await asyncio.start_server(_health_handler, "0.0.0.0", port)
    logger.info(f"Health server ishga tushdi: 0.0.0.0:{port}")
    return server

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Dastur to'xtatildi.")
