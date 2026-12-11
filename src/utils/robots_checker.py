from urllib.robotparser import RobotFileParser

import requests


ROBOTS_URL = "https://www.ncei.noaa.gov/robots.txt"
SEARCH_URL = "https://www.ncei.noaa.gov/access/storm-events-database/search"
USER_AGENT = "StormImpactAI/0.1 (academic web scraping project)"


def load_robots() -> RobotFileParser:
    try:
        response = requests.get(
            ROBOTS_URL,
            headers={"User-Agent": USER_AGENT},
            timeout=(5, 10),
        )
        print(f"HTTP status: {response.status_code}")
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError("Expected HTTP 200 from robots.txt.")
        content_type = response.headers.get("Content-Type", "")
        if content_type.split(";", 1)[0].strip().lower() != "text/plain":
            raise ValueError("Expected plain text from robots.txt.")
        lines = response.content.decode("utf-8-sig").splitlines()
    except (requests.RequestException, UnicodeDecodeError) as error:
        raise ValueError(f"Could not read NOAA robots.txt: {error}") from error

    parser = RobotFileParser(ROBOTS_URL)
    parser.parse(lines)
    return parser


def main() -> int:
    try:
        parser = load_robots()
    except ValueError as error:
        print(f"Could not verify robots.txt: {error}")
        return 2
    allowed = parser.can_fetch(USER_AGENT, SEARCH_URL)

    print(f"Search URL allowed: {allowed}")
    print(f"Sitemaps: {parser.site_maps() or 'none declared'}")
    return 0 if allowed else 1


if __name__ == "__main__":
    raise SystemExit(main())
