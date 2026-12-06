#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Onde o lily.vinyl guarda preferências, histórico (pra desfazer) e cache de capas."""

from __future__ import annotations

import os
import sys
from pathlib import Path

VERSAO = "1.0.0"


def _windows() -> bool:
    return sys.platform.startswith("win")


def pasta_dados() -> Path:
    """Preferências e histórico. Windows: %APPDATA%\\Lily\\vinyl. Linux: ~/.config/lily/vinyl."""
    if _windows():
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Lily"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "lily"
    p = base / "vinyl"
    p.mkdir(parents=True, exist_ok=True)
    return p


def pasta_cache() -> Path:
    """Capas baixadas e respostas da busca. Pode ser apagada sem perder nada."""
    if _windows():
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Lily"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "lily"
    p = base / "vinyl"
    p.mkdir(parents=True, exist_ok=True)
    return p


def recurso(relativo: str) -> Path:
    """Arquivo embarcado (ícones). Funciona rodando pelo código e empacotado."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / relativo
