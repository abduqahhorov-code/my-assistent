import os
import logging
import tempfile
from google import genai
from google.genai import types
import config

logger = logging.getLogger(__name__)

# Gemini mijozini initsializatsiya qilish
client = genai.Client(api_key=config.GEMINI_API_KEY)

_MAX_INLINE_BYTES = 15 * 1024 * 1024

# Moliyaviy mavzularda modelga erkin va'da berishiga yo'l qo'ymaslik uchun
# oddiy, deterministik himoya. Bu ayniqsa karta raqami yoki tasdiqlash kodini
# so'raydigan xabarlarni modelga topshirmasdan oldin ushlab qoladi.
_FINANCIAL_KEYWORDS = (
    "qarz", "zayom", "kredit", "pul", "money", "деньги", "займ",
    "o'tkaz", "otkaz", "transfer", "отправь", "перевод", "karta",
    "card", "karta raqam", "karta nomer", "card number", "cvv", "cvc",
    "kod karta", "код карты", "номер карты", "деньги в долг", "одолжи",
)
_CARD_KEYWORDS = (
    "karta", "card", "cvv", "cvc", "карта", "номер карты", "код карты",
)


def _financial_guard(message_content: str) -> str | None:
    """Moliyaviy xabarlarda egasi nomidan umuman javob yubormaydi."""
    text = message_content.casefold()
    if not any(keyword in text for keyword in _FINANCIAL_KEYWORDS):
        return None

    logger.warning("Moliyaviy xabar aniqlandi; egasi nomidan javob yuborilmaydi.")
    return "NO_REPLY"


def _model_candidates(primary: str, fallback: str | None) -> list[str]:
    """Asosiy va zaxira modellarni takrorlanmas ro'yxat sifatida qaytaradi."""
    models = [primary]
    if fallback and fallback != primary:
        models.append(fallback)
    return models


async def _call_gemini(contents, models: list[str], high_resolution: bool = False) -> str:
    """Berilgan modellar zanjiri orqali Gemini'dan javob oladi."""
    gen_config = (
        types.GenerateContentConfig(
            media_resolution=types.MediaResolution.MEDIA_RESOLUTION_HIGH
        )
        if high_resolution
        else None
    )

    last_error = None
    for model_name in models:
        try:
            response = await client.aio.models.generate_content(
                model=model_name,
                contents=contents,
                config=gen_config,
            )
            return response.text.strip() if response.text else ""
        except Exception as e:
            last_error = e
            logger.warning(f"Model '{model_name}' bilan so'rovda xatolik: {e}")

    if last_error:
        raise last_error
    return ""


async def _analyze_media(
    media_bytes: bytes,
    mime_type: str,
    suffix: str,
    prompt: str,
    high_resolution: bool = False,
) -> str:
    """Audio, video yoki rasm faylini (kerak bo'lsa Files API orqali) yuqori sifatda tahlil qiladi."""
    temp_path = None
    uploaded_file = None
    models = _model_candidates(config.GEMINI_MEDIA_MODEL, config.GEMINI_MEDIA_FALLBACK_MODEL)

    try:
        if len(media_bytes) > _MAX_INLINE_BYTES:
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tf:
                tf.write(media_bytes)
                temp_path = tf.name

            uploaded_file = await client.aio.files.upload(
                file=temp_path,
                config={"mime_type": mime_type},
            )
            contents = [uploaded_file, prompt]
        else:
            contents = [
                types.Part.from_bytes(data=media_bytes, mime_type=mime_type),
                prompt,
            ]

        return await _call_gemini(contents, models=models, high_resolution=high_resolution)
    finally:
        if uploaded_file is not None:
            try:
                await client.aio.files.delete(name=uploaded_file.name)
            except Exception:
                pass
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass


async def transcribe_audio(audio_bytes: bytes, mime_type: str = "audio/ogg") -> str:
    """
    Ovozli xabarni (Voice note / Audio) Gemini orqali yuqori aniqlikda matnga o'girish.
    """
    try:
        prompt = (
            "Quyidagi ovozli xabarni maksimal aniqlik bilan, so'zma-so'z to'liq transkripsiya qil.\n"
            "- Tilni asl holicha saqla (O'zbekcha lotin/kirill, Ruscha, Inglizcha yoki aralash nutq).\n"
            "- Ismlar, raqamlar, sanalar, narxlar va texnik atamalarni aniq yoz.\n"
            "- Gapiruvchining ohangi (savol, iltimos, shoshilinch, xursandchilik va h.k.) muhim bo'lsa, "
            "oxirida qisqacha [Ohang: ...] qo'shishing mumkin, lekin o'ylab topilgan so'z qo'shma.\n"
            "Faqat transkripsiya matnini qaytar."
        )
        return await _analyze_media(
            media_bytes=audio_bytes,
            mime_type=mime_type,
            suffix=".ogg",
            prompt=prompt,
            high_resolution=False,
        )
    except Exception as e:
        logger.error(f"Audio transkripsiyasida xatolik: {e}")
        return ""


async def analyze_video_note(video_bytes: bytes, mime_type: str = "video/mp4") -> str:
    """
    Telegram dumaloq video xabarini (Video Note) ham vizual (yuqori aniqlikda),
    ham audio (ovozini eshitib) professional darajada to'liq tahlil qilish.
    """
    try:
        prompt = (
            "Sizga Telegram orqali yuborilgan video xabar (video note yoki video) taqdim etilmoqda.\n"
            "Videoni yuqori aniqlikda diqqat bilan ko'ring va ovozini to'liq eshiting:\n"
            "1. Ovoz: Videoda aytilgan barcha so'zlarni asl tilida (O'zbekcha, Ruscha, Inglizcha yoki aralash) "
            "so'zma-so'z aniq transkripsiya qiling. Raqamlar va ismlarni aniq yozing.\n"
            "2. Vizual: Videoda ko'rsatilgan hamma muhim tafsilotlarni aniq tavsiflang — insonning yuz ifodasi va "
            "imo-ishoralari, kameraga ko'rsatilgan hujjat/ekran/matn (agar matn ko'rinsa, uni aniq o'qib yozing), "
            "buyumlar, harakatlar va atrof-muhit.\n\n"
            "Faqat quyidagi formatda javob bering:\n"
            "Ovoz: <aytilgan so'zlar>\n"
            "Vizual: <videodagi tasvir, ko'rsatilgan matn va narsalar tavsifi>"
        )
        return await _analyze_media(
            media_bytes=video_bytes,
            mime_type=mime_type,
            suffix=".mp4",
            prompt=prompt,
            high_resolution=True,
        )
    except Exception as e:
        logger.error(f"Video tahlilida xatolik: {e}")
        return ""


async def analyze_image(image_bytes: bytes, mime_type: str = "image/jpeg") -> str:
    """
    Yuborilgan rasm yoki skrinshotni yuqori aniqlikda ko'rib, matni va mazmunini tahlil qilish.
    """
    try:
        prompt = (
            "Sizga Telegram orqali yuborilgan rasm (foto, skrinshot yoki hujjat) taqdim etilmoqda.\n"
            "Rasmni yuqori aniqlikda diqqat bilan tahlil qiling:\n"
            "1. Matn (OCR): Rasmda ko'rinadigan barcha matn, raqam, sana, summa, xato xabari (error), "
            "kod yoki chat yozuvlarini aniq o'qib yozing (agar matn bo'lmasa 'Yo'q' deb yozing).\n"
            "2. Tasvir tavsifi: Rasmda nima tasvirlanganini (buyumlar, odamlar, interfeys, hujjat turi, holat) "
            "va yuboruvchi bu rasm bilan nimani ko'rsatmoqchi bo'lganini aniq va lo'nda tushuntiring.\n\n"
            "Faqat quyidagi formatda javob bering:\n"
            "Matn: <rasmdagi matnlar>\n"
            "Tavsif: <rasm mazmuni va tafsilotlari>"
        )
        return await _analyze_media(
            media_bytes=image_bytes,
            mime_type=mime_type,
            suffix=".jpg",
            prompt=prompt,
            high_resolution=True,
        )
    except Exception as e:
        logger.error(f"Rasm tahlilida xatolik: {e}")
        return ""


async def generate_reply(
    sender_name: str,
    message_content: str,
    chat_history: str = "",
    sender_info: str = "",
) -> str:
    """
    Suhbat tarixi va belgilangan ko'rsatmalar asosida qisqa, tabiiy javobni shakllantiradi.
    Agar yuboruvchi bot/avtomat tizim bo'lsa, 'NO_REPLY' qaytaradi.
    """
    try:
        guarded_reply = _financial_guard(message_content)
        if guarded_reply is not None:
            return guarded_reply

        full_prompt = config.build_system_prompt(
            sender_name=sender_name,
            message_content=message_content,                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              
            chat_history=chat_history,
            sender_info=sender_info,
        )
        models = _model_candidates(config.GEMINI_MODEL, config.GEMINI_MEDIA_FALLBACK_MODEL)
        reply = await _call_gemini(full_prompt, models=models, high_resolution=False)

        # Ortiqcha tirnoqlarni tozalash (agar AI butun xabarni qo'shtirnoqqa olgan bo'lsa)
        if reply.startswith('"') and reply.endswith('"') and len(reply) > 2:
            reply = reply[1:-1].strip()

        if reply.strip().upper() == "NO_REPLY":
            return "NO_REPLY"

        return reply
    except Exception as e:
        logger.error(f"Javob shakllantirishda xatolik: {e}")
        # Model ishlamasa, egasi nomidan taxminiy yoki'da beruvchi xabar
        # yuborishdan ko'ra umuman javob bermaslik xavfsizroq.
        return "NO_REPLY"
