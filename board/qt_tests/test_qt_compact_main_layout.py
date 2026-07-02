import unittest
from pathlib import Path


def qt_source_path(name: str) -> Path:
    root = Path(__file__).resolve().parents[1]
    for base in (root / "qt", root / "qt_client"):
        candidate = base / name
        if candidate.exists():
            return candidate
    return root / "qt" / name


QT_SOURCE = qt_source_path("mainscene.cpp")


class QtCompactMainLayoutTest(unittest.TestCase):
    def setUp(self):
        self.source = QT_SOURCE.read_text(encoding="utf-8")

    def test_nonessential_header_and_product_summary_rows_are_not_visible(self):
        self.assertNotIn("Loongson 2K0300", self.source)
        self.assertNotIn("mainLayout->addWidget(productLabel);", self.source)

    def test_main_scene_uses_compact_vertical_spacing(self):
        self.assertIn("mainLayout->setContentsMargins(6, 4, 6, 4);", self.source)
        self.assertIn("mainLayout->setSpacing(2);", self.source)
        self.assertIn("titleLabel->setFixedHeight(24);", self.source)
        self.assertIn("statusLabel->setFixedHeight(22);", self.source)
        self.assertIn("videoLabel->setFixedSize(500, 300);", self.source)

    def test_right_capture_controls_are_top_aligned_and_shorter(self):
        self.assertIn("contentLayout->setContentsMargins(0, 0, 0, 0);", self.source)
        self.assertIn("contentLayout->setAlignment(rightLayout, Qt::AlignTop);", self.source)
        self.assertIn("rightLayout->setContentsMargins(0, 0, 0, 0);", self.source)
        self.assertIn("rightLayout->setSpacing(2);", self.source)
        self.assertIn("button->setFixedHeight(24);", self.source)
        self.assertIn("layerPreviewPanel->setFixedSize(240, 108);", self.source)


if __name__ == "__main__":
    unittest.main()
