"""kirimasim #471: location records must agree with an error-free simulation."""

from kirimasim_unr.coverage import successful_rerun
from support import ScanCase

RESULT = "runs/example/idle-result.json"


class Locations(ScanCase):
    def test_clean_and_legacy_results(self):
        for name, extra in (("legacy", {}), ("clean", {"error_places": []})):
            self.tree.edit(RESULT, lambda doc: doc.update(extra))
            self.assertTrue(successful_rerun(self.tree.read(RESULT), 0))
            self.assertEqual(self.scan(name).code, 0)

    def test_contradiction_or_unreadable_locations(self):
        for places in ([{"kind": "error", "count": 1}], {}, 0, None):
            with self.subTest(places=places):
                self.tree.edit(RESULT, lambda doc: doc.update(error_places=places))
                self.assertFalse(successful_rerun(self.tree.read(RESULT), 0))
                self.assert_rejected(self.scan(), 2, "error_places")
