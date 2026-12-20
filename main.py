#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
lily.vinyl — arruma a pasta de músicas bagunçada.

Aba "Arrumar": mostra o antes e depois de cada música (nome, capa e informações)
e só muda o que você marcar. Tudo pode ser desfeito.
Aba "Biblioteca": a coleção numa estante de discos; clicou, abre na vitrola e toca.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QSize, Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
                             QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
                             QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMainWindow, QMessageBox, QPushButton, QScrollArea, QSlider, QStyledItemDelegate,
                             QStackedWidget, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                             QWidget)

import etiquetas
from apoio import URL_APOIO
import identificar as idf
import organizar as org
import temas
from caminhos import VERSAO, pasta_dados, recurso
from visuais import Album, DiscoGirando, Estante, Vitrola, capa_gerada, pixmap_de_bytes, quadrado

try:
    from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
    TEM_AUDIO = True
    ERRO_AUDIO = ""
except ImportError as _e:  # Qt sem o módulo de áudio: a estante funciona, só não toca
    TEM_AUDIO = False
    ERRO_AUDIO = str(_e)

NOME = "lily.vinyl"
JA_ARRUMADA = "ja_arrumada"
MANUAL = "manual"
PROCURANDO = "procurando"
VIDEO_OK = "video_ok"   # achei o vídeo e o arquivo já está igual a ele: nada a fazer
# situações em que a música já está certa e não há o que arrumar
PRONTAS = (JA_ARRUMADA, idf.MANTER, VIDEO_OK)
# situações que pedem uma olhada sua
OLHAR = (idf.CONFERIR, idf.NAO_ACHOU, idf.VIDEO)

TEXTO_SITUACAO = {
    PROCURANDO: "Procurando…",
    idf.CERTEZA: "✓ Achei",
    MANUAL: "✓ Você escolheu",
    idf.CONFERIR: "⚠ Conferir",
    idf.NAO_ACHOU: "✕ Não achei",
    JA_ARRUMADA: "✓ Já arrumada",
    idf.MANTER: "✓ Mantida",
    idf.VIDEO: "🎬 Achei em vídeo",
    VIDEO_OK: "✓ Confirmada",
}


# ====================================================================== preferências

def _arquivo_prefs() -> Path:
    return pasta_dados() / "preferencias.json"


def carregar_prefs() -> dict:
    padrao = {"tema": "sistema", "pasta": "", "padrao": "artista_titulo", "gravar_info": True,
              "volume": 70, "tamanho": [1180, 780], "agrupar": "album"}
    try:
        padrao.update(json.loads(_arquivo_prefs().read_text("utf-8")))
    except (OSError, ValueError):
        pass
    return padrao


def salvar_prefs(prefs: dict) -> None:
    try:
        _arquivo_prefs().write_text(json.dumps(prefs, ensure_ascii=False, indent=1), "utf-8")
    except OSError:
        pass


def carregar_icone() -> QIcon:
    icone = QIcon()
    for nome in ("lily_vinyl.svg", "lily_vinyl.png"):
        p = recurso(f"icones/{nome}")
        if p.is_file():
            icone.addFile(str(p))
    return icone


def listar_musicas(raiz: Path) -> list[Path]:
    saida = []
    for pasta, subpastas, arquivos in os.walk(raiz):
        subpastas[:] = sorted(d for d in subpastas if not d.startswith("."))
        for a in sorted(arquivos, key=str.lower):
            if not a.startswith(".") and Path(a).suffix.lower() in etiquetas.EXTENSOES:
                saida.append(Path(pasta) / a)
    return saida


# O som aqui é só uma prévia, pra reconhecer a música: ouvir de verdade é no lily.player.
PREVIA_MS = 20_000
PREVIA_ONDE = 0.3          # começa a uns 30% da música (costuma ser o refrão, como nas lojas)
SOBE_MS, DESCE_MS = 600, 1500  # volume entra e sai suave


def janela_previa(duracao_ms: int) -> tuple[int, int]:
    """(início, fim) da prévia em ms. Música curta toca inteira."""
    if duracao_ms <= PREVIA_MS:
        return 0, duracao_ms
    inicio = int(min(duracao_ms * PREVIA_ONDE, duracao_ms - PREVIA_MS))
    return inicio, inicio + PREVIA_MS


def tempo(seg: float) -> str:
    seg = max(0, int(seg))
    return f"{seg // 60}:{seg % 60:02d}"


def nome_artista_arquivo(s, padrao: str) -> str:
    """
    Artista que vai no nome do arquivo. Pastas: o artista principal.
    'Artista - Título': todos, a não ser que os outros já estejam no título
    ('Daft Punk - Get Lucky (feat. Pharrell Williams and Nile Rodgers)').
    """
    if not s.artista_album:
        return s.artista
    if padrao == "pastas":
        return s.artista_album
    extras = idf.artistas(s.artista) - idf.artistas(s.artista_album)
    titulo = f" {idf.simples(s.titulo)} "
    if extras and all(f" {e} " in titulo for e in extras):
        return s.artista_album
    return s.artista


def capa_do_video(dados: bytes | None) -> bytes | None:
    """A miniatura do vídeo é retangular: corta o meio em quadrado (600 px) pra virar capa."""
    if not dados:
        return None
    img = QImage.fromData(dados)
    if img.isNull():
        return None
    img = quadrado(img, min(600, img.width(), img.height()))
    saida = QByteArray()
    buf = QBuffer(saida)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "JPG", 90)
    buf.close()
    return bytes(saida)


def _capa_internet(s) -> bytes | None:
    dados = idf.baixar_capa(s)
    return capa_do_video(dados) if s.fonte == "video" else dados


def _completar_e_capa(s):
    """Em segundo plano: ano e nº da faixa (YouTube Music) e a capa."""
    s = idf.completar_youtube(s)
    return s, _capa_internet(s)


class FundoDelegate(QStyledItemDelegate):
    """Pinta o fundo da linha (amarelo das que pedem conferida): a folha de estilo esconderia."""

    def paint(self, painter, option, index):
        fundo = index.data(Qt.ItemDataRole.BackgroundRole)
        if fundo is not None:
            painter.fillRect(option.rect, fundo)
        super().paint(painter, option, index)


# ====================================================================== trabalho em segundo plano

class Procurador(QThread):
    """Lê as músicas da pasta e descobre cada uma (sem travar a janela)."""

    listadas = pyqtSignal(list)
    achada = pyqtSignal(int, object, object)   # índice, Resultado, capa (bytes|None)
    terminou = pyqtSignal()

    def __init__(self, raiz: Path, indices: list[int] | None = None, infos: list | None = None):
        super().__init__()
        self.raiz = raiz
        self.indices = indices
        self.infos = infos
        self.parar = False

    def run(self):
        if self.infos is None:
            infos = [etiquetas.ler(p) for p in listar_musicas(self.raiz)]
            self.listadas.emit(infos)
        else:
            infos = self.infos
        indices = self.indices if self.indices is not None else range(len(infos))
        for i in indices:
            if self.parar:
                break
            res = idf.identificar(infos[i])
            capa = _capa_internet(res.escolhida) if res.escolhida and res.escolhida.origem == "internet" else None
            self.achada.emit(i, res, capa)
        self.terminou.emit()


class Tarefa(QThread):
    """Roda uma função com progresso (arrumar, desfazer, buscar...)."""

    progresso = pyqtSignal(int, int, str)
    pronto = pyqtSignal(object)

    def __init__(self, funcao, *args, com_progresso: bool = True):
        super().__init__()
        self.funcao, self.args, self.com_progresso = funcao, args, com_progresso

    def run(self):
        try:
            if self.com_progresso:
                r = self.funcao(*self.args, progresso=lambda a, b, c: self.progresso.emit(a, b, c))
            else:
                r = self.funcao(*self.args)
        except Exception as e:  # mostra o erro em vez de derrubar o app
            r = e
        self.pronto.emit(r)


class CarregaBiblioteca(QThread):
    """Lê a pasta inteira e monta os álbuns (com a capa de dentro das músicas)."""

    pronto = pyqtSignal(list)

    def __init__(self, raiz: Path, agrupar: str):
        super().__init__()
        self.raiz, self.agrupar = raiz, agrupar

    def run(self):
        grupos: dict[tuple, dict] = {}
        for p in listar_musicas(self.raiz):
            info = etiquetas.ler(p)
            artista = info.artista_album or info.artista or "Artista desconhecido"
            if self.agrupar == "artista":
                chave = (artista.lower(),)
                titulo, sub = artista, ""
            else:
                album = info.album or "Músicas soltas"
                chave = (artista.lower(), album.lower())
                titulo, sub = album, artista
            g = grupos.setdefault(chave, {"titulo": titulo, "artista": sub, "ano": "", "faixas": [], "capa": None})
            g["faixas"].append(info)
            if info.ano and (not g["ano"] or info.ano < g["ano"]):
                g["ano"] = info.ano
            if g["capa"] is None and info.tem_capa:
                img = QImage.fromData(etiquetas.ler_capa(p) or b"")
                if not img.isNull():
                    g["capa"] = quadrado(img, 300)
        saida = []
        for g in grupos.values():
            g["faixas"].sort(key=lambda f: (int(f.faixa) if f.faixa.isdigit() else 999,
                                            (f.titulo or f.caminho.stem).lower()))
            if self.agrupar == "artista":
                albuns = {f.album for f in g["faixas"] if f.album}
                g["artista"] = f"{len(albuns)} álbu{'m' if len(albuns) == 1 else 'ns'}" if albuns else ""
            saida.append(g)
        saida.sort(key=lambda g: (g["artista"].lower(), g["ano"] or "9999", g["titulo"].lower()))
        if self.agrupar == "artista":
            saida.sort(key=lambda g: g["titulo"].lower())
        self.pronto.emit(saida)


# ====================================================================== diálogo de correção

class DialogoEditar(QDialog):
    """Corrigir uma música: escolher outra opção encontrada ou digitar à mão."""

    def __init__(self, parent, item: dict):
        super().__init__(parent)
        self.setWindowTitle("Corrigir música")
        self.setMinimumWidth(640)
        self.item = item
        self.res = item["res"]
        self.escolha: idf.Sugestao | None = None
        self.busca: Tarefa | None = None
        info: etiquetas.InfoLocal = item["info"]

        topo = QHBoxLayout()
        self.capa = QLabel()
        self.capa.setFixedSize(150, 150)
        topo.addWidget(self.capa, 0, Qt.AlignmentFlag.AlignTop)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.campos = {}
        sug = item["escolha"] or idf.Sugestao()
        for chave, rotulo, valor in (("titulo", "Título", sug.titulo), ("artista", "Artista", sug.artista),
                                     ("album", "Álbum", sug.album), ("ano", "Ano", sug.ano),
                                     ("faixa", "Faixa nº", sug.faixa)):
            campo = QLineEdit(valor)
            self.campos[chave] = campo
            form.addRow(rotulo, campo)
        arquivo = QLabel(f"Arquivo: {info.caminho.name}" + (f" · {tempo(info.duracao)}" if info.duracao else ""))
        arquivo.setObjectName("suave")
        arquivo.setWordWrap(True)
        form.addRow("", arquivo)
        topo.addLayout(form, 1)

        self.lista = QListWidget()
        self.lista.setMinimumHeight(150)
        self._preencher_opcoes(self.res.opcoes if self.res else [])
        self.lista.currentRowChanged.connect(self._escolheu_opcao)

        linha_busca = QHBoxLayout()
        rot = QLabel("Outras opções encontradas")
        rot.setStyleSheet("font-weight: 700;")
        linha_busca.addWidget(rot)
        linha_busca.addStretch(1)
        self.botao_buscar = QPushButton("Procurar com o que digitei")
        self.botao_buscar.clicked.connect(self._buscar)
        linha_busca.addWidget(self.botao_buscar)

        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        botoes.button(QDialogButtonBox.StandardButton.Ok).setText("Usar estes dados")
        botoes.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        botoes.accepted.connect(self._aceitar)
        botoes.rejected.connect(self.reject)

        caixa = QVBoxLayout(self)
        caixa.setSpacing(12)
        caixa.addLayout(topo)
        caixa.addLayout(linha_busca)
        caixa.addWidget(self.lista)
        caixa.addWidget(botoes)
        self._mostrar_capa(item.get("capa"))
        self._sugestao_base = sug

    def _mostrar_capa(self, dados: bytes | None):
        pm = pixmap_de_bytes(dados, 150)
        if pm is None:
            pm = capa_gerada(self.campos["album"].text(), self.campos["artista"].text(), 150)
        self.capa.setPixmap(pm)

    def _preencher_opcoes(self, opcoes):
        self.lista.clear()
        self._opcoes = list(opcoes)
        for s in self._opcoes:
            origem = {"arquivo": " · do nome do arquivo"}.get(s.origem, "")
            origem = origem or {"youtube": " · YouTube Music", "musicbrainz": " · MusicBrainz"}.get(s.fonte, "")
            QListWidgetItem(f"{s.rotulo()}{origem}", self.lista)
        if not self._opcoes:
            vazio = QListWidgetItem("Nenhuma opção. Digite os dados acima ou clique em “Procurar com o que digitei”.")
            vazio.setFlags(Qt.ItemFlag.NoItemFlags)
            self.lista.addItem(vazio)

    def _escolheu_opcao(self, linha: int):
        if not (0 <= linha < len(self._opcoes)):
            return
        s = self._opcoes[linha]
        self._sugestao_base = s
        for chave in ("titulo", "artista", "album", "ano", "faixa"):
            self.campos[chave].setText(getattr(s, chave))
        self._mostrar_capa(None)
        if s.origem == "internet":
            t = Tarefa(_completar_e_capa, s, com_progresso=False)
            t.pronto.connect(lambda r, s=s: self._capa_chegou(s, r))
            t.finished.connect(t.deleteLater)
            self._t_capa = t
            t.start()

    def _capa_chegou(self, s, r):
        if s is not self._sugestao_base or not isinstance(r, tuple):
            return
        completa, dados = r
        for chave in ("ano", "faixa"):  # o YouTube Music só diz ano e nº da faixa abrindo o álbum
            if not self.campos[chave].text().strip() and getattr(completa, chave):
                self.campos[chave].setText(getattr(completa, chave))
        if isinstance(dados, bytes):
            self._mostrar_capa(dados)

    def _buscar(self):
        info = self.item["info"]
        falso = etiquetas.InfoLocal(caminho=info.caminho, titulo=self.campos["titulo"].text(),
                                    artista=self.campos["artista"].text(), duracao=info.duracao)
        self.botao_buscar.setEnabled(False)
        self.botao_buscar.setText("Procurando…")
        self.busca = Tarefa(idf.identificar, falso, com_progresso=False)
        self.busca.pronto.connect(self._busca_pronta)
        self.busca.start()

    def _busca_pronta(self, res):
        self.botao_buscar.setEnabled(True)
        self.botao_buscar.setText("Procurar com o que digitei")
        if isinstance(res, idf.Resultado):
            self._preencher_opcoes([o for o in res.opcoes if o.origem == "internet"] or res.opcoes)

    def _aceitar(self):
        t = self.campos["titulo"].text().strip()
        a = self.campos["artista"].text().strip()
        if not t or not a:
            QMessageBox.information(self, "Corrigir música", "Preencha pelo menos o título e o artista.")
            return
        base = self._sugestao_base
        mesmos_ids = base.origem == "internet" and \
            idf.normalizar(base.album) == idf.normalizar(self.campos["album"].text())
        self.escolha = idf.Sugestao(
            titulo=t, artista=a, album=self.campos["album"].text().strip(),
            ano=self.campos["ano"].text().strip()[:4], faixa=self.campos["faixa"].text().strip(),
            id_grupo=base.id_grupo if mesmos_ids else "", id_lancamento=base.id_lancamento if mesmos_ids else "",
            nota=1.0, origem="internet" if mesmos_ids else "manual",
            fonte=base.fonte if mesmos_ids else "", id_album_yt=base.id_album_yt if mesmos_ids else "",
            capa_url=base.capa_url if mesmos_ids else "",
            artista_album=base.artista_album if mesmos_ids and
            idf.normalizar(base.artista) == idf.normalizar(a) else "")
        self.accept()

    def done(self, r):
        for t in (self.busca, getattr(self, "_t_capa", None)):
            if t is not None and t.isRunning():
                t.wait(15000)
        super().done(r)


# ====================================================================== aba arrumar

class AbaArrumar(QWidget):
    arrumou = pyqtSignal()
    status = pyqtSignal(str)

    def __init__(self, janela: "Janela"):
        super().__init__()
        self.janela = janela
        self.prefs = janela.prefs
        self.raiz: Path | None = None
        self.itens: list[dict] = []
        self.procurador: Procurador | None = None
        self.tarefa: Tarefa | None = None
        self.filtro = "todas"

        # --- linha da pasta
        self.botao_pasta = QPushButton("📁  Escolher pasta")
        self.botao_pasta.clicked.connect(self.escolher_pasta)
        self.rotulo_pasta = QLabel("")
        self.rotulo_pasta.setObjectName("suave")
        self.botao_de_novo = QPushButton("↻  Procurar de novo")
        self.botao_de_novo.clicked.connect(lambda: self.abrir(self.raiz) if self.raiz else None)
        self.botao_de_novo.hide()
        linha_pasta = QHBoxLayout()
        linha_pasta.addWidget(self.botao_pasta)
        linha_pasta.addWidget(self.rotulo_pasta, 1)
        linha_pasta.addWidget(self.botao_de_novo)

        # --- tela vazia
        vazio = QWidget()
        cv = QVBoxLayout(vazio)
        cv.addStretch(1)
        self.disco_vazio = DiscoGirando(170)
        cv.addWidget(self.disco_vazio, 0, Qt.AlignmentFlag.AlignHCenter)
        cv.addSpacing(18)
        t1 = QLabel("Arraste a pasta das suas músicas pra cá")
        t1.setObjectName("titulo")
        t1.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t2 = QLabel("O lily.vinyl descobre o nome certo, o artista, o álbum e a capa de cada música.\n"
                    "Você vê o antes e depois e só muda o que marcar. Dá pra desfazer tudo.")
        t2.setObjectName("subtitulo")
        t2.setAlignment(Qt.AlignmentFlag.AlignCenter)
        b = QPushButton("Escolher pasta")
        b.setObjectName("principal")
        b.clicked.connect(self.escolher_pasta)
        cv.addWidget(t1)
        cv.addWidget(t2)
        cv.addSpacing(10)
        cv.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
        cv.addStretch(2)

        # --- lista
        lista = QWidget()
        cl = QVBoxLayout(lista)
        cl.setContentsMargins(0, 0, 0, 0)
        linha_status = QHBoxLayout()
        self.disco_status = DiscoGirando(38)
        self.rotulo_status = QLabel("")
        self.rotulo_status.setStyleSheet("font-weight: 600;")
        linha_status.addWidget(self.disco_status)
        linha_status.addWidget(self.rotulo_status, 1)
        self.chips = {}
        for chave in ("todas", idf.CERTEZA, idf.CONFERIR, idf.NAO_ACHOU):
            c = QPushButton()
            c.setObjectName("chip")
            c.setCheckable(True)
            c.setCursor(Qt.CursorShape.PointingHandCursor)
            c.clicked.connect(lambda _=False, k=chave: self._filtrar(k))
            self.chips[chave] = c
            linha_status.addWidget(c)
        self.chips["todas"].setChecked(True)

        linha_sel = QHBoxLayout()
        self.selecionar_tudo = QCheckBox("Selecionar tudo")
        self.selecionar_tudo.setObjectName("selecionarTudo")
        self.selecionar_tudo.setTristate(False)
        self.selecionar_tudo.clicked.connect(self._marcar_tudo)
        dica = QLabel("Dois cliques numa música pra corrigir · as amarelas pedem uma conferida")
        dica.setObjectName("suave")
        linha_sel.addWidget(self.selecionar_tudo)
        linha_sel.addStretch(1)
        linha_sel.addWidget(dica)

        self.arvore = QTreeWidget()
        self.arvore.setColumnCount(4)
        self.arvore.setHeaderLabels(["", "Agora", "Vai ficar", "Situação"])
        self.arvore.setRootIsDecorated(False)
        self.arvore.setUniformRowHeights(True)
        self.arvore.setIconSize(QSize(42, 42))
        self.arvore.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        cab = self.arvore.header()
        cab.setStretchLastSection(False)
        cab.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        cab.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        cab.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        cab.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.arvore.setColumnWidth(0, 82)
        self.arvore.setColumnWidth(3, 150)
        self.arvore.setItemDelegate(FundoDelegate(self.arvore))
        self.arvore.itemChanged.connect(self._item_mudou)
        self.arvore.itemDoubleClicked.connect(lambda l, _c: self.editar(l))

        cl.addLayout(linha_status)
        cl.addLayout(linha_sel)
        cl.addWidget(self.arvore, 1)

        self.pilha = QStackedWidget()
        self.pilha.addWidget(vazio)
        self.pilha.addWidget(lista)

        # --- rodapé
        self.padrao = QComboBox()
        for k, t in org.PADROES.items():
            self.padrao.addItem(t, k)
        self.padrao.setCurrentIndex(max(0, self.padrao.findData(self.prefs.get("padrao"))))
        self.padrao.currentIndexChanged.connect(self._padrao_mudou)
        self.gravar_info = QCheckBox("Colocar capa e informações dentro das músicas")
        self.gravar_info.setChecked(bool(self.prefs.get("gravar_info", True)))
        self.gravar_info.toggled.connect(self._gravar_mudou)
        self.botao_desfazer = QPushButton("↶  Desfazer última arrumação")
        self.botao_desfazer.clicked.connect(self.desfazer)
        self.botao = QPushButton("Arrumar agora?")
        self.botao.setObjectName("principal")
        self.botao.setCursor(Qt.CursorShape.PointingHandCursor)
        self.botao.clicked.connect(self.arrumar)

        rodape = QHBoxLayout()
        rot = QLabel("Nome novo:")
        rot.setObjectName("suave")
        rodape.addWidget(rot)
        rodape.addWidget(self.padrao)
        rodape.addSpacing(10)
        rodape.addWidget(self.gravar_info)
        rodape.addStretch(1)
        rodape.addWidget(self.botao_desfazer)
        rodape.addWidget(self.botao)

        caixa = QVBoxLayout(self)
        caixa.setContentsMargins(16, 14, 16, 14)
        caixa.setSpacing(10)
        caixa.addLayout(linha_pasta)
        caixa.addWidget(self.pilha, 1)
        caixa.addLayout(rodape)
        self._atualizar_rodape()
        self.disco_vazio.girar(True, 18)  # gira devagarinho, só pra dar vida à tela vazia

    # ---------------------------------------------------------- cores
    def aplicar_cores(self, c: dict):
        for d in (self.disco_vazio, self.disco_status):
            d.definir_cores(c["destaque"], c["disco"])
        self._cores = c
        for i in range(len(self.itens)):
            self._pintar_linha(i)

    # ---------------------------------------------------------- pasta
    def escolher_pasta(self):
        inicio = str(self.raiz or Path(self.prefs.get("pasta") or Path.home() / "Music"))
        pasta = QFileDialog.getExistingDirectory(self, "Escolha a pasta das suas músicas", inicio)
        if pasta:
            self.abrir(Path(pasta))

    def abrir(self, pasta: Path):
        if self.ocupado():
            return
        self.raiz = pasta
        self.prefs["pasta"] = str(pasta)
        self.rotulo_pasta.setText(str(pasta))
        self.botao_de_novo.show()
        self.itens = []
        self.arvore.clear()
        self.pilha.setCurrentIndex(1)
        self.rotulo_status.setText("Lendo a pasta…")
        self.disco_status.girar(True)
        self.procurador = Procurador(pasta)
        self.procurador.listadas.connect(self._listadas)
        self.procurador.achada.connect(self._achada)
        self.procurador.terminou.connect(self._terminou)
        self.procurador.start()
        self._atualizar_rodape()
        self.janela.pasta_mudou(pasta)

    def ocupado(self) -> bool:
        return any(t is not None and t.isRunning() for t in (self.procurador, self.tarefa))

    def parar(self):
        if self.procurador and self.procurador.isRunning():
            self.procurador.parar = True
            self.procurador.wait(25000)

    # ---------------------------------------------------------- resultados
    def _listadas(self, infos: list):
        self.arvore.blockSignals(True)
        for info in infos:
            item = {"info": info, "res": None, "escolha": None, "capa": None, "situacao": PROCURANDO,
                    "marcado": False, "destino": info.caminho}
            self.itens.append(item)
            linha = QTreeWidgetItem(self.arvore)
            linha.setData(0, Qt.ItemDataRole.UserRole, len(self.itens) - 1)
            linha.setText(1, info.caminho.name)
            linha.setToolTip(1, str(info.caminho))
            self._pintar_linha(len(self.itens) - 1, linha)
        self.arvore.blockSignals(False)
        if not infos:
            self.rotulo_status.setText("Não achei músicas nesta pasta (mp3, flac, ogg, opus, m4a, wav…).")
        self._contar()

    def _achada(self, i: int, res: idf.Resultado, capa):
        item = self.itens[i]
        item["res"] = res
        item["escolha"] = res.escolhida
        if capa:
            item["capa"] = capa
        elif res.escolhida and item["info"].tem_capa:
            item["capa"] = etiquetas.ler_capa(item["info"].caminho)
        item["situacao"] = res.situacao
        item["marcado"] = res.situacao == idf.CERTEZA
        self._calcular_destino(i)
        if res.situacao == idf.MANTER:
            item["destino"] = item["info"].caminho  # fica como está
        elif self._ja_arrumada(item):
            item["situacao"] = self._pronta(item)
            item["marcado"] = False
        self._pintar_linha(i)
        feitos = sum(1 for x in self.itens if x["situacao"] != PROCURANDO)
        self.rotulo_status.setText(f"Procurando {feitos} de {len(self.itens)}: {item['info'].caminho.name}")
        self._contar()

    def _terminou(self):
        self.disco_status.girar(False)
        self._contar()
        n = len(self.itens)
        if n:
            certeza = sum(1 for x in self.itens if x["situacao"] in (idf.CERTEZA, MANUAL))
            prontas = sum(1 for x in self.itens if x["situacao"] in PRONTAS)
            partes = []
            if certeza:
                partes.append(f"{certeza} pra arrumar")
            if prontas:
                partes.append(f"{prontas} já estão certas" if prontas > 1 else "1 já está certa")
            conferir = sum(1 for x in self.itens if x["situacao"] in OLHAR)
            if conferir:
                partes.append(f"{conferir} pra você olhar")
            texto = f"Pronto! {n} música{'s' if n > 1 else ''}: " + ", ".join(partes)
            self.rotulo_status.setText(texto + ".")
        self._atualizar_rodape()

    @staticmethod
    def _pronta(item: dict) -> str:
        """Como chamar uma música que já está certa: confirmada no vídeo ou já arrumada."""
        return VIDEO_OK if item["res"] is not None and item["res"].situacao == idf.VIDEO else JA_ARRUMADA

    def _ja_arrumada(self, item: dict) -> bool:
        s, info = item["escolha"], item["info"]
        if s is None or item["destino"] != info.caminho:
            return False
        if not self.gravar_info.isChecked() or info.caminho.suffix.lower() not in etiquetas.GRAVAVEIS:
            return True
        return (info.titulo == s.titulo and info.artista == s.artista
                and (info.album == s.album or not s.album)
                and (info.ano == s.ano or not s.ano or not info.album)
                and (info.tem_capa or not item["capa"]))

    def _calcular_destino(self, i: int):
        item = self.itens[i]
        s = item["escolha"]
        if s is None or self.raiz is None:
            item["destino"] = item["info"].caminho
            return
        artista = nome_artista_arquivo(s, self.padrao.currentData())
        origem = item["info"].caminho
        destino = org.caminho_novo(self.raiz, origem, artista, s.titulo, s.album, s.faixa, self.padrao.currentData())
        jeito_completo = f"{s.artista} - {s.titulo}"  # o nome atual já é 'todos os artistas - título'?
        if destino.parent == origem.parent and idf.solto(origem.stem) in (idf.solto(destino.stem),
                                                                          idf.solto(jeito_completo)):
            destino = origem  # só mudaria vírgula, '_' ou maiúscula: deixa o nome como está
        item["destino"] = destino

    def _icone(self, item: dict) -> QIcon:
        pm = pixmap_de_bytes(item["capa"], 42)
        if pm is None:
            s = item["escolha"]
            if s is None:
                pm = QPixmap(42, 42)
                pm.fill(Qt.GlobalColor.transparent)
                p = QPainter(pm)
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                p.setPen(QPen(QColor(getattr(self, "_cores", {}).get("borda", "#888")), 1.5, Qt.PenStyle.DashLine))
                p.drawRoundedRect(2, 2, 38, 38, 5, 5)
                p.setPen(QColor(getattr(self, "_cores", {}).get("suave", "#888")))
                p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "♪")
                p.end()
            else:
                pm = capa_gerada(s.album, s.artista, 42)
        return QIcon(pm)

    def _linha(self, i: int) -> QTreeWidgetItem | None:
        return self.arvore.topLevelItem(i)

    def _pintar_linha(self, i: int, linha: QTreeWidgetItem | None = None):
        linha = linha or self._linha(i)
        if linha is None:
            return
        item = self.itens[i]
        c = getattr(self, "_cores", temas.PALETAS["escuro"])
        sit = item["situacao"]
        self.arvore.blockSignals(True)
        linha.setIcon(0, self._icone(item))
        pode = sit not in (PROCURANDO, idf.NAO_ACHOU) + PRONTAS
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if pode:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        linha.setFlags(flags)
        linha.setCheckState(0, Qt.CheckState.Checked if item["marcado"] and pode else Qt.CheckState.Unchecked)
        if item["escolha"] is not None and self.raiz is not None:
            destino = item["destino"]
            try:
                rel = destino.relative_to(self.raiz)
            except ValueError:
                rel = destino.name
            linha.setText(2, str(rel))
            linha.setToolTip(2, f"{item['escolha'].rotulo()}\n{destino}")
        else:
            linha.setText(2, "—" if sit != PROCURANDO else "…")
            linha.setToolTip(2, "")
        texto = TEXTO_SITUACAO[sit]
        linha.setText(3, texto)
        motivo = item["res"].motivo if item["res"] else ""
        if sit == VIDEO_OK:
            canal = item["escolha"].canal if item["escolha"] else ""
            motivo = ("Não está no catálogo de músicas do YouTube Music, mas o vídeo"
                      + (f" (canal {canal})" if canal else "") + " confirma o artista e o nome. Nada a mudar.")
        linha.setToolTip(3, motivo or texto)
        cor_sit = {idf.CERTEZA: c["sucesso"], MANUAL: c["sucesso"], JA_ARRUMADA: c["suave"], idf.MANTER: c["suave"],
                   VIDEO_OK: c["suave"], idf.CONFERIR: c["conferir_texto"], idf.VIDEO: c["conferir_texto"],
                   idf.NAO_ACHOU: c["perigo"]}.get(sit, c["suave"])
        linha.setForeground(3, QColor(cor_sit))
        linha.setForeground(2, QColor(c["destaque"] if pode else c["suave"]))
        fundo = QColor(c["conferir"]) if sit in (idf.CONFERIR, idf.VIDEO) else QColor(0, 0, 0, 0)
        for col in range(4):
            linha.setBackground(col, fundo)
        linha.setHidden(not self._passa_filtro(sit))
        self.arvore.blockSignals(False)

    def _passa_filtro(self, sit: str) -> bool:
        if self.filtro == "todas":
            return True
        if self.filtro == idf.CERTEZA:
            return sit in (idf.CERTEZA, MANUAL) + PRONTAS
        if self.filtro == idf.CONFERIR:
            return sit in (idf.CONFERIR, idf.VIDEO)
        return sit == self.filtro

    def _filtrar(self, chave: str):
        self.filtro = chave
        for k, c in self.chips.items():
            c.setChecked(k == chave)
        for i in range(len(self.itens)):
            linha = self._linha(i)
            if linha:
                linha.setHidden(not self._passa_filtro(self.itens[i]["situacao"]))
        self._atualizar_rodape()

    def _contar(self):
        n = {k: 0 for k in self.chips}
        for x in self.itens:
            s = x["situacao"]
            n["todas"] += 1
            if s in (idf.CERTEZA, MANUAL) + PRONTAS:
                n[idf.CERTEZA] += 1
            elif s == idf.VIDEO:
                n[idf.CONFERIR] += 1
            elif s in n:
                n[s] += 1
        self.chips["todas"].setText(f"Todas · {n['todas']}")
        self.chips[idf.CERTEZA].setText(f"✓ Achei · {n[idf.CERTEZA]}")
        self.chips[idf.CONFERIR].setText(f"⚠ Conferir · {n[idf.CONFERIR]}")
        self.chips[idf.NAO_ACHOU].setText(f"✕ Não achei · {n[idf.NAO_ACHOU]}")
        self._atualizar_rodape()

    # ---------------------------------------------------------- seleção
    def _item_mudou(self, linha: QTreeWidgetItem, coluna: int):
        if coluna == 0:
            i = linha.data(0, Qt.ItemDataRole.UserRole)
            self.itens[i]["marcado"] = linha.checkState(0) == Qt.CheckState.Checked
            self._atualizar_rodape()

    def _visiveis_marcaveis(self):
        for i, x in enumerate(self.itens):
            linha = self._linha(i)
            if linha and not linha.isHidden() and linha.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                yield i, linha

    def _marcar_tudo(self, sim: bool):
        self.arvore.blockSignals(True)
        for i, linha in self._visiveis_marcaveis():
            self.itens[i]["marcado"] = sim
            linha.setCheckState(0, Qt.CheckState.Checked if sim else Qt.CheckState.Unchecked)
        self.arvore.blockSignals(False)
        self._atualizar_rodape()

    def marcados(self) -> list[int]:
        return [i for i, x in enumerate(self.itens)
                if x["marcado"] and x["escolha"] is not None and x["situacao"] not in (PROCURANDO,) + PRONTAS]

    def _atualizar_rodape(self):
        n = len(self.marcados())
        visiveis = list(self._visiveis_marcaveis())
        self.selecionar_tudo.blockSignals(True)
        self.selecionar_tudo.setChecked(bool(visiveis) and all(self.itens[i]["marcado"] for i, _ in visiveis))
        self.selecionar_tudo.setEnabled(bool(visiveis))
        self.selecionar_tudo.blockSignals(False)
        ocupado = self.ocupado()
        self.botao.setText(f"Arrumar {n} música{'s' if n != 1 else ''} agora?" if n else "Arrumar agora?")
        self.botao.setEnabled(bool(n) and not ocupado)
        self.botao_desfazer.setEnabled(org.ultima_arrumacao() is not None and not ocupado)
        self.botao_pasta.setEnabled(not (self.tarefa and self.tarefa.isRunning()))

    def _padrao_mudou(self):
        self.prefs["padrao"] = self.padrao.currentData()
        self._recalcular()

    def _gravar_mudou(self, sim: bool):
        self.prefs["gravar_info"] = sim
        self._recalcular()

    def _recalcular(self):
        for i, item in enumerate(self.itens):
            if item["situacao"] in (PROCURANDO, idf.MANTER):
                continue
            self._calcular_destino(i)
            pronta = item["situacao"] in (JA_ARRUMADA, VIDEO_OK)
            if pronta and not self._ja_arrumada(item):
                item["situacao"] = item["res"].situacao if item["res"] else idf.CERTEZA
            elif not pronta and self._ja_arrumada(item):
                item["situacao"], item["marcado"] = self._pronta(item), False
            self._pintar_linha(i)
        self._contar()

    # ---------------------------------------------------------- corrigir
    def editar(self, linha: QTreeWidgetItem):
        i = linha.data(0, Qt.ItemDataRole.UserRole)
        item = self.itens[i]
        if item["situacao"] == PROCURANDO or self.ocupado() and self.tarefa and self.tarefa.isRunning():
            return
        d = DialogoEditar(self, item)
        if d.exec() != QDialog.DialogCode.Accepted or d.escolha is None:
            return
        s = d.escolha
        item["escolha"] = s
        item["situacao"] = MANUAL
        item["marcado"] = True
        if s.origem != "internet":
            item["capa"] = etiquetas.ler_capa(item["info"].caminho) if item["info"].tem_capa else None
        self._calcular_destino(i)
        self._pintar_linha(i)
        self._contar()
        if s.origem == "internet":
            t = Tarefa(_capa_internet, s, com_progresso=False)
            t.pronto.connect(lambda dados, i=i, s=s: self._capa_manual(i, s, dados))
            t.finished.connect(t.deleteLater)
            self._t_capa = t
            t.start()

    def _capa_manual(self, i: int, s, dados):
        if i < len(self.itens) and self.itens[i]["escolha"] is s:
            self.itens[i]["capa"] = dados if isinstance(dados, bytes) else None
            self._pintar_linha(i)

    # ---------------------------------------------------------- arrumar / desfazer
    def arrumar(self):
        indices = self.marcados()
        if not indices or self.raiz is None:
            return
        n = len(indices)
        gravar = self.gravar_info.isChecked()
        texto = (f"Vou arrumar <b>{n} música{'s' if n > 1 else ''}</b>: trocar o nome"
                 + (", colocar a capa e as informações dentro delas" if gravar else "")
                 + ".<br><br>Nenhuma música é apagada. Se não gostar, é só clicar em "
                   "<b>Desfazer última arrumação</b>.")
        caixa = QMessageBox(QMessageBox.Icon.Question, NOME, texto, parent=self)
        sim = caixa.addButton("Arrumar", QMessageBox.ButtonRole.AcceptRole)
        caixa.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
        caixa.exec()
        if caixa.clickedButton() is not sim:
            return
        planos = []
        for i in indices:
            item = self.itens[i]
            s = item["escolha"]
            campos = {"title": s.titulo, "artist": s.artista}
            if s.album:
                campos["albumartist"] = s.artista_album or s.artista
            if s.album:
                campos["album"] = s.album
            if s.ano:
                campos["date"] = s.ano
            if s.faixa:
                campos["tracknumber"] = s.faixa
            planos.append(org.Plano(item["info"].caminho, item["destino"], campos, item["capa"]))
        org.resolver_conflitos(planos)
        self._rodar(org.aplicar, planos, self.raiz, gravar, titulo="Arrumando")

    def desfazer(self):
        ultima = org.ultima_arrumacao()
        if not ultima:
            return
        n = len(ultima.get("itens", []))
        r = QMessageBox.question(self, NOME,
                                 f"Voltar a arrumação de {ultima.get('data', '')} "
                                 f"({n} música{'s' if n != 1 else ''}) pro jeito que estava antes?")
        if r != QMessageBox.StandardButton.Yes:
            return
        self._rodar(org.desfazer, titulo="Desfazendo")

    def _rodar(self, funcao, *args, titulo: str):
        self.parar()
        self.tarefa = Tarefa(funcao, *args)
        self.tarefa.progresso.connect(
            lambda a, b, nome: self.rotulo_status.setText(f"{titulo} {min(a + 1, b)} de {b}: {nome}" if nome else f"{titulo}…"))
        self.tarefa.pronto.connect(lambda r: self._rodou(r, titulo))
        self.disco_status.girar(True, 320)
        self.pilha.setCurrentIndex(1)
        self.tarefa.start()
        self._atualizar_rodape()

    def _rodou(self, r, titulo: str):
        self.disco_status.girar(False)
        if isinstance(r, Exception):
            QMessageBox.warning(self, NOME, f"Algo deu errado: {r}")
            self._atualizar_rodape()
            return
        feitos, erros = r
        acao = "arrumada" if titulo == "Arrumando" else "voltou ao que era"
        acao_pl = "arrumadas" if titulo == "Arrumando" else "voltaram ao que eram"
        msg = f"{feitos} música {acao}." if feitos == 1 else f"{feitos} músicas {acao_pl}."
        if erros:
            msg += f"\n\nNão deu pra mexer em {len(erros)}:\n• " + "\n• ".join(erros[:8])
            if len(erros) > 8:
                msg += f"\n… e mais {len(erros) - 8}"
            QMessageBox.warning(self, NOME, msg)
        linha = msg.split("\n")[0]
        if titulo == "Arrumando" and feitos > 0:
            linha += " Se ajudou, me paga um café →"
        self.status.emit(linha)
        self.tarefa = None
        if self.raiz:
            self.abrir(self.raiz)
        self.arrumou.emit()


# ====================================================================== aba biblioteca

class AbaBiblioteca(QWidget):
    def __init__(self, janela: "Janela"):
        super().__init__()
        self.janela = janela
        self.prefs = janela.prefs
        self.raiz: Path | None = None
        self.carregador: CarregaBiblioteca | None = None
        self.album: Album | None = None
        self.faixa_atual = -1
        self.album_tocando: Album | None = None
        self.previa = (0, 0)        # (início, fim) da prévia da faixa atual, em ms
        self._posicionar = False    # falta pular pro começo da prévia (assim que a música carregar)

        # --- estante
        pag_estante = QWidget()
        ce = QVBoxLayout(pag_estante)
        ce.setContentsMargins(16, 14, 16, 0)
        topo = QHBoxLayout()
        self.busca = QLineEdit()
        self.busca.setPlaceholderText("🔎  Procurar álbum, artista ou música")
        self.busca.setClearButtonEnabled(True)
        self.busca.setMinimumWidth(320)
        self.busca.setMaximumWidth(420)
        self.busca.textChanged.connect(self._filtrar)
        topo.addWidget(self.busca)
        self.chip_album = QPushButton("Por álbum")
        self.chip_artista = QPushButton("Por artista")
        for c, k in ((self.chip_album, "album"), (self.chip_artista, "artista")):
            c.setObjectName("chip")
            c.setCheckable(True)
            c.setCursor(Qt.CursorShape.PointingHandCursor)
            c.clicked.connect(lambda _=False, k=k: self._agrupar(k))
            topo.addWidget(c)
        self._marcar_chips()
        topo.addStretch(1)
        self.contagem = QLabel("")
        self.contagem.setObjectName("suave")
        topo.addWidget(self.contagem)
        self.estante = Estante()
        self.estante.albumEscolhido.connect(self.abrir_album)
        self.estante.definir_mensagem("Escolha a pasta das suas músicas na aba Arrumar\n"
                                      "e a coleção aparece aqui, numa estante de discos.")
        rolagem = QScrollArea()
        rolagem.setWidgetResizable(True)
        rolagem.setFrameShape(QFrame.Shape.NoFrame)
        rolagem.setWidget(self.estante)
        rolagem.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rolagem.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        ce.addLayout(topo)
        ce.addWidget(rolagem, 1)

        # --- álbum aberto (vitrola)
        pag_album = QWidget()
        ca = QVBoxLayout(pag_album)
        ca.setContentsMargins(16, 10, 16, 14)
        voltar = QPushButton("←  Voltar pra estante")
        voltar.setObjectName("link")
        voltar.setCursor(Qt.CursorShape.PointingHandCursor)
        voltar.clicked.connect(lambda: self.pilha.setCurrentIndex(0))
        linha_voltar = QHBoxLayout()
        linha_voltar.addWidget(voltar)
        linha_voltar.addStretch(1)
        ca.addLayout(linha_voltar)

        corpo = QHBoxLayout()
        corpo.setSpacing(22)
        self.vitrola = Vitrola()
        self.vitrola.cliqueNoDisco.connect(self.tocar_pausar)
        corpo.addWidget(self.vitrola, 5)

        direita = QVBoxLayout()
        self.titulo_album = QLabel("")
        self.titulo_album.setObjectName("tituloAlbum")
        self.titulo_album.setWordWrap(True)
        self.artista_album = QLabel("")
        self.artista_album.setObjectName("artistaAlbum")
        self.info_album = QLabel("")
        self.info_album.setObjectName("suave")
        self.faixas = QListWidget()
        self.faixas.itemDoubleClicked.connect(lambda it: self.tocar(self.faixas.row(it)))
        direita.addWidget(self.titulo_album)
        direita.addWidget(self.artista_album)
        direita.addWidget(self.info_album)
        direita.addSpacing(6)
        direita.addWidget(self.faixas, 1)

        self.tocando = QLabel("Dê dois cliques numa faixa ou clique no disco pra ouvir uma prévia de 20 s")
        self.tocando.setObjectName("tocando")
        self.tocando.setWordWrap(True)
        controles = QHBoxLayout()
        self.b_ant = QPushButton("⏮")
        self.b_toca = QPushButton("▶")
        self.b_prox = QPushButton("⏭")
        self.b_toca.setObjectName("redondo")
        for b in (self.b_ant, self.b_prox):
            b.setObjectName("icone")
        for b in (self.b_ant, self.b_toca, self.b_prox):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_ant.clicked.connect(lambda: self.pular(-1))
        self.b_prox.clicked.connect(lambda: self.pular(1))
        self.b_toca.clicked.connect(self.tocar_pausar)
        self.posicao = QSlider(Qt.Orientation.Horizontal)
        self.posicao.setRange(0, 0)
        self.posicao.sliderMoved.connect(self._mover)
        self.t_atual = QLabel("0:00")
        self.t_total = QLabel("0:00")
        for t in (self.t_atual, self.t_total):
            t.setObjectName("suave")
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(int(self.prefs.get("volume", 70)))
        self.volume.setFixedWidth(90)
        self.volume.valueChanged.connect(self._volume)
        controles.addWidget(self.b_ant)
        controles.addWidget(self.b_toca)
        controles.addWidget(self.b_prox)
        controles.addSpacing(8)
        controles.addWidget(self.t_atual)
        controles.addWidget(self.posicao, 1)
        controles.addWidget(self.t_total)
        controles.addSpacing(8)
        vol = QLabel("🔊")
        vol.setObjectName("suave")
        controles.addWidget(vol)
        controles.addWidget(self.volume)
        abrir = QPushButton("Abrir pasta")
        abrir.clicked.connect(self._abrir_pasta)
        linha_abrir = QHBoxLayout()
        linha_abrir.addWidget(self.tocando, 1)
        linha_abrir.addWidget(abrir)
        direita.addLayout(linha_abrir)
        direita.addLayout(controles)
        corpo.addLayout(direita, 4)
        ca.addLayout(corpo, 1)

        self.pilha = QStackedWidget()
        self.pilha.addWidget(pag_estante)
        self.pilha.addWidget(pag_album)
        caixa = QVBoxLayout(self)
        caixa.setContentsMargins(0, 0, 0, 0)
        caixa.addWidget(self.pilha)

        # --- som
        self.player = None
        if TEM_AUDIO:
            self.saida = QAudioOutput(self)
            self.saida.setVolume(self.volume.value() / 100)
            self.player = QMediaPlayer(self)
            self.player.setAudioOutput(self.saida)
            self.player.positionChanged.connect(self._posicao)
            self.player.durationChanged.connect(self._duracao)
            self.player.playbackStateChanged.connect(self._estado)
            self.player.mediaStatusChanged.connect(self._status_midia)
            self.player.errorOccurred.connect(lambda _e, msg: self.tocando.setText(f"Não consegui tocar: {msg}"))
        else:
            self.tocando.setText("Este computador não tem o módulo de áudio do Qt: a vitrola fica só de enfeite.")

    def aplicar_cores(self, c: dict):
        self.estante.definir_cores(c)
        self.vitrola.definir_cores(c)

    # ---------------------------------------------------------- carregar
    def carregar(self, raiz: Path | None):
        if raiz is None:
            return
        self.raiz = raiz
        if self.carregador and self.carregador.isRunning():
            self._pendente = True
            return
        self._pendente = False
        self.estante.definir_albuns([])
        self.estante.definir_mensagem("Montando a estante…")
        self.contagem.setText("")
        self.carregador = CarregaBiblioteca(raiz, self.prefs.get("agrupar", "album"))
        self.carregador.pronto.connect(self._carregou)
        self.carregador.start()

    def _carregou(self, grupos: list):
        if getattr(self, "_pendente", False):
            self.carregar(self.raiz)
            return
        albuns = []
        for g in grupos:
            capa = QPixmap.fromImage(g["capa"]) if g["capa"] is not None else None
            albuns.append(Album(g["titulo"], g["artista"], g["ano"], g["faixas"], capa))
        self.estante.definir_mensagem("Nenhuma música nesta pasta.")
        self.estante.definir_albuns(albuns)
        self._filtrar(self.busca.text())

    def _filtrar(self, texto: str):
        self.estante.filtrar(texto)
        n = self.estante.quantidade()
        nome = "artista" if self.prefs.get("agrupar") == "artista" else "álbum"
        plural = "artistas" if nome == "artista" else "álbuns"
        self.contagem.setText(f"{n} {nome if n == 1 else plural}")

    def _marcar_chips(self):
        a = self.prefs.get("agrupar", "album")
        self.chip_album.setChecked(a == "album")
        self.chip_artista.setChecked(a == "artista")

    def _agrupar(self, k: str):
        self.prefs["agrupar"] = k
        self._marcar_chips()
        self.carregar(self.raiz)

    # ---------------------------------------------------------- álbum
    def abrir_album(self, album: Album):
        self.album = album
        self.titulo_album.setText(album.titulo)
        self.artista_album.setText(album.artista)
        dur = sum(f.duracao for f in album.faixas)
        n = len(album.faixas)
        self.info_album.setText(" · ".join(x for x in (album.ano, f"{n} faixa{'s' if n != 1 else ''}",
                                                       f"{max(1, round(dur / 60))} min") if x))
        self.faixas.clear()
        for k, f in enumerate(album.faixas):
            nome = f.titulo or f.caminho.stem
            if self.prefs.get("agrupar") == "artista" and f.album:
                nome += f"  ·  {f.album}"
            it = QListWidgetItem(f"{k + 1:>2}.   {nome}")
            it.setData(Qt.ItemDataRole.UserRole, f.duracao)
            it.setToolTip(str(f.caminho))
            self.faixas.addItem(it)
        if self.album_tocando is album and self.faixa_atual >= 0:
            self.faixas.setCurrentRow(self.faixa_atual)
        else:
            capa = album.capa if album.capa is not None else capa_gerada(album.titulo, album.artista, 300)
            self.vitrola.definir_rotulo(capa)
        self.pilha.setCurrentIndex(1)

    def tocar(self, linha: int):
        if self.player is None or self.album is None or not (0 <= linha < len(self.album.faixas)):
            return
        self.album_tocando = self.album
        self.faixa_atual = linha
        f = self.album.faixas[linha]
        capa = self.album.capa if self.album.capa is not None else capa_gerada(self.album.titulo, self.album.artista, 300)
        self.vitrola.definir_rotulo(capa)
        self.previa, self._posicionar = (0, 0), True
        self.saida.setVolume(0)  # mudo até chegar no começo da prévia
        self.player.setSource(QUrl.fromLocalFile(str(f.caminho)))
        self.player.play()
        self.faixas.setCurrentRow(linha)
        self.tocando.setText(f"♪  {f.titulo or f.caminho.stem}" + (f"  —  {f.artista}" if f.artista else "")
                             + "   ·   prévia")
        self.tocando.setToolTip("O lily.vinyl toca só uma prévia de até 20 s, pra você reconhecer a música.\n"
                                "Pra ouvir inteira, use o lily.player.")

    def tocar_pausar(self):
        if self.player is None:
            return
        if self.album_tocando is not self.album or self.faixa_atual < 0:
            self.tocar(max(0, self.faixas.currentRow()))
            return
        estado = self.player.playbackState()
        if estado == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        elif estado == QMediaPlayer.PlaybackState.StoppedState:
            self.tocar(self.faixa_atual)  # a prévia acabou: ouve de novo
        else:
            self.player.play()

    def pular(self, passo: int):
        if self.album_tocando is None:
            self.tocar(0)
            return
        alvo = self.faixa_atual + passo
        if self.player and passo < 0 and self.player.position() - self.previa[0] > 3000:
            self.player.setPosition(self.previa[0])  # volta pro começo da prévia
            return
        if 0 <= alvo < len(self.album_tocando.faixas):
            album = self.album
            self.album = self.album_tocando
            self.tocar(alvo)
            if album is not self.album_tocando:
                self.album = album

    def parar(self):
        if self.player:
            self.player.stop()

    def _estado(self, estado):
        tocando = estado == QMediaPlayer.PlaybackState.PlayingState
        self.b_toca.setText("❚❚" if tocando else "▶")
        self.vitrola.definir_tocando(tocando)
        self.janela.mostrar_tocando(tocando)

    def _status_midia(self, status):
        # música mais curta que a prévia: acabou, para (não passa pra próxima sozinha)
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._fim_da_previa()

    def _duracao(self, d: int):
        if d <= 0:
            return
        self.previa = janela_previa(d)
        inicio, fim = self.previa
        self.posicao.setRange(0, fim - inicio)
        self.t_total.setText(tempo((fim - inicio) / 1000))
        if not inicio:
            self._posicionar = False  # música curta: toca do começo

    def _fim_da_previa(self):
        self._posicionar = False
        self.player.stop()  # o braço volta pro descanso
        self.vitrola.definir_progresso(0)
        self.posicao.setValue(0)
        self.t_atual.setText(tempo(0))

    def _posicao(self, ms: int):
        inicio, fim = self.previa
        if fim <= 0:
            return  # a música ainda está carregando
        if self._posicionar:
            # pula pro começo da prévia só com a música já tocando (enquanto ela carrega,
            # o player ignora o pulo) e repete até o pulo pegar
            if ms >= inicio - 1000:
                self._posicionar = False
            else:
                if (self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
                        and self.player.isSeekable()):
                    self.player.setPosition(inicio)
                return
        if self.player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
            return
        if ms >= fim:
            self._fim_da_previa()
            return
        rel = max(0, ms - inicio)
        if not self.posicao.isSliderDown():
            self.posicao.setValue(rel)
        self.t_atual.setText(tempo(rel / 1000))
        self.vitrola.definir_progresso(rel / (fim - inicio))
        # volume suave: sobe no começo e desce no fim da prévia
        fator = max(0.0, min(1.0, rel / SOBE_MS, (fim - ms) / DESCE_MS))
        self.saida.setVolume(self.volume.value() / 100 * fator)

    def _mover(self, ms: int):
        if self.player:
            self.player.setPosition(self.previa[0] + ms)

    def _volume(self, v: int):
        self.prefs["volume"] = v
        if self.player and self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.saida.setVolume(v / 100)

    def _abrir_pasta(self):
        if self.album and self.album.faixas:
            org.abrir_no_sistema(self.album.faixas[0].caminho.parent)


# ====================================================================== janela

class Janela(QMainWindow):
    def __init__(self, app: QApplication):
        super().__init__()
        self.app = app
        self.prefs = carregar_prefs()
        self._pasta_imagens = tempfile.TemporaryDirectory(prefix="lily-vinyl-")
        self.setWindowTitle(NOME)
        self.setAcceptDrops(True)
        largura, altura = self.prefs.get("tamanho", [1180, 780])
        self.resize(int(largura), int(altura))
        self.setMinimumSize(940, 640)

        # --- cabeçalho
        self.logo = DiscoGirando(46)
        titulo = QLabel(NOME)
        titulo.setObjectName("titulo")
        sub = QLabel("Sua pasta de músicas, arrumada como uma coleção de discos")
        sub.setObjectName("subtitulo")
        textos = QVBoxLayout()
        textos.setSpacing(0)
        textos.addWidget(titulo)
        textos.addWidget(sub)
        self.tema = QComboBox()
        for t, k in (("Tema do sistema", "sistema"), ("Claro", "claro"), ("Escuro", "escuro")):
            self.tema.addItem(t, k)
        self.tema.setCurrentIndex(max(0, self.tema.findData(self.prefs.get("tema"))))
        self.tema.currentIndexChanged.connect(self._trocar_tema)
        cab = QHBoxLayout()
        cab.setContentsMargins(18, 14, 18, 6)
        cab.addWidget(self.logo)
        cab.addSpacing(6)
        cab.addLayout(textos, 1)
        cab.addWidget(self.tema)

        self.abas = QTabWidget()
        self.arrumar = AbaArrumar(self)
        self.biblioteca = AbaBiblioteca(self)
        self.abas.addTab(self.arrumar, "Arrumar")
        self.abas.addTab(self.biblioteca, "Biblioteca")
        self.arrumar.arrumou.connect(lambda: self.biblioteca.carregar(self.arrumar.raiz))
        self.arrumar.status.connect(lambda t: self.statusBar().showMessage(t, 8000))

        # Link fixo e discreto de apoio, no canto da barra de status.
        apoio = QLabel(f'<a href="{URL_APOIO}">☕ Apoiar o Lily</a>')
        apoio.setObjectName("suave")
        apoio.setOpenExternalLinks(True)
        apoio.setToolTip("O Lily é grátis e feito por uma pessoa só")
        self.statusBar().addPermanentWidget(apoio)

        central = QWidget()
        caixa = QVBoxLayout(central)
        caixa.setContentsMargins(0, 0, 0, 0)
        caixa.addLayout(cab)
        corpo = QVBoxLayout()
        corpo.setContentsMargins(14, 4, 14, 14)
        corpo.addWidget(self.abas)
        caixa.addLayout(corpo, 1)
        self.setCentralWidget(central)

        self.aplicar_tema()
        try:
            self.app.styleHints().colorSchemeChanged.connect(lambda *_: self.aplicar_tema())
        except AttributeError:
            pass
        pasta = self.prefs.get("pasta")
        if pasta and Path(pasta).is_dir():
            QTimer.singleShot(150, lambda: self.arrumar.abrir(Path(pasta)))

    def pasta_mudou(self, pasta: Path):
        self.biblioteca.carregar(pasta)

    def mostrar_tocando(self, sim: bool):
        self.logo.girar(sim)

    # ---------------------------------------------------------- tema
    def _nome_tema(self) -> str:
        escolha = self.tema.currentData()
        if escolha in ("claro", "escuro"):
            return escolha
        return "escuro" if temas.sistema_escuro(self.app) else "claro"

    def _imagens_caixinha(self, nome: str) -> tuple[str, str]:
        """Desenha o ✓ e o – das caixinhas (PNG, pra não depender do QtSvg)."""
        cor = QColor(temas.PALETAS[nome]["destaque_texto"])
        meio_cor = QColor(temas.PALETAS[nome]["destaque"])
        pasta = Path(self._pasta_imagens.name)
        caminhos = []
        for tipo, c in (("marca", cor), ("meio", meio_cor)):
            pix = QPixmap(32, 32)
            pix.fill(Qt.GlobalColor.transparent)
            p = QPainter(pix)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(c, 4.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            if tipo == "marca":
                p.drawPolyline(QPolygonF([QPointF(8, 17), QPointF(14, 23), QPointF(25, 10)]))
            else:
                p.drawLine(9, 16, 23, 16)
            p.end()
            arquivo = pasta / f"{tipo}-{nome}.png"
            pix.save(str(arquivo))
            caminhos.append(arquivo.as_posix())
        return caminhos[0], caminhos[1]

    def aplicar_tema(self):
        nome = self._nome_tema()
        marca, meio = self._imagens_caixinha(nome)
        self.app.setPalette(temas.paleta_qt(nome))
        self.app.setStyleSheet(temas.qss(nome, marca, meio))
        c = temas.PALETAS[nome]
        self.logo.definir_cores(c["destaque"], c["disco"])
        self.arrumar.aplicar_cores(c)
        self.biblioteca.aplicar_cores(c)

    def _trocar_tema(self):
        self.prefs["tema"] = self.tema.currentData()
        self.aplicar_tema()

    # ---------------------------------------------------------- arrastar pasta
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for url in e.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.is_file():
                p = p.parent
            if p.is_dir():
                self.abas.setCurrentIndex(0)
                self.arrumar.abrir(p)
                return

    def closeEvent(self, e):
        if self.arrumar.tarefa and self.arrumar.tarefa.isRunning():
            QMessageBox.information(self, NOME, "Espere terminar de arrumar antes de fechar.")
            e.ignore()
            return
        self.arrumar.parar()
        self.biblioteca.parar()
        if self.biblioteca.carregador:
            self.biblioteca.carregador.wait(5000)
        self.prefs["tamanho"] = [self.width(), self.height()]
        salvar_prefs(self.prefs)
        self._pasta_imagens.cleanup()
        super().closeEvent(e)


def _diagnostico(saida: str) -> int:
    """
    Teste do pacote (usado no build): toca um som de 2 s numa saída de áudio de mentira
    e confere se a música andou. Grava o resultado em JSON. Não abre janela.
    """
    import math
    import struct
    import wave
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication(sys.argv)
    resultado = {"versao": VERSAO, "audio": TEM_AUDIO, "ok": False, "posicao_ms": 0, "duracao_ms": 0,
                 "erro": f"módulo de áudio: {ERRO_AUDIO}" if ERRO_AUDIO else ""}
    try:
        import certifi  # noqa: F401  (a busca precisa dele empacotado)
        import mutagen  # noqa: F401
        import ytmusicapi  # noqa: F401
        resultado["modulos"] = True
    except ImportError as e:
        resultado["erro"] = f"faltou módulo: {e}"
    if TEM_AUDIO and "modulos" in resultado:
        pasta = tempfile.mkdtemp(prefix="lily-vinyl-diag-")
        arq = os.path.join(pasta, "teste.wav")
        with wave.open(arq, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(22050)
            w.writeframes(b"".join(struct.pack("<h", int(3000 * math.sin(2 * math.pi * 440 * i / 22050)))
                                   for i in range(22050 * 2)))
        saida_audio = QAudioOutput()
        saida_audio.setVolume(0.0)
        player = QMediaPlayer()
        player.setAudioOutput(saida_audio)
        player.errorOccurred.connect(lambda _e, msg: resultado.__setitem__("erro", msg))
        player.setSource(QUrl.fromLocalFile(arq))
        player.play()

        def conferir():
            resultado["posicao_ms"] = player.position()
            resultado["duracao_ms"] = player.duration()
            if player.position() > 300:
                app.quit()
        t = QTimer()
        t.timeout.connect(conferir)
        t.start(100)
        QTimer.singleShot(10000, app.quit)
        app.exec()
        player.stop()
        import shutil
        shutil.rmtree(pasta, ignore_errors=True)
        # Tocou (a música andou) ou, em máquina sem placa de som (como a do build),
        # pelo menos abriu e leu a duração: prova que o decodificador foi junto.
        resultado["ok"] = resultado["posicao_ms"] > 300 or resultado.get("duracao_ms", 0) > 1500
    with open(saida, "w", encoding="utf-8") as f:
        json.dump(resultado, f, ensure_ascii=False, indent=1)
    return 0 if resultado["ok"] else 1


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--diagnostico":
        return _diagnostico(sys.argv[2])
    if len(sys.argv) >= 3 and sys.argv[1] == "--buscar":
        # só pergunta e mostra no terminal: não mexe em arquivo nenhum
        nome = sys.argv[2]
        r = idf.identificar(etiquetas.InfoLocal(caminho=Path(nome if "." in nome else nome + ".mp3")))
        print(TEXTO_SITUACAO.get(r.situacao, r.situacao), "|", r.escolhida.rotulo() if r.escolhida else "-", "|", r.motivo)
        if r.escolhida:
            capa = idf.baixar_capa(r.escolhida)
            if r.escolhida.fonte == "video":
                print("vídeo:", f"https://youtu.be/{r.escolhida.id_video}", "| canal:", r.escolhida.canal)
            print("capa:", f"{len(capa)} bytes" if capa else "não achei")
        return 0
    if "--versao" in sys.argv:
        print(f"{NOME} {VERSAO}")
        return 0
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName(NOME)
    app.setDesktopFileName("lily.vinyl")
    app.setWindowIcon(carregar_icone())
    janela = Janela(app)
    janela.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
