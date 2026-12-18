# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'ProfilerAnalysis.ui'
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
    QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QPushButton, QSizePolicy, QSpacerItem, QTabWidget,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

class Ui_ProfilerAnalysis(object):
    def setupUi(self, ProfilerAnalysis):
        if not ProfilerAnalysis.objectName():
            ProfilerAnalysis.setObjectName(u"ProfilerAnalysis")
        ProfilerAnalysis.resize(1180, 680)
        self.mainLayout = QVBoxLayout(ProfilerAnalysis)
        self.mainLayout.setObjectName(u"mainLayout")
        self.topLayout = QHBoxLayout()
        self.topLayout.setObjectName(u"topLayout")
        self.btnConnectProfiler = QPushButton(ProfilerAnalysis)
        self.btnConnectProfiler.setObjectName(u"btnConnectProfiler")

        self.topLayout.addWidget(self.btnConnectProfiler)

        self.btnGetCursorSnapshot = QPushButton(ProfilerAnalysis)
        self.btnGetCursorSnapshot.setObjectName(u"btnGetCursorSnapshot")

        self.topLayout.addWidget(self.btnGetCursorSnapshot)

        self.btnGetSnapshot = QPushButton(ProfilerAnalysis)
        self.btnGetSnapshot.setObjectName(u"btnGetSnapshot")

        self.topLayout.addWidget(self.btnGetSnapshot)

        self.btnExport = QPushButton(ProfilerAnalysis)
        self.btnExport.setObjectName(u"btnExport")

        self.topLayout.addWidget(self.btnExport)

        self.topSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.topLayout.addItem(self.topSpacer)

        self.iptFilter = QLineEdit(ProfilerAnalysis)
        self.iptFilter.setObjectName(u"iptFilter")

        self.topLayout.addWidget(self.iptFilter)

        self.btnFilter = QPushButton(ProfilerAnalysis)
        self.btnFilter.setObjectName(u"btnFilter")

        self.topLayout.addWidget(self.btnFilter)

        self.btnExpandAll = QPushButton(ProfilerAnalysis)
        self.btnExpandAll.setObjectName(u"btnExpandAll")

        self.topLayout.addWidget(self.btnExpandAll)

        self.btnCollapseAll = QPushButton(ProfilerAnalysis)
        self.btnCollapseAll.setObjectName(u"btnCollapseAll")

        self.topLayout.addWidget(self.btnCollapseAll)


        self.mainLayout.addLayout(self.topLayout)

        self.infoLayout = QHBoxLayout()
        self.infoLayout.setObjectName(u"infoLayout")
        self.lblSnapshotInfo = QLabel(ProfilerAnalysis)
        self.lblSnapshotInfo.setObjectName(u"lblSnapshotInfo")
        self.lblSnapshotInfo.setWordWrap(False)

        self.infoLayout.addWidget(self.lblSnapshotInfo)

        self.infoSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.infoLayout.addItem(self.infoSpacer)


        self.mainLayout.addLayout(self.infoLayout)

        self.tabWidget = QTabWidget(ProfilerAnalysis)
        self.tabWidget.setObjectName(u"tabWidget")
        self.tabVoice = QWidget()
        self.tabVoice.setObjectName(u"tabVoice")
        self.voiceLayout = QVBoxLayout(self.tabVoice)
        self.voiceLayout.setObjectName(u"voiceLayout")
        self.voiceFilterLayout = QHBoxLayout()
        self.voiceFilterLayout.setObjectName(u"voiceFilterLayout")
        self.cbxShowVirtual = QCheckBox(self.tabVoice)
        self.cbxShowVirtual.setObjectName(u"cbxShowVirtual")
        self.cbxShowVirtual.setChecked(True)

        self.voiceFilterLayout.addWidget(self.cbxShowVirtual)

        self.cbxShow2D = QCheckBox(self.tabVoice)
        self.cbxShow2D.setObjectName(u"cbxShow2D")
        self.cbxShow2D.setChecked(True)

        self.voiceFilterLayout.addWidget(self.cbxShow2D)

        self.cbxShow3D = QCheckBox(self.tabVoice)
        self.cbxShow3D.setObjectName(u"cbxShow3D")
        self.cbxShow3D.setChecked(True)

        self.voiceFilterLayout.addWidget(self.cbxShow3D)

        self.voiceFilterSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.voiceFilterLayout.addItem(self.voiceFilterSpacer)


        self.voiceLayout.addLayout(self.voiceFilterLayout)

        self.treeVoices = QTreeWidget(self.tabVoice)
        self.treeVoices.setObjectName(u"treeVoices")
        self.treeVoices.setUniformRowHeights(True)
        self.treeVoices.setAlternatingRowColors(True)
        self.treeVoices.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)

        self.voiceLayout.addWidget(self.treeVoices)

        self.tabWidget.addTab(self.tabVoice, "")
        self.tabEvent = QWidget()
        self.tabEvent.setObjectName(u"tabEvent")
        self.eventLayout = QVBoxLayout(self.tabEvent)
        self.eventLayout.setObjectName(u"eventLayout")
        self.treeEvents = QTreeWidget(self.tabEvent)
        self.treeEvents.setObjectName(u"treeEvents")
        self.treeEvents.setUniformRowHeights(True)
        self.treeEvents.setAlternatingRowColors(True)
        self.treeEvents.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)

        self.eventLayout.addWidget(self.treeEvents)

        self.tabWidget.addTab(self.tabEvent, "")
        self.tabGameObject = QWidget()
        self.tabGameObject.setObjectName(u"tabGameObject")
        self.gameObjectLayout = QVBoxLayout(self.tabGameObject)
        self.gameObjectLayout.setObjectName(u"gameObjectLayout")
        self.goFilterLayout = QHBoxLayout()
        self.goFilterLayout.setObjectName(u"goFilterLayout")
        self.cbxShowVoice = QCheckBox(self.tabGameObject)
        self.cbxShowVoice.setObjectName(u"cbxShowVoice")
        self.cbxShowVoice.setChecked(True)

        self.goFilterLayout.addWidget(self.cbxShowVoice)

        self.cbxShowRtpc = QCheckBox(self.tabGameObject)
        self.cbxShowRtpc.setObjectName(u"cbxShowRtpc")
        self.cbxShowRtpc.setChecked(True)

        self.goFilterLayout.addWidget(self.cbxShowRtpc)

        self.cbxShowSwitch = QCheckBox(self.tabGameObject)
        self.cbxShowSwitch.setObjectName(u"cbxShowSwitch")
        self.cbxShowSwitch.setChecked(True)

        self.goFilterLayout.addWidget(self.cbxShowSwitch)

        self.goFilterSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.goFilterLayout.addItem(self.goFilterSpacer)


        self.gameObjectLayout.addLayout(self.goFilterLayout)

        self.treeGameObjects = QTreeWidget(self.tabGameObject)
        self.treeGameObjects.setObjectName(u"treeGameObjects")
        self.treeGameObjects.setUniformRowHeights(True)
        self.treeGameObjects.setAlternatingRowColors(True)
        self.treeGameObjects.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)

        self.gameObjectLayout.addWidget(self.treeGameObjects)

        self.tabWidget.addTab(self.tabGameObject, "")
        self.tabRtpc = QWidget()
        self.tabRtpc.setObjectName(u"tabRtpc")
        self.rtpcLayout = QVBoxLayout(self.tabRtpc)
        self.rtpcLayout.setObjectName(u"rtpcLayout")
        self.rtpcFilterLayout = QHBoxLayout()
        self.rtpcFilterLayout.setObjectName(u"rtpcFilterLayout")
        self.cbxShowGlobalRtpc = QCheckBox(self.tabRtpc)
        self.cbxShowGlobalRtpc.setObjectName(u"cbxShowGlobalRtpc")
        self.cbxShowGlobalRtpc.setChecked(True)

        self.rtpcFilterLayout.addWidget(self.cbxShowGlobalRtpc)

        self.rtpcFilterSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.rtpcFilterLayout.addItem(self.rtpcFilterSpacer)


        self.rtpcLayout.addLayout(self.rtpcFilterLayout)

        self.treeRtpcs = QTreeWidget(self.tabRtpc)
        self.treeRtpcs.setObjectName(u"treeRtpcs")
        self.treeRtpcs.setUniformRowHeights(True)
        self.treeRtpcs.setAlternatingRowColors(True)
        self.treeRtpcs.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)

        self.rtpcLayout.addWidget(self.treeRtpcs)

        self.tabWidget.addTab(self.tabRtpc, "")
        self.tabSwitch = QWidget()
        self.tabSwitch.setObjectName(u"tabSwitch")
        self.switchLayout = QVBoxLayout(self.tabSwitch)
        self.switchLayout.setObjectName(u"switchLayout")
        self.switchFilterLayout = QHBoxLayout()
        self.switchFilterLayout.setObjectName(u"switchFilterLayout")
        self.cbxShowGlobalSwitch = QCheckBox(self.tabSwitch)
        self.cbxShowGlobalSwitch.setObjectName(u"cbxShowGlobalSwitch")
        self.cbxShowGlobalSwitch.setChecked(True)

        self.switchFilterLayout.addWidget(self.cbxShowGlobalSwitch)

        self.switchFilterSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.switchFilterLayout.addItem(self.switchFilterSpacer)


        self.switchLayout.addLayout(self.switchFilterLayout)

        self.treeSwitches = QTreeWidget(self.tabSwitch)
        self.treeSwitches.setObjectName(u"treeSwitches")
        self.treeSwitches.setUniformRowHeights(True)
        self.treeSwitches.setAlternatingRowColors(True)
        self.treeSwitches.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)

        self.switchLayout.addWidget(self.treeSwitches)

        self.tabWidget.addTab(self.tabSwitch, "")
        self.tabBus = QWidget()
        self.tabBus.setObjectName(u"tabBus")
        self.busLayout = QVBoxLayout(self.tabBus)
        self.busLayout.setObjectName(u"busLayout")
        self.busFilterLayout = QHBoxLayout()
        self.busFilterLayout.setObjectName(u"busFilterLayout")
        self.cbxShowBusVoice = QCheckBox(self.tabBus)
        self.cbxShowBusVoice.setObjectName(u"cbxShowBusVoice")
        self.cbxShowBusVoice.setChecked(True)

        self.busFilterLayout.addWidget(self.cbxShowBusVoice)

        self.cbxShowBusEffect = QCheckBox(self.tabBus)
        self.cbxShowBusEffect.setObjectName(u"cbxShowBusEffect")
        self.cbxShowBusEffect.setChecked(True)

        self.busFilterLayout.addWidget(self.cbxShowBusEffect)

        self.busFilterSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.busFilterLayout.addItem(self.busFilterSpacer)


        self.busLayout.addLayout(self.busFilterLayout)

        self.treeBusses = QTreeWidget(self.tabBus)
        self.treeBusses.setObjectName(u"treeBusses")
        self.treeBusses.setUniformRowHeights(True)
        self.treeBusses.setAlternatingRowColors(True)
        self.treeBusses.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)

        self.busLayout.addWidget(self.treeBusses)

        self.tabWidget.addTab(self.tabBus, "")

        self.mainLayout.addWidget(self.tabWidget)


        self.retranslateUi(ProfilerAnalysis)

        QMetaObject.connectSlotsByName(ProfilerAnalysis)
    # setupUi

    def retranslateUi(self, ProfilerAnalysis):
        ProfilerAnalysis.setWindowTitle(QCoreApplication.translate("ProfilerAnalysis", u"Profiler\u5206\u6790", None))
        self.btnConnectProfiler.setText(QCoreApplication.translate("ProfilerAnalysis", u"\u5f00\u59cb\u8fde\u63a5", None))
        self.btnGetCursorSnapshot.setText(QCoreApplication.translate("ProfilerAnalysis", u"\u83b7\u53d6\u5149\u6807\u4f4d\u7f6e\u5feb\u7167", None))
        self.btnGetSnapshot.setText(QCoreApplication.translate("ProfilerAnalysis", u"\u83b7\u53d6\u6700\u65b0\u5feb\u7167", None))
        self.btnExport.setText(QCoreApplication.translate("ProfilerAnalysis", u"\u5bfc\u51fa", None))
        self.iptFilter.setPlaceholderText(QCoreApplication.translate("ProfilerAnalysis", u"\u7b5b\u9009\uff08; \u5206\u9694\uff0c- \u6392\u9664\uff0c= \u5168\u5b57\u5339\u914d\uff09", None))
        self.btnFilter.setText(QCoreApplication.translate("ProfilerAnalysis", u"\u7b5b\u9009", None))
        self.btnExpandAll.setText(QCoreApplication.translate("ProfilerAnalysis", u"\u5168\u90e8\u5c55\u5f00", None))
        self.btnCollapseAll.setText(QCoreApplication.translate("ProfilerAnalysis", u"\u5168\u90e8\u6536\u8d77", None))
        self.lblSnapshotInfo.setText(QCoreApplication.translate("ProfilerAnalysis", u"\u672a\u83b7\u53d6\u5feb\u7167", None))
        self.cbxShowVirtual.setText(QCoreApplication.translate("ProfilerAnalysis", u"\u663e\u793a\u865a\u58f0\u90e8", None))
        self.cbxShow2D.setText(QCoreApplication.translate("ProfilerAnalysis", u"2D", None))
        self.cbxShow3D.setText(QCoreApplication.translate("ProfilerAnalysis", u"3D", None))
        ___qtreewidgetitem = self.treeVoices.headerItem()
        ___qtreewidgetitem.setText(4, QCoreApplication.translate("ProfilerAnalysis", u"\u8bf4\u660e", None))
        ___qtreewidgetitem.setText(3, QCoreApplication.translate("ProfilerAnalysis", u"\u503c / \u4fe1\u606f", None))
        ___qtreewidgetitem.setText(2, QCoreApplication.translate("ProfilerAnalysis", u"ID", None))
        ___qtreewidgetitem.setText(1, QCoreApplication.translate("ProfilerAnalysis", u"\u7c7b\u578b", None))
        ___qtreewidgetitem.setText(0, QCoreApplication.translate("ProfilerAnalysis", u"\u540d\u79f0", None))
        self.tabWidget.setTabText(self.tabWidget.indexOf(self.tabVoice), QCoreApplication.translate("ProfilerAnalysis", u"Voice", None))
        ___qtreewidgetitem1 = self.treeEvents.headerItem()
        ___qtreewidgetitem1.setText(4, QCoreApplication.translate("ProfilerAnalysis", u"\u8bf4\u660e", None))
        ___qtreewidgetitem1.setText(3, QCoreApplication.translate("ProfilerAnalysis", u"\u503c / \u4fe1\u606f", None))
        ___qtreewidgetitem1.setText(2, QCoreApplication.translate("ProfilerAnalysis", u"ID", None))
        ___qtreewidgetitem1.setText(1, QCoreApplication.translate("ProfilerAnalysis", u"\u7c7b\u578b", None))
        ___qtreewidgetitem1.setText(0, QCoreApplication.translate("ProfilerAnalysis", u"\u540d\u79f0", None))
        self.tabWidget.setTabText(self.tabWidget.indexOf(self.tabEvent), QCoreApplication.translate("ProfilerAnalysis", u"Event", None))
        self.cbxShowVoice.setText(QCoreApplication.translate("ProfilerAnalysis", u"Voice", None))
        self.cbxShowRtpc.setText(QCoreApplication.translate("ProfilerAnalysis", u"RTPC", None))
        self.cbxShowSwitch.setText(QCoreApplication.translate("ProfilerAnalysis", u"Switch", None))
        ___qtreewidgetitem2 = self.treeGameObjects.headerItem()
        ___qtreewidgetitem2.setText(4, QCoreApplication.translate("ProfilerAnalysis", u"\u8bf4\u660e", None))
        ___qtreewidgetitem2.setText(3, QCoreApplication.translate("ProfilerAnalysis", u"\u503c / \u4fe1\u606f", None))
        ___qtreewidgetitem2.setText(2, QCoreApplication.translate("ProfilerAnalysis", u"ID", None))
        ___qtreewidgetitem2.setText(1, QCoreApplication.translate("ProfilerAnalysis", u"\u7c7b\u578b", None))
        ___qtreewidgetitem2.setText(0, QCoreApplication.translate("ProfilerAnalysis", u"\u540d\u79f0", None))
        self.tabWidget.setTabText(self.tabWidget.indexOf(self.tabGameObject), QCoreApplication.translate("ProfilerAnalysis", u"GameObject", None))
        self.cbxShowGlobalRtpc.setText(QCoreApplication.translate("ProfilerAnalysis", u"\u663e\u793a\u5168\u5c40\u503c", None))
        ___qtreewidgetitem3 = self.treeRtpcs.headerItem()
        ___qtreewidgetitem3.setText(4, QCoreApplication.translate("ProfilerAnalysis", u"\u8bf4\u660e", None))
        ___qtreewidgetitem3.setText(3, QCoreApplication.translate("ProfilerAnalysis", u"\u503c / \u4fe1\u606f", None))
        ___qtreewidgetitem3.setText(2, QCoreApplication.translate("ProfilerAnalysis", u"ID", None))
        ___qtreewidgetitem3.setText(1, QCoreApplication.translate("ProfilerAnalysis", u"\u7c7b\u578b", None))
        ___qtreewidgetitem3.setText(0, QCoreApplication.translate("ProfilerAnalysis", u"\u540d\u79f0", None))
        self.tabWidget.setTabText(self.tabWidget.indexOf(self.tabRtpc), QCoreApplication.translate("ProfilerAnalysis", u"RTPC", None))
        self.cbxShowGlobalSwitch.setText(QCoreApplication.translate("ProfilerAnalysis", u"\u663e\u793a\u5168\u5c40\u503c", None))
        ___qtreewidgetitem4 = self.treeSwitches.headerItem()
        ___qtreewidgetitem4.setText(4, QCoreApplication.translate("ProfilerAnalysis", u"\u8bf4\u660e", None))
        ___qtreewidgetitem4.setText(3, QCoreApplication.translate("ProfilerAnalysis", u"\u503c / \u4fe1\u606f", None))
        ___qtreewidgetitem4.setText(2, QCoreApplication.translate("ProfilerAnalysis", u"ID", None))
        ___qtreewidgetitem4.setText(1, QCoreApplication.translate("ProfilerAnalysis", u"\u7c7b\u578b", None))
        ___qtreewidgetitem4.setText(0, QCoreApplication.translate("ProfilerAnalysis", u"\u540d\u79f0", None))
        self.tabWidget.setTabText(self.tabWidget.indexOf(self.tabSwitch), QCoreApplication.translate("ProfilerAnalysis", u"Switch", None))
        self.cbxShowBusVoice.setText(QCoreApplication.translate("ProfilerAnalysis", u"Voice", None))
        self.cbxShowBusEffect.setText(QCoreApplication.translate("ProfilerAnalysis", u"Effect", None))
        ___qtreewidgetitem5 = self.treeBusses.headerItem()
        ___qtreewidgetitem5.setText(4, QCoreApplication.translate("ProfilerAnalysis", u"\u8bf4\u660e", None))
        ___qtreewidgetitem5.setText(3, QCoreApplication.translate("ProfilerAnalysis", u"\u503c / \u4fe1\u606f", None))
        ___qtreewidgetitem5.setText(2, QCoreApplication.translate("ProfilerAnalysis", u"ID", None))
        ___qtreewidgetitem5.setText(1, QCoreApplication.translate("ProfilerAnalysis", u"\u7c7b\u578b", None))
        ___qtreewidgetitem5.setText(0, QCoreApplication.translate("ProfilerAnalysis", u"\u540d\u79f0", None))
        self.tabWidget.setTabText(self.tabWidget.indexOf(self.tabBus), QCoreApplication.translate("ProfilerAnalysis", u"Bus", None))
    # retranslateUi

