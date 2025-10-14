#!/usr/bin/env python3
"""
Optimized Real Estate Web Scraper for Homes.com
- Uses Selenium with anti-detection measures
- 10-15 second delays between requests
- User-Agent rotation
- Optimized browser settings
- Targets: California & New York, Condos & Homes
- Expected runtime: 8-12 hours
"""

import sqlite3
import csv
import time
import random
import logging
import traceback
import sys
from datetime import datetime
from typing import List, Dict, Optional, Set
from urllib.parse import urlparse, urljoin
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.options import Options
from selenium.common.exceptions import (
    TimeoutException,
    NoSuchElementException,
    WebDriverException
)

import pandas as pd

# Configuration - OPTIMIZED SCOPE
STATES = [
    "california",
    "new-york-ny"
]

PROPERTY_TYPES = [
    "condos-for-sale",
    "homes-for-sale"
]

# User-Agent Pool
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.1 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36 Edg/119.0.0.0"
]

OUTPUT_CSV = "homes_property_data.csv"
OUTPUT_DB = "homes_property_data.db"

MAX_PAGES_PER_CATEGORY = None  # None = scrape all pages
PAGE_LOAD_TIMEOUT = 45
DELAY_MIN = 10  # 10-15 second delays
DELAY_MAX = 15
USE_HEADLESS = True
SAVE_INTERVAL = 20
MAX_CONCURRENT_REQUESTS = 3  # Limit concurrency to avoid bans

def setup_logging():
    """Configure logging"""
    if sys.platform == 'win32':
        try:
            sys.stdout.reconfigure(encoding='utf-8')
            sys.stderr.reconfigure(encoding='utf-8')
        except:
            pass

    log_format = '%(asctime)s - %(levelname)s - %(message)s'

    file_handler = logging.FileHandler('scraper.log', encoding='utf-8')
    file_handler.setFormatter(logging.Formatter(log_format))

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(logging.Formatter(log_format))

    logging.basicConfig(
        level=logging.INFO,
        format=log_format,
        handlers=[file_handler, console_handler]
    )
    return logging.getLogger(__name__)

logger = setup_logging()


class PropertyDatabase:
    """SQLite database manager"""

    def __init__(self, db_path: str):
        self.db_path = db_path
        self.conn = None
        self.cursor = None
        self._connect()
        self._create_schema()

    def _connect(self):
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.cursor = self.conn.cursor()
        logger.info(f"Connected to database: {self.db_path}")

    def _create_schema(self):
        self.cursor.execute('''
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
                scraped_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(property_url)
            )
        ''')

        self.cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_state ON properties(state)
        ''')

        self.cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_property_type ON properties(property_type)
        ''')

        self.conn.commit()
        logger.info("Database schema created/verified")

    def insert_property(self, property_data: Dict) -> bool:
        try:
            columns = ', '.join(property_data.keys())
            placeholders = ', '.join(['?' for _ in property_data])
            values = tuple(property_data.values())

            query = f'INSERT OR IGNORE INTO properties ({columns}) VALUES ({placeholders})'
            self.cursor.execute(query, values)
            self.conn.commit()

            return self.cursor.rowcount > 0
        except Exception as e:
            logger.error(f"Database insert error: {e}")
            return False

    def get_property_count(self) -> int:
        self.cursor.execute('SELECT COUNT(*) FROM properties')
        return self.cursor.fetchone()[0]

    def get_stats(self) -> Dict:
        stats = {}

        self.cursor.execute('SELECT state, COUNT(*) FROM properties GROUP BY state')
        stats['by_state'] = dict(self.cursor.fetchall())

        self.cursor.execute('SELECT property_type, COUNT(*) FROM properties GROUP BY property_type')
        stats['by_type'] = dict(self.cursor.fetchall())

        stats['total'] = self.get_property_count()

        return stats

    def close(self):
        if self.conn:
            self.conn.close()
            logger.info("Database connection closed")


class PropertyParser:
    """HTML parser for property details"""

    @staticmethod
    def extract_property_urls(driver) -> List[str]:
        """Extract property URLs with multiple fallback strategies"""
        urls = []
        try:
            time.sleep(random.uniform(2, 4))

            # Scroll to load dynamic content
            try:
                driver.execute_script("window.scrollTo(0, document.body.scrollHeight/3);")
                time.sleep(1)
                driver.execute_script("window.scrollTo(0, document.body.scrollHeight/2);")
                time.sleep(1)
                driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
                time.sleep(2)
            except:
                pass

            selectors = [
                'a[href*="/property/"]',
                'a[href*="/listing/"]',
                'a[data-testid*="property"]',
                'a.property-card-link',
                '.property-list a',
                '.listing-card a',
                'article a',
                '.search-results a[href*="/"]',
                '[data-testid="property-card"] a',
                '.property-info a',
                '.listing-item a'
            ]

            all_links = set()

            for selector in selectors:
                try:
                    elements = driver.find_elements(By.CSS_SELECTOR, selector)
                    for element in elements:
                        try:
                            href = element.get_attribute('href')
                            if href and 'homes.com' in href:
                                if any(pattern in href for pattern in ['/property/', '/listing/', '/home-details/']):
                                    all_links.add(href)
                        except:
                            continue
                except:
                    continue

            urls = list(all_links)

            if not urls:
                all_a_tags = driver.find_elements(By.TAG_NAME, "a")

                for link in all_a_tags:
                    try:
                        href = link.get_attribute('href')
                        if href and 'homes.com' in href:
                            if any(pattern in href for pattern in [
                                '/property/', '/listing/', '/home-details/',
                                '/for-sale/', '/condo/', '-for-sale-'
                            ]):
                                urls.append(href)
                    except:
                        continue

            urls = list(dict.fromkeys(urls))
            logger.info(f"Extracted {len(urls)} unique property URLs")

            return urls

        except Exception as e:
            logger.error(f"Error extracting URLs: {e}")
            return []

    @staticmethod
    def extract_property_details(driver, url: str, state: str, prop_type: str) -> Optional[Dict]:
        """Extract all property details from listing page using Selenium"""
        try:
            driver.get(url)
            time.sleep(random.uniform(2, 4))

            try:
                WebDriverWait(driver, 8).until(
                    EC.presence_of_element_located((By.TAG_NAME, "body"))
                )
            except:
                pass

            property_data = {
                'property_url': url,
                'property_type': prop_type,
                'state': state,
                'city': PropertyParser._safe_extract(driver, [
                    '[data-testid="city"]', '.city', '[itemprop="addressLocality"]',
                    '.address-city', 'span.city', '.property-city'
                ]),
                'address': PropertyParser._safe_extract(driver, [
                    '[data-testid="address"]', '.address', 'h1.address',
                    '[itemprop="streetAddress"]', '.property-address', 'h1',
                    '.listing-address', '[data-testid="property-address"]'
                ]),
                'zip_code': PropertyParser._safe_extract(driver, [
                    '[data-testid="zip"]', '.zip', '[itemprop="postalCode"]',
                    '.postal-code', 'span.zip', '.zip-code'
                ]),
                'price': PropertyParser._safe_extract(driver, [
                    '[data-testid="price"]', '.price', '[itemprop="price"]',
                    'span.price', '.listing-price', '[data-label="Price"]',
                    '.property-price', '[data-testid="listing-price"]'
                ]),
                'bedrooms': PropertyParser._safe_extract(driver, [
                    '[data-testid="beds"]', '.beds', '[data-label="Beds"]',
                    'span.beds', '.bed-count', '[aria-label*="bed"]',
                    '[data-testid="bed-count"]'
                ]),
                'bathrooms': PropertyParser._safe_extract(driver, [
                    '[data-testid="baths"]', '.baths', '[data-label="Baths"]',
                    'span.baths', '.bath-count', '[aria-label*="bath"]',
                    '[data-testid="bath-count"]'
                ]),
                'square_feet': PropertyParser._safe_extract(driver, [
                    '[data-testid="sqft"]', '.sqft', '[data-label="Sq Ft"]',
                    'span.square-feet', '.sqft-value', '[aria-label*="square"]',
                    '[data-testid="square-feet"]', '.property-sqft'
                ]),
                'property_description': PropertyParser._safe_extract(driver, [
                    '[data-testid="description"]', '.description',
                    '[itemprop="description"]', 'div.description',
                    '.property-description', '[data-testid="property-description"]'
                ]),
                'lot_size': PropertyParser._safe_extract(driver, [
                    '[data-testid="lot-size"]', '.lot-size', '[data-label="Lot Size"]',
                    '.lot-sqft', '[data-testid="lot-sqft"]'
                ]),
                'year_built': PropertyParser._safe_extract(driver, [
                    '[data-testid="year-built"]', '.year-built', '[data-label="Year Built"]',
                    '.built-year', '[data-testid="built-year"]'
                ]),
                'realtor_name': PropertyParser._safe_extract(driver, [
                    '[data-testid="agent-name"]', '.agent-name', '[itemprop="name"]',
                    '.realtor-name', '.agent-info', '[data-testid="listing-agent"]'
                ]),
                'realtor_company': PropertyParser._safe_extract(driver, [
                    '[data-testid="brokerage"]', '.brokerage-name', '.company-name',
                    '[data-testid="brokerage-name"]'
                ]),
                'realtor_phone': PropertyParser._safe_extract(driver, [
                    '[data-testid="phone"]', '.agent-phone', '[itemprop="telephone"]',
                    'a[href^="tel:"]', '[data-testid="agent-phone"]'
                ]),
                'image_urls': PropertyParser._extract_images(driver),
                'rent_per_month': '',
                'listing_date': '',
                'hoa_fees': '',
                'parking': '',
                'heating_cooling': '',
                'nearby_schools': '',
                'nearby_attractions': ''
            }

            property_data = {k: (v if v else '') for k, v in property_data.items()}

            return property_data

        except Exception as e:
            logger.error(f"Error extracting details from {url}: {e}")
            return None

    @staticmethod
    def _safe_extract(driver, selectors: List[str]) -> str:
        for selector in selectors:
            try:
                element = driver.find_element(By.CSS_SELECTOR, selector)
                text = element.text.strip()
                if text:
                    return text
            except:
                continue
        return ""

    @staticmethod
    def _extract_images(driver) -> str:
        try:
            images = driver.find_elements(By.CSS_SELECTOR,
                'img[src*="property"], img[data-testid*="photo"], .property-image img, img')
            urls = []
            for img in images[:10]:
                src = img.get_attribute('src')
                if src and 'http' in src and 'logo' not in src.lower():
                    urls.append(src)
            return ', '.join(urls[:5]) if urls else ''
        except:
            return ''


class DriverFactory:
    """WebDriver factory with optimized settings"""

    @staticmethod
    def create_driver(headless: bool = True) -> webdriver.Chrome:
        options = Options()

        if headless:
            options.add_argument('--headless=new')

        # Anti-detection and optimization flags
        options.add_argument('--disable-blink-features=AutomationControlled')
        options.add_argument('--disable-dev-shm-usage')
        options.add_argument('--no-sandbox')
        options.add_argument('--disable-gpu')
        options.add_argument('--disable-extensions')
        options.add_argument('--window-size=1920,1080')
        options.add_argument('--start-maximized')
        options.add_argument(f'--user-agent={random.choice(USER_AGENTS)}')
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option('useAutomationExtension', False)

        # Performance preferences
        prefs = {
            "profile.default_content_setting_values.notifications": 2,
            "credentials_enable_service": False,
            "profile.password_manager_enabled": False
        }
        options.add_experimental_option("prefs", prefs)

        try:
            driver = webdriver.Chrome(options=options)
            driver.execute_cdp_cmd('Network.setUserAgentOverride', {
                "userAgent": random.choice(USER_AGENTS)
            })
            driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            driver.set_page_load_timeout(PAGE_LOAD_TIMEOUT)
            return driver

        except Exception as e:
            logger.error(f"Failed to create driver: {e}")
            raise


class OptimizedHomesScraper:
    """Optimized scraper using Selenium with anti-detection"""

    def __init__(self):
        self.db = PropertyDatabase(OUTPUT_DB)
        self.parser = PropertyParser()
        self.driver = None
        self.total_scraped = 0
        self.total_inserted = 0
        self.properties_since_save = 0

    def initialize_driver(self):
        """Initialize driver only when needed"""
        if not self.driver:
            self.driver = DriverFactory.create_driver(headless=USE_HEADLESS)
            logger.info("Selenium driver initialized")

    def scrape_category_selenium(self, category_url: str, state: str, prop_type: str) -> List[str]:
        """Scrape ALL pages using Selenium"""
        all_urls = set()

        logger.info("="*80)
        logger.info(f"CATEGORY: {state} - {prop_type}")
        logger.info("="*80)

        page_number = 1
        consecutive_empty = 0

        # Initialize driver for this category
        self.initialize_driver()

        while True:
            if page_number == 1:
                paged_url = category_url
            else:
                paged_url = f"{category_url}?page={page_number}"

            logger.info(f"\nPage {page_number}: {paged_url}")

            try:
                self.driver.get(paged_url)
                time.sleep(random.uniform(3, 5))

                page_urls = self.parser.extract_property_urls(self.driver)

                if page_urls:
                    all_urls.update(page_urls)
                    logger.info(f"Found {len(page_urls)} URLs on page {page_number}")
                    consecutive_empty = 0
                else:
                    consecutive_empty += 1
                    logger.warning(f"No URLs found on page {page_number}")

                    if consecutive_empty >= 2:
                        logger.info("No results for 2 consecutive pages. Ending category.")
                        break

                if MAX_PAGES_PER_CATEGORY and page_number >= MAX_PAGES_PER_CATEGORY:
                    logger.info(f"Reached max pages limit: {MAX_PAGES_PER_CATEGORY}")
                    break

                page_number += 1

                # Randomized delay between requests (10-15 seconds)
                delay = random.uniform(DELAY_MIN, DELAY_MAX)
                logger.info(f"Waiting {delay:.1f}s before next page...")
                time.sleep(delay)

            except Exception as e:
                logger.error(f"Error on page {page_number}: {e}")
                consecutive_empty += 1

                if consecutive_empty >= 3:
                    logger.info("Too many errors. Ending category.")
                    break

                page_number += 1
                time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))

        unique_urls = list(all_urls)
        logger.info(f"\nCategory complete: {len(unique_urls)} unique URLs found")
        return unique_urls

    def scrape_property_details_batch(self, urls: List[str], state: str, prop_type: str):
        """Extract details from each property URL with single driver reuse"""
        logger.info(f"\nEXTRACTING DETAILS: {len(urls)} properties")

        # Initialize driver once for all properties in this category
        self.initialize_driver()

        for idx, url in enumerate(urls, 1):
            logger.info(f"\n[{idx}/{len(urls)}] {url}")

            try:
                property_data = self.parser.extract_property_details(
                    self.driver, url, state, prop_type
                )

                if property_data:
                    inserted = self.db.insert_property(property_data)
                    if inserted:
                        self.total_inserted += 1
                        self.properties_since_save += 1
                        logger.info("✓ Saved to database")
                    else:
                        logger.info("- Skipped duplicate")

                    self.total_scraped += 1

                    if self.properties_since_save >= SAVE_INTERVAL:
                        self.export_to_csv()
                        self.properties_since_save = 0
                else:
                    logger.error("✗ Failed to extract property details")

            except Exception as e:
                logger.error(f"Error processing property: {e}")

            if idx % 10 == 0:
                logger.info(f"Progress: {idx}/{len(urls)} processed, {self.total_inserted} saved")

            # Randomized delay between property requests (10-15 seconds)
            if idx < len(urls):
                delay = random.uniform(DELAY_MIN, DELAY_MAX)
                logger.info(f"Waiting {delay:.1f}s before next property...")
                time.sleep(delay)

    def export_to_csv(self):
        """Export database to CSV"""
        try:
            query = "SELECT * FROM properties"
            df = pd.read_sql_query(query, self.db.conn)
            df.to_csv(OUTPUT_CSV, index=False, encoding='utf-8-sig')
            logger.info(f"✓ Exported {len(df)} properties to {OUTPUT_CSV}")
        except Exception as e:
            logger.error(f"Error exporting to CSV: {e}")

    def run(self):
        """Main execution with optimized flow"""
        logger.info("="*80)
        logger.info("OPTIMIZED HOMES.COM SCRAPER")
        logger.info("="*80)
        logger.info(f"States: {len(STATES)} ({', '.join(STATES)})")
        logger.info(f"Property Types: {len(PROPERTY_TYPES)} ({', '.join(PROPERTY_TYPES)})")
        logger.info(f"Target Runtime: 8-12 hours")
        logger.info(f"Request Delays: {DELAY_MIN}-{DELAY_MAX} seconds")
        logger.info(f"User-Agent Pool: {len(USER_AGENTS)} agents")
        logger.info("="*80)

        start_time = time.time()

        try:
            categories = []
            for state in STATES:
                for prop_type in PROPERTY_TYPES:
                    category_url = f"https://www.homes.com/{state}/{prop_type}/"
                    categories.append((category_url, state, prop_type))

            logger.info(f"\nTotal categories: {len(categories)}\n")

            for idx, (category_url, state, prop_type) in enumerate(categories, 1):
                logger.info(f"\n{'#'*80}")
                logger.info(f"CATEGORY {idx}/{len(categories)}")
                logger.info(f"{'#'*80}")

                # Selenium scraping for category pages
                property_urls = self.scrape_category_selenium(category_url, state, prop_type)

                if property_urls:
                    # Selenium for property detail pages (driver reused)
                    self.scrape_property_details_batch(property_urls, state, prop_type)

                logger.info(f"\nCategory {idx}/{len(categories)} complete")
                logger.info(f"Running total: {self.total_inserted} properties saved")

                self.export_to_csv()

                # Close driver between categories to free memory
                if self.driver:
                    self.driver.quit()
                    self.driver = None
                    logger.info("Driver closed for next category")

                # Delay between categories
                if idx < len(categories):
                    delay = random.uniform(DELAY_MIN, DELAY_MAX)
                    logger.info(f"Waiting {delay:.1f}s before next category...")
                    time.sleep(delay)

            self.export_to_csv()

            elapsed_time = time.time() - start_time
            stats = self.db.get_stats()

            logger.info("\n" + "="*80)
            logger.info("SCRAPING COMPLETE")
            logger.info("="*80)
            logger.info(f"Total Time: {elapsed_time/60:.1f} minutes ({elapsed_time/3600:.1f} hours)")
            logger.info(f"Properties Processed: {self.total_scraped}")
            logger.info(f"New Properties Saved: {self.total_inserted}")
            logger.info(f"Duplicates Skipped: {self.total_scraped - self.total_inserted}")
            logger.info(f"Database: {OUTPUT_DB} ({stats['total']} total)")
            logger.info(f"CSV: {OUTPUT_CSV}")
            logger.info("\nBreakdown by State:")
            for state, count in stats.get('by_state', {}).items():
                logger.info(f"  {state}: {count} properties")
            logger.info("\nBreakdown by Type:")
            for ptype, count in stats.get('by_type', {}).items():
                logger.info(f"  {ptype}: {count} properties")
            logger.info("="*80)

        except KeyboardInterrupt:
            logger.warning("\n⚠ Scraping interrupted by user")
            self.export_to_csv()
        except Exception as e:
            logger.error(f"\n✗ Fatal error: {e}")
            logger.error(traceback.format_exc())
        finally:
            if self.driver:
                logger.info("Closing browser...")
                self.driver.quit()

            self.db.close()
            logger.info("Cleanup complete")


def main():
    """Entry point"""
    scraper = OptimizedHomesScraper()
    scraper.run()


if __name__ == "__main__":
    main()