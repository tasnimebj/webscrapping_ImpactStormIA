import argparse

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

SEARCH_URL = "https://www.ncei.noaa.gov/access/storm-events-database/search"
EVENT_DROPDOWN = 'input[aria-label="Event Types"]'
EVENT_OPTIONS = 'ul[role="listbox"] li[role="option"]'


def read_event_types(driver):
    wait = WebDriverWait(driver, 10)
    dropdown = wait.until(
        EC.element_to_be_clickable((By.CSS_SELECTOR, EVENT_DROPDOWN))
    )
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", dropdown)
    dropdown.click()

    options = wait.until(
        EC.visibility_of_all_elements_located((By.CSS_SELECTOR, EVENT_OPTIONS))
    )
    return [option.text.strip() for option in options]


def main():
    parser = argparse.ArgumentParser(description="List NOAA Storm Events event types.")
    parser.add_argument("--headless", action="store_true", help="Run Chrome without a window.")
    args = parser.parse_args()

    options = webdriver.ChromeOptions()
    if args.headless:
        options.add_argument("--headless")
        options.add_argument("--window-size=1440,1000")

    with webdriver.Chrome(options=options) as driver:
        if not args.headless:
            driver.maximize_window()
        driver.get(SEARCH_URL)
        event_types = read_event_types(driver)
        print(f"Found {len(event_types)} event types:")
        for event_type in event_types:
            print(event_type)
        if not args.headless:
            input("Press Enter to close the browser...")


if __name__ == "__main__":
    main()
