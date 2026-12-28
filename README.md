<div align="center">

<img src="arte/lumina@2x.png" alt="Lumina — leitor de livros nativos" width="720">

Transforma PDF e EPUB em um livro de verdade para ler em tela dividida.

**Português** · [English](README.en.md)

[![CI](https://github.com/DEMTRIOBS/Lumina/actions/workflows/ci.yml/badge.svg)](https://github.com/DEMTRIOBS/Lumina/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/DEMTRIOBS/Lumina?label=download)](https://github.com/DEMTRIOBS/Lumina/releases/latest)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0B1024)
![Python](https://img.shields.io/badge/Python-3.13-6A58DC)

<br><img src="docs/capturas/estante.png" alt="Estante do Lumina" width="820">

</div>

Não é um visualizador de PDF. O Lumina desmonta a diagramação rígida da página
e remonta o texto como um livro: parágrafos reconstruídos, hifenização
desfeita, cabeçalho e rodapé removidos, **texto justificado** e tipografia sob
seu controle — numa coluna que se ajusta a meia tela, ao lado do editor, do
navegador ou da aula.

<div align="center">
<img src="docs/demo.gif" alt="Demonstração do Lumina: estante, leitura, temas, código, meia tela e celular" width="820">
</div>

## Destaques

- **Reflow de verdade** — junta as linhas que o PDF entrega soltas (Word,
  geradores web, EPUB), desfaz hifenização, remove cabeçalho, rodapé e marca
  d'água, e reconhece títulos, listas, citações, legendas e código.
- **Texto justificado** nas duas margens, com a última linha do parágrafo à
  esquerda, como num livro — e recalculado a cada largura de janela.
- **Folhear ou rolar** — o modo *Folhear* faz o texto caber na tela e vira por
  folhas, sem linha cortada e sem título órfão no pé da folha; a *Rolagem
  contínua* emenda uma página na outra como um texto corrido.
- **PDF e EPUB** — o EPUB passa pelo mesmo motor: capítulos, sumário, código,
  figuras, grifos e progresso. PDF com senha e páginas digitalizadas (OCR do
  próprio Windows) também.
- **Texto que flui** — sem buraco no fim de cada página e sem palavra partida
  entre páginas; em janela larga, duas folhas lado a lado.
- **Estudo com o VS Code ao lado** — o assistente lê o arquivo aberto no
  editor e explica a página aplicada ao seu código; um clique manda o bloco
  do livro para o VS Code.
- **Revisão espaçada** dos grifos (como no Anki), estatísticas de leitura,
  dicionário e tradução da seleção.
- **IA à sua escolha** — Claude (Haiku, Sonnet, Opus), OpenAI, Gemini ou IA
  local, com o modelo que couber no seu bolso.
- **Figuras no lugar certo**, inclusive diagramas vetoriais; um clique abre em
  tamanho real.
- **Código como num editor** — 14 linguagens com realce, numeração do PDF
  removida, copiar/recolher por bloco.
- **Feito para tela dividida** — encaixe em meia tela, modo coluna, sempre
  visível, opacidade, tudo por teclado.
- **Estudo** — grifos, notas, marcadores, busca no livro inteiro, histórico de
  saltos (`Alt+←`) e **exportação para Markdown** (`Ctrl+E`).
- **Converse com o livro** — respostas tiradas do próprio texto, com as
  páginas de origem; funciona com IA local (sem chave) ou Claude, OpenAI e
  Gemini.
- **Leitura em voz alta**, temas Escuro, Claro, Sépia, Noturno e Alto
  Contraste, e retomada exatamente na linha em que você parou.

<table>
<tr>
<td><img src="docs/capturas/leitura-figura.png" alt="Leitura com figura"></td>
<td><img src="docs/capturas/leitura-codigo.png" alt="Bloco de código"></td>
</tr>
<tr>
<td><img src="docs/capturas/tema-sepia.png" alt="Tema Sépia, texto justificado"></td>
<td align="center"><img src="docs/capturas/tela-dividida.png" alt="Meia tela" width="300"></td>
</tr>
</table>

## Baixar

Na página de [Releases](https://github.com/DEMTRIOBS/Lumina/releases/latest)
há dois arquivos — escolha um:

| Arquivo | Para quem |
|---|---|
| **`LuminaSetup-x.y.exe`** (instalador) | Recomendado. Instala só para o seu usuário, sem pedir senha de administrador, em `%LOCALAPPDATA%\Programs\Lumina`. Cria atalho no menu Iniciar (e, se quiser, na área de trabalho), aparece em **Abrir com** para PDF e EPUB e tem desinstalador em *Configurações → Aplicativos*. |
| **`Lumina.exe`** (portátil) | Arquivo único, roda em Windows 10/11 sem instalar nada — bom para pendrive ou PC sem permissão de instalação. Para abrir um PDF nele, use **Abrir com → Escolher outro aplicativo**. |

O instalador **não** troca o seu leitor de PDF padrão: o Lumina só entra na
lista do *Abrir com* (e em *Configurações → Aplicativos padrão*, se você
quiser escolhê-lo lá). Para EPUB há uma opção marcável na instalação.
Biblioteca, grifos e notas ficam em `%APPDATA%\Lumina` nas duas versões, e
desinstalar não apaga esses dados.

**Atualizações:** uma vez por dia o Lumina consulta a página de Releases (uma
requisição anônima ao GitHub, sem enviar dado nenhum), também quando fica
aberto por vários dias seguidos, e, havendo versão nova,
mostra um aviso com **Atualizar**. Ele baixa o arquivo certo para a sua cópia,
fecha, troca e reabre sozinho. Dá para desligar ou procurar na hora em
*Configurações → Sobre*.

**Aviso do Windows (SmartScreen):** o Lumina é gratuito e o executável não tem
assinatura digital paga, então na primeira execução o Windows pode mostrar
*"O Windows protegeu o computador"*. Clique em **Mais informações** →
**Executar assim mesmo**. O código-fonte inteiro está neste repositório e os
dois arquivos são compilados pelo próprio GitHub Actions a partir dele
(veja `.github/workflows/release.yml`).

## Rodar a partir do código

```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

### Gerar o executável

```powershell
pip install -r requirements-dev.txt
python build.py
```

Sai em `dist\Lumina.exe` (~40 MB). Para publicar uma versão, crie uma tag
(`git tag v2.1 && git push origin v2.1`): o GitHub compila o executável e o
anexa à página de Releases sozinho.

### Testes

```powershell
python -m unittest discover -s tests -v
```

Os testes geram PDFs mínimos em memória que reproduzem problemas reais de
livros (linhas soltas, fundos brancos atrás do texto, numeração de código,
marca d'água × figuras) e rodam a cada push no GitHub Actions.

Para conferir o motor em livros de verdade (um arquivo, uma pasta ou a
estante inteira, aberta só para leitura):

```powershell
python tools/verificar_motor.py pasta_de_livros --json depois.json
python tools/verificar_motor.py --comparar antes.json depois.json
```

Ele conta, por livro, os sinais de texto estragado (frase cortada, número
solto, título perdido, página que perdeu texto…) e acusa o que piorou entre
duas versões do motor.

---

## Feito para tela dividida

| Atalho | O que faz |
| --- | --- |
| `Ctrl+Shift+←` / `→` | Encaixa em metade exata da tela |
| `Alt+C` | Modo coluna: faixa estreita colada na borda direita, sempre visível |
| `Ctrl+Shift+↑` / `↓` | Maximiza / restaura |
| `Ctrl+T` | Mantém sobre as outras janelas |
| `Ctrl+[` / `Ctrl+]` | Menos / mais opacidade |
| `F11` | Modo foco: só o texto |

A janela lembra tamanho e posição entre sessões. Abaixo de 720 px a interface
se recolhe sozinha: o título sai da barra, os painéis laterais fecham e a
coluna de texto se reajusta.

## Leitura

| Atalho | O que faz |
| --- | --- |
| `→` / `Espaço` | Avança (rola e vira a página no fim dela) |
| `←` / `Shift+Espaço` | Volta |
| Roda do mouse | Rola; no fim da página, vira sozinho |
| `Home` / `End` | Primeira / última página |
| `Ctrl+G` | Ir para uma página pelo número |
| `Alt+←` / `Alt+→` | Volta / refaz o último **salto** (sumário, busca, Ctrl+G, resposta da IA) — como num navegador. Sem histórico, `Alt+←` volta à estante |
| `Ctrl +` / `Ctrl -` | Tamanho da fonte |
| `Ctrl+P` | Tipografia: tema, fonte, tamanho, entrelinhas, largura da coluna |

Ao reabrir um livro, a leitura volta **à mesma linha** em que parou — não só
à mesma página.

A **largura da coluna é medida em caracteres** (padrão 68, a faixa clássica de
legibilidade), não em pixels — então o texto continua confortável tanto em tela
cheia quanto numa faixa de 450 px.

### Figuras no lugar certo

Cada ilustração aparece **no ponto do texto onde ela está na página** — se o
livro traz a figura entre dois parágrafos, é ali que ela fica. Junto vêm três
correções que só se percebem quando faltam:

- figura fatiada em vários pedaços pelo PDF (mapas e capturas de tela quase
  sempre vêm assim) é remontada numa imagem só;
- logotipo e marca d'água, que se repetem página após página no mesmo lugar,
  não entram na leitura;
- **diagrama vetorial** (fluxograma, gráfico, esquema) volta inteiro. Antes o
  desenho era ignorado e só os rótulos internos sobravam, espalhados como
  palavras soltas no meio da prosa;
- **gráfico com os nomes escritos por cima** (eixos, países, caixas de um
  fluxograma) entra com os nomes, numa figura só, em vez de deixar "PIB per
  capita" solto antes da legenda;
- **equação em destaque** entra como recorte da página, exatamente como
  impressa — também a composta na fonte do texto (livros feitos no InDesign
  ou no Word), reconhecida pela forma: letras gregas, sinais, índices e
  expoentes. A legenda "Equação 4-1." continua sendo texto;
- **livro escaneado com texto escondido** (a página é uma foto e o OCR do
  arquivo fica por baixo): programas, tabelas e telas entram como recorte da
  página, do jeito que foram impressos, com o fundo do papel limpo. O texto
  escondido continua valendo para a busca e a leitura em voz alta.

A legenda encostada na figura ganha estilo próprio, e a altura da imagem é
limitada para ela não empurrar o texto para fora da tela — um clique abre em
tamanho real.

Em PDFs gerados a partir de EPUB, cada palavra de uma linha justificada chega
como um bloco separado. Elas são recompostas antes do reflow; sem isso o
capítulo saía picado em parágrafos de uma palavra.

### Como virar a página (Ctrl+P)

Cinco modos, porque cada jeito de estudar pede um gesto diferente:

| Modo | Como funciona |
| --- | --- |
| **Rolagem contínua** (padrão) | Texto corrido: a roda rola e, ao encostar no fim, emenda na página seguinte. Voltando, a anterior abre pelo fim |
| **Folhear (cabe na tela)** | Sem barra de rolagem: o texto cabe na tela e vira por folhas — roda, setas, espaço ou clique na margem. A folha seguinte começa exatamente na linha que não coube; nenhuma linha aparece cortada, e título ou cabeçalho de código nunca ficam sozinhos no pé da folha. O rodapé mostra `página · folha 2/4` |
| **Botões flutuantes** | Setas redondas surgem nas laterais **só ao chegar ao fim** da página. A roda nunca vira sozinha — nada de pular meia página sem querer |
| **Clique na margem** | Clicar na margem esquerda/direita vira. Como a coluna é estreita e centralizada, a margem é área vazia: selecionar texto continua normal |
| **Rolagem automática** | A página rola sozinha e avança no fim. Controle flutuante com ▶/⏸ e velocidade de 1 a 10 (`Ctrl+Espaço`, ou qualquer rolagem manual, pausa) |

Nos modos **Botões** e **Margem**, toda página nova começa do topo — inclusive
voltando. Na **Rolagem contínua** e no **Folhear**, voltar cai no fim da
página anterior (na última folha), para a leitura seguir sem emendas.

### EPUB

EPUB não tem páginas fixas: o Lumina pagina sempre no mesmo formato (A5, letra
11), para que a "página 40" dos grifos, notas e progresso seja sempre o mesmo
trecho. Título, autor, capa e sumário vêm do próprio arquivo.

## Duas camadas: como exibir × sobre o que é

Uma estante genérica mistura romance, cálculo, mangá, apostila e manual. Separar
por **assunto** criaria dezenas de perfis que se leem igual (engenharia e
medicina são o mesmo problema de leitura). Então são dois eixos independentes:

**Camada 1 — Tipo de renderização** (muda o motor de exibição):

| Tipo | O que muda |
| --- | --- |
| **Prosa** | Recuo de parágrafo, entrelinha 1,75, serifada, coluna de 66 |
| **Técnico** | Hierarquia de títulos reforçada, sem serifa, avisos destacados |
| **Programação** | Realce de sintaxe, menções inline, coluna larga |
| **Matemática** | Entrelinha 1,85, fórmulas maiores, **Courier não vira código** |
| **HQ / Mangá** | A página **é** a imagem — sem reflow. `Ctrl+Shift+Q` liga a leitura **quadro a quadro**: um painel por vez ocupando a coluna inteira, e a página só vira depois do último. Os quadros são detectados em segundo plano e listados no painel lateral |
| **Revista** | Mantém a diagramação original (colunas, layout complexo) |
| **Manual** | Passo a passo, destaque para "Atenção:", "Cuidado:", "Importante:" |

**Camada 2 — Categoria** (Computação, Engenharia, Direito, História…): só
organiza a estante — filtro e identificação no cartão. **Não altera a leitura.**

Um livro pode ser `Renderização: Programação` + `Categoria: Computação`, ou
`Renderização: Técnico` + `Categoria: Engenharia`, ou `Renderização: Prosa` +
`Categoria: Literatura`.

Tudo em `Ctrl+P → Este livro`. A detecção é automática e usa só medidas do
arquivo (fração monoespaçada, fontes de fórmula, área de imagem, colunas,
densidade de títulos) — nunca o título, porque "Cálculo I" pode ser uma
apostila digitalizada e "Django" pode não ter uma linha de código em texto.

### Realce de código

14 linguagens — Python, JavaScript, TypeScript, Java, C#, PHP, Ruby, Go, Rust,
SQL, HTML, CSS, JSON, YAML e shell — cada uma com sua sintaxe de comentário
(`#`, `//`, `--`, `<!-- -->`). Trechos curtos (`manage.py runserver`) herdam a
linguagem dominante do livro por votação.

**Copiar e recolher aparecem ao passar o mouse sobre o bloco**, como num
editor, ancorados no canto superior direito dele. Só os do bloco apontado —
sempre visíveis, numa página com cinco trechos eram dez ícones flutuando sobre
o texto. O código sai limpo: sem `>>> `, sem `$ `, sem números de linha.
`Ctrl+Shift+C` copia todos os blocos da página de uma vez.

## Organização em pastas

A estante funciona como um explorador de arquivos: pastas aninhadas sem limite
de profundidade, e cada livro mora em **uma** pasta.

```
📚 Todos os livros
📄 Sem pasta                  ← livros ainda não organizados
📁 Estudo de Python
   📁 Django
   📁 Ciência de Dados
📁 Faculdade
   📁 Cálculo I
   📁 Programação Orientada a Objetos
```

- **Nova pasta** pelo `＋` da barra lateral, ou **Nova subpasta** no menu `⋯`
  de qualquer pasta
- **Mover** livros e pastas pelo menu `⋯` → escolhe o destino na árvore
- **Renomear livro** no menu `⋯`: PDFs sem metadado caem no nome do arquivo,
  que às vezes é só um número
- **Incluir subpastas** (interruptor no topo): abrir *Faculdade* mostra os
  livros de todas as matérias de uma vez
- **Recolher o menu de pastas** pelo `‹` no topo da árvore: a estante ganha a
  largura inteira e a navegação continua pelo seletor de pastas. O `☰` traz a
  árvore de volta
- PDFs adicionados entram na **pasta que está aberta**
- **Excluir uma pasta nunca apaga livros** — eles voltam para "Sem pasta"
- Digitar no filtro busca em **toda a biblioteca**, ignorando a pasta atual, e
  cada resultado mostra em que pasta está

Em janela estreita a árvore vira um seletor suspenso, para não comer a largura
útil da leitura, e os livros passam a ser listados **um embaixo do outro** —
capa pequena à esquerda, título, progresso e ações na mesma linha. Em meia tela
o cartão em pé mostrava um livro de cada vez; deitado, mostra a estante toda.

## Estudo

| Atalho | O que faz |
| --- | --- |
| `Ctrl+F` | Busca no **livro inteiro** · `F3` próximo resultado |
| `Ctrl+B` | Sumário, marcadores e notas |
| `Ctrl+H` | Grifar a seleção |
| `Ctrl+N` | Anotar a página |
| `Ctrl+D` | Marcar a página |
| `Ctrl+I` | Assistente de estudo |
| `Ctrl+L` | Ler a página em voz alta |
| `Ctrl+E` | **Exporta** grifos, anotações e marcadores para Markdown, agrupados por capítulo |

A anotação (`Ctrl+N`) é salva sozinha ao fechar com `Esc` ou no X — só o
botão Cancelar descarta.

Selecionar texto faz surgir uma barra flutuante com grifar, apagar grifo,
copiar, anotar e enviar ao assistente.

**Grifos em quatro cores** — a cor do tema (`Ctrl+H`) e as bolinhas verde, azul
e laranja ao lado do botão de grifar. O significado é seu (definição, dúvida,
exemplo…). Grifar por cima de um grifo troca a cor dele sem perder o cartão de
revisão, e a exportação para Markdown leva a cor junto (🟢 🔵 🟠).

**Meta diária de leitura** — em *Revisão e estatísticas* (`Ctrl+R`) →
Estatísticas, escolha quantos minutos por dia quer ler. A aba mostra o
progresso de hoje, em quantos dias do mês a meta foi cumprida e a linha da
meta no gráfico; durante a leitura, um aviso aparece uma única vez no dia,
quando a meta é atingida.

---

## Leitura em voz alta

Usa a síntese que já vem no Windows — nada a instalar. Em **⚙ Configurações →
Voz**: escolha da voz, velocidade, tom e **volume até 200%**.

O mecanismo do Windows para em 100% e ainda assim sai baixo, porque a narração
tem sessão própria no mixer. Acima disso o áudio é sintetizado em arquivo,
normalizado pelo pico e amplificado com limitador — sobe bastante sem distorcer.
Esse preparo leva alguns segundos numa página inteira e acontece **em segundo
plano**: a leitura continua rolando enquanto o áudio é preparado.

---

## Ler no celular

Continue no celular o livro que você estava lendo no computador — sem
instalar aplicativo, sem conta e sem internet. O Lumina abre um pequeno
servidor **dentro da sua rede Wi‑Fi** e o celular lê pelo navegador.

1. No computador, clique no ícone de celular no topo da estante (**Ler no celular**) e ligue a chave.
2. Aponte a câmera do celular para o **QR Code** (ou digite o endereço
   mostrado). Os dois aparelhos precisam estar no mesmo Wi‑Fi.
3. Na primeira vez o Windows pergunta se o Lumina pode usar a rede: escolha
   **Permitir**.

No celular aparece a mesma estante, com capas, progresso, busca e o atalho
**Continuar lendo**. Dá para ordenar os livros (recentes, título, autor ou
progresso) e ver só os de uma pasta. O leitor é feito para o toque:

- texto recomposto para a largura da tela, com as figuras no lugar e o código
  com realce (rolando de lado, sem quebrar a página);
- **rolagem ou páginas**: em "Aa", escolha entre rolar o texto ou virar
  páginas tocando nas laterais da tela (ou deslizando o dedo);
- **tela cheia**: o botão no canto do rodapé esconde a barra do navegador. No
  iPhone, use Compartilhar › **Adicionar à Tela de Início** — o Lumina passa a
  abrir em tela cheia, como um aplicativo;
- **busca no livro** (lupa): não diferencia acentos nem maiúsculas, mostra o
  trecho e a página de cada resultado e leva até ele com um toque;
- **marcadores**: o ícone de fita no topo marca ou desmarca a página;
- **grifos**: selecione um trecho e escolha a cor; toque num grifo para trocar
  a cor ou apagar. Os grifos e as notas feitos no computador aparecem aqui, e
  os feitos no celular aparecem no computador (e na revisão);
- **notas**: o lápis no rodapé abre a nota da página, para escrever, editar
  ou apagar; ela aparece na hora no computador;
- **revisão**: o botão **Revisar** da estante mostra quantos cartões vencem
  hoje e abre a revisão espaçada, com o mesmo agendamento do computador;
- **ouvir** (fones): o celular lê em voz alta com a voz do próprio aparelho,
  destaca o parágrafo que está lendo e segue pelas páginas. A velocidade
  vai de 0,8× a 2×. A voz depende do celular — se ele não tiver voz em português
  instalada, o botão não aparece ou a leitura sai com sotaque;
- temas claro, sépia, escuro e noturno (ou seguindo o do aparelho), tamanho da
  letra, entrelinha, quatro fontes, margens, espaço entre parágrafos,
  alinhamento, hifenização e um controle para **reduzir o brilho** além do
  mínimo do aparelho — as escolhas ficam guardadas no celular;
- sumário com as abas **Marcadores** e **Grifos**, barra de progresso com
  salto para qualquer página, notas de rodapé num toque e figuras em tela
  cheia com zoom de pinça;
- um toque no meio da tela esconde ou mostra os controles; ao rolar, eles
  somem sozinhos.

Pelo endereço da internet (abaixo), "Aa" tem a opção **Manter a tela
acesa durante a leitura**. Pelo Wi‑Fi de casa o navegador do celular não deixa uma página
impedir a tela de apagar: para leituras longas (ou para ouvir o livro),
aumente o tempo de bloqueio de tela nos ajustes do aparelho.

**A posição é a mesma nos dois lados**: a página em que você parou no celular
é a que o computador abre, e vice-versa. O tempo lido no celular também entra
nas estatísticas e na meta diária.

Livros digitalizados (só imagem) aparecem como páginas — ou como texto, se o
OCR do Windows estiver disponível. PDF com senha abre no celular se a senha já
tiver sido lembrada no computador.

### Privacidade e segurança

- O servidor fica **desligado** até você ligar e só existe enquanto o Lumina
  está aberto. Pelo Wi‑Fi nada sai da sua rede: nenhum serviço externo é
  chamado (o acesso pela internet, abaixo, é uma escolha à parte).
- **Só entra aparelho pareado pelo QR code.** O código do QR vale para um
  aparelho só e por 10 minutos; depois de usado, a janela mostra outro.
- Cada aparelho recebe a **sua própria chave**, guardada onde nenhuma página
  consegue ler. Ela **troca sozinha** a cada hora de uso. Se uma chave já
  trocada reaparecer (sinal de que foi copiada), o aparelho é bloqueado na
  hora e o computador avisa.
- A janela **Ler no celular** lista os aparelhos que podem entrar, com
  **Remover** em cada um e **Desconectar todos**. Aparelho sem uso por 30
  dias sai da lista. O próprio celular mostra como está conectado e tem
  "Desconectar este aparelho".
- Quem insiste sem chave é barrado por alguns minutos.
- O celular não consegue mexer nos arquivos nem na estante: só lê os livros
  e grava a posição de leitura, os marcadores, os grifos, as notas e as
  respostas da revisão.
- Use em redes de confiança (a de casa). A conversa entre os aparelhos não é
  cifrada (HTTP), como em qualquer serviço local desse tipo.

### Ler fora de casa (acesso pela internet)

Na mesma janela, a chave **Acesso pela internet** cria um endereço público
temporário (https) para a sua biblioteca. Serve para ler pelos dados móveis
ou em outro Wi‑Fi. O computador precisa ficar ligado, com o Lumina aberto.

- Valem as mesmas travas: só entra aparelho pareado pelo QR code da janela.
  O pareamento do Wi‑Fi não vale pela internet, nem o contrário.
- O endereço é fornecido pela Cloudflare (túnel "trycloudflare"), e o tráfego
  passa pelos servidores dela.
- **O endereço muda toda vez que o acesso liga** (ao reabrir o Lumina ou
  reiniciar o computador), e os aparelhos pareados pela internet precisam ler
  o QR code de novo. Deixado ligado, o acesso volta ligado quando o Lumina
  abre, e a janela avisa **"O endereço da internet mudou"** com o botão
  **Mostrar QR code**.
- Na primeira vez o Lumina baixa o programa de túnel da Cloudflare (55 MB),
  da página oficial, e só o aceita se o arquivo conferir com o publicado.
- Ele fica ligado enquanto o Lumina estiver aberto (só entra quem leu o QR
  code) e o ícone de celular da estante fica aceso enquanto a internet estiver
  ligada. Para fechar a porta, desligue em **Ler no celular**.

**Endereço fixo (opcional).** Com uma conta gratuita na Cloudflare e um
domínio cadastrado nela, o endereço deixa de mudar: o celular é pareado uma
vez e o atalho da tela inicial funciona sempre.

1. No painel da Cloudflare, abra **Zero Trust › Networks › Tunnels** e crie
   um túnel.
2. Em **Public hostname**, escolha o endereço (por exemplo
   `ler.seudominio.com`) e aponte para o serviço HTTP `localhost:8765`.
3. No Lumina, em **Ler no celular › Usar um endereço fixo…**, cole o endereço
   e a chave do túnel (o texto comprido que começa com `eyJ`). A chave fica
   cifrada neste computador.

Com endereço fixo, o acesso pela internet volta ligado quando o Lumina abre
e não desliga sozinho.

### Ler sem o computador (livros baixados)

Pelo endereço da internet, "Aa" tem **Baixar este livro**: o livro fica guardado no próprio celular e abre mesmo com o computador
desligado ou fora de alcance.

- A posição, os marcadores, os grifos e as notas feitos assim ficam numa
  fila e são enviados sozinhos quando o computador volta.
- A estante do celular ganha a linha **Ler sem o computador**, com o tamanho
  de cada livro e a opção de remover um ou todos. O limite é de 1 GB.
- Remover o aparelho no computador ou tocar em "Desconectar este aparelho"
  apaga os livros baixados.
- Busca no livro e revisão precisam do computador ligado.
- Os livros baixados ficam presos ao endereço em que foram baixados. Como o
  endereço temporário muda toda vez, isso funciona bem de verdade com o
  **endereço fixo**. Pelo Wi‑Fi de casa (http) o navegador não permite
  baixar.

Não abriu? Confira se os dois estão no mesmo Wi‑Fi (e não na rede de
convidados), se a rede do computador está marcada como **Privada** no Windows
e se nenhuma VPN está ligada. Com mais de uma rede no computador, a janela
deixa escolher qual endereço mostrar.

---

## Conversar com o livro

Pergunte sobre o livro aberto e a resposta sai **do texto dele**, com as
páginas de origem e um botão para saltar até lá.

A regra da arquitetura é: **o Lumina responde, a IA escreve.** Quem decide o
que é verdade é um índice do livro — determinístico e auditável, sem modelo
nenhum. O modelo entra depois, só para redigir o que o índice já encontrou.
Ele nunca pesquisa e nunca preenche lacuna.

Isso existe por uma medição. Perguntado sobre algo fora do material que
recebeu, e mandado explicitamente a dizer "não sei", o modelo de 0,5B levou
50 s para inventar uma classe inexistente e entrou em loop. Dentro do
material, respondeu certo em 12 s. A diferença entre útil e perigoso é
inteiramente ter ou não ter o texto em mãos.

### O Guardião

A busca devolve uma confiança **absoluta** (não relativa ao melhor resultado —
esse era o erro óbvio, que daria nota máxima até quando o livro não fala do
assunto):

| Confiança | O que acontece |
|---|---|
| ≥ 0,70 | o livro cobre — a IA redige, citando as páginas |
| 0,45–0,70 | o livro toca no assunto — mostra os **trechos crus**, sem IA |
| < 0,45 | "Não encontrei essa informação neste livro" — não inventa |

Medido no livro de Django da estante: perguntas cobertas ficaram entre 0,60 e
1,00; perguntas de fora, entre 0,00 e 0,33.

### O Verificador

Depois de o modelo escrever, todo identificador técnico da resposta
(CamelCase, snake_case, ALL_CAPS) é procurado nos trechos de origem. Citou um
nome que não estava lá? A resposta é descartada e os trechos aparecem crus.

### E quando a pergunta não é sobre o livro?

Um roteador decide o destino **sem consultar IA** — regex sobre a pergunta,
instantâneo e previsível (7/7 nos testes):

- `O que é uma ForeignKey?` → **livro**
- `Rodei manage.py migrate e deu OperationalError` → **IA** (conhecimento geral)
- `O livro fala de QuerySet mas meu código deu AttributeError` → **híbrido**,
  com as duas metades separadas e rotuladas

Toda resposta é rotulada com a origem. Você sempre vê se aquilo veio do livro
ou da cabeça do modelo.

### Busca unificada (Ctrl+F)

Não existem mais duas buscas. `Ctrl+F` usa o índice e devolve tudo num painel
só, marcando **como** cada resultado foi achado:

| Marca | Origem |
|---|---|
| (sem marca) | a palavra está escrita ali |
| `~` | mesmo assunto, outras palavras |
| `≈` | conceito relacionado |

Digitar `relacionamento entre tabelas` acha os trechos de `ForeignKey`,
`OneToOneField` e `ManyToManyField` — sem que nenhuma dessas palavras tenha
sido digitada. A expansão vem de uma tabela de co-ocorrência montada na
indexação (não é grafo, não é embedding): conceitos que aparecem juntos num
bloco ficam ligados, e palavras comuns ganham uma ponte para os conceitos com
que convivem. É o que traduz "consulta" em `QuerySet`.

O resultado literal vem sempre primeiro — quem digita uma palavra exata quer
vê-la — mas ordenado por relevância, com o bloco que **define** o termo na
frente do que só o repete.

### Conversa contextual

O assunto se mantém entre perguntas:

```
O que é uma ForeignKey?          → conf 1,00, páginas 43/44/56
E como ele funciona?             → herda "ForeignKey"
Tem exemplo?                     → ainda ForeignKey
E qual a diferença para OneToOne? → ainda ForeignKey, agora com OneToOne
```

Herda o **assunto**, não a pergunta inteira. Acumular a frase toda parecia
óbvio e degradava a busca a cada troca — a confiança caía de 1,00 para 0,55 em
duas perguntas, porque "como", "exemplo" e "funciona" diluem a cobertura. A
resposta mostra o que foi entendido, para você conferir.

### O índice

Blocos de 300–700 caracteres (não páginas: uma página mistura três assuntos),
com página, capítulo, tipo e conceitos. TF-IDF com reranker por cobertura —
sem embeddings, que exigiriam um segundo modelo e minutos de inferência.

Sobe em segundo plano ao abrir o livro, **começando pela página onde você
está**, e fica em cache: 321 páginas → 607 blocos em 2 s, 157 KB em disco. Da
segunda abertura em diante, instantâneo.

---

## Assistente de estudo

Fila com queda automática: **quem você escolher → os demais como reserva →
modo offline**. Se um falhar (sem rede, chave inválida, cota estourada), o
próximo assume — o botão Processar nunca fica sem resposta.

### IA local, sem configurar nada

Não precisa de chave, de cadastro nem de instalar programa separado. O leitor
resolve sozinho, em três degraus:

1. **Já existe um servidor na máquina?** Ollama, LM Studio, Jan e LocalAI são
   procurados nas portas padrão. Achando um, ele usa **o menor modelo que
   aquele servidor tiver** — resumir e listar conceitos não pede raciocínio
   longo, e um modelo pequeno responde em ~1 s onde um de 7B levaria quase um
   minuto em CPU. Zero download.
2. **Não existe?** Um botão em ⚙ Configurações baixa o motor (17 MB) e um
   modelo de 0,5B (380 MB) para `%APPDATA%\Lumina\ia`. Uma vez só. Dali em
   diante funciona offline.
3. **Não quis instalar?** O modo extrativo responde assim mesmo.

O modelo roda em processo separado e **sobe só na primeira pergunta**,
desligando sozinho após dez minutos parado — 600 MB não ficam presos por causa
de um assistente que talvez não seja usado hoje.

Em **⚙ Configurações → Assistente de IA** dá para escolher quem responde
primeiro. Se você tem chave de API mas prefere que nada saia da máquina,
escolha **IA local** e a chave vira só reserva.

O modo offline não usa rede nem chave: faz resumo por frequência de termos,
extrai conceitos com bigramas, monta flashcards a partir de frases de definição
e responde perguntas por busca extrativa.

### Ler o conteúdo da janela ao lado

O nome do programa diz pouco — o navegador serve tanto para um vídeo de cálculo
quanto para um tutorial de Python. Ligando **⚙ → Contexto → "Ler o texto das
janelas ao lado"**, o Lumina lê o texto real daquela janela e acerta o assunto.

Não é OCR e não captura imagem da tela: o texto vem da **árvore de
acessibilidade do Windows**, a mesma que os leitores de tela usam — texto
exato, em milissegundos. Medido: **5 acertos em 6, em 0,6 ms**, contra 2 em 6
adivinhando pelo nome do programa. A classificação é por regras, não por IA —
com o mesmo texto, o modelo de 0,5B acertou 2 e levou 400 ms.

A leitura é feita **quando você troca de janela**, não a cada segundo, e roda
em segundo plano (20–240 ms). O texto lido nunca vai para disco nem para
servidor: vive 45 segundos em memória e é descartado.

Interruptor **separado** do resto do contexto, e desligado de fábrica: aceitar
"veja qual programa está aberto" não é aceitar "leia o que está escrito nele".

**Com o VS Code ao lado:** o título da janela já basta (`views.py — projeto`
→ programação, Python). O conteúdo do editor o VS Code só publica com o modo
leitor de tela dele ligado (`Shift+Alt+F1`); sem isso, o Lumina lê o
explorador de arquivos, as abas e o terminal.

### O palpite da IA na detecção de contexto

Quando as regras, o perfil do livro e a sua memória de escolhas **empatam**, o
modelo local dá um palpite. Só aí — nos casos já decididos ele nem é
consultado, porque gastaria 0,2 s para repetir o que uma tabela já sabia.

O palpite se apresenta como palpite: *"code.exe ao lado, mas as pistas se
dividiram. A IA local apostaria em modo Programação — testar?"*. Medido com o
0,5B, esse desempate acerta perto de metade das vezes, e é por isso que ele
nunca vira certeza nem se aplica sozinho.

**Toda aplicação é um teste.** Depois de aceitar, a mesma barra vira
*"aplicado · não gostou?"* com **Desfazer** por 20 segundos — modo, categoria
e cores voltam ao que eram. Desfazer também ensina: aquele modo para de ser
sugerido para aquele programa.

Trocou a janela do lado? Ele sugere de novo, para a nova — inclusive ao voltar
para uma que você já tinha recusado antes.

O modelo consultado é **sempre o local**, nunca a chave de API: isto roda a
cada poucos segundos enquanto você lê, e mandar o título das suas janelas para
um servidor a cada volta seria indefensável.

---

## Seus dados

Tudo em `%APPDATA%\Lumina\`:

- `meu_leitor.db` — biblioteca, progresso, grifos, notas, marcadores
- `capas_cache\` — miniaturas

Abrir um PDF pelo **"Abrir com → Lumina"** do Windows (ou arrastá-lo sobre o
`.exe`) já adiciona o livro à estante e abre na leitura.

### Backup e restauração

Em **⚙ Configurações → Sobre → Seus dados**:

- **Fazer backup…** grava um único `.zip` com progresso, grifos, anotações,
  marcadores, cartões de revisão, pastas, preferências e capas. Os livros em
  si (PDF/EPUB) não entram — são grandes e já estão em outro lugar — e as
  chaves de API e senhas de PDF também não: elas são cifradas para a sua conta
  do Windows e um `.zip` é feito para circular.
- **Restaurar…** confere o arquivo, mostra o que há nele e agenda a troca para
  a próxima abertura do Lumina. A biblioteca anterior fica guardada em
  `meu_leitor.antes-da-restauracao.db`, e as chaves de API do computador
  atual são mantidas.

Trocou de computador? Restaure o backup e adicione os livros de novo (ou
reaponte o caminho na estante): como cada livro é reconhecido pelo conteúdo,
progresso e grifos reaparecem.

Atualizar o `.exe` **não** apaga nada. Livros são identificados pelo conteúdo do
arquivo, então mover ou renomear o PDF preserva progresso e anotações. Se o
arquivo sumir, a estante oferece reapontar o caminho sem perder o histórico —
e avisa se o arquivo escolhido for outra edição, porque os grifos cairiam no
lugar errado.

Bases da versão 1.0 (`biblioteca.json`, `config.json`) são importadas
automaticamente na primeira execução.

---

Arquitetura e decisões de implementação: veja `structure.txt`.
