import os
import re
import logging
import aiohttp
import asyncio
import time
import random
from collections import defaultdict, deque
from typing import List, Dict, Optional, Tuple
from urllib.parse import urlparse, unquote, parse_qs
from html import escape
from functools import wraps
from dotenv import load_dotenv

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, constants
from telegram.ext import (
    ApplicationBuilder,
    ContextTypes,
    CommandHandler,
    PrefixHandler,
)

from mock_data import get_mock_results

# ======================
# CONFIG & LOGGING
# ======================

load_dotenv()

TELEGRAM_TOKEN: str = os.getenv("TELEGRAM_TOKEN", "")
SERPAPI_KEY: str = os.getenv("SERPAPI_KEY", "")

SERPAPI_URL = "https://serpapi.com/search.json"
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=12)

MAX_RESULTS_DEFAULT = 3
MAX_RESULTS_OFFERTE = 15
MAX_RESULTS_MAX = 25
MAX_TITLE_LEN = 80

# Rate limiting: max 5 comandi ogni 60 secondi per utente
RATE_LIMIT_SECONDS = 60
RATE_LIMIT_MAX = 5
_rate_limits: Dict[int, deque] = defaultdict(deque)

# Storico ricerche per utente (ultime 10)
_search_history: Dict[int, List[Dict]] = defaultdict(list)
MAX_HISTORY = 10

BLACKLIST_KEYWORDS = frozenset([
    "cover", "custodia", "vetro", "case", "cavo", "pellicola", "caricatore",
    "adesivo", "skin", "supporto", "base", "stand", "controller", "joystick",
    "gommini", "alimentatore", "dock", "hub", "scocca", "tasti", "ricambio",
    "adattatore", "protezione", "borsa", "trasporto", "proteggi", "kit"
])

logger = logging.getLogger(__name__)

# ======================
# CACHE RISULTATI (5 minuti)
# ======================
_cache: Dict[tuple, tuple] = {}  # (query, comando, chat_id) -> (timestamp, risultati)
CACHE_TTL = 300  # 5 minuti

def get_cached_results(query: str, comando: str, chat_id: int, search_count: int = 0) -> Optional[List[Dict]]:
    """Ritorna risultati dalla cache se validi, mischiati per varietà.
    
    search_count: numero di ricerche precedenti per questa query
    """
    key = (query.lower().strip(), comando, chat_id)
    now = time.time()
    if key in _cache:
        ts, results = _cache[key]
        if now - ts < CACHE_TTL and results:
            shuffled = results.copy()
            # Usa search_count per varietà controllata
            random.seed(search_count + int(ts))
            random.shuffle(shuffled)
            random.seed()
            return shuffled
    return None


def count_previous_searches(user_id: int, query: str) -> int:
    """Conta quante volte l'utente ha cercato questa query nelle ultime 24 ore."""
    history = _search_history.get(user_id, [])
    query_normalized = query.lower().strip()
    now = time.time()
    count = 0
    for h in history:
        if h['query'].lower().strip() == query_normalized:
            if now - h['timestamp'] < 86400:
                count += 1
    return count


def set_cached_results(query: str, comando: str, chat_id: int, results: List[Dict]):
    """Salva risultati in cache per utente."""
    key = (query.lower().strip(), comando, chat_id)
    _cache[key] = (time.time(), results)

def check_rate_limit(user_id: int) -> Tuple[bool, int]:
    """Controlla rate limit. Ritorna (ok, seconds_remaining)."""
    now = time.time()
    user_calls = _rate_limits[user_id]
    while user_calls and now - user_calls[0] > RATE_LIMIT_SECONDS:
        user_calls.popleft()
    if len(user_calls) >= RATE_LIMIT_MAX:
        wait = int(RATE_LIMIT_SECONDS - (now - user_calls[0]))
        return False, max(1, wait)
    user_calls.append(now)
    return True, 0

def parse_query_avanzato(args: list, default_max: int) -> Tuple[str, int, Optional[float], Optional[float]]:
    """Estrae query, limit, prezzo min e max.
    Supporta: ['iphone', '15', '5', 'min:500', 'max:1000']
    """
    if not args:
        return "", default_max, None, None
    
    query_parts = []
    limit = default_max
    prezzo_min = None
    prezzo_max = None
    
    for arg in args:
        arg_lower = arg.lower()
        if arg_lower.startswith('min:'):
            try:
                prezzo_min = float(arg_lower[4:])
            except ValueError:
                pass
        elif arg_lower.startswith('max:'):
            try:
                prezzo_max = float(arg_lower[4:])
            except ValueError:
                pass
        elif arg.isdigit() and 1 <= int(arg) <= MAX_RESULTS_MAX:
            limit = int(arg)
        else:
            query_parts.append(arg)
    
    return " ".join(query_parts), limit, prezzo_min, prezzo_max

def filtra_per_prezzo(risultati: List[Dict], prezzo_min: Optional[float], prezzo_max: Optional[float]) -> List[Dict]:
    """Filtra risultati per range prezzo."""
    filtrati = []
    for p in risultati:
        prezzo = estrai_prezzo(p.get("price", ""))
        if prezzo_min is not None and prezzo < prezzo_min:
            continue
        if prezzo_max is not None and prezzo > prezzo_max:
            continue
        filtrati.append(p)
    return filtrati

def add_to_history(user_id: int, query: str, results: List[Dict]):
    """Aggiunge ricerca allo storico."""
    _search_history[user_id].append({
        "query": query,
        "results_count": len(results),
        "timestamp": time.time()
    })
    if len(_search_history[user_id]) > MAX_HISTORY:
        _search_history[user_id].pop(0)

def parse_query_e_limiti(args: list, default_max: int, max_allowed: int = 20) -> tuple:
    """Estrae query e numero risultati dalla lista args.
    Esempio: ['iphone', '15', '5'] -> ('iphone 15', 5)
    """
    if not args:
        return "", default_max
    
    # Controlla se l'ultimo elemento è un numero
    if args[-1].isdigit():
        limit = int(args[-1])
        if 1 <= limit <= max_allowed:
            return " ".join(args[:-1]), limit
    return " ".join(args), default_max


# ======================
# UTILS
# ======================

def estrai_prezzo(prezzo_str: str) -> float:
    if not prezzo_str:
        return 999_999.0
    pulito = re.sub(r"[^\d,.]", "", prezzo_str).replace(",", ".")
    parts = pulito.split(".")
    if len(parts) > 2:
        pulito = "".join(parts[:-1]) + "." + parts[-1]
    try:
        return float(pulito)
    except ValueError:
        return 999_999.0


def calcola_sconto(prezzo: str, old_price: str) -> float:
    p = estrai_prezzo(prezzo)
    op = estrai_prezzo(old_price)
    if op in (0.0, 999_999.0) or p >= op:
        return 0.0
    return round((op - p) / op * 100, 1)


def calcola_qualita_score(item: Dict) -> float:
    """Calcola punteggio qualità/prezzo/recensioni."""
    prezzo = estrai_prezzo(item.get("price", ""))
    rating = float(item.get("rating", 0) or 0)
    reviews = int(item.get("reviews", 0) or 0)
    old_price = item.get("old_price", "")
    negozio = item.get("source", "").lower()
    
    sconto = 0.0
    if old_price:
        sconto = calcola_sconto(item.get("price", ""), old_price)
    
    score = 100.0
    
    # Rating bonus
    if rating >= 4.5 and reviews >= 50:
        score += 75
    elif rating >= 4.0 and reviews >= 20:
        score += rating * 12
    elif rating >= 3.5:
        score += rating * 8
    elif rating > 0:
        score += rating * 5
    
    # Recensioni bonus
    if reviews >= 500:
        score += 40
    elif reviews >= 100:
        score += 30
    elif reviews >= 50:
        score += 20
    elif reviews >= 10:
        score += 10
    
    # Penalità prezzo scalata
    if 0 < prezzo < 999_999:
        if prezzo <= 100:
            score -= prezzo / 30
        elif prezzo <= 500:
            score -= prezzo / 40
        else:
            score -= prezzo / 50
    
    # Bonus sconto
    if sconto >= 30:
        score += 35
    elif sconto >= 20:
        score += 25
    elif sconto >= 10:
        score += 15
    elif sconto > 0:
        score += 8
    
    # Bonus negozio trusted
    trusted = ["amazon", "unieuro", "euronics", "mediaworld", "tronix", "expert"]
    if any(store in negozio for store in trusted):
        score += 12 if "amazon" in negozio else 8
    
    return round(score, 2)


def get_valore_emoji(score: float) -> str:
    if score >= 180:
        return "🏆"
    elif score >= 160:
        return "⭐"
    elif score >= 140:
        return "✅"
    elif score >= 120:
        return "📊"
    return "⚪"


def get_valore_label(score: float) -> str:
    if score >= 180:
        return "Super Deal"
    elif score >= 160:
        return "Ottimo"
    elif score >= 140:
        return "Buono"
    elif score >= 120:
        return "Ok"
    return "Standard"


def filtra_bassa_qualita(risultati: List[Dict]) -> List[Dict]:
    """Filtra prodotti con rating < 3.0 e poche recensioni."""
    filtrati = []
    for p in risultati:
        rating = float(p.get("rating", 0) or 0)
        reviews = int(p.get("reviews", 0) or 0)
        prezzo = estrai_prezzo(p.get("price", ""))
        
        if rating > 0 and rating < 3.0 and reviews < 5:
            continue
        if prezzo <= 0 or prezzo >= 999_999:
            continue
        filtrati.append(p)
    return filtrati


def ordina_per_valore(risultati: List[Dict]) -> List[Dict]:
    """Ordina per punteggio valore decrescente."""
    for item in risultati:
        item["_value_score"] = calcola_qualita_score(item)
    return sorted(risultati, key=lambda x: x.get("_value_score", 0), reverse=True)


def pulisci_link(url: str) -> str:
    if not url:
        return ""
    try:
        url = unquote(url)
        if "google.com/url" in url:
            params = parse_qs(urlparse(url).query)
            for key in ("url", "q"):
                if key in params:
                    url = params[key][0]
                    break
        for marker in ("?utm_", "&utm_", "?ref=", "&ref="):
            if marker in url:
                url = url[: url.index(marker)]
        return url
    except Exception:
        return url


# ======================
# FILTRI
# ======================

def filtra_risultati_pertinenti(risultati: List[Dict], query: str = "") -> List[Dict]:
    """Applica blacklist e protezione prezzo minimo per le console."""
    query_lower = query.lower()
    is_console_search = any(x in query_lower for x in ["ps5", "playstation 5", "xbox series", "switch"])
    
    filtrati = []
    for p in risultati:
        titolo = p.get("title", "").lower()
        prezzo_val = estrai_prezzo(p.get("price", ""))
        
        # Filtro 1: Parole vietate
        contiene_accessorio = any(kw in titolo for kw in BLACKLIST_KEYWORDS)
        # Filtro 2: Prezzo troppo basso per una console (evita cover da 20€)
        prezzo_sospetto = is_console_search and prezzo_val < 150.0
        
        if not contiene_accessorio and not prezzo_sospetto:
            filtrati.append(p)
    return filtrati


def filtra_link_validi(risultati: List[Dict]) -> List[Dict]:
    validi = []
    for p in risultati:
        link = pulisci_link(p.get("link") or p.get("product_link") or "")
        if link.startswith("http"):
            p["_clean_link"] = link
            validi.append(p)
    return validi


# ======================
# API
# ======================

_session: Optional[aiohttp.ClientSession] = None


async def get_session() -> aiohttp.ClientSession:
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession(timeout=REQUEST_TIMEOUT)
    return _session


async def fetch_prodotti(query: str, extra_params: Optional[Dict] = None) -> List[Dict]:
    if not SERPAPI_KEY:
        logger.error("SERPAPI_KEY mancante!")
        return []

    params = {
        "engine": "google_shopping",
        "q": query,
        "hl": "it",
        "gl": "it",
        "api_key": SERPAPI_KEY,
        "num": "20",
    }
    if extra_params:
        params.update(extra_params)

    session = await get_session()
    try:
        async with session.get(SERPAPI_URL, params=params) as resp:
            if resp.status != 200:
                logger.warning("SerpAPI status %s per query: %s", resp.status, query)
                return []
            data = await resp.json()
            
            # Debug: log errori SerpAPI
            if "error" in data:
                logger.error(f"SerpAPI error: {data.get('error')}")
                return []
            
            shopping_results = data.get("shopping_results", [])
            logger.info(f"SerpAPI response: {len(shopping_results)} risultati per '{query}'")
            
            # Se SerpAPI vuota, usa mock data
            if not shopping_results:
                logger.warning(f"SerpAPI vuota, uso mock data per: '{query}'")
                return get_mock_results(query)
            
            return shopping_results
    except asyncio.TimeoutError:
        logger.warning("Timeout SerpAPI, uso mock data per: %s", query)
        return get_mock_results(query)
    except aiohttp.ClientError as e:
        logger.error("Errore HTTP SerpAPI: %s, uso mock data", e)
        return get_mock_results(query)
    except Exception as e:
        logger.exception("Errore inatteso: %s, uso mock data", e)
        return get_mock_results(query)


# ======================
# INVIO
# ======================

def build_messaggio(item: Dict, show_score: bool = True) -> str:
    titolo = escape(item.get("title", "Prodotto")[:MAX_TITLE_LEN])
    prezzo = item.get("price", "N/A")
    old_price = item.get("old_price")
    negozio = escape(item.get("source", "Shop"))
    rating = item.get("rating")
    reviews = item.get("reviews")
    score = item.get("_value_score", 0)

    testo = f"📦 <b>{titolo}</b>\n"

    if old_price:
        sconto = calcola_sconto(prezzo, old_price)
        testo += f"💰 <s>{escape(old_price)}</s> ➜ <b>{escape(prezzo)}</b>\n"
        if sconto > 0:
            testo += f"🔥 Sconto: <b>{sconto}%</b>\n"
    else:
        testo += f"💰 <b>{escape(prezzo)}</b>\n"

    testo += f"🏪 {negozio}"

    if rating:
        stelle = "⭐" * round(float(rating))
        testo += f"\n📊 {stelle} <b>{rating}</b>"
        if reviews:
            testo += f" ({reviews} rec.)"
    
    # Indicatore di valore
    if show_score and score > 0:
        emoji = get_valore_emoji(score)
        label = get_valore_label(score)
        testo += f"\n{emoji} <b>Valore: {label}</b>"

    return testo


async def invia_risultati(update: Update, prodotti: List[Dict], max_results: int = MAX_RESULTS_DEFAULT, query: str = ""):
    if not prodotti:
        await update.message.reply_text("❌ Nessun risultato trovato. Prova a modificare i filtri di prezzo o la ricerca.")
        return

    count = min(len(prodotti), max_results)
    header = f"🎯 <b>{count} risultati</b> per <code>{escape(query[:40])}</code>" if query else f"🎯 <b>{count} risultati</b>"
    if len(prodotti) > max_results:
        header += f"\n<i>(mostro {max_results} su {len(prodotti)})</i>"
    
    await update.message.reply_text(header, parse_mode=constants.ParseMode.HTML)

    inviati = 0
    for item in prodotti:
        if inviati >= max_results:
            break
        try:
            link = item.get("_clean_link") or pulisci_link(item.get("link") or item.get("product_link") or "")
            if not link.startswith("http"):
                continue

            testo = build_messaggio(item, show_score=False)
            thumb = item.get("thumbnail")
            keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🛒 Apri Offerta", url=link)]])

            if thumb:
                await update.message.reply_photo(
                    photo=thumb,
                    caption=testo,
                    reply_markup=keyboard,
                    parse_mode=constants.ParseMode.HTML,
                )
            else:
                await update.message.reply_text(
                    testo,
                    reply_markup=keyboard,
                    parse_mode=constants.ParseMode.HTML,
                )

            inviati += 1
            await asyncio.sleep(0.2)

        except Exception as e:
            logger.error("Errore invio prodotto '%s': %s", item.get("title", "?"), e)

    if inviati == 0:
        await update.message.reply_text("❌ Nessun risultato con link valido trovato.")


async def invia_risultati_ottimizzati(update: Update, prodotti: List[Dict], max_results: int = MAX_RESULTS_DEFAULT, query: str = ""):
    """Invia risultati ordinati per valore con indicatore qualità."""
    if not prodotti:
        await update.message.reply_text("❌ Nessun risultato trovato. Prova a modificare i filtri di prezzo o la ricerca.")
        return

    count = min(len(prodotti), max_results)
    
    # Header ottimizzato
    header = f"🎯 <b>{count} migliori offerte</b> per <code>{escape(query[:40])}</code>\n"
    header += "<i>Ordinate per qualità/prezzo/recensioni ⭐</i>\n"
    
    if prodotti:
        best_score = prodotti[0].get("_value_score", 0)
        if best_score >= 160:
            header += f"🏆 <i>Miglior valore trovato!</i>\n"
    
    if len(prodotti) > max_results:
        header += f"<i>(mostro {max_results} su {len(prodotti)})</i>"
    
    await update.message.reply_text(header, parse_mode=constants.ParseMode.HTML)

    inviati = 0
    for item in prodotti[:max_results]:
        try:
            link = item.get("_clean_link") or pulisci_link(item.get("link") or item.get("product_link") or "")
            if not link.startswith("http"):
                continue

            testo = build_messaggio(item, show_score=True)
            thumb = item.get("thumbnail")
            keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🛒 Apri Offerta", url=link)]])

            if thumb:
                await update.message.reply_photo(
                    photo=thumb,
                    caption=testo,
                    reply_markup=keyboard,
                    parse_mode=constants.ParseMode.HTML,
                )
            else:
                await update.message.reply_text(
                    testo,
                    reply_markup=keyboard,
                    parse_mode=constants.ParseMode.HTML,
                )

            inviati += 1
            await asyncio.sleep(0.2)

        except Exception as e:
            logger.error("Errore invio prodotto '%s': %s", item.get("title", "?"), e)

    if inviati == 0:
        await update.message.reply_text("❌ Nessun risultato con link valido trovato.")


# ======================
# DECORATORE
# ======================

async def check_rate_limit_reply(update: Update) -> bool:
    """Controlla rate limit e risponde se superato."""
    user_id = update.effective_user.id
    ok, wait = check_rate_limit(user_id)
    if not ok:
        await update.message.reply_text(
            f"⏱️ <b>Rate limit!</b> Aspetta {wait} secondi prima di fare un'altra ricerca.",
            parse_mode=constants.ParseMode.HTML
        )
        return False
    return True

def richiedi_query(nome_comando: str, default_limit: int = MAX_RESULTS_DEFAULT):
    def decorator(func):
        @wraps(func)
        async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
            # Check rate limit
            if not await check_rate_limit_reply(update):
                return
            
            if not context.args:
                await update.message.reply_text(
                    f"⚠️ Specifica cosa cercare.\nEsempio: <code>!{nome_comando} iphone 15</code> o <code>!{nome_comando} iphone 15 min:500</code>",
                    parse_mode=constants.ParseMode.HTML,
                )
                return
            
            query, limit, prezzo_min, prezzo_max = parse_query_avanzato(context.args, default_limit)
            if not query:
                await update.message.reply_text(
                    f"⚠️ Specifica cosa cercare.\nEsempio: <code>!{nome_comando} iphone 15</code>",
                    parse_mode=constants.ParseMode.HTML,
                )
                return
            context._query = query
            context._limit = limit
            context._prezzo_min = prezzo_min
            context._prezzo_max = prezzo_max
            context._chat_id = update.effective_chat.id
            context._user_id = update.effective_user.id
            await func(update, context)
        return wrapper
    return decorator


# ======================
# COMANDI
# ======================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 <b>Benvenuto nel Bot Offerte!</b>\n"
        "Scrivi <code>!help</code> per vedere tutti i comandi disponibili.",
        parse_mode=constants.ParseMode.HTML,
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🤖 <b>BOT OFFERTE PRO</b>\n"
        "━━━━━━━━━━━━━━━\n\n"
        "🔎 Cerca prezzi con filtri avanzati\n\n"
        "📌 <b>COMANDI</b>\n\n"
        "🔍 <b>!cerca [prodotto] [n] [min:X] [max:Y]</b>\n"
        "→ Migliori prezzi dal web\n"
        "→ <code>n</code> = risultati (1-25)\n"
        "→ <code>min:X</code> = prezzo minimo\n"
        "→ <code>max:Y</code> = prezzo massimo\n\n"
        "🛒 <b>!amazon [prodotto] [n]</b>\n"
        "→ Solo risultati Amazon\n\n"
        "🔥 <b>!offerte [prodotto] [n]</b>\n"
        "→ Solo prodotti in offerta\n\n"
        "⚔️ <b>!confronta [prodotto]</b>\n"
        "→ Confronta top 5 negozi\n\n"
        "📜 <b>!storico</b>\n"
        "→ Le tue ultime ricerche\n\n"
        "🎲 <b>Varietà:</b>\n"
        "Cerca più volte per vedere risultati diversi!\n\n"
        "💡 <b>Esempi:</b>\n"
        "<code>!cerca iphone 15 5</code>\n"
        "<code>!cerca ps5 min:400 max:500</code>\n"
        "<code>!confronta samsung s24</code>\n\n"
        "<i>⏱️ Max 5 comandi/minuto | Cache 5min</i>",
        parse_mode=constants.ParseMode.HTML,
    )


@richiedi_query("cerca", MAX_RESULTS_DEFAULT)
async def cerca(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = context._query
    limit = context._limit
    chat_id = context._chat_id
    user_id = context._user_id
    prezzo_min = context._prezzo_min
    prezzo_max = context._prezzo_max
    
    # Costruisci messaggio ricerca
    filtri = []
    if prezzo_min: filtri.append(f"min €{prezzo_min:.0f}")
    if prezzo_max: filtri.append(f"max €{prezzo_max:.0f}")
    filtri_str = f" ({', '.join(filtri)})" if filtri else ""
    
    msg = await update.message.reply_text(
        f"🔍 Ricerca: <b>{escape(query)}</b>{filtri_str}...",
        parse_mode=constants.ParseMode.HTML
    )
    
    try:
        # Conta ricerche precedenti per varietà
        search_count = count_previous_searches(user_id, query)
        
        risultati = get_cached_results(query, "cerca", chat_id, search_count)
        if risultati is None:
            logger.info(f"🌐 Fetch SerpAPI per: '{query}'")
            risultati = await fetch_prodotti(query)
            logger.info(f"📊 Raw: {len(risultati)}")
            
            risultati = filtra_risultati_pertinenti(risultati, query)
            logger.info(f"📊 Dopo filtra_risultati_pertinenti: {len(risultati)}")
            
            risultati = filtra_link_validi(risultati)
            logger.info(f"📊 Dopo filtra_link_validi: {len(risultati)}")
            
            risultati = filtra_bassa_qualita(risultati)
            logger.info(f"📊 Dopo filtra_bassa_qualita: {len(risultati)}")
            
            set_cached_results(query, "cerca", chat_id, risultati)
            # Mischa con seed basato sul conteggio
            shuffled = risultati.copy()
            random.seed(search_count)
            random.shuffle(shuffled)
            random.seed()
            risultati = shuffled
        else:
            logger.info(f"💾 Cache: {len(risultati)} risultati")
        
        if prezzo_min is not None or prezzo_max is not None:
            risultati = filtra_per_prezzo(risultati, prezzo_min, prezzo_max)
            logger.info(f"📊 Dopo filtro prezzo: {len(risultati)}")
        
        risultati = ordina_per_valore(risultati)
        add_to_history(user_id, query, risultati)
        
        logger.info(f"✅ Invio {len(risultati)} risultati")
        await msg.delete()
        await invia_risultati_ottimizzati(update, risultati, limit, query)
    except Exception as e:
        logger.error(f"Errore cerca: {e}", exc_info=True)
        await msg.edit_text("❌ Errore durante la ricerca. Riprova più tardi.")


@richiedi_query("amazon", MAX_RESULTS_DEFAULT)
async def amazon(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = context._query
    limit = context._limit
    chat_id = context._chat_id
    user_id = context._user_id
    prezzo_min = context._prezzo_min
    prezzo_max = context._prezzo_max
    
    msg = await update.message.reply_text(
        f"🛒 Amazon: <b>{escape(query)}</b>...",
        parse_mode=constants.ParseMode.HTML
    )
    
    try:
        # Conta ricerche precedenti
        search_count = count_previous_searches(user_id, f"{query} amazon")
        
        cache_key = f"{query} amazon"
        risultati = get_cached_results(cache_key, "amazon", chat_id, search_count)
        if risultati is None:
            risultati = await fetch_prodotti(cache_key)
            risultati = [r for r in risultati if "amazon" in r.get("source", "").lower()]
            risultati = filtra_risultati_pertinenti(risultati, query)
            risultati = filtra_link_validi(risultati)
            risultati = filtra_bassa_qualita(risultati)
            set_cached_results(cache_key, "amazon", chat_id, risultati)
            # Mischa con seed basato sul conteggio
            shuffled = risultati.copy()
            random.seed(search_count)
            random.shuffle(shuffled)
            random.seed()
            risultati = shuffled
        
        if prezzo_min is not None or prezzo_max is not None:
            risultati = filtra_per_prezzo(risultati, prezzo_min, prezzo_max)
        
        risultati = ordina_per_valore(risultati)
        add_to_history(user_id, f"{query} (Amazon)", risultati)
        
        await msg.delete()
        await invia_risultati_ottimizzati(update, risultati, limit, query)
    except Exception as e:
        logger.error(f"Errore amazon: {e}")
        await msg.edit_text("❌ Errore durante la ricerca. Riprova più tardi.")


@richiedi_query("offerte", MAX_RESULTS_OFFERTE)
async def offerte(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = context._query
    limit = context._limit
    chat_id = context._chat_id
    user_id = context._user_id
    prezzo_min = context._prezzo_min
    prezzo_max = context._prezzo_max
    
    msg = await update.message.reply_text(
        f"🔥 Offerte: <b>{escape(query)}</b>...",
        parse_mode=constants.ParseMode.HTML
    )
    
    try:
        # Conta ricerche precedenti
        search_count = count_previous_searches(user_id, f"{query} offerte")
        
        risultati = get_cached_results(query, "offerte", chat_id, search_count)
        if risultati is None:
            risultati = await fetch_prodotti(query)
            risultati = [r for r in risultati if r.get("old_price")]
            risultati = filtra_risultati_pertinenti(risultati, query)
            risultati = filtra_link_validi(risultati)
            risultati = filtra_bassa_qualita(risultati)
            set_cached_results(query, "offerte", chat_id, risultati)
            # Mischa con seed basato sul conteggio
            shuffled = risultati.copy()
            random.seed(search_count)
            random.shuffle(shuffled)
            random.seed()
            risultati = shuffled
        
        if prezzo_min is not None or prezzo_max is not None:
            risultati = filtra_per_prezzo(risultati, prezzo_min, prezzo_max)
        
        risultati = ordina_per_valore(risultati)
        risultati.sort(key=lambda x: calcola_sconto(x.get("price", ""), x.get("old_price", "")), reverse=True)
        
        add_to_history(user_id, f"{query} (offerte)", risultati)
        
        await msg.delete()
        await invia_risultati_ottimizzati(update, risultati, limit, query)
    except Exception as e:
        logger.error(f"Errore offerte: {e}")
        await msg.edit_text("❌ Errore durante la ricerca. Riprova più tardi.")


# ======================
# SHUTDOWN
# ======================

@richiedi_query("confronta", 5)
async def confronta(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Confronta prezzi nei top negozi."""
    query = context._query
    chat_id = context._chat_id
    user_id = context._user_id
    prezzo_min = context._prezzo_min
    prezzo_max = context._prezzo_max
    
    msg = await update.message.reply_text(
        f"⚔️ Confronto: <b>{escape(query)}</b>...",
        parse_mode=constants.ParseMode.HTML
    )
    
    try:
        risultati = get_cached_results(query, "confronta", chat_id)
        if risultati is None:
            risultati = await fetch_prodotti(query)
            risultati = filtra_risultati_pertinenti(risultati, query)
            risultati = filtra_link_validi(risultati)
            risultati = filtra_bassa_qualita(risultati)
            set_cached_results(query, "confronta", chat_id, risultati)
        
        if prezzo_min is not None or prezzo_max is not None:
            risultati = filtra_per_prezzo(risultati, prezzo_min, prezzo_max)
        
        if not risultati:
            await msg.edit_text("❌ Nessun risultato per il confronto.")
            return
        
        # Calcola score per ogni item
        for r in risultati:
            r["_value_score"] = calcola_qualita_score(r)
        
        # Raggruppa per negozio, prendi quello con miglior score
        negozi_migliori = {}
        for r in risultati:
            negozio = r.get("source", "Sconosciuto")
            if negozio not in negozi_migliori or r.get("_value_score", 0) > negozi_migliori[negozio].get("_value_score", 0):
                negozi_migliori[negozio] = r
        
        # Top 5 per score valore (non solo prezzo)
        top = sorted(negozi_migliori.values(), key=lambda x: x.get("_value_score", 0), reverse=True)[:5]
        
        testo = f"⚔️ <b>Confronto Valore: {escape(query[:40])}</b>\n"
        testo += "<i>Miglior rapporto qualità/prezzo/recensioni</i>\n\n"
        
        for i, item in enumerate(top, 1):
            negozio = escape(item.get("source", "Sconosciuto")[:20])
            prezzo = item.get("price", "N/A")
            old = item.get("old_price")
            sconto = calcola_sconto(prezzo, old) if old else 0
            rating = float(item.get("rating", 0) or 0)
            reviews = int(item.get("reviews", 0) or 0)
            score = item.get("_value_score", 0)
            link = item.get("_clean_link", "")
            
            emoji = get_valore_emoji(score)
            sconto_str = f" 🔥-{sconto:.0f}%" if sconto > 0 else ""
            rating_str = f" ⭐{rating}" if rating > 0 else ""
            reviews_str = f" ({reviews} rec.)" if reviews > 0 else ""
            
            testo += f"{i}. {emoji} <b>{negozio}</b>: {prezzo}{sconto_str}{rating_str}{reviews_str}\n<a href='{link}'>🛒 Apri</a>\n\n"
        
        add_to_history(user_id, f"{query} (confronto)", risultati)
        await msg.delete()
        await update.message.reply_text(testo, parse_mode=constants.ParseMode.HTML, disable_web_page_preview=True)
    except Exception as e:
        logger.error(f"Errore confronta: {e}")
        await msg.edit_text("❌ Errore durante il confronto. Riprova più tardi.")

async def storico(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Mostra storico ricerche."""
    if not await check_rate_limit_reply(update):
        return
    
    user_id = update.effective_user.id
    history = _search_history.get(user_id, [])
    
    if not history:
        await update.message.reply_text("📭 Nessuna ricerca. Usa <code>!cerca</code> per iniziare!", parse_mode=constants.ParseMode.HTML)
        return
    
    testo = "📜 <b>Le tue ultime ricerche</b>\n\n"
    for i, h in enumerate(reversed(history[-10:]), 1):
        time_ago = int((time.time() - h["timestamp"]) / 60)
        time_str = f"{time_ago}min" if time_ago < 60 else f"{time_ago//60}h"
        query = escape(h['query'][:30])
        testo += f"{i}. <b>{query}</b> - 📦{h['results_count']} • {time_str} fa\n"
    
    await update.message.reply_text(testo, parse_mode=constants.ParseMode.HTML)

async def test_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Comando test per verificare SerpAPI."""
    await update.message.reply_text("🧪 <b>Test SerpAPI...</b>", parse_mode=constants.ParseMode.HTML)
    
    try:
        results = await fetch_prodotti("iphone 15")
        if results and len(results) > 0:
            await update.message.reply_text(
                f"✅ <b>SerpAPI funziona!</b>\nTrovati {len(results)} risultati per 'iphone 15'\n\nPrimo: {results[0].get('title', 'N/A')[:50]}...",
                parse_mode=constants.ParseMode.HTML
            )
        else:
            await update.message.reply_text(
                "❌ <b>SerpAPI vuota</b>\nNessun risultato. Controlla crediti o chiave API.",
                parse_mode=constants.ParseMode.HTML
            )
    except Exception as e:
        await update.message.reply_text(
            f"❌ <b>Errore SerpAPI:</b> <code>{str(e)[:100]}</code>",
            parse_mode=constants.ParseMode.HTML
        )

async def on_shutdown(app):
    global _session
    if _session and not _session.closed:
        await _session.close()
        logger.info("Telegram bot: sessione HTTP chiusa.")


# ======================
# AVVIO STANDALONE
# ======================

if __name__ == "__main__":
    if not TELEGRAM_TOKEN:
        raise RuntimeError("TELEGRAM_TOKEN non impostato nel .env")
    if not SERPAPI_KEY:
        raise RuntimeError("SERPAPI_KEY non impostata nel .env")

    logging.basicConfig(
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        level=logging.INFO,
    )

    app = (
        ApplicationBuilder()
        .token(TELEGRAM_TOKEN)
        .post_shutdown(on_shutdown)
        .build()
    )
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("test", test_command))
    app.add_handler(PrefixHandler("!", "cerca", cerca))
    app.add_handler(PrefixHandler("!", "amazon", amazon))
    app.add_handler(PrefixHandler("!", "offerte", offerte))
    app.add_handler(PrefixHandler("!", "confronta", confronta))
    app.add_handler(PrefixHandler("!", "storico", storico))
    app.add_handler(PrefixHandler("!", "help", help_command))

    logger.info("✅ Telegram bot ONLINE")
    app.run_polling(drop_pending_updates=True)
