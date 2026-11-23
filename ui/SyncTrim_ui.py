# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'SyncTrim.ui'
##
## Created by: Qt User Interface Compiler version 6.11.2
##
## WARNING! All changes made in this file will be lost when recompiling UI file!
################################################################################

from PySide6.QtCore import (QCoreApplication, QDate, QDateTime, QLocale,
    QMetaObject, QObject, QPoint, QRect,
    QSize, QTime, QUrl, Qt)
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QCursor,
    QFont, QFontDatabase, QGradient, QIcon,
    QImage, QKeySequence, QLinearGradient, QPainter,
    QPalette, QPixmap, QRadialGradient, QTransform)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QHeaderView,
    QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget)

class Ui_SyncTrim(object):
    def setupUi(self, SyncTrim):
        if not SyncTrim.objectName():
            SyncTrim.setObjectName(u"SyncTrim")
        SyncTrim.resize(960, 540)
        self.verticalLayout = QVBoxLayout(SyncTrim)
        self.verticalLayout.setObjectName(u"verticalLayout")
        self.tblTrimInfo = QTableWidget(SyncTrim)
        self.tblTrimInfo.setObjectName(u"tblTrimInfo")
        self.tblTrimInfo.setAlternatingRowColors(True)
        self.tblTrimInfo.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tblTrimInfo.setEditTriggers(QAbstractItemView.NoEditTriggers)

        self.verticalLayout.addWidget(self.tblTrimInfo)


        self.retranslateUi(SyncTrim)

        QMetaObject.connectSlotsByName(SyncTrim)
    # setupUi

    def retranslateUi(self, SyncTrim):
        SyncTrim.setWindowTitle(QCoreApplication.translate("SyncTrim", u"\u540c\u6b65\u88c1\u526a", None))
    # retranslateUi

