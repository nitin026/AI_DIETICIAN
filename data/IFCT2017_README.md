# IFCT 2017 composition data (`ifct2017.json`)

## Source and citation

Longvah T, Ananthan R, Bhaskarachary K, Venkaiah K. *Indian Food Composition
Tables 2017*. National Institute of Nutrition, Indian Council of Medical
Research, Hyderabad, 2017.

The values are the book's. This file only restructures them as machine-readable data.

**Licence note:** the book PDF is © ICMR-NIN and is **not redistributed** in this
repository (`data/*.pdf` is gitignored). Anyone regenerating the dataset needs
their own copy. Credit the book whenever you show values from this file.

## What is included

528 foods (codes `A001`–`S010`, food groups A–S), each with values per 100 g
edible portion from:

| Book table | Keys |
|---|---|
| Table 1: Proximate principles and dietary fibre | `energy_kj` (as printed), `energy_kcal` (= kJ / 4.184, 1 dp), `moisture_g`, `protein_g`, `ash_g`, `fat_g`, `fibre_total_g`, `fibre_insoluble_g`, `fibre_soluble_g`, `carbohydrate_g` (available carbohydrate) |
| Table 2: Water-soluble vitamins | `thiamine_mg`, `riboflavin_mg`, `niacin_mg`, `pantothenic_acid_mg`, `vitamin_b6_mg`, `biotin_ug`, `folate_total_ug`, `vitamin_c_mg` |
| Table 3: Fat-soluble vitamins | `vitamin_d2_ug`, `retinol_ug`, `vitamin_d3_ug`, `vitamin_d3_25_hydroxy_ug`, `tocopherol_{alpha,beta,gamma,delta}_mg`, `tocotrienol_{alpha,beta,gamma,delta}_mg`, `vitamin_e_mg` (α-tocopherol equivalents), `vitamin_k1_ug`, `vitamin_k2_ug` |
| Table 5: Minerals and trace elements | `aluminium_mg`, `arsenic_ug`, `cadmium_mg`, `calcium_mg`, `chromium_mg`, `cobalt_mg`, `copper_mg`, `iron_mg`, `lead_mg`, `lithium_mg`, `magnesium_mg`, `manganese_mg`, `mercury_ug`, `molybdenum_mg`, `nickel_mg`, `phosphorus_mg`, `potassium_mg`, `selenium_ug`, `sodium_mg`, `zinc_mg` |

Each key ends in the unit printed in the book's column header. Note that
**chromium is in mg** in IFCT 2017, while arsenic, mercury and selenium are in µg.

Record shape:

```json
{"code": "C033", "name": "Spinach", "scientific_name": "Spinacia oleracea",
 "group": "Green Leafy Vegetables", "regions": 6,
 "per_100g": {"energy_kcal": 24.4, "energy_kj": 102.0, "protein_g": 2.14, "...": "..."},
 "not_reported": ["retinol_ug", "vitamin_d3_ug", "vitamin_d3_25_hydroxy_ug", "vitamin_k2_ug"]}
```

* `regions`: the book's "No. of Regions" column, i.e. how many of India's six
  sampling regions the food was sampled in. The book prints 10 for Toddy (K001).
* Values are the **mean** only. The book prints `mean±SD`, and the SD is dropped.
* **What `null` means.** The book says "all blank space in the table represent
  below detectable limit". A `null` whose key is **not** in `not_reported` is
  such a blank cell, so treat it as ≈ 0. A key that **is** in `not_reported` was
  not measured: either that food's table page has no such column, or the cell
  is printed as "NA" (not analysed). For example:
  * Egg, meat, poultry and fish pages have no carbohydrate, dietary-fibre or
    vitamin C columns.
  * Plant pages have no retinol, vitamin D3 or K2 columns. Provitamin-A
    carotenoids are in Table 4, which is not included here.
  * Animal pages have no vitamin D2 or K1 columns.
  * Fish pages have no biotin column, and N012–N019 print biotin as "NA".

## Regenerating

```bash
pdftotext -table -enc UTF-8 data/IFCT2017.pdf /tmp/ifct_table.txt   # xpdf 4.x pdftotext
python scripts/build_ifct_dataset.py /tmp/ifct_table.txt --report
# or let the script call pdftotext itself:
python scripts/build_ifct_dataset.py --pdf data/IFCT2017.pdf --pdftotext /path/to/pdftotext --report
pytest tests/test_ifct_dataset.py
```

Use `-table` mode. `-layout` text misaligns food names and value rows on many
pages. The extractor assigns each value to a column by its character position
under the INFOODS tagname header row (`WATER PROTCNT …`, `THIA RIBF …`,
`AL AS CD …`), not by counting tokens. It checks the unit row printed on every
table page against the expected units and stops on any mismatch. Every value
in the 2017 PDF starts in exactly the same character column as its header,
except the two noted below.

## Known gaps and parse caveats

* **No edible oils.** Group T (edible oils and fats, T001–T014) appears only in
  Table 12 (fatty-acid profile), so it is not in this dataset.
* **Not included:** Table 4 (carotenoids, i.e. plant vitamin A), Tables 6–12
  (sugars, fatty acids, amino acids, organic acids, polyphenols, etc.), and
  vitamin B12, which IFCT 2017 does not report.
* **Milk (L001–L004):** retinol, vitamin D3 and 25-OH-D3 are taken from a
  Table 3 footnote. They are not printed in the table body.
* **Off-column values:** the K1 values for H021 (Walnut, 84.92 µg) and K002
  (Coconut water, 2.69 µg) are printed 14 characters away from the K1 header.
  They were assigned to K1 because K1 is the only free column to their right.
  Check them against the PDF before relying on them.
* **Name fixes:** P092 is printed with a stray glyph ("Z.Eggs"/"EZ.ggs") and is
  stored as "Eggs, Cat fish". D075 is printed "hybrid ((Solanum …" and the
  double bracket is removed. Names and scientific names come from Table 1. The
  other tables sometimes differ slightly (e.g. D076 "Solanum lycopersicum" vs
  "Lycopersicon esculentum"; L003 "Panner").
* **Book inconsistencies kept as printed:**
  * E063 (Strawberry) has n = 6 in Table 1 but n = 1 in Table 2.
  * N001 (Chicken leg) energy is 1605 kJ, about 2× what its protein and fat
    imply. This looks like a typo for ~805.
  * "Capsicum annum" and other spellings are left as printed.
* **Energy:** IFCT computes energy with 17/37/17/8 kJ per g for protein, fat,
  available carbohydrate and fibre, but counts **soluble** fibre only. Using
  4/9/4/2 kcal with soluble fibre, 523 of 528 foods fall within 15% of the
  printed energy. The outliers are N001 (above) and shellfish Q001, R003, S007
  and S009, for which the book lists no carbohydrate. Using total fibre instead
  leaves 85 high-fibre vegetables, fruits and spices outside 15%.
