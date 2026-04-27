"""
Avvia entrambi i bot (Discord + Telegram) contemporaneamente.
"""
import os
import logging
import asyncio
from dotenv import load_dotenv

# Importa i bot
from bot_discord import bot as discord_bot, DISCORD_TOKEN
from bot_telegram import (
    ApplicationBuilder,
    TELEGRAM_TOKEN,
    SERPAPI_KEY,
    start,
    help_command,
    cerca,
    amazon,
    offerte,
    confronta,
    storico,
    on_shutdown,
)
from telegram.ext import CommandHandler, PrefixHandler

load_dotenv()

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


async def run_discord_bot():
    """Avvia il bot Discord."""
    if not DISCORD_TOKEN:
        logger.error("❌ DISCORD_TOKEN non impostato nel .env")
        return
    
    logger.info("🤖 Avvio Discord bot...")
    await discord_bot.start(DISCORD_TOKEN)


async def run_telegram_bot():
    """Avvia il bot Telegram."""
    if not TELEGRAM_TOKEN:
        logger.error("❌ TELEGRAM_TOKEN non impostato nel .env")
        return
    if not SERPAPI_KEY:
        logger.error("❌ SERPAPI_KEY non impostata nel .env")
        return

    logger.info("📱 Avvio Telegram bot...")
    
    app = (
        ApplicationBuilder()
        .token(TELEGRAM_TOKEN)
        .post_shutdown(on_shutdown)
        .build()
    )
    
    app.add_handler(CommandHandler("start", start))
    app.add_handler(PrefixHandler("!", "cerca", cerca))
    app.add_handler(PrefixHandler("!", "amazon", amazon))
    app.add_handler(PrefixHandler("!", "offerte", offerte))
    app.add_handler(PrefixHandler("!", "confronta", confronta))
    app.add_handler(PrefixHandler("!", "storico", storico))
    app.add_handler(PrefixHandler("!", "help", help_command))
    
    await app.initialize()
    await app.start()
    logger.info("✅ Telegram bot ONLINE")
    
    # Polling finché non viene cancellato
    try:
        await app.updater.start_polling(drop_pending_updates=True)
        # Mantieni il task vivo
        while True:
            await asyncio.sleep(1)
    except asyncio.CancelledError:
        pass
    finally:
        await app.stop()
        await app.shutdown()


async def main():
    """Avvia entrambi i bot in parallelo."""
    logger.info("🚀 Avvio bot multiprotocollo...")
    
    # Crea i task per entrambi i bot
    tasks = []
    
    if DISCORD_TOKEN:
        tasks.append(asyncio.create_task(run_discord_bot()))
    else:
        logger.warning("⚠️  DISCORD_TOKEN mancante, salto bot Discord")
    
    if TELEGRAM_TOKEN:
        tasks.append(asyncio.create_task(run_telegram_bot()))
    else:
        logger.warning("⚠️  TELEGRAM_TOKEN mancante, salto bot Telegram")
    
    if not tasks:
        logger.error("❌ Nessun token configurato! Controlla il file .env")
        return
    
    try:
        # Esegui entrambi i bot contemporaneamente
        await asyncio.gather(*tasks)
    except KeyboardInterrupt:
        logger.info("\n🛑 Shutdown richiesto dall'utente...")
    except Exception as e:
        logger.error(f"❌ Errore: {e}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("👋 Arresto completato.")
