#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Monta o nome novo de cada música, aplica as mudanças e guarda um histórico
pra desfazer tudo depois.

Regras de segurança:
- nunca apaga música e nunca sobrescreve um arquivo que já existe;
- antes de mudar qualquer coisa, guarda o nome antigo e as informações antigas;
- um erro numa música não para as outras: ela é pulada e aparece no relatório.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import etiquetas
from caminhos import pasta_dados

PADROES = {
    "artista_titulo": "Artista - Título",
    "pastas": "Artista / Álbum / 01 - Título",
}

_PROIBIDOS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVADOS = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
               *(f"LPT{i}" for i in range(1, 10))}


def seguro(texto: str, limite: int = 120) -> str:
    """Texto que serve de nome de arquivo no Linux e no Windows."""
    t = _PROIBIDOS.sub(" ", texto or "")
    t = re.sub(r"\s+", " ", t).strip().rstrip(". ")
    if len(t) > limite:
        t = t[:limite].rstrip(". ")
    if t.upper().split(".")[0] in _RESERVADOS:
        t += "_"
    return t


@dataclass
class Plano:
    origem: Path
    destino: Path
    campos: dict            # informações pra gravar dentro da música
    capa: bytes | None      # capa nova (None = não mexe)


def caminho_novo(raiz: Path, origem: Path, artista: str, titulo: str, album: str,
                 faixa: str, padrao: str) -> Path:
    ext = origem.suffix.lower()
    artista_s = seguro(artista) or "Artista desconhecido"
    titulo_s = seguro(titulo) or seguro(origem.stem)
    if padrao == "pastas":
        pasta = raiz / artista_s
        if album.strip():
            pasta = pasta / seguro(album)
        numero = f"{int(faixa):02d} - " if faixa.isdigit() and int(faixa) > 0 else ""
        return pasta / f"{numero}{titulo_s}{ext}"
    return origem.parent / f"{artista_s} - {titulo_s}{ext}"


def _chave(p: Path) -> str:
    # comparação sem diferenciar maiúsculas: no Windows 'A.mp3' e 'a.mp3' são o mesmo arquivo
    return os.path.normcase(str(p)).lower()


def resolver_conflitos(planos: list[Plano]) -> None:
    """Se dois planos (ou um arquivo que já existe) dão no mesmo nome, numera: 'Nome (2).mp3'."""
    usados: set[str] = set()
    for p in planos:
        destino = p.destino
        n = 2
        while True:
            k = _chave(destino)
            mesmo_arquivo = k == _chave(p.origem)
            ocupado = k in usados or (destino.exists() and not mesmo_arquivo)
            if not ocupado:
                break
            destino = p.destino.with_name(f"{p.destino.stem} ({n}){p.destino.suffix}")
            n += 1
        p.destino = destino
        usados.add(_chave(destino))


# ------------------------------------------------------------ histórico

def _arquivo_historico() -> Path:
    return pasta_dados() / "historico.json"


def _ler_historico() -> list[dict]:
    try:
        return json.loads(_arquivo_historico().read_text("utf-8"))
    except (OSError, ValueError):
        return []


def _gravar_historico(h: list[dict]) -> None:
    arq = _arquivo_historico()
    tmp = arq.with_suffix(".tmp")
    tmp.write_text(json.dumps(h, ensure_ascii=False, indent=1), "utf-8")
    os.replace(tmp, arq)


def ultima_arrumacao() -> dict | None:
    h = _ler_historico()
    return h[-1] if h else None


def _renomear(de: Path, para: Path) -> None:
    if _chave(de) == _chave(para):
        if str(de) == str(para):
            return
        # só muda maiúscula/minúscula: passa por um nome temporário (Windows)
        tmp = de.with_name(f".lily-vinyl-{uuid.uuid4().hex[:8]}{de.suffix}")
        os.rename(de, tmp)
        os.rename(tmp, para)
        return
    if para.exists():
        raise FileExistsError(f"já existe: {para.name}")
    para.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(de, para)
    except OSError:
        # outro disco: copia e só então tira o original
        shutil.copy2(de, para)
        os.remove(de)


def _limpar_pastas_vazias(pasta: Path, raiz: Path) -> None:
    """Tira pastas que ficaram vazias (só dentro da raiz escolhida)."""
    try:
        pasta = pasta.resolve()
        raiz = raiz.resolve()
    except OSError:
        return
    while pasta != raiz and raiz in pasta.parents:
        try:
            pasta.rmdir()  # só funciona se estiver vazia
        except OSError:
            return
        pasta = pasta.parent


def aplicar(planos: list[Plano], raiz: Path, gravar_info: bool, progresso=None) -> tuple[int, list[str]]:
    """Aplica os planos. Devolve (quantas deram certo, lista de erros)."""
    op_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    pasta_backup = pasta_dados() / "desfazer" / op_id
    feitos: list[dict] = []
    erros: list[str] = []

    historico = _ler_historico()
    registro = {"id": op_id, "data": time.strftime("%d/%m/%Y %H:%M"), "raiz": str(raiz), "itens": feitos}
    historico.append(registro)

    for i, p in enumerate(planos):
        if progresso:
            progresso(i, len(planos), p.origem.name)
        item: dict = {"antes": str(p.origem), "depois": str(p.origem), "info": None}
        try:
            mexe_info = gravar_info and p.origem.suffix.lower() in etiquetas.GRAVAVEIS
            if mexe_info:
                retrato = etiquetas.foto(p.origem)
                capa_antiga = retrato.pop("capa")
                if capa_antiga is not None:
                    pasta_backup.mkdir(parents=True, exist_ok=True)
                    arq_capa = pasta_backup / f"{i}.capa"
                    arq_capa.write_bytes(capa_antiga)
                    retrato["capa_arquivo"] = str(arq_capa)
                item["info"] = retrato
                etiquetas.gravar(p.origem, p.campos, p.capa, mexer_capa=p.capa is not None)
            _renomear(p.origem, p.destino)
            item["depois"] = str(p.destino)
            feitos.append(item)
        except Exception as e:
            erros.append(f"{p.origem.name}: {e}")
            if item["info"] is not None:  # gravou info mas falhou ao renomear: volta a info
                try:
                    _restaurar_info(p.origem, item["info"])
                except Exception:
                    pass
        # grava o histórico a cada música: se o app fechar no meio, dá pra desfazer o que já foi
        _gravar_historico(historico)

    for p in planos:
        _limpar_pastas_vazias(p.origem.parent, raiz)
    if not feitos:
        historico.pop()
        _gravar_historico(historico)
        shutil.rmtree(pasta_backup, ignore_errors=True)
    if progresso:
        progresso(len(planos), len(planos), "")
    return len(feitos), erros


def _restaurar_info(caminho: Path, retrato: dict) -> None:
    capa = None
    if retrato.get("capa_arquivo"):
        try:
            capa = Path(retrato["capa_arquivo"]).read_bytes()
        except OSError:
            capa = None
    etiquetas.restaurar(caminho, {"campos": retrato.get("campos", {}), "capa": capa})


def desfazer(progresso=None) -> tuple[int, list[str]]:
    """Volta a última arrumação: nomes e informações de antes."""
    historico = _ler_historico()
    if not historico:
        return 0, ["Não há nada pra desfazer."]
    registro = historico[-1]
    raiz = Path(registro.get("raiz", "/"))
    itens = registro.get("itens", [])
    voltaram, erros, sobraram = 0, [], []
    for i, item in enumerate(reversed(itens)):
        if progresso:
            progresso(i, len(itens), Path(item["depois"]).name)
        antes, depois = Path(item["antes"]), Path(item["depois"])
        try:
            if not depois.exists():
                raise FileNotFoundError(f"a música não está mais em {depois}")
            _renomear(depois, antes)
            if item.get("info") is not None:
                _restaurar_info(antes, item["info"])
            voltaram += 1
            _limpar_pastas_vazias(depois.parent, raiz)
        except Exception as e:
            erros.append(f"{depois.name}: {e}")
            sobraram.append(item)
    if sobraram:
        registro["itens"] = list(reversed(sobraram))
    else:
        historico.pop()
        shutil.rmtree(pasta_dados() / "desfazer" / registro["id"], ignore_errors=True)
    _gravar_historico(historico)
    if progresso:
        progresso(len(itens), len(itens), "")
    return voltaram, erros


def abrir_no_sistema(caminho: Path) -> None:
    """Abre um arquivo ou pasta com o programa padrão do sistema."""
    if sys.platform.startswith("win"):
        os.startfile(str(caminho))  # type: ignore[attr-defined]
        return
    import subprocess
    env = dict(os.environ)
    env.pop("LD_LIBRARY_PATH", None)  # dentro do AppImage, não passar as libs embutidas
    subprocess.Popen(["xdg-open", str(caminho)], env=env, start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
