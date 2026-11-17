"""Supplier geography is usable only when it resolves without fuzzy guessing."""

import pytest

from skillgap.market.geography import normalize_supplier_country


@pytest.mark.parametrize(
    ("raw", "expected", "basis"),
    [
        ("United States", "United States", "supplier_iso3166_exact_name"),
        ("India", "India", "supplier_iso3166_exact_name"),
        ("UK", "United Kingdom", "supplier_curated_alias"),
        ("South Korea", "Korea, Republic of", "supplier_curated_alias"),
        ("USA", "United States", "supplier_curated_alias"),
        ("RO", None, "supplier_country_ambiguous_code"),
        ("CA", None, "supplier_country_ambiguous_code"),
        ("Hybrid", None, "supplier_country_unrecognized"),
        ("Boston; Chicago", None, "supplier_country_unrecognized"),
        ("", None, "supplier_country_missing"),
        (None, None, "supplier_country_missing"),
    ],
)
def test_exact_country_normalization(raw, expected, basis):
    assert normalize_supplier_country(raw) == (expected, basis)
