import csv
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
STREET = "98765 PRIVACY FIXTURE ROAD"
DETAIL = "electricians/spring/example-contractor-" + hashlib.md5(
    f"EXAMPLE CONTRACTOR::SPRING::{STREET}".encode()
).hexdigest()[:6] + "/index.html"


def listing(name, street, number, license_class, phone):
    license_row = {"n": number, "class": license_class, "exp": "2099-12-31"}
    return dict(name=name, name_norm=name.upper(), line1=street, city="SPRING", zip="12345",
                county="HARRIS", phone=phone, classes=[license_class], lics=[license_row], latlon="")


class AddressPrivacyTest(unittest.TestCase):
    def test_city_rollup_metadata_and_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for dirname in ("scripts", "config", "data/clean"):
                (root / dirname).mkdir(parents=True)
            for path in ("scripts/build_site.py", "config/state.json"):
                shutil.copy2(REPO / path, root / path)
            protected = listing("Example Contractor", STREET, "40542", "Electrical Contractor", "2025550100")
            different_class = listing("Other Master", "22222 CONTROL ROAD", "40542", "Master Electrician", "2025550101")
            different_number = listing("Other Contractor", "33333 CONTROL ROAD", "40543", "Electrical Contractor", "2025550102")

            def build(rows):
                clean = root / "data/clean"
                with (clean / "businesses.csv").open("w", newline="") as f:
                    writer = csv.DictWriter(f, fieldnames=protected.keys())
                    writer.writeheader()
                    writer.writerows(rows)
                (clean / "coverage_report.json").write_text(json.dumps({
                    "as_of": "2026-12-21", "cities": 1,
                    "stats": {"rows_read": len(rows), "dropped_no_city": 0},
                }))
                result = subprocess.run([sys.executable, str(root / "scripts/build_site.py")],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                return root / "site/dist"

            def verify_detail(dist):
                page = (dist / DETAIL).read_text()
                for kept in ("Spring, TX", "Example Contractor", "tel:2025550100", "license #40542"):
                    self.assertIn(kept, page)
                for hidden in ("98765", "12345", "google.com/maps", "streetAddress", "postalCode"):
                    self.assertNotIn(hidden, page)
                ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', page)[1])
                self.assertEqual(ld["address"]["addressLocality"], "Spring")
                self.assertEqual(ld["address"]["addressRegion"], "TX")
                self.assertIn(DETAIL.removesuffix("index.html"), (dist / "sitemap.xml").read_text())
                for output in dist.rglob("*"):
                    if output.is_file():
                        self.assertNotIn(b"PRIVACY FIXTURE ROAD", output.read_bytes(), output.name)

            dist = build([protected, different_class, different_number])
            verify_detail(dist)
            city = (dist / "electricians/spring/index.html").read_text()
            protected_row = next(line for line in city.splitlines() if "Example Contractor</a>" in line)
            self.assertIn("Spring, TX", protected_row)
            self.assertIn("(202) 555-0100", protected_row)
            self.assertNotIn("google.com/maps", protected_row)
            self.assertIn("22222 CONTROL ROAD", city)
            self.assertIn("33333 CONTROL ROAD", city)

            # Another refresh with a small-city rollup instead of a city index.
            dist = build([protected, different_class])
            verify_detail(dist)
            county = (dist / "county/harris/index.html").read_text()
            self.assertIn("Spring, TX · (202) 555-0100 · EC #40542", county)
            self.assertIn("22222 CONTROL ROAD", county)
            self.assertFalse((dist / "electricians/spring/index.html").exists())
