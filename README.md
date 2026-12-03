# Shaxsiy Telegram AI Yordamchisi (Personal AI Userbot)

Ushbu dastur sizning shaxsiy Telegram akkauntingizga keladigan xabarlarga sizning nomingizdan (birinchi shaxsda: "Men", "Menda") sun'iy intellekt (Google Gemini) yordamida professional, aniq va xushmuomala tarzda avtomatik javob qaytarish uchun yaratilgan.

---

## Asosiy Imkoniyatlari

1. **Sizning nomingizdan javob berish (Seamless Impersonation):**
   - Hech qachon o'zini AI bot deb tanishtirmaydi.
   - Xuddi siz yozayotgandek birinchi shaxs nomidan javob beradi.
2. **Tilni 100% moslashtirish (Language Matching):**
   - O'zbekcha (Lotin yoki Kirill), Ruscha, Inglizcha va boshqa tillarda yozilgan xabarlarga xuddi shu tilda va ohangda javob qaytaradi.
3. **Ovozli va Dumaloq Video xabarlarni tushunish (Multimodal AI):**
   - **Ovozli xabarlar (`Voice`):** Ovozni to'liq eshitadi, so'zma-so'z matnga o'giradi va *"Ovozli xabaringizni eshitdim..."* deb javob beradi.
   - **Dumaloq Video xabarlar (`Video Note`):** Gemini multimodal modeli orqali videoni **ham ko'z bilan ko'radi (yuz ifodasi, imo-ishoralar, kameraga ko'rsatilgan hujjat, ekran yoki buyumlar)**, **ham ovozini eshitadi**. Javobda xuddi videoni o'zingiz ko'rgandek: *"Videoxabaringizni ko'rdim va eshitdim..."* deb ko'rsatilgan narsalarga tabiiy munosabat bildiradi.
4. **Vaqtinchalik kechiktirish protokoli (Deferral Protocol):**
   - Shaxsiy sirlar, pul so'rovlari, qarz, shoshilinch qarorlar so'ralganda bot hech qanday xato ma'lumot bermaydi. Buning o'rniga hozir band ekanligingizni va keyinroq o'zingiz batafsil javob yozishingizni xushmuomalalik bilan bildiradi.
5. **Guruh va kanallarni e'tiborsiz qoldirish:**
   - Dastur faqat **shaxsiy yozishmalarga (Direct Messages)** javob beradi. Guruhlar, kanallar va botlar e'tiborsiz qoldiriladi.

---

## Loyiha Fayllari

- **`main.py`** — Telethon orqali Telegram akkauntga ulanuvchi va kelgan xabarlarni qayta ishlovchi asosiy skript.
- **`ai_handler.py`** — Gemini API orqali javob matnini generatsiya qiluvchi va audio/video transkripsiyasini bajaruvchi modul.
- **`config.py`** — Sozlamalar va mukammal tizim so'rovi (System Prompt) shabloni.
- **`.env`** — Telegram API kalitlari (`api_id`, `api_hash`), Gemini API kaliti va sizning ismingiz/kasbingiz saqlanadigan konfiguratsiya fayli.

---

## Sozlash va Ishga Tushirish

### 1. `.env` Faylini O'zingizga Moslashtiring
`.env` faylini ochib, quyidagi qatorlarni o'zingizning ma'lumotlaringiz bilan to'ldiring:
```env
# Akkaunt Egasi Ma'lumotlari
OWNER_NAME=Ism Familiyangiz
OWNER_OCCUPATION=Dasturchi / Tadbirkor (yoki sizning sohangiz)
```

`.env.example` faylidan nusxa olib `.env` yarating va maxfiy qiymatlarni faqat lokal `.env` fayliga kiriting. `.env` GitHub’ga yuborilmasligi kerak.

### 2. Dasturni Ishga Tushirish
Terminal yoki buyruqlar satrida quyidagi buyruqni bajaring:

```powershell
python main.py
```

### 3. Telegramga Kirish (Faqat Birinchi Marda):
Dastur birinchi marta ishga tushganda:
1. Telefon raqamingizni so'raydi (masalan: `+998901234567`).
2. Telegramingizga kelgan login kodni so'raydi (kodni kiritasiz).
3. Agar 2 bosqichli xavfsizlik parolingiz (Two-step verification) bo'lsa, parolingizni kiritasiz.
4. Muvaffaqiyatli kirilgach, `assistant_session.session` fayli yaratiladi va keyingi safar qayta kod so'ramaydi!
