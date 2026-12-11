from lxml import html


COMMON_FIELDS = {
    "Start Time": "start_time",
    "End Time": "end_time",
    "Property Damage": "property_damage",
    "Crop Damage": "crop_damage",
}
EVENT_FIELDS = {
    **COMMON_FIELDS,
    "County": "county_or_zone",
    "State/Area": "state",
    "Event Type": "event_type",
    "Magnitude": "magnitude",
}
EPISODE_FIELDS = {
    **COMMON_FIELDS,
    "Start County/Zone": "start_county_or_zone",
    "End County/Zone": "end_county_or_zone",
    "Start State/Area": "start_state",
    "End State/Area": "end_state",
    "Number of Events Reported": "events_reported",
    "Number of Distinct Event Types Reported": "event_types_reported",
}


def parse_details(source: str, kind: str, identifier: int) -> dict:
    document = html.fromstring(source)
    title = document.xpath("normalize-space(//main//h1)")
    if title != f"{kind.title()} {identifier}":
        raise ValueError(f"Titre de fiche inattendu : {title!r}")

    fields = EVENT_FIELDS if kind == "event" else EPISODE_FIELDS
    result = {f"{kind}_id": identifier, **dict.fromkeys(fields.values())}
    paragraphs = document.xpath(
        '//main//h3[contains(normalize-space(.), $title)]/parent::div/following-sibling::div'
        '//p[contains(concat(" ", normalize-space(@class), " "), " sed-details-narrative ")]',
        title=f"{kind.title()} Narrative",
    )
    narrative = "\n".join(" ".join(paragraph.text_content().split()) for paragraph in paragraphs).strip()
    result["narrative"] = narrative or None
    rows = document.xpath('//main//table[not(@aria-describedby="results-summary")]//tr')
    for row in rows:
        cells = row.xpath("./th | ./td")
        if len(cells) < 2:
            continue
        # NOAA places an icon cell before the label and value.
        label = " ".join(cells[-2].text_content().split()).removesuffix(" (MM/DD/YYYY)")
        field = fields.get(label)
        if field:
            result[field] = " ".join(cells[-1].text_content().split())

    required = "event_type" if kind == "event" else "events_reported"
    if not result[required]:
        raise ValueError(f"Champ {required} introuvable sur la fiche {identifier}.")
    return result
