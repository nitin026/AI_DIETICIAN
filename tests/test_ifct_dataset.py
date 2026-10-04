"""
tests/test_ifct_dataset.py
==========================

Sanity tests for ``data/ifct2017.json`` (Indian Food Composition Tables 2017,
Tables 1, 2, 3 and 5), built by ``scripts/build_ifct_dataset.py``.

The spot-check numbers below were read by eye from the book's table rows
(``pdftotext -table`` output, each row lined up under its column header). They
are typed in here on purpose and are not derived from the extractor, so a
column shift or unit slip in the parser shows up as a failure.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parents[1] / "data" / "ifct2017.json"


@pytest.fixture(scope="module")
def foods() -> list[dict]:
    return json.loads(DATA.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def by_code(foods) -> dict[str, dict]:
    return {f["code"]: f for f in foods}


# ---------------------------------------------------------------------------
# Shape
# ---------------------------------------------------------------------------

def test_at_least_500_foods(foods):
    assert len(foods) >= 500
    # The book's Tables 1-5 cover 528 foods in groups A-S (group T, edible
    # oils and fats, only appears in the fatty-acid table, Table 12).
    assert len(foods) == 528


def test_codes_unique_and_well_formed(foods):
    codes = [f["code"] for f in foods]
    assert len(codes) == len(set(codes))
    for c in codes:
        assert len(c) == 4 and c[0] in "ABCDEFGHIJKLMNOPQRS" and c[1:].isdigit(), c


def test_every_food_has_core_fields(foods):
    for f in foods:
        v = f["per_100g"]
        assert f["name"], f["code"]
        assert f["group"], f["code"]
        assert isinstance(f["regions"], int) and f["regions"] >= 1, f["code"]
        for k in ("protein_g", "fat_g", "energy_kj", "energy_kcal", "moisture_g"):
            assert isinstance(v[k], (int, float)), (f["code"], k)
        assert v["energy_kcal"] == round(v["energy_kj"] / 4.184, 1)


def test_carbohydrate_present_where_the_book_reports_it(foods):
    # IFCT reports available carbohydrate (and dietary fibre) only for plant
    # foods and milk products (groups A-L). Egg, meat, poultry and fish pages
    # have no carbohydrate column: those foods carry null + "not_reported".
    for f in foods:
        v = f["per_100g"]
        if f["code"][0] <= "L":
            assert isinstance(v["carbohydrate_g"], (int, float)), f["code"]
        else:
            assert v["carbohydrate_g"] is None
            assert "carbohydrate_g" in f["not_reported"]


def test_units_in_keys(foods):
    keys = set(foods[0]["per_100g"])
    # units as printed in the book's column headers
    for k in ("chromium_mg", "selenium_ug", "mercury_ug", "arsenic_ug", "biotin_ug",
              "folate_total_ug", "retinol_ug", "vitamin_k1_ug", "vitamin_e_mg",
              "calcium_mg", "iron_mg", "zinc_mg", "sodium_mg", "potassium_mg"):
        assert k in keys, k
    assert "chromium_ug" not in keys and "selenium_mg" not in keys
    for f in foods:
        assert set(f["per_100g"]) == keys
        assert set(f["not_reported"]) <= keys
        for k in f["not_reported"]:
            assert f["per_100g"][k] is None, (f["code"], k)


def test_values_are_plausible(foods):
    for f in foods:
        v = f["per_100g"]
        for k, x in v.items():
            assert x is None or x >= 0, (f["code"], k)
        for k in ("moisture_g", "protein_g", "fat_g", "carbohydrate_g", "fibre_total_g", "ash_g"):
            assert v[k] is None or v[k] <= 100, (f["code"], k)
        if v["fibre_total_g"] is not None:
            parts = (v["fibre_insoluble_g"] or 0) + (v["fibre_soluble_g"] or 0)
            assert abs(parts - v["fibre_total_g"]) <= 0.1, f["code"]


def test_proximate_principles_sum_to_about_100g_for_plant_foods(foods):
    # moisture + protein + ash + fat + fibre + carbohydrate. This only holds if
    # every Table 1 value landed in the right column.
    for f in foods:
        if f["code"][0] > "L":
            continue
        v = f["per_100g"]
        # milk's fibre cells are blank (below detectable limit) -> 0
        total = sum(v[k] or 0 for k in ("moisture_g", "protein_g", "ash_g", "fat_g",
                                        "fibre_total_g", "carbohydrate_g"))
        assert 97 <= total <= 103, (f["code"], total)


# ---------------------------------------------------------------------------
# Energy
# ---------------------------------------------------------------------------

def _atwater_kcal(v, fibre_key):
    return (4 * v["protein_g"] + 9 * v["fat_g"] + 4 * (v["carbohydrate_g"] or 0)
            + 2 * (v[fibre_key] or 0))


def test_energy_consistent_with_atwater(foods):
    """4P + 9F + 4C + 2*fibre within 15% for at least 90% of foods.

    IFCT computes energy with 17/37/17/8 kJ per g (protein/fat/available
    carbohydrate/fibre) but counts only *soluble* dietary fibre -- e.g. spinach
    (C033): 17*2.14 + 37*0.64 + 17*2.05 + 8*0.86 = 102 kJ, exactly as printed.
    Using total fibre instead overestimates low-energy, high-fibre vegetables by
    15-35% (85 foods), so the check uses soluble fibre. The foods outside 15%
    are book-side anomalies, pinned below so any new outlier is noticed.
    """
    outliers = set()
    for f in foods:
        v = f["per_100g"]
        calc = _atwater_kcal(v, "fibre_soluble_g")
        if abs(v["energy_kcal"] - calc) / calc > 0.15:
            outliers.add(f["code"])
    assert len(outliers) <= 0.10 * len(foods)
    # N001 chicken leg: 1605 kJ printed for 19.4 g protein / 12.6 g fat (~800
    # expected; looks like a typo). Q001/S007 crab, R003 octopus, S009 prawns:
    # energy includes carbohydrate the book does not list for shellfish.
    assert outliers == {"N001", "Q001", "R003", "S007", "S009"}


def test_energy_with_total_fibre_is_reported_not_forced(foods):
    within = sum(
        abs(f["per_100g"]["energy_kcal"] - _atwater_kcal(f["per_100g"], "fibre_total_g"))
        / _atwater_kcal(f["per_100g"], "fibre_total_g") <= 0.15
        for f in foods
    )
    # ~84%: see the docstring above for why total fibre is the wrong input.
    assert within >= 0.80 * len(foods)


# ---------------------------------------------------------------------------
# Spot checks: values read directly from the book's rows
# ---------------------------------------------------------------------------

SPOT = {
    # cereal -- Rice, raw, milled
    "A015": {"protein_g": 7.94, "fat_g": 0.52, "carbohydrate_g": 78.24, "energy_kj": 1491,
             "fibre_total_g": 2.81, "thiamine_mg": 0.05, "folate_total_ug": 9.32,
             "calcium_mg": 7.49, "iron_mg": 0.65, "potassium_mg": 108, "zinc_mg": 1.21},
    # pulse -- Green gram, dal
    "B010": {"protein_g": 23.88, "fat_g": 1.35, "carbohydrate_g": 52.59, "energy_kj": 1363,
             "thiamine_mg": 0.35, "folate_total_ug": 92.11, "vitamin_k1_ug": 8.30,
             "calcium_mg": 43.13, "iron_mg": 3.93, "potassium_mg": 1268, "selenium_ug": 50.14},
    # green leafy vegetable -- Spinach
    "C033": {"protein_g": 2.14, "fat_g": 0.64, "carbohydrate_g": 2.05, "energy_kj": 102,
             "fibre_soluble_g": 0.86, "vitamin_c_mg": 30.28, "folate_total_ug": 142,
             "vitamin_k1_ug": 325, "calcium_mg": 82.29, "iron_mg": 2.95,
             "potassium_mg": 625, "sodium_mg": 42.55},
    # milk -- Milk, whole, Cow (retinol / D3 come from the Table 3 footnote)
    "L002": {"protein_g": 3.26, "fat_g": 4.48, "carbohydrate_g": 4.94, "energy_kj": 305,
             "riboflavin_mg": 0.11, "vitamin_c_mg": 2.01, "retinol_ug": 58.25,
             "vitamin_d3_ug": 0.12, "calcium_mg": 118, "phosphorus_mg": 96.56,
             "potassium_mg": 115, "sodium_mg": 25.46},
    # egg -- Egg, poultry, whole, raw
    "M001": {"protein_g": 13.28, "fat_g": 9.15, "energy_kj": 564, "retinol_ug": 198,
             "vitamin_d3_ug": 0.84, "biotin_ug": 18.24, "folate_total_ug": 49.32,
             "vitamin_k2_ug": 14.61, "calcium_mg": 49.44, "iron_mg": 1.82,
             "selenium_ug": 40.44, "sodium_mg": 123},
    # poultry -- Chicken, poultry, breast, skinless
    "N003": {"protein_g": 21.81, "fat_g": 9.00, "energy_kj": 704, "niacin_mg": 8.06,
             "retinol_ug": 6.96, "vitamin_k2_ug": 27.80, "calcium_mg": 12.91, "iron_mg": 0.83,
             "potassium_mg": 295, "selenium_ug": 18.56, "zinc_mg": 0.78},
    # meat -- Goat, shoulder
    "O001": {"protein_g": 20.33, "fat_g": 11.94, "energy_kj": 787, "niacin_mg": 5.14,
             "retinol_ug": 7.57, "calcium_mg": 6.18, "iron_mg": 1.48, "zinc_mg": 4.19,
             "sodium_mg": 47.31, "arsenic_ug": 0.71, "mercury_ug": 0.25},
    # freshwater fish -- Rohu (thiamine cell blank = below detection limit)
    "S006": {"protein_g": 19.71, "fat_g": 2.39, "energy_kj": 428, "thiamine_mg": None,
             "riboflavin_mg": 0.04, "vitamin_d3_ug": 0.84, "vitamin_d3_25_hydroxy_ug": 0.17,
             "calcium_mg": 39.37, "iron_mg": 1.04, "selenium_ug": 51.50, "mercury_ug": 1.71},
    # marine fish -- Sardine
    "P071": {"protein_g": 17.91, "fat_g": 8.99, "energy_kj": 637, "retinol_ug": 12.66,
             "vitamin_d3_ug": 3.51, "folate_total_ug": 22.66, "calcium_mg": 42.26,
             "iron_mg": 0.83, "selenium_ug": 50.21, "sodium_mg": 38.49},
    # oilseed (no edible oils in Tables 1-5) -- Ground nut
    "H012": {"protein_g": 23.65, "fat_g": 39.63, "carbohydrate_g": 17.27, "energy_kj": 2176,
             "niacin_mg": 11.35, "tocopherol_alpha_mg": 4.26, "vitamin_e_mg": 4.28,
             "magnesium_mg": 197, "iron_mg": 3.44, "potassium_mg": 679},
    # fruit -- Peach. Its Table 3 row prints the name on the line above the code.
    "E050": {"protein_g": 0.86, "carbohydrate_g": 7.82, "energy_kj": 168, "vitamin_c_mg": 5.49,
             "vitamin_d2_ug": 2.41, "vitamin_k1_ug": 4.40, "calcium_mg": 6.98,
             "iron_mg": 0.35, "potassium_mg": 281},
    # Kiriyan: the Table 5 (Mg..Zn) row is glued to the page number "160"
    "P029": {"protein_g": 22.49, "energy_kj": 556, "calcium_mg": 19.42, "iron_mg": 1.00,
             "magnesium_mg": 31.98, "phosphorus_mg": 214, "potassium_mg": 277,
             "selenium_ug": 23.56, "sodium_mg": 35.88, "zinc_mg": 0.82},
    # Cabbage, violet: name wraps above the Table 1 code line
    "C016": {"protein_g": 1.39, "energy_kj": 97, "vitamin_c_mg": 43.49, "vitamin_k1_ug": 117,
             "calcium_mg": 48.00, "potassium_mg": 201},
}


@pytest.mark.parametrize("code", sorted(SPOT))
def test_spot_values(by_code, code):
    v = by_code[code]["per_100g"]
    for key, expected in SPOT[code].items():
        if expected is None:
            assert v[key] is None, (code, key)
        else:
            assert v[key] == pytest.approx(expected, abs=1e-9), (code, key, v[key])


def test_names_and_metadata(by_code):
    assert by_code["A002"]["name"] == "Amaranth seed, pale brown"  # wraps in the book
    assert by_code["A002"]["scientific_name"] == "Amaranthus cruentus"
    assert by_code["A015"]["group"] == "Cereals and Millets"
    assert by_code["C016"]["name"] == "Cabbage, violet"
    assert by_code["C016"]["scientific_name"] == "Brassica oleracea var. capitata f. rubra"
    assert by_code["E050"]["name"] == "Peach"
    assert by_code["L002"]["name"] == "Milk, whole, Cow"
    assert by_code["L002"]["scientific_name"] is None
    assert by_code["P092"]["name"] == "Eggs, Cat fish"
    assert by_code["S006"]["group"] == "Freshwater Fish and Shellfish"
    assert by_code["A001"]["regions"] == 1
    assert by_code["A002"]["regions"] == 6
    assert by_code["K001"]["regions"] == 10


def test_not_reported_distinguishes_missing_columns_from_below_detection(by_code):
    # Spinach: no retinol column on plant pages (provitamin A is in Table 4).
    assert "retinol_ug" in by_code["C033"]["not_reported"]
    # Rohu: thiamine column exists, the cell is blank -> below detectable limit.
    assert "thiamine_mg" not in by_code["S006"]["not_reported"]
    # Emu: biotin printed as "NA" (not analysed).
    assert "biotin_ug" in by_code["N012"]["not_reported"]
    # Goat: the meat pages of Table 2 have no vitamin C column.
    assert "vitamin_c_mg" in by_code["O001"]["not_reported"]
