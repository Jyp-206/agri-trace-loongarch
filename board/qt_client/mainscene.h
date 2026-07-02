#ifndef MAINSCENE_H
#define MAINSCENE_H

#include <QWidget>
#include <QVBoxLayout>
#include <QHBoxLayout>
#include <QPushButton>
#include <QLabel>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QHttpMultiPart>
#include <QPixmap>
#include <QImage>
#include <QTimer>
#include <QDateTime>
#include <QDateTimeEdit>
#include <QUrl>
#include <QFile>
#include <QFileInfo>
#include <QDir>
#include <QProcess>
#include <QDebug>
#include <QStandardPaths>
#include <QDirIterator>
#include <QJsonObject>
#include <QJsonDocument>
#include <QStringList>

#include <QMainWindow>
#include <QStackedWidget>
#include "searchscene.h"

#include <functional>


QT_BEGIN_NAMESPACE
namespace Ui { class mainscene; }
QT_END_NAMESPACE

class mainscene : public QWidget
{
    Q_OBJECT

public:
    mainscene(QWidget *parent = nullptr);
    void uploadPhoto(const QString &filepath, QLabel *statusLabel = nullptr);
    void uploadPhotos(const QStringList &filePaths,
                      const std::function<void(bool, const QJsonObject &)> &finished,
                      QLabel *statusLabel = nullptr,
                      const QString &harvestTime = QString(),
                      const QString &kind = QString(),
                      const QString &productTagId = QString());
    QString dumpModelResourceToTemp();
    ~mainscene();

private:
    Ui::mainscene *ui;
    QStackedWidget *stackedWidget; // 用于切换界面
    QWidget *mainScene; // 主界面
    searchscene *searchScene; // 搜索界面

    void setupUI();
        void setupConnections();

};
#endif // MAINSCENE_H
