"""
Dati mock per fallback quando SerpAPI non funziona.
"""
from typing import List, Dict
import random

MOCK_DB = {
    "ps5": [
        {"title": "Sony PlayStation 5 Console Standard", "price": "€499,99", "old_price": "", "rating": 4.8, "reviews": 1250, "source": "Amazon", "link": "https://www.amazon.it/dp/B08HHV89WV", "_clean_link": "https://www.amazon.it/dp/B08HHV89WV"},
        {"title": "Sony PlayStation 5 Digital Edition", "price": "€399,99", "old_price": "€449,99", "rating": 4.7, "reviews": 890, "source": "Euronics", "link": "https://www.euronics.it", "_clean_link": "https://www.euronics.it"},
        {"title": "PS5 Console + God of War Ragnarök", "price": "€549,99", "old_price": "€599,99", "rating": 4.9, "reviews": 420, "source": "MediaWorld", "link": "https://www.mediaworld.it", "_clean_link": "https://www.mediaworld.it"},
    ],
    "iphone 15": [
        {"title": "Apple iPhone 15 128GB Black", "price": "€899,00", "old_price": "€939,00", "rating": 4.7, "reviews": 2100, "source": "Amazon", "link": "https://www.amazon.it", "_clean_link": "https://www.amazon.it"},
        {"title": "iPhone 15 256GB Blue", "price": "€1.029,00", "old_price": "€1.089,00", "rating": 4.8, "reviews": 1560, "source": "Apple Store", "link": "https://www.apple.com/it", "_clean_link": "https://www.apple.com/it"},
        {"title": "Apple iPhone 15 128GB Pink", "price": "€879,00", "old_price": "", "rating": 4.6, "reviews": 980, "source": "Euronics", "link": "https://www.euronics.it", "_clean_link": "https://www.euronics.it"},
    ],
    "samsung s24": [
        {"title": "Samsung Galaxy S24 256GB Black", "price": "€799,00", "old_price": "€899,00", "rating": 4.5, "reviews": 780, "source": "Amazon", "link": "https://www.amazon.it", "_clean_link": "https://www.amazon.it"},
    ],
    "macbook": [
        {"title": "Apple MacBook Air M3 13\"", "price": "€1.199,00", "old_price": "€1.299,00", "rating": 4.8, "reviews": 3400, "source": "Apple Store", "link": "https://www.apple.com/it", "_clean_link": "https://www.apple.com/it"},
    ],
    "airpods": [
        {"title": "Apple AirPods Pro 2", "price": "€229,00", "old_price": "€279,00", "rating": 4.7, "reviews": 5600, "source": "Amazon", "link": "https://www.amazon.it", "_clean_link": "https://www.amazon.it"},
    ],
    "switch": [
        {"title": "Nintendo Switch OLED Model", "price": "€299,00", "old_price": "€349,00", "rating": 4.8, "reviews": 4500, "source": "Amazon", "link": "https://www.amazon.it", "_clean_link": "https://www.amazon.it"},
    ],
    "xbox": [
        {"title": "Xbox Series X 1TB", "price": "€499,00", "old_price": "", "rating": 4.7, "reviews": 1800, "source": "Amazon", "link": "https://www.amazon.it", "_clean_link": "https://www.amazon.it"},
    ],
}


def get_mock_results(query: str) -> List[Dict]:
    """Ritorna prodotti mock per la query."""
    query_lower = query.lower().strip()
    
    # Cerca match
    for key, products in MOCK_DB.items():
        if key in query_lower or query_lower in key:
            return [p.copy() for p in products]
    
    # Generici
    return [
        {"title": f"{query.title()} - Prodotto Demo A", "price": f"€{random.randint(100,500)},00", "old_price": "", "rating": 4.5, "reviews": random.randint(50,500), "source": "Amazon", "link": "https://www.amazon.it", "_clean_link": "https://www.amazon.it"},
        {"title": f"{query.title()} - Prodotto Demo B", "price": f"€{random.randint(100,500)},00", "old_price": f"€{random.randint(550,700)},00", "rating": 4.2, "reviews": random.randint(50,500), "source": "Euronics", "link": "https://www.euronics.it", "_clean_link": "https://www.euronics.it"},
    ]
