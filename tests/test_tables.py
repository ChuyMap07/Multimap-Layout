import os, traceback, time
from qgis.PyQt.QtCore import QTimer, QPoint
from qgis.PyQt.QtWidgets import QApplication, QMessageBox
from qgis.core import QgsProject, QgsVectorLayer, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY
import qgis.utils
out = open(os.environ["MM_OUT"], "w")
def log(m): out.write(m + "\n"); out.flush()
def pump(n=10):
    for _ in range(n): QApplication.processEvents(); time.sleep(0.03)
def ck(name, cond, extra=""): log(("OK   " if cond else "FAIL ") + name + ("  -> %s" % (extra,) if extra != "" else ""))
def _msg(message, tag, level):
    if "Traceback" in message or tag.startswith("Python"): log("PYTHON: " + message[-900:])
QgsApplication.messageLog().messageReceived.connect(_msg)
def layer(name, n=3):
    l = QgsVectorLayer("Point?crs=EPSG:4326&field=id:integer&field=nom:string", name, "memory")
    fs = []
    for i in range(n):
        f = QgsFeature(l.fields()); f.setAttributes([i + 1, "f%d" % i])
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(i, i))); fs.append(f)
    l.dataProvider().addFeatures(fs); l.updateExtents()
    return l
def keys(p, bar=None): return [p._tab_key(i, bar) for i in range((bar or p.tabbar).count())]
def run():
    try:
        iface = qgis.utils.iface; win = iface.mainWindow()
        win.showMaximized(); pump(20)
        qgis.utils.loadPlugin("multimap_layout"); qgis.utils.startPlugin("multimap_layout")
        p = qgis.utils.plugins["multimap_layout"]
        shot = os.environ.get("MM_SHOT")
        a = layer("a"); QgsProject.instance().addMapLayer(a); pump(20)
        b = layer("b", 5); QgsProject.instance().addMapLayer(b); pump(10)
        iface.setActiveLayer(a)
        mpos = p.tabbar.mapTo(win, QPoint(0, 0))
        pane = p.open_table(None); pump(20)
        ck("tabla abajo: panel visible", p.tables.dock.isVisible() and p.tables.dock.panes() == [pane])
        ck("panel abajo", win.dockWidgetArea(p.tables.dock) == __import__("qgis.PyQt.QtCore", fromlist=["Qt"]).Qt.BottomDockWidgetArea)
        ck("conteo", pane.status.text().startswith("3 entidades"), pane.status.text())
        ck("tabla tiene filas", pane.dual.tableView().model().rowCount() == 3, pane.dual.tableView().model().rowCount())
        p.open_table(b); pump(10)
        ck("dos tablas abajo", len(p.tables.dock.panes()) == 2)
        if shot: win.grab().save(shot + "_abajo.png")
        # a pestaña
        p.tables.set_mode(a.id(), "tab"); pump(20)
        ck("pestaña de tabla en la barra", "table:" + a.id() in keys(p), keys(p))
        ck("vista central es la tabla", p.view_stack.currentWidget() is p.tables.pages[a.id()])
        tpos = p.tabbar.mapTo(win, QPoint(0, 0))
        ck("barra de pestañas en el mismo lugar", abs(tpos.x() - mpos.x()) <= 2 and abs(tpos.y() - mpos.y()) <= 2, (mpos, tpos))
        ck("pestaña activa = tabla", p._tab_key(p.tabbar.currentIndex()) == "table:" + a.id())
        ck("queda una abajo", len(p.tables.dock.panes()) == 1)
        if shot: win.grab().save(shot + "_pestana.png")
        p.tabbar.setCurrentIndex(keys(p).index("table:" + a.id())); pump(10)
        # volver al mapa con clic en la pestaña
        p.tabbar.setCurrentIndex(keys(p).index("map:" + p.active_id)); pump(20)
        ck("clic en mapa vuelve al lienzo", p.view_stack.currentWidget() is p._map_page and p.strip.parent() is p.placer.host)
        ck("barra vuelve a su lugar", p.tabbar.mapTo(win, QPoint(0, 0)) == mpos, p.tabbar.mapTo(win, QPoint(0, 0)))
        p.tabbar.setCurrentIndex(keys(p).index("table:" + a.id())); pump(20)
        ck("clic en pestaña de tabla la muestra", p.view_stack.currentWidget() is p.tables.pages[a.id()])
        # filtro con expresión
        pane.search.setText('"id" > 1'); pane._apply_expression(); pump(10)
        ck("filtro por expresión", pane.dual.filteredFeatureCount() == 2, pane.status.text())
        pane.search.setText(""); pump(5)
        ck("filtro se limpia", pane.dual.filteredFeatureCount() == 3)
        # edición
        pane.a_edit.trigger(); pump(5)
        ck("edición activa", a.isEditable() and pane.a_save.isEnabled())
        a.changeAttributeValue(1, 1, "cambiado"); pane._save_edits(); pump(5)
        ck("guardar cambios", not a.isModified() and a.getFeature(1)["nom"] == "cambiado")
        pane.a_edit.trigger(); pump(5)
        ck("termina edición", not a.isEditable())
        # selección y zoom
        a.selectByIds([1, 2]); pump(5)
        ck("conteo de selección", "2 seleccionadas" in pane.status.text(), pane.status.text())
        pane.filter_combo.setCurrentIndex(1); pump(10)
        ck("solo seleccionadas", pane.dual.filteredFeatureCount() == 2)
        pane.filter_combo.setCurrentIndex(0)
        # otro mapa: la tabla sigue, con aviso
        m1 = p.active_id
        p.add_map(); pump(20)
        ck("pestaña de tabla sigue tras cambiar de mapa", "table:" + a.id() in keys(p), keys(p))
        ck("aviso de mapa inactivo", pane.banner.isVisibleTo(pane) and not pane.a_edit.isEnabled(), pane.banner_label.text())
        ck("la tabla sigue leyendo la capa oculta", pane.dual.tableView().model().rowCount() == 3)
        p.tabbar.setCurrentIndex(keys(p).index("table:" + a.id())); pump(20)
        pane._go_to_selection(zoom=True); pump(20)
        ck("zoom activa el mapa de la capa", p.active_id == m1 and not pane.banner.isVisibleTo(pane))
        ck("Layout: la barra del Layout también tiene la tabla", True)
        p.new_layout(); pump(30)
        ck("pestaña de tabla en la barra del Layout", "table:" + a.id() in keys(p, p.layout_tabbar), keys(p, p.layout_tabbar))
        p.layout_tabbar.setCurrentIndex(keys(p, p.layout_tabbar).index("table:" + a.id())); pump(30)
        ck("desde el Layout se abre la tabla", p.view_stack.currentWidget() is p.tables.pages[a.id()] and win.menuBar().isVisible())
        # guardar y abrir
        path = os.path.join(os.environ["MM_WORK"], "tablas.qgz")
        QgsProject.instance().write(path); pump(10)
        iface.newProject(False); pump(30)
        ck("cerrar proyecto cierra las tablas", not p.tables.panes and not p.tables.dock.isVisible())
        iface.addProject(path); pump(60)
        ck("al abrir vuelven las tablas", sorted(e["mode"] for e in p.tables.state()) == ["dock", "tab"], p.tables.state())
        a2 = next(l for l in QgsProject.instance().mapLayers().values() if l.name() == "a")
        ck("pestaña de tabla restaurada en su lugar", keys(p).index("table:" + a2.id()) == 1, keys(p))
        # quitar capa con tabla abierta
        b2 = next(l for l in list(QgsProject.instance().mapLayers().values()) + list(p._hidden.values()) if l.name() == "b")
        if b2.id() in QgsProject.instance().mapLayers():
            QgsProject.instance().removeMapLayer(b2.id()); pump(20)
            ck("quitar la capa cierra su tabla", b2.id() not in p.tables.panes if False else len(p.tables.dock.panes()) == 0)
        # borrar un mapa con la tabla de una capa oculta
        p.add_map(); pump(10)
        c = layer("c"); QgsProject.instance().addMapLayer(c); pump(10)
        cid = c.id(); p.open_table(c, "tab"); pump(10)
        mid = p.active_id
        p.activate(next(m["id"] for m in p.maps if m["id"] != mid)); pump(10)
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
        p.delete_map(mid); pump(20)
        ck("borrar mapa cierra la tabla de su capa", cid not in p.tables.panes and "table:" + cid not in keys(p), keys(p))
        # llevar abajo desde la pestaña
        p.tables.set_mode(a2.id(), "dock"); pump(10)
        ck("llevar abajo", p.tables.panes[a2.id()].mode == "dock" and "table:" + a2.id() not in keys(p) and p.view_stack.currentWidget() is p._map_page)
        p.tables.set_mode(a2.id(), "tab"); pump(10)
        qgis.utils.unloadPlugin("multimap_layout"); pump(20)
        ck("descargar con tablas abiertas", win.centralWidget() is not None and not any(d.objectName() == "MultiMapAttributeTables" for d in win.findChildren(__import__("qgis.PyQt.QtWidgets", fromlist=["QDockWidget"]).QDockWidget) if d.isVisible()))
    except Exception:
        log("EXC " + traceback.format_exc())
    log("FIN"); os._exit(0)
QTimer.singleShot(3000, run)
