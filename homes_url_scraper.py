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

CATEGORIES = [
    "https://www.homes.com/california/condos-for-sale/",
    "https://www.homes.com/new-york-ny/condos-for-sale/",
    "https://www.homes.com/texas/condos-for-sale/",
    "https://www.homes.com/florida/condos-for-sale/",
    "https://www.homes.com/illinois/condos-for-sale/",
    "https://www.homes.com/washington/condos-for-sale/",
    "https://www.homes.com/arizona/condos-for-sale/",
    "https://www.homes.com/massachusetts/condos-for-sale/",
    "https://www.homes.com/georgia/condos-for-sale/",
    "https://www.homes.com/colorado/condos-for-sale/"
]

OUTPUT_CSV = "homes_property_urls.csv"

def scrape_category(driver, category_url):
    urls = []
    page_number = 1

    while page_number <= 10:  # Scraping up to 10 pages per category
        if page_number == 1:
            paged_url = category_url.rstrip('/')
        else:
            paged_url = f"{category_url.rstrip('/')}?page={page_number}"

        print(f"\n Page {page_number}: {paged_url}")

        try:
            driver.get(paged_url)

            
            time.sleep(random.uniform(3, 5))

            # Scroll to trigger lazy loading
            driver.execute_script("window.scrollTo(0, document.body.scrollHeight/2);")
            time.sleep(1)
            driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(2)

            # Check if blocked
            page_source = driver.page_source.lower()
            if 'captcha' in page_source or 'access denied' in page_source:
                print("   ⚠️ Captcha/block detected - stopping")
                break

            # Take screenshot for debugging
            if page_number == 1:
                driver.save_screenshot(f"debug_{category_url.split('/')[-3]}_page{page_number}.png")
                print(f"    Screenshot saved")

            # Finding all links
            links = driver.find_elements(By.TAG_NAME, "a")
            page_urls = []

            for link in links:
                try:
                    href = link.get_attribute('href')
                    if href and ('/property/' in href or '/home/' in href or '/listing/' in href):
                        page_urls.append(href)
                except:
                    continue

            # Remove duplicates
            page_urls = list(set(page_urls))

            print(f"   Found {len(page_urls)} property URLs")

            if page_urls:
                urls.extend(page_urls)
                print(f"   Sample: {page_urls[0]}")
            else:
                print("   ⚠️ No property URLs found")
                # Sample links for check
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

            # Random delay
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

            # Add stealth
            driver.execute_cdp_cmd('Network.setUserAgentOverride', {
                "userAgent": 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36'
            })
            driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

            print("Success with Method 2")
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

        # Remove duplicates
        all_urls = list(set(all_urls))

        # Save to CSV
        df = pd.DataFrame(all_urls, columns=["url"])
        df.to_csv(OUTPUT_CSV, index=False)

        print(f"\n{'='*80}")
        print(f" COMPLETE: {len(df)} unique URLs")
        print(f" Saved to: {OUTPUT_CSV}")
        print(f"{'='*80}")

        # Show category breakdown
        print(f"\n BREAKDOWN BY STATE:")
        for category in CATEGORIES:
            state = category.split('/')[3]
            count = sum(1 for url in all_urls if state in url or category.split('/')[3] in url)
            print(f"  {state}: ~{count} URLs")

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

