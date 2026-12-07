# mp3-tools-bot

Telegram-бот для обработки аудио, голосовых, видео, GIF и кружков. Работает через прямой клиент `aiohttp` на Telegram Bot API 10.5 (Rich Messages с кнопками внутри сообщения и live-превью), рендеринг медиа идёт через `ffmpeg` / `ffprobe`, обложки — через `Pillow`, теги ID3v2.3 — через `mutagen`, состояние и история — в SQLite (`aiosqlite`).

## Что умеет

**Видео, GIF и кружки**
- Конвертация в кружок (video note), видео (с опцией спойлера), GIF, голосовое (OGG Opus) или MP3.
- Обрезка по пресетам и ручным интервалам (`0:05-0:20`), скорость `x0.5`–`x2` (с сохранением или изменением питча), поворот `0°/90°/180°/270°`, отражение по горизонтали.
- Растяжение видео и GIF: пресеты пропорций (`1:1`, `16:9`, `9:16`, `4:3`, `21:9`), растяжение по ширине/высоте (`×1.5`, `×2`, `×3`) и ручной ввод (`2:1`, `x2.5`, `h1.5`).
- 9 цветовых фильтров FFmpeg: Ч/Б, Нуар, Сепия, Винтаж, Яркий, Тёплый, Холодный, VHS, Негатив.
- Звук: оригинал, без звука, громкость `50%` / `150%` / `200%`, замена аудиодорожки, расширенный bassboost (`100–1000%`, 6 стилей, частота `30–250 Гц`, сатурация/перегруз, ширина полосы, лимитер, срез верхов).
- Кружки: режимы `crop` / `fit` / `stretch`, выравнивание кадра (`center`, `top`, `bottom`, `left`, `right`), фон (`original`, `blur`, `black`, `white`).
- Концовки (outro): 10 встроенных эффектов (генерируются FFmpeg при первом обращении) + пользовательские `.mp4` из `assets/outros/`.
- Статичное превью кадра прямо в шапке редактора (с круглой маской для video note) и быстрое 5-секундное видео-превью.
- Живая карточка прогресса при загрузке и рендере (поток `ffmpeg -progress`: прогресс-бар, этапы, время, скорость `x` / `fps`, ETA, текущий размер файла и список активных эффектов).

**Аудио и голосовые**
- Конвертация MP3 / FLAC / M4A / WAV / OGG ↔ голосовое сообщение (OGG Opus).
- Эффекты: bassboost (`100–1000%`, стили `Чистый`, `Сабвуфер`, `Панч`, `Фонк`, `Машина`, `Перегруз` + ручная настройка частоты, перегруза, ширины, лимитера и среза верхов), мастеринг (`light`, `club`, `vocal`, `loud`), Slowed+Reverb (`light`, `classic`, `deep`), 8D (`slow`, `medium`, `fast`), скорость, обрезка.
- Редактирование ID3v2.3 (`Исполнитель`, `Название`, встроенная обложка) и сохранение дефолтных значений в `/settings`.

**Команды**
- `/start` — главное меню
- `/files` — история загруженных файлов (до `MAX_FILES_PER_USER` на пользователя)
- `/settings` — исполнитель, название и обложка по умолчанию
- `/help` — справка

## Требования

- Python 3.10+
- `ffmpeg` и `ffprobe` в `PATH` (с поддержкой `libmp3lame`, `libopus`, `libx264`)
- Пакеты из `requirements.txt` (`aiohttp`, `aiosqlite`, `Pillow`, `mutagen`, `python-dotenv`)

## Установка и запуск

```bash
git clone https://github.com/Rewixx-png/mp3-tools-bot.git
cd mp3-tools-bot
python3 -m pip install -r requirements.txt
cp .env.example .env
```

Укажите `BOT_TOKEN` в `.env`:

```env
BOT_TOKEN=123456:ABCDEF...
BOT_API_URL=https://api.telegram.org
STORAGE_DIR=./data
MAX_FILES_PER_USER=30
MAX_DOWNLOAD_MB=20
LOG_LEVEL=INFO
```

Запуск напрямую:

```bash
python3 bot.py
```

### Локальный Bot API Server (файлы > 20 МБ) и PM2

Стандартный облачный Bot API ограничивает скачивание файлов 20 МБ. Для работы с файлами до 2000 МБ можно поднять `telegram-bot-api` локально:

1. Положите бинарник `telegram-bot-api` в `bin/telegram-bot-api`.
2. Скопируйте конфиг PM2 и впишите свои `api-id` / `api-hash` от my.telegram.org:
   ```bash
   cp ecosystem.config.example.js ecosystem.config.js
   ```
3. В `.env` выставите `BOT_API_URL=http://127.0.0.1:18081` и `MAX_DOWNLOAD_MB=2000`.
4. Запустите оба процесса:
   ```bash
   pm2 start ecosystem.config.js
   pm2 save
   ```

## Пользовательские концовки

Положите `.mp4` файлы в `assets/outros/` (имя файла становится названием в меню) и перезапустите бота — они подхватятся автоматически вместе с длительностью.

## Структура

```text
bot.py                 точка входа, long polling
src/config.py          конфигурация из .env
src/tg_api.py          HTTP-клиент Bot API 10.5 (Rich Messages, multipart)
src/rich.py            конструктор блоков и кнопок Rich Messages
src/db.py              SQLite (файлы, сессии редактора, настройки)
src/handlers/          роутинг апдейтов и обработчики редакторов
src/media/             ffprobe, фильтры FFmpeg, рендер аудио/видео, превью, концовки
src/ui/                экраны меню, аудио- и видеоредактора
tests/test_pipeline.py e2e-проверка фильтров, рендера, БД и роутера
```

## Тесты

```bash
python3 tests/test_pipeline.py
```
