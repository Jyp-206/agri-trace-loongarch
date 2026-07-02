#include "mainscene.h"
#include "ui_mainscene.h"
#include <QAbstractSpinBox>
#include <QCheckBox>
#include <QComboBox>
#include <QCoreApplication>
#include <QGridLayout>
#include <QJsonArray>
#include <QList>
#include <QMap>
#include <QSharedPointer>
#include <QSpinBox>
#include <QTextStream>

namespace {
const QString kDefaultServerBaseUrl = "http://192.168.1.16:8080";
const int kDefaultSnapshotIntervalMs = 500;

QString gServerBaseUrl = kDefaultServerBaseUrl;
int gSnapshotIntervalMs = kDefaultSnapshotIntervalMs;

struct ClientConfig
{
    QString serverBaseUrl = kDefaultServerBaseUrl;
    int snapshotIntervalMs = kDefaultSnapshotIntervalMs;
};

struct ProductOption
{
    QString productTagId;
    QString displayName;
    QString fruitKind;
    QString variety;
    QString origin;
};

struct BatchOption
{
    QString batchId;
    QString productTagId;
    QString status;
    QString harvestTime;
    QString note;
    int quantity = 0;
    bool isExpired = false;
    bool isExpiringSoon = false;
};

QString productSummaryText(const ProductOption &option)
{
    if (option.productTagId.isEmpty()) {
        return "当前产品：未选择";
    }
    return "当前产品：" + option.displayName
           + "｜" + option.origin
           + "｜批次由下拉框选择";
}

QString batchSummaryText(const BatchOption &option)
{
    if (option.batchId.isEmpty()) {
        return "当前批次：未选择";
    }
    return "当前批次：" + option.batchId
           + "｜剩余 " + QString::number(option.quantity) + " 箱"
           + "｜采收 " + option.harvestTime;
}

ProductOption makeProductOption(const QString &productTagId,
                                const QString &displayName,
                                const QString &fruitKind,
                                const QString &variety,
                                const QString &origin)
{
    ProductOption option;
    option.productTagId = productTagId;
    option.displayName = displayName;
    option.fruitKind = fruitKind;
    option.variety = variety;
    option.origin = origin;
    return option;
}

BatchOption makeBatchOption(const QString &batchId,
                            const QString &productTagId,
                            const QString &status,
                            const QString &harvestTime,
                            const QString &note = QString(),
                            int quantity = 0,
                            bool isExpired = false,
                            bool isExpiringSoon = false)
{
    BatchOption option;
    option.batchId = batchId;
    option.productTagId = productTagId;
    option.status = status;
    option.harvestTime = harvestTime;
    option.note = note;
    option.quantity = quantity;
    option.isExpired = isExpired;
    option.isExpiringSoon = isExpiringSoon;
    return option;
}

QList<ProductOption> fallbackProductOptions()
{
    return {
        makeProductOption("fuji_apple_yantai_a", "烟台红富士苹果", "苹果", "红富士", "山东烟台"),
        makeProductOption("pear_zhaoxian_b", "赵县雪花梨", "梨", "雪花梨", "河北赵县"),
        makeProductOption("orange_gannan_c", "赣南脐橙", "橙子", "脐橙", "江西赣南"),
        makeProductOption("fuping_persimmon_d", "富平尖柿", "柿子", "富平尖柿", "陕西富平"),
        makeProductOption("kiwi_pujiang_e", "蒲江猕猴桃", "猕猴桃", "黄心猕猴桃", "四川蒲江"),
    };
}

QList<BatchOption> fallbackBatchOptions()
{
    return {
        makeBatchOption("A20260518", "fuji_apple_yantai_a", "in_stock", "2026-05-18 08:00:00", "", 50),
        makeBatchOption("B20260518", "pear_zhaoxian_b", "in_stock", "2026-05-18 08:20:00", "", 50),
        makeBatchOption("C20260518", "orange_gannan_c", "in_stock", "2026-05-18 08:40:00", "", 50),
        makeBatchOption("D20260518", "fuping_persimmon_d", "in_stock", "2026-05-18 09:00:00", "", 50),
        makeBatchOption("E20260518", "kiwi_pujiang_e", "in_stock", "2026-05-18 09:20:00", "", 50),
    };
}

ProductOption productOptionFromJson(const QJsonObject &object)
{
    return makeProductOption(
        object.value("product_tag_id").toString(),
        object.value("display_name").toString(),
        object.value("fruit_kind").toString(),
        object.value("variety").toString(),
        object.value("origin").toString());
}

BatchOption batchOptionFromJson(const QJsonObject &object)
{
    return makeBatchOption(
        object.value("batch_id").toString(),
        object.value("product_tag_id").toString(),
        object.value("status").toString("in_stock"),
        object.value("harvest_time").toString(),
        object.value("note").toString(),
        object.value("quantity").toInt(0),
        object.value("is_expired").toBool(false),
        object.value("is_expiring_soon").toBool(false));
}

QList<BatchOption> availableBatchesForProduct(const QSharedPointer<QMap<QString, BatchOption>> &batchOptions,
                                              const QString &productTagId)
{
    QList<BatchOption> result;
    for (const BatchOption &option : batchOptions->values()) {
        if (option.productTagId == productTagId
            && option.status == "in_stock"
            && !option.isExpired) {
            result.append(option);
        }
    }
    return result;
}

void populateProductSelector(QComboBox *productSelector,
                             const QSharedPointer<QMap<QString, ProductOption>> &productOptions,
                             QLabel *productLabel,
                             const QList<ProductOption> &options)
{
    const QString previousProductTagId = productSelector->currentData().toString();
    productSelector->clear();
    productOptions->clear();
    for (const ProductOption &option : options) {
        if (option.productTagId.isEmpty()) {
            continue;
        }
        productSelector->addItem(option.displayName, option.productTagId);
        productOptions->insert(option.productTagId, option);
    }
    if (productSelector->count() > 0) {
        const int previousIndex = productSelector->findData(previousProductTagId);
        if (previousIndex >= 0) {
            productSelector->setCurrentIndex(previousIndex);
        }
        const QString currentId = productSelector->currentData().toString();
        productLabel->setText(productSummaryText(productOptions->value(currentId)));
    }
}

void populateBatchSelector(QComboBox *batchSelector,
                           const QSharedPointer<QMap<QString, BatchOption>> &batchOptions,
                           QLabel *batchLabel,
                           const QString &productTagId)
{
    const QString previousBatchId = batchSelector->currentData().toString();
    batchSelector->clear();
    const QList<BatchOption> batches = availableBatchesForProduct(batchOptions, productTagId);
    for (const BatchOption &option : batches) {
        if (option.batchId.isEmpty()) {
            continue;
        }
        QString label = option.batchId + "｜剩余 " + QString::number(option.quantity) + "｜采收 " + option.harvestTime;
        if (option.isExpiringSoon) {
            label += "｜即将过期";
        }
        batchSelector->addItem(label, option.batchId);
    }
    if (batchSelector->count() <= 0) {
        batchSelector->addItem("当前产品暂无可打包批次", "");
        batchLabel->setText("当前批次：无可用批次");
        return;
    }
    const int previousIndex = batchSelector->findData(previousBatchId);
    if (previousIndex >= 0) {
        batchSelector->setCurrentIndex(previousIndex);
    }
    batchLabel->setText(batchSummaryText(batchOptions->value(batchSelector->currentData().toString())));
}

void loadProductOptions(QNetworkAccessManager *manager,
                        QComboBox *productSelector,
                        const QSharedPointer<QMap<QString, ProductOption>> &productOptions,
                        QLabel *productLabel)
{
    QNetworkRequest request(QUrl(gServerBaseUrl + "/api/products?seasonal=1"));
    QNetworkReply *reply = manager->get(request);
    QObject::connect(reply, &QNetworkReply::finished, [=]() {
        QList<ProductOption> loadedOptions;
        if (reply->error() == QNetworkReply::NoError) {
            QJsonParseError parseError;
            QJsonDocument doc = QJsonDocument::fromJson(reply->readAll(), &parseError);
            if (parseError.error == QJsonParseError::NoError && doc.isObject()) {
                const QJsonArray products = doc.object().value("products").toArray();
                for (const QJsonValue &value : products) {
                    if (value.isObject()) {
                        loadedOptions.append(productOptionFromJson(value.toObject()));
                    }
                }
            }
        }
        if (loadedOptions.isEmpty()) {
            loadedOptions = fallbackProductOptions();
        }
        populateProductSelector(productSelector, productOptions, productLabel, loadedOptions);
        reply->deleteLater();
    });
}

void loadBatchOptions(QNetworkAccessManager *manager,
                      QComboBox *batchSelector,
                      const QSharedPointer<QMap<QString, BatchOption>> &batchOptions,
                      QLabel *batchLabel,
                      QComboBox *productSelector)
{
    QNetworkRequest request(QUrl(gServerBaseUrl + "/api/batches?seasonal=1"));
    QNetworkReply *reply = manager->get(request);
    QObject::connect(reply, &QNetworkReply::finished, [=]() {
        QList<BatchOption> loadedOptions;
        if (reply->error() == QNetworkReply::NoError) {
            QJsonParseError parseError;
            QJsonDocument doc = QJsonDocument::fromJson(reply->readAll(), &parseError);
            if (parseError.error == QJsonParseError::NoError && doc.isObject()) {
                const QJsonArray batches = doc.object().value("batches").toArray();
                for (const QJsonValue &value : batches) {
                    if (value.isObject()) {
                        loadedOptions.append(batchOptionFromJson(value.toObject()));
                    }
                }
            }
        }
        if (loadedOptions.isEmpty()) {
            loadedOptions = fallbackBatchOptions();
        }
        batchOptions->clear();
        for (const BatchOption &option : loadedOptions) {
            if (!option.batchId.isEmpty()) {
                batchOptions->insert(option.batchId, option);
            }
        }
        populateBatchSelector(batchSelector, batchOptions, batchLabel, productSelector->currentData().toString());
        reply->deleteLater();
    });
}

ClientConfig loadClientConfig()
{
    ClientConfig config;
    const QString configPath = QCoreApplication::applicationDirPath() + "/client_config.ini";
    QFile configFile(configPath);

    if (!configFile.exists()) {
        qDebug() << "client_config.ini 不存在，使用默认配置：" << configPath;
        return config;
    }

    if (!configFile.open(QIODevice::ReadOnly | QIODevice::Text)) {
        qDebug() << "无法读取 client_config.ini，使用默认配置：" << configPath
                 << configFile.errorString();
        return config;
    }

    QTextStream in(&configFile);
    while (!in.atEnd()) {
        const QString line = in.readLine().trimmed();
        if (line.isEmpty() || line.startsWith("#")) {
            continue;
        }

        const int sep = line.indexOf('=');
        if (sep <= 0) {
            continue;
        }

        const QString key = line.left(sep).trimmed();
        const QString value = line.mid(sep + 1).trimmed();

        if (key == "server_base_url") {
            if (!value.isEmpty()) {
                config.serverBaseUrl = value;
            }
        } else if (key == "snapshot_interval_ms") {
            bool ok = false;
            const int interval = value.toInt(&ok);
            if (ok && interval >= 100 && interval <= 5000) {
                config.snapshotIntervalMs = interval;
            } else {
                qDebug() << "snapshot_interval_ms 非法，使用默认值："
                         << kDefaultSnapshotIntervalMs;
                config.snapshotIntervalMs = kDefaultSnapshotIntervalMs;
            }
        }
    }

    qDebug() << "client_config.ini 已加载：" << configPath
             << "server_base_url=" << config.serverBaseUrl
             << "snapshot_interval_ms=" << config.snapshotIntervalMs;
    return config;
}

QSpinBox *createTouchTimeSpinBox(int minimum, int maximum, int value, QWidget *parent)
{
    QSpinBox *spin = new QSpinBox(parent);
    spin->setRange(minimum, maximum);
    spin->setValue(value);
    spin->setAlignment(Qt::AlignCenter);
    spin->setFixedHeight(44);
    spin->setFixedWidth(108);
    spin->setButtonSymbols(QAbstractSpinBox::PlusMinus);
    spin->setStyleSheet(
        "QSpinBox { font-size: 18px; padding: 2px 34px; }"
        "QSpinBox::up-button, QSpinBox::down-button { width: 34px; }");
    return spin;
}
}

mainscene::mainscene(QWidget *parent)
    : QWidget(parent)
    , ui(new Ui::mainscene),
    stackedWidget(new QStackedWidget(this)),
      mainScene(new QWidget(this)),
      searchScene(new searchscene(gServerBaseUrl, this))
{

    ui->setupUi(this);
    setFixedSize(800, 480);

    const ClientConfig clientConfig = loadClientConfig();
    gServerBaseUrl = clientConfig.serverBaseUrl;
    gSnapshotIntervalMs = clientConfig.snapshotIntervalMs;
    searchScene->setServerBaseUrl(gServerBaseUrl);

    // 主布局
    QVBoxLayout *mainLayout = new QVBoxLayout(mainScene);
    mainLayout->setContentsMargins(6, 4, 6, 4);
    mainLayout->setSpacing(2);

    setWindowTitle("农副产品免拆封预检预视系统");
    mainScene->setStyleSheet("background-color: #f4f8fb;");

    QLabel *titleLabel = new QLabel("农副产品免拆封预检预视系统", this);
    titleLabel->setAlignment(Qt::AlignCenter);
    titleLabel->setFixedHeight(24);
    titleLabel->setStyleSheet("font-size: 18px; font-weight: bold; color: #16384f;");
    mainLayout->addWidget(titleLabel);

    QGridLayout *productLayout = new QGridLayout();
    productLayout->setHorizontalSpacing(4);
    productLayout->setVerticalSpacing(2);
    QLabel *productCaptionLabel = new QLabel("产品", this);
    productCaptionLabel->setFixedHeight(22);
    productCaptionLabel->setStyleSheet("font-size: 12px; color: #2f6f4e;");
    QComboBox *productSelector = new QComboBox(this);
    productSelector->setFixedHeight(22);
    productSelector->addItem("烟台红富士苹果", "fuji_apple_yantai_a");
    productSelector->addItem("赵县雪花梨", "pear_zhaoxian_b");
    productSelector->addItem("赣南脐橙", "orange_gannan_c");
    productSelector->addItem("富平尖柿", "fuping_persimmon_d");
    productSelector->addItem("蒲江猕猴桃", "kiwi_pujiang_e");
    productSelector->setStyleSheet("font-size: 12px;");
    QSharedPointer<QMap<QString, ProductOption>> productOptions(new QMap<QString, ProductOption>());
    QLabel *batchCaptionLabel = new QLabel("批次", this);
    batchCaptionLabel->setFixedHeight(22);
    batchCaptionLabel->setStyleSheet("font-size: 12px; color: #2f6f4e;");
    QComboBox *batchSelector = new QComboBox(this);
    batchSelector->setFixedHeight(22);
    batchSelector->setStyleSheet("font-size: 12px;");
    QSharedPointer<QMap<QString, BatchOption>> batchOptions(new QMap<QString, BatchOption>());
    QCheckBox *productConfirmCheck = new QCheckBox("人工确认", this);
    productConfirmCheck->setChecked(true);
    productConfirmCheck->setFixedHeight(22);
    productConfirmCheck->setStyleSheet("font-size: 12px; color: #2f6f4e;");
    QPushButton *refreshProductsButton = new QPushButton("刷新", this);
    refreshProductsButton->setFixedSize(42, 22);
    refreshProductsButton->setStyleSheet("font-size: 11px;");
    productLayout->addWidget(productCaptionLabel, 0, 0);
    productLayout->addWidget(productSelector, 0, 1);
    productLayout->addWidget(productConfirmCheck, 0, 2);
    productLayout->addWidget(refreshProductsButton, 0, 3);
    productLayout->addWidget(batchCaptionLabel, 1, 0);
    productLayout->addWidget(batchSelector, 1, 1, 1, 3);
    productLayout->setColumnStretch(1, 1);
    mainLayout->addLayout(productLayout);

    QLabel *productLabel = new QLabel("当前产品：" + productSelector->currentText(), this);
    productLabel->setAlignment(Qt::AlignCenter);
    productLabel->setFixedHeight(20);
    productLabel->setStyleSheet("font-size: 12px; color: #2f6f4e;");
    QLabel *batchLabel = new QLabel("当前批次：未选择", this);
    batchLabel->setAlignment(Qt::AlignCenter);
    batchLabel->setFixedHeight(18);
    batchLabel->setStyleSheet("font-size: 12px; color: #2f6f4e;");

    QHBoxLayout *harvestTimeLayout = new QHBoxLayout();
    harvestTimeLayout->setSpacing(4);
    QLabel *harvestTimeCaption = new QLabel("采收时间", this);
    harvestTimeCaption->setFixedWidth(62);
    harvestTimeCaption->setStyleSheet("font-size: 12px; color: #2f6f4e;");
    QDateTimeEdit *harvestTimeEdit = new QDateTimeEdit(QDateTime::currentDateTime(), this);
    harvestTimeEdit->setDisplayFormat("yyyy-MM-dd HH:mm:ss");
    harvestTimeEdit->setCalendarPopup(false);
    harvestTimeEdit->setButtonSymbols(QAbstractSpinBox::NoButtons);
    harvestTimeEdit->setFixedHeight(28);
    harvestTimeEdit->setStyleSheet("font-size: 14px; padding-left: 6px; background-color: #ffffff;");
    QPushButton *harvestAdjustButton = new QPushButton("调整", this);
    QPushButton *harvestNowButton = new QPushButton("现在", this);
    QPushButton *harvestDefaultButton = new QPushButton("默认", this);
    QList<QPushButton *> harvestTimeButtons;
    harvestTimeButtons << harvestAdjustButton << harvestNowButton << harvestDefaultButton;
    for (QPushButton *button : harvestTimeButtons) {
        button->setFixedWidth(54);
        button->setFixedHeight(28);
        button->setStyleSheet("font-size: 14px;");
    }
    harvestTimeLayout->addWidget(harvestTimeCaption);
    harvestTimeLayout->addWidget(harvestTimeEdit, 1);
    harvestTimeLayout->addWidget(harvestAdjustButton);
    harvestTimeLayout->addWidget(harvestNowButton);
    harvestTimeLayout->addWidget(harvestDefaultButton);
    mainLayout->addLayout(harvestTimeLayout);

    QHBoxLayout *layerCountLayout = new QHBoxLayout();
    layerCountLayout->setSpacing(4);
    QLabel *layerCountLabel = new QLabel("打包层数", this);
    layerCountLabel->setFixedWidth(62);
    layerCountLabel->setStyleSheet("font-size: 12px; color: #2f6f4e;");
    QSpinBox *layerCountSpin = new QSpinBox(this);
    layerCountSpin->setRange(1, 9);
    layerCountSpin->setValue(3);
    layerCountSpin->setFixedWidth(44);
    layerCountSpin->setFixedHeight(28);
    layerCountSpin->setAlignment(Qt::AlignCenter);
    layerCountSpin->setButtonSymbols(QAbstractSpinBox::NoButtons);
    layerCountSpin->setStyleSheet("font-size: 16px; background-color: #ffffff;");
    QPushButton *decreaseLayerCountButton = new QPushButton("-", this);
    QPushButton *increaseLayerCountButton = new QPushButton("+", this);
    QList<QPushButton *> layerCountStepButtons;
    layerCountStepButtons << decreaseLayerCountButton << increaseLayerCountButton;
    for (QPushButton *button : layerCountStepButtons) {
        button->setFixedSize(42, 28);
        button->setStyleSheet("font-size: 18px; font-weight: bold;");
    }
    QLabel *layerProgressLabel = new QLabel("已拍 0/3 层", this);
    layerProgressLabel->setFixedHeight(28);
    layerProgressLabel->setAlignment(Qt::AlignCenter);
    layerProgressLabel->setStyleSheet("font-size: 13px; color: #23627d;");
    layerCountLayout->addWidget(layerCountLabel);
    layerCountLayout->addWidget(decreaseLayerCountButton);
    layerCountLayout->addWidget(layerCountSpin);
    layerCountLayout->addWidget(increaseLayerCountButton);
    layerCountLayout->addWidget(layerProgressLabel, 1);
    mainLayout->addLayout(layerCountLayout);

    QLabel *recognitionStatusLabel = new QLabel("识别状态：未识别", this);
    recognitionStatusLabel->setAlignment(Qt::AlignCenter);
    recognitionStatusLabel->setFixedHeight(18);
    recognitionStatusLabel->setStyleSheet("font-size: 12px; color: #23627d;");
    recognitionStatusLabel->setText("识别状态：未识别");
    mainLayout->addWidget(recognitionStatusLabel);
    populateProductSelector(productSelector, productOptions, productLabel, fallbackProductOptions());
    for (const BatchOption &option : fallbackBatchOptions()) {
        batchOptions->insert(option.batchId, option);
    }
    populateBatchSelector(batchSelector, batchOptions, batchLabel, productSelector->currentData().toString());
    auto setHarvestTimeFromBatch = [=](const QString &batchId) {
        const BatchOption option = batchOptions->value(batchId);
        const QDateTime parsed = QDateTime::fromString(option.harvestTime, "yyyy-MM-dd HH:mm:ss");
        if (parsed.isValid()) {
            harvestTimeEdit->setDateTime(parsed);
        }
    };
    setHarvestTimeFromBatch(batchSelector->currentData().toString());

    QWidget *harvestTimeScene = new QWidget(this);
    harvestTimeScene->setStyleSheet("background-color: #f4f8fb;");
    QVBoxLayout *harvestEditorLayout = new QVBoxLayout(harvestTimeScene);
    harvestEditorLayout->setContentsMargins(18, 14, 18, 14);
    harvestEditorLayout->setSpacing(10);

    QLabel *harvestEditorTitleLabel = new QLabel("设置采收时间", harvestTimeScene);
    harvestEditorTitleLabel->setAlignment(Qt::AlignCenter);
    harvestEditorTitleLabel->setFixedHeight(38);
    harvestEditorTitleLabel->setStyleSheet("font-size: 24px; font-weight: bold; color: #16384f;");
    harvestEditorLayout->addWidget(harvestEditorTitleLabel);

    QLabel *harvestEditorPreviewLabel = new QLabel(harvestTimeScene);
    harvestEditorPreviewLabel->setAlignment(Qt::AlignCenter);
    harvestEditorPreviewLabel->setFixedHeight(48);
    harvestEditorPreviewLabel->setStyleSheet(
        "font-size: 22px; background-color: #ffffff; border: 1px solid #9db8c7; color: #16384f;");
    harvestEditorLayout->addWidget(harvestEditorPreviewLabel);

    QGridLayout *harvestEditorGridLayout = new QGridLayout();
    harvestEditorGridLayout->setHorizontalSpacing(8);
    harvestEditorGridLayout->setVerticalSpacing(6);

    QSpinBox *harvestYearSpin = createTouchTimeSpinBox(2020, 2035, QDate::currentDate().year(), harvestTimeScene);
    QSpinBox *harvestMonthSpin = createTouchTimeSpinBox(1, 12, QDate::currentDate().month(), harvestTimeScene);
    QSpinBox *harvestDaySpin = createTouchTimeSpinBox(1, QDate::currentDate().daysInMonth(), QDate::currentDate().day(), harvestTimeScene);
    QSpinBox *harvestHourSpin = createTouchTimeSpinBox(0, 23, QTime::currentTime().hour(), harvestTimeScene);
    QSpinBox *harvestMinuteSpin = createTouchTimeSpinBox(0, 59, QTime::currentTime().minute(), harvestTimeScene);
    QSpinBox *harvestSecondSpin = createTouchTimeSpinBox(0, 59, QTime::currentTime().second(), harvestTimeScene);

    auto addHarvestSpinField = [=](int column, const QString &labelText, QSpinBox *spin) {
        QLabel *label = new QLabel(labelText, harvestTimeScene);
        label->setAlignment(Qt::AlignCenter);
        label->setFixedHeight(24);
        label->setStyleSheet("font-size: 15px; color: #16384f;");
        harvestEditorGridLayout->addWidget(label, 0, column);
        harvestEditorGridLayout->addWidget(spin, 1, column);
    };
    addHarvestSpinField(0, "年", harvestYearSpin);
    addHarvestSpinField(1, "月", harvestMonthSpin);
    addHarvestSpinField(2, "日", harvestDaySpin);
    addHarvestSpinField(3, "时", harvestHourSpin);
    addHarvestSpinField(4, "分", harvestMinuteSpin);
    addHarvestSpinField(5, "秒", harvestSecondSpin);
    harvestEditorLayout->addLayout(harvestEditorGridLayout);

    auto syncHarvestDayRange = [=]() {
        const int maxDay = QDate(harvestYearSpin->value(), harvestMonthSpin->value(), 1).daysInMonth();
        harvestDaySpin->setMaximum(maxDay);
    };
    auto harvestEditorDateTime = [=]() {
        return QDateTime(
            QDate(harvestYearSpin->value(), harvestMonthSpin->value(), harvestDaySpin->value()),
            QTime(harvestHourSpin->value(), harvestMinuteSpin->value(), harvestSecondSpin->value()));
    };
    auto updateHarvestEditorPreview = [=]() {
        syncHarvestDayRange();
        harvestEditorPreviewLabel->setText(harvestEditorDateTime().toString("yyyy-MM-dd HH:mm:ss"));
    };
    auto setHarvestEditorFromDateTime = [=](const QDateTime &dateTime) {
        const QDateTime safeDateTime = dateTime.isValid() ? dateTime : QDateTime::currentDateTime();
        harvestYearSpin->setValue(safeDateTime.date().year());
        harvestMonthSpin->setValue(safeDateTime.date().month());
        syncHarvestDayRange();
        const int day = safeDateTime.date().day();
        harvestDaySpin->setValue(day > harvestDaySpin->maximum() ? harvestDaySpin->maximum() : day);
        harvestHourSpin->setValue(safeDateTime.time().hour());
        harvestMinuteSpin->setValue(safeDateTime.time().minute());
        harvestSecondSpin->setValue(safeDateTime.time().second());
        updateHarvestEditorPreview();
    };
    auto setHarvestEditorFromCurrentBatch = [=]() {
        const BatchOption option = batchOptions->value(batchSelector->currentData().toString());
        const QDateTime parsed = QDateTime::fromString(option.harvestTime, "yyyy-MM-dd HH:mm:ss");
        setHarvestEditorFromDateTime(parsed.isValid() ? parsed : harvestTimeEdit->dateTime());
    };

    QList<QSpinBox *> harvestEditorSpinBoxes;
    harvestEditorSpinBoxes << harvestYearSpin << harvestMonthSpin << harvestDaySpin
                            << harvestHourSpin << harvestMinuteSpin << harvestSecondSpin;
    for (QSpinBox *spin : harvestEditorSpinBoxes) {
        connect(spin, QOverload<int>::of(&QSpinBox::valueChanged), [=](int) {
            updateHarvestEditorPreview();
        });
    }
    setHarvestEditorFromDateTime(harvestTimeEdit->dateTime());

    QHBoxLayout *harvestEditorButtonLayout = new QHBoxLayout();
    harvestEditorButtonLayout->setSpacing(12);
    QPushButton *harvestEditorNowButton = new QPushButton("现在", harvestTimeScene);
    QPushButton *harvestEditorDefaultButton = new QPushButton("默认", harvestTimeScene);
    QPushButton *harvestEditorCancelButton = new QPushButton("取消", harvestTimeScene);
    QPushButton *harvestEditorOkButton = new QPushButton("确定", harvestTimeScene);
    QList<QPushButton *> harvestEditorButtons;
    harvestEditorButtons << harvestEditorNowButton << harvestEditorDefaultButton
                         << harvestEditorCancelButton << harvestEditorOkButton;
    for (QPushButton *button : harvestEditorButtons) {
        button->setFixedHeight(54);
        button->setStyleSheet("font-size: 20px;");
    }
    harvestEditorButtonLayout->addWidget(harvestEditorNowButton);
    harvestEditorButtonLayout->addWidget(harvestEditorDefaultButton);
    harvestEditorButtonLayout->addStretch(1);
    harvestEditorButtonLayout->addWidget(harvestEditorCancelButton);
    harvestEditorButtonLayout->addWidget(harvestEditorOkButton);
    harvestEditorLayout->addStretch(1);
    harvestEditorLayout->addLayout(harvestEditorButtonLayout);

    connect(harvestEditorNowButton, &QPushButton::clicked, [=]() {
        setHarvestEditorFromDateTime(QDateTime::currentDateTime());
    });
    connect(harvestEditorDefaultButton, &QPushButton::clicked, [=]() {
        setHarvestEditorFromCurrentBatch();
    });
    connect(harvestEditorCancelButton, &QPushButton::clicked, [=]() {
        stackedWidget->setCurrentWidget(mainScene);
    });
    connect(harvestEditorOkButton, &QPushButton::clicked, [=]() {
        harvestTimeEdit->setDateTime(harvestEditorDateTime());
        stackedWidget->setCurrentWidget(mainScene);
    });

    connect(harvestAdjustButton, &QPushButton::clicked, [=]() {
        setHarvestEditorFromDateTime(harvestTimeEdit->dateTime());
        stackedWidget->setCurrentWidget(harvestTimeScene);
    });
    connect(harvestNowButton, &QPushButton::clicked, [=]() {
        harvestTimeEdit->setDateTime(QDateTime::currentDateTime());
    });
    connect(harvestDefaultButton, &QPushButton::clicked, [=]() {
        setHarvestTimeFromBatch(batchSelector->currentData().toString());
    });
    connect(productSelector, QOverload<int>::of(&QComboBox::currentIndexChanged), [=](int) {
        const QString currentId = productSelector->currentData().toString();
        productLabel->setText(productSummaryText(productOptions->value(currentId)));
        populateBatchSelector(batchSelector, batchOptions, batchLabel, currentId);
        setHarvestTimeFromBatch(batchSelector->currentData().toString());
        if (recognitionStatusLabel->text().startsWith("识别状态：")) {
            recognitionStatusLabel->setText("识别状态：手动选择");
        }
    });
    connect(batchSelector, QOverload<int>::of(&QComboBox::currentIndexChanged), [=](int) {
        const QString currentBatchId = batchSelector->currentData().toString();
        batchLabel->setText(batchSummaryText(batchOptions->value(currentBatchId)));
        setHarvestTimeFromBatch(currentBatchId);
    });

    QHBoxLayout *contentLayout = new QHBoxLayout();
    contentLayout->setContentsMargins(0, 0, 0, 0);
    contentLayout->setSpacing(6);
    mainLayout->addLayout(contentLayout);

    // 创建标签用于显示画面
    QLabel *videoLabel = new QLabel(this);
    videoLabel->setFixedSize(500, 300);
    videoLabel->setAlignment(Qt::AlignCenter);
    videoLabel->setText("实时预览");
    videoLabel->setStyleSheet("background-color: #eef4f7; border: 1px solid #9db8c7;");

    contentLayout->addWidget(videoLabel);

    // 初始化网络管理器
    QNetworkAccessManager *manager = new QNetworkAccessManager(this);
    loadProductOptions(manager, productSelector, productOptions, productLabel);
    loadBatchOptions(manager, batchSelector, batchOptions, batchLabel, productSelector);

    connect(refreshProductsButton, &QPushButton::clicked, [=]() {
        loadProductOptions(manager, productSelector, productOptions, productLabel);
        loadBatchOptions(manager, batchSelector, batchOptions, batchLabel, productSelector);
    });

    QLabel *statusLabel = new QLabel("系统就绪", this);
    statusLabel->setFixedHeight(22);
    statusLabel->setAlignment(Qt::AlignVCenter | Qt::AlignLeft);
    statusLabel->setStyleSheet("background-color: #e9f3f7; border: 1px solid #aac3d0; font-size: 13px; color: #17465e;");
    mainLayout->addWidget(statusLabel);

    QSharedPointer<QString> currentRecordId(new QString());
    QSharedPointer<QString> selectedRecognitionProductTagId(new QString());
    QSharedPointer<QString> productConfirmedBy(new QString("operator"));
    QSharedPointer<bool> recognitionNeedsConfirmation(new bool(true));
    QSharedPointer<bool> recognitionCompleted(new bool(false));
    QSharedPointer<bool> qrReadyForCurrentRecord(new bool(false));

    // 定时器定期拉取帧
    QTimer *timer = new QTimer(this);
    QSharedPointer<bool> snapshotBusy(new bool(false));
    connect(timer, &QTimer::timeout, [=]() {
        if (*snapshotBusy) {
            return;
        }
        *snapshotBusy = true;
        QNetworkRequest request(QUrl(gServerBaseUrl + "/?action=snapshot&time=" + QString::number(QDateTime::currentMSecsSinceEpoch())));
        QNetworkReply *reply = manager->get(request);

        connect(reply, &QNetworkReply::finished, [=]() {
            *snapshotBusy = false;
            if (reply->error() == QNetworkReply::NoError) {
                QByteArray data = reply->readAll();
                QPixmap pixmap;
                pixmap.loadFromData(data);
                videoLabel->setPixmap(pixmap.scaled(videoLabel->size(), Qt::KeepAspectRatio));
            }
            reply->deleteLater();
        });
    });
    timer->start(gSnapshotIntervalMs); // 降低请求频率，避免开发板和摄像头服务端堆积请求

    // 右侧：按钮和照片显示
    QVBoxLayout *rightLayout = new QVBoxLayout();
    rightLayout->setContentsMargins(0, 0, 0, 0);
    rightLayout->setSpacing(2);

    // 添加按钮
    QPushButton *captureButton = new QPushButton("拍第 1 层", this);
    QPushButton *uploadButton = new QPushButton("上传", this);
    QPushButton *printButton = new QPushButton("打印", this);
    QPushButton *searchButton = new QPushButton("查询", this);
    QPushButton *resetButton = new QPushButton("重置", this);
    QPushButton *exitButton = new QPushButton("退出", this);
    QPushButton *retakeLayerButton = new QPushButton("重拍上层", this);
    QPushButton *recognizeButton = new QPushButton("重新识别", this);
    QPushButton *confirmRecommendationButton = new QPushButton("确认推荐", this);
    QPushButton *manualOverrideButton = new QPushButton("手动选择", this);
    QPushButton *completeButton = new QPushButton("生成二维码", this);
    recognizeButton->setText("重新识别");
    confirmRecommendationButton->setText("确认推荐");
    manualOverrideButton->setText("手动选择");

    QList<QPushButton *> buttons;
    buttons << captureButton << uploadButton << recognizeButton
            << confirmRecommendationButton << manualOverrideButton
            << completeButton << printButton << searchButton
            << resetButton << exitButton << retakeLayerButton;
    for (QPushButton *button : buttons) {
        button->setFixedHeight(24);
        button->setStyleSheet("font-size: 14px;");
    }
    retakeLayerButton->setEnabled(false);
    uploadButton->setEnabled(false);
    recognizeButton->setEnabled(false);
    confirmRecommendationButton->setEnabled(false);
    manualOverrideButton->setEnabled(false);
    completeButton->setEnabled(false);
    printButton->setEnabled(false);

    rightLayout->addWidget(captureButton);
    rightLayout->addWidget(uploadButton);
    rightLayout->addWidget(completeButton);
    rightLayout->addWidget(printButton);
    rightLayout->addWidget(searchButton);
    rightLayout->addWidget(resetButton);
    rightLayout->addWidget(exitButton);
    rightLayout->addWidget(retakeLayerButton);

    auto setRecognitionStatus = [=](const QString &text) {
        recognitionStatusLabel->setText("识别状态：" + text);
    };

    auto updateProductSelection = [=](const QString &productTagId) {
        const int index = productSelector->findData(productTagId);
        if (index >= 0) {
            productSelector->setCurrentIndex(index);
        }
    };

    auto postProductConfirmation = [=](const QString &confirmedBy) {
        if (currentRecordId->isEmpty()) {
            setRecognitionStatus("请先上传并识别");
            return;
        }

        QNetworkAccessManager *confirmationManager = new QNetworkAccessManager(this);
        QUrl confirmationUrl(gServerBaseUrl + "/api/records/" + *currentRecordId + "/product-confirmation");
        QNetworkRequest request(confirmationUrl);
        request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");

        QJsonObject json;
        json["product_tag_id"] = productSelector->currentData().toString();
        json["confirmed_by"] = confirmedBy;

        QNetworkReply *reply = confirmationManager->post(request, QJsonDocument(json).toJson());
        connect(reply, &QNetworkReply::finished, [=]() {
            if (reply->error() == QNetworkReply::NoError) {
                const QByteArray responseData = reply->readAll();
                QJsonParseError parseError;
                QJsonDocument doc = QJsonDocument::fromJson(responseData, &parseError);
                if (parseError.error == QJsonParseError::NoError && doc.isObject()) {
                    QJsonObject result = doc.object();
                    const QString confirmedTag = result.value("product_tag_id").toString();
                    if (!confirmedTag.isEmpty()) {
                        updateProductSelection(confirmedTag);
                        *selectedRecognitionProductTagId = confirmedTag;
                    }
                }
                *productConfirmedBy = confirmedBy;
                productConfirmCheck->setChecked(true);
                setRecognitionStatus(confirmedBy == "manual_override" ? "手动选择" : "已确认");
            } else {
                setRecognitionStatus("确认失败");
            }
            reply->deleteLater();
        });
    };

    auto requestRecognition = [=]() {
        if (currentRecordId->isEmpty()) {
            setRecognitionStatus("请先上传并识别");
            return;
        }

        setRecognitionStatus("正在识别...");
        QNetworkAccessManager *recognitionManager = new QNetworkAccessManager(this);
        QUrl recognizeUrl(gServerBaseUrl + "/api/recognize");
        QNetworkRequest request(recognizeUrl);
        request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");

        QJsonObject json;
        json["record_id"] = *currentRecordId;
        QNetworkReply *reply = recognitionManager->post(request, QJsonDocument(json).toJson());
        connect(reply, &QNetworkReply::finished, [=]() {
            if (reply->error() == QNetworkReply::NoError) {
                const QByteArray responseData = reply->readAll();
                QJsonParseError parseError;
                QJsonDocument doc = QJsonDocument::fromJson(responseData, &parseError);
                if (parseError.error == QJsonParseError::NoError && doc.isObject()) {
                    QJsonObject result = doc.object();
                    const QString suggestedTagId = result.value("suggested_product_tag_id").toString();
                    const bool needsConfirmation = result.value("requires_operator_confirmation").toBool(true);
                    const double confidence = result.value("confidence").toDouble(0.0);

                    *selectedRecognitionProductTagId = suggestedTagId;
                    *recognitionNeedsConfirmation = needsConfirmation;
                    if (!suggestedTagId.isEmpty()) {
                        updateProductSelection(suggestedTagId);
                    }

                    if (suggestedTagId.isEmpty()) {
                        setRecognitionStatus("未识别");
                        productConfirmCheck->setChecked(false);
                    } else if (needsConfirmation) {
                        setRecognitionStatus("请手动选择");
                        productConfirmCheck->setChecked(false);
                        *productConfirmedBy = "manual_override";
                    } else {
                        setRecognitionStatus("推荐");
                        productConfirmCheck->setChecked(true);
                        *productConfirmedBy = "auto_high_confidence";
                    }

                    qDebug() << "识别结果：" << suggestedTagId << "confidence=" << confidence
                             << "needs_confirmation=" << needsConfirmation;
                    confirmRecommendationButton->setEnabled(!suggestedTagId.isEmpty());
                    manualOverrideButton->setEnabled(true);
                    completeButton->setEnabled(true);
                    *recognitionCompleted = true;
                } else {
                    setRecognitionStatus("识别失败");
                    completeButton->setEnabled(true);
                }
            } else {
                setRecognitionStatus("识别失败");
                completeButton->setEnabled(true);
            }
            reply->deleteLater();
        });
    };

    connect(recognizeButton, &QPushButton::clicked, [=]() {
        requestRecognition();
    });

    connect(confirmRecommendationButton, &QPushButton::clicked, [=]() {
        if (currentRecordId->isEmpty()) {
            setRecognitionStatus("请先上传并识别");
            return;
        }
        *productConfirmedBy = "operator";
        productConfirmCheck->setChecked(true);
        postProductConfirmation("operator");
    });

    connect(manualOverrideButton, &QPushButton::clicked, [=]() {
        if (currentRecordId->isEmpty()) {
            setRecognitionStatus("请先上传并识别");
            return;
        }
        *productConfirmedBy = "manual_override";
        productConfirmCheck->setChecked(true);
        postProductConfirmation("manual_override");
    });

    // 将主界面和搜索界面添加到 QStackedWidget
        stackedWidget->addWidget(mainScene);     // Index 0
        stackedWidget->addWidget(searchScene);   // Index 1
        stackedWidget->addWidget(harvestTimeScene);

        // 设置 QStackedWidget 为主布局
            QVBoxLayout *centralLayout = new QVBoxLayout(this);
            centralLayout->addWidget(stackedWidget);
            setLayout(centralLayout);

            // 信号槽连接
            connect(searchButton, &QPushButton::clicked, [=]() {
                // 切换到搜索界面
                stackedWidget->setCurrentWidget(searchScene);
                qDebug() << "切换到搜索界面";
            });

            connect(searchScene, &searchscene::returnToMain, [=]() {
                // 切换回主界面
                stackedWidget->setCurrentWidget(mainScene);
                statusLabel->setText("系统就绪");
                qDebug() << "返回主界面";
            });

    QWidget *layerPreviewPanel = new QWidget(this);
    layerPreviewPanel->setFixedSize(240, 108);
    layerPreviewPanel->setStyleSheet("background-color: #eeeeee; border: 1px solid #808080;");
    QGridLayout *layerPreviewGrid = new QGridLayout(layerPreviewPanel);
    layerPreviewGrid->setContentsMargins(4, 4, 4, 4);
    layerPreviewGrid->setHorizontalSpacing(4);
    layerPreviewGrid->setVerticalSpacing(4);
    QSharedPointer<QList<QLabel *> > layerPreviewLabels(new QList<QLabel *>());
    rightLayout->addWidget(layerPreviewPanel);

    // 添加右侧布局到主布局
    contentLayout->addLayout(rightLayout);
    contentLayout->setAlignment(rightLayout, Qt::AlignTop);

    QSharedPointer<QStringList> layerPhotoPaths(new QStringList());

    auto previewColumnsForLayerCount = [=]() {
        const int count = layerCountSpin->value();
        if (count <= 2) {
            return count;
        }
        if (count <= 4) {
            return 2;
        }
        return 3;
    };

    auto nextLayerButtonText = [=]() {
        const int nextLayer = layerPhotoPaths->size() + 1;
        const int totalLayers = layerCountSpin->value();
        if (nextLayer > totalLayers) {
            return QString("拍照完成");
        }
        return QString("拍第 %1/%2 层").arg(nextLayer).arg(totalLayers);
    };

    auto rebuildLayerPreviewGrid = [=]() {
        while (QLayoutItem *item = layerPreviewGrid->takeAt(0)) {
            if (item->widget()) {
                item->widget()->deleteLater();
            }
            delete item;
        }
        layerPreviewLabels->clear();
        const int totalLayers = layerCountSpin->value();
        const int columns = previewColumnsForLayerCount();
        const int rows = (totalLayers + columns - 1) / columns;
        const int labelWidth = qMax(54, (232 - (columns - 1) * 4) / columns);
        const int labelHeight = qMax(28, (100 - (rows - 1) * 4) / rows);
        for (int i = 0; i < totalLayers; ++i) {
            QLabel *label = new QLabel(QString("第%1层").arg(i + 1), layerPreviewPanel);
            label->setAlignment(Qt::AlignCenter);
            label->setFixedSize(labelWidth, labelHeight);
            label->setStyleSheet("background-color: #ffffff; border: 1px solid #aac3d0; font-size: 12px; color: #476878;");
            layerPreviewGrid->addWidget(label, i / columns, i % columns);
            layerPreviewLabels->append(label);
        }
    };

    auto updateLayerProgress = [=]() {
        const int captured = layerPhotoPaths->size();
        const int totalLayers = layerCountSpin->value();
        const bool readyToUpload = layerPhotoPaths->size() == layerCountSpin->value();
        layerProgressLabel->setText(QString("已拍 %1/%2 层").arg(captured).arg(totalLayers));
        captureButton->setText(nextLayerButtonText());
        captureButton->setEnabled(captured < totalLayers);
        uploadButton->setEnabled(readyToUpload);
        retakeLayerButton->setEnabled(captured > 0);
        layerCountSpin->setEnabled(captured == 0);
        decreaseLayerCountButton->setEnabled(captured == 0 && totalLayers > layerCountSpin->minimum());
        increaseLayerCountButton->setEnabled(captured == 0 && totalLayers < layerCountSpin->maximum());
    };

    auto clearCurrentRecordState = [=]() {
        currentRecordId->clear();
        *qrReadyForCurrentRecord = false;
        recognizeButton->setEnabled(false);
        confirmRecommendationButton->setEnabled(false);
        manualOverrideButton->setEnabled(false);
        completeButton->setEnabled(false);
        printButton->setEnabled(false);
        setRecognitionStatus("未识别");
    };

    auto resetCaptureWorkflow = [=]() {
        layerPhotoPaths->clear();
        rebuildLayerPreviewGrid();
        updateLayerProgress();
    };

    connect(layerCountSpin, QOverload<int>::of(&QSpinBox::valueChanged), [=](int) {
        if (!layerPhotoPaths->isEmpty()) {
            return;
        }
        rebuildLayerPreviewGrid();
        updateLayerProgress();
    });
    connect(decreaseLayerCountButton, &QPushButton::clicked, [=]() {
        if (layerPhotoPaths->isEmpty()) {
            layerCountSpin->setValue(layerCountSpin->value() - 1);
        }
    });
    connect(increaseLayerCountButton, &QPushButton::clicked, [=]() {
        if (layerPhotoPaths->isEmpty()) {
            layerCountSpin->setValue(layerCountSpin->value() + 1);
        }
    });
    rebuildLayerPreviewGrid();
    updateLayerProgress();

    // 点击拍照
    connect(captureButton, &QPushButton::clicked, [=]() {
        const int totalLayers = layerCountSpin->value();
        const int nextLayer = layerPhotoPaths->size() + 1;
        if (nextLayer > totalLayers) {
            statusLabel->setText("分层照片已拍完，可上传");
            return;
        }

        statusLabel->setText(QString("正在拍第 %1/%2 层...").arg(nextLayer).arg(totalLayers));
        QNetworkRequest request(QUrl(gServerBaseUrl + "/?action=snapshot"));
        QNetworkReply *reply = manager->get(request);
        connect(reply, &QNetworkReply::finished, [=]() {
            if (reply->error() == QNetworkReply::NoError) {
                QByteArray imageData = reply->readAll();
                QPixmap pixmap;
                if (!pixmap.loadFromData(imageData)) {
                    statusLabel->setText(QString("第 %1 层照片加载失败").arg(nextLayer));
                    reply->deleteLater();
                    return;
                }

                QString layerToken = QString("layer_%1").arg(nextLayer, 2, 10, QChar('0'));
                QString filename = QDateTime::currentDateTime().toString("yyyyMMdd_HHmmss")
                                   + "_" + layerToken + ".jpg";
                QString filePath = QDir::tempPath() + "/" + filename;
                if (!pixmap.save(filePath, "JPG")) {
                    statusLabel->setText(QString("第 %1 层照片保存失败").arg(nextLayer));
                    reply->deleteLater();
                    return;
                }

                layerPhotoPaths->append(filePath);
                QLabel *preview = layerPreviewLabels->value(nextLayer - 1, nullptr);
                if (preview) {
                    preview->setPixmap(pixmap.scaled(preview->size(), Qt::KeepAspectRatio));
                }
                QFileInfo photoInfo(filePath);
                qDebug() << "第" << nextLayer << "层照片已保存：" << filePath
                         << "大小：" << photoInfo.size();
                updateLayerProgress();
                if (layerPhotoPaths->size() == totalLayers) {
                    statusLabel->setText(QString("已完成 %1 层拍照，可上传").arg(totalLayers));
                } else {
                    statusLabel->setText(QString("第 %1 层已拍，请装第 %2 层").arg(nextLayer).arg(nextLayer + 1));
                }
            } else {
                qDebug() << "拍照失败：" << reply->errorString();
                statusLabel->setText(QString("第 %1 层拍照失败").arg(nextLayer));
            }
            reply->deleteLater();
        });
    });

    connect(retakeLayerButton, &QPushButton::clicked, [=]() {
        if (layerPhotoPaths->isEmpty()) {
            statusLabel->setText("还没有可重拍的层");
            return;
        }
        const int layerNumber = layerPhotoPaths->size();
        layerPhotoPaths->removeLast();
        QLabel *preview = layerPreviewLabels->value(layerNumber - 1, nullptr);
        if (preview) {
            preview->clear();
            preview->setText(QString("第%1层").arg(layerNumber));
        }
        clearCurrentRecordState();
        updateLayerProgress();
        statusLabel->setText(QString("已撤销第 %1 层，请重新拍摄").arg(layerNumber));
    });



    // 点击上传
    connect(uploadButton, &QPushButton::clicked, [=]() {
        if (layerPhotoPaths->size() != layerCountSpin->value()) {
            statusLabel->setText(QString("请先完成 %1 层拍照，当前已拍 %2 层")
                                 .arg(layerCountSpin->value())
                                 .arg(layerPhotoPaths->size()));
            uploadButton->setEnabled(false);
            return;
        }

        const QString selectedProductTagId = productSelector->currentData().toString();
        const ProductOption selectedProduct = productOptions->value(selectedProductTagId);
        const QString selectedProductKind = selectedProduct.fruitKind.isEmpty()
                                            ? searchScene->selectedCategory()
                                            : selectedProduct.fruitKind;
        qDebug() << "上传时读取的产品：" << selectedProductTagId
                 << "种类：" << selectedProductKind;
        statusLabel->setText("正在上传分层照片...");
        uploadButton->setEnabled(false);
        *qrReadyForCurrentRecord = false;
        printButton->setEnabled(false);

        const QString harvestTime = harvestTimeEdit->dateTime().toString("yyyy-MM-dd HH:mm:ss");
        uploadPhotos(*layerPhotoPaths, [=](bool ok, const QJsonObject &uploadResult) {
            if (!ok) {
                updateLayerProgress();
                return;
            }

            const QString recordId = uploadResult.value("record_id").toString();
            *currentRecordId = recordId;
            *selectedRecognitionProductTagId = productSelector->currentData().toString();
            *productConfirmedBy = "operator";
            productConfirmCheck->setChecked(true);
            recognizeButton->setEnabled(!recordId.isEmpty());
            confirmRecommendationButton->setEnabled(false);
            manualOverrideButton->setEnabled(true);
            completeButton->setEnabled(!recordId.isEmpty());
            if (recordId.isEmpty()) {
                setRecognitionStatus("上传成功，等待记录号");
                return;
            }

            setRecognitionStatus("上传成功，已保留人工选择");
        }, statusLabel, harvestTime, selectedProductKind, selectedProductTagId);
    });

    connect(completeButton, &QPushButton::clicked, [=]() {
        if (currentRecordId->isEmpty()) {
            statusLabel->setText("请先完成上传和识别");
            return;
        }

        statusLabel->setText("正在生成二维码...");
        QNetworkAccessManager *manager = new QNetworkAccessManager(this);

        QUrl url(gServerBaseUrl + "/complete");
        QNetworkRequest request(url);
        request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");

        QJsonObject json;
        json["record_id"] = *currentRecordId;
        const QString selectedProductTagId = productSelector->currentData().toString();
        const ProductOption selectedProduct = productOptions->value(selectedProductTagId);
        const QString selectedBatchId = batchSelector->currentData().toString();
        const BatchOption selectedBatch = batchOptions->value(selectedBatchId);
        if (selectedBatchId.isEmpty()) {
            statusLabel->setText("请选择可打包批次");
            return;
        }
        const QString selectedProductKind = selectedProduct.fruitKind.isEmpty()
                                            ? searchScene->selectedCategory()
                                            : selectedProduct.fruitKind;
        json["kind"] = selectedProductKind;
        json["product_tag_id"] = productSelector->currentData().toString();
        json["batch_id"] = selectedBatchId;
        json["harvest_time"] = harvestTimeEdit->dateTime().isValid()
                               ? harvestTimeEdit->dateTime().toString("yyyy-MM-dd HH:mm:ss")
                               : selectedBatch.harvestTime;
        json["product_confirmed"] = productConfirmCheck->isChecked();
        json["product_confirmed_by"] = *productConfirmedBy;
        QJsonDocument doc(json);
        QByteArray body = doc.toJson();

        QNetworkReply *reply = manager->post(request, body);
        connect(reply, &QNetworkReply::finished, [=]() {
            if (reply->error() == QNetworkReply::NoError) {
                QByteArray responseData = reply->readAll();
                QPixmap pixmap;
                if (pixmap.loadFromData(responseData)) {
                    statusLabel->setText("二维码已生成，可打印/查询");
                    *qrReadyForCurrentRecord = true;
                    printButton->setEnabled(true);
                    qDebug() << "二维码接收成功";
                    QString savePath = "/root/test/test.jpg";
                    if (pixmap.save(savePath, "JPG")) {
                        qDebug() << "二维码成功保存到文件：" << savePath;
                    } else {
                        qDebug() << "二维码保存到文件失败";
                    }
                } else {
                    qDebug() << "二维码加载失败：接收到的数据无法转换为图片";
                    statusLabel->setText("二维码生成失败");
                    *qrReadyForCurrentRecord = false;
                    printButton->setEnabled(false);
                }
            } else {
                qDebug() << "生成二维码失败：" << reply->errorString();
                statusLabel->setText("二维码生成失败");
                *qrReadyForCurrentRecord = false;
                printButton->setEnabled(false);
            }
            reply->deleteLater();
        });
    });

    // 点击重置
    connect(resetButton, &QPushButton::clicked, [=]() {
        statusLabel->setText("正在重置...");
        QNetworkAccessManager *manager = new QNetworkAccessManager(this);

        // 服务器重置接口
        QUrl url(gServerBaseUrl + "/reset");
        QNetworkRequest request(url);

        // 发送 POST 请求
        QNetworkReply *reply = manager->post(request, QByteArray());

        connect(reply, &QNetworkReply::finished, [=]() {
            if (reply->error() == QNetworkReply::NoError) {
                qDebug() << "任务重置成功，已通知服务器删除本次拍摄照片";

                resetCaptureWorkflow();
                currentRecordId->clear();
                *qrReadyForCurrentRecord = false;
                completeButton->setEnabled(false);
                printButton->setEnabled(false);
                statusLabel->setText("已重置");
            } else {
                qDebug() << "重置任务失败：" << reply->errorString();
                statusLabel->setText("重置失败");
            }
            reply->deleteLater();
        });
    });

    // 点击打印
    connect(printButton, &QPushButton::clicked, [=]() {
        if (currentRecordId->isEmpty() || !*qrReadyForCurrentRecord) {
            statusLabel->setText("请先为当前记录生成二维码");
            printButton->setEnabled(false);
            return;
        }
        statusLabel->setText("正在发送打印请求...");
        QUrl url(gServerBaseUrl + "/print");
        QNetworkRequest request(url);
        request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
        QJsonObject json;
        json["record_id"] = *currentRecordId;
        QNetworkReply *reply = manager->post(request, QJsonDocument(json).toJson());

        connect(reply, &QNetworkReply::finished, [=]() {
            const QByteArray responseData = reply->readAll();
            if (reply->error() == QNetworkReply::NoError) {
                qDebug() << "打印请求已发送到 Windows 服务端：" << responseData;
                statusLabel->setText("打印成功，1.5秒后自动重置");
                printButton->setEnabled(false);
                loadBatchOptions(manager, batchSelector, batchOptions, batchLabel, productSelector);
                QTimer::singleShot(1500, [=]() {
                    resetButton->click();
                });
            } else {
                qDebug() << "打印请求失败：" << reply->errorString()
                         << responseData;
                statusLabel->setText("打印请求失败");
            }
            reply->deleteLater();
        });
    });

    connect(exitButton, &QPushButton::clicked, this, &QWidget::close);
}

void mainscene::uploadPhoto(const QString &filePath, QLabel *statusLabel) {
    QStringList photoPaths;
    photoPaths << filePath;
    uploadPhotos(photoPaths, std::function<void(bool, const QJsonObject &)>(), statusLabel);
}

void mainscene::uploadPhotos(const QStringList &filePaths,
                             const std::function<void(bool, const QJsonObject &)> &finished,
                             QLabel *statusLabel,
                             const QString &harvestTime,
                             const QString &kind,
                             const QString &productTagId) {
    if (filePaths.isEmpty()) {
        if (statusLabel) {
            statusLabel->setText("没有可上传的照片");
        }
        if (finished) {
            finished(false, QJsonObject());
        }
        return;
    }

    QNetworkAccessManager *uploadManager = new QNetworkAccessManager(this);
    QUrl uploadUrl(gServerBaseUrl + "/upload");
    QNetworkRequest request(uploadUrl);

    QHttpMultiPart *multiPart = new QHttpMultiPart(QHttpMultiPart::FormDataType, this);

    const QString normalizedHarvestTime = harvestTime.trimmed();
    if (!normalizedHarvestTime.isEmpty()) {
        QHttpPart harvestPart;
        harvestPart.setHeader(QNetworkRequest::ContentDispositionHeader,
                              QVariant("form-data; name=\"harvest_time\""));
        harvestPart.setBody(normalizedHarvestTime.toUtf8());
        multiPart->append(harvestPart);
    }

    const QString normalizedKind = kind.trimmed();
    if (!normalizedKind.isEmpty()) {
        QHttpPart kindPart;
        kindPart.setHeader(QNetworkRequest::ContentDispositionHeader,
                           QVariant("form-data; name=\"kind\""));
        kindPart.setBody(normalizedKind.toUtf8());
        multiPart->append(kindPart);
    }

    const QString normalizedProductTagId = productTagId.trimmed();
    if (!normalizedProductTagId.isEmpty()) {
        QHttpPart productTagPart;
        productTagPart.setHeader(QNetworkRequest::ContentDispositionHeader,
                                 QVariant("form-data; name=\"product_tag_id\""));
        productTagPart.setBody(normalizedProductTagId.toUtf8());
        multiPart->append(productTagPart);
    }

    qDebug() << "准备上传照片数量：" << filePaths.size();
    for (const QString &filePath : filePaths) {
        QHttpPart filePart;
        filePart.setHeader(QNetworkRequest::ContentDispositionHeader,
                           QVariant("form-data; name=\"file\"; filename=\"" + QFileInfo(filePath).fileName() + "\""));

        QFile *file = new QFile(filePath);
        if (!file->open(QIODevice::ReadOnly)) {
            qDebug() << "无法打开文件：" << filePath;
            if (statusLabel) {
                statusLabel->setText("照片读取失败");
            }
            delete file;
            delete multiPart;
            if (finished) {
                finished(false, QJsonObject());
            }
            return;
        }
        qDebug() << "上传照片文件：" << filePath << "大小：" << file->size();
        filePart.setBodyDevice(file);
        file->setParent(multiPart);
        multiPart->append(filePart);
    }

    QNetworkReply *reply = uploadManager->post(request, multiPart);
    multiPart->setParent(reply);

    connect(reply, &QNetworkReply::finished, [=]() {
        if (reply->error() == QNetworkReply::NoError) {
            const QByteArray responseData = reply->readAll();
            QJsonObject uploadResult;
            QJsonParseError parseError;
            QJsonDocument doc = QJsonDocument::fromJson(responseData, &parseError);
            if (parseError.error == QJsonParseError::NoError && doc.isObject()) {
                uploadResult = doc.object();
            }
            qDebug() << "照片上传成功：" << responseData;
            if (statusLabel) {
                statusLabel->setText("分层照片已上传");
            }
            if (finished) {
                finished(true, uploadResult);
            }
        } else {
            qDebug() << "照片上传失败：" << reply->errorString();
            if (statusLabel) {
                statusLabel->setText("上传失败");
            }
            if (finished) {
                finished(false, QJsonObject());
            }
        }
        reply->deleteLater();
    });
}

mainscene::~mainscene()
{
    delete ui;
}
