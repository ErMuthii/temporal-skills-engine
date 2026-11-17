"""Conservative normalization of supplier-reported country values.

Only exact ISO 3166-1 names/codes and explicit, reviewed aliases are accepted.
Fuzzy location matching could turn cities, US states or work arrangements into
apparently precise country filters, so ambiguous values remain unknown.
"""

from functools import lru_cache

import pycountry

COUNTRY_NORMALIZATION_VERSION = "supplier-iso3166-exact/v1"

ALIASES = {
    "great britain": "GB",
    "republic of korea": "KR",
    "russia": "RU",
    "south korea": "KR",
    "taiwan": "TW",
    "turkey": "TR",
    "uk": "GB",
    "u.k.": "GB",
    "us": "US",
    "u.s.": "US",
    "usa": "US",
    "u.s.a.": "US",
    "vietnam": "VN",
}


@lru_cache(maxsize=1)
def _names() -> dict[str, str]:
    values: dict[str, str] = {}
    for country in pycountry.countries:
        for attribute in ("name", "official_name", "common_name"):
            name = getattr(country, attribute, None)
            if name:
                values[name.casefold()] = country.name
    return values


def normalize_supplier_country(raw: str | None) -> tuple[str | None, str]:
    """Return canonical country name and a provenance basis, never a guess."""
    if raw is None or not raw.strip():
        return None, "supplier_country_missing"
    text = " ".join(raw.split())
    key = text.casefold()
    if key in ALIASES:
        country = pycountry.countries.get(alpha_2=ALIASES[key])
        if country is None:
            raise ValueError("Curated country alias has no ISO target")
        return country.name, "supplier_curated_alias"
    if len(text) == 3 and text.isascii() and text.isalpha():
        country = pycountry.countries.get(alpha_3=text.upper())
        if country is not None:
            return country.name, "supplier_iso3166_alpha3"
    if len(text) == 2:
        # Apart from reviewed aliases above, a two-letter token can be a state
        # or province abbreviation rather than the supplier's country code.
        return None, "supplier_country_ambiguous_code"
    name = _names().get(key)
    if name is not None:
        return name, "supplier_iso3166_exact_name"
    return None, "supplier_country_unrecognized"
