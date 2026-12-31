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


class ClaimPrivacyTest(unittest.TestCase):
    def test_claim_overlay_and_ranking_in_city_and_county(self):
        payload = json.loads((REPO / "data/overlays/always-bright-electric-llc-e95e88.json").read_text())
        self.assertEqual(payload["slug"], "always-bright-electric-llc-e95e88")
        self.assertTrue(payload["claimed"])
        self.assertNotIn("email", payload)
        claim = listing("Claim Fixture", "44444 CLAIM FIXTURE ROAD", "37856", "Electrical Contractor", "2025550103")
        prior = listing("Prior Privacy", STREET, "40542", "Electrical Contractor", "2025550100")
        other = listing("Other Contractor", "33333 CONTROL ROAD", "40543", "Electrical Contractor", "2025550102")
        slug = "claim-fixture-" + hashlib.md5(
            f'{claim["name_norm"]}::{claim["city"]}::{claim["line1"]}'.encode()
        ).hexdigest()[:6]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for dirname in ("scripts", "config", "data/clean", "data/overlays"):
                (root / dirname).mkdir(parents=True)
            for path in ("scripts/build_site.py", "config/state.json"):
                shutil.copy2(REPO / path, root / path)
            clean = root / "data/clean"
            def build(rows):
                with (clean / "businesses.csv").open("w", newline="") as f:
                    writer = csv.DictWriter(f, fieldnames=claim.keys())
                    writer.writeheader()
                    writer.writerows(rows)
                (clean / "coverage_report.json").write_text(json.dumps({
                    "as_of": "2026-12-30", "cities": 1,
                    "stats": {"rows_read": len(rows), "dropped_no_city": 0},
                }))
                run = subprocess.run([sys.executable, str(root / "scripts/build_site.py")],
                                     capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stderr)
                return root / "site/dist"
            def city_order(dist):
                city = (dist / "electricians/spring/index.html").read_text()
                return json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', city)[1])["itemListElement"]
            dist = build([claim, prior, other])
            baseline = city_order(dist)
            overlay = dict(payload, slug=slug)
            (root / "data/overlays/claim-fixture.json").write_text(json.dumps(overlay))
            dist = build([claim, prior, other])
            self.assertEqual(baseline, city_order(dist))
            def check(dist):
                detail = (dist / f"electricians/spring/{slug}/index.html").read_text()
                for field in ("Verified claim on file", payload["description"], payload["hours"],
                              payload["website"], *payload["services"],
                              "Spring, TX", "license #37856", "tel:2025550103"):
                    self.assertIn(field, detail)
                for hidden in ("44444", "12345", "google.com/maps", "streetAddress", "postalCode"):
                    self.assertNotIn(hidden, detail)
                ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', detail)[1])
                self.assertEqual(ld["address"]["addressLocality"], "Spring")
                self.assertEqual(ld["address"]["addressRegion"], "TX")
                for file in dist.rglob("*"):
                    if file.is_file():
                        data = file.read_bytes()
                        self.assertNotIn(b"CLAIM FIXTURE ROAD", data, file.name)
                        self.assertNotIn(b"PRIVACY FIXTURE ROAD", data, file.name)
            check(dist)
            city = (dist / "electricians/spring/index.html").read_text()
            row = next(line for line in city.splitlines() if "Claim Fixture</a>" in line)
            self.assertIn("Spring, TX", row)
            self.assertNotIn("google.com/maps", row)
            self.assertIn("33333 CONTROL ROAD", city)
            dist = build([claim, prior])
            check(dist)
            county = (dist / "county/harris/index.html").read_text()
            self.assertIn("Spring, TX · (202) 555-0103 · EC #37856", county)
            self.assertIn("Spring, TX · (202) 555-0100 · EC #40542", county)
