"""Wide Zap catalog builder (tools/build_catalog_zap.py) - offline: stub pages, no network, $0."""
import json
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "app"))
import build_catalog_zap as b  # noqa: E402
import live_prices  # noqa: E402


def spec_page(name, brand, props, low, stores, rating=None):
    d = {"@context": "https://schema.org/", "@type": "Product", "name": name, "brand": {"@type": "Brand", "name": brand},
         "image": "https://img.zap.co.il/pics/x.gif",
         "additionalProperty": [{"@type": "PropertyValue", "name": k, "value": v} for k, v in props.items()],
         "offers": {"@type": "AggregateOffer", "offerCount": str(stores), "lowPrice": f"{low:.2f}", "priceCurrency": "ILS"}}
    if rating:
        d["aggregateRating"] = {"ratingValue": str(rating[0]), "ratingCount": str(rating[1])}
    return f'<script type="application/ld&#x2B;json">{json.dumps(d, ensure_ascii=False)}</script>'


LAPTOP = spec_page("מחשב נייד Lenovo IdeaPad Slim 3 15IRH10 83K100KSIV", "Lenovo",
                   {"סוג מעבד": "Intel Core i7", "דגם מעבד": "13620H", "נפח זיכרון RAM": "GB&rlm; 16", "נפח אחסון": "1 TB",
                    "גודל מסך": "15.3 אינטש", "משקל": '1.6 ק"ג', "מערכת הפעלה": "ללא", "קצב רענון תצוגה": "60 Hz"}, 3080, 3, (4.5, 12))
FRIDGE = spec_page("מקרר  מקפיא תחתון Samsung RB34J3000BC  356 ליטר סמסונג", "Samsung",
                   {"נפח כללי": "356 ליטר", "שיטת הפשרה": "No Frost", "מיקום המקפיא": "מקפיא תחתון", "דירוג אנרגטי קודם": "B",
                    "רוחב": 'ס"מ 59.5'}, 2997, 5)
DISH = spec_page("מדיח כלים  רחב Bosch SMS2HAI12E בוש", "Bosch",
                 {"קיבולת": "13 מערכות כלים", "עוצמת רעש": "46 DB", "רוחב": '60 ס"מ', "התאמה למטבח": "רגיל",
                  "דירוג אנרגטי אירופאי": "A"}, 1939, 16)


class BuildCatalogZap(unittest.TestCase):
    def setUp(self):
        self._allowed = live_prices.allowed
        live_prices.allowed = lambda url: True

    def tearDown(self):
        live_prices.allowed = self._allowed

    def test_maps_hebrew_specs_to_shopiq_keys(self):
        m = b.to_model("laptop", "1", b.product(LAPTOP), "t")
        self.assertEqual(m["specs"], {"cpu": "Intel Core i7 13620H", "ram_gb": 16, "storage_gb": 1000, "screen_in": 15.3,
                                      "refresh_hz": 60, "weight_kg": 1.6, "os": "none"})
        self.assertEqual((m["brand"], m["model_code"], m["zap_min_price_ils"], m["zap_stores"], m["zap_rating"]),
                         ("Lenovo", "83K100KSIV", 3080, 3, 4.5))
        f = b.to_model("refrigerator", "2", b.product(FRIDGE), "t")
        self.assertEqual(f["specs"], {"capacity_l": 356, "width_cm": 59.5, "energy_class": "B", "no_frost": True, "freezer": "bottom"})
        self.assertNotIn("356", f["model"])
        d = b.to_model("dishwasher", "3", b.product(DISH), "t")
        self.assertEqual(d["specs"], {"width_cm": 60, "place_settings": 13, "noise_db": 46, "energy_class": "A", "built_in": False})

    def test_unknown_stays_unknown_and_unsold_or_other_category_is_left_out(self):
        bare = b.to_model("laptop", "4", b.product(spec_page("מחשב נייד HP 250 G10", "HP", {}, 1500, 2)), "t")
        self.assertEqual(bare["specs"], {})
        self.assertIsNone(b.to_model("laptop", "5", b.product(spec_page("מחשב נייד HP 250", "HP", {}, 1500, 0)), "t"))
        self.assertIsNone(b.to_model("laptop", "6", b.product(DISH), "t"))

    def test_build_merges_and_keeps_existing_ids(self):
        out = pathlib.Path(tempfile.mkdtemp()) / "cat.json"
        out.write_text(json.dumps({"models": [{"model_id": "r-keep-me", "category": "dishwasher", "brand": "Bosch",
                                               "zap_url": "https://www.zap.co.il/model.aspx?modelid=3", "specs": {"old_key": 1}}]}),
                       encoding="utf-8")
        pages = {"https://www.zap.co.il/models.aspx?sog=e-dishwasher": '<a href="/model.aspx?modelid=3"></a><a href="/model.aspx?modelid=9">',
                 "https://www.zap.co.il/compmodels.aspx?modelid=3": DISH,
                 "https://www.zap.co.il/compmodels.aspx?modelid=9": LAPTOP}          # an ad from another category
        res = b.build(["dishwasher"], pages=2, read=lambda u: pages.get(u, ""), out_path=out, log=lambda *a: None)
        self.assertEqual([m["model_id"] for m in res["models"]], ["r-keep-me"])
        self.assertEqual(res["models"][0]["specs"]["old_key"], 1)
        self.assertEqual(res["models"][0]["zap_min_price_ils"], 1939)


if __name__ == "__main__":
    unittest.main()
