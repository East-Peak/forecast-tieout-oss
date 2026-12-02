"""A tiny invented CRM folder in the Maven Analytics CSV shape (every name here is made up)."""

import csv
from pathlib import Path

PRODUCTS = [
    ("product", "series", "sales_price"),
    ("Widget Basic", "WGT", "500"),
    ("Widget Pro", "WGT", "4000"),
    ("Gadget One", "GDG", "1200"),
]
TEAMS = [
    ("sales_agent", "manager", "regional_office"),
    ("Ada Quill", "Rhea Stone", "East"),
    ("Bo Marlowe", "Rhea Stone", "East"),
    ("Cy Tarn", "Ivo Penn", "West"),
]
PIPELINE = list(
    csv.reader(
        """\
opportunity_id,sales_agent,product,account,deal_stage,engage_date,close_date,close_value
W1,Ada Quill,Widget Basic,Acme Pond,Won,2017-01-10,2017-02-15,450
W2,Bo Marlowe,WidgetPro,Brook Ltd,Won,2017-01-20,2017-03-20,3900
W3,Cy Tarn,Gadget One,Cedar Co,Won,2017-02-01,2017-05-10,1100
W4,Ada Quill,Widget Pro,Acme Pond,Won,2017-03-01,2017-06-30,4000
L1,Bo Marlowe,Gadget One,Brook Ltd,Lost,2017-01-05,2017-03-01,0
L2,Cy Tarn,Widget Basic,Cedar Co,Lost,2017-02-10,2017-06-01,0
E1,Ada Quill,Widget Pro,Dune Inc,Engaging,2017-02-20,,
E2,Cy Tarn,Gadget One,,Engaging,2017-03-05,,
E3,Bo Marlowe,Widget Basic,,Engaging,2017-07-02,,
P1,Ada Quill,Widget Basic,,Prospecting,,,
W5,Bo Marlowe,Gadget One,Brook Ltd,Won,2017-04-04,2017-07-15,1000
W6,Cy Tarn,Widget Pro,Cedar Co,Won,2017-07-01,2017-08-01,3800
""".splitlines()
    )
)


def _write(path: Path, rows) -> None:
    with path.open("w", newline="") as f:
        csv.writer(f).writerows(rows)


def write_dataset(folder: Path) -> Path:
    """Write the invented CSVs and return the folder."""
    folder.mkdir(parents=True, exist_ok=True)
    _write(folder / "products.csv", PRODUCTS)
    _write(folder / "sales_teams.csv", TEAMS)
    _write(folder / "sales_pipeline.csv", PIPELINE)
    return folder
