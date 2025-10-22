# homes_url_scraper.py
# Enhanced scraper for Homes.com with Proxy Rotation + Playwright + ScraperAPI fallback

import os
import re
import csv
import sys
import time
import json
import math
import random
import logging
import sqlite3
import asyncio
from typing import Dict, List, Optional, Tuple
from datetime import datetime
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from dotenv import load_dotenv

# ----------------------------
# Logging (Windows-safe ASCII)
# ----------------------------
logger = logging.getLogger("homes_scraper")
logger.setLevel(logging.INFO)
logger.handlers.clear()

log_formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")

# File handler (UTF-8)
file_handler = logging.FileHandler("scraper.log", encoding="utf-8")
file_handler.setFormatter(log_formatter)
logger.addHandler(file_handler)

# Console handler (avoid non-ASCII to prevent cp1252 errors)
console_handler = logging.StreamHandler(sys.stdout)
console_handler.setFormatter(log_formatter)
logger.addHandler(console_handler)

# ----------------------------
# Constants / Config
# ----------------------------
BASE_DOMAIN = "https://www.homes.com"
SCRAPERAPI_BASE = "https://api.scraperapi.com"
PROPERTY_URL_RE = re.compile(r"^https?://www\.homes\.com/property/.+/.+/?$", re.IGNORECASE)

# States and only condos
TARGET_STATES = ["california", "new-york-ny"]
PROPERTY_TYPES = ["condos-for-sale"]

# Year filtering
YEAR_MIN = 2000
YEAR_MAX = 2025

# Pagination
MAX_PAGES = 200

# Request pacing
REQUEST_DELAY_RANGE = (1.5, 4.0)
CONNECT_TIMEOUT = 12
READ_TIMEOUT = 60
TOTAL_RETRIES_PER_PHASE = 3

# Data paths
UA_FILE = os.path.join("data", "user_agents.txt")
PROXY_FILE = os.path.join("data", "proxies.txt")
FAILED_URLS_CSV = "failed_urls.csv"
DB_PATH = "homes_data.db"
CSV_EXPORT = "homes_data.csv"

# ----------------------------
# Utilities
# ----------------------------
def jitter_sleep(a: float, b: float):
    time.sleep(random.uniform(a, b))

def clean_text(s: Optional[str]) -> str:
    if not s:
        return ""
    return re.sub(r"\s+", " ", s).strip()

def to_int(text: str) -> Optional[int]:
    if not text:
        return None
    m = re.search(r"\d{1,4}", text.replace(",", ""))
    return int(m.group()) if m else None

def is_property_url(url: str) -> bool:
    return bool(PROPERTY_URL_RE.match(url))

def year_in_range(year_str: str) -> bool:
    try:
        y = int(year_str)
        return YEAR_MIN <= y <= YEAR_MAX
    except Exception:
        return False

def unique(seq):
    seen = set()
    for x in seq:
        if x not in seen:
            seen.add(x)
            yield x

# ----------------------------
# User Agent Rotation
# ----------------------------
class UserAgentRotator:
    def __init__(self, path: str = UA_FILE):
        self.user_agents: List[str] = []
        self.load(path)

    def load(self, path: str):
        try:
            with open(path, "r", encoding="utf-8") as f:
                self.user_agents = [ln.strip() for ln in f if ln.strip()]
            if not self.user_agents:
                raise FileNotFoundError("UA list empty")
            logger.info(f"Loaded {len(self.user_agents)} user agents")
        except Exception:
            logger.warning("User agents file missing or empty, using fallback UAs")
            self.user_agents = [
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:124.0) Gecko/20100101 Firefox/124.0",
            ]

    def get(self) -> str:
        return random.choice(self.user_agents)

# ----------------------------
# Proxy Rotation
# ----------------------------
class ProxyRotator:
    def __init__(self, path: str = PROXY_FILE):
        self.proxies: List[str] = []
        self.load(path)

    def load(self, path: str):
        try:
            with open(path, "r", encoding="utf-8") as f:
                self.proxies = [ln.strip() for ln in f if ln.strip()]
            if not self.proxies:
                raise FileNotFoundError("Proxy list empty")
            logger.info(f"Loaded {len(self.proxies)} proxies")
        except Exception:
            logger.warning("Proxy file missing or empty, using direct connection")
            self.proxies = [""]  # Empty string means no proxy

    def get(self) -> Optional[Dict]:
        proxy_str = random.choice(self.proxies)
        if not proxy_str:
            return None
        
        if "://" in proxy_str:
            return {"server": proxy_str}
        else:
            return {"server": f"http://{proxy_str}"}

# ----------------------------
# Database Manager
# ----------------------------
class DatabaseManager:
    def __init__(self, db_path: str = DB_PATH):
        self.conn = sqlite3.connect(db_path)
        self.cur = self.conn.cursor()
        self.init()

    def init(self):
        self.cur.execute(
            """
            CREATE TABLE IF NOT EXISTS properties (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                property_url TEXT UNIQUE NOT NULL,
                property_type TEXT,
                state TEXT,
                city TEXT,
                address TEXT,
                zip_code TEXT,
                price TEXT,
                rent_per_month TEXT,
                bedrooms TEXT,
                bathrooms TEXT,
                square_feet TEXT,
                lot_size TEXT,
                year_built TEXT,
                property_description TEXT,
                realtor_name TEXT,
                realtor_company TEXT,
                realtor_phone TEXT,
                listing_date TEXT,
                hoa_fees TEXT,
                parking TEXT,
                heating_cooling TEXT,
                nearby_schools TEXT,
                nearby_attractions TEXT,
                image_urls TEXT,
                scraped_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        self.conn.commit()
        logger.info(f"Database initialized: {DB_PATH}")

    def insert(self, d: Dict) -> bool:
        try:
            self.cur.execute(
                """
                INSERT OR IGNORE INTO properties (
                    property_url, property_type, state, city, address, zip_code,
                    price, rent_per_month, bedrooms, bathrooms, square_feet,
                    lot_size, year_built, property_description, realtor_name,
                    realtor_company, realtor_phone, listing_date, hoa_fees,
                    parking, heating_cooling, nearby_schools, nearby_attractions,
                    image_urls
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    d.get("property_url"),
                    d.get("property_type"),
                    d.get("state"),
                    d.get("city"),
                    d.get("address"),
                    d.get("zip_code"),
                    d.get("price"),
                    d.get("rent_per_month"),
                    d.get("bedrooms"),
                    d.get("bathrooms"),
                    d.get("square_feet"),
                    d.get("lot_size"),
                    d.get("year_built"),
                    d.get("property_description"),
                    d.get("realtor_name"),
                    d.get("realtor_company"),
                    d.get("realtor_phone"),
                    d.get("listing_date"),
                    d.get("hoa_fees"),
                    d.get("parking"),
                    d.get("heating_cooling"),
                    d.get("nearby_schools"),
                    d.get("nearby_attractions"),
                    d.get("image_urls"),
                ),
            )
            self.conn.commit()
            return self.cur.rowcount > 0
        except Exception as e:
            logger.error(f"DB insert error: {e}")
            return False

    def export_csv(self, path: str = CSV_EXPORT):
        try:
            cur = self.conn.cursor()
            cur.execute("SELECT * FROM properties")
            rows = cur.fetchall()
            if not rows:
                logger.warning("No data to export")
                return
            headers = [c[0] for c in cur.description]
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(headers)
                w.writerows(rows)
            logger.info(f"Exported {len(rows)} rows to {path}")
        except Exception as e:
            logger.error(f"CSV export error: {e}")

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass

# ----------------------------
# Enhanced Scraper with Multiple Backends
# ----------------------------
class HomesComScraper:
    def __init__(self):
        load_dotenv()
        self.api_key = os.getenv("SCRAPERAPI_KEY")
        self.use_scraperapi = bool(self.api_key)
        
        self.ua = UserAgentRotator()
        self.proxy_rotator = ProxyRotator()
        self.db = DatabaseManager()
        self.failed: List[Tuple[str, str]] = []

        # Initialize requests session for ScraperAPI
        self.session = requests.Session()
        retry = Retry(
            total=5,
            connect=5,
            read=5,
            backoff_factor=1.5,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET"],
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=50, pool_maxsize=50)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

        # Playwright components
        self.playwright = None
        self.browser = None
        self.context = None

    async def init_playwright(self):
        """Initialize Playwright for proxy-based scraping"""
        try:
            from playwright.async_api import async_playwright
            self.playwright = await async_playwright().start()
            
            proxy_config = self.proxy_rotator.get()
            launch_args = {
                "headless": True,
                "user_agent": self.ua.get(),
            }
            
            if proxy_config:
                launch_args["proxy"] = proxy_config
                logger.info(f"Playwright using proxy: {proxy_config['server']}")
            
            self.browser = await self.playwright.chromium.launch(**launch_args)
            self.context = await self.browser.new_context(
                viewport={"width": 1920, "height": 1080},
                user_agent=self.ua.get()
            )
            return True
        except Exception as e:
            logger.error(f"Failed to initialize Playwright: {e}")
            return False

    async def close_playwright(self):
        """Close Playwright resources"""
        try:
            if self.context:
                await self.context.close()
            if self.browser:
                await self.browser.close()
            if self.playwright:
                await self.playwright.stop()
        except Exception as e:
            logger.error(f"Error closing Playwright: {e}")

    async def rotate_playwright_context(self):
        """Rotate proxy and user agent in Playwright"""
        try:
            if self.context:
                await self.context.close()
        except:
            pass
        
        proxy_config = self.proxy_rotator.get()
        context_args = {
            "viewport": {"width": 1920, "height": 1080},
            "user_agent": self.ua.get(),
        }
        
        if proxy_config:
            context_args["proxy"] = proxy_config
        
        self.context = await self.browser.new_context(**context_args)

    # -------- Request helpers with multiple backends --------
    def _scraperapi_get(self, target_url: str, render: bool = False) -> Optional[str]:
        """Fetch via ScraperAPI"""
        if not self.use_scraperapi:
            return None

        params = {
            "api_key": self.api_key,
            "url": target_url,
            "country_code": "us",
            "keep_headers": "true",
            "device_type": "desktop",
        }
        if render:
            params["render"] = "true"

        headers = {
            "User-Agent": self.ua.get(),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
        }

        try:
            resp = self.session.get(
                SCRAPERAPI_BASE,
                params=params,
                headers=headers,
                timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
            )
            if resp.status_code == 200 and resp.text and len(resp.text) > 200:
                return resp.text
            else:
                logger.warning(f"ScraperAPI bad status/content for {target_url}")
                return None
        except requests.RequestException as e:
            logger.error(f"ScraperAPI request error for {target_url}: {e}")
            return None

    async def _playwright_get(self, url: str) -> Optional[str]:
        """Fetch using Playwright with proxies"""
        if not self.context:
            return None

        try:
            page = await self.context.new_page()
            await page.set_extra_http_headers({
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            })
            
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(2000)  # Wait for content
            
            html = await page.content()
            await page.close()
            
            if html and len(html) > 1000:
                return html
            return None
        except Exception as e:
            logger.warning(f"Playwright error for {url}: {e}")
            try:
                await page.close()
            except:
                pass
            return None

    def fetch_html(self, url: str) -> Optional[str]:
        """Try ScraperAPI first, then fallback to sync Playwright"""
        # Try ScraperAPI first if available
        if self.use_scraperapi:
            for attempt in range(1, TOTAL_RETRIES_PER_PHASE + 1):
                html = self._scraperapi_get(url, render=False)
                if html:
                    return html
                wait = 6 * (2 ** (attempt - 1))
                logger.info(f"ScraperAPI retrying in {wait}s... (attempt {attempt})")
                time.sleep(wait)

            # JS-render phase
            for attempt in range(1, TOTAL_RETRIES_PER_PHASE + 1):
                html = self._scraperapi_get(url, render=True)
                if html:
                    return html
                wait = 6 * (2 ** (attempt - 1))
                logger.info(f"ScraperAPI JS retrying in {wait}s... (attempt {attempt})")
                time.sleep(wait)

        # Fallback to sync Playwright (run in new event loop)
        try:
            import asyncio
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            html = loop.run_until_complete(self._playwright_get(url))
            loop.close()
            return html
        except Exception as e:
            logger.error(f"Playwright fallback failed: {e}")
            return None

    async def fetch_html_async(self, url: str) -> Optional[str]:
        """Async version for use in async contexts"""
        return await self._playwright_get(url)

    # -------- URL collection --------
    def collect_property_urls(self, state: str, property_type: str, max_pages: int = MAX_PAGES) -> List[str]:
        """Collect property detail URLs from list pages."""
        logger.info(f"Collecting URLs for {state} / {property_type}")
        urls: List[str] = []
        page = 1
        consecutive_zero = 0

        while page <= max_pages:
            if page == 1:
                list_url = f"{BASE_DOMAIN}/{state}/{property_type}/"
            else:
                list_url = f"{BASE_DOMAIN}/{state}/{property_type}/p{page}/"

            logger.info(f"List page {page}: {list_url}")
            html = self.fetch_html(list_url)
            if not html:
                logger.warning(f"No HTML for {list_url} - stop pagination")
                break

            soup = BeautifulSoup(html, "html.parser")
            found_this_page = 0
            
            # Enhanced link finding
            for a in soup.find_all("a", href=True):
                href = a.get("href", "")
                if not href:
                    continue
                abs_url = urljoin(BASE_DOMAIN, href)
                if is_property_url(abs_url) and abs_url not in urls:
                    urls.append(abs_url)
                    found_this_page += 1

            # Also check for property cards
            for card in soup.find_all(attrs={"data-address": True}):
                link = card.find("a", href=True)
                if link:
                    href = link.get("href", "")
                    abs_url = urljoin(BASE_DOMAIN, href)
                    if is_property_url(abs_url) and abs_url not in urls:
                        urls.append(abs_url)
                        found_this_page += 1

            logger.info(f"Found {found_this_page} property URLs on page {page}")

            if found_this_page == 0:
                consecutive_zero += 1
            else:
                consecutive_zero = 0

            if consecutive_zero >= 2:
                logger.info("No more results; stopping pagination")
                break

            page += 1
            jitter_sleep(*REQUEST_DELAY_RANGE)

        urls = list(unique(urls))
        logger.info(f"Total collected URLs for {state}/{property_type}: {len(urls)}")
        return urls

    # -------- Detail extraction (keep your existing method) --------
    def parse_json_ld(self, soup: BeautifulSoup) -> Dict:
        """Extract as much as possible from JSON-LD blocks."""
        data = {}
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                payload = json.loads(script.string or "")
            except Exception:
                continue

            nodes = payload if isinstance(payload, list) else [payload]
            for node in nodes:
                if not isinstance(node, dict):
                    continue

                # Address
                addr = node.get("address") or {}
                if isinstance(addr, dict):
                    data.setdefault("address", clean_text(
                        " ".join(
                            filter(
                                None,
                                [
                                    addr.get("streetAddress"),
                                    addr.get("addressLocality"),
                                    addr.get("addressRegion"),
                                    addr.get("postalCode"),
                                ],
                            )
                        )
                    ))
                    data.setdefault("city", clean_text(addr.get("addressLocality", "")))
                    data.setdefault("zip_code", clean_text(addr.get("postalCode", "")))

                # Price (offers)
                offers = node.get("offers") or {}
                if isinstance(offers, dict):
                    price = offers.get("price") or offers.get("highPrice") or offers.get("lowPrice")
                    if price:
                        data.setdefault("price", clean_text(str(price)))

                # Beds/baths/sqft
                for key, dst in [
                    ("numberOfBedrooms", "bedrooms"),
                    ("numberOfBathroomsTotal", "bathrooms"),
                    ("floorSize", "square_feet"),
                ]:
                    val = node.get(key)
                    if isinstance(val, dict) and "value" in val:
                        data.setdefault(dst, clean_text(str(val.get("value"))))
                    elif val:
                        data.setdefault(dst, clean_text(str(val)))

                # Year built
                yb = node.get("yearBuilt")
                if yb and isinstance(yb, (int, str)):
                    y = to_int(str(yb))
                    if y:
                        data.setdefault("year_built", str(y))
        return data

    def extract_details(self, url: str, property_type: str, state: str) -> Optional[Dict]:
        """Extract property details - your existing method"""
        html = self.fetch_html(url)
        if not html:
            self.failed.append((url, "fetch_failed"))
            return None

        soup = BeautifulSoup(html, "html.parser")
        data: Dict[str, str] = {
            "property_url": url,
            "property_type": property_type,
            "state": state,
            "city": "",
            "address": "",
            "zip_code": "",
            "price": "",
            "rent_per_month": "",
            "bedrooms": "",
            "bathrooms": "",
            "square_feet": "",
            "lot_size": "",
            "year_built": "",
            "property_description": "",
            "realtor_name": "",
            "realtor_company": "",
            "realtor_phone": "",
            "listing_date": "",
            "hoa_fees": "",
            "parking": "",
            "heating_cooling": "",
            "nearby_schools": "",
            "nearby_attractions": "",
            "image_urls": "",
        }

        # Prefer JSON-LD
        data.update({k: v for k, v in self.parse_json_ld(soup).items() if v})

        # Fallback selectors
        def first_text(selectors: List[Tuple[str, Dict]]) -> str:
            for tag, attrs in selectors:
                el = soup.find(tag, attrs)
                if el and el.get_text(strip=True):
                    return clean_text(el.get_text(" ", strip=True))
            return ""

        # Address
        if not data["address"]:
            data["address"] = first_text(
                [
                    ("h1", {"data-testid": "address"}),
                    ("h1", {"class": re.compile("address", re.I)}),
                    ("div", {"class": re.compile("address", re.I)}),
                    ("span", {"itemprop": "streetAddress"}),
                ]
            )

        # City
        if not data["city"]:
            data["city"] = first_text(
                [
                    ("span", {"itemprop": "addressLocality"}),
                    ("div", {"class": re.compile("city", re.I)}),
                ]
            )

        # ZIP
        if not data["zip_code"]:
            data["zip_code"] = first_text(
                [
                    ("span", {"itemprop": "postalCode"}),
                    ("div", {"class": re.compile("zip", re.I)}),
                ]
            )

        # Price
        if not data["price"]:
            data["price"] = first_text(
                [
                    ("span", {"data-testid": "price"}),
                    ("div", {"class": re.compile("price", re.I)}),
                    ("span", {"class": re.compile("price", re.I)}),
                ]
            )

        # Beds
        if not data["bedrooms"]:
            data["bedrooms"] = first_text(
                [
                    ("span", {"data-testid": "beds"}),
                    ("div", {"class": re.compile("beds|bedrooms", re.I)}),
                ]
            )

        # Baths
        if not data["bathrooms"]:
            data["bathrooms"] = first_text(
                [
                    ("span", {"data-testid": "baths"}),
                    ("div", {"class": re.compile("baths|bathrooms", re.I)}),
                ]
            )

        # Sqft
        if not data["square_feet"]:
            data["square_feet"] = first_text(
                [
                    ("span", {"data-testid": "sqft"}),
                    ("div", {"class": re.compile("sqft|square", re.I)}),
                ]
            )

        # Year built
        if not data["year_built"]:
            y_text = first_text(
                [
                    ("div", {"class": re.compile("year[- ]?built", re.I)}),
                    ("li", {"class": re.compile("year[- ]?built", re.I)}),
                    ("span", {"data-testid": re.compile("year", re.I)}),
                ]
            )
            if y_text:
                y = to_int(y_text)
                if y:
                    data["year_built"] = str(y)

        # Description
        if not data["property_description"]:
            data["property_description"] = first_text(
                [
                    ("div", {"class": re.compile("description", re.I)}),
                    ("p", {"class": re.compile("description", re.I)}),
                ]
            )[:1000]

        # Realtor info
        if not data["realtor_name"]:
            data["realtor_name"] = first_text(
                [
                    ("div", {"class": re.compile("agent|realtor", re.I)}),
                    ("span", {"class": re.compile("agent|realtor", re.I)}),
                ]
            )
        if not data["realtor_company"]:
            data["realtor_company"] = first_text(
                [
                    ("div", {"class": re.compile("broker|company", re.I)}),
                    ("span", {"class": re.compile("broker|company", re.I)}),
                ]
            )
        if not data["realtor_phone"]:
            data["realtor_phone"] = first_text(
                [
                    ("a", {"class": re.compile("phone|tel", re.I)}),
                    ("span", {"class": re.compile("phone|tel", re.I)}),
                ]
            )

        # Lot size / HOA / Parking / HVAC
        if not data["lot_size"]:
            data["lot_size"] = first_text(
                [
                    ("div", {"class": re.compile("lot[- ]?size", re.I)}),
                    ("li", {"class": re.compile("lot[- ]?size", re.I)}),
                ]
            )
        if not data["hoa_fees"]:
            data["hoa_fees"] = first_text(
                [
                    ("div", {"class": re.compile("hoa", re.I)}),
                    ("li", {"class": re.compile("hoa", re.I)}),
                ]
            )
        if not data["parking"]:
            data["parking"] = first_text(
                [
                    ("div", {"class": re.compile("parking", re.I)}),
                    ("li", {"class": re.compile("parking", re.I)}),
                ]
            )
        if not data["heating_cooling"]:
            data["heating_cooling"] = first_text(
                [
                    ("div", {"class": re.compile("heating|cooling|hvac", re.I)}),
                    ("li", {"class": re.compile("heating|cooling|hvac", re.I)}),
                ]
            )

        # Listing date
        if not data["listing_date"]:
            data["listing_date"] = first_text(
                [
                    ("div", {"class": re.compile("listed|listing", re.I)}),
                    ("span", {"class": re.compile("listed|listing", re.I)}),
                ]
            )

        # Nearby
        if not data["nearby_schools"]:
            data["nearby_schools"] = first_text(
                [
                    ("section", {"id": re.compile("schools", re.I)}),
                    ("div", {"class": re.compile("school", re.I)}),
                ]
            )[:300]
        if not data["nearby_attractions"]:
            data["nearby_attractions"] = first_text(
                [
                    ("section", {"id": re.compile("nearby|attractions|neighborhood", re.I)}),
                    ("div", {"class": re.compile("nearby|attractions|neighborhood", re.I)}),
                ]
            )[:300]

        # Images (up to 5)
        imgs = []
        for img in soup.find_all("img"):
            src = img.get("src") or img.get("data-src")
            if src and src.startswith("http"):
                imgs.append(src)
            if len(imgs) >= 5:
                break
        data["image_urls"] = "|".join(imgs)

        # Year filter
        if data["year_built"] and not year_in_range(data["year_built"]):
            return None

        # Sanity check
        if not data["address"] and not data["price"]:
            self.failed.append((url, "no_core_fields"))
            return None

        # Final cleanup
        for k, v in list(data.items()):
            data[k] = clean_text(v)

        non_empty = sum(1 for v in data.values() if v)
        logger.info(f"Extracted {non_empty}/24 fields for {url}")

        return data

    # -------- Year windows --------
    def year_windows(self, start=YEAR_MIN, end=YEAR_MAX, window=5, step=3) -> List[Tuple[int, int]]:
        wins = []
        s = start
        while s <= end:
            e = min(end, s + window - 1)
            wins.append((s, e))
            s += step
            if e == end:
                break
        return wins

    # -------- Main workflow --------
    async def scrape_all_async(self):
        """Async version of main workflow"""
        logger.info("Starting Homes.com Property Scraper (Enhanced)")
        logger.info(f"ScraperAPI: {self.use_scraperapi}, Proxies: {len(self.proxy_rotator.proxies)}")

        # Initialize Playwright for proxy scraping
        playwright_ready = await self.init_playwright()
        if not playwright_ready and not self.use_scraperapi:
            logger.error("No scraping method available! Check proxies and ScraperAPI key.")
            return

        try:
            seen_urls = set()
            total_urls: List[Tuple[str, str, str]] = []

            # Phase 1: URL collection
            logger.info("=" * 60)
            logger.info("PHASE 1: URL COLLECTION")
            logger.info("=" * 60)

            windows = self.year_windows()
            logger.info(f"Year windows (logical passes): {windows}")

            for state in TARGET_STATES:
                for prop_type in PROPERTY_TYPES:
                    urls = self.collect_property_urls(state, prop_type, max_pages=MAX_PAGES)
                    for u in urls:
                        if u not in seen_urls:
                            seen_urls.add(u)
                            total_urls.append((u, prop_type, state))
                    jitter_sleep(5, 10)

            logger.info(f"Total unique URLs collected: {len(total_urls)}")

            # Phase 2: Detail extraction
            logger.info("=" * 60)
            logger.info("PHASE 2: DATA EXTRACTION")
            logger.info("=" * 60)

            ok, fail = 0, 0
            for idx, (url, prop_type, state) in enumerate(total_urls, 1):
                logger.info(f"\nProcessing {idx}/{len(total_urls)}")
                logger.info(f"Extracting details: {url}")

                if not is_property_url(url):
                    self.failed.append((url, "not_property_url"))
                    logger.warning(f"Skipped non-property URL: {url}")
                    continue

                data = self.extract_details(url, prop_type, state)
                if data:
                    if self.db.insert(data):
                        ok += 1
                        logger.info(f"Saved: {data.get('address', 'N/A')}")
                    else:
                        logger.info("Duplicate or insert ignored")
                else:
                    fail += 1
                    logger.warning(f"Failed: {url}")

                # Rotate Playwright context every 5 requests
                if idx % 5 == 0 and playwright_ready:
                    await self.rotate_playwright_context()

                jitter_sleep(*REQUEST_DELAY_RANGE)

            logger.info("=" * 60)
            logger.info("SCRAPING COMPLETED")
            logger.info("=" * 60)
            logger.info(f"Total processed: {len(total_urls)}")
            logger.info(f"Successfully saved: {ok}")
            logger.info(f"Failed: {fail}")

            # Export to CSV
            self.db.export_csv(CSV_EXPORT)

            # Save failed URLs
            if self.failed:
                try:
                    with open(FAILED_URLS_CSV, "w", newline="", encoding="utf-8") as f:
                        w = csv.writer(f)
                        w.writerow(["url", "reason"])
                        w.writerows(self.failed)
                    logger.info(f"Wrote {len(self.failed)} failed URLs to {FAILED_URLS_CSV}")
                except Exception as e:
                    logger.error(f"Failed to write {FAILED_URLS_CSV}: {e}")

        finally:
            await self.close_playwright()

    def scrape_all(self):
        """Sync wrapper for async method"""
        import asyncio
        asyncio.run(self.scrape_all_async())

    def cleanup(self):
        self.db.close()
        try:
            self.session.close()
        except Exception:
            pass

def main():
    scraper = None
    try:
        scraper = HomesComScraper()
        scraper.scrape_all()
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
    except Exception as e:
        logger.error(f"Unexpected error: {e}", exc_info=True)
    finally:
        if scraper:
            scraper.cleanup()
        logger.info("Scraper shutdown complete")

if __name__ == "__main__":
    main()