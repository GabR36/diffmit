#!/usr/bin/env python3
"""diffmit — visualizador desktop de histórico e diffs git (estilo Git Graph).

Uso:
    python3 diffmit.py [caminho/do/repositorio]

* Aba "Git Graph": grafo com a árvore inteira de commits (todas as branches,
  ou uma escolhida). Selecione um commit para ver os detalhes e os arquivos.
* Clique num arquivo: abre uma nova aba com o arquivo inteiro, antigo à
  esquerda e novo à direita, com as alterações destacadas.

Requer Python 3.8+, PyQt6 e git.
"""
import os
import shutil
import sys
import time

from PyQt6.QtCore import (QAbstractTableModel, QEvent, QModelIndex, QPointF, QRect, QRectF,
                          QRegularExpression, QSettings, QSize, Qt, QTimer, pyqtSignal)
from PyQt6.QtGui import (QAction, QBrush, QColor, QFont, QFontDatabase, QFontMetrics, QIcon, QKeySequence,
                         QPainter, QPainterPath, QPalette, QPen, QPixmap, QSyntaxHighlighter,
                         QTextCharFormat, QTextCursor)
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog,
                             QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMessageBox,
                             QPlainTextEdit, QScrollArea, QSizePolicy, QSplitter, QStyle, QStyledItemDelegate,
                             QStyleOptionViewItem, QTableView, QTabWidget, QTextBrowser, QTextEdit, QToolBar,
                             QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

__version__ = "1.0.0"

import highlight
from gitcore import IMAGE_EXT, MAX_FILE, WORKTREE, GitError, Repo

PAGE = 500
LW = 14            # largura de cada trilha do grafo
ROW_H = 26
LANE_COLORS = ["#4fc1ff", "#c586c0", "#f9a825", "#4ec9b0", "#f14c4c",
               "#b5cea8", "#ce9178", "#9cdcfe", "#d16969", "#dcdcaa"]

C_MUTED = QColor("#8b8b8b")
C_ADD_BG = QColor(35, 134, 54, 60)
C_DEL_BG = QColor(218, 54, 51, 60)
C_ADD_HL = QColor(46, 160, 67, 150)
C_DEL_HL = QColor(248, 81, 73, 150)
C_ADD_GUT = QColor(35, 134, 54, 110)
C_DEL_GUT = QColor(218, 54, 51, 110)
C_FILL = QColor(255, 255, 255, 22)
C_FIND = QColor(230, 190, 40, 110)      # ocorrências da busca
C_FIND_CUR = QColor("#f0a030")          # ocorrência atual
MAX_MATCHES = 20000
STATUS_COLOR = {"A": "#73c991", "M": "#e2c08d", "D": "#f14c4c", "R": "#c586c0",
                "C": "#c586c0", "T": "#4fc1ff", "?": "#9a9a9a"}
STATUS_NAME = {"A": "adicionado", "M": "modificado", "D": "removido", "R": "renomeado",
               "C": "copiado", "T": "tipo alterado", "?": "não rastreado"}
# caracteres que o editor trataria como quebra de linha: troca por símbolos visíveis
SANITIZE = str.maketrans({"\r": "␍", " ": "↵", " ": "¶", "\x0b": "␋", "\x0c": "␌", "\x85": "␤"})


def short(sha):
    return "working tree" if sha == WORKTREE else sha[:7]


def fmt_time(ts, full=False):
    if not ts:
        return ""
    return time.strftime("%d/%m/%Y %H:%M:%S" if full else "%d/%m/%Y %H:%M", time.localtime(ts))


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def mono_font():
    f = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    preferred = [n for n in ("Cascadia Mono", "Consolas", "JetBrains Mono", "DejaVu Sans Mono")
                 if n in QFontDatabase.families()]
    if preferred:
        f.setFamilies(preferred + [f.family()])
    f.setPointSizeF(max(f.pointSizeF(), 10))
    return f


# =========================================================================== grafo


class CommitModel(QAbstractTableModel):
    HEADERS = ["Grafo", "Descrição", "Data", "Autor", "Commit"]
    loaded = pyqtSignal()
    error = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.repo = None
        self.commits = []
        self.done = True
        self.skip = 0
        self.ref = "*"
        self.q = ""
        self.lanes = []
        self.max_lanes = 1
        self.remote_names = set()
        self.mono = mono_font()

    # ---- Qt
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.commits)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.HEADERS[section]
        return None

    def data(self, idx, role=Qt.ItemDataRole.DisplayRole):
        if not idx.isValid():
            return None
        c, col = self.commits[idx.row()], idx.column()
        if role == Qt.ItemDataRole.UserRole:
            return c
        wt = c.get("wt")
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 1:
                return c["subject"]
            if col == 2:
                return "" if wt else fmt_time(c["time"])
            if col == 3:
                return "*" if wt else c["author"]
            if col == 4:
                return "*" if wt else c["sha"][:8]
        elif role == Qt.ItemDataRole.ToolTipRole:
            if col == 1:
                return c["subject"]
            if col == 2 and not wt:
                return fmt_time(c["time"], True)
            if col == 3 and not wt:
                return f"{c['author']} <{c['email']}>"
            if col == 4 and not wt:
                return c["sha"]
        elif role == Qt.ItemDataRole.FontRole and col == 4:
            return self.mono
        elif role == Qt.ItemDataRole.ForegroundRole and col in (2, 3, 4):
            return C_MUTED
        return None

    def canFetchMore(self, parent=QModelIndex()):
        return not parent.isValid() and not self.done

    def fetchMore(self, parent=QModelIndex()):
        if parent.isValid() or self.done or self.repo is None:
            return
        try:
            res = self.repo.log(self.ref, self.skip, PAGE, self.q)
        except GitError as e:
            self.done = True
            self.error.emit(str(e))
            return
        self.skip += len(res)
        if len(res) < PAGE:
            self.done = True
        if res:
            for c in res:
                c["L"] = None if self.q else self.layout(c)
            n = len(self.commits)
            self.beginInsertRows(QModelIndex(), n, n + len(res) - 1)
            self.commits.extend(res)
            self.endInsertRows()
        self.loaded.emit()

    # ---- carregamento
    def reset(self, repo, ref, q, refs):
        self.beginResetModel()
        self.repo, self.ref, self.q = repo, ref, q
        self.commits, self.skip, self.done = [], 0, False
        self.lanes, self.max_lanes = [], 1
        self.remote_names = {r["name"] for r in refs["remotes"]}
        if refs["dirty"] and not q and ref in ("*", "HEAD", "refs/heads/" + refs["current"]):
            wt = {"sha": WORKTREE, "parents": [refs["head"]] if refs["head"] else [], "subject": "Alterações não commitadas",
                  "author": "", "email": "", "time": None, "refs": [], "wt": True}
            wt["L"] = self.layout(wt)
            self.commits.append(wt)
        self.endResetModel()
        self.fetchMore()

    def find(self, sha):
        for i, c in enumerate(self.commits):
            if c["sha"] == sha:
                return i
        return -1

    def layout(self, c):
        before = self.lanes
        after = before[:]
        col = before.index(c["sha"]) if c["sha"] in before else -1
        if col == -1:
            col = after.index(None) if None in after else len(after)
            if col == len(after):
                after.append(None)
        merging_in = [i for i, s in enumerate(before) if s == c["sha"] and i != col]
        for i in merging_in:
            after[i] = None
        after[col] = None
        fp_col, parent_cols = None, []
        if c["parents"]:
            p0 = c["parents"][0]
            if p0 in after:
                fp_col = after.index(p0)
            else:
                after[col] = p0
                fp_col = col
            for p in c["parents"][1:]:
                if p in after:
                    k = after.index(p)
                elif None in after:
                    k = after.index(None)
                    after[k] = p
                else:
                    k = len(after)
                    after.append(p)
                parent_cols.append(k)
        while after and after[-1] is None:
            after.pop()
        self.lanes = after
        w = max(len(before), len(after), col + 1)
        self.max_lanes = max(self.max_lanes, w)
        return {"col": col, "before": before, "merging_in": merging_in, "fp_col": fp_col, "parent_cols": parent_cols}


def _base_paint(delegate, painter, option, index):
    """Desenha fundo/seleção da célula sem o texto."""
    o = QStyleOptionViewItem(option)
    delegate.initStyleOption(o, index)
    o.text = ""
    w = option.widget
    (w.style() if w else QApplication.style()).drawControl(QStyle.ControlElement.CE_ItemViewItem, o, painter, w)


class GraphDelegate(QStyledItemDelegate):
    def paint(self, p, option, index):
        _base_paint(self, p, option, index)
        c = index.data(Qt.ItemDataRole.UserRole)
        L = c.get("L") if c else None
        if not L:
            return
        r = option.rect
        top, bot = float(r.top()), float(r.bottom() + 1)
        mid = (top + bot) / 2
        X = lambda i: r.left() + 10 + i * LW  # noqa: E731
        p.save()
        p.setClipRect(r)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        def stroke(path, lane):
            p.setPen(QPen(QColor(LANE_COLORS[lane % len(LANE_COLORS)]), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)

        def line(x1, y1, x2, y2, lane):
            path = QPainterPath(QPointF(x1, y1))
            if x1 == x2:
                path.lineTo(x2, y2)
            else:
                ym = (y1 + y2) / 2
                path.cubicTo(x1, ym, x2, ym, x2, y2)
            stroke(path, lane)

        col = L["col"]
        for i, s in enumerate(L["before"]):
            if s is not None and i != col and i not in L["merging_in"]:
                line(X(i), top, X(i), bot, i)
        if col < len(L["before"]) and L["before"][col] == c["sha"]:
            line(X(col), top, X(col), mid, col)
        for i in L["merging_in"]:
            line(X(i), top, X(col), mid, i)
        if L["fp_col"] is not None:
            line(X(col), mid, X(L["fp_col"]), bot, L["fp_col"])
        for j in L["parent_cols"]:
            line(X(col), mid, X(j), bot, j)

        color = QColor(LANE_COLORS[col % len(LANE_COLORS)])
        center = QPointF(X(col), mid)
        if c.get("wt"):
            pen = QPen(color, 1.5, Qt.PenStyle.DotLine)
            p.setPen(pen)
            p.setBrush(QColor("#1e1e1e"))
        elif len(c["parents"]) > 1:
            p.setPen(QPen(color, 2.5))
            p.setBrush(QColor("#1e1e1e"))
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
        p.drawEllipse(center, 4.5, 4.5)
        p.restore()


class DescDelegate(QStyledItemDelegate):
    """Descrição do commit com etiquetas de branch/tag."""

    def __init__(self, model, parent=None):
        super().__init__(parent)
        self.model = model

    def paint(self, p, option, index):
        _base_paint(self, p, option, index)
        c = index.data(Qt.ItemDataRole.UserRole)
        r = option.rect.adjusted(6, 0, -6, 0)
        p.save()
        p.setClipRect(option.rect)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        small = QFont(option.font)
        small.setPointSizeF(option.font.pointSizeF() * 0.88)
        fm_small = QFontMetrics(small)
        x = r.left()
        for ref in c["refs"]:
            name, fg, bg, border = ref, QColor("#75beff"), None, QColor("#3794ff")
            if ref.startswith("HEAD -> "):
                name, fg, bg, border = ref[8:], QColor("white"), QColor("#0e639c"), QColor("#1a85d0")
            elif ref == "HEAD":
                fg, bg, border = QColor("white"), QColor("#0e639c"), QColor("#1a85d0")
            elif ref.startswith("tag: "):
                name, fg, border = ref[5:], QColor("#d7ba7d"), QColor("#b89500")
            elif ref in self.model.remote_names:
                fg, border = QColor("#8fc27a"), QColor("#6a9955")
            w = fm_small.horizontalAdvance(name) + 10
            h = fm_small.height() + 2
            box = QRectF(x, r.center().y() - h / 2 + 0.5, w, h)
            p.setPen(QPen(border, 1))
            p.setBrush(bg if bg else Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(box, 3, 3)
            p.setPen(fg)
            p.setFont(small)
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, name)
            x += w + 5
            if x > r.right() - 40:
                break
        font = QFont(option.font)
        if c.get("wt"):
            font.setItalic(True)
        p.setFont(font)
        selected = option.state & QStyle.StateFlag.State_Selected
        color = option.palette.color(QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text)
        if c.get("wt") and not selected:
            color = QColor("#e2c08d")
        p.setPen(color)
        rest = QRect(int(x), r.top(), max(0, r.right() - int(x)), r.height())
        text = QFontMetrics(font).elidedText(c["subject"], Qt.TextElideMode.ElideRight, rest.width())
        p.drawText(rest, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        p.restore()


# =========================================================================== diff


class Gutter(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.gutter_width(), 0)

    def paintEvent(self, e):
        self.editor.paint_gutter(e)


class SyntaxHighlighter(QSyntaxHighlighter):
    """Aplica cores pré-calculadas (highlight.line_spans) a cada bloco do editor."""

    def __init__(self, document):
        super().__init__(document)
        self.spans = None        # por bloco: lista de (início, tamanho, cor, itálico) ou None
        self._formats = {}

    def _fmt(self, color, italic):
        key = (color, italic)
        f = self._formats.get(key)
        if f is None:
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            f.setFontItalic(italic)
            self._formats[key] = f
        return f

    def highlightBlock(self, text):
        if not self.spans:
            return
        n = self.currentBlock().blockNumber()
        if n < len(self.spans) and self.spans[n]:
            for start, length, color, italic in self.spans[n]:
                self.setFormat(start, length, self._fmt(color, italic))


class DiffEditor(QPlainTextEdit):
    """Um lado do diff: texto inteiro, números de linha e fundos por tipo de linha."""

    def __init__(self, side):
        super().__init__()
        self.side = side            # 'old' | 'new'
        self.nums, self.kinds, self.ranges = [], [], {}
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setFont(mono_font())
        self.setTabStopDistance(QFontMetrics(self.font()).horizontalAdvance(" ") * 4)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                     Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.setFrameShape(QPlainTextEdit.Shape.NoFrame)
        self.gutter = Gutter(self)
        self.updateRequest.connect(self._update_gutter)
        self.hatch = QBrush(C_FILL, Qt.BrushStyle.BDiagPattern)
        self.highlighter = SyntaxHighlighter(self.document())

    def set_content(self, lines, nums, kinds, ranges, spans=None):
        self.nums, self.kinds, self.ranges = nums, kinds, ranges
        self.highlighter.spans = spans
        self.setPlainText("\n".join(lines))
        self.setViewportMargins(self.gutter_width(), 0, 0, 0)

    def gutter_width(self):
        top = max([n for n in self.nums if n] or [1])
        return 18 + QFontMetrics(self.font()).horizontalAdvance("9") * max(3, len(str(top)))

    def _update_gutter(self, rect, dy):
        if dy:
            self.gutter.scroll(0, dy)
        else:
            self.gutter.update(0, rect.y(), self.gutter.width(), rect.height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        cr = self.contentsRect()
        self.gutter.setGeometry(QRect(cr.left(), cr.top(), self.gutter_width(), cr.height()))

    def visible_blocks(self):
        block = self.firstVisibleBlock()
        offset = self.contentOffset()
        height = self.viewport().height()
        while block.isValid():
            geo = self.blockBoundingGeometry(block).translated(offset)
            if geo.top() > height:
                break
            yield block, geo
            block = block.next()

    def paint_gutter(self, e):
        p = QPainter(self.gutter)
        p.fillRect(e.rect(), self.palette().color(QPalette.ColorRole.Base).darker(115))
        p.setFont(self.font())
        w = self.gutter.width()
        for block, geo in self.visible_blocks():
            n = block.blockNumber()
            if n >= len(self.kinds):
                break
            rect = QRectF(0, geo.top(), w, geo.height())
            k = self.kinds[n]
            if k == "d":
                p.fillRect(rect, C_DEL_GUT)
            elif k == "a":
                p.fillRect(rect, C_ADD_GUT)
            elif k == "f":
                p.fillRect(rect, self.hatch)
            if self.nums[n] is not None:
                p.setPen(QColor("#ffa198") if k == "d" else QColor("#7ee787") if k == "a" else QColor("#6e7681"))
                p.drawText(rect.adjusted(0, 0, -8, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                           str(self.nums[n]))
        p.end()

    def paintEvent(self, e):
        p = QPainter(self.viewport())
        w = self.viewport().width()
        hl = C_DEL_HL if self.side == "old" else C_ADD_HL
        for block, geo in self.visible_blocks():
            n = block.blockNumber()
            if n >= len(self.kinds):
                break
            k = self.kinds[n]
            rect = QRectF(0, geo.top(), w, geo.height())
            if k == "d":
                p.fillRect(rect, C_DEL_BG)
            elif k == "a":
                p.fillRect(rect, C_ADD_BG)
            elif k == "f":
                p.fillRect(rect, self.hatch)
            rs = self.ranges.get(n)
            if rs:
                layout = block.layout()
                line = layout.lineAt(0)
                if line.isValid():
                    x0 = geo.left() + layout.position().x()
                    for a, b in rs:
                        xa, xb = line.cursorToX(a), line.cursorToX(b)
                        xa = xa[0] if isinstance(xa, tuple) else xa
                        xb = xb[0] if isinstance(xb, tuple) else xb
                        p.fillRect(QRectF(x0 + xa, geo.top(), max(2.0, xb - xa), geo.height()), hl)
        p.end()
        super().paintEvent(e)


class Ruler(QWidget):
    """Barra lateral com a posição das alterações no arquivo."""

    def __init__(self, view):
        super().__init__()
        self.view = view
        self.setFixedWidth(14)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Mapa das alterações (clique para navegar)")

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#252526"))
        total = max(self.view.nrows, 1)
        h = self.height()
        for b in self.view.blocks:
            color = QColor("#d29922") if b["a"] and b["d"] else QColor("#2ea043") if b["a"] else QColor("#f85149")
            y = b["start"] / total * h
            hh = max(2.0, (b["end"] - b["start"] + 1) / total * h)
            p.fillRect(QRectF(2, y, self.width() - 4, hh), color)
        if self.view.matches:
            for row in {m[0] for m in self.view.matches}:
                p.fillRect(QRectF(0, row / total * h, self.width(), 2), C_FIND_CUR)
        sb = self.view.left.verticalScrollBar()
        vis = sb.pageStep()
        p.setPen(QColor(255, 255, 255, 60))
        p.setBrush(QColor(255, 255, 255, 25))
        p.drawRect(QRectF(0, sb.value() / total * h, self.width() - 1, max(4.0, vis / total * h)))
        p.end()

    def mousePressEvent(self, e):
        total = max(self.view.nrows, 1)
        row = e.position().y() / max(self.height(), 1) * total
        for i, b in enumerate(self.view.blocks):
            margin = total / max(self.height(), 1) * 3
            if b["start"] - margin <= row <= b["end"] + margin:
                return self.view.go_to_change(i)
        sb = self.view.left.verticalScrollBar()
        sb.setValue(int(row - sb.pageStep() / 2))


class DiffView(QWidget):
    """Aba com o arquivo inteiro lado a lado."""

    def __init__(self, repo, spec, ignore_ws, syntax=True):
        super().__init__()
        self.repo, self.spec, self.ignore_ws, self.syntax = repo, spec, ignore_ws, syntax
        self.blocks, self.nrows, self.change_idx = [], 0, -1
        self.matches, self.match_idx, self.mode = [], -1, None
        self._find_base = ([], [])
        self._syncing = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        bar = QWidget()
        bar.setObjectName("diffbar")
        hb = QHBoxLayout(bar)
        hb.setContentsMargins(10, 4, 6, 4)
        st = spec.get("status", "M")
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.RichText)
        ren = f" <span style='color:#8b8b8b'>← {esc(spec['old'])}</span>" if spec.get("old") else ""
        self.title.setText(f"<b style='color:{STATUS_COLOR.get(st, '#ccc')}'>{'U' if st == '?' else st}</b>&nbsp; "
                           f"<b>{esc(spec['path'])}</b>{ren}")
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.info = QLabel()
        self.info.setStyleSheet("color:#8b8b8b")
        self.pos = QLabel("0/0")
        self.pos.setStyleSheet("color:#8b8b8b")
        self.btn_prev = QToolButton(text="▲")
        self.btn_prev.setToolTip("Alteração anterior (Shift+F7)")
        self.btn_next = QToolButton(text="▼")
        self.btn_next.setToolTip("Próxima alteração (F7)")
        self.btn_prev.clicked.connect(lambda: self.go_to_change(self.change_idx - 1))
        self.btn_next.clicked.connect(lambda: self.go_to_change(self.change_idx + 1))
        hb.addWidget(self.title)
        hb.addStretch(1)
        hb.addWidget(self.info)
        hb.addSpacing(10)
        hb.addWidget(self.btn_prev)
        hb.addWidget(self.pos)
        hb.addWidget(self.btn_next)
        lay.addWidget(bar)
        lay.addWidget(self._build_find_bar())

        self.body = QWidget()
        bl = QHBoxLayout(self.body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.left, self.lbl_left = DiffEditor("old"), QLabel()
        self.right, self.lbl_right = DiffEditor("new"), QLabel()
        for ed, lbl in ((self.left, self.lbl_left), (self.right, self.lbl_right)):
            w = QWidget()
            v = QVBoxLayout(w)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(0)
            lbl.setObjectName("sidehdr")
            v.addWidget(lbl)
            v.addWidget(ed)
            self.splitter.addWidget(w)
        self.ruler = Ruler(self)
        bl.addWidget(self.splitter, 1)
        bl.addWidget(self.ruler)

        self.message = QLabel()
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setStyleSheet("color:#8b8b8b; padding:30px")
        self.message.setWordWrap(True)
        self.images = QScrollArea()
        self.images.setWidgetResizable(True)

        lay.addWidget(self.body, 1)
        lay.addWidget(self.message, 1)
        lay.addWidget(self.images, 1)

        for a, b in ((self.left, self.right), (self.right, self.left)):
            a.verticalScrollBar().valueChanged.connect(lambda v, b=b: self._sync(b.verticalScrollBar(), v))
            a.horizontalScrollBar().valueChanged.connect(lambda v, b=b: self._sync(b.horizontalScrollBar(), v))
        self.left.verticalScrollBar().valueChanged.connect(self.ruler.update)
        self.left.verticalScrollBar().rangeChanged.connect(lambda *_: self.ruler.update())
        self.reload()

    # ---------------- busca no arquivo
    def _build_find_bar(self):
        self.find_bar = w = QWidget()
        w.setObjectName("findbar")
        h = QHBoxLayout(w)
        h.setContentsMargins(10, 3, 6, 3)
        h.setSpacing(4)
        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText("Buscar no arquivo")
        self.find_edit.setClearButtonEnabled(True)
        self.find_edit.setFixedWidth(320)
        self.find_edit.installEventFilter(self)
        self._find_timer = QTimer(self, singleShot=True, interval=150)
        self._find_timer.timeout.connect(self._run_find)
        self.find_edit.textChanged.connect(lambda _: self._find_timer.start())

        def opt(text, tip):
            b = QToolButton(text=text)
            b.setCheckable(True)
            b.setToolTip(tip)
            b.toggled.connect(lambda _: self._run_find())
            h.addWidget(b)
            return b
        h.addWidget(self.find_edit)
        self.find_case = opt("Aa", "Diferenciar maiúsculas de minúsculas")
        self.find_word = opt("ab", "Somente palavras inteiras")
        self.find_regex = opt(".*", "Expressão regular")
        self.find_side = QComboBox()
        self.find_side.addItems(["Ambos os lados", "Só antigo", "Só novo"])
        self.find_side.currentIndexChanged.connect(lambda _: self._run_find())
        h.addWidget(self.find_side)
        self.find_count = QLabel()
        self.find_count.setMinimumWidth(110)
        self.find_count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h.addWidget(self.find_count)
        for text, tip, d in (("▲", "Ocorrência anterior (Shift+Enter / Shift+F3)", -1),
                             ("▼", "Próxima ocorrência (Enter / F3)", 1)):
            b = QToolButton(text=text)
            b.setToolTip(tip)
            b.clicked.connect(lambda _, d=d: self.find_step(d))
            h.addWidget(b)
        h.addStretch(1)
        close = QToolButton(text="✕")
        close.setToolTip("Fechar busca (Esc)")
        close.clicked.connect(self.close_find)
        h.addWidget(close)
        esc_act = QAction(self)
        esc_act.setShortcut(QKeySequence("Escape"))
        esc_act.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        esc_act.triggered.connect(self.close_find)
        self.addAction(esc_act)
        w.hide()
        return w

    def eventFilter(self, obj, ev):
        if obj is self.find_edit and ev.type() == QEvent.Type.KeyPress \
                and ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.find_step(-1 if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
            return True
        return super().eventFilter(obj, ev)

    def open_find(self):
        ed = self.right if self.right.hasFocus() else self.left
        sel = ed.textCursor().selectedText()
        if sel and "\u2029" not in sel:
            self.find_edit.blockSignals(True)
            self.find_edit.setText(sel)
            self.find_edit.blockSignals(False)
        self.find_bar.show()
        self.find_edit.setFocus()
        self.find_edit.selectAll()
        self._run_find()

    def close_find(self):
        if not self.find_bar.isVisible():
            return
        self.find_bar.hide()
        self._find_timer.stop()
        self.matches, self.match_idx, self._find_base = [], -1, ([], [])
        for ed in (self.left, self.right):
            ed.setExtraSelections([])
        self.ruler.update()
        (self.left if self.mode == "diff" else self).setFocus()

    def find_step(self, d):
        if not self.find_bar.isVisible():
            return self.open_find()
        if self._find_timer.isActive():
            return self._run_find()
        if self.matches:
            self._goto_match((self.match_idx + d) % len(self.matches))

    def _find_regex(self):
        text = self.find_edit.text()
        if not text:
            return None
        pat = text if self.find_regex.isChecked() else QRegularExpression.escape(text)
        if self.find_word.isChecked():
            pat = r"\b(?:" + pat + r")\b"
        opts = QRegularExpression.PatternOption.UseUnicodePropertiesOption
        if not self.find_case.isChecked():
            opts |= QRegularExpression.PatternOption.CaseInsensitiveOption
        return QRegularExpression(pat, opts)

    def _run_find(self, move=True):
        self._find_timer.stop()
        self.matches, self.match_idx = [], -1
        self.find_edit.setStyleSheet("")
        rx = self._find_regex() if self.find_bar.isVisible() else None
        if rx is not None and not rx.isValid():
            self.find_edit.setStyleSheet("border: 1px solid #f14c4c")
            rx = None
            self._invalid = True
        else:
            self._invalid = False
        truncated = False
        if rx is not None and self.mode == "diff":
            side = self.find_side.currentIndex()
            for si, ed in enumerate((self.left, self.right)):
                if side and side != si + 1:
                    continue
                block = ed.document().firstBlock()
                while block.isValid() and not truncated:
                    n = block.blockNumber()
                    if n < len(ed.nums) and ed.nums[n] is not None:
                        it = rx.globalMatch(block.text())
                        while it.hasNext():
                            m = it.next()
                            if m.capturedLength() > 0:
                                self.matches.append((n, si, m.capturedStart(), m.capturedLength()))
                        if len(self.matches) >= MAX_MATCHES:
                            truncated = True
                    block = block.next()
            self.matches.sort()
            del self.matches[MAX_MATCHES:]
        base = ([], [])
        fmt = QTextCharFormat()
        fmt.setBackground(C_FIND)
        for n, si, start, ln in self.matches:
            base[si].append(self._selection(si, n, start, ln, fmt))
        self._find_base = base
        for si, ed in enumerate((self.left, self.right)):
            ed.setExtraSelections(base[si])
        self._truncated = truncated
        if self.matches:
            top = self.left.verticalScrollBar().value()
            i = next((k for k, m in enumerate(self.matches) if m[0] >= top), 0)
            if move:
                self._goto_match(i)
            else:
                self.match_idx = i
        self._update_find_label()
        self.ruler.update()

    def _selection(self, si, n, start, ln, fmt):
        ed = (self.left, self.right)[si]
        pos = ed.document().findBlockByNumber(n).position() + start
        cur = QTextCursor(ed.document())
        cur.setPosition(pos)
        cur.setPosition(pos + ln, QTextCursor.MoveMode.KeepAnchor)
        sel = QTextEdit.ExtraSelection()
        sel.cursor = cur
        sel.format = fmt
        return sel

    def _goto_match(self, i):
        self.match_idx = i
        n, si, start, ln = self.matches[i]
        fmt = QTextCharFormat()
        fmt.setBackground(C_FIND_CUR)
        fmt.setForeground(QColor("#000000"))
        cur_sel = self._selection(si, n, start, ln, fmt)
        for k, ed in enumerate((self.left, self.right)):
            ed.setExtraSelections(self._find_base[k] + ([cur_sel] if k == si else []))
        sb = self.left.verticalScrollBar()
        if not sb.value() <= n < sb.value() + sb.pageStep() - 1:
            sb.setValue(max(0, n - sb.pageStep() // 3))
        ed = (self.left, self.right)[si]
        c = QTextCursor(cur_sel.cursor)
        c.clearSelection()                       # cursor no fim da ocorrência
        ed.setTextCursor(c)
        c.setPosition(cur_sel.cursor.selectionStart())
        ed.setTextCursor(c)                      # e no início: os dois ficam visíveis
        self._update_find_label()

    def _update_find_label(self):
        n = len(self.matches)
        if not self.find_edit.text():
            self.find_count.setText("")
        elif getattr(self, "_invalid", False):
            self.find_count.setStyleSheet("color:#f14c4c")
            self.find_count.setText("regex inválida")
        elif n:
            self.find_count.setStyleSheet("color:#8b8b8b")
            plus = "+" if getattr(self, "_truncated", False) else ""
            self.find_count.setText(f"{self.match_idx + 1 if self.match_idx >= 0 else '?'}/{n}{plus}")
        else:
            self.find_count.setStyleSheet("color:#f14c4c")
            self.find_count.setText("sem resultados")

    def _sync(self, sb, value):
        if self._syncing:
            return
        self._syncing = True
        sb.setValue(value)
        self._syncing = False

    def _show(self, which):
        self.mode = which
        self.body.setVisible(which == "diff")
        self.message.setVisible(which == "msg")
        self.images.setVisible(which == "img")

    def reload(self):
        s = self.spec
        try:
            res = self.repo.file_diff(s["sha"], s["parent"], s["path"], s.get("old") or None, self.ignore_ws)
        except GitError as e:
            self.message.setText(f"Erro: {e}")
            return self._show("msg")
        self.base = res["base"]
        self.info.setText(f"{short(res['base'])} → {short(s['sha'])}" + (f"  ·  {s['subject']}" if s.get("subject") else ""))
        old_lbl = f"Antigo · {short(res['base'])}" if res["old_exists"] else "Antigo · (não existe)"
        new_lbl = f"Novo · {short(s['sha'])}" if res["new_exists"] else "Novo · (removido)"
        self.lbl_left.setText(old_lbl)
        self.lbl_right.setText(new_lbl)
        self.blocks, self.nrows, self.change_idx = [], 0, -1

        if res.get("too_large"):
            self.message.setText("Arquivo grande demais para exibir (> %d MB)." % (MAX_FILE // 2**20))
            self._update_nav()
            return self._show("msg")
        if res.get("binary"):
            self._update_nav()
            if res.get("image"):
                return self._show_images(old_lbl, new_lbl)
            self.message.setText(f"Arquivo binário\n\nantigo: {res['old_size'] if res['old_size'] is not None else '—'} bytes"
                                 f"    ·    novo: {res['new_size'] if res['new_size'] is not None else '—'} bytes")
            return self._show("msg")

        O, N, R = res["old"], res["new"], res["rows"]
        os_ = ns_ = None
        if self.syntax:
            os_ = highlight.line_spans(s.get("old") or s["path"], O)
            ns_ = highlight.line_spans(s["path"], N)
        ls, rs = ([] if os_ else None), ([] if ns_ else None)
        lt, ln, lk, lr = [], [], [], {}
        rt, rn, rk, rr = [], [], [], {}
        for k, row in enumerate(R):
            t, a, b = row[0], row[1], row[2]
            if a is None:
                lt.append(""); ln.append(None); lk.append("f")
            else:
                lt.append(O[a].translate(SANITIZE)); ln.append(a + 1); lk.append("e" if t == "e" else "d")
            if b is None:
                rt.append(""); rn.append(None); rk.append("f")
            else:
                rt.append(N[b].translate(SANITIZE)); rn.append(b + 1); rk.append("e" if t == "e" else "a")
            if ls is not None:
                ls.append(os_[a] if a is not None else None)
            if rs is not None:
                rs.append(ns_[b] if b is not None else None)
            if t == "m":
                if row[3]:
                    lr[k] = row[3]
                if row[4]:
                    rr[k] = row[4]
        k = 0
        while k < len(R):
            if R[k][0] == "e":
                k += 1
                continue
            b = {"start": k, "end": k, "a": False, "d": False}
            while k < len(R) and R[k][0] != "e":
                if R[k][0] != "a":
                    b["d"] = True
                if R[k][0] != "d":
                    b["a"] = True
                b["end"] = k
                k += 1
            self.blocks.append(b)
        self.nrows = len(R)

        hv = (self.left.verticalScrollBar().value(), self.left.horizontalScrollBar().value())
        self.left.set_content(lt, ln, lk, lr, ls)
        self.right.set_content(rt, rn, rk, rr, rs)
        if not R:
            self.message.setText("Arquivo vazio.")
            self._update_nav()
            return self._show("msg")
        self._show("diff")
        if not self.blocks:
            extra = " (ignorando espaços)" if self.ignore_ws else ""
            self.info.setText(self.info.text() + f"   —   sem diferenças de conteúdo{extra}")
        if getattr(self, "_loaded", False):
            self.left.verticalScrollBar().setValue(hv[0])
            self.left.horizontalScrollBar().setValue(hv[1])
            self._update_nav()
            if self.find_bar.isVisible():
                self._run_find(move=False)
        else:
            self._loaded = True
            QTimer.singleShot(0, lambda: self.go_to_change(0) if self.blocks else self._update_nav())

    def _show_images(self, old_lbl, new_lbl):
        s = self.spec
        _, old, new = self.repo.sides(s["sha"], s["parent"], s["path"], s.get("old") or None)
        w = QWidget()
        h = QHBoxLayout(w)
        for data, lbl in ((old, old_lbl), (new, new_lbl)):
            col = QVBoxLayout()
            cap = QLabel(lbl)
            cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cap.setStyleSheet("color:#8b8b8b")
            img = QLabel()
            img.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pm = QPixmap()
            if data is not None and pm.loadFromData(data):
                img.setPixmap(pm)
            else:
                img.setText("—" if data is None else "(não foi possível exibir a imagem)")
            col.addWidget(cap)
            col.addWidget(img, 1)
            h.addLayout(col)
        self.images.setWidget(w)
        self._show("img")

    def go_to_change(self, i):
        if not self.blocks:
            return self._update_nav()
        i = max(0, min(len(self.blocks) - 1, i))
        self.change_idx = i
        sb = self.left.verticalScrollBar()
        sb.setValue(max(0, self.blocks[i]["start"] - sb.pageStep() // 3))
        self._update_nav()

    def _update_nav(self):
        n = len(self.blocks)
        self.pos.setText(f"{self.change_idx + 1}/{n}" if n else "0/0")
        self.btn_prev.setEnabled(self.change_idx > 0)
        self.btn_next.setEnabled(self.change_idx < n - 1)
        self.ruler.update()


# =========================================================================== janela


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.repo = None
        self.refs = None
        self.detail = None
        self.diff_tabs = {}
        self.settings = QSettings("diffmit", "diffmit")
        self.resize(1400, 860)
        self._build_ui()
        self._build_actions()

    # ---------------- construção
    def _build_ui(self):
        tb = QToolBar("Principal")
        tb.setMovable(False)
        self.addToolBar(tb)
        act_open = QAction("Abrir repositório…", self)
        act_open.triggered.connect(self.choose_repo)
        tb.addAction(act_open)
        self.repo_label = QLabel()
        self.repo_label.setStyleSheet("font-weight:bold; padding:0 12px")
        tb.addWidget(self.repo_label)
        tb.addWidget(QLabel("Branches: "))
        self.ref_combo = QComboBox()
        self.ref_combo.setMinimumWidth(220)
        self.ref_combo.setMaxVisibleItems(30)
        self.ref_combo.activated.connect(lambda _: self.reload_log())
        tb.addWidget(self.ref_combo)
        tb.addSeparator()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar commits (mensagem ou autor)")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(300)
        self._search_timer = QTimer(self, singleShot=True, interval=400)
        self._search_timer.timeout.connect(self.reload_log)
        self.search.textChanged.connect(lambda _: self._search_timer.start())
        self.search.returnPressed.connect(self.reload_log)
        tb.addWidget(self.search)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)
        self.ws_check = QCheckBox("Ignorar espaços")
        self.ws_check.setChecked(self.settings.value("ignoreWs", False, type=bool))
        self.ws_check.toggled.connect(self.on_ws_toggled)
        tb.addWidget(self.ws_check)
        self.syntax_check = QCheckBox("Realce de sintaxe")
        if highlight.AVAILABLE:
            self.syntax_check.setChecked(self.settings.value("syntax", True, type=bool))
        else:
            self.syntax_check.setEnabled(False)
            self.syntax_check.setToolTip("Instale o Pygments para ativar (python3-pygments)")
        self.syntax_check.toggled.connect(self.on_syntax_toggled)
        tb.addWidget(self.syntax_check)
        act_reload = QAction("⟳ Recarregar", self)
        act_reload.setShortcut(QKeySequence("F5"))
        act_reload.setToolTip("Recarregar (F5)")
        act_reload.triggered.connect(self.reload_all)
        tb.addAction(act_reload)
        self.addAction(act_reload)

        # abas
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.tabBar().installEventFilter(self)
        self.setCentralWidget(self.tabs)

        # aba do grafo
        self.model = CommitModel()
        self.model.loaded.connect(self.on_log_loaded)
        self.model.error.connect(lambda m: self.statusBar().showMessage("Erro: " + m, 8000))
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setAlternatingRowColors(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(ROW_H)
        self.table.setItemDelegateForColumn(0, GraphDelegate(self.table))
        self.table.setItemDelegateForColumn(1, DescDelegate(self.model, self.table))
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col, w in ((2, 140), (3, 170), (4, 90)):
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self.table.setColumnWidth(col, w)
        self.table.selectionModel().currentRowChanged.connect(lambda cur, _: self.show_commit(cur.row()))

        self.info = QTextBrowser()
        self.info.setOpenLinks(False)
        self.info.anchorClicked.connect(self.on_info_link)

        files_box = QWidget()
        fv = QVBoxLayout(files_box)
        fv.setContentsMargins(0, 0, 0, 0)
        fv.setSpacing(0)
        fhead = QWidget()
        fhead.setObjectName("filehdr")
        fh = QHBoxLayout(fhead)
        fh.setContentsMargins(8, 4, 8, 4)
        self.files_label = QLabel("Arquivos")
        self.file_filter = QLineEdit()
        self.file_filter.setPlaceholderText("filtrar arquivos")
        self.file_filter.setClearButtonEnabled(True)
        self.file_filter.setFixedWidth(200)
        self.file_filter.textChanged.connect(lambda _: self.fill_files())
        self.tree_check = QCheckBox("Árvore")
        self.tree_check.setChecked(self.settings.value("fileTree", True, type=bool))
        self.tree_check.toggled.connect(self.on_tree_toggled)
        fh.addWidget(self.files_label)
        fh.addStretch(1)
        fh.addWidget(self.file_filter)
        fh.addWidget(self.tree_check)
        self.files = QTreeWidget()
        self.files.setHeaderLabels(["Arquivo", "Status", "Alterações"])
        self.files.setRootIsDecorated(True)
        self.files.setUniformRowHeights(True)
        self.files.header().setStretchLastSection(False)
        self.files.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.files.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.files.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.files.itemClicked.connect(self.on_file_clicked)
        self.files.itemActivated.connect(self.on_file_clicked)
        fv.addWidget(fhead)
        fv.addWidget(self.files, 1)

        self.detail_split = QSplitter(Qt.Orientation.Horizontal)
        self.detail_split.addWidget(self.info)
        self.detail_split.addWidget(files_box)
        self.detail_split.setSizes([500, 700])

        self.graph_split = QSplitter(Qt.Orientation.Vertical)
        self.graph_split.addWidget(self.table)
        self.graph_split.addWidget(self.detail_split)
        self.graph_split.setStretchFactor(0, 3)
        self.graph_split.setStretchFactor(1, 2)
        self.graph_split.setSizes([480, 320])

        self.tabs.addTab(self.graph_split, "⎇  Git Graph")
        self.tabs.tabBar().setTabButton(0, self.tabs.tabBar().ButtonPosition.RightSide, None)
        self.tabs.tabBar().setTabButton(0, self.tabs.tabBar().ButtonPosition.LeftSide, None)
        self.statusBar()

    def _build_actions(self):
        def act(keys, fn):
            a = QAction(self)
            a.setShortcuts([QKeySequence(k) for k in keys])
            a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            a.triggered.connect(fn)
            self.addAction(a)
        act(["Ctrl+O"], self.choose_repo)
        act(["Ctrl+W"], lambda: self.close_tab(self.tabs.currentIndex()))
        act(["Ctrl+PgDown", "Ctrl+Tab"], lambda: self.tabs.setCurrentIndex((self.tabs.currentIndex() + 1) % self.tabs.count()))
        act(["Ctrl+PgUp", "Ctrl+Shift+Tab"], lambda: self.tabs.setCurrentIndex((self.tabs.currentIndex() - 1) % self.tabs.count()))
        act(["Ctrl+G"], lambda: self.tabs.setCurrentIndex(0))
        act(["Ctrl+F"], self._find)
        act(["Ctrl+Shift+F"], self._find_commits)
        act(["F3"], lambda: self._diff_find(1))
        act(["Shift+F3"], lambda: self._diff_find(-1))
        act(["F7", "Alt+Down"], lambda: self._diff_nav(1))
        act(["Shift+F7", "Alt+Up"], lambda: self._diff_nav(-1))

    def _find_commits(self):
        self.tabs.setCurrentIndex(0)
        self.search.setFocus()
        self.search.selectAll()

    def _find(self):
        w = self.tabs.currentWidget()
        if isinstance(w, DiffView):
            w.open_find()
        else:
            self._find_commits()

    def _diff_find(self, d):
        w = self.tabs.currentWidget()
        if isinstance(w, DiffView):
            w.find_step(d)

    def _diff_nav(self, d):
        w = self.tabs.currentWidget()
        if isinstance(w, DiffView):
            w.go_to_change(w.change_idx + d)

    def eventFilter(self, obj, ev):
        if obj is self.tabs.tabBar() and ev.type() == QEvent.Type.MouseButtonRelease \
                and ev.button() == Qt.MouseButton.MiddleButton:
            i = obj.tabAt(ev.position().toPoint())
            if i > 0:
                self.close_tab(i)
                return True
        return super().eventFilter(obj, ev)

    # ---------------- repositório
    def choose_repo(self):
        start = self.repo.root if self.repo else self.settings.value("lastRepo", os.path.expanduser("~"))
        path = QFileDialog.getExistingDirectory(self, "Abrir repositório git", start)
        if path:
            self.open_repo(path)

    def open_repo(self, path):
        try:
            repo = Repo(path)
        except (GitError, FileNotFoundError, NotADirectoryError) as e:
            QMessageBox.warning(self, "diffmit", str(e))
            return False
        self.repo = repo
        self.settings.setValue("lastRepo", repo.root)
        for i in range(self.tabs.count() - 1, 0, -1):
            self.close_tab(i)
        name = os.path.basename(repo.root)
        self.repo_label.setText(name)
        self.repo_label.setToolTip(repo.root)
        self.setWindowTitle(f"{name} — diffmit")
        self.load_refs(keep=False)
        self.reload_log()
        return True

    def load_refs(self, keep):
        prev = self.ref_combo.currentData() if keep else None
        try:
            self.refs = r = self.repo.refs()
        except GitError as e:
            QMessageBox.warning(self, "diffmit", str(e))
            return
        cb = self.ref_combo
        cb.blockSignals(True)
        cb.clear()
        cb.addItem("Mostrar todas as branches", "*")
        cb.addItem(f"HEAD ({r['current']})" if r["current"] else "HEAD (destacado)", "HEAD")
        for title, items, prefix in (("Branches locais", r["heads"], ""), ("Remotas", r["remotes"], ""),
                                     ("Tags", r["tags"], "tag: ")):
            if not items:
                continue
            cb.insertSeparator(cb.count())
            cb.addItem(f"— {title} —", None)
            cb.model().item(cb.count() - 1).setEnabled(False)
            for it in items:
                cb.addItem(prefix + it["name"], it["ref"])
        i = cb.findData(prev) if prev else -1
        cb.setCurrentIndex(i if i >= 0 else 0)
        cb.blockSignals(False)

    # ---------------- histórico
    def reload_log(self, keep_sha=None):
        if not self.repo or not self.refs:
            return
        self._keep_sha = keep_sha
        ref = self.ref_combo.currentData() or "*"
        q = self.search.text().strip()
        self.clear_details()
        self.model.reset(self.repo, ref, q, self.refs)
        self.table.setColumnHidden(0, bool(q))

    def on_log_loaded(self):
        if not self.model.q:
            self.table.setColumnWidth(0, min(self.model.max_lanes, 20) * LW + 14)
        n = sum(1 for c in self.model.commits if not c.get("wt"))
        self.statusBar().showMessage(f"{self.repo.root}   ·   {n}{'' if self.model.done else '+'} commits carregados")
        if getattr(self, "_keep_sha", None):
            i = self.model.find(self._keep_sha)
            if i >= 0:
                self._keep_sha = None
                self.select_row(i)
        if not self.model.commits:
            self.info.setHtml(f"<p style='color:#8b8b8b'>{'Nenhum commit encontrado.' if self.model.q else 'Sem commits.'}</p>")

    def select_row(self, i):
        idx = self.model.index(i, 1)
        self.table.setCurrentIndex(idx)
        self.table.scrollTo(idx, QAbstractItemView.ScrollHint.EnsureVisible)

    def reload_all(self):
        if not self.repo:
            return
        cur = self.table.currentIndex()
        keep = self.model.commits[cur.row()]["sha"] if cur.isValid() else None
        self.load_refs(keep=True)
        self.reload_log(keep)
        for v in list(self.diff_tabs.values()):
            v.reload()

    # ---------------- detalhes do commit
    def clear_details(self):
        self.detail = None
        self.info.clear()
        self.files.clear()
        self.files_label.setText("Arquivos")

    def show_commit(self, row, parent=0):
        if row < 0 or row >= len(self.model.commits):
            return self.clear_details()
        c = self.model.commits[row]
        try:
            info = self.repo.commit_info(c["sha"])
            base, files = self.repo.files(c["sha"], parent)
        except GitError as e:
            self.clear_details()
            self.info.setHtml(f"<p style='color:#f14c4c'>{esc(e)}</p>")
            return
        self.detail = {"info": info, "base": base, "files": files, "parent": parent, "row": row}
        self.render_info()
        self.fill_files()

    def render_info(self):
        d = self.detail
        c, wt = d["info"], d["info"]["sha"] == WORKTREE
        refs = "".join(f"<span style='color:#75beff'>[{esc(r.replace('HEAD -> ', 'HEAD → '))}]</span> "
                       for r in c["refs"])
        h = [f"<div style='font-size:14pt; font-weight:bold; margin-bottom:8px'>{refs}{esc(c['subject'])}</div>",
             "<table cellspacing='0' cellpadding='2'>"]
        row = lambda k, v: h.append(f"<tr><td style='color:#8b8b8b; padding-right:12px'>{k}</td><td>{v}</td></tr>")  # noqa: E731
        if not wt:
            row("Commit", f"<code>{c['sha']}</code>")
        if c["parents"]:
            row("Base" if wt else ("Pais" if len(c["parents"]) > 1 else "Pai"),
                ", ".join(f"<a href='sha:{p}' style='color:#4fc1ff'><code>{p[:10]}</code></a>" for p in c["parents"]))
        else:
            row("Pai", "— (commit inicial)")
        if not wt:
            row("Autor", f"{esc(c['author'])} &lt;{esc(c['email'])}&gt;")
            row("Data", fmt_time(c["time"], True))
            if c["committer"] and c["committer"] != c["author"]:
                row("Committer", f"{esc(c['committer'])} · {fmt_time(c['ctime'], True)}")
        if len(c["parents"]) > 1:
            links = " &nbsp; ".join(
                (f"<b>pai {i + 1} ({p[:7]})</b>" if i == d["parent"] else
                 f"<a href='cmp:{i}' style='color:#4fc1ff'>pai {i + 1} ({p[:7]})</a>")
                for i, p in enumerate(c["parents"]))
            row("Comparar com", links)
        h.append("</table>")
        if c["body"]:
            h.append(f"<hr><pre style='white-space:pre-wrap'>{esc(c['body'])}</pre>")
        self.info.setHtml("".join(h))

    def on_info_link(self, url):
        s = url.toString()
        if s.startswith("cmp:") and self.detail:
            self.show_commit(self.detail["row"], int(s[4:]))
        elif s.startswith("sha:"):
            sha = s[4:]
            i = self.model.find(sha)
            for _ in range(20):
                if i >= 0 or not self.model.canFetchMore():
                    break
                self.model.fetchMore()
                i = self.model.find(sha)
            if i >= 0:
                self.select_row(i)
            else:
                self.statusBar().showMessage("Commit não está na lista atual (talvez em outra branch ou filtro).", 6000)

    def on_tree_toggled(self, v):
        self.settings.setValue("fileTree", v)
        self.fill_files()

    def fill_files(self):
        self.files.clear()
        d = self.detail
        if not d:
            return
        files = d["files"]
        adds = sum(f.get("add") or 0 for f in files)
        dels = sum(f.get("del") or 0 for f in files)
        self.files_label.setText(f"{len(files)} arquivo{'s' if len(files) != 1 else ''}   "
                                 f"<span style='color:#73c991'>+{adds}</span> <span style='color:#f14c4c'>−{dels}</span>")
        q = self.file_filter.text().strip().lower()
        if q:
            files = [f for f in files if q in f["path"].lower()]
        style = self.style()
        dir_icon = style.standardIcon(QStyle.StandardPixmap.SP_DirIcon)

        def file_item(parent, f, label):
            st = f["status"]
            it = QTreeWidgetItem(parent)
            it.setText(0, label + (f"   ← {f['old']}" if f.get("old") else ""))
            it.setText(1, STATUS_NAME.get(st, st))
            if f.get("add") is None and f.get("del") is None and st != "?":
                it.setText(2, "binário")
            else:
                it.setText(2, f"+{f.get('add') or 0}  −{f.get('del') or 0}")
            color = QColor(STATUS_COLOR.get(st, "#cccccc"))
            it.setForeground(0, color)
            it.setForeground(1, color)
            it.setForeground(2, C_MUTED)
            if st == "D":
                fnt = it.font(0)
                fnt.setStrikeOut(True)
                it.setFont(0, fnt)
            it.setToolTip(0, (f["old"] + " → " if f.get("old") else "") + f["path"])
            it.setData(0, Qt.ItemDataRole.UserRole, f)
            return it

        if not self.tree_check.isChecked():
            for f in files:
                file_item(self.files, f, f["path"])
            return

        root = {"dirs": {}, "files": []}
        for f in files:
            node = root
            for part in f["path"].split("/")[:-1]:
                node = node["dirs"].setdefault(part, {"dirs": {}, "files": []})
            node["files"].append(f)

        def walk(node, parent):
            for name in sorted(node["dirs"], key=str.lower):
                cur, label = node["dirs"][name], name
                while not cur["files"] and len(cur["dirs"]) == 1:
                    (n2, d2), = cur["dirs"].items()
                    label += "/" + n2
                    cur = d2
                it = QTreeWidgetItem(parent)
                it.setText(0, label)
                it.setIcon(0, dir_icon)
                walk(cur, it)
            for f in node["files"]:
                file_item(parent, f, f["path"].rsplit("/", 1)[-1])

        walk(root, self.files)
        self.files.expandAll()

    def on_file_clicked(self, item, _col=0):
        f = item.data(0, Qt.ItemDataRole.UserRole)
        if not f or not self.detail:
            return
        info = self.detail["info"]
        self.open_diff({"sha": info["sha"], "parent": self.detail["parent"], "path": f["path"],
                        "old": f.get("old") or "", "status": f["status"], "subject": info["subject"]})

    # ---------------- abas de diff
    def open_diff(self, spec):
        key = (spec["sha"], spec["parent"], spec["path"], spec["old"])
        view = self.diff_tabs.get(key)
        if view is None:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                view = DiffView(self.repo, spec, self.ws_check.isChecked(), self.syntax_check.isChecked())
            finally:
                QApplication.restoreOverrideCursor()
            view.key = key
            self.diff_tabs[key] = view
            name = spec["path"].rsplit("/", 1)[-1]
            i = self.tabs.addTab(view, f"{name}  ({short(spec['sha'])})")
            self.tabs.setTabToolTip(i, f"{spec['path']}\n{short(spec['sha'])} — {spec.get('subject', '')}")
            st = spec.get("status", "M")
            self.tabs.tabBar().setTabTextColor(i, QColor(STATUS_COLOR.get(st, "#cccccc")))
        self.tabs.setCurrentWidget(view)

    def close_tab(self, i):
        if i <= 0:
            return
        w = self.tabs.widget(i)
        self.tabs.removeTab(i)
        if isinstance(w, DiffView):
            self.diff_tabs.pop(w.key, None)
            w.deleteLater()

    def on_syntax_toggled(self, v):
        self.settings.setValue("syntax", v)
        for view in self.diff_tabs.values():
            view.syntax = v
            view.reload()

    def on_ws_toggled(self, v):
        self.settings.setValue("ignoreWs", v)
        for view in self.diff_tabs.values():
            view.ignore_ws = v
            view.reload()


# =========================================================================== main


def dark_palette(app):
    app.setStyle("Fusion")
    p = QPalette()
    roles = {
        QPalette.ColorRole.Window: "#252526", QPalette.ColorRole.WindowText: "#d4d4d4",
        QPalette.ColorRole.Base: "#1e1e1e", QPalette.ColorRole.AlternateBase: "#232323",
        QPalette.ColorRole.ToolTipBase: "#2d2d30", QPalette.ColorRole.ToolTipText: "#d4d4d4",
        QPalette.ColorRole.Text: "#d4d4d4", QPalette.ColorRole.Button: "#2d2d30",
        QPalette.ColorRole.ButtonText: "#d4d4d4", QPalette.ColorRole.BrightText: "#ffffff",
        QPalette.ColorRole.Highlight: "#094771", QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.Link: "#4fc1ff", QPalette.ColorRole.PlaceholderText: "#7a7a7a",
        QPalette.ColorRole.Mid: "#3c3c3c", QPalette.ColorRole.Dark: "#1a1a1a",
    }
    for role, color in roles.items():
        p.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor("#6a6a6a"))
    app.setPalette(p)
    app.setStyleSheet("""
        QTabBar::tab { padding: 6px 12px; }
        QTabBar::tab:selected { border-top: 2px solid #0e639c; background: #1e1e1e; }
        #diffbar, #filehdr, #findbar { background: #2d2d30; border-bottom: 1px solid #3c3c3c; }
        #sidehdr { background: #2d2d30; color: #9a9a9a; padding: 4px 10px; font-weight: bold;
                   border-bottom: 1px solid #3c3c3c; border-right: 1px solid #3c3c3c; }
        QTableView { border: none; }
        QHeaderView::section { background: #252526; color: #9a9a9a; border: none;
                               border-right: 1px solid #3c3c3c; border-bottom: 1px solid #3c3c3c; padding: 4px 6px; }
        QTextBrowser, QTreeWidget { border: none; }
        QSplitter::handle { background: #3c3c3c; }
        QSplitter::handle:horizontal { width: 3px; }
        QSplitter::handle:vertical { height: 3px; }
        QToolBar { spacing: 6px; padding: 3px; border-bottom: 1px solid #3c3c3c; }
    """)


def resource(name):
    """Procura um arquivo de recurso (ícone) no código-fonte, na instalação ou no executável."""
    here = os.path.dirname(os.path.abspath(__file__))
    for base in (getattr(sys, "_MEIPASS", None), here):
        if not base:
            continue
        for cand in (os.path.join(base, "assets", name), os.path.join(base, name)):
            if os.path.isfile(cand):
                return cand
    return None


def main():
    if "--version" in sys.argv:
        print("diffmit", __version__)
        return
    if os.name == "nt":
        try:  # ícone próprio na barra de tarefas do Windows
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("diffmit.diffmit")
        except Exception:  # noqa: BLE001
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("diffmit")
    app.setApplicationVersion(__version__)
    app.setDesktopFileName("diffmit")
    icon = resource("diffmit.png")
    if icon:
        app.setWindowIcon(QIcon(icon))
    dark_palette(app)
    if not shutil.which("git"):
        QMessageBox.critical(None, "diffmit", "O git não foi encontrado.\n\nInstale o git (no Windows: "
                             "https://git-scm.com/download/win) e verifique se ele está no PATH.")
        sys.exit(1)
    win = MainWindow()
    win.show()

    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    candidates = [args[0]] if args else [os.getcwd(), win.settings.value("lastRepo", "")]
    opened = False
    for path in candidates:
        if path and os.path.isdir(path):
            try:
                Repo(path)
            except GitError:
                if args:
                    QMessageBox.warning(win, "diffmit", f"'{path}' não é um repositório git")
                continue
            opened = win.open_repo(path)
            if opened:
                break
    if not opened:
        QTimer.singleShot(0, win.choose_repo)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
