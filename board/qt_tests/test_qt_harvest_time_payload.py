import unittest
from pathlib import Path


def qt_source_path(*parts: str) -> Path:
    root = Path(__file__).resolve().parents[1]
    for base in (root / "qt", root / "qt_client"):
        candidate = base.joinpath(*parts)
        if candidate.exists():
            return candidate
    return (root / "qt").joinpath(*parts)


QT_SOURCE = qt_source_path("mainscene.cpp")
QT_BUILD_SCRIPT = qt_source_path("p16_double_side_build", "build_manual.sh")


class QtHarvestTimePayloadTest(unittest.TestCase):
    def test_qt_exposes_operator_harvest_time_input_and_sends_it_to_board(self):
        source = QT_SOURCE.read_text(encoding="utf-8")

        self.assertIn("harvestTimeEdit", source)
        self.assertIn("采收时间", source)
        self.assertIn("QDateTimeEdit", source)
        self.assertIn('json["harvest_time"]', source)
        self.assertIn('name=\\"harvest_time\\"', source)

    def test_qt_has_touch_friendly_harvest_time_controls(self):
        source = QT_SOURCE.read_text(encoding="utf-8")

        self.assertNotIn("#include <QDialog>", source)
        self.assertNotIn("QDialog dialog", source)
        self.assertIn("#include <QSpinBox>", source)
        self.assertIn("QWidget *harvestTimeScene", source)
        self.assertIn('QPushButton *harvestAdjustButton = new QPushButton("调整", this);', source)
        self.assertIn('QPushButton *harvestNowButton = new QPushButton("现在", this);', source)
        self.assertIn('QPushButton *harvestDefaultButton = new QPushButton("默认", this);', source)
        self.assertIn('QPushButton *harvestEditorOkButton = new QPushButton("确定", harvestTimeScene);', source)
        self.assertIn('QPushButton *harvestEditorCancelButton = new QPushButton("取消", harvestTimeScene);', source)
        self.assertIn("harvestTimeEdit->setButtonSymbols(QAbstractSpinBox::NoButtons);", source)
        self.assertIn("harvestTimeEdit->setFixedHeight(28);", source)
        self.assertIn("stackedWidget->setCurrentWidget(harvestTimeScene);", source)
        self.assertIn("stackedWidget->addWidget(harvestTimeScene);", source)
        self.assertIn("spin->setFixedHeight(44);", source)
        self.assertIn("spin->setFixedWidth(108);", source)
        self.assertIn("spin->setButtonSymbols(QAbstractSpinBox::PlusMinus);", source)

    def test_harvest_adjust_scene_owns_its_child_widgets(self):
        source = QT_SOURCE.read_text(encoding="utf-8")

        self.assertIn('QLabel *harvestEditorTitleLabel = new QLabel("设置采收时间", harvestTimeScene);', source)
        self.assertIn("QLabel *harvestEditorPreviewLabel = new QLabel(harvestTimeScene);", source)
        self.assertIn('QLabel *label = new QLabel(labelText, harvestTimeScene);', source)
        self.assertIn("createTouchTimeSpinBox(2020, 2035, QDate::currentDate().year(), harvestTimeScene)", source)
        self.assertIn("createTouchTimeSpinBox(1, 12, QDate::currentDate().month(), harvestTimeScene)", source)
        self.assertIn("createTouchTimeSpinBox(1, QDate::currentDate().daysInMonth(), QDate::currentDate().day(), harvestTimeScene)", source)
        self.assertIn("createTouchTimeSpinBox(0, 23, QTime::currentTime().hour(), harvestTimeScene)", source)
        self.assertIn("createTouchTimeSpinBox(0, 59, QTime::currentTime().minute(), harvestTimeScene)", source)
        self.assertIn("createTouchTimeSpinBox(0, 59, QTime::currentTime().second(), harvestTimeScene)", source)
        self.assertIn('QPushButton *harvestEditorNowButton = new QPushButton("现在", harvestTimeScene);', source)
        self.assertIn('QPushButton *harvestEditorDefaultButton = new QPushButton("默认", harvestTimeScene);', source)
        self.assertIn('QPushButton *harvestEditorCancelButton = new QPushButton("取消", harvestTimeScene);', source)
        self.assertIn('QPushButton *harvestEditorOkButton = new QPushButton("确定", harvestTimeScene);', source)

    def test_board_build_disables_lsx_vector_instructions(self):
        script = QT_BUILD_SCRIPT.read_text(encoding="utf-8")

        self.assertIn("-msimd=none", script)
        self.assertIn("-mno-lsx", script)
        self.assertIn("-mno-lasx", script)
        self.assertIn("-fno-tree-vectorize", script)


if __name__ == "__main__":
    unittest.main()
