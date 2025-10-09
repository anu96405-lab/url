# homes_url_scraper_fixed.py
# Using undetected-chromedriver to bypass bot detection
import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
import pandas as pd
import time
import random

"""
FIRST INSTALL: pip install undetected-chromedriver
FIX: If Chrome version issues, run: pip install --upgrade undetected-chromedriver
"""

CATEGORIES = [
    "https://www.homes.com/california/condos-for-sale/",
    "https://www.homes.com/new-york-ny/condos-for-sale/"
]

OUTPUT_CSV = "homes_property_urls.csv"

def scrape_category(driver, category_url):
    urls = []
    page_number = 1

    while page_number <= 5:  # Scrape up to 5 pages
        if page_number == 1:
            paged_url = category_url.rstrip('/')
        else:
            paged_url = f"{category_url.rstrip('/')}?page={page_number}"

        print(f"\n🔍 Page {page_number}: {paged_url}")

        try:
            driver.get(paged_url)

            # Wait for page to load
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
                print(f"   📸 Screenshot saved")

            # Find all links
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
                # Diagnostic: show some links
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
                    print("   ❌ No links at all - page may not have loaded")
                    break

            page_number += 1

            # Random delay
            delay = random.uniform(3, 6)
            print(f"   Waiting {delay:.1f}s...")
            time.sleep(delay)

        except Exception as e:
            print(f"   ❌ Error: {e}")
            break

    return list(set(urls))

def main():
    print("🚀 Starting undetected Chrome scraper...")
    print("=" * 80)

    # Setup undetected Chrome
    options = uc.ChromeOptions()
    # options.add_argument('--headless')  # Uncomment to run headless once working
    options.add_argument('--disable-blink-features=AutomationControlled')
    options.add_argument('--start-maximized')

    print("\n🌐 Launching Chrome...")

    # FIX: Create fresh options for each attempt
    try:
        driver = uc.Chrome(options=options, use_subprocess=True, version_main=140)
    except Exception as e:
        print(f"❌ Failed with version_main=140: {e}")
        print("Trying with auto-detection...")
        try:
            # Create NEW ChromeOptions to avoid reuse error
            options2 = uc.ChromeOptions()
            options2.add_argument('--disable-blink-features=AutomationControlled')
            options2.add_argument('--start-maximized')
            driver = uc.Chrome(options=options2, use_subprocess=True)
        except Exception as e2:
            print(f"❌ Still failing: {e2}")
            print("\n💡 SOLUTION:")
            print("1. Update Chrome to version 141: chrome://settings/help")
            print("2. OR upgrade undetected-chromedriver: pip install --upgrade undetected-chromedriver")
            print("3. OR use Selenium with stealth plugin instead")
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

            print(f"\n✅ Total from this category: {len(category_urls)}")

        # Remove duplicates
        all_urls = list(set(all_urls))

        # Save to CSV
        df = pd.DataFrame(all_urls, columns=["url"])
        df.to_csv(OUTPUT_CSV, index=False)

        print(f"\n{'='*80}")
        print(f"✅ COMPLETE: {len(df)} unique URLs")
        print(f"📄 Saved to: {OUTPUT_CSV}")
        print(f"{'='*80}")

        if all_urls:
            print("\nFirst 10 URLs:")
            for url in all_urls[:10]:
                print(f"  - {url}")
        else:
            print("\n⚠️ NO URLS FOUND")
            print("\nCheck the screenshots to see what loaded.")
            print("The site may still be blocking access.")

    finally:
        print("\n🔒 Closing browser...")
        driver.quit()

if __name__ == "__main__":
    main()

