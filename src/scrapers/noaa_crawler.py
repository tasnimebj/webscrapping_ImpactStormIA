import argparse
import json
import re
from pathlib import Path
from time import sleep
from urllib.parse import urljoin

import pandas as pd
from selenium import webdriver
from selenium.common.exceptions import WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from src.scrapers.noaa_details_parser import parse_details
from src.scrapers.noaa_results_parser import parse_results
from src.utils.robots_checker import SEARCH_URL, USER_AGENT, load_robots


EVENT_ROOT = urljoin(SEARCH_URL, "event-details/")
EPISODE_ROOT = urljoin(SEARCH_URL, "episode-details/")
EPISODE_URL = re.compile(re.escape(EPISODE_ROOT) + r"[0-9]+")
EPISODE_LINK = 'main a[href*="/episode-details/"]'
MAX_EVENTS = 2
STRATIFIED_DATA = Path("data/processed/noaa_events_2022_2023.csv.gz")
SAMPLE_OUTPUT = Path("data/processed/noaa_detail_sample.json")


def load_stratified_sample():
    fields = ["event_id", "event_type", "state_or_region", "search_date", "property_damage_severity"]
    events = pd.read_csv(STRATIFIED_DATA, usecols=fields, parse_dates=["search_date"])
    labeled = events.dropna(subset=["property_damage_severity"])
    groups = labeled.groupby([labeled["search_date"].dt.year, "property_damage_severity"])
    sample = pd.concat([group.drop_duplicates("event_type").sample(n=3, random_state=42) for _, group in groups])
    candidates = labeled.loc[labeled["search_date"].dt.year.eq(2023) & ~labeled["event_id"].isin(sample["event_id"])]
    clusters = candidates.groupby(["search_date", "state_or_region", "event_type"], sort=True)
    # Nearby reports within the same day and region may share an episode.
    pair_group = clusters.get_group(clusters.size().idxmax())
    sample = pd.concat([sample, pair_group.nsmallest(2, "event_id")]).sort_values("search_date")
    return sample.assign(search_date=sample["search_date"].dt.strftime("%Y-%m-%d")).to_dict("records")


def crawl_sample(driver, robots, records):
    visited = set()
    page_limit = 2 * len(records)
    delay = max(3, robots.crawl_delay(USER_AGENT) or 0)
    rate = robots.request_rate(USER_AGENT)
    if rate and rate.requests > 0:
        delay = max(delay, rate.seconds / rate.requests)

    def visit(url):
        if url in visited:
            print(f"Déjà visité : {url}")
            return False
        if len(visited) >= page_limit:
            raise ValueError("Limite de visites atteinte.")
        if not robots.can_fetch(USER_AGENT, url):
            raise ValueError(f"URL bloquée par robots.txt : {url}")
        sleep(delay)
        driver.get(url)
        if driver.current_url != url:
            raise ValueError(f"Redirection inattendue : {driver.current_url}")
        visited.add(url)
        print(f"Visité : {url}", flush=True)
        return True

    wait = WebDriverWait(driver, 10)
    events = []
    episodes = []
    for record in records:
        event_id = record["event_id"]
        event_url = f"{EVENT_ROOT}{event_id}"
        if not visit(event_url):
            continue
        link = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, EPISODE_LINK)))
        episode_url = urljoin(event_url, link.get_dom_attribute("href"))
        if not EPISODE_URL.fullmatch(episode_url):
            raise ValueError(f"Adresse d’épisode inattendue : {episode_url}")
        episode_id = int(episode_url.rsplit("/", 1)[-1])
        event = parse_details(driver.page_source, "event", event_id)
        event.update({field: record[field] for field in ("search_date", "property_damage_severity") if field in record})
        events.append({**event, "episode_id": episode_id})
        if visit(episode_url):
            wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "main table")))
            episodes.append(parse_details(driver.page_source, "episode", episode_id))

    print(f"Pages distinctes visitées : {len(visited)}")
    return {"pages_visited": len(visited), "events": events, "episodes": episodes}


def main():
    parser = argparse.ArgumentParser(description="Parcourir un échantillon de fiches NOAA.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("snapshot", nargs="?", type=Path, help="HTML sauvegardé du tableau de résultats.")
    source.add_argument("--sample", action="store_true", help="Échantillon de 20 événements de 2022 et 2023.")
    args = parser.parse_args()
    try:
        records = load_stratified_sample() if args.sample else parse_results(args.snapshot.read_bytes())[:MAX_EVENTS]
        if not records:
            raise ValueError("Le tableau ne contient aucun événement.")
        robots = load_robots()
        options = webdriver.ChromeOptions()
        options.page_load_strategy = "eager"
        options.add_argument("--headless")
        options.add_argument(f"--user-agent={USER_AGENT}")
        with webdriver.Chrome(options=options) as driver:
            driver.set_page_load_timeout(30)
            result = crawl_sample(driver, robots, records)
        content = json.dumps(result, indent=2, ensure_ascii=False)
        if args.sample:
            SAMPLE_OUTPUT.write_text(content + "\n", encoding="utf-8")
            print(f"Échantillon : {len(result['events'])} événements, {len(result['episodes'])} épisodes. {SAMPLE_OUTPUT}")
        else:
            print(content)
    except (OSError, ValueError, WebDriverException) as error:
        parser.exit(1, f"Parcours interrompu : {error}\n")


if __name__ == "__main__":
    main()
