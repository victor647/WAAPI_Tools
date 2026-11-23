# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'EventMediaDetail.ui'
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
    QLabel, QSizePolicy, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget)

class Ui_EventMediaDetail(object):
    def setupUi(self, EventMediaDetail):
        if not EventMediaDetail.objectName():
            EventMediaDetail.setObjectName(u"EventMediaDetail")
        EventMediaDetail.resize(1100, 500)
        EventMediaDetail.setMinimumSize(QSize(640, 320))
        self.verticalLayout = QVBoxLayout(EventMediaDetail)
        self.verticalLayout.setObjectName(u"verticalLayout")
        self.lblTitle = QLabel(EventMediaDetail)
        self.lblTitle.setObjectName(u"lblTitle")
        self.lblTitle.setWordWrap(True)

        self.verticalLayout.addWidget(self.lblTitle)

        self.lblSummary = QLabel(EventMediaDetail)
        self.lblSummary.setObjectName(u"lblSummary")
        self.lblSummary.setWordWrap(True)

        self.verticalLayout.addWidget(self.lblSummary)

        self.tblMediaDetails = QTableWidget(EventMediaDetail)
        if (self.tblMediaDetails.columnCount() < 4):
            self.tblMediaDetails.setColumnCount(4)
        __qtablewidgetitem = QTableWidgetItem()
        self.tblMediaDetails.setHorizontalHeaderItem(0, __qtablewidgetitem)
        __qtablewidgetitem1 = QTableWidgetItem()
        self.tblMediaDetails.setHorizontalHeaderItem(1, __qtablewidgetitem1)
        __qtablewidgetitem2 = QTableWidgetItem()
        self.tblMediaDetails.setHorizontalHeaderItem(2, __qtablewidgetitem2)
        __qtablewidgetitem3 = QTableWidgetItem()
        self.tblMediaDetails.setHorizontalHeaderItem(3, __qtablewidgetitem3)
        self.tblMediaDetails.setObjectName(u"tblMediaDetails")
        self.tblMediaDetails.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tblMediaDetails.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tblMediaDetails.setAlternatingRowColors(True)
        self.tblMediaDetails.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tblMediaDetails.setWordWrap(False)
        self.tblMediaDetails.verticalHeader().setVisible(False)

        self.verticalLayout.addWidget(self.tblMediaDetails)


        self.retranslateUi(EventMediaDetail)

        QMetaObject.connectSlotsByName(EventMediaDetail)
    # setupUi

    def retranslateUi(self, EventMediaDetail):
        EventMediaDetail.setWindowTitle(QCoreApplication.translate("EventMediaDetail", u"EventMedia \u8be6\u60c5", None))
        self.lblTitle.setText(QCoreApplication.translate("EventMediaDetail", u"Event", None))
        self.lblSummary.setText(QCoreApplication.translate("EventMediaDetail", u"\u6c47\u603b", None))
        ___qtablewidgetitem = self.tblMediaDetails.horizontalHeaderItem(0)
        ___qtablewidgetitem.setText(QCoreApplication.translate("EventMediaDetail", u"ShortName", None))
        ___qtablewidgetitem1 = self.tblMediaDetails.horizontalHeaderItem(1)
        ___qtablewidgetitem1.setText(QCoreApplication.translate("EventMediaDetail", u"Path", None))
        ___qtablewidgetitem2 = self.tblMediaDetails.horizontalHeaderItem(2)
        ___qtablewidgetitem2.setText(QCoreApplication.translate("EventMediaDetail", u"WAV \u5927\u5c0f", None))
        ___qtablewidgetitem3 = self.tblMediaDetails.horizontalHeaderItem(3)
        ___qtablewidgetitem3.setText(QCoreApplication.translate("EventMediaDetail", u"WEM \u5927\u5c0f", None))
    # retranslateUi

