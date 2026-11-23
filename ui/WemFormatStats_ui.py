# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'WemFormatStats.ui'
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
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QPushButton,
    QSizePolicy, QStatusBar, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget)

class Ui_WemFormatStats(object):
    def setupUi(self, WemFormatStats):
        if not WemFormatStats.objectName():
            WemFormatStats.setObjectName(u"WemFormatStats")
        WemFormatStats.resize(900, 650)
        self.mainLayout = QVBoxLayout(WemFormatStats)
        self.mainLayout.setObjectName(u"mainLayout")
        self.folderRow = QHBoxLayout()
        self.folderRow.setObjectName(u"folderRow")
        self.lblFolder = QLabel(WemFormatStats)
        self.lblFolder.setObjectName(u"lblFolder")

        self.folderRow.addWidget(self.lblFolder)

        self.iptFolder = QLineEdit(WemFormatStats)
        self.iptFolder.setObjectName(u"iptFolder")

        self.folderRow.addWidget(self.iptFolder)

        self.btnChooseFolder = QPushButton(WemFormatStats)
        self.btnChooseFolder.setObjectName(u"btnChooseFolder")

        self.folderRow.addWidget(self.btnChooseFolder)

        self.btnScan = QPushButton(WemFormatStats)
        self.btnScan.setObjectName(u"btnScan")

        self.folderRow.addWidget(self.btnScan)

        self.btnExportCsv = QPushButton(WemFormatStats)
        self.btnExportCsv.setObjectName(u"btnExportCsv")

        self.folderRow.addWidget(self.btnExportCsv)


        self.mainLayout.addLayout(self.folderRow)

        self.tblWems = QTableWidget(WemFormatStats)
        if (self.tblWems.columnCount() < 8):
            self.tblWems.setColumnCount(8)
        __qtablewidgetitem = QTableWidgetItem()
        self.tblWems.setHorizontalHeaderItem(0, __qtablewidgetitem)
        __qtablewidgetitem1 = QTableWidgetItem()
        self.tblWems.setHorizontalHeaderItem(1, __qtablewidgetitem1)
        __qtablewidgetitem2 = QTableWidgetItem()
        self.tblWems.setHorizontalHeaderItem(2, __qtablewidgetitem2)
        __qtablewidgetitem3 = QTableWidgetItem()
        self.tblWems.setHorizontalHeaderItem(3, __qtablewidgetitem3)
        __qtablewidgetitem4 = QTableWidgetItem()
        self.tblWems.setHorizontalHeaderItem(4, __qtablewidgetitem4)
        __qtablewidgetitem5 = QTableWidgetItem()
        self.tblWems.setHorizontalHeaderItem(5, __qtablewidgetitem5)
        __qtablewidgetitem6 = QTableWidgetItem()
        self.tblWems.setHorizontalHeaderItem(6, __qtablewidgetitem6)
        __qtablewidgetitem7 = QTableWidgetItem()
        self.tblWems.setHorizontalHeaderItem(7, __qtablewidgetitem7)
        self.tblWems.setObjectName(u"tblWems")
        self.tblWems.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tblWems.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tblWems.setAlternatingRowColors(True)
        self.tblWems.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tblWems.setSortingEnabled(True)
        self.tblWems.setWordWrap(False)
        self.tblWems.verticalHeader().setVisible(False)

        self.mainLayout.addWidget(self.tblWems)

        self.statusbar = QStatusBar(WemFormatStats)
        self.statusbar.setObjectName(u"statusbar")

        self.mainLayout.addWidget(self.statusbar)


        self.retranslateUi(WemFormatStats)

        QMetaObject.connectSlotsByName(WemFormatStats)
    # setupUi

    def retranslateUi(self, WemFormatStats):
        WemFormatStats.setWindowTitle(QCoreApplication.translate("WemFormatStats", u"WEM \u683c\u5f0f\u7edf\u8ba1", None))
        self.lblFolder.setText(QCoreApplication.translate("WemFormatStats", u"\u6587\u4ef6\u5939", None))
        self.iptFolder.setPlaceholderText(QCoreApplication.translate("WemFormatStats", u"\u9009\u62e9\u6216\u8f93\u5165\u5305\u542b WEM \u6587\u4ef6\u7684\u6587\u4ef6\u5939", None))
        self.btnChooseFolder.setText(QCoreApplication.translate("WemFormatStats", u"\u9009\u62e9...", None))
#if QT_CONFIG(tooltip)
        self.btnScan.setToolTip(QCoreApplication.translate("WemFormatStats", u"\u9012\u5f52\u626b\u63cf\u6240\u9009\u6587\u4ef6\u5939\u4e2d\u7684\u6240\u6709 .wem \u6587\u4ef6\u5e76\u8bfb\u53d6 RIFF/fmt \u4fe1\u606f\u3002", None))
#endif // QT_CONFIG(tooltip)
        self.btnScan.setText(QCoreApplication.translate("WemFormatStats", u"\u7edf\u8ba1", None))
#if QT_CONFIG(tooltip)
        self.btnExportCsv.setToolTip(QCoreApplication.translate("WemFormatStats", u"\u628a\u5f53\u524d\u8868\u683c\u5185\u5bb9\u5bfc\u51fa\u4e3a CSV \u6587\u4ef6\u3002", None))
#endif // QT_CONFIG(tooltip)
        self.btnExportCsv.setText(QCoreApplication.translate("WemFormatStats", u"\u5bfc\u51fa CSV", None))
        ___qtablewidgetitem = self.tblWems.horizontalHeaderItem(0)
        ___qtablewidgetitem.setText(QCoreApplication.translate("WemFormatStats", u"\u6587\u4ef6\u540d", None))
        ___qtablewidgetitem1 = self.tblWems.horizontalHeaderItem(1)
        ___qtablewidgetitem1.setText(QCoreApplication.translate("WemFormatStats", u"\u5927\u5c0f", None))
        ___qtablewidgetitem2 = self.tblWems.horizontalHeaderItem(2)
        ___qtablewidgetitem2.setText(QCoreApplication.translate("WemFormatStats", u"\u683c\u5f0f", None))
        ___qtablewidgetitem3 = self.tblWems.horizontalHeaderItem(3)
        ___qtablewidgetitem3.setText(QCoreApplication.translate("WemFormatStats", u"\u58f0\u9053", None))
        ___qtablewidgetitem4 = self.tblWems.horizontalHeaderItem(4)
        ___qtablewidgetitem4.setText(QCoreApplication.translate("WemFormatStats", u"\u91c7\u6837\u7387", None))
        ___qtablewidgetitem5 = self.tblWems.horizontalHeaderItem(5)
        ___qtablewidgetitem5.setText(QCoreApplication.translate("WemFormatStats", u"\u7801\u7387", None))
        ___qtablewidgetitem6 = self.tblWems.horizontalHeaderItem(6)
        ___qtablewidgetitem6.setText(QCoreApplication.translate("WemFormatStats", u"\u65f6\u957f", None))
        ___qtablewidgetitem7 = self.tblWems.horizontalHeaderItem(7)
        ___qtablewidgetitem7.setText(QCoreApplication.translate("WemFormatStats", u"\u4fee\u6539\u65e5\u671f", None))
    # retranslateUi

