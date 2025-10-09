# homes_url_scraper_fixed.py
# Using undetected-chromedriver to bypass bot detection
import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
import pandas as pd
import time
import random
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options

# Configuration: States and property types to scrape
STATES = [
    "california", "new-york-ny", "texas", "florida", "illinois",
    "washington", "arizona", "massachusetts", "georgia", "colorado",
    "pennsylvania", "north-carolina", "ohio", "michigan", "virginia",
    "nevada", "oregon", "tennessee", "minnesota", "wisconsin"
]

PROPERTY_TYPES = ["condos-for-sale", "homes-for-sale"]

MAX_PAGES_PER_CATEGORY = 20  

def generate_categories():
    """Generate all category URLs from states and property types"""
    categories = []
    for state in STATES:
        for prop_type in PROPERTY_TYPES:
            categories.append(f"https://www.homes.com/{state}/{prop_type}/")
    return categories

CATEGORIES = generate_categories()

OUTPUT_CSV = "homes_property_urls.csv"

def scrape_category(driver, category_url):
    urls = []
    page_number = 1

    while page_number <= MAX_PAGES_PER_CATEGORY:
        if page_number == 1:
            paged_url = category_url.rstrip('/')
        else:
            paged_url = f"{category_url.rstrip('/')}?page={page_number}"

        print(f"\n Page {page_number}: {paged_url}")

        try:
            driver.get(paged_url)

          
            time.sleep(random.uniform(3, 5))

            
            driver.execute_script("window.scrollTo(0, document.body.scrollHeight/2);")
            time.sleep(1)
            driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(2)

           
            page_source = driver.page_source.lower()
            if 'captcha' in page_source or 'access denied' in page_source:
                print("   ⚠️ Captcha/block detected - stopping")
                break

            
            if page_number == 1:
                driver.save_screenshot(f"debug_{category_url.split('/')[-3]}_page{page_number}.png")
                print(f"   📸 Screenshot saved")

            
            links = driver.find_elements(By.TAG_NAME, "a")
            page_urls = []

            for link in links:
                try:
                    href = link.get_attribute('href')
                    if href and ('/property/' in href or '/home/' in href or '/listing/' in href):
                        page_urls.append(href)
                except:
                    continue

            
            page_urls = list(set(page_urls))

            print(f"   Found {len(page_urls)} property URLs")

            if page_urls:
                urls.extend(page_urls)
                print(f"   Sample: {page_urls[0]}")
            else:
                print("   ⚠️ No property URLs found")
               
                sample_links = []
                for link in links[:10]:
                    try:
                        href = link.get_attribute('href')
                        if href:
                            sample_links.append(href)
                    except:
                        continue

                if sample_links:
                    print(f"   Sample links found: {sample_links[:3]}")
                else:
                    print("    No links at all - page may not have loaded")
                    break

            page_number += 1

            delay = random.uniform(3, 6)
            print(f"   Waiting {delay:.1f}s...")
            time.sleep(delay)

        except Exception as e:
            print(f"    Error: {e}")
            break

    return list(set(urls))

def main():
    print(" Starting undetected Chrome scraper...")
    print("=" * 80)
    print(f" Target: {len(CATEGORIES)} categories × {MAX_PAGES_PER_CATEGORY} pages = ~{len(CATEGORIES) * MAX_PAGES_PER_CATEGORY * 30} URLs expected")
    print(f"  Estimated time: {(len(CATEGORIES) * MAX_PAGES_PER_CATEGORY * 4) / 60:.0f} minutes")
    print("=" * 80)

    print("\n Launching Chrome...")

    # FIX: Try multiple approaches
    driver = None

    # Method 1: Try with driver_executable_path (offline mode)
    try:
        print("Trying Method 1: Local driver with undetected-chromedriver...")
        options = uc.ChromeOptions()
        options.add_argument('--disable-blink-features=AutomationControlled')
        options.add_argument('--start-maximized')
        driver = uc.Chrome(options=options, driver_executable_path=None, use_subprocess=False)
        print(" Success with Method 1")
    except Exception as e:
        print(f" Method 1 failed: {e}")

        # Method 2: Try webdriver-manager
        try:
            print("\nTrying Method 2: webdriver-manager...")
            from webdriver_manager.chrome import ChromeDriverManager

            chrome_options = Options()
            chrome_options.add_argument('--disable-blink-features=AutomationControlled')
            chrome_options.add_argument('--start-maximized')
            chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
            chrome_options.add_experimental_option('useAutomationExtension', False)

            service = Service(ChromeDriverManager().install())
            driver = webdriver.Chrome(service=service, options=chrome_options)

            
            driver.execute_cdp_cmd('Network.setUserAgentOverride', {
                "userAgent": 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36'
            })
            driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

            print(" Success with Method 2")
        except Exception as e2:
            print(f" Method 2 failed: {e2}")
            print("\n SOLUTION:")
            print("1. Check internet connection")
            print("2. Run: pip install webdriver-manager")
            print("3. OR manually download ChromeDriver 140 from:")
            print("   https://googlechromelabs.github.io/chrome-for-testing/")
            return

    driver.set_page_load_timeout(60)

    all_urls = []

    try:
        for category in CATEGORIES:
            print(f"\n{'='*80}")
            print(f"CATEGORY: {category}")
            print(f"{'='*80}")

            category_urls = scrape_category(driver, category)
            all_urls.extend(category_urls)

            print(f"\n Total from this category: {len(category_urls)}")

        
        all_urls = list(set(all_urls))

       
        df = pd.DataFrame(all_urls, columns=["url"])
        df.to_csv(OUTPUT_CSV, index=False)

        print(f"\n{'='*80}")
        print(f" COMPLETE: {len(df)} unique URLs")
        print(f" Saved to: {OUTPUT_CSV}")
        print(f"{'='*80}")

        
        print(f"\n STATISTICS:")
        print(f"  Total Categories Scraped: {len(CATEGORIES)}")
        print(f"  Pages per Category: {MAX_PAGES_PER_CATEGORY}")
        print(f"  Total Unique URLs: {len(all_urls)}")
        print(f"  Avg URLs per Category: {len(all_urls) / len(CATEGORIES):.1f}")

        if all_urls:
            print("\nFirst 10 URLs:")
            for url in all_urls[:10]:
                print(f"  - {url}")
        else:
            print("\n⚠️ NO URLS FOUND")
            print("\nCheck the screenshots to see what loaded.")
            print("The site may still be blocking access.")

    finally:
        print("\n Closing browser...")
        driver.quit()

if __name__ == "__main__":
    main()
