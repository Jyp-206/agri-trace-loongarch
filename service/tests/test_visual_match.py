import unittest

from laptop_traceability.visual_match import match_product


class VisualMatchTest(unittest.TestCase):
    def test_red_image_prefers_red_active_product(self):
        products = [
            {
                "product_tag_id": "fuji_apple_yantai_a",
                "fruit_kind": "苹果",
                "visual_profile": {
                    "dominant_color": "red",
                    "kind_aliases": ["apple", "苹果", "红富士"],
                },
            },
            {
                "product_tag_id": "orange_gannan_c",
                "fruit_kind": "橙子",
                "visual_profile": {
                    "dominant_color": "orange",
                    "kind_aliases": ["orange", "橙子", "脐橙"],
                },
            },
        ]

        result = match_product([b"red red apple photo bytes"], products)

        self.assertEqual(result["suggested_product_tag_id"], "fuji_apple_yantai_a")
        self.assertGreaterEqual(result["confidence"], 0.8)
        self.assertFalse(result["requires_operator_confirmation"])

    def test_unclear_image_requires_confirmation(self):
        products = [
            {
                "product_tag_id": "fuji_apple_yantai_a",
                "visual_profile": {"dominant_color": "red"},
            },
            {
                "product_tag_id": "pear_zhaoxian_b",
                "visual_profile": {"dominant_color": "yellow"},
            },
        ]

        result = match_product([b"box shadow neutral"], products)

        self.assertEqual(result["method"], "batch_constrained_visual_match")
        self.assertTrue(result["requires_operator_confirmation"])
        self.assertLess(result["confidence"], 0.8)

    def test_no_candidates_returns_empty_result(self):
        result = match_product([b"red apple"], [])

        self.assertEqual(result["suggested_product_tag_id"], "")
        self.assertEqual(result["confidence"], 0.0)
        self.assertTrue(result["requires_operator_confirmation"])


if __name__ == "__main__":
    unittest.main()
