import argparse
import base64
import json
from pathlib import Path

from selenium import webdriver
from selenium.common.exceptions import WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from noaa_results_parser import EVENT_ROWS, RESULTS_TABLE
from noaa_scraper import SEARCH_URL


SEARCH_ENDPOINT = SEARCH_URL.rsplit("/", 1)[0] + "/api/search-events"
RESULTS_SNAPSHOT = Path(__file__).resolve().parents[2] / "data/html_snapshots/noaa_search_results.html"


def collect_searches(driver):
    requests = {}
    for entry in driver.get_log("performance"):
        event = json.loads(entry["message"])["message"]
        method = event["method"]
        params = event["params"]
        if method == "Network.requestWillBeSent":
            request = params["request"]
            if request["url"] == SEARCH_ENDPOINT and request["method"] == "POST":
                requests[params["requestId"]] = {"request": request}
        elif method == "Network.responseReceived":
            capture = requests.get(params["requestId"])
            if capture is not None:
                capture["status"] = int(params["response"]["status"])
    return requests


def show_searches(driver):
    searches = collect_searches(driver)
    print(f"Captured {len(searches)} search POST request(s).")
    payloads = []
    for number, (request_id, capture) in enumerate(searches.items(), start=1):
        request = capture["request"]
        print(f"\n{number}. {request['method']} {request['url']}")
        print(f"HTTP status: {capture.get('status', 'response not captured')}")

        try:
            post_data = request.get("postData")
            if post_data is None:
                post_data = driver.execute_cdp_cmd(
                    "Network.getRequestPostData", {"requestId": request_id}
                )["postData"]
            payload = json.loads(post_data)
            payloads.append(payload)
            print(f"Events: {payload.get('eventList')}")
            print(f"Dates: {payload.get('beginDate')} to {payload.get('endDate')}")
        except (WebDriverException, ValueError):
            print("JSON request body unavailable.")

        try:
            response = driver.execute_cdp_cmd(
                "Network.getResponseBody", {"requestId": request_id}
            )
            body = response["body"]
            if response["base64Encoded"]:
                body = base64.b64decode(body)
            result = json.loads(body)
            if isinstance(result, dict) and isinstance(result.get("data"), list):
                print(f"Records returned: {len(result['data'])}")
            else:
                print("Response JSON has no data list.")
        except (WebDriverException, ValueError):
            print("JSON response body unavailable.")

    if len(searches) > 1 and len(payloads) == len(searches):
        print(f"All JSON request bodies identical: {all(p == payloads[0] for p in payloads)}")


def show_first_event_destination(driver):
    wait = WebDriverWait(driver, 10)
    row = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, f"{RESULTS_TABLE} {EVENT_ROWS}")))
    print(f"Opening row: {row.get_attribute('aria-label')}")
    original_url = driver.current_url
    original_handles = set(driver.window_handles)
    row.click()

    def destination_url(browser):
        new_handles = set(browser.window_handles) - original_handles
        if new_handles and browser.current_window_handle not in new_handles:
            browser.switch_to.window(next(iter(new_handles)))
        url = browser.current_url
        return url if url not in (original_url, "about:blank", "") else False

    url = wait.until(destination_url, message="The event click did not open a different URL.")
    print(f"Opened a new tab or window: {driver.current_window_handle not in original_handles}")
    print(f"Event detail URL: {url}")


def main():
    parser = argparse.ArgumentParser(description="Inspect NOAA Storm Events search traffic.")
    parser.add_argument("--save-html", action="store_true", help="Save the rendered page for inspection.")
    parser.add_argument("--snapshot-path", type=Path, help="Save rendered HTML to this path.")
    parser.add_argument("--first-day-2023", action="store_true", help="Run the January 1, 2023 search automatically.")
    parser.add_argument("--open-first-event", action="store_true", help="Click the first result and report its destination.")
    args = parser.parse_args()

    options = webdriver.ChromeOptions()
    options.set_capability("goog:loggingPrefs", {"performance": "ALL"})
    if args.first_day_2023:
        options.add_argument("--headless")
        options.add_argument("--window-size=1440,1000")
    with webdriver.Chrome(options=options) as driver:
        driver.execute_cdp_cmd("Network.enable", {})
        driver.get(SEARCH_URL)
        if args.first_day_2023:
            wait = WebDriverWait(driver, 15)
            for field_id in ("beginDate", "endDate"):
                field = wait.until(EC.element_to_be_clickable((By.ID, field_id)))
                field.send_keys(Keys.CONTROL, "a")
                field.send_keys("01012023", Keys.TAB)
                if field.get_property("value") != "01/01/2023":
                    raise ValueError(f"Date inattendue pour {field_id}: {field.get_property('value')}")
            driver.get_log("performance")
            search_button = (By.XPATH, '//main//button[normalize-space(.)="Search"]')
            wait.until(EC.element_to_be_clickable(search_button)).click()
            wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, f"{RESULTS_TABLE} {EVENT_ROWS}")))
        else:
            input("Set the filters in Chrome without clicking Search. Press Enter here when ready... ")
            driver.get_log("performance")
            input("Now click Search once in Chrome. When the results appear, press Enter here... ")
        if args.save_html or args.snapshot_path:
            snapshot = args.snapshot_path or RESULTS_SNAPSHOT
            snapshot.parent.mkdir(parents=True, exist_ok=True)
            snapshot.write_text(driver.page_source, encoding="utf-8")
            print(f"Saved rendered HTML to {snapshot}")
        show_searches(driver)
        if args.open_first_event:
            show_first_event_destination(driver)


if __name__ == "__main__":
    main()
