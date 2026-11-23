# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'EventMediaStats.ui'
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
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QDialog,
    QDoubleSpinBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QSizePolicy, QSpinBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

class Ui_EventMediaStats(object):
    def setupUi(self, EventMediaStats):
        if not EventMediaStats.objectName():
            EventMediaStats.setObjectName(u"EventMediaStats")
        EventMediaStats.resize(900, 600)
        self.mainLayout = QVBoxLayout(EventMediaStats)
        self.mainLayout.setObjectName(u"mainLayout")
        self.fileRow = QHBoxLayout()
        self.fileRow.setObjectName(u"fileRow")
        self.lblSoundBanksInfo = QLabel(EventMediaStats)
        self.lblSoundBanksInfo.setObjectName(u"lblSoundBanksInfo")

        self.fileRow.addWidget(self.lblSoundBanksInfo)

        self.iptSoundBanksInfoPath = QLineEdit(EventMediaStats)
        self.iptSoundBanksInfoPath.setObjectName(u"iptSoundBanksInfoPath")

        self.fileRow.addWidget(self.iptSoundBanksInfoPath)

        self.btnChooseFile = QPushButton(EventMediaStats)
        self.btnChooseFile.setObjectName(u"btnChooseFile")

        self.fileRow.addWidget(self.btnChooseFile)

        self.btnAnalyze = QPushButton(EventMediaStats)
        self.btnAnalyze.setObjectName(u"btnAnalyze")

        self.fileRow.addWidget(self.btnAnalyze)

        self.btnExportCsv = QPushButton(EventMediaStats)
        self.btnExportCsv.setObjectName(u"btnExportCsv")

        self.fileRow.addWidget(self.btnExportCsv)

        self.lblPlatform = QLabel(EventMediaStats)
        self.lblPlatform.setObjectName(u"lblPlatform")

        self.fileRow.addWidget(self.lblPlatform)


        self.mainLayout.addLayout(self.fileRow)

        self.filterRow = QHBoxLayout()
        self.filterRow.setObjectName(u"filterRow")
        self.lblFilter = QLabel(EventMediaStats)
        self.lblFilter.setObjectName(u"lblFilter")

        self.filterRow.addWidget(self.lblFilter)

        self.iptFilter = QLineEdit(EventMediaStats)
        self.iptFilter.setObjectName(u"iptFilter")

        self.filterRow.addWidget(self.iptFilter)

        self.cbxMinMediaCount = QCheckBox(EventMediaStats)
        self.cbxMinMediaCount.setObjectName(u"cbxMinMediaCount")
        self.cbxMinMediaCount.setChecked(True)

        self.filterRow.addWidget(self.cbxMinMediaCount)

        self.spbMinMediaCount = QSpinBox(EventMediaStats)
        self.spbMinMediaCount.setObjectName(u"spbMinMediaCount")
        self.spbMinMediaCount.setMinimum(1)
        self.spbMinMediaCount.setMaximum(999999)
        self.spbMinMediaCount.setValue(10)

        self.filterRow.addWidget(self.spbMinMediaCount)

        self.cbxMinMediaSize = QCheckBox(EventMediaStats)
        self.cbxMinMediaSize.setObjectName(u"cbxMinMediaSize")
        self.cbxMinMediaSize.setChecked(True)

        self.filterRow.addWidget(self.cbxMinMediaSize)

        self.spbMinMediaSize = QDoubleSpinBox(EventMediaStats)
        self.spbMinMediaSize.setObjectName(u"spbMinMediaSize")
        self.spbMinMediaSize.setDecimals(0)
        self.spbMinMediaSize.setMinimum(1.000000000000000)
        self.spbMinMediaSize.setMaximum(10485760.000000000000000)
        self.spbMinMediaSize.setSingleStep(50.000000000000000)
        self.spbMinMediaSize.setValue(500.000000000000000)

        self.filterRow.addWidget(self.spbMinMediaSize)


        self.mainLayout.addLayout(self.filterRow)

        self.tblEvents = QTableWidget(EventMediaStats)
        if (self.tblEvents.columnCount() < 3):
            self.tblEvents.setColumnCount(3)
        __qtablewidgetitem = QTableWidgetItem()
        self.tblEvents.setHorizontalHeaderItem(0, __qtablewidgetitem)
        __qtablewidgetitem1 = QTableWidgetItem()
        self.tblEvents.setHorizontalHeaderItem(1, __qtablewidgetitem1)
        __qtablewidgetitem2 = QTableWidgetItem()
        self.tblEvents.setHorizontalHeaderItem(2, __qtablewidgetitem2)
        self.tblEvents.setObjectName(u"tblEvents")
        self.tblEvents.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tblEvents.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tblEvents.setAlternatingRowColors(True)
        self.tblEvents.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tblEvents.setSortingEnabled(True)
        self.tblEvents.setWordWrap(False)
        self.tblEvents.verticalHeader().setVisible(False)

        self.mainLayout.addWidget(self.tblEvents)


        self.retranslateUi(EventMediaStats)

        QMetaObject.connectSlotsByName(EventMediaStats)
    # setupUi

    def retranslateUi(self, EventMediaStats):
        EventMediaStats.setWindowTitle(QCoreApplication.translate("EventMediaStats", u"EventMedia \u6620\u5c04\u7edf\u8ba1", None))
        self.lblSoundBanksInfo.setText(QCoreApplication.translate("EventMediaStats", u"SoundBanksInfo.xml", None))
        self.iptSoundBanksInfoPath.setPlaceholderText(QCoreApplication.translate("EventMediaStats", u"\u9009\u62e9\u6216\u8f93\u5165 SoundBanksInfo.xml \u8def\u5f84", None))
        self.btnChooseFile.setText(QCoreApplication.translate("EventMediaStats", u"\u9009\u62e9...", None))
#if QT_CONFIG(tooltip)
        self.btnAnalyze.setToolTip(QCoreApplication.translate("EventMediaStats", u"\u89e3\u6790 SoundBanksInfo.xml\uff0c\u53ea\u7edf\u8ba1\u81ea\u52a8\u5b9a\u4e49\u7684 Event Bank\uff1b\u7b5b\u9009\u6761\u4ef6\u5728\u89e3\u6790\u9636\u6bb5\u751f\u6548\u3002", None))
#endif // QT_CONFIG(tooltip)
        self.btnAnalyze.setText(QCoreApplication.translate("EventMediaStats", u"\u7edf\u8ba1", None))
#if QT_CONFIG(tooltip)
        self.btnExportCsv.setToolTip(QCoreApplication.translate("EventMediaStats", u"\u628a\u5f53\u524d\u8868\u683c\u5185\u5bb9\u5bfc\u51fa\u4e3a CSV \u6587\u4ef6\u3002", None))
#endif // QT_CONFIG(tooltip)
        self.btnExportCsv.setText(QCoreApplication.translate("EventMediaStats", u"\u5bfc\u51fa CSV", None))
        self.lblPlatform.setText(QCoreApplication.translate("EventMediaStats", u"\u5e73\u53f0\uff1a-", None))
        self.lblFilter.setText(QCoreApplication.translate("EventMediaStats", u"\u540d\u79f0\u7b5b\u9009", None))
#if QT_CONFIG(tooltip)
        self.iptFilter.setToolTip(QCoreApplication.translate("EventMediaStats", u"\u7b5b\u9009\u4f1a\u5339\u914d Event \u540d\u79f0\u3002\n"
"\u591a\u4e2a\u6761\u4ef6\u7528 ; \u5206\u9694\uff0c\u6240\u6709\u5305\u542b\u6761\u4ef6\u90fd\u5fc5\u987b\u547d\u4e2d\u3002\n"
"Boss        \u5305\u542b Boss\n"
"-Temp       \u6392\u9664\u5305\u542b Temp \u7684 Event\n"
"=Play_Foo   \u5168\u5b57\u5339\u914d Event \u540d\u79f0\n"
"-=Debug     \u6392\u9664\u5168\u5b57\u5339\u914d Debug \u7684 Event", None))
#endif // QT_CONFIG(tooltip)
        self.iptFilter.setPlaceholderText(QCoreApplication.translate("EventMediaStats", u"\u591a\u4e2a\u6761\u4ef6\u7528 ; \u5206\u9694\uff1b- \u6392\u9664\uff1b= \u5168\u5b57\u5339\u914d", None))
#if QT_CONFIG(tooltip)
        self.cbxMinMediaCount.setToolTip(QCoreApplication.translate("EventMediaStats", u"\u52fe\u9009\u540e\u53ea\u4fdd\u7559 Media \u6570\u91cf\u8d85\u8fc7\u9608\u503c\u7684 Event\u3002", None))
#endif // QT_CONFIG(tooltip)
        self.cbxMinMediaCount.setText(QCoreApplication.translate("EventMediaStats", u"\u6570\u91cf >", None))
#if QT_CONFIG(tooltip)
        self.cbxMinMediaSize.setToolTip(QCoreApplication.translate("EventMediaStats", u"\u52fe\u9009\u540e\u53ea\u4fdd\u7559\u5a92\u4f53\u603b\u5927\u5c0f\u8d85\u8fc7\u9608\u503c\u7684 Event\u3002", None))
#endif // QT_CONFIG(tooltip)
        self.cbxMinMediaSize.setText(QCoreApplication.translate("EventMediaStats", u"\u5927\u5c0f >", None))
#if QT_CONFIG(tooltip)
        self.spbMinMediaSize.setToolTip(QCoreApplication.translate("EventMediaStats", u"\u5a92\u4f53\u603b\u5927\u5c0f\u9608\u503c\uff0c\u5355\u4f4d KB\u3002", None))
#endif // QT_CONFIG(tooltip)
        self.spbMinMediaSize.setSuffix(QCoreApplication.translate("EventMediaStats", u" KB", None))
        ___qtablewidgetitem = self.tblEvents.horizontalHeaderItem(0)
        ___qtablewidgetitem.setText(QCoreApplication.translate("EventMediaStats", u"Event", None))
        ___qtablewidgetitem1 = self.tblEvents.horizontalHeaderItem(1)
        ___qtablewidgetitem1.setText(QCoreApplication.translate("EventMediaStats", u"Media \u6570\u91cf", None))
        ___qtablewidgetitem2 = self.tblEvents.horizontalHeaderItem(2)
        ___qtablewidgetitem2.setText(QCoreApplication.translate("EventMediaStats", u"\u5a92\u4f53\u603b\u5927\u5c0f", None))
    # retranslateUi

