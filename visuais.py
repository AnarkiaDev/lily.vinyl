#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A parte desenhada do lily.vinyl: discos de vinil, capas geradas, a estante
(com o disco que sai da capa e gira quando o mouse passa) e a vitrola.

Regra de leveza: os sulcos do disco são desenhados uma vez e guardados; a cada
quadro só gira a imagem pronta. Os timers só rodam enquanto algo se mexe.
"""

from __future__ import annotations

import hashlib
import math
import time
from dataclasses import dataclass, field

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QBrush, QColor, QConicalGradient, QFont, QImage, QLinearGradient, QPainter,
                         QPainterPath, QPen, QPixmap, QRadialGradient)
from PyQt6.QtWidgets import QSizePolicy, QWidget

# Cores das capas geradas (quando a música não tem capa). Tons de capa de disco antigo.
_CAPAS = [
    ("#c0622b", "#f0a35e"), ("#2f4858", "#5e8c9c"), ("#6b2d3c", "#c46a7b"), ("#2e5e4e", "#79b69a"),
    ("#4b3a72", "#9b86d1"), ("#7a5a00", "#e0b84a"), ("#1f3a5f", "#4f86c6"), ("#5a2e1a", "#b7714b"),
]

_cache_sulcos: dict[tuple, QPixmap] = {}


def _hash(texto: str) -> int:
    return int(hashlib.md5(texto.encode("utf-8")).hexdigest()[:8], 16)


def pixmap_de_bytes(dados: bytes | None, lado: int) -> QPixmap | None:
    if not dados:
        return None
    img = QImage.fromData(dados)
    if img.isNull():
        return None
    return QPixmap.fromImage(quadrado(img, lado))


def quadrado(img: QImage, lado: int) -> QImage:
    """Recorta no centro e redimensiona pra um quadrado (capa sem distorcer)."""
    menor = min(img.width(), img.height())
    x, y = (img.width() - menor) // 2, (img.height() - menor) // 2
    return img.copy(x, y, menor, menor).scaled(
        lado, lado, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


def capa_gerada(album: str, artista: str, lado: int) -> QPixmap:
    """Capa bonita pra música sem capa: cores e desenho saem do nome (sempre a mesma pro mesmo álbum)."""
    h = _hash(f"{artista}|{album}")
    c1, c2 = _CAPAS[h % len(_CAPAS)]
    pm = QPixmap(lado, lado)
    pm.fill(QColor(c1))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QLinearGradient(0, 0, lado, lado)
    g.setColorAt(0, QColor(c1))
    g.setColorAt(1, QColor(c2).darker(115))
    p.fillRect(0, 0, lado, lado, g)
    # motivo: círculos concêntricos deslocados (lembra um disco saindo da capa)
    cx = lado * (0.25 + (h >> 4) % 50 / 100)
    cy = lado * (0.3 + (h >> 8) % 40 / 100)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for i in range(7):
        cor = QColor(255, 255, 255, 34 - i * 4)
        p.setPen(QPen(cor, max(1.0, lado / 90)))
        r = lado * (0.12 + i * 0.09)
        p.drawEllipse(QPointF(cx, cy), r, r)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 40))
    p.drawEllipse(QPointF(cx, cy), lado * 0.05, lado * 0.05)
    # texto
    p.setPen(QColor(255, 255, 255, 235))
    f = QFont()
    f.setBold(True)
    f.setPixelSize(max(9, int(lado * 0.105)))
    p.setFont(f)
    margem = lado * 0.08
    caixa = QRectF(margem, lado * 0.30, lado - 2 * margem, lado * 0.52)
    texto = album or "Sem álbum"
    # diminui a letra até o nome caber em no máximo 3 linhas
    while f.pixelSize() > 8:
        r = p.fontMetrics().boundingRect(caixa.toRect(), int(Qt.TextFlag.TextWordWrap), texto)
        if r.height() <= p.fontMetrics().lineSpacing() * 3 + 1:
            break
        f.setPixelSize(f.pixelSize() - 1)
        p.setFont(f)
    p.drawText(caixa, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom | Qt.TextFlag.TextWordWrap, texto)
    f.setBold(False)
    f.setPixelSize(max(8, int(lado * 0.075)))
    p.setFont(f)
    p.setPen(QColor(255, 255, 255, 190))
    p.drawText(QRectF(margem, lado * 0.83, lado - 2 * margem, lado * 0.12),
               Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
               p.fontMetrics().elidedText(artista or "", Qt.TextElideMode.ElideRight, int(lado - 2 * margem)))
    p.end()
    return pm


def _sulcos(raio: int, cor: str) -> QPixmap:
    """O disco sem rótulo (sulcos e reflexos fixos ao disco). Guardado em cache."""
    chave = (raio, cor)
    if chave in _cache_sulcos:
        return _cache_sulcos[chave]
    lado = raio * 2
    pm = QPixmap(lado, lado)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    base = QColor(cor)
    g = QRadialGradient(raio, raio, raio)
    g.setColorAt(0.0, base.lighter(160))
    g.setColorAt(0.35, base.lighter(130))
    g.setColorAt(0.97, base)
    g.setColorAt(1.0, base.lighter(180))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawEllipse(0, 0, lado, lado)
    # sulcos: anéis finos com brilho alternado
    p.setBrush(Qt.BrushStyle.NoBrush)
    passo = max(1.6, raio / 70)
    r = raio * 0.36
    i = 0
    while r < raio * 0.965:
        alfa = 22 if i % 3 else 40
        if raio * 0.6 < r < raio * 0.62 or raio * 0.8 < r < raio * 0.815:
            alfa = 8  # espaço entre faixas
        p.setPen(QPen(QColor(255, 255, 255, alfa), 0.6))
        p.drawEllipse(QPointF(raio, raio), r, r)
        r += passo
        i += 1
    # um pequeno reflexo assimétrico pra dar pra ver o disco girando
    cg = QConicalGradient(raio, raio, 20)
    cg.setColorAt(0.0, QColor(255, 255, 255, 0))
    cg.setColorAt(0.04, QColor(255, 255, 255, 26))
    cg.setColorAt(0.09, QColor(255, 255, 255, 0))
    cg.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(cg)
    p.drawEllipse(QPointF(raio, raio), raio * 0.96, raio * 0.96)
    p.end()
    _cache_sulcos[chave] = pm
    return pm


def desenhar_disco(p: QPainter, centro: QPointF, raio: float, angulo: float,
                   rotulo: QPixmap | None, cor_rotulo: str = "#c0622b", cor_disco: str = "#141110") -> None:
    """Disco de vinil girado `angulo` graus, com a capa como rótulo do centro."""
    if raio < 4:
        return
    r_int = int(round(raio))
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.translate(centro)
    # sombra
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 50))
    p.drawEllipse(QPointF(raio * 0.03, raio * 0.05), raio, raio)
    p.rotate(angulo)
    p.drawPixmap(QRectF(-raio, -raio, 2 * raio, 2 * raio), _sulcos(r_int, cor_disco),
                 QRectF(0, 0, 2 * r_int, 2 * r_int))
    # rótulo
    r_rot = raio * 0.33
    caminho = QPainterPath()
    caminho.addEllipse(QPointF(0, 0), r_rot, r_rot)
    if rotulo is not None and not rotulo.isNull():
        p.save()
        p.setClipPath(caminho)
        p.drawPixmap(QRectF(-r_rot, -r_rot, 2 * r_rot, 2 * r_rot), rotulo, QRectF(rotulo.rect()))
        p.restore()
    else:
        p.setBrush(QColor(cor_rotulo))
        p.drawPath(caminho)
        p.setPen(QPen(QColor(255, 255, 255, 120), max(1.0, raio / 60)))
        p.drawLine(QPointF(-r_rot * 0.55, -r_rot * 0.35), QPointF(r_rot * 0.55, -r_rot * 0.35))
    p.setPen(QPen(QColor(0, 0, 0, 90), max(1.0, raio / 120)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(0, 0), r_rot, r_rot)
    p.restore()
    # brilho fixo (não gira: é a luz do ambiente)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(centro)
    luz = QConicalGradient(0, 0, 45)
    for pos, a in ((0.0, 0), (0.06, 30), (0.12, 0), (0.5, 0), (0.56, 22), (0.62, 0), (1.0, 0)):
        luz.setColorAt(pos, QColor(255, 255, 255, a))
    anel = QPainterPath()
    anel.addEllipse(QPointF(0, 0), raio * 0.97, raio * 0.97)
    furo = QPainterPath()
    furo.addEllipse(QPointF(0, 0), raio * 0.34, raio * 0.34)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(luz)
    p.drawPath(anel.subtracted(furo))
    # furo do meio
    p.setBrush(QColor(20, 16, 14))
    p.drawEllipse(QPointF(0, 0), max(1.5, raio * 0.025), max(1.5, raio * 0.025))
    p.restore()


# ====================================================================== disco animado

class DiscoGirando(QWidget):
    """Um disco que gira enquanto o app trabalha (procurando, arrumando...)."""

    def __init__(self, lado: int = 44, parent=None):
        super().__init__(parent)
        self._lado = lado
        self.setFixedSize(lado, lado)
        self._angulo = 0.0
        self._vel = 0.0       # graus por segundo (com inércia: acelera e freia)
        self._alvo = 0.0
        self._rotulo: QPixmap | None = None
        self._cor_rotulo = "#c0622b"
        self._cor_disco = "#141110"
        self._t = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._passo)

    def definir_cores(self, rotulo: str, disco: str) -> None:
        self._cor_rotulo, self._cor_disco = rotulo, disco
        self.update()

    def definir_rotulo(self, pm: QPixmap | None) -> None:
        self._rotulo = pm
        self.update()

    def girar(self, sim: bool, velocidade: float = 200.0) -> None:
        self._alvo = velocidade if sim else 0.0
        if not self._timer.isActive() and (sim or self._vel):
            self._t = time.monotonic()
            self._timer.start()

    def _passo(self) -> None:
        agora = time.monotonic()
        dt = min(0.1, agora - self._t)
        self._t = agora
        self._vel += (self._alvo - self._vel) * min(1.0, dt * 3.0)
        if self._alvo == 0 and abs(self._vel) < 2:
            self._vel = 0.0
            self._timer.stop()
        self._angulo = (self._angulo + self._vel * dt) % 360
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        r = self._lado / 2 - 2
        desenhar_disco(p, QPointF(self._lado / 2, self._lado / 2), r, self._angulo,
                       self._rotulo, self._cor_rotulo, self._cor_disco)
        p.end()


# ====================================================================== estante

@dataclass
class Album:
    titulo: str
    artista: str
    ano: str = ""
    faixas: list = field(default_factory=list)   # lista de etiquetas.InfoLocal
    capa: QPixmap | None = None

    @property
    def chave(self) -> str:
        return f"{self.artista}|{self.titulo}"


class Estante(QWidget):
    """Grade de capas em prateleiras de madeira. Passou o mouse: o disco sai da capa e gira."""

    albumEscolhido = pyqtSignal(object)

    CAPA = 150
    SAIDA = 0.42        # quanto o disco sai da capa (fração da capa)
    TEXTO = 46
    TABUA = 16
    ESPACO_V = 26

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._todos: list[Album] = []
        self._albuns: list[Album] = []
        self._cores = {"madeira": "#5e4029", "madeira_escura": "#3f2a1a", "texto": "#f2e9e0",
                       "suave": "#a8988a", "destaque": "#f0a35e", "disco": "#0b0908"}
        self._cache_capa: dict[str, QPixmap] = {}
        self._sobre = -1
        self._saida: dict[int, float] = {}     # 0..1 por álbum
        self._angulo: dict[int, float] = {}
        self._colunas = 1
        self._mensagem = ""
        self._t = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._passo)

    # ---- dados
    def definir_cores(self, cores: dict) -> None:
        self._cores.update({k: cores[k] for k in self._cores if k in cores})
        self.update()

    def definir_albuns(self, albuns: list[Album]) -> None:
        self._todos = albuns
        self._cache_capa.clear()
        self.filtrar("")

    def definir_mensagem(self, texto: str) -> None:
        self._mensagem = texto
        self.update()

    def filtrar(self, texto: str) -> None:
        t = texto.strip().lower()
        if not t:
            self._albuns = list(self._todos)
        else:
            self._albuns = [a for a in self._todos
                            if t in a.titulo.lower() or t in a.artista.lower()
                            or any(t in (f.titulo or f.caminho.stem).lower() for f in a.faixas)]
        self._sobre = -1
        self._saida.clear()
        self._angulo.clear()
        self._relayout()
        self.update()

    def quantidade(self) -> int:
        return len(self._albuns)

    # ---- geometria
    def _largura_celula(self) -> int:
        return int(self.CAPA * (1 + self.SAIDA)) + 22

    def _altura_linha(self) -> int:
        return self.CAPA + self.TEXTO + self.TABUA + self.ESPACO_V

    def _relayout(self) -> None:
        cel = self._largura_celula()
        self._colunas = max(1, (self.width() - 24) // cel)
        linhas = math.ceil(len(self._albuns) / self._colunas) if self._albuns else 0
        self.setMinimumHeight(max(240, 28 + linhas * self._altura_linha()))

    def resizeEvent(self, e):
        self._relayout()
        super().resizeEvent(e)

    def _origem(self, i: int) -> QPointF:
        cel = self._largura_celula()
        usado = self._colunas * cel
        x0 = max(12, (self.width() - usado) // 2)
        linha, coluna = divmod(i, self._colunas)
        return QPointF(x0 + coluna * cel + 8, 24 + linha * self._altura_linha())

    def _indice_em(self, pos: QPointF) -> int:
        for i in range(len(self._albuns)):
            o = self._origem(i)
            if QRectF(o.x(), o.y() - 6, self.CAPA, self.CAPA + self.TEXTO).contains(pos):
                return i
        return -1

    # ---- mouse
    def mouseMoveEvent(self, e):
        i = self._indice_em(e.position())
        if i != self._sobre:
            self._sobre = i
            self.setCursor(Qt.CursorShape.PointingHandCursor if i >= 0 else Qt.CursorShape.ArrowCursor)
            self._acordar()

    def leaveEvent(self, _):
        self._sobre = -1
        self._acordar()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            i = self._indice_em(e.position())
            if 0 <= i < len(self._albuns):
                self.albumEscolhido.emit(self._albuns[i])

    def _acordar(self) -> None:
        if not self._timer.isActive():
            self._t = time.monotonic()
            self._timer.start()

    def _passo(self) -> None:
        agora = time.monotonic()
        dt = min(0.05, agora - self._t)
        self._t = agora
        mexendo = False
        for i in list(self._saida.keys() | ({self._sobre} if self._sobre >= 0 else set())):
            alvo = 1.0 if i == self._sobre else 0.0
            atual = self._saida.get(i, 0.0)
            novo = atual + (alvo - atual) * min(1.0, dt * 9)
            if abs(novo - alvo) < 0.005:
                novo = alvo
            if novo == 0.0:
                self._saida.pop(i, None)
                self._angulo.pop(i, None)
            else:
                self._saida[i] = novo
                self._angulo[i] = (self._angulo.get(i, 0.0) + 200 * dt * novo) % 360
                mexendo = True
            if novo != alvo:
                mexendo = True
        if not mexendo:
            self._timer.stop()
        self.update()

    # ---- desenho
    def _capa(self, a: Album) -> QPixmap:
        pm = self._cache_capa.get(a.chave)
        if pm is None:
            if a.capa is not None and not a.capa.isNull():
                pm = a.capa.scaled(self.CAPA, self.CAPA, Qt.AspectRatioMode.IgnoreAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
            else:
                pm = capa_gerada(a.titulo, a.artista, self.CAPA)
            self._cache_capa[a.chave] = pm
        return pm

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if not self._albuns:
            p.setPen(QColor(self._cores["suave"]))
            f = p.font()
            f.setPixelSize(15)
            p.setFont(f)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       self._mensagem or "Nada por aqui ainda.")
            p.end()
            return
        visivel = QRectF(ev.rect())
        linhas = math.ceil(len(self._albuns) / self._colunas)
        cel = self._largura_celula()
        # prateleiras
        for l in range(linhas):
            y = 24 + l * self._altura_linha() + self.CAPA + 2
            if y + self.TABUA < visivel.top() - 10 or y > visivel.bottom() + 10:
                continue
            x0 = self._origem(l * self._colunas).x() - 18
            n = min(self._colunas, len(self._albuns) - l * self._colunas)
            largura = n * cel + 18
            g = QLinearGradient(0, y, 0, y + self.TABUA)
            g.setColorAt(0, QColor(self._cores["madeira"]).lighter(118))
            g.setColorAt(0.35, QColor(self._cores["madeira"]))
            g.setColorAt(1, QColor(self._cores["madeira_escura"]))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(g)
            p.drawRoundedRect(QRectF(x0, y, largura, self.TABUA - 6), 3, 3)
            p.setBrush(QColor(0, 0, 0, 40))
            p.drawRect(QRectF(x0 + 4, y + self.TABUA - 6, largura - 8, 4))
            # veios da madeira
            p.setPen(QPen(QColor(255, 255, 255, 18), 1))
            for k in range(3):
                yy = y + 2 + k * 3
                p.drawLine(QPointF(x0 + 8 + k * 30, yy), QPointF(x0 + largura - 8 - k * 50, yy))

        # discos e capas
        ordem = list(range(len(self._albuns)))
        if self._sobre in self._saida or self._sobre >= 0:
            ordem.sort(key=lambda i: i == self._sobre)  # o de cima por último
        for i in ordem:
            o = self._origem(i)
            if o.y() > visivel.bottom() + 10 or o.y() + self.CAPA + self.TEXTO < visivel.top() - 10:
                continue
            a = self._albuns[i]
            s = self._saida.get(i, 0.0)
            ease = 1 - (1 - s) ** 3
            sobe = -6 * ease
            capa = self._capa(a)
            # disco atrás da capa, saindo pra direita
            if s > 0:
                raio = self.CAPA * 0.47
                cx = o.x() + self.CAPA / 2 + self.CAPA * self.SAIDA * ease
                desenhar_disco(p, QPointF(cx, o.y() + self.CAPA / 2 + sobe), raio, self._angulo.get(i, 0),
                               capa, cor_disco=self._cores["disco"])
            # sombra e capa
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, int(45 + 40 * ease)))
            p.drawRoundedRect(QRectF(o.x() + 3, o.y() + 5 + sobe, self.CAPA, self.CAPA), 4, 4)
            caminho = QPainterPath()
            caminho.addRoundedRect(QRectF(o.x(), o.y() + sobe, self.CAPA, self.CAPA), 4, 4)
            p.save()
            p.setClipPath(caminho)
            p.drawPixmap(QPointF(o.x(), o.y() + sobe), capa)
            # brilho de plástico na capa
            g = QLinearGradient(o.x(), o.y(), o.x() + self.CAPA, o.y() + self.CAPA)
            g.setColorAt(0, QColor(255, 255, 255, 34))
            g.setColorAt(0.45, QColor(255, 255, 255, 0))
            p.fillRect(QRectF(o.x(), o.y() + sobe, self.CAPA, self.CAPA), g)
            p.restore()
            # textos
            p.setPen(QColor(self._cores["texto"]))
            f = p.font()
            f.setPixelSize(13)
            f.setBold(True)
            p.setFont(f)
            yt = o.y() + self.CAPA + self.TABUA + 2
            larg = int(self.CAPA * (1 + self.SAIDA * 0.6))
            p.drawText(QRectF(o.x(), yt, larg, 18), Qt.AlignmentFlag.AlignLeft,
                       p.fontMetrics().elidedText(a.titulo or "Sem álbum", Qt.TextElideMode.ElideRight, larg))
            f.setBold(False)
            f.setPixelSize(12)
            p.setFont(f)
            p.setPen(QColor(self._cores["destaque"] if i == self._sobre else self._cores["suave"]))
            sub = a.artista + (f" · {a.ano}" if a.ano else "") + f" · {len(a.faixas)} " + \
                ("faixa" if len(a.faixas) == 1 else "faixas")
            p.drawText(QRectF(o.x(), yt + 18, larg, 18), Qt.AlignmentFlag.AlignLeft,
                       p.fontMetrics().elidedText(sub, Qt.TextElideMode.ElideRight, larg))
        p.end()


# ====================================================================== vitrola

class Vitrola(QWidget):
    """Toca-discos: o disco gira com inércia e o braço anda conforme a música toca."""

    cliqueNoDisco = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(300, 260)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._rotulo: QPixmap | None = None
        self._angulo = 0.0
        self._vel = 0.0
        self._tocando = False
        self._progresso = 0.0
        self._braco = 0.0        # 0 = descansando, 1 = sobre o disco
        self._cores = {"madeira": "#5e4029", "madeira_escura": "#3f2a1a", "destaque": "#f0a35e",
                       "disco": "#0b0908", "superficie2": "#27201b"}
        self._t = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._passo)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self):
        return QSize(420, 360)

    def definir_cores(self, cores: dict) -> None:
        self._cores.update({k: cores[k] for k in self._cores if k in cores})
        self.update()

    def definir_rotulo(self, pm: QPixmap | None) -> None:
        self._rotulo = pm
        self.update()

    def definir_tocando(self, sim: bool) -> None:
        self._tocando = sim
        self._acordar()

    def definir_progresso(self, frac: float) -> None:
        self._progresso = max(0.0, min(1.0, frac))
        if not self._timer.isActive():
            self.update()

    def _acordar(self):
        if not self._timer.isActive():
            self._t = time.monotonic()
            self._timer.start()

    def _passo(self):
        agora = time.monotonic()
        dt = min(0.05, agora - self._t)
        self._t = agora
        alvo_vel = 200.0 if self._tocando else 0.0   # 33⅓ rpm
        self._vel += (alvo_vel - self._vel) * min(1.0, dt * 2.2)
        alvo_braco = 1.0 if self._tocando or self._progresso > 0.001 else 0.0
        self._braco += (alvo_braco - self._braco) * min(1.0, dt * 4)
        self._angulo = (self._angulo + self._vel * dt) % 360
        if not self._tocando and self._vel < 1 and abs(self._braco - alvo_braco) < 0.003:
            self._vel = 0
            self._braco = alvo_braco
            self._timer.stop()
        self.update()

    def _geometria(self):
        w, h = self.width(), self.height()
        base_w = min(w - 20, h * 1.25)
        base_h = base_w / 1.25
        x0, y0 = (w - base_w) / 2, (h - base_h) / 2
        raio = base_h * 0.42
        centro = QPointF(x0 + base_h * 0.5 + base_w * 0.02, y0 + base_h / 2)
        return QRectF(x0, y0, base_w, base_h), centro, raio

    def mouseReleaseEvent(self, e):
        _, centro, raio = self._geometria()
        d = e.position() - centro
        if math.hypot(d.x(), d.y()) <= raio:
            self.cliqueNoDisco.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        base, centro, raio = self._geometria()
        # móvel de madeira
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 60))
        p.drawRoundedRect(base.translated(4, 7), 18, 18)
        g = QLinearGradient(base.topLeft(), base.bottomRight())
        g.setColorAt(0, QColor(self._cores["madeira"]).lighter(125))
        g.setColorAt(1, QColor(self._cores["madeira_escura"]))
        p.setBrush(g)
        p.drawRoundedRect(base, 18, 18)
        p.setPen(QPen(QColor(255, 255, 255, 14), 1))
        for k in range(9):
            y = base.top() + base.height() * (0.08 + k * 0.11)
            p.drawLine(QPointF(base.left() + 14, y), QPointF(base.right() - 14 - (k % 3) * 30, y + 2))
        # prato
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(30, 26, 24))
        p.drawEllipse(centro, raio * 1.04, raio * 1.04)
        p.setPen(QPen(QColor(255, 255, 255, 30), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(centro, raio * 1.04, raio * 1.04)
        desenhar_disco(p, centro, raio, self._angulo, self._rotulo, cor_disco=self._cores["disco"])
        # botões e luz de "ligado"
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._cores["destaque"]) if self._tocando else QColor(90, 80, 70))
        p.drawEllipse(QPointF(base.left() + 22, base.bottom() - 22), 5, 5)
        p.setBrush(QColor(200, 195, 190))
        for k in range(2):
            p.drawEllipse(QPointF(base.right() - 30 - k * 26, base.bottom() - 24), 8, 8)
        # braço
        pivo = QPointF(base.right() - base.width() * 0.12, base.top() + base.height() * 0.17)
        repouso, inicio, fim = 8.0, 24.0, 40.0   # graus (rotação do braço)
        ang = repouso + (inicio - repouso + (fim - inicio) * self._progresso) * self._braco
        comp = raio * 1.12
        p.save()
        p.translate(pivo)
        p.setBrush(QColor(170, 165, 160))
        p.drawEllipse(QPointF(0, 0), raio * 0.11, raio * 0.11)
        p.setBrush(QColor(90, 86, 82))
        p.drawEllipse(QPointF(0, 0), raio * 0.05, raio * 0.05)
        p.rotate(ang)
        p.setPen(QPen(QColor(215, 210, 205), max(3.0, raio * 0.035), Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(0, 0), QPointF(0, comp))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._cores["destaque"]))
        p.drawRoundedRect(QRectF(-raio * 0.06, comp - raio * 0.04, raio * 0.12, raio * 0.17), 3, 3)
        p.setBrush(QColor(60, 56, 52))
        p.drawRoundedRect(QRectF(-raio * 0.05, -raio * 0.24, raio * 0.1, raio * 0.14), 3, 3)
        p.restore()
        p.end()
