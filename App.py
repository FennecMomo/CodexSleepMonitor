import math, json
from Guard import Watch
from PySide6.QtWidgets import QSystemTrayIcon, QMenu
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor, QPen
from concurrent.futures import ThreadPoolExecutor
from Monitor import C, kernel, name, base, time, sys, os, scan, log, logfile, hibernate, shutdown, idle
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QVBoxLayout,
    QHBoxLayout, QPushButton, QSpinBox, QFrame, QProgressBar)

config = base/'interval.txt'
scope = base/'antigravity.json'
policy = base/'policy.json'
style = """
QWidget {color:#203850;font: 15px "Microsoft YaHei UI"}
QWidget#window {background:qlineargradient(x2:0.4,y2:1,stop:0 #fafcff,stop:1 #e6eff5)}
QFrame#hero {border-radius:16px;background:qlineargradient(x2:1,y2:0.5,stop:0 #122b49,stop:1 #145e68)}
#hero QLabel {color:#c6e6eb}
#hero #clock {font:bold 46px Consolas;color:white}
#hero #count {font:bold 34px Consolas;color:white}
#title {font:bold 20px "Microsoft YaHei UI"}
#status {color:#08685d;font-weight:bold}
QProgressBar {border:none;background:rgba(255,255,255,35);border-radius:2px}
QProgressBar::chunk {background:qlineargradient(x2:1,stop:0 #43ccbc,stop:1 #a2f8d0);border-radius:2px}
QPushButton,QSpinBox {border:1px solid #c1d2df;border-radius:8px;padding:7px 11px;
background:qlineargradient(y2:1,stop:0 white,stop:1 #e6eff7)}
QPushButton:hover,QSpinBox:hover,QSpinBox:focus {border-color:#16857d;background:qlineargradient(y2:1,stop:0 white,stop:1 #d3f4ec)}
QPushButton:pressed {background:qlineargradient(y2:1,stop:0 #bbd9da,stop:1 #e1f4f3)}
QPushButton:disabled {color:#8296a6;background:qlineargradient(y2:1,stop:0 #eef2f6,stop:1 #e4e9ef)}
QPushButton:checked {color:#075a56;background:qlineargradient(y2:1,stop:0 #dcf7f1,stop:1 #bfe4df)}
QPushButton:checked:hover {background:qlineargradient(y2:1,stop:0 #cbf2ea,stop:1 #93dace)}
QPushButton:checked:pressed {background:qlineargradient(y2:1,stop:0 #8bc9c2,stop:1 #c0ece6)}
#primary {color:white;border-color:#10736c;background:qlineargradient(y2:1,stop:0 #13877c,stop:1 #09665f)}
#primary:hover {background:qlineargradient(y2:1,stop:0 #1b9c8d,stop:1 #08766b)}
#primary:pressed {background:qlineargradient(y2:1,stop:0 #064e4a,stop:1 #117269)}
"""

class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Codex 自动休眠')
        self.setObjectName('window')
        self.setAttribute(Qt.WA_StyledBackground)
        self.setStyleSheet(style)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22,20,22,22)
        layout.setSpacing(16)
        def label(text,key=''):
            w=QLabel(text)
            w.setObjectName(key)
            return w
        def row(parent,*widgets):
            line=QHBoxLayout()
            parent.addLayout(line)
            for w in widgets:
                if w is None: line.addStretch()
                else: line.addWidget(w)
        self.status=label('未开启','status')
        row(layout,label('Codex 自动休眠','title'),None,self.status)
        hero=QFrame(objectName='hero')
        layout.addWidget(hero)
        box=QVBoxLayout(hero)
        box.setContentsMargins(20,16,20,18)
        self.caption=label('距离下次检查')
        row(box,self.caption,None,label('本轮检查次数'))
        self.clock=label('--:--','clock')
        self.count=label('0','count')
        row(box,self.clock,None,self.count)
        self.bar=QProgressBar(textVisible=False)
        self.bar.setFixedHeight(5)
        self.bar.setValue(0)
        box.addWidget(self.bar)
        self.interval=QSpinBox()
        self.interval.setRange(1,1440)
        self.interval.setButtonSymbols(QSpinBox.NoButtons)
        self.interval.setAlignment(Qt.AlignCenter)
        self.interval.setFixedWidth(86)
        self.interval.setKeyboardTracking(False)
        try: minutes=int(config.read_text())
        except (ValueError,OSError): minutes=20
        self.interval.setValue(minutes)
        self.interval.valueChanged.connect(self.change)
        self.minus=QPushButton('−')
        self.plus=QPushButton('+')
        for button,fn in [(self.minus,self.interval.stepDown),(self.plus,self.interval.stepUp)]:
            button.setFixedWidth(40)
            button.clicked.connect(fn)
        row(layout,label('检查间隔'),None,self.minus,self.interval,self.plus,label('分钟'))
        self.sleep_btn=QPushButton('休眠',checkable=True,checked=True)
        self.off_btn=QPushButton('关机',checkable=True)
        for button in (self.sleep_btn,self.off_btn):
            button.setAutoExclusive(True)
            button.setMinimumWidth(85)
        self.off_btn.toggled.connect(self.power_changed)
        row(layout,label('本轮完成后'),None,self.sleep_btn,self.off_btn)
        self.ag=QPushButton(checkable=True)
        try: self.ag.setChecked(json.loads(scope.read_text()) is True)
        except (OSError,ValueError): pass
        self.ag.setText('已开启' if self.ag.isChecked() else '未开启')
        self.ag.toggled.connect(self.scope_changed)
        row(layout,label('同时监控 Antigravity'),None,self.ag)
        self.watch=None
        try:
            mode,errors=json.loads(policy.read_text())
            if type(mode)!=int or mode not in range(3) or type(errors)!=bool:
                raise ValueError()
        except (ValueError,TypeError,OSError):
            mode,errors=0,True
        self.mode=mode
        self.answer=QPushButton()
        self.answer.clicked.connect(self.cycle)
        self.errors=QPushButton()
        self.errors.setCheckable(True)
        self.errors.setChecked(errors)
        self.errors.clicked.connect(self.save_policy)
        row(layout,label('遇到普通提问'),None,self.answer)
        row(layout,label('会话报错或连续重试 3 组 5/5'),None,self.errors)
        self.link=label('')
        layout.addWidget(self.link)
        self.policy_labels()
        self.last=label('上次检查   —')
        self.busy=label('待处理会话   —')
        row(layout,self.last,None,self.busy)
        self.info=label('键鼠空闲满 10 分钟且无任务时，复查后休眠')
        layout.addWidget(self.info)
        self.logs=QPushButton('查看日志')
        self.logs.clicked.connect(self.show_log)
        self.now=QPushButton('立即检查')
        self.now.clicked.connect(self.manual)
        self.toggle=QPushButton('开始监控',objectName='primary')
        self.toggle.clicked.connect(self.switch)
        row(layout,self.logs,self.now,self.toggle)
        self.last_check=None
        self.running=self.confirm=False
        self.pending=None
        self.pool=ThreadPoolExecutor(1)
        self.timer=QTimer(self)

        self.timer.timeout.connect(self.link_status)
        self.timer.start(200)
        self.controls()
        self.setFixedSize(max(440,self.sizeHint().width()),self.sizeHint().height())

    def action_label(self):
        return '关机' if self.off_btn.isChecked() else '休眠'

    def power_changed(self):
        if self.running:
            self.schedule()
            log('本轮完成后'+self.action_label())
        self.info.setText('键鼠空闲满 10 分钟且无任务时，复查后'+self.action_label())
        self.update_tray()

    def scope_changed(self,enabled):
        self.ag.setText('已开启' if enabled else '未开启')
        if self.running:
            self.manual()
        try: scope.write_text(json.dumps(enabled))
        except OSError: self.info.setText('监控范围未能保存')

    def policy_labels(self):
        self.answer.setText(('暂缓，后续处理','你自己看着办','不自动回复')[self.mode]+'  ⇄')
        self.errors.setText('自动停止' if self.errors.isChecked() else '不停止')
        self.link_status()

    def link_status(self):
        text=self.watch.status if self.watch else ('会话控制已关闭' if self.mode==2 and not self.errors.isChecked() else '开启后自动检查本机任务')
        if text!=self.link.text():
            self.link.setText(text)
            if self.watch: log(text)

    def cycle(self):
        self.mode=(self.mode+1)%3
        self.save_policy()

    def save_policy(self):
        self.control()
        self.policy_labels()
        try: policy.write_text(json.dumps([self.mode,self.errors.isChecked()]))
        except OSError: self.info.setText('会话设置未能保存')

    def control(self):
        if self.watch:
            self.watch.cancel.set()
            self.watch=None
        if self.running and (self.mode!=2 or self.errors.isChecked()):
            self.watch=Watch(self.mode,self.errors.isChecked())
            self.watch.start()
        self.link_status()

    def show_log(self):
        logfile.touch()
        os.startfile(logfile)

    def controls(self):
        self.minus.setEnabled(self.interval.value()>1)
        self.plus.setEnabled(self.interval.value()<1440)
        self.now.setEnabled(self.running and self.pending is None)
        self.update_tray()

    def change(self,n):
        self.controls()
        if self.running: self.schedule()
        try: config.write_text(str(n))
        except OSError: self.info.setText('间隔已更改，但无法保存到文件')

    def schedule(self,confirm=False):
        self.confirm=confirm
        self.span=30 if confirm else self.interval.value()*60
        self.deadline=time.monotonic()+self.span
        self.caption.setText('距离'+self.action_label()+'复查' if confirm else '距离下次检查')
        self.status.setText('等待复查' if confirm else '监控中')
        self.render()
        self.update_tray()

    def render(self):
        left=max(0,math.ceil(self.deadline-time.monotonic()))
        self.clock.setText(f'{left//60:02}:{left%60:02}')
        self.bar.setValue(int(100*(self.span-left)/self.span))
        return left

    def switch(self):
        self.running=not self.running
        self.control()
        self.toggle.setText('停止监控' if self.running else '开始监控')
        if self.running:
            self.last_check=None
            self.count.setText('0')
            self.manual()
        else:
            self.pending=None
            self.status.setText('已停止')
            self.caption.setText('距离下次检查')
            self.clock.setText('--:--')
            self.bar.setValue(0)
            self.sleep_btn.setChecked(True)
            self.info.setText('本轮已结束，不会执行电源操作')
        self.controls()
        log('开启监控' if self.running else '监控结束')

    def manual(self):
        self.schedule()
        self.begin()

    def begin(self):
        self.pending=self.pool.submit(scan,self.ag.isChecked())
        self.status.setText('检查中')
        self.controls()

    def tick(self):
        if not self.running: return
        if self.pending is None:
            if not self.render(): self.begin()
            return
        if not self.pending.done(): return
        job,self.pending=self.pending,None
        self.controls()
        self.last.setText(time.strftime('上次检查   %H:%M:%S'))
        self.count.setText(str(int(self.count.text())+1))
        try:
            busy,secs,warm=job.result()
            self.last_check=dict(at=time.strftime('%Y-%m-%d %H:%M:%S'),pending=busy,idleSeconds=secs,preloaded=warm)
            self.busy.setText(f'待处理会话   {len(busy)}')
            ag_count=sum(x.startswith('AG:') for x in busy)
            extra=f' · AG {ag_count}' if self.ag.isChecked() else ''
            self.info.setText(f'键鼠空闲 {secs//60} 分 {secs%60:02} 秒 · {self.action_label()}需 10 分钟{extra}')
            log(f'第 {self.count.text()} 次，待处理 {len(busy)} 个 {" ".join(busy)}，输入空闲 {secs} 秒')
            ready=not busy and secs>=600
            if ready and self.confirm and idle()>=600:
                log('复查通过，准备'+self.action_label())
                if self.off_btn.isChecked():
                    shutdown()
                else:
                    hibernate()
                self.switch()
            else:
                self.schedule(ready)
        except Exception as e:
            self.last_check=dict(error=str(e))
            self.schedule()
            self.busy.setText('待处理会话   未知')
            self.info.setText('Antigravity 状态未知，已跳过本次操作' if 'Antigravity' in str(e) else f'本次检查或{self.action_label()}失败，已跳过。请查看日志')
            log(str(e))

    def install_tray(self):
        self.tray=QSystemTrayIcon(self)
        self.icons={}
        for active,color in [(False,'#657487'),(True,'#008969')]:
            pix=QPixmap(64,64)
            pix.fill(Qt.transparent)
            painter=QPainter(pix)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setBrush(QColor(color))
            painter.setPen(QPen(Qt.white,4))
            painter.drawEllipse(3,3,58,58)
            painter.setPen(QPen(Qt.white,6,Qt.SolidLine,Qt.RoundCap))
            if active:
                painter.drawLine(32,15,32,32)
                painter.drawLine(32,32,44,39)
            else:
                for x in (24,40):
                    painter.drawLine(x,21,x,43)
            painter.end()
            self.icons[active]=QIcon(pix)
        self.menu=QMenu(self)
        self.menu.setStyleSheet("""
            QMenu {background:qlineargradient(y2:1,stop:0 #fcfeff,stop:1 #e6eff5);
                   padding:5px;border:1px solid #b5c8d6}
            QMenu::item {padding:7px 28px 7px 14px;border-radius:5px}
            QMenu::item:selected {background:qlineargradient(y2:1,stop:0 #14887c,stop:1 #09665f);color:white}
            QMenu::item:disabled {color:#8296a6}
            QMenu::separator {height:1px;background:#bfd0d9;margin:4px}
        """)
        self.menu.addAction('显示窗口',self.restore)
        self.check_action=self.menu.addAction('立即检查',self.manual)
        self.run_action=self.menu.addAction('开始监控',self.switch)
        self.menu.addSeparator()
        self.menu.addAction('退出程序',self.exit_app)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.activate_tray)
        self.update_tray()
        self.tray.show()
        self.timer.timeout.connect(self.update_tray)

    def activate_tray(self,reason):
        if reason==QSystemTrayIcon.DoubleClick:
            self.restore()

    def restore(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def update_tray(self):
        if not hasattr(self,'tray'): return
        icon=self.icons[self.running]
        if self.tray.icon().cacheKey()!=icon.cacheKey():
            self.tray.setIcon(icon)
            self.setWindowIcon(icon)
        self.run_action.setText(self.toggle.text())
        self.check_action.setEnabled(self.now.isEnabled())
        tip=f'Codex 自动休眠 · {self.status.text()}\n本轮检查 {self.count.text()} 次'
        if self.running:
            tip+=f'\n本轮完成后{self.action_label()} · {self.caption.text()} {self.clock.text()}'
            tip+='\n'+self.link.text()
        if self.tray.toolTip()!=tip:
            self.tray.setToolTip(tip)

    def stop(self):
        if self.running: self.switch()

    def exit_app(self):
        self.timer.stop()
        self.stop()
        self.tray.hide()
        QApplication.quit()

    def closeEvent(self,event):
        if hasattr(self,'tray') and self.tray.isVisible() and QSystemTrayIcon.isSystemTrayAvailable():
            event.ignore()
            self.hide()
        else:
            self.stop()
            event.accept()

def main():
    import Cli
    app=QApplication([sys.argv[0]])
    args=sys.argv[1:]
    if args and args[0] not in ('tray','open','--host'):
        sys.exit(Cli.run(args))
    event=C.c_void_p(kernel.CreateEventW(None,True,False,name))
    exists=C.get_last_error()==183
    if not event: raise C.WinError()
    if 'stop' in sys.argv:
        if exists: kernel.SetEvent(event)
        else: C.windll.user32.MessageBoxW(None,'当前未开启监控','Codex 自动休眠',64)
    elif exists:

        handle=C.c_void_p(kernel.CreateEventW(None,False,False,name+('Start' if 'start' in sys.argv else 'Show')))
        kernel.SetEvent(handle)
    else:
        show=C.c_void_p(kernel.CreateEventW(None,False,False,name+'Show'))
        start=C.c_void_p(kernel.CreateEventW(None,False,False,name+'Start'))
        if getattr(sys,'frozen',False):
            import threading, Updates
            if not Updates.claim():
                return
            try:
                Updates.cleanup()
            except Exception as exc:
                log('清理上次安装缓存失败 '+type(exc).__name__)
            threading.Thread(target=Updates.background,daemon=True).start()
        win=Window()
        win.install_tray()
        win.command_server=Cli.listen(win)
        def poll():
            if kernel.WaitForSingleObject(event,0)==0:
                kernel.ResetEvent(event)
                win.stop()
                return
            request=kernel.WaitForSingleObject(start,0)==0
            if request or kernel.WaitForSingleObject(show,0)==0:
                win.restore()
                if request and not win.running: win.switch()
        win.timer.timeout.connect(poll)
        win.timer.timeout.connect(win.tick)
        if 'tray' not in sys.argv or not QSystemTrayIcon.isSystemTrayAvailable():
            win.show()
        if 'start' in sys.argv: win.switch()
        sys.exit(app.exec())


if __name__=='__main__':
    main()
