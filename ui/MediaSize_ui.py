# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'MediaSize.ui'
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
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QPushButton, QRadioButton,
    QSizePolicy, QSpacerItem, QStatusBar, QTableView,
    QVBoxLayout, QWidget)

class Ui_MediaSize(object):
    def setupUi(self, MediaSize):
        if not MediaSize.objectName():
            MediaSize.setObjectName(u"MediaSize")
        MediaSize.resize(1100, 430)
        self.mainLayout = QVBoxLayout(MediaSize)
        self.mainLayout.setObjectName(u"mainLayout")
        self.optionRow = QHBoxLayout()
        self.optionRow.setObjectName(u"optionRow")
        self.lblMode = QLabel(MediaSize)
        self.lblMode.setObjectName(u"lblMode")

        self.optionRow.addWidget(self.lblMode)

        self.rbnModeWwise = QRadioButton(MediaSize)
        self.rbnModeWwise.setObjectName(u"rbnModeWwise")
        self.rbnModeWwise.setChecked(True)

        self.optionRow.addWidget(self.rbnModeWwise)

        self.rbnModeXml = QRadioButton(MediaSize)
        self.rbnModeXml.setObjectName(u"rbnModeXml")

        self.optionRow.addWidget(self.rbnModeXml)

        self.modeLanguageSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.optionRow.addItem(self.modeLanguageSpacer)

        self.lblLanguageFilter = QLabel(MediaSize)
        self.lblLanguageFilter.setObjectName(u"lblLanguageFilter")

        self.optionRow.addWidget(self.lblLanguageFilter)

        self.rbnLangAll = QRadioButton(MediaSize)
        self.rbnLangAll.setObjectName(u"rbnLangAll")
        self.rbnLangAll.setChecked(True)

        self.optionRow.addWidget(self.rbnLangAll)

        self.rbnLangActive = QRadioButton(MediaSize)
        self.rbnLangActive.setObjectName(u"rbnLangActive")

        self.optionRow.addWidget(self.rbnLangActive)

        self.optionSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.optionRow.addItem(self.optionSpacer)

        self.lblPlatform = QLabel(MediaSize)
        self.lblPlatform.setObjectName(u"lblPlatform")
        self.lblPlatform.setAlignment(Qt.AlignRight|Qt.AlignTrailing|Qt.AlignVCenter)

        self.optionRow.addWidget(self.lblPlatform)


        self.mainLayout.addLayout(self.optionRow)

        self.xmlSourceWidget = QWidget(MediaSize)
        self.xmlSourceWidget.setObjectName(u"xmlSourceWidget")
        self.xmlRow = QHBoxLayout(self.xmlSourceWidget)
        self.xmlRow.setObjectName(u"xmlRow")
        self.xmlRow.setContentsMargins(0, 0, 0, 0)
        self.lblSoundBanksInfo = QLabel(self.xmlSourceWidget)
        self.lblSoundBanksInfo.setObjectName(u"lblSoundBanksInfo")

        self.xmlRow.addWidget(self.lblSoundBanksInfo)

        self.iptSoundBanksInfoPath = QLineEdit(self.xmlSourceWidget)
        self.iptSoundBanksInfoPath.setObjectName(u"iptSoundBanksInfoPath")

        self.xmlRow.addWidget(self.iptSoundBanksInfoPath)

        self.btnChooseSoundBanksInfo = QPushButton(self.xmlSourceWidget)
        self.btnChooseSoundBanksInfo.setObjectName(u"btnChooseSoundBanksInfo")

        self.xmlRow.addWidget(self.btnChooseSoundBanksInfo)

        self.btnClearSoundBanksInfo = QPushButton(self.xmlSourceWidget)
        self.btnClearSoundBanksInfo.setObjectName(u"btnClearSoundBanksInfo")

        self.xmlRow.addWidget(self.btnClearSoundBanksInfo)


        self.mainLayout.addWidget(self.xmlSourceWidget)

        self.tblMediaSize = QTableView(MediaSize)
        self.tblMediaSize.setObjectName(u"tblMediaSize")

        self.mainLayout.addWidget(self.tblMediaSize)

        self.buttonRow = QHBoxLayout()
        self.buttonRow.setObjectName(u"buttonRow")
        self.buttonSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.buttonRow.addItem(self.buttonSpacer)

        self.btnAnalyze = QPushButton(MediaSize)
        self.btnAnalyze.setObjectName(u"btnAnalyze")

        self.buttonRow.addWidget(self.btnAnalyze)

        self.btnExportCsv = QPushButton(MediaSize)
        self.btnExportCsv.setObjectName(u"btnExportCsv")

        self.buttonRow.addWidget(self.btnExportCsv)


        self.mainLayout.addLayout(self.buttonRow)

        self.statusbar = QStatusBar(MediaSize)
        self.statusbar.setObjectName(u"statusbar")

        self.mainLayout.addWidget(self.statusbar)


        self.retranslateUi(MediaSize)

        QMetaObject.connectSlotsByName(MediaSize)
    # setupUi

    def retranslateUi(self, MediaSize):
        MediaSize.setWindowTitle(QCoreApplication.translate("MediaSize", u"\u5a92\u4f53\u8d44\u6e90\u5927\u5c0f", None))
        self.lblMode.setText(QCoreApplication.translate("MediaSize", u"\u6a21\u5f0f", None))
#if QT_CONFIG(tooltip)
        self.rbnModeWwise.setToolTip(QCoreApplication.translate("MediaSize", u"\u53ea\u8bfb\u53d6\u5f53\u524d Wwise \u5de5\u7a0b\u5e73\u53f0\u7684 convertedWemFilePath\uff0c\u4e0d\u4f7f\u7528 SoundBanksInfo.xml\u3002", None))
#endif // QT_CONFIG(tooltip)
        self.rbnModeWwise.setText(QCoreApplication.translate("MediaSize", u"Wwise \u5185\u90e8\u8bfb\u53d6", None))
#if QT_CONFIG(tooltip)
        self.rbnModeXml.setToolTip(QCoreApplication.translate("MediaSize", u"\u53ea\u6309 SoundBanksInfo.xml \u91cc\u7684\u5e73\u53f0\u548c\u6253\u5305 wem \u8def\u5f84\u7edf\u8ba1\uff0c\u4e0d\u8bfb\u53d6 Wwise \u5f53\u524d\u5e73\u53f0\u7684 convertedWemFilePath\u3002", None))
#endif // QT_CONFIG(tooltip)
        self.rbnModeXml.setText(QCoreApplication.translate("MediaSize", u"SoundBanksInfo", None))
        self.lblLanguageFilter.setText(QCoreApplication.translate("MediaSize", u"\u8bed\u8a00\u7b5b\u9009", None))
#if QT_CONFIG(tooltip)
        self.rbnLangAll.setToolTip(QCoreApplication.translate("MediaSize", u"\u7edf\u8ba1\u5168\u90e8\u8bed\u8a00\u3002\u4e0e\u300c\u9ad8\u7ea7\u7b5b\u9009 \u2192 \u8bed\u8a00\u7b5b\u9009\u300d\u5171\u7528\u540c\u4e00\u8bbe\u7f6e\uff1b\u70b9\u51fb\u300c\u5206\u6790\u300d\u540e\u751f\u6548\u3002", None))
#endif // QT_CONFIG(tooltip)
        self.rbnLangAll.setText(QCoreApplication.translate("MediaSize", u"\u5168\u90e8\u8bed\u8a00", None))
#if QT_CONFIG(tooltip)
        self.rbnLangActive.setToolTip(QCoreApplication.translate("MediaSize", u"\u53ea\u7edf\u8ba1\u5f53\u524d\u8bed\u8a00\u7684\u6e90\uff08SFX \u7b49\u975e\u672c\u5730\u5316\u6e90\u59cb\u7ec8\u4fdd\u7559\uff09\u3002\u4e0e\u300c\u9ad8\u7ea7\u7b5b\u9009 \u2192 \u8bed\u8a00\u7b5b\u9009\u300d\u5171\u7528\u540c\u4e00\u8bbe\u7f6e\uff1b\u70b9\u51fb\u300c\u5206\u6790\u300d\u540e\u751f\u6548\u3002", None))
#endif // QT_CONFIG(tooltip)
        self.rbnLangActive.setText(QCoreApplication.translate("MediaSize", u"\u5f53\u524d\u8bed\u8a00", None))
        self.lblPlatform.setText(QCoreApplication.translate("MediaSize", u"\u5f53\u524d\u5e73\u53f0\uff1a-", None))
        self.lblSoundBanksInfo.setText(QCoreApplication.translate("MediaSize", u"SoundBanksInfo.xml", None))
        self.iptSoundBanksInfoPath.setPlaceholderText(QCoreApplication.translate("MediaSize", u"\u9009\u62e9 SoundBanksInfo.xml", None))
        self.btnChooseSoundBanksInfo.setText(QCoreApplication.translate("MediaSize", u"\u9009\u62e9...", None))
        self.btnClearSoundBanksInfo.setText(QCoreApplication.translate("MediaSize", u"\u6e05\u9664", None))
#if QT_CONFIG(tooltip)
        self.btnAnalyze.setToolTip(QCoreApplication.translate("MediaSize", u"\u6309\u5f53\u524d\u5e73\u53f0\u3001\u8bed\u8a00\u7b5b\u9009\u548c SoundBanksInfo.xml \u8bbe\u7f6e\u7edf\u8ba1\u5a92\u4f53\u8d44\u6e90\u5927\u5c0f\u3002", None))
#endif // QT_CONFIG(tooltip)
        self.btnAnalyze.setText(QCoreApplication.translate("MediaSize", u"\u5206\u6790", None))
#if QT_CONFIG(tooltip)
        self.btnExportCsv.setToolTip(QCoreApplication.translate("MediaSize", u"\u628a\u5f53\u524d\u8868\u683c\u5185\u5bb9\u5bfc\u51fa\u4e3a CSV \u6587\u4ef6\u3002", None))
#endif // QT_CONFIG(tooltip)
        self.btnExportCsv.setText(QCoreApplication.translate("MediaSize", u"\u5bfc\u51fa CSV", None))
    # retranslateUi

