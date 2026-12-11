import json
from datetime import date
from pathlib import Path
from time import perf_counter

import pandas as pd
from selenium import webdriver
from selenium.webdriver.support.ui import WebDriverWait

from src.scrapers.noaa_http_check import DAY, request_day
from src.scrapers.noaa_period_scraper import ENDPOINT, open_chrome, scrape_day
from src.utils.noaa_prepare_data import to_dollars
from src.utils.robots_checker import SEARCH_URL, USER_AGENT, load_robots


REPORT = Path("logs/noaa_method_comparison.json")
FIELDS = {
    "Type": "event_type",
    "State / Region": "state",
    "Start Date/ Time": "begin_date_time_formatted",
    "Fatalities": "deaths_direct",
    "Injuries": "injuries_direct",
    "Property Damage": "damage_property",
    "Crop Damage": "damage_crops",
}


def compare_fields(html_rows, json_rows):
    table = pd.DataFrame(html_rows).set_index("event_id")
    api = pd.DataFrame(json_rows).assign(event_id=lambda frame: frame["event_id"].astype(int))
    api = api.set_index("event_id")
    if not table.index.is_unique or not api.index.is_unique:
        raise ValueError("La comparaison exige un identifiant unique dans chaque résultat.")
    common = table.index.intersection(api.index)
    differences = {}
    for html_field, api_field in FIELDS.items():
        left, right = table.loc[common, html_field], api.loc[common, api_field]
        if html_field.endswith("Damage"):
            left, right = to_dollars(left), to_dollars(right)
        else:
            left, right = left.astype("string").str.strip(), right.astype("string").str.strip()
        equal = left.eq(right).fillna(False) | (left.isna() & right.isna())
        differences[html_field] = {
            "matched": int(equal.sum()),
            "different": int((~equal).sum()),
            "example_mismatches": list(map(int, common[~equal][:5])),
        }
    return {
        "html_events": len(table),
        "json_events": len(api),
        "common_event_ids": len(common),
        "only_in_html": len(table.index.difference(api.index)),
        "only_in_json": len(api.index.difference(table.index)),
        "fields": differences,
    }


def main():
    robots = load_robots()
    if not all(robots.can_fetch(USER_AGENT, url) for url in (SEARCH_URL, ENDPOINT)):
        raise SystemExit("Une URL de comparaison est bloquée par robots.txt.")
    delay = max(3, robots.crawl_delay(USER_AGENT) or 0)
    rate = robots.request_rate(USER_AGENT)
    if rate and rate.requests > 0:
        delay = max(delay, rate.seconds / rate.requests)

    start = perf_counter()
    json_rows, http = request_day(DAY, robots)
    http_seconds = perf_counter() - start
    if json_rows is None:
        raise SystemExit(f"POST de comparaison : HTTP {http['post_status']}.")

    options = webdriver.ChromeOptions()
    options.page_load_strategy = "eager"
    options.add_argument("--window-size=1440,1000")
    options.add_argument(f"--user-agent={USER_AGENT}")
    options.set_capability("goog:loggingPrefs", {"performance": "ALL"})
    start = perf_counter()
    with open_chrome(options) as driver:
        driver.set_page_load_timeout(30)
        driver.execute_cdp_cmd("Network.enable", {})
        html_rows, _ = scrape_day(driver, WebDriverWait(driver, 20), date.fromisoformat(DAY), delay)
    browser_seconds = perf_counter() - start

    report = {
        "day": DAY,
        "seconds": {"requests_json": round(http_seconds, 2), "selenium_beautifulsoup": round(browser_seconds, 2)},
        "timing_scope": "One run per method. Includes pacing, network, parsing and browser startup/shutdown.",
        **compare_fields(html_rows, json_rows),
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    output = json.dumps(report, indent=2)
    REPORT.write_text(output + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
