from pathlib import Path
import sys
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
from vendor_demo import example


class VendorExample(TestCase):
    def test_cards_only_reference_workflow(self):
        summary = example()
        self.assertEqual(summary["id"], "demo/blender")
        self.assertEqual(summary["primary_mode"], "cards_only")
        self.assertEqual(summary["card_id"], "gltf_export")
        self.assertEqual(summary["behavior"], "untested")
