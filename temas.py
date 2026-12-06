#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Temas do lily.vinyl: claro e escuro, em tons quentes de loja de discos. Por padrão segue o sistema.
Uma única folha de estilo (MODELO_QSS) recebe as cores de cada paleta.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from string import Template

PALETAS = {
    "claro": {
        "fundo": "#f7f2ec",
        "superficie": "#fffdfa",
        "superficie2": "#f2ebe3",
        "borda": "#e3d8cc",
        "texto": "#2a211b",
        "suave": "#7b6b5e",
        "destaque": "#c0622b",
        "destaque_hover": "#a95323",
        "destaque_texto": "#ffffff",
        "destaque_fraco": "#f7e4d4",
        "perigo": "#c2412f",
        "perigo_fraco": "#fbe1dc",
        "sucesso": "#2f8a52",
        "selecao": "#f4e7da",
        "barra": "#e9ded2",
        "conferir": "#fbefc4",
        "conferir_texto": "#7a5a00",
        "madeira": "#b98a5e",
        "madeira_escura": "#8f6440",
        "disco": "#141110",
    },
    "escuro": {
        "fundo": "#15110e",
        "superficie": "#1e1915",
        "superficie2": "#27201b",
        "borda": "#3a3028",
        "texto": "#f2e9e0",
        "suave": "#a8988a",
        "destaque": "#f0a35e",
        "destaque_hover": "#f6b87d",
        "destaque_texto": "#2a1606",
        "destaque_fraco": "#3a2817",
        "perigo": "#ff8a7a",
        "perigo_fraco": "#3a1f1c",
        "sucesso": "#7fd49b",
        "selecao": "#30261e",
        "barra": "#30271f",
        "conferir": "#3a3214",
        "conferir_texto": "#f2d16b",
        "madeira": "#5e4029",
        "madeira_escura": "#3f2a1a",
        "disco": "#0b0908",
    },
}

MODELO_QSS = Template("""
QMainWindow, QDialog, QMessageBox { background: $fundo; }
QWidget {
    color: $texto;
    font-family: "Inter", "Noto Sans", "DejaVu Sans", "Segoe UI", sans-serif;
    font-size: 13px;
}
QToolTip {
    background: $superficie;
    color: $texto;
    border: 1px solid $borda;
    padding: 6px 8px;
}
QLabel { background: transparent; }
QLabel#titulo { font-size: 22px; font-weight: 800; }
QLabel#tituloAlbum { font-size: 24px; font-weight: 800; }
QLabel#artistaAlbum { font-size: 15px; color: $destaque; font-weight: 600; }
QLabel#tocando { font-size: 14px; font-weight: 700; }
QLineEdit {
    background: $superficie2;
    border: 1px solid $borda;
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: $destaque;
    selection-color: $destaque_texto;
}
QLineEdit:focus { border-color: $destaque; }
QSlider::groove:horizontal { height: 4px; background: $barra; border-radius: 2px; }
QSlider::sub-page:horizontal { background: $destaque; border-radius: 2px; }
QSlider::handle:horizontal {
    background: $destaque; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px;
}
QPushButton#redondo {
    background: $destaque; color: $destaque_texto; border: none;
    border-radius: 22px; min-width: 44px; max-width: 44px; min-height: 44px; max-height: 44px;
    font-size: 18px; font-weight: 800; padding: 0;
}
QPushButton#redondo:hover { background: $destaque_hover; }
QPushButton#icone {
    background: transparent; border: none; font-size: 18px; padding: 4px 8px; color: $texto;
}
QPushButton#icone:hover { color: $destaque; }
QPushButton#link { background: transparent; border: none; color: $destaque; font-weight: 700; padding: 4px 6px; }
QPushButton#link:hover { color: $destaque_hover; }
QPushButton#chip {
    background: $superficie2; border: 1px solid $borda; border-radius: 14px; padding: 5px 12px; color: $suave;
}
QPushButton#chip:checked { background: $destaque_fraco; border-color: $destaque; color: $texto; font-weight: 700; }
QListWidget {
    background: transparent; border: none; outline: 0;
}
QListWidget::item { padding: 8px 6px; border-radius: 8px; }
QListWidget::item:hover { background: $selecao; }
QListWidget::item:selected { background: $destaque_fraco; color: $texto; }
QLabel#subtitulo { color: $suave; }
QLabel#suave { color: $suave; }
QLabel#aviso {
    background: $destaque_fraco;
    border-radius: 8px;
    padding: 8px 12px;
}
QLabel#resultado {
    background: $destaque_fraco;
    border-radius: 8px;
    padding: 10px 14px;
    font-weight: 600;
}
QLabel#vazio {
    color: $suave;
    font-size: 15px;
}

QFrame#painelDisco {
    background: $superficie;
    border: 1px solid $borda;
    border-radius: 10px;
}
QLabel#discoNome { font-weight: 700; }
QLabel#discoNumeros { color: $suave; }
QLabel#discoDepois { color: $destaque; font-weight: 600; }

QProgressBar {
    background: $barra;
    border: none;
    border-radius: 5px;
    max-height: 10px;
    min-height: 10px;
    text-align: center;
    color: transparent;
}
QProgressBar::chunk {
    background: $destaque;
    border-radius: 5px;
}

QTabWidget::pane {
    border: 1px solid $borda;
    border-radius: 10px;
    background: $superficie;
    top: -1px;
}
QTabBar::tab {
    background: transparent;
    color: $suave;
    padding: 9px 18px;
    margin-right: 4px;
    border: 1px solid transparent;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background: $superficie;
    color: $texto;
    border: 1px solid $borda;
    border-bottom-color: $superficie;
}
QTabBar::tab:hover:!selected { color: $texto; }

QWidget#painelLista { background: $superficie; border-radius: 10px; }
QStackedWidget { background: transparent; }

QCheckBox { spacing: 8px; background: transparent; }
QCheckBox#selecionarTudo { font-size: 14px; font-weight: 700; }
QCheckBox::indicator, QTreeView::indicator {
    width: 16px;
    height: 16px;
    border: 1.5px solid $suave;
    border-radius: 4px;
    background: $superficie;
}
QCheckBox::indicator:checked, QTreeView::indicator:checked {
    background: $destaque;
    border-color: $destaque;
    image: url($marca);
}
QCheckBox::indicator:indeterminate, QTreeView::indicator:indeterminate {
    background: $destaque_fraco;
    border-color: $destaque;
    image: url($meio);
}

QTreeWidget {
    background: $superficie;
    alternate-background-color: $superficie2;
    border: none;
    outline: 0;
}
QTreeWidget::item { padding: 5px 2px; border: none; }
QTreeWidget::item:selected { background: $selecao; color: $texto; }
QTreeWidget::item:hover { background: $selecao; }
QHeaderView::section {
    background: $superficie;
    color: $suave;
    border: none;
    border-bottom: 1px solid $borda;
    padding: 6px 4px;
    font-weight: 600;
}

QPushButton {
    background: $superficie2;
    color: $texto;
    border: 1px solid $borda;
    border-radius: 8px;
    padding: 7px 14px;
}
QPushButton:hover { border-color: $destaque; }
QPushButton:disabled { color: $suave; }
QPushButton#principal {
    background: $destaque;
    color: $destaque_texto;
    border: none;
    font-size: 15px;
    font-weight: 700;
    padding: 12px 26px;
    border-radius: 10px;
}
QPushButton#principal:hover { background: $destaque_hover; }
QPushButton#principal:disabled { background: $barra; color: $suave; }
QPushButton#perigo {
    background: $perigo;
    color: #ffffff;
    border: none;
    font-weight: 700;
}

QComboBox {
    background: $superficie2;
    border: 1px solid $borda;
    border-radius: 8px;
    padding: 6px 10px;
    min-width: 92px;
}
QComboBox QAbstractItemView {
    background: $superficie;
    border: 1px solid $borda;
    selection-background-color: $selecao;
    selection-color: $texto;
}

QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $borda; border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: $suave; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $borda; border-radius: 4px; min-width: 30px; }

QDialog { background: $fundo; }
QTextEdit, QPlainTextEdit {
    background: $superficie;
    border: 1px solid $borda;
    border-radius: 8px;
    padding: 6px;
}
""")


def paleta_qt(nome: str):
    """Paleta do Qt com as mesmas cores (para o que a folha de estilo não cobre)."""
    from PyQt6.QtGui import QColor, QPalette
    c = PALETAS[nome]
    p = QPalette()
    R = QPalette.ColorRole
    for papel, chave in ((R.Window, "fundo"), (R.Base, "superficie"), (R.AlternateBase, "superficie2"),
                         (R.Button, "superficie2"), (R.Text, "texto"), (R.WindowText, "texto"),
                         (R.ButtonText, "texto"), (R.ToolTipBase, "superficie"), (R.ToolTipText, "texto"),
                         (R.Highlight, "destaque"), (R.HighlightedText, "destaque_texto"),
                         (R.PlaceholderText, "suave"), (R.Mid, "borda"), (R.Dark, "borda")):
        p.setColor(papel, QColor(c[chave]))
    p.setColor(QPalette.ColorGroup.Disabled, R.Text, QColor(c["suave"]))
    p.setColor(QPalette.ColorGroup.Disabled, R.WindowText, QColor(c["suave"]))
    p.setColor(QPalette.ColorGroup.Disabled, R.ButtonText, QColor(c["suave"]))
    return p


def qss(nome: str, marca: str, meio: str) -> str:
    return MODELO_QSS.substitute(PALETAS[nome], marca=marca, meio=meio)


def _gsettings(esquema: str, chave: str) -> str:
    if not shutil.which("gsettings"):
        return ""
    env = dict(os.environ)
    env.pop("LD_LIBRARY_PATH", None)
    try:
        r = subprocess.run(["gsettings", "get", esquema, chave], capture_output=True,
                           text=True, timeout=3, env=env)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip().strip("'").lower()


def sistema_escuro(app=None) -> bool:
    """O sistema está no modo escuro? Pergunta ao Qt e, se ele não souber, ao GNOME/Cinnamon."""
    if app is not None:
        try:
            from PyQt6.QtCore import Qt
            esquema = app.styleHints().colorScheme()
            if esquema == Qt.ColorScheme.Dark:
                return True
            if esquema == Qt.ColorScheme.Light:
                return False
        except AttributeError:
            pass  # Qt antigo (< 6.5)
    if _gsettings("org.gnome.desktop.interface", "color-scheme") == "prefer-dark":
        return True
    if _gsettings("org.x.apps.portal", "color-scheme") == "prefer-dark":
        return True
    for esquema in ("org.cinnamon.desktop.interface", "org.gnome.desktop.interface"):
        if "dark" in _gsettings(esquema, "gtk-theme"):
            return True
    return "dark" in os.environ.get("GTK_THEME", "").lower()
