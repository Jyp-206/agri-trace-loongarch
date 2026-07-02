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


class QtLayerCaptureFlowTest(unittest.TestCase):
    def setUp(self):
        self.source = QT_SOURCE.read_text(encoding="utf-8")

    def test_layer_count_control_and_progress_prompt_exist(self):
        self.assertIn('QLabel *layerCountLabel = new QLabel("打包层数", this);', self.source)
        self.assertIn("QSpinBox *layerCountSpin = new QSpinBox(this);", self.source)
        self.assertIn("layerCountSpin->setRange(1, 9);", self.source)
        self.assertIn("captureButton->setText(nextLayerButtonText());", self.source)
        self.assertIn('QString("已拍 %1/%2 层")', self.source)

    def test_layer_count_uses_wide_left_right_step_buttons(self):
        self.assertIn('QPushButton *decreaseLayerCountButton = new QPushButton("-", this);', self.source)
        self.assertIn('QPushButton *increaseLayerCountButton = new QPushButton("+", this);', self.source)
        self.assertIn("layerCountSpin->setButtonSymbols(QAbstractSpinBox::NoButtons);", self.source)
        self.assertIn("layerCountStepButtons << decreaseLayerCountButton << increaseLayerCountButton;", self.source)
        self.assertIn("button->setFixedSize(42, 28);", self.source)
        self.assertIn("layerCountLayout->addWidget(decreaseLayerCountButton);", self.source)
        self.assertIn("layerCountLayout->addWidget(layerCountSpin);", self.source)
        self.assertIn("layerCountLayout->addWidget(increaseLayerCountButton);", self.source)
        self.assertIn("connect(decreaseLayerCountButton, &QPushButton::clicked", self.source)
        self.assertIn("connect(increaseLayerCountButton, &QPushButton::clicked", self.source)
        self.assertNotIn("layerCountSpin->setButtonSymbols(QAbstractSpinBox::PlusMinus);", self.source)

    def test_layer_capture_uses_ordered_paths_not_front_back_state(self):
        self.assertIn("QSharedPointer<QStringList> layerPhotoPaths", self.source)
        self.assertIn("QSharedPointer<QList<QLabel *> > layerPreviewLabels", self.source)
        self.assertIn('QString("layer_%1").arg(nextLayer, 2, 10, QChar(\'0\'))', self.source)
        self.assertIn("layerPhotoPaths->append(filePath);", self.source)
        self.assertIn("layerPhotoPaths->removeLast();", self.source)
        self.assertNotIn("WaitForFlip", self.source)
        self.assertNotIn("frontPhotoPath", self.source)
        self.assertNotIn("backPhotoPath", self.source)

    def test_upload_is_gated_until_every_configured_layer_is_captured(self):
        self.assertIn("layerPhotoPaths->size() == layerCountSpin->value()", self.source)
        self.assertIn('statusLabel->setText(QString("请先完成 %1 层拍照，当前已拍 %2 层")', self.source)
        self.assertIn("uploadPhotos(*layerPhotoPaths", self.source)
        self.assertIn('statusLabel->setText("正在上传分层照片...");', self.source)

    def test_upload_click_disables_button_to_prevent_duplicate_submit(self):
        upload_block = self.source.split("// 点击上传", 1)[1].split(
            "connect(completeButton", 1
        )[0]

        self.assertIn(
            'statusLabel->setText("正在上传分层照片...");\n        uploadButton->setEnabled(false);',
            upload_block,
        )
        self.assertIn(
            "if (!ok) {\n                updateLayerProgress();\n                return;\n            }",
            upload_block,
        )

    def test_upload_sends_selected_product_metadata_before_qr_generation(self):
        upload_block = self.source.split("// 点击上传", 1)[1].split(
            "connect(completeButton", 1
        )[0]
        upload_function = self.source.split("void mainscene::uploadPhotos", 1)[1]

        self.assertIn("selectedProductTagId", upload_block)
        self.assertIn("selectedProductKind", upload_block)
        self.assertIn('QHttpPart productTagPart;', upload_function)
        self.assertIn('name=\\"product_tag_id\\"', upload_function)
        self.assertIn('QHttpPart kindPart;', upload_function)
        self.assertIn('name=\\"kind\\"', upload_function)


if __name__ == "__main__":
    unittest.main()
