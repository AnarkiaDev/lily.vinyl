#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Leitura e escrita das informações de dentro das músicas (título, artista,
álbum, ano, faixa e capa), usando o mutagen.

Também tira uma "foto" das informações antes de mudar, para o botão de desfazer.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from pathlib import Path

import mutagen
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3, ID3NoHeaderError, TALB, TDRC, TIT2, TPE1, TPE2, TRCK
from mutagen.mp4 import MP4, MP4Cover

EXTENSOES = {".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".wav", ".wma", ".aac"}
# Nestes o app grava título, artista, álbum, ano e capa. Nos outros, só renomeia.
GRAVAVEIS = {".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a"}

CAMPOS = ("title", "artist", "album", "albumartist", "date", "tracknumber")


@dataclass
class InfoLocal:
    caminho: Path
    titulo: str = ""
    artista: str = ""
    album: str = ""
    artista_album: str = ""
    ano: str = ""
    faixa: str = ""
    duracao: float = 0.0
    tem_capa: bool = False
    erro: str = ""
    extras: dict = field(default_factory=dict)


def _primeiro(valor) -> str:
    if valor is None:
        return ""
    if isinstance(valor, (list, tuple)):
        valor = valor[0] if valor else ""
    return str(valor).strip()


def _so_numero(texto: str) -> str:
    texto = (texto or "").split("/")[0].strip()
    return texto if texto.isdigit() else ""


def ler(caminho: Path) -> InfoLocal:
    info = InfoLocal(caminho=caminho)
    try:
        f = mutagen.File(caminho, easy=True)
    except Exception as e:  # arquivo quebrado ou estranho: mostra mesmo assim
        info.erro = str(e)
        return info
    if f is None:
        return info
    if getattr(f, "info", None) is not None:
        info.duracao = float(getattr(f.info, "length", 0.0) or 0.0)
    tags = f.tags
    if tags is not None and hasattr(tags, "get"):
        try:
            info.titulo = _primeiro(tags.get("title"))
            info.artista = _primeiro(tags.get("artist"))
            info.album = _primeiro(tags.get("album"))
            info.artista_album = _primeiro(tags.get("albumartist"))
            info.ano = _primeiro(tags.get("date"))[:4]
            info.faixa = _so_numero(_primeiro(tags.get("tracknumber")))
        except Exception:
            pass
    info.tem_capa = ler_capa(caminho) is not None
    return info


# ---------------------------------------------------------------- capa

def ler_capa(caminho: Path) -> bytes | None:
    """Bytes da capa embutida (ou None)."""
    try:
        f = mutagen.File(caminho)
    except Exception:
        return None
    if f is None or f.tags is None:
        return None
    try:
        if isinstance(f, FLAC):
            return f.pictures[0].data if f.pictures else None
        if isinstance(f, MP4):
            capas = f.tags.get("covr")
            return bytes(capas[0]) if capas else None
        if isinstance(f.tags, ID3):
            apics = f.tags.getall("APIC")
            frente = [a for a in apics if a.type == 3]
            escolhida = (frente or apics or [None])[0]
            return escolhida.data if escolhida else None
        bloco = f.tags.get("metadata_block_picture")
        if bloco:
            return Picture(base64.b64decode(bloco[0])).data
    except Exception:
        return None
    return None


def _mime(dados: bytes) -> str:
    return "image/png" if dados[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"


def _gravar_capa(f, dados: bytes | None) -> None:
    """Troca a capa (None = remove)."""
    if isinstance(f, FLAC):
        f.clear_pictures()
        if dados:
            p = Picture()
            p.type, p.mime, p.desc, p.data = 3, _mime(dados), "Capa", dados
            f.add_picture(p)
    elif isinstance(f, MP4):
        if dados:
            fmt = MP4Cover.FORMAT_PNG if _mime(dados) == "image/png" else MP4Cover.FORMAT_JPEG
            f.tags["covr"] = [MP4Cover(dados, imageformat=fmt)]
        elif "covr" in f.tags:
            del f.tags["covr"]
    elif isinstance(f.tags, ID3):
        f.tags.delall("APIC")
        if dados:
            f.tags.add(APIC(encoding=3, mime=_mime(dados), type=3, desc="Capa", data=dados))
    else:  # Ogg Vorbis / Opus
        if "metadata_block_picture" in f.tags:
            del f.tags["metadata_block_picture"]
        if dados:
            p = Picture()
            p.type, p.mime, p.desc, p.data = 3, _mime(dados), "Capa", dados
            f.tags["metadata_block_picture"] = [base64.b64encode(p.write()).decode("ascii")]


# ---------------------------------------------------------------- escrita

def _abrir_para_gravar(caminho: Path):
    if caminho.suffix.lower() == ".mp3":
        try:
            return ID3(caminho), True
        except ID3NoHeaderError:
            return ID3(), True
    f = mutagen.File(caminho)
    if f is None:
        raise ValueError("formato não reconhecido")
    if f.tags is None:
        f.add_tags()
    return f, False


_ID3 = {"title": TIT2, "artist": TPE1, "album": TALB, "albumartist": TPE2,
        "date": TDRC, "tracknumber": TRCK}
_MP4 = {"title": "\xa9nam", "artist": "\xa9ART", "album": "\xa9alb", "albumartist": "aART",
        "date": "\xa9day"}


def foto(caminho: Path) -> dict:
    """Retrato das informações atuais, pra conseguir voltar depois."""
    retrato: dict = {"campos": {}, "capa": None}
    try:
        f = mutagen.File(caminho, easy=True)
        if f is not None and f.tags is not None:
            for c in CAMPOS:
                v = f.tags.get(c) if hasattr(f.tags, "get") else None
                if v:
                    retrato["campos"][c] = [str(x) for x in v]
    except Exception:
        pass
    retrato["capa"] = ler_capa(caminho)
    return retrato


def gravar(caminho: Path, campos: dict, capa: bytes | None, mexer_capa: bool) -> None:
    """
    Grava os campos (dict campo -> texto ou lista; texto vazio ou None apaga o campo).
    Se mexer_capa for True, troca a capa por `capa` (None = remove).
    """
    if caminho.suffix.lower() not in GRAVAVEIS:
        return
    f, e_id3 = _abrir_para_gravar(caminho)
    if e_id3:
        for c, v in campos.items():
            f.delall(_ID3[c].__name__)
            valores = v if isinstance(v, list) else [v]
            valores = [x for x in valores if x]
            if valores:
                f.add(_ID3[c](encoding=3, text=valores))
        if mexer_capa:
            f.delall("APIC")
            if capa:
                f.add(APIC(encoding=3, mime=_mime(capa), type=3, desc="Capa", data=capa))
        f.save(caminho, v2_version=3)
        return

    tags = f.tags
    for c, v in campos.items():
        valores = v if isinstance(v, list) else [v]
        valores = [str(x) for x in valores if x]
        if isinstance(f, MP4):
            if c == "tracknumber":
                if valores and _so_numero(valores[0]):
                    tags["trkn"] = [(int(_so_numero(valores[0])), 0)]
                elif "trkn" in tags:
                    del tags["trkn"]
                continue
            chave = _MP4[c]
        else:
            chave = c
        if valores:
            tags[chave] = valores
        elif chave in tags:
            del tags[chave]
    if mexer_capa:
        _gravar_capa(f, capa)
    f.save()


def restaurar(caminho: Path, retrato: dict) -> None:
    """Volta as informações do retrato tirado por foto()."""
    campos = {c: retrato["campos"].get(c, []) for c in CAMPOS}
    gravar(caminho, campos, retrato.get("capa"), mexer_capa=True)
