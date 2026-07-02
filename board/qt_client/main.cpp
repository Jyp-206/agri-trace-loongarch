#include "mainscene.h"
#include "searchscene.h"

#include <QApplication>
#include <QCoreApplication>


int main(int argc, char *argv[])
{
    QApplication a(argc, argv);

    // 设置环境变量
    // 设置环境变量
    qputenv("ODBCINI", "/usr/local/etc/odbc.ini");
    qputenv("ODBCSYSINI", "/usr/local/etc");
//    qputenv("LD_LIBRARY_PATH", "/dm8/dmdbms/bin");

    // 输出环境变量，确认设置成功
    qDebug() << "ODBCINI:" << qgetenv("ODBCINI");
    qDebug() << "ODBCSYSINI:" << qgetenv("ODBCSYSINI");
    qDebug() << "LD_LIBRARY_PATH:" << qgetenv("LD_LIBRARY_PATH");
    QProcessEnvironment env = QProcessEnvironment::systemEnvironment();

    mainscene w;
    w.show();
    return a.exec();
}
