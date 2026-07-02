#ifndef SEARCHSCENE_H
#define SEARCHSCENE_H

#include <QWidget>
#include <QApplication>
#include <QVBoxLayout>
#include <QHBoxLayout>
#include <QLabel>
#include <QComboBox>
#include <QPushButton>
#include <QTableWidget>
#include <QTableWidgetItem>
#include <QDateTime>
#include <QStackedWidget>
#include <QHeaderView>
#include <QDebug>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QUrl>
#include <QUrlQuery>
#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonArray>

namespace Ui {
class searchscene;
}

class searchscene : public QWidget
{
    Q_OBJECT

public:
    explicit searchscene(const QString &serverBaseUrl = QString(), QWidget *parent = nullptr);
    void setServerBaseUrl(const QString &serverBaseUrl);
    QString selectedCategory() const {
            return categoryCombo->currentText();
        }
    ~searchscene();

private:
    Ui::searchscene *ui;
    QComboBox *categoryCombo;
    QPushButton *queryButton;
    QLabel *resultCountLabel;
    QTableWidget *resultTable;
    QPushButton *exitButton;
    QPushButton *reprintButton;
    QNetworkAccessManager *networkManager;
    QString serverBaseUrl;

    void queryResults();
    void reprintSelected();
    void loadCategories();

signals:
    void returnToMain(); // 信号通知返回主界面
};

#endif // SEARCHSCENE_H
