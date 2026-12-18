# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'RemoteConnect.ui'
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
    QSizePolicy, QSpacerItem, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget)

class Ui_RemoteConnect(object):
    def setupUi(self, RemoteConnect):
        if not RemoteConnect.objectName():
            RemoteConnect.setObjectName(u"RemoteConnect")
        RemoteConnect.resize(620, 420)
        self.mainLayout = QVBoxLayout(RemoteConnect)
        self.mainLayout.setObjectName(u"mainLayout")
        self.statusLayout = QHBoxLayout()
        self.statusLayout.setObjectName(u"statusLayout")
        self.lblStatusTitle = QLabel(RemoteConnect)
        self.lblStatusTitle.setObjectName(u"lblStatusTitle")

        self.statusLayout.addWidget(self.lblStatusTitle)

        self.lblConnectionStatus = QLabel(RemoteConnect)
        self.lblConnectionStatus.setObjectName(u"lblConnectionStatus")

        self.statusLayout.addWidget(self.lblConnectionStatus)

        self.statusSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.statusLayout.addItem(self.statusSpacer)

        self.btnRefresh = QPushButton(RemoteConnect)
        self.btnRefresh.setObjectName(u"btnRefresh")

        self.statusLayout.addWidget(self.btnRefresh)

        self.btnDisconnect = QPushButton(RemoteConnect)
        self.btnDisconnect.setObjectName(u"btnDisconnect")

        self.statusLayout.addWidget(self.btnDisconnect)


        self.mainLayout.addLayout(self.statusLayout)

        self.tblConsoles = QTableWidget(RemoteConnect)
        if (self.tblConsoles.columnCount() < 5):
            self.tblConsoles.setColumnCount(5)
        __qtablewidgetitem = QTableWidgetItem()
        self.tblConsoles.setHorizontalHeaderItem(0, __qtablewidgetitem)
        __qtablewidgetitem1 = QTableWidgetItem()
        self.tblConsoles.setHorizontalHeaderItem(1, __qtablewidgetitem1)
        __qtablewidgetitem2 = QTableWidgetItem()
        self.tblConsoles.setHorizontalHeaderItem(2, __qtablewidgetitem2)
        __qtablewidgetitem3 = QTableWidgetItem()
        self.tblConsoles.setHorizontalHeaderItem(3, __qtablewidgetitem3)
        __qtablewidgetitem4 = QTableWidgetItem()
        self.tblConsoles.setHorizontalHeaderItem(4, __qtablewidgetitem4)
        self.tblConsoles.setObjectName(u"tblConsoles")
        self.tblConsoles.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tblConsoles.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tblConsoles.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)

        self.mainLayout.addWidget(self.tblConsoles)

        self.manualLayout = QHBoxLayout()
        self.manualLayout.setObjectName(u"manualLayout")
        self.lblHost = QLabel(RemoteConnect)
        self.lblHost.setObjectName(u"lblHost")

        self.manualLayout.addWidget(self.lblHost)

        self.iptHost = QLineEdit(RemoteConnect)
        self.iptHost.setObjectName(u"iptHost")

        self.manualLayout.addWidget(self.iptHost)

        self.lblCommandPort = QLabel(RemoteConnect)
        self.lblCommandPort.setObjectName(u"lblCommandPort")

        self.manualLayout.addWidget(self.lblCommandPort)

        self.spbCommandPort = QSpinBox(RemoteConnect)
        self.spbCommandPort.setObjectName(u"spbCommandPort")
        self.spbCommandPort.setMaximum(65535)

        self.manualLayout.addWidget(self.spbCommandPort)

        self.btnConnect = QPushButton(RemoteConnect)
        self.btnConnect.setObjectName(u"btnConnect")

        self.manualLayout.addWidget(self.btnConnect)


        self.mainLayout.addLayout(self.manualLayout)


        self.retranslateUi(RemoteConnect)

        QMetaObject.connectSlotsByName(RemoteConnect)
    # setupUi

    def retranslateUi(self, RemoteConnect):
        RemoteConnect.setWindowTitle(QCoreApplication.translate("RemoteConnect", u"\u8fde\u63a5 Wwise Profiler", None))
        self.lblStatusTitle.setText(QCoreApplication.translate("RemoteConnect", u"\u5f53\u524d\u72b6\u6001\uff1a", None))
        self.lblConnectionStatus.setText(QCoreApplication.translate("RemoteConnect", u"\u672a\u8fde\u63a5", None))
        self.btnRefresh.setText(QCoreApplication.translate("RemoteConnect", u"\u5237\u65b0\u5217\u8868", None))
        self.btnDisconnect.setText(QCoreApplication.translate("RemoteConnect", u"\u65ad\u5f00\u8fde\u63a5", None))
        ___qtablewidgetitem = self.tblConsoles.horizontalHeaderItem(0)
        ___qtablewidgetitem.setText(QCoreApplication.translate("RemoteConnect", u"\u540d\u79f0", None))
        ___qtablewidgetitem1 = self.tblConsoles.horizontalHeaderItem(1)
        ___qtablewidgetitem1.setText(QCoreApplication.translate("RemoteConnect", u"\u5e73\u53f0", None))
        ___qtablewidgetitem2 = self.tblConsoles.horizontalHeaderItem(2)
        ___qtablewidgetitem2.setText(QCoreApplication.translate("RemoteConnect", u"\u4e3b\u673a (Host)", None))
        ___qtablewidgetitem3 = self.tblConsoles.horizontalHeaderItem(3)
        ___qtablewidgetitem3.setText(QCoreApplication.translate("RemoteConnect", u"Command Port", None))
        ___qtablewidgetitem4 = self.tblConsoles.horizontalHeaderItem(4)
        ___qtablewidgetitem4.setText(QCoreApplication.translate("RemoteConnect", u"Notification Port", None))
        self.lblHost.setText(QCoreApplication.translate("RemoteConnect", u"\u76ee\u6807\u4e3b\u673a\uff1a", None))
        self.iptHost.setText(QCoreApplication.translate("RemoteConnect", u"127.0.0.1", None))
        self.iptHost.setPlaceholderText(QCoreApplication.translate("RemoteConnect", u"\u8f93\u5165 IP \u6216\u4e3b\u673a\u540d\uff0c\u4f8b\u5982 127.0.0.1", None))
        self.lblCommandPort.setText(QCoreApplication.translate("RemoteConnect", u"\u7aef\u53e3 (0=\u9ed8\u8ba4)\uff1a", None))
        self.btnConnect.setText(QCoreApplication.translate("RemoteConnect", u"\u8fde\u63a5", None))
    # retranslateUi

