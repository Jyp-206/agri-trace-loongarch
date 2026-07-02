#include "searchscene.h"
#include "ui_searchscene.h"

namespace {
const QString kFallbackServerBaseUrl = "http://192.168.1.16:8080";
}

searchscene::searchscene(const QString &serverBaseUrl, QWidget *parent) :
    QWidget(parent),
    ui(new Ui::searchscene),
    networkManager(new QNetworkAccessManager(this))
{
    ui->setupUi(this);
    setFixedSize(800, 480);
    setServerBaseUrl(serverBaseUrl);
    setWindowTitle("历史记录查询");

    // 创建主布局
    QVBoxLayout *mainLayout = new QVBoxLayout(this);
    mainLayout->setContentsMargins(10, 8, 10, 8);
    mainLayout->setSpacing(6);

    qDebug() << QCoreApplication::libraryPaths();

    QLabel *titleLabel = new QLabel("历史记录查询", this);
    titleLabel->setAlignment(Qt::AlignCenter);
    titleLabel->setFixedHeight(28);
    titleLabel->setStyleSheet("font-size: 20px; font-weight: bold; color: #16384f;");
    mainLayout->addWidget(titleLabel);

    // 上部区域 - 查询条件
    QHBoxLayout *queryLayout = new QHBoxLayout();
    queryLayout->setSpacing(5);

    queryLayout->addWidget(new QLabel("种类："));
    categoryCombo = new QComboBox(this);
    categoryCombo->addItem("全部");
    categoryCombo->setFixedWidth(110);
    queryLayout->addWidget(categoryCombo);

    queryButton = new QPushButton("查询", this);
    queryButton->setFixedSize(66, 32);
    connect(queryButton, &QPushButton::clicked, this, &searchscene::queryResults);
    queryLayout->addWidget(queryButton);

    queryLayout->addStretch(1);

    reprintButton = new QPushButton("重新打印", this);
    reprintButton->setFixedSize(80, 32);
    connect(reprintButton, &QPushButton::clicked, this, &searchscene::reprintSelected);
    queryLayout->addWidget(reprintButton);

    exitButton = new QPushButton("返回", this);
    exitButton->setFixedSize(66, 32);
    queryLayout->addWidget(exitButton);

    // 添加查询条件布局
    mainLayout->addLayout(queryLayout);

    // 中部区域 - 查询结果总数目
    resultCountLabel = new QLabel("查询结果总数：0", this);
    resultCountLabel->setAlignment(Qt::AlignVCenter | Qt::AlignLeft);
    resultCountLabel->setFixedHeight(26);
    resultCountLabel->setStyleSheet("background-color: #e9f3f7; border: 1px solid #aac3d0; font-size: 13px; color: #17465e;");
    mainLayout->addWidget(resultCountLabel);

    // 下部区域 - 查询结果表格
    resultTable = new QTableWidget(this);
    resultTable->setColumnCount(4);
    resultTable->setHorizontalHeaderLabels({"ID", "种类", "上传时间", "二维码文件"});

    // 设置表格的滚动策略
    resultTable->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
    resultTable->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);

    // 设置表格列宽，适配 800x480 展示屏
    resultTable->horizontalHeader()->setSectionResizeMode(QHeaderView::Fixed);
    resultTable->setColumnWidth(0, 70);
    resultTable->setColumnWidth(1, 90);
    resultTable->setColumnWidth(2, 210);
    resultTable->horizontalHeader()->setSectionResizeMode(3, QHeaderView::Stretch);
    resultTable->horizontalHeader()->setStretchLastSection(true);
    resultTable->verticalHeader()->setDefaultSectionSize(28);
    resultTable->verticalHeader()->setSectionResizeMode(QHeaderView::Fixed);

    // 设置显示行号
    resultTable->verticalHeader()->setVisible(true);

    // 设置是否允许选中整行
    resultTable->setSelectionBehavior(QAbstractItemView::SelectRows);
    resultTable->setEditTriggers(QAbstractItemView::NoEditTriggers);  // 禁止编辑
    resultTable->setAlternatingRowColors(true); // 设置交替行颜色
    resultTable->setStyleSheet("background-color: #ffffff; alternate-background-color: #eef6fa; gridline-color: #d5e3eb;");
    mainLayout->addWidget(resultTable, 1);

    setLayout(mainLayout);

    // 点击返回按钮发出信号
    connect(exitButton, &QPushButton::clicked, this, &searchscene::returnToMain);
}



searchscene::~searchscene() {
}

void searchscene::setServerBaseUrl(const QString &value) {
    serverBaseUrl = value.trimmed();
    if (serverBaseUrl.isEmpty()) {
        serverBaseUrl = kFallbackServerBaseUrl;
    }
    while (serverBaseUrl.endsWith('/')) {
        serverBaseUrl.chop(1);
    }
    qDebug() << "查询服务端地址：" << serverBaseUrl;
    loadCategories();
}

void searchscene::reprintSelected() {
    const int row = resultTable->currentRow();
    if (row < 0) {
        resultCountLabel->setText("请先选择一条记录");
        return;
    }
    const QString recordId = resultTable->item(row, 0)->text();
    if (recordId.isEmpty()) {
        resultCountLabel->setText("记录 ID 为空");
        return;
    }
    resultCountLabel->setText("正在重新打印...");
    QUrl url(serverBaseUrl + "/print");
    QNetworkRequest request(url);
    request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    QJsonObject json;
    json["record_id"] = recordId;
    QNetworkReply *reply = networkManager->post(request, QJsonDocument(json).toJson());
    connect(reply, &QNetworkReply::finished, [=]() {
        if (reply->error() == QNetworkReply::NoError) {
            QJsonDocument doc = QJsonDocument::fromJson(reply->readAll());
            if (doc.isObject() && doc.object().value("ok").toBool(false)) {
                resultCountLabel->setText("重新打印成功：" + recordId);
            } else {
                QString err = doc.isObject() ? doc.object().value("error").toString("未知错误") : "响应异常";
                resultCountLabel->setText("打印失败：" + err);
            }
        } else {
            resultCountLabel->setText("重新打印失败：" + reply->errorString());
        }
        reply->deleteLater();
    });
}

void searchscene::loadCategories() {
    QNetworkRequest request(QUrl(serverBaseUrl + "/api/products"));
    QNetworkReply *reply = networkManager->get(request);
    connect(reply, &QNetworkReply::finished, [=]() {
        if (reply->error() != QNetworkReply::NoError) {
            reply->deleteLater();
            return;
        }
        QJsonDocument doc = QJsonDocument::fromJson(reply->readAll());
        if (!doc.isObject()) { reply->deleteLater(); return; }
        QJsonArray products = doc.object().value("products").toArray();
        QStringList kinds;
        for (const QJsonValue &v : products) {
            QString kind = v.toObject().value("fruit_kind").toString();
            if (!kind.isEmpty() && !kinds.contains(kind)) {
                kinds.append(kind);
            }
        }
        const QString prev = categoryCombo->currentText();
        categoryCombo->clear();
        categoryCombo->addItem("全部");
        for (const QString &k : kinds) {
            categoryCombo->addItem(k);
        }
        int idx = categoryCombo->findText(prev);
        if (idx >= 0) categoryCombo->setCurrentIndex(idx);
        reply->deleteLater();
    });
}

void searchscene::queryResults() {
    // 清空表格数据
    resultTable->clearContents();
    resultTable->setRowCount(0);
    resultCountLabel->setText("查询中...");

    // 获取查询条件
    QString category = categoryCombo->currentText();

    QUrl url(serverBaseUrl + "/records");
    QUrlQuery query;
    query.addQueryItem("limit", "50");
    if (category != "全部") {
        query.addQueryItem("kind", category);
    } else {
        query.addQueryItem("kind", "全部");
    }
    url.setQuery(query);

    QNetworkRequest request(url);
    QNetworkReply *reply = networkManager->get(request);

    connect(reply, &QNetworkReply::finished, [=]() {
        const QByteArray responseData = reply->readAll();
        if (reply->error() != QNetworkReply::NoError) {
            qDebug() << "HTTP 查询失败：" << reply->errorString() << responseData;
            resultCountLabel->setText("查询失败，请检查服务端");
            reply->deleteLater();
            return;
        }

        QJsonParseError parseError;
        QJsonDocument doc = QJsonDocument::fromJson(responseData, &parseError);
        if (parseError.error != QJsonParseError::NoError || !doc.isObject()) {
            qDebug() << "HTTP 查询响应 JSON 解析失败：" << parseError.errorString() << responseData;
            resultCountLabel->setText("查询失败，请检查服务端");
            reply->deleteLater();
            return;
        }

        QJsonObject root = doc.object();
        if (!root.value("ok").toBool(false) || !root.value("records").isArray()) {
            qDebug() << "HTTP 查询响应格式异常：" << responseData;
            resultCountLabel->setText("查询失败，请检查服务端");
            reply->deleteLater();
            return;
        }

        QJsonArray records = root.value("records").toArray();
        for (const QJsonValue &value : records) {
            QJsonObject item = value.toObject();
            int row = resultTable->rowCount();
            resultTable->insertRow(row);
            resultTable->setItem(row, 0, new QTableWidgetItem(item.value("id").toString()));
            QString productName = item.value("display_name").toString(item.value("kind").toString("unknown"));
            resultTable->setItem(row, 1, new QTableWidgetItem(productName));
            resultTable->setItem(row, 2, new QTableWidgetItem(item.value("upload_time").toString()));
            resultTable->setItem(row, 3, new QTableWidgetItem(item.value("qr_file").toString()));
        }

        resultCountLabel->setText(QString("查询结果总数：%1").arg(records.size()));
        qDebug() << "HTTP 查询完成，记录数：" << records.size();
        reply->deleteLater();
    });


}
