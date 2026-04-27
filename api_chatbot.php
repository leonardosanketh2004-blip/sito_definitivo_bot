<?php
/**
 * PrezzoBot Chat API
 * Replica le funzionalità dei bot Discord/Telegram per il chatbot web
 */

header('Content-Type: application/json');
header('Access-Control-Allow-Origin: *');
header('Access-Control-Allow-Methods: POST');
header('Access-Control-Allow-Headers: Content-Type');

// Load environment variables
$envFile = __DIR__ . '/.env';
$env = [];
if (file_exists($envFile)) {
    $lines = file($envFile, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES);
    foreach ($lines as $line) {
        if (strpos($line, '=') !== false && strpos($line, '#') !== 0) {
            list($key, $value) = explode('=', $line, 2);
            $env[trim($key)] = trim($value);
        }
    }
}

$SERPAPI_KEY = $env['SERPAPI_KEY'] ?? '';

// Constants
const MAX_RESULTS_DEFAULT = 3;
const MAX_RESULTS_OFFERTE = 8;
const MAX_RESULTS_MAX = 25;
const CACHE_TTL = 300; // 5 minutes

// Blacklist keywords
const BLACKLIST_KEYWORDS = ['cover', 'custodia', 'vetro', 'case', 'cavo', 'pellicola', 'caricatore', 
    'adesivo', 'skin', 'supporto', 'base', 'stand', 'controller', 'joystick', 
    'gommini', 'alimentatore', 'dock', 'hub', 'scocca', 'tasti', 'ricambio',
    'adattatore', 'protezione', 'borsa', 'trasporto', 'proteggi', 'kit'];

// Simple file-based cache
$cacheDir = __DIR__ . '/cache';
if (!is_dir($cacheDir)) {
    mkdir($cacheDir, 0755, true);
}

function getCacheKey($query, $command) {
    return md5($query . '|' . $command);
}

function getCachedResults($query, $command, $searchCount = 0) {
    global $cacheDir;
    $key = getCacheKey($query, $command);
    $file = $cacheDir . '/' . $key . '.json';
    
    if (file_exists($file)) {
        $data = json_decode(file_get_contents($file), true);
        if ($data && (time() - $data['timestamp']) < CACHE_TTL) {
            // Shuffle con seed basato sul conteggio ricerche per varietà
            $results = $data['results'];
            srand($searchCount + $data['timestamp']);
            shuffle($results);
            srand();
            return $results;
        }
    }
    return null;
}

function setCachedResults($query, $command, $results) {
    global $cacheDir;
    $key = getCacheKey($query, $command);
    $file = $cacheDir . '/' . $key . '.json';
    
    file_put_contents($file, json_encode([
        'timestamp' => time(),
        'results' => $results
    ]));
}

function extractPrice($priceStr) {
    if (empty($priceStr)) return 999999.0;
    $cleaned = preg_replace('/[^\d,.]/', '', $priceStr);
    $cleaned = str_replace(',', '.', $cleaned);
    $parts = explode('.', $cleaned);
    if (count($parts) > 2) {
        $cleaned = implode('', array_slice($parts, 0, -1)) . '.' . end($parts);
    }
    return is_numeric($cleaned) ? (float)$cleaned : 999999.0;
}

function calculateDiscount($price, $oldPrice) {
    $p = extractPrice($price);
    $op = extractPrice($oldPrice);
    if ($op == 0 || $op == 999999.0 || $p >= $op) return 0;
    return round(($op - $p) / $op * 100, 1);
}

function calculateQualityScore($item) {
    $prezzo = extractPrice($item['price'] ?? '');
    $rating = floatval($item['rating'] ?? 0);
    $reviews = intval($item['reviews'] ?? 0);
    $oldPrice = $item['old_price'] ?? '';
    $negozio = strtolower($item['source'] ?? '');
    
    $sconto = 0;
    if ($oldPrice) {
        $sconto = calculateDiscount($item['price'] ?? '', $oldPrice);
    }
    
    $score = 100.0;
    
    // Rating bonus
    if ($rating >= 4.5 && $reviews >= 50) {
        $score += 75;
    } elseif ($rating >= 4.0 && $reviews >= 20) {
        $score += $rating * 12;
    } elseif ($rating >= 3.5) {
        $score += $rating * 8;
    } elseif ($rating > 0) {
        $score += $rating * 5;
    }
    
    // Recensioni bonus
    if ($reviews >= 500) {
        $score += 40;
    } elseif ($reviews >= 100) {
        $score += 30;
    } elseif ($reviews >= 50) {
        $score += 20;
    } elseif ($reviews >= 10) {
        $score += 10;
    }
    
    // Penalità prezzo scalata
    if ($prezzo > 0 && $prezzo < 999999) {
        if ($prezzo <= 100) {
            $score -= $prezzo / 30;
        } elseif ($prezzo <= 500) {
            $score -= $prezzo / 40;
        } else {
            $score -= $prezzo / 50;
        }
    }
    
    // Bonus sconto
    if ($sconto >= 30) {
        $score += 35;
    } elseif ($sconto >= 20) {
        $score += 25;
    } elseif ($sconto >= 10) {
        $score += 15;
    } elseif ($sconto > 0) {
        $score += 8;
    }
    
    // Bonus negozio trusted
    $trusted = ['amazon', 'unieuro', 'euronics', 'mediaworld', 'tronix', 'expert'];
    foreach ($trusted as $store) {
        if (strpos($negozio, $store) !== false) {
            $score += (strpos($negozio, 'amazon') !== false) ? 12 : 8;
            break;
        }
    }
    
    return round($score, 2);
}

function getValoreEmoji($score) {
    if ($score >= 180) return '🏆';
    if ($score >= 160) return '⭐';
    if ($score >= 140) return '✅';
    if ($score >= 120) return '📊';
    return '⚪';
}

function getValoreLabel($score) {
    if ($score >= 180) return 'Super Deal';
    if ($score >= 160) return 'Ottimo rapporto';
    if ($score >= 140) return 'Buon acquisto';
    if ($score >= 120) return 'Prezzo ok';
    return 'Standard';
}

function filterLowQuality($results) {
    $filtered = [];
    foreach ($results as $p) {
        $rating = floatval($p['rating'] ?? 0);
        $reviews = intval($p['reviews'] ?? 0);
        $prezzo = extractPrice($p['price'] ?? '');
        
        if ($rating > 0 && $rating < 3.0 && $reviews < 5) continue;
        if ($prezzo <= 0 || $prezzo >= 999999) continue;
        $filtered[] = $p;
    }
    return $filtered;
}

function sortByValue($results) {
    foreach ($results as &$item) {
        $item['_value_score'] = calculateQualityScore($item);
    }
    usort($results, function($a, $b) {
        return ($b['_value_score'] ?? 0) <=> ($a['_value_score'] ?? 0);
    });
    return $results;
}

function cleanLink($url) {
    if (empty($url)) return '';
    $url = urldecode($url);
    
    if (strpos($url, 'google.com') !== false) {
        $parsed = parse_url($url);
        if (isset($parsed['query'])) {
            parse_str($parsed['query'], $params);
            foreach (['adurl', 'url', 'u', 'destination', 'q'] as $key) {
                if (isset($params[$key])) {
                    $target = $params[$key];
                    if (strpos($target, 'http') === 0) {
                        $url = $target;
                        break;
                    }
                }
            }
        }
    }
    
    foreach (['?utm_', '&utm_', '?ref=', '&ref='] as $marker) {
        $pos = strpos($url, $marker);
        if ($pos !== false) {
            $url = substr($url, 0, $pos);
        }
    }
    
    return str_replace(' ', '%20', $url);
}

function isValidUrl($url) {
    $parsed = parse_url($url);
    return isset($parsed['scheme']) && in_array($parsed['scheme'], ['http', 'https']) && isset($parsed['host']);
}

function filterResults($results, $query) {
    $queryLower = strtolower($query);
    $isConsole = strpos($queryLower, 'ps5') !== false || 
                 strpos($queryLower, 'playstation 5') !== false || 
                 strpos($queryLower, 'xbox series') !== false || 
                 strpos($queryLower, 'switch') !== false;
    
    $filtered = [];
    foreach ($results as $p) {
        $title = strtolower($p['title'] ?? '');
        $priceVal = extractPrice($p['price'] ?? '');
        
        $hasAccessory = false;
        foreach (BLACKLIST_KEYWORDS as $kw) {
            if (strpos($title, $kw) !== false) {
                $hasAccessory = true;
                break;
            }
        }
        
        $suspiciousPrice = $isConsole && $priceVal < 150.0;
        
        if (!$hasAccessory && !$suspiciousPrice) {
            $filtered[] = $p;
        }
    }
    return $filtered;
}

function filterValidLinks($results) {
    $valid = [];
    foreach ($results as $p) {
        $link = cleanLink($p['link'] ?? $p['product_link'] ?? '');
        if (isValidUrl($link)) {
            $p['_clean_link'] = $link;
            $valid[] = $p;
        }
    }
    return $valid;
}

function filterByPrice($results, $min, $max) {
    if ($min === null && $max === null) return $results;
    
    $filtered = [];
    foreach ($results as $p) {
        $price = extractPrice($p['price'] ?? '');
        if ($min !== null && $price < $min) continue;
        if ($max !== null && $price > $max) continue;
        $filtered[] = $p;
    }
    return $filtered;
}

function parseQuery($args, $defaultMax) {
    $query = trim($args);
    $limit = $defaultMax;
    $priceMin = null;
    $priceMax = null;
    
    // Extract min price
    if (preg_match('/\bmin:(\d+)\b/i', $query, $matches)) {
        $priceMin = (float)$matches[1];
        $query = str_replace($matches[0], '', $query);
    }
    
    // Extract max price
    if (preg_match('/\bmax:(\d+)\b/i', $query, $matches)) {
        $priceMax = (float)$matches[1];
        $query = str_replace($matches[0], '', $query);
    }
    
    // Extract limit (last number)
    $parts = preg_split('/\s+/', trim($query));
    if (count($parts) >= 2 && is_numeric(end($parts))) {
        $num = (int)end($parts);
        if ($num >= 1 && $num <= MAX_RESULTS_MAX) {
            $limit = $num;
            array_pop($parts);
            $query = implode(' ', $parts);
        }
    }
    
    return [trim($query), $limit, $priceMin, $priceMax];
}

function fetchProducts($query, $apiKey) {
    if (empty($apiKey)) {
        return ['error' => 'API key not configured'];
    }
    
    $url = 'https://serpapi.com/search.json?' . http_build_query([
        'engine' => 'google_shopping',
        'q' => $query,
        'hl' => 'it',
        'gl' => 'it',
        'api_key' => $apiKey,
        'num' => '25'
    ]);
    
    $ch = curl_init();
    curl_setopt($ch, CURLOPT_URL, $url);
    curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
    curl_setopt($ch, CURLOPT_TIMEOUT, 12);
    curl_setopt($ch, CURLOPT_FOLLOWLOCATION, true);
    
    $response = curl_exec($ch);
    $httpCode = curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);
    
    if ($httpCode !== 200 || !$response) {
        return ['error' => 'Search failed', 'code' => $httpCode];
    }
    
    $data = json_decode($response, true);
    return $data['shopping_results'] ?? [];
}

function buildProductHtml($item, $showScore = true) {
    $title = htmlspecialchars(substr($item['title'] ?? 'Prodotto', 0, 80));
    $price = $item['price'] ?? 'N/A';
    $oldPrice = $item['old_price'] ?? null;
    $source = htmlspecialchars($item['source'] ?? 'Negozio');
    $link = $item['_clean_link'] ?? '#';
    $thumbnail = $item['thumbnail'] ?? '';
    $rating = $item['rating'] ?? null;
    $reviews = $item['reviews'] ?? null;
    $score = $item['_value_score'] ?? 0;
    
    // Colore bordo basato su score
    if ($score >= 160) {
        $colorClass = 'border-yellow-400 dark:border-yellow-600 bg-yellow-50 dark:bg-yellow-900/20';
    } elseif ($score >= 140) {
        $colorClass = 'border-green-400 dark:border-green-600 bg-green-50 dark:bg-green-900/20';
    } else {
        $colorClass = (stripos($source, 'amazon') !== false) ? 'border-orange-200 dark:border-orange-800' : 'border-gray-200 dark:border-gray-700';
    }
    $iconColor = (stripos($source, 'amazon') !== false) ? 'text-orange-500' : 'text-blue-500';
    
    $html = '<div class="border ' . $colorClass . ' rounded-xl p-3 mb-2 bg-white dark:bg-slate-800">';
    
    if ($thumbnail) {
        $html .= '<img src="' . htmlspecialchars($thumbnail) . '" class="w-full h-24 object-contain rounded-lg mb-2" alt="">';
    }
    
    // Indicatore valore in alto
    if ($showScore && $score > 0) {
        $emoji = getValoreEmoji($score);
        $label = getValoreLabel($score);
        $badgeColor = ($score >= 160) ? 'bg-yellow-100 text-yellow-700 dark:bg-yellow-900/40 dark:text-yellow-300' : 
                      (($score >= 140) ? 'bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300' : 'bg-gray-100 text-gray-600 dark:bg-gray-700');
        $html .= '<span class="inline-block text-xs px-2 py-1 rounded ' . $badgeColor . ' mb-1">' . $emoji . ' ' . $label . '</span>';
    }
    
    $html .= '<p class="font-semibold text-sm mb-1 line-clamp-2">' . $title . '</p>';
    
    if ($oldPrice) {
        $discount = calculateDiscount($price, $oldPrice);
        $html .= '<p class="text-sm"><span class="line-through text-gray-400">' . htmlspecialchars($oldPrice) . '</span> ';
        $html .= '<span class="font-bold text-green-600">' . htmlspecialchars($price) . '</span>';
        if ($discount > 0) {
            $html .= ' <span class="text-xs bg-red-100 text-red-600 px-1 rounded">-' . $discount . '%</span>';
        }
        $html .= '</p>';
    } else {
        $html .= '<p class="font-bold text-sm">' . htmlspecialchars($price) . '</p>';
    }
    
    $html .= '<p class="text-xs text-gray-500 mt-1"><i class="fas fa-store ' . $iconColor . '"></i> ' . $source . '</p>';
    
    if ($rating) {
        $stars = str_repeat('⭐', (int)floatval($rating));
        $html .= '<p class="text-xs text-gray-500">📊 ' . $stars . ' <b>' . $rating . '</b>';
        if ($reviews) {
            $html .= ' (' . $reviews . ' rec.)';
        }
        $html .= '</p>';
    }
    
    $html .= '<a href="' . htmlspecialchars($link) . '" target="_blank" class="mt-2 block text-center bg-blue-600 hover:bg-blue-700 text-white text-xs py-2 rounded-lg transition">🛒 Apri Offerta</a>';
    $html .= '</div>';
    
    return $html;
}

// Main handler
$input = json_decode(file_get_contents('php://input'), true);
$command = $input['command'] ?? '';
$args = $input['args'] ?? '';
$searchCount = intval($input['search_count'] ?? 0);

if (empty($command) || empty($args)) {
    echo json_encode(['error' => 'Comando o argomenti mancanti']);
    exit;
}

$result = ['query' => $args, 'results' => [], 'html' => '', 'search_count' => $searchCount];

switch ($command) {
    case '!cerca':
        list($query, $limit, $min, $max) = parseQuery($args, MAX_RESULTS_DEFAULT);
        
        if (empty($query)) {
            echo json_encode(['error' => 'Specifica cosa cercare']);
            exit;
        }
        
        $cacheKey = strtolower(trim($query)) . '|cerca';
        $products = getCachedResults($query, 'cerca', $searchCount);
        
        if ($products === null) {
            $products = fetchProducts($query, $SERPAPI_KEY);
            if (isset($products['error'])) {
                echo json_encode(['error' => $products['error']]);
                exit;
            }
            $products = filterResults($products, $query);
            $products = filterValidLinks($products);
            $products = filterLowQuality($products);
            setCachedResults($query, 'cerca', $products);
            // Shuffle con seed per varietà
            srand($searchCount);
            shuffle($products);
            srand();
        }
        
        $products = filterByPrice($products, $min, $max);
        $products = sortByValue($products);
        
        $result['query'] = $query;
        $result['results'] = array_slice($products, 0, $limit);
        
        $html = '🎯 <b>' . count($result['results']) . ' migliori offerte</b> per <code>' . htmlspecialchars($query) . '</code><br>';
        $html .= '<i>Ordinate per qualità/prezzo/recensioni ⭐</i><br><br>';
        if (!empty($products) && ($products[0]['_value_score'] ?? 0) >= 160) {
            $html .= '🏆 <i>Miglior valore trovato!</i><br>';
        }
        foreach (array_slice($products, 0, $limit) as $item) {
            $html .= buildProductHtml($item, true);
        }
        $result['html'] = $html;
        break;
        
    case '!amazon':
        list($query, $limit, $min, $max) = parseQuery($args, MAX_RESULTS_DEFAULT);
        
        if (empty($query)) {
            echo json_encode(['error' => 'Specifica cosa cercare']);
            exit;
        }
        
        $cacheKey = strtolower(trim($query)) . ' amazon|amazon';
        $products = getCachedResults($query . ' amazon', 'amazon', $searchCount);
        
        if ($products === null) {
            $products = fetchProducts($query . ' amazon', $SERPAPI_KEY);
            if (isset($products['error'])) {
                echo json_encode(['error' => $products['error']]);
                exit;
            }
            $products = array_filter($products, function($p) {
                return stripos($p['source'] ?? '', 'amazon') !== false;
            });
            $products = filterResults($products, $query);
            $products = filterValidLinks($products);
            $products = filterLowQuality($products);
            setCachedResults($query . ' amazon', 'amazon', $products);
            // Shuffle con seed per varietà
            srand($searchCount);
            shuffle($products);
            srand();
        }
        
        $products = filterByPrice($products, $min, $max);
        $products = sortByValue($products);
        
        $result['query'] = $query . ' (Amazon)';
        $result['results'] = array_slice($products, 0, $limit);
        
        $html = '🛒 <b>' . count($result['results']) . ' migliori su Amazon</b> per <code>' . htmlspecialchars($query) . '</code><br>';
        $html .= '<i>Ordinate per qualità/prezzo/recensioni ⭐</i><br><br>';
        foreach (array_slice($products, 0, $limit) as $item) {
            $html .= buildProductHtml($item, true);
        }
        $result['html'] = $html;
        break;
        
    case '!offerte':
        list($query, $limit, $min, $max) = parseQuery($args, MAX_RESULTS_OFFERTE);
        
        if (empty($query)) {
            echo json_encode(['error' => 'Specifica cosa cercare']);
            exit;
        }
        
        $products = getCachedResults($query, 'offerte', $searchCount);
        
        if ($products === null) {
            $products = fetchProducts($query, $SERPAPI_KEY);
            if (isset($products['error'])) {
                echo json_encode(['error' => $products['error']]);
                exit;
            }
            $products = array_filter($products, function($p) {
                return !empty($p['old_price']);
            });
            $products = filterResults($products, $query);
            $products = filterValidLinks($products);
            $products = filterLowQuality($products);
            setCachedResults($query, 'offerte', $products);
            // Shuffle con seed per varietà
            srand($searchCount);
            shuffle($products);
            srand();
        }
        
        $products = filterByPrice($products, $min, $max);
        $products = sortByValue($products);
        
        $result['query'] = $query . ' (offerte)';
        $result['results'] = array_slice($products, 0, $limit);
        
        $html = '🔥 <b>' . count($result['results']) . ' migliori offerte</b> per <code>' . htmlspecialchars($query) . '</code><br>';
        $html .= '<i>Ordinate per qualità/sconto/recensioni ⭐</i><br><br>';
        foreach (array_slice($products, 0, $limit) as $item) {
            $html .= buildProductHtml($item, true);
        }
        $result['html'] = $html;
        break;
        
    case '!confronta':
        list($query, $limit, $min, $max) = parseQuery($args, 5);
        
        if (empty($query)) {
            echo json_encode(['error' => 'Specifica cosa confrontare']);
            exit;
        }
        
        $products = getCachedResults($query, 'confronta', $searchCount);
        
        if ($products === null) {
            $products = fetchProducts($query, $SERPAPI_KEY);
            if (isset($products['error'])) {
                echo json_encode(['error' => $products['error']]);
                exit;
            }
            $products = filterResults($products, $query);
            $products = filterValidLinks($products);
            $products = filterLowQuality($products);
            setCachedResults($query, 'confronta', $products);
            // Shuffle con seed per varietà
            srand($searchCount);
            shuffle($products);
            srand();
        }
        
        $products = filterByPrice($products, $min, $max);
        
        // Calculate scores and group by store
        foreach ($products as &$p) {
            $p['_value_score'] = calculateQualityScore($p);
        }
        
        // Group by store, take best value score from each
        $byStore = [];
        foreach ($products as $p) {
            $store = $p['source'] ?? 'Sconosciuto';
            if (!isset($byStore[$store]) || ($p['_value_score'] ?? 0) > ($byStore[$store]['_value_score'] ?? 0)) {
                $byStore[$store] = $p;
            }
        }
        
        // Sort by value score
        $topStores = array_slice($byStore, 0, 5);
        usort($topStores, function($a, $b) {
            return ($b['_value_score'] ?? 0) <=> ($a['_value_score'] ?? 0);
        });
        
        $result['query'] = $query . ' (confronto)';
        $result['results'] = $topStores;
        
        $html = '⚔️ <b>Confronto Valore:</b> <code>' . htmlspecialchars(substr($query, 0, 40)) . '</code><br>';
        $html .= '<i>Miglior rapporto qualità/prezzo/recensioni per negozio</i><br><br>';
        $i = 1;
        foreach ($topStores as $item) {
            $store = htmlspecialchars($item['source'] ?? 'Sconosciuto');
            $price = $item['price'] ?? 'N/A';
            $old = $item['old_price'] ?? '';
            $link = $item['_clean_link'] ?? '#';
            $sconto = $old ? calculateDiscount($price, $old) : 0;
            $rating = floatval($item['rating'] ?? 0);
            $reviews = intval($item['reviews'] ?? 0);
            $score = $item['_value_score'] ?? 0;
            
            $emoji = getValoreEmoji($score);
            $borderColor = ($score >= 160) ? 'border-yellow-400 dark:border-yellow-600' : (($score >= 140) ? 'border-green-400 dark:border-green-600' : 'border-gray-200 dark:border-gray-700');
            
            $html .= '<div class="border ' . $borderColor . ' rounded-xl p-3 mb-2 bg-white dark:bg-slate-800">';
            $html .= '<div class="flex justify-between items-start">';
            $html .= '<div><span class="font-bold text-lg">' . $i . '.</span> ' . $emoji . ' <span class="font-semibold">' . $store . '</span></div>';
            if ($sconto > 0) {
                $html .= '<span class="text-xs bg-red-100 text-red-600 px-2 py-1 rounded">-' . $sconto . '%</span>';
            }
            $html .= '</div>';
            $html .= '<p class="font-bold text-green-600 mt-1">' . htmlspecialchars($price) . '</p>';
            if ($rating > 0) {
                $stars = str_repeat('⭐', (int)$rating);
                $html .= '<p class="text-xs text-gray-500">📊 ' . $stars . ' <b>' . $rating . '</b>';
                if ($reviews > 0) {
                    $html .= ' (' . $reviews . ' rec.)';
                }
                $html .= '</p>';
            }
            $html .= '<a href="' . htmlspecialchars($link) . '" target="_blank" class="mt-2 inline-block text-blue-500 text-xs hover:underline">🛒 Apri Negozio</a>';
            $html .= '</div>';
            $i++;
        }
        $result['html'] = $html;
        break;
        
    default:
        echo json_encode(['error' => 'Comando non riconosciuto']);
        exit;
}

echo json_encode($result);
