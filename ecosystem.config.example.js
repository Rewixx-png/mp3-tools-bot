module.exports = {
  apps: [
    {
      // Опционально: локальный Telegram Bot API Server для файлов > 20 МБ (до 2000 МБ).
      // Положите собранный бинарник в ./bin/telegram-bot-api и укажите BOT_API_URL=http://127.0.0.1:18081 в .env.
      name: "tg-bot-api",
      script: "./bin/telegram-bot-api",
      args: [
        "--local",
        "--api-id=YOUR_TELEGRAM_API_ID",
        "--api-hash=YOUR_TELEGRAM_API_HASH",
        "--http-ip-address=127.0.0.1",
        "--http-port=18081",
        "--dir=./data/tg-bot-api",
        "--temp-dir=./data/tg-bot-api-tmp",
        "--verbosity=1",
      ],
      cwd: __dirname,
      interpreter: "none",
      autorestart: true,
      max_restarts: 10,
      restart_delay: 3000,
    },
    {
      name: "mp3-tools-bot",
      script: "./bot.py",
      interpreter: "python3",
      cwd: __dirname,
      autorestart: true,
      max_restarts: 10,
      restart_delay: 3000,
      env: {
        PYTHONUNBUFFERED: "1",
      },
    },
  ],
};
