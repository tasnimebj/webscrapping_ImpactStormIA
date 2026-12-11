import argparse
import json
import re
from pathlib import Path

from bs4 import BeautifulSoup


RESULTS_TABLE = 'table[aria-describedby="results-summary"]'
EVENT_ROWS = 'tbody tr[role="link"]'
EVENT_LABEL = re.compile(r"View Event (\d+) Details")


def parse_results(html: bytes) -> list[dict[str, str | int]]:
    soup = BeautifulSoup(html, "lxml")
    table = soup.select_one(RESULTS_TABLE)
    if table is None:
        raise ValueError("NOAA results table not found. Save the page after the results appear.")

    headers = [header.get_text(" ", strip=True) for header in table.select("thead th")]
    if not headers or len(headers) != len(set(headers)):
        raise ValueError("NOAA results table has missing or duplicate column headers.")

    records = []
    for row in table.select(EVENT_ROWS):
        label = row.get("aria-label", "")
        match = EVENT_LABEL.fullmatch(label)
        if match is None:
            raise ValueError(f"Unexpected NOAA event row label: {label!r}")

        cells = [cell.get_text(" ", strip=True) for cell in row.find_all("td", recursive=False)]
        if len(cells) != len(headers):
            raise ValueError(f"Event {match[1]} has {len(cells)} cells for {len(headers)} headers.")

        records.append({"event_id": int(match[1]), **dict(zip(headers, cells))})

    return records


def main():
    parser = argparse.ArgumentParser(description="Extract NOAA event rows from saved HTML.")
    parser.add_argument("snapshot", type=Path, help="Path to the rendered HTML snapshot.")
    args = parser.parse_args()
    try:
        records = parse_results(args.snapshot.read_bytes())
    except (OSError, ValueError) as error:
        parser.exit(1, f"Could not extract results: {error}\n")
    print(json.dumps(records, indent=2))


if __name__ == "__main__":
    main()
