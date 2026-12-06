# lily.vinyl

Arruma a pasta de músicas bagunçada e mostra a coleção como uma estante de discos.

Aquele `faixa 07 (1).mp3` ou `legiao_urbana-tempo perdido (Official Video).mp3` vira
`Legião Urbana - Tempo Perdido.mp3`, com artista, álbum, ano, número da faixa e capa
gravados dentro do arquivo.

Faz parte do ecossistema [**Lily**](https://lily-ecosystem.pages.dev), ao lado do lily.player, do lily.terminal_assistant e do lily.cleaner. **Site, demo ao vivo e download:** https://lily-ecosystem.pages.dev/#vinyl

## Como funciona

**Aba Arrumar**
- Escolha (ou arraste) a pasta das músicas. Subpastas entram também.
- Para cada música, o app lê o que já está no arquivo (nome e informações internas)
  e procura primeiro no **YouTube Music**, comparando nome, artista e **duração**
  pra achar a versão certa (estúdio, não ao vivo ou remix). Abre o álbum pra saber
  ano, número da faixa e a capa grande.
- Quando o YouTube Music não tem certeza, pede uma segunda opinião ao
  [MusicBrainz](https://musicbrainz.org), uma base aberta de músicas
  (capas do [Cover Art Archive](https://coverartarchive.org)).
  Na correção, cada opção mostra de onde veio.
- Música que não está no catálogo do YouTube Music (lançamento independente, música
  que só existe em canal de fã) é procurada nos **vídeos do YouTube**, como último recurso.
  O artista e o nome saem do título do vídeo, nunca do nome do canal; a duração tem que
  bater (até 5 s) e react, edit, cover ou remix ficam de fora (a não ser que o seu arquivo
  também seja). Do vídeo nunca vêm álbum nem ano, e a miniatura só vira capa se a música
  não tiver nenhuma.
- Você vê o **antes e depois** de cada uma:
  - ✓ **Achei**: bate com o arquivo; já vem marcada.
  - ⚠ **Conferir** (linha amarela): achou algo parecido; vem desmarcada pra você olhar.
  - 🎬 **Achei em vídeo** (linha amarela): só achei o vídeo; vem desmarcada pra você olhar.
  - ✓ **Confirmada**: o vídeo confirma o que já está no arquivo; nada a mudar.
  - ✕ **Não achei**: dê dois cliques pra preencher ou procurar de novo.
- Dois cliques em qualquer música abrem a correção: outras opções encontradas,
  campos editáveis e uma nova busca com o que você digitar.
- Dois jeitos de nomear: `Artista - Título` (na mesma pasta) ou
  `Artista / Álbum / 01 - Título` (organiza em pastas).
- **Arrumar** pede confirmação e **Desfazer última arrumação** volta nomes,
  informações e capas ao que eram.

**Aba Biblioteca**
- A coleção numa estante de madeira, por álbum ou por artista, com busca.
- Passou o mouse, o disco sai da capa e gira. Clicou, o álbum abre numa vitrola:
  o disco gira com a música e o braço anda conforme ela toca.
- O som é só uma **prévia de até 20 segundos** (a partir de uns 30% da música, onde
  costuma estar o refrão), pra você reconhecer a faixa. Acabou, para; não passa pra
  próxima sozinha. Pra ouvir a música inteira, use o [lily.player](https://github.com/AnarkiaDev/lily.player).

## Segurança

- Nenhuma música é apagada e nenhum arquivo é sobrescrito: nomes repetidos viram `Nome (2)`.
- Antes de mudar, o app guarda o nome antigo, as informações antigas e a capa antiga.
- Um erro numa música não para as outras; ele aparece no relatório no fim.
- Nada é enviado da sua pasta: a busca manda só artista, título e duração.
- A busca no YouTube Music usa a biblioteca [ytmusicapi](https://github.com/sigma67/ytmusicapi),
  que não é oficial. Se o YouTube mudar algo e ela parar, o app continua com o MusicBrainz.

## Formatos

mp3, flac, ogg, opus e m4a: renomeia e grava capa e informações.
wav, wma e aac: só renomeia.

## Rodar pelo código

```bash
python3 -m pip install -r requirements.txt
python3 main.py
```

Outros comandos (não mexem em arquivo nenhum):

```bash
python3 main.py --buscar "Pitty - Me Adora"     # mostra o que o app acharia
python3 main.py --diagnostico resultado.json    # teste do som (usado no build)
python3 main.py --versao
```

## Onde ficam os dados

| | Linux | Windows |
|---|---|---|
| Preferências e histórico (desfazer) | `~/.config/lily/vinyl` | `%APPDATA%\Lily\vinyl` |
| Capas e buscas em cache (pode apagar) | `~/.cache/lily/vinyl` | `%LOCALAPPDATA%\Lily\vinyl` |

## Build

- **Linux:** `./build_appimage.sh` gera `dist/Lily-Vinyl-<versão>-x86_64.AppImage`.
- **Windows e Linux no GitHub:** o workflow `.github/workflows/build.yml` gera
  `Lily-Vinyl-Windows.exe` e `Lily-Vinyl-Linux-x86_64.AppImage` e testa se cada um abre e lê áudio.

O som usa o próprio Qt (FFmpeg embutido), então não precisa de VLC instalado.

## Créditos

Dados de músicas: YouTube Music (via ytmusicapi) e MusicBrainz (CC0).
Capas: YouTube Music, miniaturas de vídeos do YouTube e Cover Art Archive.
Feito por Anarkia.

## Licença

[GPL-3.0](LICENSE). Você pode usar, estudar, mudar e redistribuir o lily.vinyl, desde que
o que você distribuir continue com o código aberto sob a mesma licença.

