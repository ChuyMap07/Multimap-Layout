# -*- coding: utf-8 -*-
"""Tablas de atributos al estilo ArcGIS Pro.

* Por defecto se abren ABAJO, en un panel con una pestaña por tabla (como el panel de
  tablas de ArcGIS Pro). El panel se puede mover a cualquier borde o dejar flotante.
* Cualquier tabla puede pasar a ser una PESTAÑA INDEPENDIENTE, junto a las de mapas y
  Layouts, y volver abajo cuando se quiera.
* Cada tabla sigue a su capa: si la capa es de un mapa que no está activo, la tabla se
  puede consultar, pero para editar o hacer zoom hay que activar su mapa (un botón lo hace).
"""
from qgis.core import QgsApplication, QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeatureRequest
from qgis.gui import QgsAttributeEditorContext, QgsAttributeTableFilterModel, QgsDualView
from qgis.PyQt.QtCore import QSize, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QDockWidget,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

try:
    from qgis.PyQt import sip
except ImportError:  # pragma: no cover
    import sip

from .common import qenum

DOCK = "dock"
TAB = "tab"


def table_icon():
    return QgsApplication.getThemeIcon("/mActionOpenTable.svg")


def _icon(name):
    return QgsApplication.getThemeIcon(name)


def _filter_mode(name):
    return qenum(QgsAttributeTableFilterModel, "FilterMode", name)


def _view_mode(name):
    return qenum(QgsDualView, "ViewMode", name)


class AttributeTablePane(QWidget):
    """Una tabla de atributos (QgsDualView) con su barra de herramientas."""

    moveRequested = pyqtSignal(str)     # "tab" | "dock"
    closeRequested = pyqtSignal()

    FILTERS = (("ShowAll", "Todas las entidades"),
               ("ShowSelected", "Solo seleccionadas"),
               ("ShowVisible", "Visibles en el mapa"),
               ("ShowEdited", "Editadas y nuevas"))

    def __init__(self, manager, layer, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.plugin = manager.plugin
        self.layer = layer
        self.layer_id = layer.id()
        self.mode = DOCK
        self._closed = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        tb = QToolBar(self)
        tb.setIconSize(QSize(18, 18))
        self.toolbar = tb
        self.a_edit = tb.addAction(_icon("/mActionToggleEditing.svg"), "Alternar edición")
        self.a_edit.setCheckable(True)
        self.a_edit.triggered.connect(self._toggle_edit)
        self.a_save = tb.addAction(_icon("/mActionSaveEdits.svg"), "Guardar cambios")
        self.a_save.triggered.connect(self._save_edits)
        self.a_delete = tb.addAction(_icon("/mActionDeleteSelectedFeatures.svg"), "Borrar entidades seleccionadas")
        self.a_delete.triggered.connect(self._delete_selected)
        tb.addSeparator()
        a = tb.addAction(_icon("/mActionSelectAll.svg"), "Seleccionar todo")
        a.triggered.connect(lambda *_: self.layer.selectAll())
        a = tb.addAction(_icon("/mActionInvertSelection.svg"), "Invertir selección")
        a.triggered.connect(lambda *_: self.layer.invertSelection())
        a = tb.addAction(_icon("/mActionDeselectActiveLayer.svg"), "Quitar selección")
        a.triggered.connect(lambda *_: self.layer.removeSelection())
        tb.addSeparator()
        self.a_zoom = tb.addAction(_icon("/mActionZoomToSelected.svg"), "Zoom a la selección")
        self.a_zoom.triggered.connect(lambda *_: self._go_to_selection(zoom=True))
        self.a_pan = tb.addAction(_icon("/mActionPanToSelected.svg"), "Desplazar a la selección")
        self.a_pan.triggered.connect(lambda *_: self._go_to_selection(zoom=False))
        tb.addSeparator()
        self.filter_combo = QComboBox(tb)
        for _key, text in self.FILTERS:
            self.filter_combo.addItem(text)
        self.filter_combo.setToolTip("Qué entidades mostrar")
        self.filter_combo.currentIndexChanged.connect(self._apply_filter_mode)
        tb.addWidget(self.filter_combo)
        self.search = QLineEdit(tb)
        self.search.setPlaceholderText("Filtrar con expresión, p. ej. \"poblacion\" > 1000  (Enter)")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(220)
        self.search.returnPressed.connect(self._apply_expression)
        self.search.textChanged.connect(lambda t: t or self._apply_filter_mode())
        tb.addWidget(self.search)
        tb.addSeparator()
        self.a_form = tb.addAction(_icon("/mActionFormView.svg"), "Vista de formulario")
        self.a_form.setCheckable(True)
        self.a_form.triggered.connect(self._toggle_form)
        # "Abajo / En pestaña" y "Cerrar" quedan fuera de la barra: siempre visibles aunque la
        # barra no quepa y esconda herramientas en su menu ».
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 4, 0)
        top.setSpacing(2)
        top.addWidget(tb, 1)
        self.btn_move = QToolButton(self)
        self.btn_move.setAutoRaise(True)
        self.btn_move.setToolButtonStyle(qenum(Qt, "ToolButtonStyle", "ToolButtonTextBesideIcon"))
        self.btn_move.clicked.connect(self._request_move)
        top.addWidget(self.btn_move)
        self.btn_close = QToolButton(self)
        self.btn_close.setAutoRaise(True)
        self.btn_close.setText("\u2715")
        self.btn_close.setToolTip("Cerrar tabla")
        self.btn_close.clicked.connect(lambda *_: self.closeRequested.emit())
        top.addWidget(self.btn_close)
        lay.addLayout(top)

        # Aviso cuando la capa es de un mapa que no esta activo.
        self.banner = QWidget(self)
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(8, 3, 8, 3)
        self.banner_label = QLabel(self.banner)
        self.banner_btn = QPushButton("Activar mapa", self.banner)
        self.banner_btn.clicked.connect(self._activate_owner)
        bl.addWidget(self.banner_label, 1)
        bl.addWidget(self.banner_btn)
        self.banner.setStyleSheet("background: rgba(230, 160, 30, 60);")
        lay.addWidget(self.banner)

        self.dual = QgsDualView(self)
        context = QgsAttributeEditorContext()
        try:
            context.setVectorLayerTools(self.plugin.iface.vectorLayerTools())
        except Exception:
            pass
        try:
            context.setMapCanvas(self.plugin.canvas)
        except Exception:
            pass
        try:
            context.setMainMessageBar(self.plugin.iface.messageBar())
        except Exception:
            pass
        self.dual.init(layer, self.plugin.canvas, QgsFeatureRequest(), context)
        self.dual.setView(_view_mode("AttributeTable"))
        lay.addWidget(self.dual, 1)

        self.status = QLabel(self)
        self.status.setContentsMargins(6, 2, 6, 2)
        lay.addWidget(self.status)

        self._layer_slots = []
        for sig, slot in ((layer.selectionChanged, self._update_status),
                          (layer.editingStarted, self.refresh),
                          (layer.editingStopped, self.refresh),
                          (layer.featureAdded, self._update_status),
                          (layer.featureDeleted, self._update_status),
                          (layer.nameChanged, self._on_name_changed),
                          (layer.willBeDeleted, self._on_layer_deleted)):
            try:
                sig.connect(slot)
                self._layer_slots.append((sig, slot))
            except Exception:
                pass
        try:
            self.dual.filterChanged.connect(self._update_status)
        except Exception:
            pass
        self.set_mode(DOCK)
        self.refresh()

    # ----------------------------------------------------------- estado
    def title(self):
        try:
            return self.layer.name()
        except RuntimeError:
            return "Tabla"

    def set_mode(self, mode):
        self.mode = mode
        if mode == TAB:
            self.btn_move.setText("Abajo")
            self.btn_move.setIcon(_icon("/mDockify.svg"))
            self.btn_move.setToolTip("Llevar la tabla al panel de tablas de abajo")
        else:
            self.btn_move.setText("En pestaña")
            self.btn_move.setIcon(_icon("/mActionOpenTable.svg"))
            self.btn_move.setToolTip("Abrir la tabla como pestaña independiente (junto a mapas y Layouts)")
        # En el panel de abajo la pestaña ya tiene su X.
        self.btn_close.setVisible(mode == TAB)

    def owner_map(self):
        return self.manager.owner_map(self.layer_id)

    def in_active_map(self):
        return self.manager.layer_in_active_map(self.layer_id)

    def refresh(self, *_):
        if self._closed:
            return
        active = self.in_active_map()
        try:
            editing = self.layer.isEditable()
        except RuntimeError:
            return
        self.a_edit.blockSignals(True)
        self.a_edit.setChecked(editing)
        self.a_edit.blockSignals(False)
        self.a_edit.setEnabled(active or editing)
        self.a_save.setEnabled(editing)
        self.a_delete.setEnabled(editing)
        if active:
            self.banner.hide()
        else:
            m = self.owner_map()
            name = m["name"] if m else "otro mapa"
            self.banner_label.setText("Esta capa es de «%s», que no está activo: la tabla se puede "
                                      "consultar; para editar o hacer zoom, activa su mapa." % name)
            self.banner_btn.setText("Activar «%s»" % name)
            self.banner_btn.setVisible(m is not None)
            self.banner.show()
        self._update_status()

    def _update_status(self, *_):
        if self._closed:
            return
        try:
            total = self.layer.featureCount()
            sel = self.layer.selectedFeatureCount()
        except RuntimeError:
            return
        try:
            shown = self.dual.filteredFeatureCount()
        except Exception:
            shown = total
        txt = "%d entidades, %d seleccionadas" % (total, sel)
        if shown != total:
            txt += ", %d mostradas" % shown
        self.status.setText(txt)

    def _on_name_changed(self, *_):
        self.manager.title_changed(self)

    def _on_layer_deleted(self, *_):
        # La capa se esta destruyendo: la vista se elimina YA, antes de que quede sin capa.
        self.manager.close(self.layer_id, layer_gone=True)

    # ---------------------------------------------------------- acciones
    def _toggle_edit(self, checked):
        if checked:
            if not self.in_active_map():
                self.refresh()
                return
            self.layer.startEditing()
        else:
            # Igual que al cambiar de mapa: guardar, descartar o cancelar.
            if not self.plugin._release_edits([self.layer]):
                self.refresh()
                return
        self.refresh()

    def _save_edits(self, *_):
        if not self.layer.isEditable():
            return
        if not self.layer.commitChanges(False):
            self.plugin._warn("No se pudieron guardar los cambios de «%s»: %s"
                              % (self.layer.name(), "; ".join(self.layer.commitErrors())[:200]))
        if not self.layer.isEditable():
            self.layer.startEditing()
        self.layer.triggerRepaint()
        self.refresh()

    def _delete_selected(self, *_):
        if self.layer.isEditable() and self.layer.selectedFeatureCount():
            self.layer.deleteSelectedFeatures()
            self.layer.triggerRepaint()
        self._update_status()

    def _activate_owner(self, *_):
        m = self.owner_map()
        if m is not None:
            self.plugin.activate(m["id"])
        self.manager.refresh_all()

    def _go_to_selection(self, zoom=True):
        if not self.layer.selectedFeatureCount():
            self.plugin._warn("No hay entidades seleccionadas en «%s»." % self.layer.name())
            return
        if not self.in_active_map():
            m = self.owner_map()
            if m is None or not self.plugin.activate(m["id"]):
                return
            self.manager.refresh_all()
        canvas = self.plugin.canvas
        if zoom:
            canvas.zoomToSelected(self.layer)
        else:
            canvas.panToSelected(self.layer)
        canvas.refresh()

    def _apply_filter_mode(self, *_):
        key = self.FILTERS[max(self.filter_combo.currentIndex(), 0)][0]
        try:
            self.dual.setFilterMode(_filter_mode(key))
        except Exception:
            pass
        self._update_status()

    def _apply_expression(self):
        text = self.search.text().strip()
        if not text:
            self._apply_filter_mode()
            return
        exp = QgsExpression(text)
        if exp.hasParserError():
            self.plugin._warn("Expresión no válida: %s" % exp.parserErrorString())
            return
        context = QgsExpressionContext()
        context.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(self.layer))
        try:
            self.dual.filterFeatures(exp, context)
        except Exception:
            ids = [f.id() for f in self.layer.getFeatures(QgsFeatureRequest(exp))]
            self.dual.setFilteredFeatures(ids)
        self._update_status()

    def _toggle_form(self, checked):
        self.dual.setView(_view_mode("AttributeEditor" if checked else "AttributeTable"))

    def _request_move(self, *_):
        self.moveRequested.emit(DOCK if self.mode == TAB else TAB)

    # ----------------------------------------------------------- cierre
    def shutdown(self):
        """Suelta la capa y destruye la vista de inmediato (no debe sobrevivir a la capa)."""
        if self._closed:
            return
        self._closed = True
        for sig, slot in self._layer_slots:
            try:
                sig.disconnect(slot)
            except Exception:
                pass
        self._layer_slots = []
        try:
            sip.delete(self.dual)
        except Exception:
            pass
        self.dual = None
        self.layer = None


class AttributeTablesDock(QDockWidget):
    """Panel inferior con una pestaña por tabla."""

    def __init__(self, manager, parent=None):
        super().__init__("Tablas de atributos", parent)
        self.manager = manager
        self.setObjectName("MultiMapAttributeTables")
        self.tabs = QTabWidget(self)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self._close_index)
        bar = self.tabs.tabBar()
        bar.setContextMenuPolicy(qenum(Qt, "ContextMenuPolicy", "CustomContextMenu"))
        bar.customContextMenuRequested.connect(self._context)
        self.setWidget(self.tabs)

    def _pane(self, idx):
        w = self.tabs.widget(idx)
        return w if isinstance(w, AttributeTablePane) else None

    def _close_index(self, idx):
        pane = self._pane(idx)
        if pane is not None:
            self.manager.close(pane.layer_id)

    def _context(self, pos):
        idx = self.tabs.tabBar().tabAt(pos)
        pane = self._pane(idx)
        if pane is None:
            return
        menu = QMenu(self)
        a_tab = menu.addAction(table_icon(), "Abrir como pestaña independiente")
        menu.addSeparator()
        a_close = menu.addAction("Cerrar tabla")
        a_all = menu.addAction("Cerrar todas las tablas de abajo")
        run = getattr(menu, "exec", None) or menu.exec_
        chosen = run(self.tabs.tabBar().mapToGlobal(pos))
        if chosen is a_tab:
            self.manager.set_mode(pane.layer_id, TAB)
        elif chosen is a_close:
            self.manager.close(pane.layer_id)
        elif chosen is a_all:
            for lid in [p.layer_id for p in self.panes()]:
                self.manager.close(lid)

    def panes(self):
        return [self._pane(i) for i in range(self.tabs.count()) if self._pane(i) is not None]

    def add(self, pane):
        i = self.tabs.addTab(pane, table_icon(), pane.title())
        self.tabs.setCurrentIndex(i)
        self.show()
        self.raise_()

    def take(self, pane):
        i = self.tabs.indexOf(pane)
        if i >= 0:
            self.tabs.removeTab(i)
        if self.tabs.count() == 0:
            self.hide()

    def retitle(self, pane):
        i = self.tabs.indexOf(pane)
        if i >= 0:
            self.tabs.setTabText(i, pane.title())


class _StripHolder(QWidget):
    """Hueco de la barra de pestañas: la barra que se pone aquí ocupa todo el ancho."""

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for child in self.children():
            if isinstance(child, QWidget):
                child.setGeometry(0, 0, self.width(), self.height())


class TablePage(QWidget):
    """Página de la vista central para una tabla en pestaña. Arriba deja el hueco de la barra
    de pestañas de Multimap (se mueve aquí mientras la tabla está a la vista)."""

    def __init__(self, pane, strip_height, parent=None):
        super().__init__(parent)
        self.pane = pane
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.header = _StripHolder(self)
        self.header.setFixedHeight(strip_height)
        lay.addWidget(self.header)
        lay.addWidget(pane, 1)
        pane.show()     # al salir del panel de abajo la tabla quedaba oculta

    def fit_strip(self):
        self.layout().activate()
        for child in self.header.children():
            if isinstance(child, QWidget):
                child.setGeometry(0, 0, self.header.width(), self.header.height())


class TableManager:
    """Abre, mueve y cierra las tablas. Una tabla por capa."""

    def __init__(self, plugin):
        self.plugin = plugin
        self.panes = {}     # id de capa -> AttributeTablePane
        self.pages = {}     # id de capa -> TablePage (solo en modo pestaña)
        self.dock = AttributeTablesDock(self, plugin.iface.mainWindow())
        plugin.iface.addDockWidget(qenum(Qt, "DockWidgetArea", "BottomDockWidgetArea"), self.dock)
        self.dock.hide()

    # ------------------------------------------------------- consultas
    def owner_map(self, lid):
        p = self.plugin
        if any(l.id() == lid for l in p._active_layers()):
            return p._get(p.active_id)
        for mid, items in p.stored.items():
            if lid in p._struct_layer_ids(items):
                return p._get(mid)
        return None

    def layer_in_active_map(self, lid):
        from qgis.core import QgsProject
        return QgsProject.instance().mapLayer(lid) is not None

    def tab_ids(self):
        return [lid for lid, pane in self.panes.items() if pane.mode == TAB]

    def state(self):
        return [{"id": lid, "mode": pane.mode} for lid, pane in self.panes.items()]

    # --------------------------------------------------------- acciones
    def open(self, layer, mode=DOCK, show=True):
        from qgis.core import QgsVectorLayer
        if not isinstance(layer, QgsVectorLayer):
            self.plugin._warn("Solo las capas vectoriales tienen tabla de atributos.")
            return None
        pane = self.panes.get(layer.id())
        if pane is None:
            pane = AttributeTablePane(self, layer)
            pane.moveRequested.connect(lambda m, lid=layer.id(): self.set_mode(lid, m))
            pane.closeRequested.connect(lambda lid=layer.id(): self.close(lid))
            self.panes[layer.id()] = pane
            pane.mode = None
        if pane.mode != mode:
            self.set_mode(layer.id(), mode, show=show)
        elif show:
            self.show(layer.id())
        return pane

    def show(self, lid):
        pane = self.panes.get(lid)
        if pane is None:
            return
        if pane.mode == TAB:
            self.plugin.show_table_tab(lid)
        else:
            self.dock.tabs.setCurrentWidget(pane)
            self.dock.show()
            self.dock.raise_()

    def set_mode(self, lid, mode, show=True):
        pane = self.panes.get(lid)
        if pane is None:
            return
        old = pane.mode
        if old == mode:
            if show:
                self.show(lid)
            return
        if old == TAB:
            self._remove_page(lid)
        elif old == DOCK:
            self.dock.take(pane)
        pane.set_mode(mode)
        if mode == TAB:
            page = TablePage(pane, self.plugin.strip_height())
            self.pages[lid] = page
            self.plugin.add_table_page(lid, page, show=show)
        else:
            self.dock.add(pane)
            pane.show()
            if old == TAB:
                self.plugin.table_tab_removed(lid)
        pane.refresh()

    def _remove_page(self, lid):
        page = self.pages.pop(lid, None)
        if page is None:
            return
        self.plugin.remove_table_page(lid, page)
        pane = self.panes.get(lid)
        if pane is not None and pane.parent() is page:
            pane.setParent(None)
        page.deleteLater()

    def close(self, lid, layer_gone=False):
        pane = self.panes.pop(lid, None)
        if pane is None:
            return
        was_tab = pane.mode == TAB
        if was_tab:
            self._remove_page(lid)
        else:
            self.dock.take(pane)
        pane.shutdown()
        pane.setParent(None)
        pane.deleteLater()
        if was_tab:
            self.plugin.table_tab_removed(lid)
        else:
            self.plugin._persist_soon()

    def close_layers(self, ids):
        for lid in list(ids):
            if lid in self.panes:
                self.close(lid)

    def close_all(self):
        for lid in list(self.panes):
            self.close(lid)

    def title_changed(self, pane):
        if pane.mode == TAB:
            self.plugin._sync_tab()
        else:
            self.dock.retitle(pane)

    def refresh_all(self):
        for pane in list(self.panes.values()):
            pane.refresh()

    def restore(self, entries):
        for e in entries or []:
            if not isinstance(e, dict):
                continue
            lyr = self.plugin._layer(e.get("id"))
            if lyr is not None:
                self.open(lyr, TAB if e.get("mode") == TAB else DOCK, show=False)

    def shutdown(self):
        self.close_all()
        try:
            self.plugin.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
        except RuntimeError:
            pass
        self.dock = None
