QT       += core gui
QT       += multimedia
QT       += multimediawidgets
QT       += widgets sql


greaterThan(QT_MAJOR_VERSION, 4): QT += widgets

CONFIG += c++11

# You can make your code fail to compile if it uses deprecated APIs.
# In order to do so, uncomment the following line.
#DEFINES += QT_DISABLE_DEPRECATED_BEFORE=0x060000    # disables all the APIs deprecated before Qt 6.0.0

SOURCES += \
    main.cpp \
    mainscene.cpp \
    searchscene.cpp

HEADERS += \
    mainscene.h \
    searchscene.h

FORMS += \
    mainscene.ui \
    searchscene.ui

RESOURCES += \
    resources.qrc


# Default rules for deployment.
qnx: target.path = /tmp/$${TARGET}/bin
else: unix:!android: target.path = /opt/$${TARGET}/bin
!isEmpty(target.path): INSTALLS += target

# ONNX Runtime
# INCLUDEPATH += /usr/local/include/onnxruntime
# LIBS += -L/usr/local/lib -lonnxruntime

# OpenCV
# CONFIG += link_pkgconfig
# PKGCONFIG += opencv

RESOURCES +=

