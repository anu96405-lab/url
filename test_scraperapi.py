# test_scraperapi.py
from dotenv import load_dotenv
import os
from scraperapi_sdk import ScraperAPIClient

load_dotenv()
API_KEY = os.getenv("SCRAPERAPI_KEY")
if not API_KEY:
    raise SystemExit("SCRAPERAPI_KEY not found in .env")

client = ScraperAPIClient(API_KEY)

if __name__ == "__main__":
    target = "https://www.homes.com/california/homes-for-sale/"
    try:
        # ScraperAPI SDK returns HTML text, not a response object
        html = client.get(target)
        print("✅ SUCCESS — ScraperAPI returned HTML content.")
        print("\nHTML PREVIEW (first 500 chars):\n")
        print(html[:500])
    except Exception as e:
        print("❌ ERROR:", repr(e))


