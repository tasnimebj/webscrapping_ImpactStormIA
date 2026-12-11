import json
from pathlib import Path
from time import sleep

import requests

from src.scrapers.noaa_period_scraper import ENDPOINT
from src.utils.robots_checker import SEARCH_URL, USER_AGENT, load_robots


DAY = "2023-01-01"
SNAPSHOT = Path(f"data/raw/noaa_web_results/{DAY}.json")
REPORT = Path("logs/noaa_http_check.json")
TIMEOUT = (5, 15)
RETRYABLE_GET_STATUS = {502, 503, 504}


def get_search_page(session, delay):
    sleep(delay)
    page = session.get(SEARCH_URL, timeout=TIMEOUT, allow_redirects=False)
    if page.status_code in RETRYABLE_GET_STATUS:
        sleep(delay)
        page = session.get(SEARCH_URL, timeout=TIMEOUT, allow_redirects=False)
    return page


def request_day(day, robots):
    if not all(robots.can_fetch(USER_AGENT, url) for url in (SEARCH_URL, ENDPOINT)):
        raise SystemExit("L’une des URL du test est bloquée par robots.txt.")

    payload = {
        "activeTab": 1,
        "addressList": [],
        "beginDate": day,
        "beginDate_isValid": True,
        "countyList": [],
        "endDate": day,
        "endDate_isValid": True,
        "eventList": [],
        "floodFilter": [],
        "mapData": [],
        "mapList": [],
        "onThisDay": False,
        "searchName": "",
        "stateList": [],
    }
    delay = max(3, robots.crawl_delay(USER_AGENT) or 0)
    rate = robots.request_rate(USER_AGENT)
    if rate and rate.requests > 0:
        delay = max(delay, rate.seconds / rate.requests)

    with requests.Session() as session:
        session.headers.update({"User-Agent": USER_AGENT})
        page = get_search_page(session, delay)
        if page.status_code != 200:
            raise SystemExit(f"GET NOAA : HTTP {page.status_code}.")
        cookies_after_get = sorted({cookie.name for cookie in session.cookies})
        sleep(delay)
        response = session.post(ENDPOINT, json=payload, headers={"Referer": SEARCH_URL},
                                timeout=TIMEOUT, allow_redirects=False)
        report = {
            "day": day,
            "get_status": page.status_code,
            "post_status": response.status_code,
            "cookies_after_get": cookies_after_get,
            "cookies_after_post": sorted({cookie.name for cookie in session.cookies}),
            "cookie_header_sent": "Cookie" in response.request.headers,
        }
        return (response.json()["data"] if response.status_code == 200 else None), report


def main():
    expected = {row["event_id"] for row in json.loads(SNAPSHOT.read_text(encoding="utf-8"))}
    rows, report = request_day(DAY, load_robots())
    if rows is not None:
        actual = {int(row["event_id"]) for row in rows}
        report.update(records=len(rows), html_event_ids=len(expected), identical_ids=actual == expected)

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    result = json.dumps(report, indent=2)
    REPORT.write_text(result + "\n", encoding="utf-8")
    print(result)
    if not report.get("identical_ids"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
