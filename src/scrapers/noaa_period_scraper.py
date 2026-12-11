import argparse
import base64
import json
import logging
import os
import sys
from datetime import date, timedelta
from pathlib import Path
from time import sleep

from selenium import webdriver
from selenium.webdriver import ActionChains
from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.chromium.remote_connection import ChromiumRemoteConnection
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.command import Command
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from src.scrapers.noaa_results_parser import RESULTS_TABLE, parse_results
from src.scrapers.noaa_scraper import EVENT_DROPDOWN, EVENT_OPTIONS
from src.utils.robots_checker import SEARCH_URL, USER_AGENT, load_robots


START = date(2022, 1, 1)
END = date(2025, 12, 30)
ENDPOINT = SEARCH_URL.rsplit("/", 1)[0] + "/api/search-events"
OUTPUT = Path("data/raw/noaa_web_results")
SCREENSHOTS = Path("logs/noaa_screenshots")
SUSPECTED_LIMIT = 1000
TABLE = (By.CSS_SELECTOR, RESULTS_TABLE)
NEXT = (By.CSS_SELECTOR, 'main button[aria-label="Go to next page"]')
logger = logging.getLogger(__name__)


def open_chrome(options):
    remote_url = os.getenv("SELENIUM_REMOTE_URL")
    if not remote_url:
        return webdriver.Chrome(options=options)
    connection = ChromiumRemoteConnection(remote_url, "goog", "chrome")
    return webdriver.Remote(command_executor=connection, options=options)


def read_performance_log(driver):
    return driver.execute(Command.GET_LOG, {"type": "performance"})["value"]


def open_events(driver, wait):
    dropdown = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, EVENT_DROPDOWN)))
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", dropdown)
    dropdown.click()
    return dropdown


def read_types(driver, wait):
    dropdown = open_events(driver, wait)
    options = wait.until(EC.visibility_of_all_elements_located((By.CSS_SELECTOR, EVENT_OPTIONS)))
    types = tuple(option.text.strip() for option in options)
    dropdown.send_keys(Keys.ESCAPE)
    if not types or len(set(types)) != len(types):
        raise ValueError("La liste des types NOAA est vide ou contient des doublons.")
    return types


def select_types(driver, wait, types):
    dropdown = open_events(driver, wait)
    for label in types:
        # NOAA keeps the menu open for control-click multi-selection.
        option = wait.until(
            lambda browser: browser.execute_script(
                "return Array.from(document.querySelectorAll(arguments[0]))"
                ".find(option => option.innerText.trim() === arguments[1]);",
                EVENT_OPTIONS,
                label,
            ),
            message=f"Type NOAA introuvable : {label}.",
        )
        driver.execute_script("arguments[0].scrollIntoView({block: 'nearest'});", option)
        ActionChains(driver).key_down(Keys.CONTROL).click(option).key_up(Keys.CONTROL).perform()
        if dropdown.get_dom_attribute("aria-expanded") != "true" and label != types[-1]:
            dropdown.click()
    dropdown.send_keys(Keys.ESCAPE)


def search_day(driver, wait, day, types=()):
    iso_day = day.isoformat()
    display_day = day.strftime("%m/%d/%Y")
    for field_id in ("beginDate", "endDate"):
        field = wait.until(EC.element_to_be_clickable((By.ID, field_id)))
        if field.get_dom_attribute("readonly") is not None:
            raise ValueError(f"Le champ {field_id} est en lecture seule dans ce mode Chrome.")
        field.click()
        field.send_keys(Keys.CONTROL, "a", Keys.NULL, display_day.replace("/", ""), Keys.TAB)
        actual = field.get_property("value")
        if actual != display_day:
            raise ValueError(f"Date mal saisie dans {field_id} : attendu {display_day}, reçu {actual!r}.")

    read_performance_log(driver)
    button = (By.XPATH, '//main//button[normalize-space(.)="Search"]')
    wait.until(EC.element_to_be_clickable(button)).click()
    matching = set()

    def completed_search(browser):
        for entry in read_performance_log(browser):
            event = json.loads(entry["message"])["message"]
            params = event["params"]
            request_id = params.get("requestId")
            match event["method"]:
                case "Network.requestWillBeSent":
                    request = params["request"]
                    if request["url"] == ENDPOINT and request["method"] == "POST":
                        payload = json.loads(request["postData"])
                        if payload.get("beginDate") == iso_day == payload.get("endDate") and set(payload.get("eventList", ())) == set(types):
                            matching.add(request_id)
                case "Network.responseReceived" if request_id in matching:
                    status = params["response"]["status"]
                    if status != 200:
                        raise ValueError(f"NOAA a répondu HTTP {status} pour {iso_day}.")
                case "Network.loadingFinished" if request_id in matching:
                    response = browser.execute_cdp_cmd("Network.getResponseBody", {"requestId": request_id})
                    body = response["body"]
                    if response["base64Encoded"]:
                        body = base64.b64decode(body)
                    records = json.loads(body)["data"]
                    return {int(record["event_id"]) for record in records}, len(records)
        return False

    return wait.until(completed_search, message=f"Réponse NOAA introuvable pour {iso_day}.")


def scrape_pages(driver, wait, expected_ids):
    if not expected_ids:
        return []

    def read_page(browser):
        tables = browser.find_elements(*TABLE)
        if tables:
            return parse_results(tables[0].get_property("outerHTML").encode("utf-8"))
        return []

    records = {}
    while records.keys() != expected_ids:
        def new_page(browser):
            rows = read_page(browser)
            ids = {row["event_id"] for row in rows}
            return rows if ids and ids <= expected_ids and ids.isdisjoint(records) else False

        rows = wait.until(new_page, message="Page de résultats nouvelle et valide introuvable.")
        records.update((row["event_id"], row) for row in rows)
        if records.keys() != expected_ids:
            wait.until(EC.element_to_be_clickable(NEXT), message="Pagination terminée avant le total attendu.").click()
    return list(records.values())


def scrape_day(driver, wait, day, delay):
    def search(types):
        sleep(delay)
        driver.get(SEARCH_URL)
        if types:
            select_types(driver, wait, types)
        sleep(delay)
        return search_day(driver, wait, day, types)

    initial_ids, count = search(())
    if count < SUSPECTED_LIMIT:
        return scrape_pages(driver, wait, initial_ids), count

    types = read_types(driver, wait)
    middle = len(types) // 2
    partitions = [types[:middle], types[middle:]]
    records = {}
    while partitions:
        group = partitions.pop()
        ids, size = search(group)
        if size >= SUSPECTED_LIMIT:
            if len(group) < 2:
                raise ValueError(f"{day} : {group[0]} atteint encore le seuil ; filtre géographique requis.")
            middle = len(group) // 2
            partitions.extend((group[:middle], group[middle:]))
        else:
            for record in scrape_pages(driver, wait, ids):
                records[record["event_id"]] = record

    if not initial_ids <= records.keys():
        raise ValueError(f"{day} : la fusion des groupes ne retrouve pas tous les identifiants de référence.")
    return list(records.values()), count


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )
    parser = argparse.ArgumentParser(description="Extraire le tableau NOAA par journées, avec reprise.")
    parser.add_argument("--start", type=date.fromisoformat, default=START)
    parser.add_argument("--end", type=date.fromisoformat, default=END)
    parser.add_argument("--max-days", type=int, default=1, help="Nombre de nouvelles journées à traiter (1 par défaut).")
    args = parser.parse_args()
    if not START <= args.start <= args.end <= END or args.max_days < 1:
        parser.error("Vérifier la période 2022-01-01 à 2025-12-30 et la taille du lot.")

    days = (args.start + timedelta(days=offset) for offset in range((args.end - args.start).days + 1))
    pending = [day for day in days if not (OUTPUT / f"{day}.json").is_file()][:args.max_days]
    if not pending:
        logger.info("Toutes les journées de cette période sont déjà sauvegardées.")
        return
    try:
        robots = load_robots()
        if not all(robots.can_fetch(USER_AGENT, url) for url in (SEARCH_URL, ENDPOINT)):
            raise ValueError("La navigation ou la recherche est bloquée par robots.txt.")
        delay = max(3, robots.crawl_delay(USER_AGENT) or 0)
        rate = robots.request_rate(USER_AGENT)
        if rate and rate.requests > 0:
            delay = max(delay, rate.seconds / rate.requests)
        OUTPUT.mkdir(parents=True, exist_ok=True)
        options = webdriver.ChromeOptions()
        options.page_load_strategy = "eager"
        # Grid uses a virtual display so NOAA renders its desktop date inputs.
        if not os.getenv("SELENIUM_REMOTE_URL"):
            options.add_argument("--headless")
        options.add_argument("--window-size=1440,1000")
        options.add_argument(f"--user-agent={USER_AGENT}")
        options.set_capability("goog:loggingPrefs", {"performance": "ALL"})
        with open_chrome(options) as driver:
            driver.set_page_load_timeout(30)
            driver.execute_cdp_cmd("Network.enable", {})
            wait = WebDriverWait(driver, 20)
            for day in pending:
                try:
                    try:
                        rows, response_count = scrape_day(driver, wait, day, delay)
                    except TimeoutException:
                        logger.warning("%s : délai dépassé, deuxième tentative dans 15 secondes.", day)
                        sleep(15)
                        rows, response_count = scrape_day(driver, wait, day, delay)
                except (ValueError, KeyError, WebDriverException):
                    screenshot = SCREENSHOTS / f"{day}.png"
                    try:
                        screenshot.parent.mkdir(parents=True, exist_ok=True)
                        if driver.save_screenshot(str(screenshot)):
                            logger.warning("Capture du problème : %s", screenshot)
                    except (OSError, WebDriverException):
                        pass
                    raise
                path = OUTPUT / f"{day}.json"
                temporary = path.with_suffix(".json.part")
                temporary.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
                temporary.replace(path)
                logger.info("%s : %d événements uniques extraits (réponse initiale : %d lignes).", day, len(rows), response_count)
    except (OSError, ValueError, KeyError, WebDriverException) as error:
        logger.error("Collecte interrompue : %s", str(error).splitlines()[0])
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
