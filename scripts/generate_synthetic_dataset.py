"""Generate a deterministic, clearly labeled synthetic 3-stage carpet-mill dataset.

NOTE: All generated records are synthetic (``data_owner=synthetic``, ``verified=false``,
``SYN-*`` codes) for software verification, optimization testing, and demo/training only.
They must NEVER be presented as real factory measurements.
"""

from __future__ import annotations

import argparse
import csv
import random
import sys
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import openpyxl

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from carpet_planner.integrations.demo_csv_loader import _REQUIRED_HEADERS
from carpet_planner.integrations.discovery_workbook import (
    WORKBOOK_SHEET_TO_CSV,
    export_discovery_workbook,
)
from carpet_planner.integrations.import_validator import (
    TEMPLATE_COLUMNS,
    ImportEntityType,
)

_SITE_CODE = "SYN_LAB_01"
_TIMEZONE = ZoneInfo("Europe/Istanbul")
_SEED = 20261217

_PRODUCTS: tuple[tuple[str, str, str, str, str], ...] = (
    ("SYN-KLASIK-BEJ", "KLASIK", "BEJ", "m2", "Sentetik Klasik Halı Bej"),
    ("SYN-KLASIK-BORDO", "KLASIK", "BORDO", "m2", "Sentetik Klasik Halı Bordo"),
    ("SYN-KLASIK-LACIVERT", "KLASIK", "LACIVERT", "m2", "Sentetik Klasik Halı Lacivert"),
    ("SYN-MODERN-GRI", "MODERN", "GRI", "m2", "Sentetik Modern Halı Gri"),
    ("SYN-MODERN-ANTRASIT", "MODERN", "ANTRASIT", "m2", "Sentetik Modern Halı Antrasit"),
    ("SYN-MODERN-BEJ", "MODERN", "BEJ", "m2", "Sentetik Modern Halı Bej"),
    ("SYN-SHAGGY-KREM", "SHAGGY", "KREM", "m2", "Sentetik Shaggy Halı Krem"),
    ("SYN-SHAGGY-GRI", "SHAGGY", "GRI", "m2", "Sentetik Shaggy Halı Gri"),
    ("SYN-SHAGGY-VIZON", "SHAGGY", "VIZON", "m2", "Sentetik Shaggy Halı Vizon"),
    ("SYN-AKRILIK-BEJ", "AKRILIK", "BEJ", "m2", "Sentetik Akrilik Halı Bej"),
    ("SYN-AKRILIK-KREM", "AKRILIK", "KREM", "m2", "Sentetik Akrilik Halı Krem"),
    ("SYN-AKRILIK-ANTRASIT", "AKRILIK", "ANTRASIT", "m2", "Sentetik Akrilik Halı Antrasit"),
)

_LOOM_SPECS: tuple[tuple[str, dict[str, int]], ...] = (
    ("WL01", {"KLASIK": 46, "MODERN": 56, "AKRILIK": 52}),
    ("WL02", {"KLASIK": 46, "MODERN": 56, "AKRILIK": 52}),
    ("WL03", {"KLASIK": 48, "MODERN": 58, "SHAGGY": 36, "AKRILIK": 54}),
    ("WL04", {"KLASIK": 48, "MODERN": 58, "SHAGGY": 36, "AKRILIK": 54}),
    ("WL05", {"MODERN": 64, "AKRILIK": 60}),
    ("WL06", {"MODERN": 64, "AKRILIK": 60}),
)

_COAT_MACHINES: tuple[tuple[str, int], ...] = (("CT01", 150), ("CT02", 160))
_FINISH_MACHINES: tuple[tuple[str, int], ...] = (("FN01", 180), ("FN02", 190))

_LOOM_SHIFTS: tuple[tuple[str, str, str], ...] = (
    ("Gece", "00:00", "08:00"),
    ("Gunduz", "08:00", "16:00"),
    ("Aksam", "16:00", "00:00"),
)
_DAY_TWO_SHIFTS: tuple[tuple[str, str, str], ...] = (
    ("Gunduz", "08:00", "16:00"),
    ("Aksam", "16:00", "00:00"),
)

_CUSTOMERS = (
    "Sentetik Musteri A",
    "Sentetik Musteri B",
    "Sentetik Musteri C",
    "Sentetik Musteri D",
    "Sentetik Musteri E",
    "Sentetik Musteri F",
)


def _write_csv(path: Path, headers: Sequence[str], rows: Sequence[Sequence[object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(list(headers))
        for row in rows:
            writer.writerow(list(row))


def generate_synthetic_dataset(
    out_dir: Path,
    *,
    data_dictionary_path: Path,
) -> dict[str, int]:
    """Generate synthetic 3-stage CSVs, filled .xlsx workbook, and Pilot ImportWizard CSVs."""
    rng = random.Random(_SEED)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. products.csv
    product_rows: list[list[object]] = [
        [code, pattern, color, uom] for code, pattern, color, uom, _ in _PRODUCTS
    ]

    # 2. machine-capabilities.csv
    cap_rows: list[list[object]] = []
    loom_compat_products: dict[str, list[tuple[str, str, str]]] = {}
    for machine_code, pattern_rates in _LOOM_SPECS:
        compat: list[tuple[str, str, str]] = []
        for prod_code, pattern, color, uom, _ in _PRODUCTS:
            if pattern in pattern_rates:
                cap_rows.append(
                    [
                        _SITE_CODE,
                        machine_code,
                        "DOKUMA",
                        "WEAVE",
                        prod_code,
                        pattern_rates[pattern],
                        uom,
                        25,
                        "synthetic",
                        "false",
                    ]
                )
                compat.append((prod_code, pattern, color))
        loom_compat_products[machine_code] = compat

    for machine_code, rate in _COAT_MACHINES:
        for prod_code, _, _, uom, _ in _PRODUCTS:
            cap_rows.append(
                [
                    _SITE_CODE,
                    machine_code,
                    "APRE",
                    "COAT",
                    prod_code,
                    rate,
                    uom,
                    20,
                    "synthetic",
                    "false",
                ]
            )

    for machine_code, rate in _FINISH_MACHINES:
        for prod_code, _, _, uom, _ in _PRODUCTS:
            cap_rows.append(
                [
                    _SITE_CODE,
                    machine_code,
                    "BITIRME",
                    "FINISH",
                    prod_code,
                    rate,
                    uom,
                    15,
                    "synthetic",
                    "false",
                ]
            )

    # 3. product-routing.csv (3 stages: WEAVE -> COAT + 60m wait -> FINISH)
    routing_rows: list[list[object]] = []
    for prod_code, _, _, _, _ in _PRODUCTS:
        routing_rows.append([prod_code, 1, "WEAVE", "DOKUMA", 25, 0, "false"])
        routing_rows.append([prod_code, 2, "COAT", "APRE", 20, 60, "false"])
        routing_rows.append([prod_code, 3, "FINISH", "BITIRME", 15, 0, "false"])

    # 4. setup-transitions.csv (complete matrix for every loom)
    transition_rows: list[list[object]] = []
    for machine_code, _ in _LOOM_SPECS:
        compat = loom_compat_products[machine_code]
        for _, from_pat, from_col in compat:
            from_key = f"{from_pat}-{from_col}"
            for _, to_pat, to_col in compat:
                to_key = f"{to_pat}-{to_col}"
                if from_key == to_key:
                    minutes = 10
                elif from_pat == to_pat:
                    minutes = 55
                else:
                    minutes = 165
                transition_rows.append([machine_code, from_key, to_key, minutes, "false"])

    # 5. shifts.csv (Mon..Sat = 1..6)
    shift_rows: list[list[object]] = []
    for machine_code, _ in _LOOM_SPECS:
        for weekday in range(1, 7):
            for shift_name, start_t, end_t in _LOOM_SHIFTS:
                shift_rows.append([machine_code, shift_name, weekday, start_t, end_t])

    for machine_code, _ in (*_COAT_MACHINES, *_FINISH_MACHINES):
        for weekday in range(1, 7):
            for shift_name, start_t, end_t in _DAY_TWO_SHIFTS:
                shift_rows.append([machine_code, shift_name, weekday, start_t, end_t])

    # 6. sample-orders.csv (30 deterministic orders)
    base_due = datetime(2026, 12, 22, 17, 0, tzinfo=_TIMEZONE)
    order_rows: list[list[object]] = []
    import_order_rows: list[list[object]] = []
    product_cycle = [_PRODUCTS[(i * 5) % len(_PRODUCTS)] for i in range(30)]
    rng.shuffle(product_cycle)

    for idx in range(30):
        order_no = f"SYN-ORD-{idx + 1:03d}"
        prod_code, _, _, uom, _ = product_cycle[idx]
        quantity = rng.randrange(120, 500, 20)
        due_day_offset = (idx * 9) // 29
        due_at = (base_due + timedelta(days=due_day_offset)).isoformat()
        priority = (idx % 5) + 1
        order_rows.append([order_no, _SITE_CODE, prod_code, quantity, uom, due_at, priority])
        import_order_rows.append(
            [
                order_no,
                _CUSTOMERS[idx % len(_CUSTOMERS)],
                prod_code,
                quantity,
                uom,
                "2026-12-20",
                due_at,
                priority,
            ]
        )

    # 7. downtime.csv (3 synthetic maintenance/breakdown windows)
    downtime_rows: list[list[object]] = [
        [
            "WL03",
            "breakdown",
            "2026-12-22T10:00:00+03:00",
            "2026-12-22T16:00:00+03:00",
            "Sentetik ariza senaryosu: ana motor rulman degisimi",
        ],
        [
            "CT01",
            "planned_maintenance",
            "2026-12-24T08:00:00+03:00",
            "2026-12-24T11:00:00+03:00",
            "Sentetik planli bakim: kurutma firini kalibrasyonu",
        ],
        [
            "WL01",
            "planned_maintenance",
            "2026-12-26T12:00:00+03:00",
            "2026-12-26T14:00:00+03:00",
            "Sentetik planli bakim: tarak ve gergi kontrolu",
        ],
    ]

    csv_payloads: dict[str, Sequence[Sequence[object]]] = {
        "products.csv": product_rows,
        "machine-capabilities.csv": cap_rows,
        "product-routing.csv": routing_rows,
        "setup-transitions.csv": transition_rows,
        "shifts.csv": shift_rows,
        "sample-orders.csv": order_rows,
        "downtime.csv": downtime_rows,
    }
    for csv_name, rows in csv_payloads.items():
        _write_csv(out_dir / csv_name, _REQUIRED_HEADERS[csv_name], rows)

    # 8. Filled synthetic Excel workbook using the Phase 1 template schema
    workbook_path = out_dir / "synthetic-factory-discovery-workbook.xlsx"
    export_discovery_workbook(workbook_path, data_dictionary_path=data_dictionary_path)
    wb = openpyxl.load_workbook(workbook_path)
    try:
        for sheet_name, csv_name in WORKBOOK_SHEET_TO_CSV:
            ws = wb[sheet_name]
            for row in csv_payloads[csv_name]:
                ws.append(list(row))
        wb.save(workbook_path)
    finally:
        wb.close()

    # 9. Pilot UI ImportWizard CSVs
    import_dir = out_dir / "import_wizard"
    import_products_rows = [
        [code, desc, uom, pattern, color, 2000, 3000]
        for code, pattern, color, uom, desc in _PRODUCTS
    ]
    import_machines_rows: list[list[object]] = []
    for machine_code, pattern_rates in _LOOM_SPECS:
        avg_rate = round(sum(pattern_rates.values()) / len(pattern_rates), 2)
        import_machines_rows.append(
            [machine_code, f"Sentetik Dokuma Tezgahi {machine_code}", "DOKUMA", avg_rate, "m2", "available"]
        )
    for machine_code, rate in _COAT_MACHINES:
        import_machines_rows.append(
            [machine_code, f"Sentetik Apre Hatti {machine_code}", "APRE", rate, "m2", "available"]
        )
    for machine_code, rate in _FINISH_MACHINES:
        import_machines_rows.append(
            [machine_code, f"Sentetik Bitirme Hatti {machine_code}", "BITIRME", rate, "m2", "available"]
        )

    _write_csv(
        import_dir / "products-import.csv",
        TEMPLATE_COLUMNS[ImportEntityType.PRODUCTS],
        import_products_rows,
    )
    _write_csv(
        import_dir / "machines-import.csv",
        TEMPLATE_COLUMNS[ImportEntityType.MACHINES],
        import_machines_rows,
    )
    _write_csv(
        import_dir / "orders-import.csv",
        TEMPLATE_COLUMNS[ImportEntityType.ORDERS],
        import_order_rows,
    )

    readme_text = (
        "# Sentetik 3 Aşamalı Pilot Laboratuvar Veri Seti (`SYN_LAB_01`)\n\n"
        "> [!WARNING]\n"
        "> Bu klasördeki tüm kayıtlar **tamamen sentetiktir** (`data_owner=synthetic`, `verified=false`, `SYN-*` kodları).\n"
        "> Yazılım, optimizasyon, Excel çalışma kitabı ve Pilot UI içe aktarma testi içindir; **gerçek fabrika ölçümü veya KPI kanıtı değildir**.\n\n"
        "## Kapsam Özeti\n"
        f"- **Ürünler (`products.csv`)**: {len(product_rows)} ürün (4 aile × 3 renk, `m2`)\n"
        f"- **Makineler (`machine-capabilities.csv`)**: 10 makine (6 dokuma `WL01`–`WL06`, 2 apre `CT01`–`CT02`, 2 bitirme `FN01`–`FN02` — {len(cap_rows)} yetkinlik satırı)\n"
        f"- **Rotalar (`product-routing.csv`)**: {len(routing_rows)} satır (3 aşamalı `WEAVE -> COAT (60 dk bekleme) -> FINISH`)\n"
        f"- **Geçiş Matrisi (`setup-transitions.csv`)**: {len(transition_rows)} satır (dokuma tezgahları için tam matris)\n"
        f"- **Vardiyalar (`shifts.csv`)**: {len(shift_rows)} satır (Pazartesi–Cumartesi)\n"
        f"- **Siparişler (`sample-orders.csv`)**: {len(order_rows)} açık sipariş (`120–480 m²`)\n"
        f"- **Duruşlar (`downtime.csv`)**: {len(downtime_rows)} sentetik arıza/bakım olayı\n\n"
        "## Doğrulama Komutları\n"
        "```powershell\n"
        "# 1. Doğrudan CSV setini denetle (sentetik/verified=false olduğu için Faz 1 kapısından dürüstçe KALIR):\n"
        ".\\.venv\\Scripts\\python.exe scripts/audit_factory_data.py --data-dir data/synthetic_pilot\n\n"
        "# 2. Doldurulmuş Excel çalışma kitabını çıkar ve denetle:\n"
        ".\\.venv\\Scripts\\python.exe scripts/discovery_workbook.py extract-and-audit `\n"
        "  --workbook data/synthetic_pilot/synthetic-factory-discovery-workbook.xlsx `\n"
        "  --out-dir data/real/syn_lab_check\n"
        "```\n\n"
        "## Pilot UI İçe Aktarma Sihirbazı (`import_wizard/`)\n"
        "Pilot web arayüzündeki `Excel / CSV Veri İçe Aktarma Sihirbazı` içinde sırasıyla şu dosyaları yükleyebilirsiniz:\n"
        "1. `import_wizard/products-import.csv` (`Ürünler`)\n"
        "2. `import_wizard/machines-import.csv` (`Makineler`)\n"
        "3. `import_wizard/orders-import.csv` (`Siparişler`)\n"
    )
    (out_dir / "README.md").write_text(readme_text, encoding="utf-8")

    return {csv_name: len(rows) for csv_name, rows in csv_payloads.items()}


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate deterministic synthetic 3-stage carpet-mill dataset."
    )
    parser.add_argument(
        "--out-dir",
        default="data/synthetic_pilot",
        help="Target directory for synthetic dataset outputs.",
    )
    parser.add_argument(
        "--data-dictionary",
        default="docs/discovery/data-dictionary.csv",
        help="Path to docs/discovery/data-dictionary.csv.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    counts = generate_synthetic_dataset(
        Path(args.out_dir),
        data_dictionary_path=Path(args.data_dictionary),
    )
    print(f"Generated synthetic dataset in {Path(args.out_dir).as_posix()}: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
