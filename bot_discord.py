import discord
from discord.ext import commands
import aiohttp
import asyncio
import logging
import re
import os
import time
import random
from collections import defaultdict, deque
from typing import Optional, List, Dict, Tuple
from urllib.parse import urlparse, unquote, parse_qs
from dotenv import load_dotenv

# ======================
# CONFIG & LOGGING
# ======================

load_dotenv()

DISCORD_TOKEN: str = os.getenv("DISCORD_TOKEN", "")
SERPAPI_KEY: str = os.getenv("SERPAPI_KEY", "")

SERPAPI_URL = "https://serpapi.com/search.json"
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=12)

MAX_RESULTS_DEFAULT = 3
MAX_RESULTS_OFFERTE = 8
MAX_RESULTS_MAX = 25
MAX_TITLE_LEN = 250

# Rate limiting: max 5 comandi ogni 60 secondi per utente
RATE_LIMIT_SECONDS = 60
RATE_LIMIT_MAX = 5
_rate_limits: Dict[int, deque] = defaultdict(deque)

# Storico ricerche per utente (ultime 10)
_search_history: Dict[int, List[Dict]] = defaultdict(list)
MAX_HISTORY = 10

# Blacklist per escludere accessori che inquinano i risultati delle console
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
_cache: Dict[tuple, tuple] = {}  # (query, comando) -> (timestamp, risultati)
CACHE_TTL = 300  # 5 minuti

def get_cached_results(query: str, comando: str, search_count: int = 0) -> Optional[List[Dict]]:
    """Ritorna risultati dalla cache se validi, mischiati per varietà.
    
    search_count: numero di ricerche precedenti per questa query
    (usato per mostrare risultati diversi ad ogni ricerca)
    """
    key = (query.lower().strip(), comando)
    now = time.time()
    if key in _cache:
        ts, results = _cache[key]
        if now - ts < CACHE_TTL and results:
            # Mischiata con seed diverso per ogni ricerca
            shuffled = results.copy()
            # Usa search_count come seed per varietà controllata
            random.seed(search_count + int(ts))
            random.shuffle(shuffled)
            random.seed()  # Reset seed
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
            # Conta solo ricerche recenti (ultime 24 ore)
            if now - h['timestamp'] < 86400:
                count += 1
    return count

def set_cached_results(query: str, comando: str, results: List[Dict]):
    """Salva risultati in cache."""
    key = (query.lower().strip(), comando)
    _cache[key] = (time.time(), results)

def check_rate_limit(user_id: int) -> Tuple[bool, int]:
    """Controlla se l'utente ha superato il rate limit.
    Ritorna (ok, seconds_remaining)
    """
    now = time.time()
    user_calls = _rate_limits[user_id]
    # Rimuovi chiamate vecchie
    while user_calls and now - user_calls[0] > RATE_LIMIT_SECONDS:
        user_calls.popleft()
    if len(user_calls) >= RATE_LIMIT_MAX:
        wait = int(RATE_LIMIT_SECONDS - (now - user_calls[0]))
        return False, max(1, wait)
    user_calls.append(now)
    return True, 0

def parse_query_avanzato(args: str, default_max: int) -> Tuple[str, int, Optional[float], Optional[float]]:
    """Estrae query, limit, prezzo min e max.
    Supporta: 'iphone 15 5 min:500 max:1000'
    """
    query = args.strip()
    limit = default_max
    prezzo_min = None
    prezzo_max = None
    
    # Estrai prezzo min
    min_match = re.search(r'\bmin:(\d+)\b', query, re.IGNORECASE)
    if min_match:
        prezzo_min = float(min_match.group(1))
        query = query.replace(min_match.group(0), '').strip()
    
    # Estrai prezzo max
    max_match = re.search(r'\bmax:(\d+)\b', query, re.IGNORECASE)
    if max_match:
        prezzo_max = float(max_match.group(1))
        query = query.replace(max_match.group(0), '').strip()
    
    # Estrai numero risultati (ultimo numero senza prefisso)
    parts = query.rsplit(' ', 1)
    if len(parts) == 2 and parts[1].isdigit():
        num = int(parts[1])
        if 1 <= num <= MAX_RESULTS_MAX:
            limit = num
            query = parts[0].strip()
    
    return query, limit, prezzo_min, prezzo_max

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

def parse_query_e_limiti(args: str, default_max: int, max_allowed: int = 20) -> tuple:
    """Estrae query e numero risultati dalla stringa comando.
    Esempio: 'iphone 15 5' -> ('iphone 15', 5)
    """
    parts = args.strip().rsplit(' ', 1)
    if len(parts) == 2 and parts[1].isdigit():
        limit = int(parts[1])
        if 1 <= limit <= max_allowed:
            return parts[0], limit
    return args.strip(), default_max

# ======================
# UTILS (LOGICA PREZZI)
# ======================

def estrai_prezzo(prezzo_str: str) -> float:
    """Converte una stringa prezzo (es: '€ 499,00') in float."""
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
    """Ritorna la percentuale di sconto tra prezzo attuale e originale."""
    p = estrai_prezzo(prezzo)
    op = estrai_prezzo(old_price)
    if op in (0.0, 999_999.0) or p >= op:
        return 0.0
    return round((op - p) / op * 100, 1)


def calcola_qualita_score(item: Dict) -> float:
    """Calcola un punteggio di qualità basato su rating, recensioni, prezzo e sconto.
    
    Formula:
    - Base: 100 punti
    - Rating: + (rating * 15) punti (max 75 per rating 5.0)
    - Recensioni: + min(reviews / 5, 40) punti (max 40 per 200+ recensioni)
    - Prezzo: - (prezzo / 50) punti (penalità prezzo alto, scalata)
    - Sconto: + (sconto * 1.5) punti bonus (max 30 per sconto 20%+)
    - Trusted store bonus: +10 per Amazon, +5 per negozi noti
    """
    prezzo = estrai_prezzo(item.get("price", ""))
    rating = float(item.get("rating", 0) or 0)
    reviews = int(item.get("reviews", 0) or 0)
    old_price = item.get("old_price", "")
    negozio = item.get("source", "").lower()
    
    # Sconto
    sconto = 0.0
    if old_price:
        sconto = calcola_sconto(item.get("price", ""), old_price)
    
    score = 100.0
    
    # Rating bonus (0-75 punti)
    if rating >= 4.5 and reviews >= 50:
        score += 75  # Eccellente
    elif rating >= 4.0 and reviews >= 20:
        score += rating * 12  # Buono
    elif rating >= 3.5:
        score += rating * 8   # Discreto
    elif rating > 0:
        score += rating * 5   # Sotto la media
    
    # Recensioni bonus (0-40 punti)
    if reviews >= 500:
        score += 40
    elif reviews >= 100:
        score += 30
    elif reviews >= 50:
        score += 20
    elif reviews >= 10:
        score += 10
    
    # Penalità prezzo (scalata logaritmica per evitare bias troppo forte)
    if prezzo > 0 and prezzo < 999_999:
        # Per prodotti economici (<100€), penalità minore
        # Per prodotti cari (>500€), penalità maggiore
        if prezzo <= 100:
            score -= prezzo / 30
        elif prezzo <= 500:
            score -= prezzo / 40
        else:
            score -= prezzo / 50
    
    # Bonus sconto
    if sconto >= 30:
        score += 35  # Sconto eccezionale
    elif sconto >= 20:
        score += 25
    elif sconto >= 10:
        score += 15
    elif sconto > 0:
        score += 8
    
    # Bonus negozio trusted
    trusted_stores = ["amazon", "unieuro", "euronics", "mediaworld", "tronix", "expert"]
    if any(store in negozio for store in trusted_stores):
        if "amazon" in negozio:
            score += 12  # Amazon ha return policy eccellente
        else:
            score += 8
    
    return round(score, 2)


def filtra_bassa_qualita(risultati: List[Dict]) -> List[Dict]:
    """Filtra prodotti con qualità troppo bassa (rating < 3.0 e poche recensioni)."""
    filtrati = []
    for p in risultati:
        rating = float(p.get("rating", 0) or 0)
        reviews = int(p.get("reviews", 0) or 0)
        prezzo = estrai_prezzo(p.get("price", ""))
        
        # Skip solo se rating è molto basso (< 3.0) E ha poche recensioni (< 5)
        # Oppure se il prezzo è irrealistico (0€ o valore assurdo)
        if rating > 0 and rating < 3.0 and reviews < 5:
            continue
        if prezzo <= 0 or prezzo >= 999_999:
            continue
            
        filtrati.append(p)
    return filtrati


def ordina_per_valore(risultati: List[Dict]) -> List[Dict]:
    """Ordina risultati per punteggio qualità/prezzo decrescente."""
    # Calcola score per ogni item
    for item in risultati:
        item["_value_score"] = calcola_qualita_score(item)
    
    # Ordina per score decrescente
    return sorted(risultati, key=lambda x: x.get("_value_score", 0), reverse=True)

def pulisci_link(url: str) -> str:
    """Rimuove redirect e parametri di tracciamento dagli URL."""
    if not url or not isinstance(url, str):
        return ""
    try:
        url = unquote(url)
        if "google.com" in url:
            params = parse_qs(urlparse(url).query)
            for key in ("adurl", "url", "u", "destination", "q"):
                if key in params:
                    target = params[key][0]
                    if target.startswith("http"):
                        url = target
                        break
        for marker in ("?utm_", "&utm_", "?ref=", "&ref="):
            if marker in url:
                url = url[: url.index(marker)]
        return url.replace(" ", "%20")
    except Exception:
        return url

def is_valido(url: str) -> bool:
    try:
        p = urlparse(url)
        return all([p.scheme in ("http", "https"), p.netloc])
    except Exception:
        return False

def filtra_risultati_pertinenti(risultati: List[Dict], query: str) -> List[Dict]:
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
        if is_valido(link):
            p["_clean_link"] = link
            validi.append(p)
    return validi

# ======================
# UI BUILDER
# ======================

def get_valore_emoji(score: float) -> str:
    """Ritorna emoji indicatore di valore basato sullo score."""
    if score >= 180:
        return "🏆"
    elif score >= 160:
        return "⭐"
    elif score >= 140:
        return "✅"
    elif score >= 120:
        return "📊"
    else:
        return "⚪"


def get_valore_label(score: float) -> str:
    """Ritorna etichetta descrittiva del valore."""
    if score >= 180:
        return "Super Deal"
    elif score >= 160:
        return "Ottimo rapporto"
    elif score >= 140:
        return "Buon acquisto"
    elif score >= 120:
        return "Prezzo ok"
    else:
        return "Standard"


def build_embed(item: Dict, show_score: bool = True) -> discord.Embed:
    titolo = item.get("title", "Prodotto")[:MAX_TITLE_LEN]
    prezzo = item.get("price", "N/A")
    old_price = item.get("old_price")
    negozio = item.get("source", "Negozio")
    link = item.get("_clean_link", "")
    score = item.get("_value_score", 0)
    
    # Colore basato sullo score di valore
    if score >= 160:
        color = discord.Color.gold()
    elif score >= 140:
        color = discord.Color.green()
    elif "amazon" in negozio.lower():
        color = discord.Color.orange()
    else:
        color = discord.Color.blue()
    
    embed = discord.Embed(title=titolo, url=link, color=color)

    # Gestione del prezzo barrato nelle offerte
    if old_price:
        sconto = calcola_sconto(prezzo, old_price)
        embed.add_field(name="💰 Prezzo", value=f"~~{old_price}~~ → **{prezzo}**", inline=True)
        if sconto > 0:
            embed.add_field(name="🔥 Sconto", value=f"**-{sconto}%**", inline=True)
    else:
        embed.add_field(name="💰 Prezzo", value=f"**{prezzo}**", inline=True)

    embed.add_field(name="🏪 Negozio", value=negozio, inline=True)

    # Valutazione con numero recensioni
    if item.get("rating"):
        rating_val = float(item["rating"])
        stars = "⭐" * int(rating_val)
        reviews = item.get('reviews', 0)
        review_text = f"{reviews} rec." if reviews else ""
        embed.add_field(name="📊 Valutazione", value=f"{stars} **{rating_val}** {review_text}", inline=False)
    
    # Indicatore di valore qualità/prezzo
    if show_score and score > 0:
        emoji = get_valore_emoji(score)
        label = get_valore_label(score)
        embed.add_field(name=f"{emoji} Valore", value=f"**{label}**\n(Score: {score:.0f})", inline=True)

    if item.get("thumbnail"):
        embed.set_thumbnail(url=item["thumbnail"])
    
    return embed


async def invia_risultati_ottimizzati(ctx, prodotti: List[Dict], max_res: int, query: str = ""):
    """Invia risultati ordinati per valore con indicatore di qualità."""
    if not prodotti:
        await ctx.send("❌ Nessun risultato trovato. Prova a modificare i filtri di prezzo o la ricerca.")
        return
    
    count = min(len(prodotti), max_res)
    
    # Header informativo
    header = f"🎯 **{count} migliori offerte** per `{query}`\n"
    header += "_Ordinate per rapporto qualità/prezzo/recensioni_ ⭐\n"
    
    # Mostra il miglior score
    if prodotti:
        best_score = prodotti[0].get("_value_score", 0)
        if best_score >= 160:
            header += f"🏆 *Miglior valore trovato!*\n"
    
    if len(prodotti) > max_res:
        header += f"_(mostro {max_res} su {len(prodotti)} risultati)_"
    
    await ctx.send(header)
    
    for item in prodotti[:max_res]:
        try:
            embed = build_embed(item, show_score=True)
            view = discord.ui.View()
            view.add_item(discord.ui.Button(label=f"🛒 {item.get('source', 'Sito')}", url=item["_clean_link"]))
            await ctx.send(embed=embed, view=view)
            await asyncio.sleep(0.3)
        except Exception as e:
            logger.error(f"Errore invio risultato: {e}")
            continue

# ======================
# BOT CLASS & API
# ======================

class PrezzoBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents, help_command=None)
        self.http_session: Optional[aiohttp.ClientSession] = None

    async def setup_hook(self):
        self.http_session = aiohttp.ClientSession(timeout=REQUEST_TIMEOUT)

    async def on_ready(self):
        logger.info(f"✅ Bot online come {self.user}")

bot = PrezzoBot()

async def fetch_prodotti(query: str) -> List[Dict]:
    if not SERPAPI_KEY: return []
    params = {
        "engine": "google_shopping",
        "q": query, "hl": "it", "gl": "it", "api_key": SERPAPI_KEY, "num": "25",
    }
    try:
        async with bot.http_session.get(SERPAPI_URL, params=params) as resp:
            if resp.status != 200: return []
            data = await resp.json()
            return data.get("shopping_results", [])
    except Exception: return []

async def invia_risultati(ctx, prodotti: List[Dict], max_res: int, query: str = ""):
    if not prodotti:
        await ctx.send("❌ Nessun risultato trovato. Prova a modificare i filtri di prezzo o la ricerca.")
        return
    
    count = min(len(prodotti), max_res)
    header = f"🎯 **{count} risultati** per `{query}`" if query else f"🎯 **{count} risultati**"
    
    # Invia header
    if len(prodotti) > max_res:
        header += f"\n_(mostro {max_res} su {len(prodotti)})_"
    await ctx.send(header)
    
    for item in prodotti[:max_res]:
        try:
            embed = build_embed(item)
            view = discord.ui.View()
            view.add_item(discord.ui.Button(label=f"🛒 {item.get('source', 'Sito')}", url=item["_clean_link"]))
            await ctx.send(embed=embed, view=view)
            await asyncio.sleep(0.3)
        except Exception as e:
            logger.error(f"Errore invio risultato: {e}")
            continue

# ======================
# COMANDI
# ======================

@bot.command()
async def help(ctx):
    embed = discord.Embed(
        title="🤖 PrezzoBot — Guida Completa",
        description="Trova prezzi e offerte reali dal web.",
        color=discord.Color.blue()
    )
    embed.add_field(name="🔎 `!cerca [prodotto] [n] [min:X] [max:Y]`", value="Cerca prezzi.\n• `n` = numero risultati (1-25)\n• `min:X` = prezzo minimo\n• `max:Y` = prezzo massimo", inline=False)
    embed.add_field(name="🛒 `!amazon [prodotto] [n]`", value="Solo risultati Amazon.", inline=False)
    embed.add_field(name="🔥 `!offerte [prodotto] [n]`", value="Solo prodotti in offerta.", inline=False)
    embed.add_field(name="⚔️ `!confronta [prodotto]`", value="Confronta prezzi nei top 5 negozi.", inline=False)
    embed.add_field(name="📜 `!storico`", value="Le tue ultime 10 ricerche.", inline=False)
    embed.add_field(name="💡 Esempi", value="```!cerca iphone 15 5\n!cerca ps5 min:400 max:500\n!amazon airpods 3\n!confronta samsung s24```", inline=False)
    embed.add_field(name="🎲 Varietà", value="Cerca più volte lo stesso prodotto per vedere risultati diversi!", inline=False)
    embed.add_field(name="⏱️ Limiti", value="Max 5 comandi/minuto per utente | Cache 5 min", inline=False)
    embed.set_footer(text="💰 Prezzi in tempo reale via Google Shopping | Ordinati per qualità/prezzo/recensioni")
    await ctx.send(embed=embed)

async def _check_rate_limit(ctx) -> bool:
    """Controlla rate limit e invia messaggio se superato."""
    ok, wait = check_rate_limit(ctx.author.id)
    if not ok:
        await ctx.send(f"⏱️ **Rate limit!** Aspetta {wait} secondi prima di fare un'altra ricerca.", delete_after=10)
        return False
    return True

@bot.command()
async def cerca(ctx, *, args: str):
    if not await _check_rate_limit(ctx):
        return
    
    query, limit, prezzo_min, prezzo_max = parse_query_avanzato(args, MAX_RESULTS_DEFAULT)
    if not query:
        await ctx.send("⚠️ Specifica cosa cercare! Esempio: `!cerca iphone 15`")
        return
    
    # Costruisci messaggio di ricerca
    filtri = []
    if prezzo_min: filtri.append(f"min €{prezzo_min:.0f}")
    if prezzo_max: filtri.append(f"max €{prezzo_max:.0f}")
    filtri_str = f" ({', '.join(filtri)})" if filtri else ""
    
    msg = await ctx.send(f"🔎 Cerco **{query}**{filtri_str}...")
    
    try:
        # Conta ricerche precedenti per questa query
        search_count = count_previous_searches(ctx.author.id, query)
        
        # Prova cache prima con varietà basata sul conteggio
        risultati = get_cached_results(query, "cerca", search_count)
        if risultati is None:
            risultati = await fetch_prodotti(query)
            risultati = filtra_risultati_pertinenti(risultati, query)
            risultati = filtra_link_validi(risultati)
            risultati = filtra_bassa_qualita(risultati)
            set_cached_results(query, "cerca", risultati)
            # Mischa con seed basato sul conteggio
            shuffled = risultati.copy()
            random.seed(search_count)
            random.shuffle(shuffled)
            random.seed()
            risultati = shuffled
        
        # Applica filtri prezzo
        if prezzo_min is not None or prezzo_max is not None:
            risultati = filtra_per_prezzo(risultati, prezzo_min, prezzo_max)
        
        # Ordina per valore
        risultati = ordina_per_valore(risultati)
        
        # Salva nello storico
        add_to_history(ctx.author.id, query, risultati)
        
        await msg.delete()
        await invia_risultati_ottimizzati(ctx, risultati, limit, query)
        
    except Exception as e:
        logger.error(f"Errore in !cerca: {e}")
        await msg.edit(content=f"❌ Errore durante la ricerca. Riprova più tardi.")

@bot.command()
async def amazon(ctx, *, args: str):
    if not await _check_rate_limit(ctx):
        return
    
    query, limit, prezzo_min, prezzo_max = parse_query_avanzato(args, MAX_RESULTS_DEFAULT)
    if not query:
        await ctx.send("⚠️ Specifica cosa cercare! Esempio: `!amazon iphone 15`")
        return
    
    msg = await ctx.send(f"🛒 Cerco **{query}** su Amazon...")
    
    try:
        # Conta ricerche precedenti
        search_count = count_previous_searches(ctx.author.id, f"{query} amazon")
        
        # Prova cache prima
        cache_key = f"{query} amazon"
        risultati = get_cached_results(cache_key, "amazon", search_count)
        if risultati is None:
            risultati = await fetch_prodotti(cache_key)
            risultati = [r for r in risultati if "amazon" in r.get("source", "").lower()]
            risultati = filtra_risultati_pertinenti(risultati, query)
            risultati = filtra_link_validi(risultati)
            risultati = filtra_bassa_qualita(risultati)
            set_cached_results(cache_key, "amazon", risultati)
            # Mischa con seed basato sul conteggio
            shuffled = risultati.copy()
            random.seed(search_count)
            random.shuffle(shuffled)
            random.seed()
            risultati = shuffled
        
        if prezzo_min is not None or prezzo_max is not None:
            risultati = filtra_per_prezzo(risultati, prezzo_min, prezzo_max)
        
        risultati = ordina_per_valore(risultati)
        add_to_history(ctx.author.id, f"{query} (Amazon)", risultati)
        
        await msg.delete()
        await invia_risultati_ottimizzati(ctx, risultati, limit, query)
        
    except Exception as e:
        logger.error(f"Errore in !amazon: {e}")
        await msg.edit(content=f"❌ Errore durante la ricerca. Riprova più tardi.")

@bot.command()
async def offerte(ctx, *, args: str):
    if not await _check_rate_limit(ctx):
        return
    
    query, limit, prezzo_min, prezzo_max = parse_query_avanzato(args, MAX_RESULTS_OFFERTE)
    if not query:
        await ctx.send("⚠️ Specifica cosa cercare! Esempio: `!offerte iphone 15`")
        return
    
    msg = await ctx.send(f"🔥 Cerco le migliori offerte per **{query}**...")
    
    try:
        # Conta ricerche precedenti
        search_count = count_previous_searches(ctx.author.id, f"{query} offerte")
        
        risultati = get_cached_results(query, "offerte", search_count)
        if risultati is None:
            risultati = await fetch_prodotti(query)
            risultati = [r for r in risultati if r.get("old_price")]
            risultati = filtra_risultati_pertinenti(risultati, query)
            risultati = filtra_link_validi(risultati)
            risultati = filtra_bassa_qualita(risultati)
            set_cached_results(query, "offerte", risultati)
            # Mischa con seed basato sul conteggio
            shuffled = risultati.copy()
            random.seed(search_count)
            random.shuffle(shuffled)
            random.seed()
            risultati = shuffled
        
        if prezzo_min is not None or prezzo_max is not None:
            risultati = filtra_per_prezzo(risultati, prezzo_min, prezzo_max)
        
        # Combina sconto con score qualità
        risultati = ordina_per_valore(risultati)
        risultati.sort(key=lambda x: calcola_sconto(x.get("price", ""), x.get("old_price", "")), reverse=True)
        
        add_to_history(ctx.author.id, f"{query} (offerte)", risultati)
        
        await msg.delete()
        await invia_risultati_ottimizzati(ctx, risultati, limit, query)
        
    except Exception as e:
        logger.error(f"Errore in !offerte: {e}")
        await msg.edit(content=f"❌ Errore durante la ricerca. Riprova più tardi.")

@bot.command()
async def confronta(ctx, *, args: str):
    """Confronta prezzi nei top negozi."""
    if not await _check_rate_limit(ctx):
        return
    
    query, _, prezzo_min, prezzo_max = parse_query_avanzato(args, 5)
    if not query:
        await ctx.send("⚠️ Specifica cosa confrontare! Esempio: `!confronta iphone 15`")
        return
    
    msg = await ctx.send(f"⚔️ Confronto prezzi per **{query}**...")
    
    try:
        risultati = get_cached_results(query, "confronta")
        if risultati is None:
            risultati = await fetch_prodotti(query)
            risultati = filtra_risultati_pertinenti(risultati, query)
            risultati = filtra_link_validi(risultati)
            risultati = filtra_bassa_qualita(risultati)
            set_cached_results(query, "confronta", risultati)
        
        if prezzo_min is not None or prezzo_max is not None:
            risultati = filtra_per_prezzo(risultati, prezzo_min, prezzo_max)
        
        if not risultati:
            await msg.edit(content="❌ Nessun risultato trovato per il confronto.")
            return
        
        # Raggruppa per negozio e prende il migliore per ognuno (usando score valore)
        for r in risultati:
            r["_value_score"] = calcola_qualita_score(r)
        
        negozi_migliori = {}
        for r in risultati:
            negozio = r.get("source", "Sconosciuto")
            # Per ogni negozio, prendi quello con miglior score valore
            if negozio not in negozi_migliori or r.get("_value_score", 0) > negozi_migliori[negozio].get("_value_score", 0):
                negozi_migliori[negozio] = r
        
        # Prendi top 5 negozi ordinati per score valore (non solo prezzo)
        top_negozi = sorted(negozi_migliori.values(), key=lambda x: x.get("_value_score", 0), reverse=True)[:5]
        
        embed = discord.Embed(
            title=f"⚔️ Confronto Valore: {query[:50]}",
            description="Confronto per miglior rapporto qualità/prezzo/recensioni",
            color=discord.Color.gold()
        )
        
        for i, item in enumerate(top_negozi, 1):
            negozio = item.get("source", "Sconosciuto")
            prezzo = item.get("price", "N/A")
            old = item.get("old_price", "")
            sconto = calcola_sconto(prezzo, old) if old else 0
            rating = float(item.get("rating", 0) or 0)
            reviews = int(item.get("reviews", 0) or 0)
            score = item.get("_value_score", 0)
            
            sconto_str = f" 🔥-{sconto:.0f}%" if sconto > 0 else ""
            rating_str = f" ⭐{rating}" if rating > 0 else ""
            reviews_str = f" ({reviews} rec.)" if reviews > 0 else ""
            valore_emoji = get_valore_emoji(score)
            
            embed.add_field(
                name=f"{i}. {negozio} {valore_emoji}",
                value=f"💰 **{prezzo}**{sconto_str}{rating_str}{reviews_str}\n[Apri link]({item['_clean_link']})",
                inline=False
            )
        
        add_to_history(ctx.author.id, f"{query} (confronto)", risultati)
        await msg.delete()
        await ctx.send(embed=embed)
        
    except Exception as e:
        logger.error(f"Errore in !confronta: {e}")
        await msg.edit(content=f"❌ Errore durante il confronto. Riprova più tardi.")

@bot.command()
async def storico(ctx):
    """Mostra le ultime ricerche dell'utente."""
    history = _search_history.get(ctx.author.id, [])
    if not history:
        await ctx.send("📭 Nessuna ricerca nello storico. Inizia a cercare con `!cerca`!")
        return
    
    embed = discord.Embed(
        title="📜 Le tue ultime ricerche",
        color=discord.Color.purple()
    )
    
    for i, h in enumerate(reversed(history[-10:]), 1):
        time_ago = int((time.time() - h["timestamp"]) / 60)
        time_str = f"{time_ago} min fa" if time_ago < 60 else f"{time_ago // 60} ore fa"
        embed.add_field(
            name=f"{i}. {h['query'][:40]}",
            value=f"📦 {h['results_count']} risultati • {time_str}",
            inline=False
        )
    
    await ctx.send(embed=embed)

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    bot.run(DISCORD_TOKEN)