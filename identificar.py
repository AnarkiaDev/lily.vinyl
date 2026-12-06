#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Descobre qual é a música: primeiro pelo que já está no arquivo (informações
internas e nome), depois confirmando no YouTube Music e, quando ele não tiver
certeza, no MusicBrainz (base aberta de músicas). A capa vem do YouTube Music
ou do Cover Art Archive.

Nada aqui mexe nos arquivos: só lê e pergunta.
"""

from __future__ import annotations

import hashlib
import json
import re
import ssl
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from caminhos import VERSAO, pasta_cache
from etiquetas import InfoLocal

AGENTE = f"lily.vinyl/{VERSAO}"
API = "https://musicbrainz.org/ws/2/recording"
CAPAS = "https://coverartarchive.org"

# Situação de cada música.
CERTEZA = "certeza"      # achou e bate com o arquivo
CONFERIR = "conferir"    # achou algo, mas vale você olhar
NAO_ACHOU = "nao_achou"  # não deu pra saber
MANTER = "manter"        # o arquivo já diz o que é e a internet não tem nada melhor
VIDEO = "video"          # não está no catálogo de músicas, mas achei o vídeo dela: você confere


@dataclass
class Sugestao:
    titulo: str = ""
    artista: str = ""
    album: str = ""
    ano: str = ""
    faixa: str = ""
    artista_album: str = ""  # artista principal, sem participações (pra pasta)
    id_grupo: str = ""      # release-group do MusicBrainz (pra capa)
    id_lancamento: str = ""  # release do MusicBrainz (capa reserva)
    nota: float = 0.0
    origem: str = ""        # "internet", "arquivo" ou "manual"
    fonte: str = ""         # "youtube" ou "musicbrainz" (quando veio da internet)
    id_album_yt: str = ""   # álbum no YouTube Music (pra ano, nº da faixa e capa)
    id_video: str = ""      # vídeo do YouTube (quando a música só existe como vídeo)
    canal: str = ""         # quem subiu o vídeo (só pra mostrar; nunca vira artista)
    capa_url: str = ""

    def rotulo(self) -> str:
        partes = [f"{self.artista} - {self.titulo}"]
        extra = ", ".join(x for x in (self.album, self.ano) if x)
        if extra:
            partes.append(f"({extra})")
        return " ".join(partes)


@dataclass
class Resultado:
    situacao: str
    escolhida: Sugestao | None
    opcoes: list[Sugestao] = field(default_factory=list)
    motivo: str = ""


# ------------------------------------------------------------ nome do arquivo

_LIXO = [
    r"\[[^\]]*\]",                                     # [Official Video], [HD]...
    r"\((?:[^)]*\b(?:official|oficial|clipe|clip|video|vídeo|lyrics?|letra|"
    r"legendad[oa]|audio|áudio|hd|hq|4k|visualizer|ao vivo oficial)\b[^)]*)\)",
    r"\(\s*\d+\s*\)",                                  # (1), (2): cópias
    r"[\(\[]\s*prod\.?\b[^\)\]]*[\)\]]",                  # (prod.EF), [Prod. X]
    r"\((?:[^)]*\b(?:animação|animacao|com legenda|edit|mashup|read desc|bonda álbum)\b[^)]*)\)+",
    r"\s-\s*edit\s*-",
    r"\b(?:official|oficial)\s+(?:music\s+)?(?:video|vídeo|audio|áudio)\b",
    r"\bwww\.\S+|\S+\.(?:com|net|org)(?:\.br)?\b",     # sites de download
]
_NUMERO_INICIO = re.compile(r"^\s*(?:(?:faixa|track|cd\s*\d+)\s*)?\d{1,3}\s*(?:[-._)]\s*|\s+(?=\D))",
                            re.IGNORECASE)
_GENERICOS = re.compile(
    r"^(?:faixa|track|audio|áudio|musica|música|music|song|unknown|desconhecid[oa]|"
    r"untitled|sem titulo|sem título|new recording|gravacao|gravação|ptt|aud|voice)"
    r"(?:[\s_\-]*(?:nova|new|\d+))*$",
    re.IGNORECASE,
)
_FEAT = re.compile(r"\s*[\(\[]?\s*\b(?:feat|ft|featuring|part)\b\.?\s.*$", re.IGNORECASE)


def limpar_nome(nome: str, tirar_numero: bool = True) -> str:
    """'07 - legiao_urbana-tempo perdido (Official Video) (1)' -> 'legiao urbana-tempo perdido'."""
    s = nome.replace("_", " ")
    for padrao in _LIXO:
        s = re.sub(padrao, " ", s, flags=re.IGNORECASE)
    if tirar_numero:
        s = _NUMERO_INICIO.sub("", s, count=1)
    s = re.sub(r"\s+", " ", s).strip(" -._")
    return s


def eh_generico(texto: str) -> bool:
    t = texto.strip()
    return not t or bool(_GENERICOS.match(t)) or t.isdigit()


def palpite_do_nome(nome_sem_ext: str) -> tuple[str, str]:
    """(artista, titulo) a partir do nome do arquivo. Artista pode vir vazio."""
    s = limpar_nome(nome_sem_ext)
    if eh_generico(s):
        return "", ""
    for sep in (" - ", " – ", " — ", " -", "- ", " ~ ", " | "):
        if sep in s:
            a, t = s.split(sep, 1)
            a, t = a.strip(" -"), limpar_nome(t, tirar_numero=False)  # '777-666' é nome de música
            if a and t:
                return a, t
    if s.count("-") == 1:  # 'artista-titulo' sem espaços
        a, t = s.split("-")
        if a.strip() and t.strip():
            return a.strip(), t.strip()
    return "", s


def normalizar(texto: str, parenteses: bool = False) -> str:
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c)).lower()
    texto = re.sub(r"['’`´]", "", texto)
    texto = texto.replace("&", " e ").replace(" and ", " e ")
    texto = _FEAT.sub("", texto)
    if not parenteses:
        texto = re.sub(r"\([^)]*\)", " ", texto)
    texto = re.sub(r"[^a-z0-9]+", " ", texto)
    texto = re.sub(r"^the\s+", "", texto.strip())
    return texto.strip()


def simples(texto: str) -> str:
    """Só minúsculas, sem acento e sem pontuação (não corta nada, nem o 'feat.')."""
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", re.sub(r"['’`´]", "", texto)).split())


def parecido(a: str, b: str) -> float:
    a, b = normalizar(a), normalizar(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


# ------------------------------------------------------------ internet

def _contexto_ssl() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


_SSL = _contexto_ssl()
_trava = threading.Lock()
_ultima = [0.0]


def _baixar(url: str, tempo: float = 12.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": AGENTE, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=tempo, context=_SSL) as r:
        return r.read()


def _consultar_mb(consulta: str) -> list[dict]:
    """Busca gravações. Respeita o limite do MusicBrainz (1 pedido por segundo) e guarda em cache."""
    chave = hashlib.sha1(consulta.encode()).hexdigest()
    arquivo = pasta_cache() / "buscas" / f"{chave}.json"
    if arquivo.is_file():
        try:
            return json.loads(arquivo.read_text("utf-8"))
        except (OSError, ValueError):
            pass
    url = f"{API}?{urllib.parse.urlencode({'query': consulta, 'fmt': 'json', 'limit': 25})}"
    for tentativa in range(3):
        with _trava:
            espera = 1.1 - (time.monotonic() - _ultima[0])
            if espera > 0:
                time.sleep(espera)
            try:
                dados = json.loads(_baixar(url, tempo=20))
            except urllib.error.HTTPError as e:
                if e.code in (429, 503) and tentativa < 2:
                    _ultima[0] = time.monotonic() + 2 * (tentativa + 1)
                    continue
                raise
            except (urllib.error.URLError, TimeoutError, OSError):
                if tentativa < 2:
                    time.sleep(1.5)
                    continue
                raise
            finally:
                _ultima[0] = max(_ultima[0], time.monotonic())
        gravacoes = dados.get("recordings", [])
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_text(json.dumps(gravacoes), "utf-8")
        return gravacoes
    return []


OFICIAL = " AND status:official AND NOT secondarytype:(live OR compilation)"


def _termos(t: str) -> str:
    """Palavras soltas entre parênteses: acha 'MC's' buscando 'MCs' e vice-versa."""
    t = re.sub(r'[+\-&|!(){}\[\]^"~*?:\\/]', " ", t)
    return "(" + " ".join(t.split()) + ")"


def _peso_lancamento(rel: dict) -> tuple:
    """Prefere álbum oficial de estúdio, depois o mais antigo."""
    grupo = rel.get("release-group", {})
    status = rel.get("status", "")
    tipo = grupo.get("primary-type", "")
    secundarios = grupo.get("secondary-types") or []
    p_status = {"Official": 0, "": 1}.get(status, 2)
    p_tipo = {"Album": 0, "EP": 1, "Single": 2}.get(tipo, 3)
    p_sec = 1 if secundarios else 0
    ano = (rel.get("date") or "9999")[:4]
    nome = (rel.get("title") or "").lower()
    p_vivo = 1 if any(p in nome for p in ("ao vivo", "live", "acústico", "acustico", "deluxe", "edição")) else 0
    return (p_status, p_vivo, p_sec, p_tipo, ano)


_ALTERNATIVAS = ("live", "ao vivo", "acoustic", "acústico", "remix", "demo", "mix", "video", "vídeo",
                 "instrumental", "karaoke", "cover", "sped up", "slowed", "8d")


def _nota(titulo_c: str, artista_c: str, dur_c: float, conf_fonte: float,
          titulo: str, artista: str, duracao: float) -> float:
    """Quanto um candidato (da internet) bate com a música do arquivo: 0 a 1."""
    sim_t = parecido(titulo_c, titulo)
    sim_a = None
    if artista:
        # 'Daft Punk, Pharrell Williams' também vale pra quem procurou 'Daft Punk'
        partes = [p_ for p_ in re.split(r"\s*(?:,|&|;| e | and | x | feat\.?| ft\.?)\s*", artista_c) if p_]
        sim_a = max([parecido(artista_c, artista)]
                    + [parecido(partes[0], artista)] * bool(partes)
                    + [0.9 * parecido(p_, artista) for p_ in partes[1:]])
    if duracao and dur_c:
        dif = abs(duracao - dur_c)
        sim_d = 1.0 if dif <= 3 else 0.8 if dif <= 8 else 0.4 if dif <= 20 else 0.0
    else:
        sim_d = None
    if sim_a is None:
        # sem artista: o nome e a duração precisam carregar tudo, e nunca dá "certeza"
        nota = 0.55 * sim_t + 0.25 * (sim_d if sim_d is not None else 0.5) + 0.2 * conf_fonte
        nota = min(nota, 0.84)
    else:
        nota = 0.45 * sim_t + 0.35 * sim_a + 0.1 * conf_fonte
        nota += 0.1 * (sim_d if sim_d is not None else 0.5)
        if sim_d == 0.0:
            nota -= 0.08  # versão bem diferente (ao vivo, remix...)
    # nome idêntico ganha um empurrão (evita 'Só os Locos Sabem' no lugar de 'Loucos')
    if normalizar(titulo_c, True) == normalizar(titulo, True):
        nota += 0.03
    elif sim_t == 1.0:
        nota -= 0.04  # mesmo nome mas com '(remix)', '(Drumless Edition)'... que você não tinha
    if sim_a == 1.0:
        nota += 0.03
    return max(0.0, min(nota, 1.0))


def _sugestoes(gravacoes: list[dict], titulo: str, artista: str, duracao: float) -> list[Sugestao]:
    saida: list[Sugestao] = []
    ordens: list[tuple] = []
    for g in gravacoes:
        nome_artista = ""
        for c in g.get("artist-credit", []):
            nome_artista += c.get("name", "")
            juncao = c.get("joinphrase", "")
            if re.search(r"\bprod", juncao, re.IGNORECASE):
                break  # 'MC VV prod. EF': o produtor não é artista
            nome_artista += juncao
        nome_artista = nome_artista.strip()
        nota = _nota(g.get("title", ""), nome_artista, (g.get("length") or 0) / 1000,
                     g.get("score", 0) / 100, titulo, artista, duracao)

        lancamentos = sorted(g.get("releases") or [], key=_peso_lancamento)
        rel = lancamentos[0] if lancamentos else {}
        faixa = ""
        for m in rel.get("media") or []:
            for t in m.get("track") or []:
                faixa = str(t.get("number") or "")
        anos = [(g.get("first-release-date") or "")[:4]]
        anos += [(r.get("date") or "")[:4] for r in lancamentos if r.get("status") == "Official"]
        anos = [x for x in anos if x.isdigit()]
        ano = min(anos) if anos else ""
        versao = " ".join(((g.get("disambiguation") or ""), (g.get("title") or ""),
                           (rel.get("title") or ""))).lower()
        ao_vivo = 1 if g.get("video") or any(p in versao for p in _ALTERNATIVAS) else 0
        ordem_rel = (ao_vivo,) + (_peso_lancamento(rel) if rel else (9, 9, 9, 9, "9999"))
        creditos = g.get("artist-credit") or [{}]
        saida.append(Sugestao(
            titulo=g.get("title", ""),
            artista=nome_artista,
            artista_album=creditos[0].get("name", "") or nome_artista,
            album=rel.get("title", ""),
            ano=ano,
            faixa=faixa if faixa.isdigit() else "",
            id_grupo=rel.get("release-group", {}).get("id", ""),
            id_lancamento=rel.get("id", ""),
            nota=round(nota, 3),
            origem="internet",
            fonte="musicbrainz",
        ))
        ordens.append(ordem_rel)
    # entre as gravações quase empatadas, prefere a versão de estúdio no álbum oficial
    pares = sorted(zip(saida, ordens), key=lambda p: -p[0].nota)
    if pares:
        topo = pares[0][0].nota
        perto = sorted((p for p in pares if p[0].nota >= topo - 0.04), key=lambda p: p[1])
        resto = [p for p in pares if p[0].nota < topo - 0.04]
        pares = perto + resto
    saida = [p[0] for p in pares]
    # tira repetidas (mesmo artista e título), mantendo a de nota maior
    vistas, unicas = set(), []
    for s in saida:
        k = (normalizar(s.artista), normalizar(s.titulo), normalizar(s.album))
        if k not in vistas:
            vistas.add(k)
            unicas.append(s)
    return unicas[:6]


# ------------------------------------------------------------ YouTube Music
# Busca pela mesma porta que o site do YouTube Music usa (biblioteca ytmusicapi).
# Não é uma API oficial: se o YouTube mudar algo e ela quebrar, o app segue só com o MusicBrainz.

_yt = None
_trava_yt = threading.Lock()
_CONTAGEM = re.compile(r"\d.*(?:vezes|views|plays|visualiza)", re.IGNORECASE)


def _cliente_yt():
    global _yt
    if _yt is None:
        from ytmusicapi import YTMusic
        _yt = YTMusic(language="pt")
    return _yt


def _cache_json(tipo: str, chave: str, buscar):
    arquivo = pasta_cache() / tipo / f"{hashlib.sha1(chave.encode()).hexdigest()}.json"
    if arquivo.is_file():
        try:
            return json.loads(arquivo.read_text("utf-8"))
        except (OSError, ValueError):
            pass
    dados = buscar()
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_text(json.dumps(dados), "utf-8")
    return dados


def _yt_chamar(funcao, *args, **kwargs):
    with _trava_yt:  # uma conversa por vez com o YouTube (e sem metralhar)
        ultimo = None
        for tentativa in range(2):
            try:
                r = funcao(_cliente_yt(), *args, **kwargs)
                time.sleep(0.25)
                return r
            except Exception as e:  # rede, mudança no site...
                ultimo = e
                time.sleep(1.0)
        raise OSError(f"YouTube Music: {ultimo}")


def _maior_capa(miniaturas: list[dict]) -> str:
    if not miniaturas:
        return ""
    url = max(miniaturas, key=lambda m: m.get("width", 0)).get("url", "")
    return re.sub(r"=w\d+-h\d+", "=w600-h600", url)


def _buscar_youtube(titulo: str, artista: str, duracao: float) -> list[Sugestao]:
    consulta = f"{artista} {titulo}".strip()
    resultados = _cache_json(
        "youtube", consulta,
        lambda: _yt_chamar(lambda yt: yt.search(consulta, filter="songs", limit=10)))
    saida = []
    for pos, r in enumerate(resultados[:10]):
        artistas = [a.get("name", "") for a in r.get("artists") or []
                    if a.get("id") and a.get("name") and not _CONTAGEM.search(a.get("name", ""))]
        if not artistas or not r.get("title"):
            continue
        nome_artista = ", ".join(artistas)
        album = r.get("album") or {}
        nota = _nota(r["title"], nome_artista, float(r.get("duration_seconds") or 0),
                     max(0.5, 1.0 - 0.05 * pos), titulo, artista, duracao)
        versao = f"{r['title']} {album.get('name', '')}".lower()
        if any(p in versao for p in _ALTERNATIVAS) and not any(p in titulo.lower() for p in _ALTERNATIVAS):
            nota -= 0.03
        if re.search(r"remaster|deluxe|edição|edition|ao vivo|live", album.get("name", "") or "", re.IGNORECASE):
            nota -= 0.01  # empate: prefere o álbum original
        saida.append(Sugestao(
            titulo=r["title"], artista=nome_artista, artista_album=artistas[0],
            album=album.get("name", "") or "", ano=str(r.get("year") or ""),
            id_album_yt=album.get("id", "") or "", capa_url=_maior_capa(r.get("thumbnails") or []),
            nota=round(max(0.0, nota), 3), origem="internet", fonte="youtube"))
    saida.sort(key=lambda x: x.nota, reverse=True)
    return saida[:6]


def completar_youtube(s: Sugestao) -> Sugestao:
    """Busca o álbum no YouTube Music pra saber ano, número da faixa e a capa grande."""
    if s.fonte != "youtube" or not s.id_album_yt:
        return s
    try:
        album = _cache_json("youtube-album", s.id_album_yt,
                            lambda: _yt_chamar(lambda yt: yt.get_album(s.id_album_yt)))
    except Exception:
        return s
    if str(album.get("year") or "").isdigit():
        s.ano = str(album["year"])
    capa = _maior_capa(album.get("thumbnails") or [])
    if capa:
        s.capa_url = capa
    artistas = [a.get("name", "") for a in album.get("artists") or [] if a.get("name")]
    if artistas:
        s.artista_album = artistas[0]
    alvo = normalizar(s.titulo, True)
    for i, faixa in enumerate(album.get("tracks") or []):
        if normalizar(faixa.get("title", ""), True) == alvo:
            numero = faixa.get("trackNumber") or (i + 1)
            s.faixa = str(numero)
            break
    return s


# ------------------------------------------------------------ vídeos do YouTube
# Último recurso pra música que não está no catálogo de músicas (lançamento independente,
# música que só existe em canal de fã). O vídeo só confirma artista e título e pode dar uma
# capa; nunca dá álbum nem ano. O "artista" que o YouTube manda é o canal que subiu o vídeo:
# o artista de verdade sai do título ("MC VV - Dedadão (prod.MC VV)").

_NAO_E_A_MUSICA = re.compile(
    r"\b(?:react|reacts|reacting|reação|reacao|reage|reagem|reagindo|edit|cover|remix|mashup|"
    r"slowed|sped\s*up|nightcore|8d|ao vivo|live|karaok[eê]|instrumental|tutorial|"
    r"como tocar|aula|parody|par[oó]dia|trailer|teaser|preview|prévia|previa|1\s*hora|1\s*hour)\b",
    re.IGNORECASE)
_SEP_VIDEO = (" - ", " – ", " — ", " | ")


def _palavras_proibidas(texto: str) -> set[str]:
    return {m.group(0).lower() for m in _NAO_E_A_MUSICA.finditer(texto or "")}


def _partes_do_titulo(titulo_video: str) -> list[tuple[str, str]]:
    """'MC VV - Dedadão (prod.MC VV)' -> [('MC VV', 'Dedadão'), ('Dedadão', 'MC VV')]."""
    s = limpar_nome(titulo_video, tirar_numero=False)
    for sep in _SEP_VIDEO:
        if sep in s:
            a, resto = s.split(sep, 1)
            a = a.strip(" -")
            inteiro = limpar_nome(resto, tirar_numero=False)       # 'Took Her To The O x Red Velvet - Day 1'
            curto = limpar_nome(resto.split(sep)[0], tirar_numero=False)  # só até o próximo traço
            saida = []
            for t in dict.fromkeys((inteiro, curto)):
                if a and t:
                    saida += [(a, t), (t, a)]  # também 'título - artista'
            return saida
    return []


def _mesmo_artista(a: str, b: str) -> float:
    ca, cb = artistas(a), artistas(b)
    if ca and cb and (ca <= cb or cb <= ca):
        return 1.0
    return parecido(a, b)


def _buscar_video(titulo: str, artista: str, duracao: float, contexto: str) -> list[Sugestao]:
    """
    Procura o vídeo da música. Só aceita se o título do vídeo disser o mesmo artista e o
    mesmo nome, a duração bater (até 5 s de diferença) e não for react, edit, cover, remix...
    (a não ser que o seu arquivo também seja). 'contexto' é o nome/título do arquivo.
    """
    if not artista or not titulo:
        return []
    consulta = f"{artista} {titulo}".strip()
    resultados = _cache_json(
        "youtube-video", consulta,
        lambda: _yt_chamar(lambda yt: yt.search(consulta, filter="videos", limit=10)))
    permitidas = _palavras_proibidas(contexto)
    saida = []
    for pos, r in enumerate(resultados[:10]):
        nome_video, id_video = r.get("title") or "", r.get("videoId") or ""
        if not nome_video or not id_video:
            continue
        if _palavras_proibidas(nome_video) - permitidas:
            continue  # react, edit, cover... que o seu arquivo não é
        dur_v = float(r.get("duration_seconds") or 0)
        if duracao and dur_v and abs(duracao - dur_v) > 5:
            continue  # outra versão, ou outra música
        canal = ", ".join(a.get("name", "") for a in r.get("artists") or [] if a.get("name"))
        candidatos = _partes_do_titulo(nome_video)
        if not candidatos and canal and _mesmo_artista(canal, artista) >= 0.9:
            # o próprio artista subiu o vídeo e o título é só o nome da música
            candidatos = [(canal, limpar_nome(nome_video, tirar_numero=False))]
        melhor = None
        for a_v, t_v in candidatos:
            sim_a, sim_t = _mesmo_artista(a_v, artista), parecido(t_v, titulo)
            if sim_a >= 0.85 and sim_t >= 0.85:
                nota = 0.4 * sim_t + 0.4 * sim_a + (0.15 if duracao and dur_v else 0.0)
                nota += 0.05 * max(0.0, 1.0 - 0.1 * pos)
                if melhor is None or nota > melhor[0]:
                    melhor = (nota, a_v, t_v)
        if melhor is None:
            continue
        nota, a_v, t_v = melhor
        saida.append(Sugestao(
            titulo=t_v, artista=a_v, nota=round(min(nota, 0.89), 3), origem="internet", fonte="video",
            id_video=id_video, canal=canal,
            capa_url=f"https://i.ytimg.com/vi/{id_video}/maxresdefault.jpg"))
    saida.sort(key=lambda x: x.nota, reverse=True)
    return saida[:3]


def tentar_video(info: InfoLocal, artista: str, titulo: str) -> Sugestao | None:
    """O melhor vídeo pra música, já com a grafia e o álbum do seu arquivo. None se não achar."""
    try:
        achados = _buscar_video(titulo, artista, info.duracao, f"{info.caminho.stem} {info.titulo}")
    except Exception:
        return None  # sem internet ou o YouTube mudou: segue sem vídeo
    if not achados:
        return None
    s = achados[0]
    respeitar_arquivo(info, s)
    # do vídeo só vêm artista, título e (se faltar) a capa: o resto fica como está no arquivo
    s.album, s.ano, s.faixa = info.album, info.ano, info.faixa
    s.artista_album = info.artista_album if info.album else ""
    if info.tem_capa:
        s.capa_url = ""  # a capa que você já tem fica
    return s


def _resultado_video(s: Sugestao, opcoes: list[Sugestao]) -> Resultado:
    quem = f" (canal {s.canal})" if s.canal else ""
    return Resultado(VIDEO, s, [s] + [o for o in opcoes if o is not s][:5],
                     f"Não está no catálogo de músicas do YouTube Music, mas achei o vídeo{quem}. "
                     "Do vídeo só vêm o artista, o nome e a capa (se faltar). Confira se é essa.")


_JUNCOES = re.compile(r"\s*(?:,|&|;|/|\+| e | and | x | vs\.? | feat\.?| ft\.?| part\.?| com )\s*", re.IGNORECASE)


def artistas(texto: str) -> set[str]:
    """'1nonly e Freddie Dredd' e '1nonly, Freddie Dredd' viram o mesmo conjunto."""
    return {normalizar(p) for p in _JUNCOES.split(texto or "") if normalizar(p)}


def solto(texto: str) -> str:
    """Comparação bem frouxa: ignora pontuação, acentos, espaços, '_' e as palavras que juntam artistas."""
    t = re.sub(r"\b(?:e|and|x|feat|ft|part|com|vs)\b", " ", normalizar(texto, True))
    return t.replace(" ", "")


def respeitar_arquivo(info: InfoLocal, s: Sugestao) -> Sugestao:
    """
    Se o que já está dentro do arquivo é a mesma música que a internet achou,
    fica do jeito que você escreveu: '1nonly e Freddie Dredd' não vira '1nonly, Freddie Dredd',
    'QUEM?' não vira 'Quem'. A internet só completa o que falta (álbum, ano, faixa, capa).
    """
    if not info.titulo or not info.artista:
        return s
    mesmo_titulo = normalizar(limpar_nome(info.titulo, False), True) == normalizar(limpar_nome(s.titulo, False), True)
    a_arq, a_net = artistas(info.artista), artistas(s.artista)
    mesmo_artista = bool(a_arq) and (a_arq == a_net or a_arq <= a_net or a_net <= a_arq)
    if not (mesmo_titulo and mesmo_artista):
        return s
    s.titulo, s.artista = info.titulo, info.artista
    if info.artista_album:
        s.artista_album = info.artista_album
    elif len(a_arq) > 1 and not re.search(r"\b(feat|ft|part)\b", s.titulo, re.IGNORECASE):
        s.artista_album = ""  # vários artistas no nome: a pasta leva o nome completo, como você escreveu
    if info.album:
        s.album = info.album
        s.ano = info.ano or s.ano
        s.faixa = info.faixa or s.faixa
    return s


def identificar(info: InfoLocal, usar_internet: bool = True) -> Resultado:
    """Descobre a música. Não lança erro: problemas viram 'motivo'."""
    nome = info.caminho.stem
    tit_tag = "" if eh_generico(info.titulo) else info.titulo
    art_tag = info.artista
    art_nome, tit_nome = palpite_do_nome(nome)

    tentativas: list[tuple[str, str]] = []
    if tit_tag:
        tentativas.append((art_tag, limpar_nome(tit_tag) or tit_tag))
    if tit_nome:
        tentativas.append((art_nome, tit_nome))
        if art_nome:
            tentativas.append((tit_nome, art_nome))  # nome no formato 'título - artista'
    if art_tag and tit_nome and not tit_tag:
        tentativas.insert(0, (art_tag, tit_nome))

    vistas, ordem = set(), []
    for a, t in tentativas:
        k = (normalizar(a), normalizar(t))
        if k[1] and k not in vistas:
            vistas.add(k)
            ordem.append((a, t))

    if not ordem:
        return Resultado(NAO_ACHOU, None, [], "O nome e as informações do arquivo não dizem qual é a música.")

    reserva = None
    a0, t0 = ordem[0]
    if a0 and t0:
        reserva = Sugestao(titulo=t0, artista=a0, album=info.album, ano=info.ano,
                           faixa=info.faixa, nota=0.6, origem="arquivo")

    if not usar_internet:
        if reserva:
            return Resultado(CONFERIR, reserva, [reserva], "Sem internet: usei o que já estava no arquivo.")
        return Resultado(NAO_ACHOU, None, [], "Sem internet e sem o nome do artista.")

    melhores: list[Sugestao] = []
    erro_rede = ""
    pronto = False
    falhas = 0
    # 1º YouTube Music: o nome e o álbum como aparecem no streaming
    for a, t in ordem[:2]:
        try:
            achadas = _buscar_youtube(t, a, info.duracao)
        except Exception as e:
            erro_rede = str(e)
            break
        melhores.extend(achadas)
        if achadas and achadas[0].nota >= 0.9:
            pronto = True
            break
    # 2º MusicBrainz, como segunda opinião só quando o YouTube não achou nada parecido
    # (ele é bem mais lento: no máximo 1 pedido por segundo)
    if melhores and max(x.nota for x in melhores) >= 0.8:
        pronto = True
    tem_info = bool(tit_tag and art_tag)
    if tem_info and not pronto and (melhores or not erro_rede):
        # O arquivo já diz o que é e o YouTube Music não conhece a música (comum em
        # lançamento independente). Melhor deixar como está do que chutar pelo MusicBrainz.
        proprio = Sugestao(titulo=info.titulo, artista=info.artista, artista_album=info.artista_album,
                           album=info.album, ano=info.ano, faixa=info.faixa, nota=0.9, origem="arquivo")
        video = tentar_video(info, art_tag, limpar_nome(tit_tag, False) or tit_tag) if not erro_rede else None
        if video:
            return _resultado_video(video, [proprio] + melhores)
        return Resultado(MANTER, proprio, [proprio] + melhores[:5],
                         "Não está no YouTube Music. O arquivo já tem nome e informações: fica como está.")
    for a, t in ([] if pronto else ordem[:2]):
        base = f"recording:{_termos(t)}" + (f" AND artist:{_termos(a)}" if a else "")
        # 1º só lançamentos oficiais fora de coletâneas e shows (músicas famosas têm
        # centenas de gravações piratas ao vivo); se não achar, busca em tudo.
        consultas = [base + OFICIAL, base]
        if info.duracao > 20:
            # com a duração do arquivo, a busca já filtra versões de tamanho parecido
            q = int(info.duracao * 1000 / 2000)
            consultas.insert(0, base + f" AND qdur:({q - 1} {q} {q + 1})")
        for consulta in consultas:
            try:
                achadas = _sugestoes(_consultar_mb(consulta), t, a, info.duracao)
            except (urllib.error.URLError, OSError, ValueError, TimeoutError) as e:
                erro_rede = str(getattr(e, "reason", e))
                falhas += 1
                if falhas >= 2:  # a internet caiu de vez: nem tenta o resto
                    pronto = True
                    break
                continue
            melhores.extend(achadas)
            # só para cedo se o título bateu letra por letra; senão olha também a busca ampla
            if achadas and achadas[0].nota >= 0.9 and normalizar(achadas[0].titulo) == normalizar(t):
                pronto = True
                break
        if pronto:
            break
    # empate técnico (diferença pequena): fica a do YouTube Music
    melhores.sort(key=lambda s: s.nota + (0.03 if s.fonte == "youtube" else 0), reverse=True)
    vistas_m, unicas_m = set(), []
    for s_ in melhores:  # as buscas se repetem: tira as opções iguais
        k = (normalizar(s_.artista), normalizar(s_.titulo, True), normalizar(s_.album, True))
        if k not in vistas_m:
            vistas_m.add(k)
            unicas_m.append(s_)
    melhores = unicas_m

    if erro_rede and not melhores:
        if reserva:
            return Resultado(CONFERIR, reserva, [reserva], "Sem conexão com a internet: usei o nome do arquivo.")
        return Resultado(NAO_ACHOU, None, [], "Sem conexão com a internet.")

    if melhores and melhores[0].fonte == "youtube":
        completar_youtube(melhores[0])
    if melhores:
        respeitar_arquivo(info, melhores[0])
    if melhores and not any(a for a, _ in ordem) and melhores[0].fonte == "musicbrainz":
        # sem saber o artista, o MusicBrainz só chuta: mostra como opção, sem sugerir
        return Resultado(NAO_ACHOU, None, melhores[:6],
                         "Não achei com segurança (o nome não diz o artista). Dê dois cliques pra ver as opções.")
    if melhores and melhores[0].nota >= 0.9:
        return Resultado(CERTEZA, melhores[0], melhores[:6], "")
    if melhores and melhores[0].nota >= 0.7:
        return Resultado(CONFERIR, melhores[0], melhores[:6], "Achei uma música parecida. Confira se é essa.")
    if reserva:
        video = tentar_video(info, reserva.artista, reserva.titulo)
        if video:
            return _resultado_video(video, [reserva] + melhores)
        opcoes = [reserva] + melhores[:5]
        return Resultado(CONFERIR, reserva, opcoes, "Não achei na internet: usei o nome do arquivo.")
    return Resultado(NAO_ACHOU, None, melhores[:6], "Não consegui descobrir. Dê dois cliques pra preencher.")


# ------------------------------------------------------------ capas

def baixar_capa(s: Sugestao) -> bytes | None:
    """Capa do álbum (500 px), com cache. None se não houver ou sem internet."""
    pasta = pasta_cache() / "capas"
    pasta.mkdir(parents=True, exist_ok=True)
    if s.fonte == "video" and s.capa_url:
        for tamanho in ("maxresdefault", "mqdefault"):
            url = f"https://i.ytimg.com/vi/{s.id_video}/{tamanho}.jpg"
            arq = pasta / f"video-{s.id_video}-{tamanho}.jpg"
            if arq.is_file():
                return arq.read_bytes()
            try:
                dados = _baixar(url, tempo=20)
            except (urllib.error.URLError, OSError, TimeoutError):
                continue
            if dados[:3] == b"\xff\xd8\xff":
                arq.write_bytes(dados)
                return dados
        return None
    if s.capa_url:
        arq = pasta / f"yt-{hashlib.sha1(s.capa_url.encode()).hexdigest()}.jpg"
        if arq.is_file():
            return arq.read_bytes()
        try:
            dados = _baixar(s.capa_url, tempo=20)
        except (urllib.error.URLError, OSError, TimeoutError):
            dados = b""
        if dados[:3] == b"\xff\xd8\xff" or dados[:8] == b"\x89PNG\r\n\x1a\n":
            arq.write_bytes(dados)
            return dados
    ids = [("release-group", s.id_grupo), ("release", s.id_lancamento)]
    ids = [(tipo, i) for tipo, i in ids if i]
    if not ids:
        return None
    for tipo, i in ids:
        arq = pasta / f"{i}.jpg"
        falta = pasta / f"{i}.sem"
        if arq.is_file():
            return arq.read_bytes()
        if falta.is_file():
            continue
        try:
            dados = _baixar(f"{CAPAS}/{tipo}/{i}/front-500", tempo=20)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                falta.touch()
            continue
        except (urllib.error.URLError, OSError, TimeoutError):
            return None
        if dados[:3] == b"\xff\xd8\xff" or dados[:8] == b"\x89PNG\r\n\x1a\n":
            arq.write_bytes(dados)
            return dados
    return None
