import argparse
import json
from pathlib import Path
from time import sleep

from bs4 import BeautifulSoup
from lxml import html
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from src.scrapers.noaa_scraper import EVENT_DROPDOWN
from src.utils.robots_checker import SEARCH_URL, USER_AGENT, load_robots


ROOT = Path(__file__).resolve().parents[2]
SNAPSHOTS = ROOT / "data/html_snapshots"
RESULTS = ROOT / "data/raw/noaa_web_results"
REPORT = ROOT / "logs/noaa_academic_checks.json"
DETAIL_ROOT = SEARCH_URL.rsplit("/", 1)[0]
EVENT_URL = f"{DETAIL_ROOT}/event-details/1239143"
EPISODE_URL = f"{DETAIL_ROOT}/episode-details/200096"


def compare_parsers():
    source = (SNAPSHOTS / "noaa_2023_01_01_verified.html").read_bytes()
    results = {}
    for parser in ("html.parser", "lxml"):
        soup = BeautifulSoup(source, parser)
        table = soup.find("table", attrs={"aria-describedby": "results-summary"})
        headers = [cell.get_text(" ", strip=True) for cell in table.thead.find_all("th")]
        rows = [
            (row["aria-label"], [cell.get_text(" ", strip=True) for cell in row.find_all("td")])
            for row in table.tbody.find_all("tr", role="link")
        ]
        results[parser] = (headers, rows)

    if results["html.parser"] != results["lxml"]:
        raise ValueError("Les deux parseurs produisent des résultats différents.")
    headers, rows = results["lxml"]
    return {"parsers": list(results), "columns": len(headers), "rows": len(rows)}


def check_xpath():
    source = (SNAPSHOTS / "noaa_detail_1239143.html").read_text(encoding="utf-8")
    document = html.fromstring(source)
    xpath = (
        "normalize-space(//main//h4[normalize-space(.)='Property Damage']"
        "/parent::div/ancestor::th[1]/following-sibling::td[1])"
    )
    damage = document.xpath(xpath)
    if damage != "0.00K":
        raise ValueError(f"Valeur XPath inattendue : {damage!r}")
    return {"event_id": 1239143, "property_damage": damage, "xpath": xpath}


def check_duplicates():
    files = sorted(RESULTS.glob("202[23]-*.json"))
    if not files:
        raise ValueError("Aucun fichier quotidien trouvé.")
    seen = {}
    duplicates = conflicts = 0
    for path in files:
        for row in json.loads(path.read_text(encoding="utf-8")):
            event_id = row["event_id"]
            if event_id in seen:
                duplicates += 1
                conflicts += row != seen[event_id]
            else:
                seen[event_id] = row
    return {"days": len(files), "unique_events": len(seen), "duplicates": duplicates, "conflicts": conflicts}


def check_hail_filter(driver, wait):
    driver.get(SEARCH_URL)
    hail = (By.ID, "hailFilter-select")
    control = wait.until(EC.presence_of_element_located(hail))
    if control.get_dom_attribute("aria-disabled") != "true":
        raise ValueError("Hail Filter devrait être désactivé au départ.")
    dropdown = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, EVENT_DROPDOWN)))
    dropdown.click()
    option = (By.XPATH, '//*[@role="option" and normalize-space(.)="Hail"]')
    wait.until(EC.element_to_be_clickable(option)).click()
    wait.until(lambda browser: browser.find_element(*hail).get_dom_attribute("aria-disabled") != "true")
    driver.find_element(*hail).click()
    options = wait.until(EC.visibility_of_all_elements_located((By.CSS_SELECTOR, '[role="listbox"] [role="option"]')))
    labels = [element.text for element in options]
    driver.switch_to.active_element.send_keys(Keys.ESCAPE)
    dropdown.send_keys(Keys.BACKSPACE)
    wait.until(lambda browser: browser.find_element(*hail).get_dom_attribute("aria-disabled") == "true")
    return {"options": labels, "disabled_after_removal": True}


def check_episode_tab(driver, wait):
    driver.get(EVENT_URL)
    link = (By.CSS_SELECTOR, 'main a[href*="/episode-details/"]')
    element = wait.until(EC.element_to_be_clickable(link))
    if element.get_attribute("href") != EPISODE_URL:
        raise ValueError("Le lien ne correspond pas à l’épisode attendu.")
    original = driver.current_window_handle
    previous_tabs = set(driver.window_handles)
    sleep(3)
    element.click()
    new_tabs = wait.until(lambda browser: set(browser.window_handles) - previous_tabs)
    driver.switch_to.window(new_tabs.pop())
    wait.until(EC.url_to_be(EPISODE_URL))
    driver.close()
    driver.switch_to.window(original)
    wait.until(EC.url_to_be(EVENT_URL))
    return {"episode_url": EPISODE_URL, "returned_to_event": True}


def run_browser_checks():
    robots = load_robots()
    if not all(robots.can_fetch(USER_AGENT, url) for url in (SEARCH_URL, EVENT_URL, EPISODE_URL)):
        raise ValueError("robots.txt bloque une des pages du test.")
    options = webdriver.ChromeOptions()
    options.page_load_strategy = "eager"
    options.add_argument("--headless")
    options.add_argument("--window-size=1440,1000")
    options.add_argument(f"--user-agent={USER_AGENT}")
    with webdriver.Chrome(options=options) as driver:
        driver.set_page_load_timeout(30)
        wait = WebDriverWait(driver, 15)
        hail = check_hail_filter(driver, wait)
        sleep(3)
        episode = check_episode_tab(driver, wait)
    return {"hail_filter": hail, "episode_tab": episode}


def main():
    parser = argparse.ArgumentParser(description="Vérifier cinq techniques de scraping sur NOAA.")
    parser.add_argument("--live", action="store_true", help="Inclure le filtre dépendant et le test d’onglet.")
    args = parser.parse_args()
    report = {
        "beautifulsoup": compare_parsers(),
        "xpath": check_xpath(),
        "deduplication": check_duplicates(),
        "browser_tests": run_browser_checks() if args.live else "non exécutés en mode local",
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    output = json.dumps(report, ensure_ascii=False, indent=2)
    REPORT.write_text(output + "\n", encoding="utf-8")
    print(output)
    print(f"Rapport : {REPORT}")


if __name__ == "__main__":
    main()
