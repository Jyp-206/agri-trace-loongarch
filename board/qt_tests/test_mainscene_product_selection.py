from pathlib import Path
import unittest


def qt_source_path(name: str) -> Path:
    root = Path(__file__).resolve().parents[1]
    for base in (root / "qt", root / "qt_client"):
        candidate = base / name
        if candidate.exists():
            return candidate
    return root / "qt" / name


class MainSceneProductSelectionStaticTest(unittest.TestCase):
    def setUp(self):
        self.source = qt_source_path("mainscene.cpp").read_text(encoding="utf-8")

    def test_main_scene_has_operator_product_selection_controls(self):
        self.assertIn("#include <QComboBox>", self.source)
        self.assertIn("#include <QCheckBox>", self.source)
        self.assertIn("QComboBox *productSelector", self.source)
        self.assertIn("QComboBox *batchSelector", self.source)
        self.assertIn("QCheckBox *productConfirmCheck", self.source)
        self.assertIn(
            'productSelector->addItem("烟台红富士苹果", "fuji_apple_yantai_a")',
            self.source,
        )
        self.assertIn(
            'productSelector->addItem("赵县雪花梨", "pear_zhaoxian_b")',
            self.source,
        )
        self.assertIn(
            'productSelector->addItem("赣南脐橙", "orange_gannan_c")',
            self.source,
        )
        self.assertNotIn('productSelector->addItem("烟台红富士苹果 A 批次"', self.source)

    def test_main_scene_loads_products_from_server_with_fallback(self):
        self.assertIn("struct ProductOption", self.source)
        self.assertIn("loadProductOptions", self.source)
        self.assertIn('QUrl(gServerBaseUrl + "/api/products?seasonal=1")', self.source)
        self.assertIn("fallbackProductOptions", self.source)
        self.assertIn("fuping_persimmon_d", self.source)
        self.assertIn("kiwi_pujiang_e", self.source)
        self.assertIn("previousProductTagId = productSelector->currentData().toString()", self.source)
        self.assertIn("productSelector->findData(previousProductTagId)", self.source)

    def test_main_scene_loads_batches_and_filters_them_by_selected_product(self):
        self.assertIn("struct BatchOption", self.source)
        self.assertIn("loadBatchOptions", self.source)
        self.assertIn('QUrl(gServerBaseUrl + "/api/batches?seasonal=1")', self.source)
        self.assertIn("fallbackBatchOptions", self.source)
        self.assertIn("populateBatchSelector", self.source)
        self.assertIn("availableBatchesForProduct", self.source)
        self.assertIn("previousBatchId = batchSelector->currentData().toString()", self.source)
        self.assertIn("batchSelector->findData(previousBatchId)", self.source)
        self.assertIn('option.productTagId == productTagId', self.source)
        self.assertIn('option.status == "in_stock"', self.source)
        self.assertIn("!option.isExpired", self.source)
        self.assertIn("loadBatchOptions(manager, batchSelector", self.source)

    def test_complete_payload_uses_selected_product_metadata(self):
        self.assertIn(
            'json["product_tag_id"] = productSelector->currentData().toString();',
            self.source,
        )
        self.assertIn(
            'json["product_confirmed"] = productConfirmCheck->isChecked();',
            self.source,
        )
        self.assertIn(
            'json["product_confirmed_by"] = *productConfirmedBy;',
            self.source,
        )
        self.assertIn('const QString selectedBatchId = batchSelector->currentData().toString();', self.source)
        self.assertIn('json["batch_id"] = selectedBatchId;', self.source)
        self.assertIn('const BatchOption selectedBatch = batchOptions->value(selectedBatchId);', self.source)
        self.assertIn('selectedBatch.harvestTime', self.source)
        self.assertNotIn('json["product_tag_id"] = kDefaultProductTagId;', self.source)

    def test_recognition_flow_wires_status_buttons_and_proxy_calls(self):
        self.assertIn('QLabel *recognitionStatusLabel', self.source)
        self.assertIn('QPushButton *recognizeButton', self.source)
        self.assertIn('QPushButton *confirmRecommendationButton', self.source)
        self.assertIn('QPushButton *manualOverrideButton', self.source)
        self.assertIn('QPushButton *completeButton', self.source)
        self.assertIn('recognitionStatusLabel->setText("识别状态：未识别")', self.source)
        self.assertIn('recognizeButton->setText("重新识别")', self.source)
        self.assertIn('confirmRecommendationButton->setText("确认推荐")', self.source)
        self.assertIn('manualOverrideButton->setText("手动选择")', self.source)
        self.assertIn('QUrl recognizeUrl(gServerBaseUrl + "/api/recognize");', self.source)
        self.assertIn('QUrl confirmationUrl(gServerBaseUrl + "/api/records/"', self.source)
        self.assertIn('requestRecognition();', self.source)
        self.assertIn('postProductConfirmation("operator");', self.source)
        self.assertIn('postProductConfirmation("manual_override");', self.source)
        self.assertIn('json["confirmed_by"] = confirmedBy;', self.source)
        self.assertIn('json["record_id"] = *currentRecordId;', self.source)
        self.assertIn('completeButton->setEnabled(false);', self.source)

    def test_print_requires_current_record_qr_generation(self):
        self.assertIn("rightLayout->addWidget(completeButton);", self.source)
        self.assertIn("printButton->setEnabled(false);", self.source)
        self.assertIn("QSharedPointer<bool> qrReadyForCurrentRecord", self.source)
        self.assertIn("*qrReadyForCurrentRecord = false;", self.source)
        self.assertIn("*qrReadyForCurrentRecord = true;", self.source)
        self.assertIn("请先为当前记录生成二维码", self.source)
        self.assertIn('json["record_id"] = *currentRecordId;', self.source)

    def test_upload_preserves_operator_product_selection(self):
        upload_block = self.source.split("// 点击上传", 1)[1].split(
            "connect(completeButton", 1
        )[0]

        self.assertIn("*selectedRecognitionProductTagId = productSelector->currentData().toString();", upload_block)
        self.assertIn("*productConfirmedBy = \"operator\";", upload_block)
        self.assertIn("productConfirmCheck->setChecked(true);", upload_block)
        self.assertIn("上传成功，已保留人工选择", upload_block)
        self.assertNotIn("requestRecognition();", upload_block)


if __name__ == "__main__":
    unittest.main()
