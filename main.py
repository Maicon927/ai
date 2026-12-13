import asyncio
import logging
import os

from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage

from config import load_config
from database import Database
from handlers import admin, user
from services.ai_service import AIService


async def start_healthcheck_server(port: int) -> web.AppRunner:
    async def health(_: web.Request) -> web.Response:
        return web.Response(text="OK")

    app = web.Application()
    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logging.info("Healthcheck server listening on port %s", port)
    return runner


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    config = load_config()
    db = Database(config.db_path)
    await db.init()

    ai_service = AIService(
        api_key=config.api_key,
        base_url=config.api_base_url,
        gemini_base_url=config.gemini_base_url,
    )

    bot = Bot(token=config.bot_token)
    dp = Dispatcher(storage=MemoryStorage())

    dp.include_router(admin.router)
    dp.include_router(user.router)

    runner: web.AppRunner | None = None
    port_env = os.getenv("PORT")
    if port_env:
        runner = await start_healthcheck_server(int(port_env))

    try:
        await bot.delete_webhook(drop_pending_updates=True)
        logging.info("Bot started.")
        await dp.start_polling(bot, db=db, ai_service=ai_service, config=config)
    finally:
        if runner:
            await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
