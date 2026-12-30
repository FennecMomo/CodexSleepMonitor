import os, tempfile, pathlib, sys

import App as a
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt, QPoint, QEvent, QPointF
from PySide6.QtGui import QEnterEvent
app=a.QApplication([])
with tempfile.TemporaryDirectory() as temp:
    a.config=pathlib.Path(temp)/'interval.txt'
    a.scope=pathlib.Path(temp)/'antigravity.json'
    a.policy=pathlib.Path(temp)/'policy.json'
    a.Watch.start=lambda self: setattr(self,'status','本地监控中，2 个活动会话')
    a.log=lambda msg: None
    hits=[]
    a.shutdown=lambda: hits.append('shutdown')
    a.hibernate=lambda: hits.append(True)
    a.idle=lambda: 601
    a.scan=lambda *_: (['busy'],601,0)
    w=a.Window()
    w.setAttribute(Qt.WA_DontShowOnScreen); w.show()
    w.timer.timeout.connect(w.tick)
    def wait():
        for _ in range(40):
            QTest.qWait(50)
            if w.pending is None: return
        raise AssertionError('scan timeout')
    def shot(name):
        app.processEvents()
        if len(sys.argv)>1:
            w.grab().save(str(pathlib.Path(sys.argv[1])/(name+'.png')))
    shot('off')
    assert not w.now.isEnabled()
    w.toggle.click()
    wait()
    assert w.count.text()=='1'
    w.plus.click()
    assert a.config.read_text()=='21'
    w.minus.click()
    QTest.qWait(1500)
    assert w.clock.text().startswith('19:')
    shot('on')
    for b in (w.ag,w.off_btn,w.sleep_btn,w.answer,w.errors,w.minus,w.plus,w.now,w.toggle,w.logs):
        QTest.mouseMove(b,b.rect().center())
        pos=QPointF(b.rect().center())
        app.sendEvent(b,QEnterEvent(pos,pos,pos))
        assert b.underMouse()
        shot(b.text()+'hover')
        QTest.mousePress(b,Qt.LeftButton)
        assert b.isDown()
        shot(b.text()+'press')
        QTest.mouseRelease(b,Qt.LeftButton,pos=QPoint(-5,-5))
        QTest.mouseMove(w,QPoint(5,5))
        app.sendEvent(b,QEvent(QEvent.Leave))
        assert not b.isDown() and not b.underMouse()
    w.off_btn.click()
    w.ag.click()
    wait()
    assert w.off_btn.isChecked() and not w.sleep_btn.isChecked()
    shot('shutdown')
    w.sleep_btn.click()
    w.ag.click()
    wait()
    w.answer.click()
    w.errors.click()
    shot('changed')
    assert w.mode==1 and not w.errors.isChecked()
    w.answer.click()
    assert w.watch is None
    w.answer.click()
    w.errors.click()
    assert w.watch and w.errors.isChecked()
    w.interval.setFocus()
    w.interval.selectAll()
    QTest.keyClicks(w.interval,'1')
    QTest.keyClick(w.interval,Qt.Key_Return)
    assert not w.minus.isEnabled()
    w.interval.setValue(1440)
    assert not w.plus.isEnabled()
    w.interval.setValue(2)
    a.scan=lambda *_: ([],599,0)
    w.now.click()
    wait()
    assert not w.confirm
    a.scan=lambda *_: ([],601,0)
    w.deadline=0; w.tick()
    wait()
    assert w.confirm
    shot('confirm')
    a.scan=lambda *_: (['new'],601,0)
    w.deadline=0; w.tick()
    wait()
    assert not hits and not w.confirm
    a.scan=lambda *_: ([],601,0)
    for _ in range(2):
        w.deadline=0; w.tick()
        wait()
    assert hits==[True] and not w.running
    w.off_btn.click()
    w.toggle.click()
    wait()
    assert w.confirm and '关机' in w.caption.text()
    w.deadline=0; w.tick()
    wait()
    assert hits==[True,'shutdown'] and not w.running and w.sleep_btn.isChecked()
    w.toggle.click()
    w.toggle.click()
    assert not w.running and w.pending is None
    w.install_tray()
    assert w.tray.isVisible() and not w.check_action.isEnabled()
    w.menu.setAttribute(Qt.WA_DontShowOnScreen)
    w.menu.adjustSize()
    def preview(title):
        if len(sys.argv)>1:
            w.menu.grab().save(str(pathlib.Path(sys.argv[1])/(title+'.png')))
    preview('disabled')
    a.scan=lambda *_: (['busy'],0,0)
    w.run_action.trigger()
    wait()
    assert w.check_action.isEnabled()
    w.close()
    assert not w.isVisible() and w.running
    w.deadline=0
    QTest.qWait(800)
    assert w.count.text()=='2' and '2 次' in w.tray.toolTip()
    w.tray.activated.emit(a.QSystemTrayIcon.DoubleClick)
    assert w.isVisible() and w.running
    w.close()
    w.menu.actions()[0].trigger()
    assert w.isVisible()
    for i,action in enumerate(w.menu.actions()):
        if not action.isSeparator():
            QTest.mouseMove(w.menu,w.menu.actionGeometry(action).center())
            w.menu.setActiveAction(action)
            preview('menu'+str(i))
    w.menu.setActiveAction(None)
    w.check_action.trigger()
    wait()
    assert w.count.text()=='3'
    w.run_action.trigger()
    assert not w.running and not w.check_action.isEnabled()
    second=a.Window(); assert second.interval.value()==2
    w.run_action.trigger()
    w.menu.actions()[-1].trigger()
    assert not w.running and not w.tray.isVisible()
    print('PASS')
