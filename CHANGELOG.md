# Changelog

## 2.12 — 2026-12-28

### Celular: nada mais se perde
- **Livros baixados não somem** quando a internet cai no meio de uma resposta.
  Antes a estante parecia vazia e tudo o que estava baixado era apagado.
- **Olhar o celular não volta mais a página do computador.** Só virar a página
  no celular muda a posição.
- O livro baixado abre, sem o computador, na última página lida (antes voltava
  à página do dia do download), e a leitura feita sem o computador não perde
  mais para um livro que só ficou aberto nele.
- Marcador, grifo ou nota feitos sem o computador ficam guardados se ele
  estiver ocupado ou com o disco desconectado, em vez de serem descartados.
  O grifo é conferido pelas palavras, não só pela posição.
- Editar uma nota no celular não apaga mais a versão mais nova do computador:
  as duas ficam.
- Com o mesmo livro aberto no computador, ele avisa em que página o celular
  está e oferece ir para lá.
- O QR code acompanha a troca de rede, e o endereço da internet que cai volta
  sozinho. Download que falha no meio tenta de novo antes de desistir.

### Abrir livros mais rápido
- Com o programa parado, o Lumina deixa os livros da estante preparados, em
  segundo plano e com prioridade baixa. A primeira abertura de um livro
  escaneado caiu de 2,3 s para 0,8 s, e a de um EPUB grande, de 1,2 s para
  0,6 s.
- EPUB com fonte que não podia ser convertida ("Trilogia das Almas") agora é
  preparado como os outros. A cópia guarda as letras certas das ligaduras e
  os hifens que só existem para quebrar a linha.
- Estante com centenas de livros aparece logo e se completa aos poucos: com
  315 livros, 0,9 s em vez de mais de 9 s de janela parada.

### Busca e assistente
- A busca acha **palavra partida no fim da linha** ("progra-/mação"), palavra
  com ligadura ("ﬁltro"), palavra sem acento e trechos curtos, como títulos de
  parte.
- **Livro escaneado:** a busca e o assistente passam a ver o livro inteiro.
  Antes o índice ficava para sempre só com as páginas reconhecidas nos
  primeiros segundos.
- "O que é IA?" e "O que é o for?" encontram resposta: siglas e palavras de
  código curtas eram ignoradas.
- "Como resolver uma equação?" procura primeiro no livro, e uma pergunta com
  assunto próprio não arrasta mais o assunto da anterior.
- A IA local de 1B ou 1,5B continua escolhida depois de reabrir o programa.

### Leitura no computador
- Com o cursor no texto, PageDown e as setas não pulam mais trechos sem ler.
- Duas folhas: teclas, grifos, figuras e notas funcionam também na da direita.
- Clicar num resultado da busca leva ao trecho, não só à página.
- Ctrl+Z num grifo removido devolve também o cartão de revisão, com o
  histórico. Abrir duas vezes a nota da mesma página não perde mais texto.
- O teclado volta a funcionar depois de fechar o painel ou apertar F11.
- Trocar o modo de exibição mantém o lugar da leitura.
- Rolagem automática e leitura em voz alta contam como tempo de leitura.
- Dá para perguntar ao assistente sobre um termo curto selecionado.

### Texto dos livros
- **Livro escaneado:** a parte recuada de um programa entra no recorte, e os
  pedaços da mesma linha não saem mais embaralhados. No "Python para análise
  de dados" os sinais de defeito caíram de 38 para 14.
- Frase que continua numa linha centralizada não é mais partida (de 191 para
  151 sinais nos nove volumes de Lord of the Mysteries).

### Por dentro
- **Registro de erros** em Configurações › Sobre: o que der errado fica
  anotado num arquivo, só neste computador.
- Vários livros abertos de uma vez pelo Windows não abrem mais vários Luminas.
- Fechar o livro ou o programa encerra mesmo o reconhecimento de texto.
- Preferência ou resposta de revisão que não pôde ser gravada não se perde em
  silêncio.

## 2.11 — 2026-12-28

### Livro técnico (PDF feito no InDesign ou no Word)
Medido com `tools/verificar_motor.py` em todos os livros da estante, antes e
depois. No "Mãos à Obra: Aprendizado de Máquina" os sinais de defeito caíram
de 375 para 70; nos outros livros nada mudou. As regras valem para qualquer
livro que entrar, não só para esse.
- **Rodapé com o número da página e o nome do capítulo** ("110 | Capítulo 4:
  Treinando Modelos") não aparece mais no meio do texto. Ele escapava porque
  o nome muda a cada capítulo; agora o que denuncia o rodapé é o número da
  página, conferido com as páginas vizinhas. Estava em 521 das 577 páginas
  desse livro.
- **Listas com bolinha dobrada** ("••", a bolinha composta em duas fontes)
  viram listas de verdade, um item por linha, em vez de um parágrafo só.
- **Equação composta na fonte do texto** entra como recorte da página,
  exatamente como impressa; antes saía partida em título, notas soltas e
  parágrafo. É reconhecida pela forma (letras gregas, índices e expoentes,
  variáveis em itálico), nunca em linha de programa nem em item de lista. A
  legenda "Equação 4-1." continua sendo texto; o número do passo ("1.",
  "2.") e o limite do somatório entram no recorte.
- **Nomes escritos por cima dos gráficos** ("PIB per capita", "Satisfação de
  vida", os países) entram na figura em vez de soltos antes da legenda (92
  das 200 figuras do livro). Continuam valendo para a busca e a leitura em
  voz alta.
- A figura com moldura não aparece mais duas vezes seguidas.
- Caracteres de controle (um deles abria cada nota de rodapé) não aparecem
  mais como quadradinhos.
- **Acentos estragados pelo arquivo** ("HistÃ³rias" em vez de "Histórias")
  são consertados no título, no autor e no texto. Corrigido o título do
  volume 9 de Lord of the Mysteries; nenhum texto certo da biblioteca muda.

### Livro escaneado com texto escondido (OCR do próprio arquivo)
Medido no "Introdução à Programação com Python", página foto com texto
invisível por baixo: os sinais de defeito caíram de 211 para 16 (quase todos
os que sobram são erros do OCR do próprio arquivo). Vale para qualquer
livro escaneado desse tipo.
- **Programas, tabelas e telas** aparecem como recorte da página, do jeito
  que foram impressos, em vez de linhas embaralhadas com as letras trocadas
  pelo OCR ("tf" no lugar de "if"). O programa inteiro vira um recorte só;
  a frase do texto que fica ao lado continua sendo texto. A tabela que
  continua na página seguinte, sem legenda, também é reconhecida. Telas e
  desenhos são achados pela legenda ("Figura 2.3").
- **Cabeçalho e número da página** não aparecem mais no meio do texto. A
  sujeira do papel (pontinhos) não esconde mais o cabeçalho.
- **Recortes sem a sombra do verso:** o fundo do papel fica branco e a tinta
  da outra face da folha some.
- O texto continua valendo para a busca e a leitura em voz alta. Letras que o
  OCR do arquivo errou ou perdeu na dobra da página não têm como ser
  recuperadas sem refazer o OCR.

### Outros consertos
- **Páginas de cabeça para baixo no arquivo** (giradas pelo PDF, como as
  últimas do livro de Python) eram lidas de trás para frente. Agora saem na
  ordem certa, em qualquer livro.
- **Aviso de versão nova:** da 2.6 à 2.10, o Lumina só procurava atualização
  sozinho se o leitor de celular estivesse ligado. E, mesmo com ele, só ao
  abrir: quem deixa o Lumina aberto por dias não via a versão nova. Agora ele
  procura uma vez por dia, com ou sem celular e também com o programa aberto.
- **Dias de leitura impossíveis:** versões antes da 2.6 somavam o tempo do
  livro esquecido aberto (houve um dia de 147 horas). O dia com mais de 16
  horas passa a valer o tempo que você costuma levar para ler aquelas
  páginas, e o total do livro perde a diferença. O cartão do livro e as
  Estatísticas param de mostrar horas que não existiram.
- **Ferramenta de medição do assistente:** a opção `--reescrever` mede a busca
  com palavras sugeridas pela IA local. Medida e deixada desligada no
  programa: ganhou pouco (de 49% para 56% nas perguntas de leitor) e dobrou os
  trechos sem relação mostrados para perguntas de fora do livro.

## 2.10 — 2026-12-28

### Assistente de estudo
Melhorias medidas com um conjunto de perguntas de resposta conhecida (método
dos capítulos 2 e 3 do "Mãos à Obra: Aprendizado de Máquina", de Géron): 10
livros e cerca de 850 perguntas.
- **Trecho certo em primeiro lugar com mais frequência** (de 57% para 69%):
  as páginas do sumário e do índice remissivo, que citam todos os títulos,
  não passam mais na frente da explicação. Uma linha do sumário também não é
  mais tomada como "definição" de um conceito.
- **Outras formas da palavra contam:** "agrupar" acha "agrupando" e
  "agrupamento", valendo um pouco menos que a palavra exata. Perguntas
  escritas com as próprias palavras do leitor são recusadas menos vezes.
- **Guardião recalibrado pela curva precisão × revocação:** com nota a partir
  de 0,40 (antes 0,45) o assistente mostra os trechos do livro em vez de dizer
  "não encontrei"; nenhuma pergunta de fora do livro chega à nota em que a IA
  redige.
- **Revisão que aprende com você:** cada resposta de cartão (no computador
  ou no celular) passa a ser guardada. Com 150 revisões espaçadas, uma
  regressão logística treinada no seu histórico prevê a chance de você
  lembrar e marca a próxima revisão quando ela cair a 90%. Ela só é usada se,
  nas suas respostas mais recentes (guardadas para conferir), acertar melhor
  que o SM-2; o intervalo fica entre metade e o dobro do SM-2. Até lá tudo
  continua igual, e as Estatísticas dizem quantas revisões faltam.
- **Tempo de leitura no seu ritmo:** "~N min restantes" e "capítulo: ~N min"
  usam a sua velocidade medida, neste livro e nos outros; sem leitura
  registrada, continuam os 220 palavras por minuto de antes. Dias de livro
  aberto parado ou com valores absurdos são descartados.
- Um cartão acertado dezenas de vezes seguidas não trava mais a revisão (o
  intervalo tem teto de 100 anos).
- **Ferramenta de medição:** `tools/avaliar_assistente.py` mede acertos,
  recusas e a curva em qualquer livro (estante só para leitura) e compara duas
  versões; `tools/perguntas_assistente.json` guarda perguntas escritas com
  palavras de leitor para três livros.

## 2.9.2 — 2026-12-28

### Ler no celular
- **Acesso pela internet sempre ligado:** o endereço temporário não desliga
  mais sozinho depois de 8 horas sem uso e volta ligado quando o Lumina abre
  (se você o deixou ligado). Antes o celular perdia o computador sem aviso.
- **Aviso de endereço novo:** quando o Lumina reabre, o endereço temporário
  muda; a janela avisa "O endereço da internet mudou: o celular precisa ler o
  QR code de novo" com o botão **Mostrar QR code**.

## 2.9.1 — 2026-12-15

### Leitura sem travar
- **Livro grande não congela mais a tela na primeira abertura:** a montagem
  do índice de busca, da lista de capítulos e das figuras roda em segundo
  plano cedendo a vez para a tela, e o rodapé é redesenhado no máximo uma vez
  por segundo enquanto o índice avança. Medido num livro de 2.152 páginas: a
  pior travada caiu de 10 s para 0,6 s.
- **EPUB aberto logo depois de importar:** enquanto o livro ainda está sendo
  preparado, a varredura de capítulos e o índice de busca esperam. Antes
  cada um abria o EPUB inteiro de novo, congelando a tela por alguns segundos
  a cada vez.
- **O livro aberto passa na frente** dos outros que esperam preparo, e o
  preparo roda com prioridade baixa: a leitura vem primeiro.
- O aviso "Livro preparado" chegava só quando o livro não tinha vindo da
  importação; agora chega sempre.

### Páginas de imagem
- **Capa, sinopse desenhada e artes ficam como imagem** em livros de texto
  digital. O reconhecimento de texto (OCR) lia letreiros decorativos como
  palavras erradas ("mt!lstério$", logotipos como títulos) e, feito na hora
  de mostrar a página, deixava a leitura lenta.

### Índice de busca
- Os resultados da busca citam o capítulo certo mesmo quando a lista de
  capítulos fica pronta depois do índice (antes tudo caía em "Começar").
- O rodapé mostra o capítulo atual assim que a lista de capítulos fica
  pronta, sem precisar fechar e reabrir o livro.

## 2.9 — 2026-12-15

### Leitura (motor de texto)
Correções vindas de romances convertidos de PDF para EPUB (e dos PDFs deles),
em regras gerais que valem para qualquer livro.
- **Capítulos reconhecidos mesmo com a letra do texto:** "Capítulo 1:
  Carmesim" sozinho na linha, centralizado ou com dois-pontos, vira título
  e aparece no índice lateral. Antes o capítulo ficava como parágrafo comum.
- **Índice lateral com os capítulos:** EPUB que traz só uma entrada
  embutida ("Começar") passa a mostrar a lista de capítulos montada pelos
  títulos do livro.
- **Parágrafo partido na troca de página:** a continuação que começa com
  nome próprio ("…no Continente do Norte" | "Reino, Condado de Awwa") volta
  para o mesmo parágrafo, no computador e no celular. Vale para todos os
  livros (Dom Casmurro e Trilogia das Almas também tinham esses cortes).
- **Frase que termina em "de", "da", "que", "com"…** continua no parágrafo
  seguinte mesmo quando ele começa com maiúscula ("da Cidade de" | "Tingen").
- **Linha justificada espalhada no PDF:** a última linha da página, que o PDF
  desenha palavra por palavra ("o seu ……… passado."), volta a ser uma linha
  só, sem partir a frase em dois parágrafos.
- **Sumário sem pontilhado:** página com "CAPÍTULO 40", "CAPÍTULO 41"… em
  sequência é reconhecida como sumário: uma entrada por linha, e o título que
  não coube numa linha volta inteiro.
- **Hífen de prefixo fica:** "recém-formado", "além-mar", "pós-guerra" não
  viram mais "recémformado" quando a linha quebra no hífen.
- O índice de busca e o índice lateral dos livros são refeitos uma vez, em
  segundo plano, para aproveitar as correções.

### Ferramenta de verificação
- Separador de cena ("…", "* * *") não conta mais como número solto.

## 2.8 — 2026-12-08

### Leitura (motor de texto)
Revisão geral de como o Lumina monta o texto dos livros. As regras são
gerais (valem para qualquer livro importado, não para um título específico)
e foram conferidas em 21 livros: os da estante e mais 12 obras livres de
tipos variados (romances, poesia, livros técnicos, artigos científicos).
- **Parágrafos inteiros:** frases que eram cortadas no meio (por linha
  centralizada, mudança de página, fórmula ou símbolo) voltam a ser um
  parágrafo só. Letra capitular não duplica mais a primeira palavra.
- **Cabeçalho e número de folha:** o nome do capítulo repetido no alto das
  páginas e o número da folha saem do texto, e só quando a sequência das
  páginas comprova que são isso mesmo. Número que faz parte do texto ou da
  saída de um programa não é mais apagado.
- **Títulos:** "Capítulo 1" + nome viram um título só; título numerado não
  vira mais item de lista; título grande de abertura em várias linhas fica
  inteiro.
- **Código:** listagens mantêm o recuo, sessões de terminal são reconhecidas
  como código, código e texto não se misturam, e a numeração de linhas da
  listagem não entra no código.
- **Tabelas:** tabela sem grade, apertada ou que continua na página seguinte
  aparece inteira, em vez de células soltas. O texto dela fica guardado junto
  do recorte.
- **Fórmulas, algoritmos e diagramas** que não dá para recompor aparecem como
  imagem da região, sem embaralhar o texto ao redor. Palavras de dentro das
  figuras não são mais descartadas.
- **Figuras e legendas** voltam a andar juntas.
- **Poesia em EPUB:** um verso por linha, número da estrofe separado.
- **Índice remissivo:** uma entrada por linha.
- **Endereços de internet** compostos com espaços voltam a ser um link só;
  verbetes de glossário não são mais cortados no meio; ícones de fonte
  especial não viram caracteres estranhos; restos de hífen de fim de linha
  somem.
- **Livros escaneados:** palavras partidas entre blocos são unidas e tabelas
  sob "Tabela N —" são reconhecidas.

### Ferramenta de verificação
- `tools/verificar_motor.py` passa o motor por livros de verdade (um arquivo,
  uma pasta ou a estante inteira, só para leitura), conta os sinais de texto
  estragado por livro — inclusive página que perdeu texto — e compara duas
  versões do motor para garantir que nada piorou.

## 2.7 — 2026-12-08

### Ler no celular
- **Ler sem o computador:** em "Aa", "Baixar este livro" guarda o
  livro no próprio celular. Ele abre com o computador desligado, e
  a posição, os marcadores, os grifos e as notas feitos assim são enviados
  quando o computador volta. Limite de 1 GB; remover o aparelho ou
  desconectar apaga tudo. Funciona pelo endereço da internet (https), de
  preferência o endereço fixo.
- **Revisão no celular:** o botão "Revisar" da estante mostra quantos
  cartões vencem hoje e abre a revisão, com o mesmo agendamento do
  computador.
- **Notas pelo celular:** escrever, editar e apagar a nota da página; ela
  aparece na hora no computador.
- **Manter a tela acesa durante a leitura:** opção nova em "Aa" (pelo endereço da internet).
- **Aviso ao abrir o Lumina:** se o acesso pela internet estava ligado
  quando o programa fechou, a janela mostra "o celular não alcança o Lumina
  fora de casa" com o botão "Ligar agora", que já abre o QR code novo.
- **Endereço fixo (opcional):** quem tem conta na Cloudflare e um domínio
  pode informar o próprio túnel em "Usar um endereço fixo…". O endereço deixa
  de mudar: o celular é pareado uma vez, o atalho da tela inicial funciona
  sempre e o acesso pela internet volta ligado quando o Lumina abre.
- O ícone de celular da estante fica aceso enquanto a biblioteca está
  alcançável pela internet.
- Endereço temporário esquecido ligado desliga sozinho depois de 8 horas sem
  nenhum acesso de fora.

### Leitura
- **Livros digitalizados:** os títulos de seção aparecem completos
  ("3.4 Conclusão" em vez de só "3.4"), conferidos com o sumário impresso
  do próprio livro; gráficos e tabelas aparecem inteiros, com a legenda
  embaixo, em vez de uma fila de números soltos.
- **Sumário e índice impressos:** cada item fica na sua linha, com o número
  da página.
- **Referências bibliográficas:** cada obra fica no seu parágrafo.
- **Poemas e letras de música** em itálico mantêm a quebra de cada verso.
- Título de capítulo numerado ("1. O texto e a página") em letra grande
  volta a ser título, e não item de lista.

### Outros
- Página do projeto em inglês (`README.en.md`) e demonstração animada.

### Correções
- **Atualização automática:** depois de atualizar, o Lumina novo às vezes não
  abria ("Failed to load Python DLL"). Ele herdava a pasta temporária da
  versão antiga, já apagada. Quem está numa versão até a 2.6.1 ainda pode ver
  o erro uma última vez ao atualizar: basta abrir o Lumina de novo.

## 2.6.1 — 2026-12-08

### Ler no celular
- **Página de conectar com leitor de QR code:** quando o Lumina do computador
  não responde (foi fechado ou o endereço da internet mudou), o aplicativo do
  celular mostra uma página própria com "Ler o QR code", no lugar do erro da
  Cloudflare ou do navegador. A mesma página aparece para o aparelho que foi
  removido ou ainda não foi pareado.
- Ao ligar o acesso pela internet, o QR code do Wi-Fi sai da tela e dá lugar a
  um aviso de espera até o QR code da internet ficar pronto.
- O atalho da tela inicial lembra o endereço novo depois que o QR code é lido
  e passa a levar direto para ele.

## 2.6 — 2026-12-08

### Recursos novos
- **Grifos em cores:** além da cor do tema, verde, azul e laranja — nas
  bolinhas da barra de seleção. Grifar por cima de um grifo troca a cor dele.
  As cores saem na exportação em Markdown.
- **Meta diária de leitura** (10 a 60 min) na tela de revisão, com linha da
  meta no gráfico e aviso discreto quando ela é cumprida.
- **Backup e restauração** (Configurações › Sobre › Seus dados): um arquivo
  com a estante, grifos, notas, cartões e capas. Chaves de API e senhas de
  PDF nunca entram no backup; a restauração guarda o banco anterior.

### Ler no celular
- Ícone de celular no topo da estante: o Lumina liga um pequeno servidor na
  rede de casa e mostra um QR code. O celular abre, no navegador, a estante
  e um leitor feito para toque (rolagem contínua, temas claro/sépia/escuro,
  fonte e entrelinha, sumário, salto de página, imagens em tela cheia).
- A página em que você parou é a mesma no computador e no celular.
- **Tela cheia** no celular (botão no rodapé do leitor; no iPhone, pelo
  "Adicionar à Tela de Início") e leitura imersiva: as barras somem ao
  rolar e voltam com um toque no meio da tela.
- **Busca dentro do livro**, sem diferenciar acentos nem maiúsculas: a lista
  mostra o trecho e a página, e o toque leva ao lugar com o termo destacado.
- **Marcadores, grifos e notas** são os mesmos do computador: marque a
  página, grife selecionando o texto (quatro cores), troque a cor ou apague
  com um toque, e veja tudo nas abas "Marcadores" e "Grifos" do sumário.
- **Ouvir:** o celular lê o livro em voz alta com a voz do próprio aparelho,
  destacando o parágrafo e seguindo pelas páginas, com velocidade de 0,8× a 2×.
- **Mais opções no "Aa":** leitura em páginas (toque nas laterais ou
  deslize, sem linha cortada) ou em rolagem, margens, espaço entre
  parágrafos, alinhamento, hifenização, mais duas fontes e um controle para
  reduzir o brilho da tela.
- **Estante do celular:** ordenar por recentes, título, autor ou progresso,
  e filtrar pelas pastas da estante do computador.
- O que você marca ou grifa no celular aparece na hora no livro aberto no
  computador.
- **Ler fora de casa:** a chave "Acesso pela internet" cria um endereço
  https temporário (túnel da Cloudflare) para ler pelos dados móveis ou em
  outro Wi-Fi. O endereço muda a cada vez que é ligado e não religa sozinho.
- **Travas de acesso:** só entra aparelho pareado pelo QR code. O código do
  QR vale para um aparelho e por 10 minutos; cada aparelho tem a sua chave,
  que troca sozinha a cada hora de uso; chave já trocada que reaparece
  bloqueia o aparelho e avisa no computador; quem insiste sem chave é
  barrado por alguns minutos. A janela lista os aparelhos, com "Remover" e
  "Desconectar todos". O endereço com código fixo das versões anteriores
  deixou de valer: leia o QR code de novo uma vez.
- Ligou uma vez, fica ligado: o leitor de celular sobe junto com o Lumina
  nas próximas aberturas, até você desligar — o atalho da tela inicial do
  telefone funciona sem abrir janela nenhuma no computador.
- Desligado por padrão; só atende aparelho pareado pelo QR code.

### Aparência
- **Marca nova:** o livro aberto do Lumina no ícone da janela e do
  programa, na abertura, no "Sobre" e no ícone do leitor do celular.
  Configurações, revisão e as demais janelas também levam o símbolo na
  barra de título (antes mostravam um ícone genérico).
- **Cores do livro:** os temas Escuro e Claro usam a paleta da marca —
  azul-marinho do ícone, violeta da lombada, âmbar nos títulos (Escuro) e o
  fundo claro com o azul-marinho do nome (Claro). A barra de progresso
  percorre as cores das páginas, do ciano ao âmbar. Sépia, Noturno e Alto
  Contraste não mudam.
- **Estante:** capas em moldura de tamanho fixo e título com duas linhas
  reservadas — os cartões de uma linha ficam alinhados. Faixa "Continuar
  lendo" no topo, com o último livro em andamento.
- **Sumário:** o capítulo em que a leitura está ganha fundo destacado.
- **Onde estou:** a barra do leitor mostra, ao lado do título, o capítulo
  em que a leitura está; o rodapé diz quanto falta para o capítulo acabar
  ("capítulo: ~6 min"), além do tempo do livro.
- **Painel Aparência (Aa):** mais largo — os textos não saem mais cortados
  — e na ordem de uso: tema, letra, modo de virar a página, e só no fim as
  escolhas de cada livro. Os botões de tema mostram a cor de cada um.
- **Código:** a caixa de código não cola mais no parágrafo de cima.

### Qualidade da leitura (motor de texto)
- Parágrafos de EPUB não saem mais fundidos: o recuo de primeira linha abre
  parágrafo novo.
- O hífen de fim de linha fica quando é da palavra ("usá-la", "chama-se",
  endereços como "getting-started-with-sql") e só sai quando é da quebra.
- Travessão: fala de diálogo é parágrafo, não item de lista; travessão que
  cai no começo da linha no meio da frase não parte mais o parágrafo.
- EPUB: a análise do livro enxergava zero linhas (tamanho de página
  infinito) — títulos, listas e diálogo passam a ser reconhecidos.
- Cabeçalho repetido colado no texto: não apaga mais menção de verdade
  ("O Casa do Código Futebol Clube") nem linhas de código que se repetem
  nos exemplos ("var ano = 2012;").
- Busca e índice funcionam em livro escaneado (usam o texto do OCR).
- Capa e páginas só de imagem em livro com texto de verdade saem como
  imagem, em vez de passar pelo OCR e virar texto sem sentido.
- Notas de rodapé com asterisco são notas (não itens de lista) e ficam
  ligadas à chamada; expoentes e índices sem nota viram x², f₇.
- Legendas de figura e tabela ("Figura 3.2 – …") saem como legenda, e não
  coladas no parágrafo vizinho.
- EPUB: mais ligaduras consertadas ("infinito", "Última"). Os EPUBs são
  repaginados uma vez na próxima abertura (mesmas páginas).
- Livro convertido sem estrutura: números de página soltos e cabeçalhos
  repetidos saem do texto; o título da seção volta inteiro quando o
  cabeçalho da página permite ("3.6 Descubra quantos dias…").
- **Tabelas** com grade aparecem como tabela (recorte da página, na cor do
  tema), em vez de células embaralhadas no meio do texto.
- Seção cujo título vinha colado no parágrafo ("2.5" sozinho numa linha):
  o título volta inteiro, lido do sumário impresso do livro, mesmo quando
  o número fica no fim de uma página e o título abre a seguinte.
- Código em letra menor que o texto (sem fonte monoespaçada) é reconhecido
  como código, com o recuo refeito.
- EPUB que não pode ser repaginado abre direto e o Lumina lembra disso: não
  tenta a conversão (demorada) de novo a cada abertura.

### Correções
- Tempo de leitura: para de contar após 5 min sem atividade e é gravado a
  cada minuto (não se perde se o programa fechar de mau jeito).
- Atalhos funcionam com Caps Lock ligado.
- Preferência de tipografia escolhida pela pessoa vence o ajuste automático
  do tipo de livro.
- Remover parte de um grifo mantém o cartão e a cor do restante; grifos
  longos (até 8.000 caracteres) não são mais cortados em 400.
- Reimportar um livro só troca o caminho se o arquivo antigo sumiu; trocar
  por outro arquivo limpa os caches do anterior.
- Fechar o programa fecha antes as janelas filhas (revisão, modais); banco
  inacessível mostra uma mensagem em vez de falhar em silêncio.
- **Uma janela só:** abrir um segundo Lumina (ou "Abrir com" com o programa
  aberto) entrega o livro à janela que já está aberta, em vez de subir duas
  cópias gravando no mesmo banco. Vários arquivos de uma vez entram todos na
  estante. O instalador avisa se o programa estiver aberto.
- Fechar a busca cancela a busca em andamento; a narração para ao fechar o
  livro; a rolagem restaurada não pula para a página errada.

### Desempenho
- Abrir um livro pela segunda vez é imediato: a análise que o Lumina faz
  ao abrir (de 0,4 a 2,6 s, conforme o livro) fica guardada e só é refeita
  se o arquivo mudar ou o programa for atualizado.
- Abertura ~0,7 s mais rápida: a biblioteca de rede só é carregada quando o
  dicionário ou a IA são usados.
- Estante em unidade de rede ou pendrive: conferir se cada arquivo existe e
  percorrer uma pasta solta não param mais a janela.
- Sumário com centenas de entradas abre na hora (montado em lotes).
- Livro escaneado: páginas sem marca d'água não decodificam mais as imagens
  só para compará-las, e a montagem do sumário por títulos desiste cedo
  quando o OCR não distingue títulos (antes levava minutos para nada).

## 2.5 — 2026-12-07

### Revisão de usabilidade (heurísticas de Nielsen aplicadas ao app todo)
- **Desfazer em vez de confirmar:** remover grifo, remover marcador e marcar
  como lido mostram um aviso "… · Ctrl+Z desfaz". Remover só um pedaço de
  um grifo (selecione o trecho) corta o grifo e mantém o resto.
- **O app diz o que está fazendo:** abrir um livro mostra "Abrindo “…”" com
  cursor de espera; o rodapé avisa "indexando 40%" e o OCR em andamento; a
  importação mostra o progresso livro a livro.
- **Reconhecer em vez de decorar:** F1 abre a lista de atalhos; o menu "⋯"
  mostra o atalho de cada ação; botões ganharam dicas.
- **Prevenção de erro:** Enter não confirma mais ações destrutivas; arquivos
  de segredo (.env, chaves, credenciais) nunca são enviados à IA pela
  integração com o VS Code.
- **Mensagens de erro em português de gente**, com o que aconteceu e o que
  tentar ("sem permissão — o arquivo pode estar aberto em outro programa"),
  no lugar do texto técnico.
- Contraste mínimo de 4,5:1 (WCAG AA) para o texto em todos os temas.
- Ortografia revisada em toda a interface; contagens com concordância
  ("1 livro", "4 livros" em vez de "livro(s)"); o modo de virada se chama
  "Rolagem contínua".

### Leitura
- Margens e coluna proporcionais à janela; a justificação não abre mais
  buracos em colunas estreitas e não deixa a última palavra cair sozinha.
- Copiar texto justificado não leva mais TABs junto.
- Busca: a ocorrência atual tem destaque próprio, e F3 anda de ocorrência em
  ocorrência na mesma página (antes o contador andava com a tela parada).
  Ctrl+F com a barra aberta não a fecha; fechar devolve o foco ao texto.
- No fim do livro, as últimas páginas curtas contam: rolar até o fim chega a
  "Última página" e 100%, e saltar para uma delas não marca a anterior.
- Grifos e posição salva ficam presos ao texto do livro: ligar numeração de
  código, recolher artigos ou esconder imagens não os desloca mais.
- Sumário destaca o capítulo em que você está e rola até ele; abas extras do
  painel num seletor "Mais deste livro…".
- Abrir um cartão da revisão leva ao livro e Alt+← volta aonde você estava.
- Ctrl+roda do mouse e Ctrl+0 ajustam o tamanho da letra; o rodapé mostra
  "menos de 1 min" e "N pág. restantes" quando faz mais sentido.

### Responsividade
- Janela estreita: a barra do leitor recolhe as ações secundárias no "⋯" e
  só um painel lateral fica aberto por vez abaixo de 960 px.
- Sliders de tipografia redesenham uma vez ao soltar, não a cada pixel.
- Troca de página não reconstrói o sumário; medidas de texto e imagens
  ficam em cache; a detecção de quadros (HQ) ficou ~25× mais rápida.
- Abrir vários EPUBs de uma vez não trava mais a estante; a narração não
  segura a interface ao buscar vozes.

### Segurança
- Chaves de API gravadas cifradas (DPAPI do Windows).
- Atualizador e download da IA local conferem o SHA-256 publicado; download
  interrompido de outra versão é descartado em vez de emendado.

### Estante
- Remover livro apaga também índice, cache de OCR e sumário montado.
- Posições de leitura salvas ao fechar o app; contagem de livros e pastas no
  rodapé; janela de configurações com aba de atalhos.

### Correções
- IA: o provedor local só é carregado quando os da nuvem falham; livro
  escaneado sem texto recebe mensagem clara em vez de "não encontrei".
- Consulta ao dicionário não estoura mais o limite do serviço com termos
  longos; trocar de livro limpa barra de seleção, popover e destaques.

### Sumario para todo livro
- PDF sem sumario embutido (escaneado, convertido, boa parte dos de editora)
  mostrava "Este livro nao traz indice". Agora o Lumina le o sumario
  IMPRESSO nas primeiras paginas e acha a pagina certa de cada entrada --
  a numeracao impressa nao bate com a do PDF (capa e pre-textuais vem
  antes), entao o deslocamento e descoberto pelo numero de pagina na margem
  ou pelo proprio titulo encontrado no texto.
- Sem sumario impresso, ele e montado em segundo plano a partir dos titulos
  que o motor reconhece no livro inteiro, e aparece no painel quando fica
  pronto. Tudo fica guardado em disco: so e montado uma vez por livro.
- O painel diz de onde o sumario veio ("Montado a partir do sumario
  impresso" / "dos titulos"), e o indice de busca usa os mesmos capitulos.

### Notas de rodape clicaveis
- A chamada de nota ("Norman¹") vira link: um clique abre a nota numa caixa
  ao lado da frase, sem rolar ate o pe da pagina e voltar procurando onde
  estava. Vale para o sobrescrito marcado no PDF e para o numero miudo do
  OCR; numero pequeno sem nota correspondente (expoente, "m²") nao vira link.

### Correcao do texto do OCR com o vocabulario do proprio livro
- Trocas tipicas do OCR -- "dc" por "de", "cm" por "em", "urn" por "um",
  "sofiware", "hugs", "Huxo" (fluxo) -- sao corrigidas quando a forma certa
  e muito mais frequente NO LIVRO. "10 cm", siglas ("DC") e palavras reais
  que virariam outra ("urna", "em torno", "cache hit") ficam como estao.
- "sâo"/"nâo", "poderíam" e "0 usuario" no comeco da frase sao corrigidos;
  palavra que perdeu o hifen na quebra ("estrutu rada") e juntada.
- Titulo de secao cujo numero o OCR comeu ou entortou recebe o numero do
  sumario ("O design centrado no usuario" -> "1.1 O design...").
- Pagina so de imagem (abertura de capitulo, ilustracao) nesses livros
  aparece como imagem, sem passar de novo pelo OCR e sem aviso.

### Sugestao de modo pelo contexto
- Aceitar a sugestao ("voce esta com o VS Code aberto: modo Programacao?")
  vale so para esta leitura. Antes ela ia direto para o livro -- um livro de
  UX lido com o editor aberto ao lado ficava para sempre em Programacao. O
  botao "Manter neste livro" guarda a escolha quando ela e para valer.

### Correcoes
- Copia do banco na primeira execucao fechava a conexao so na coleta de lixo.

### Escaneados que ja vem com o texto do OCR (ABBYY, Acrobat, OCRmyPDF)
O PDF traz a foto de cada pagina e, por baixo, o texto reconhecido. Nessa
camada cada LINHA e um bloco e o tamanho da letra oscila palavra a palavra
(14 / 19 / 15 pt na mesma linha) -- o motor tomava paragrafos por titulo,
citacoes por nota de rodape e partia as frases no meio. Agora o Lumina
reconhece a camada (foto da pagina inteira + tamanho oscilando, ou o
programa de OCR nos metadados) e:
- mede cada linha pela mediana das palavras, nao pela maior;
- junta as linhas em paragrafos pela geometria e separa pelo recuo, pela
  troca de fonte (corpo, citacao, titulo) e pelo passo entre linhas;
- reconhece titulos de secao, inclusive de duas linhas, e limpa o lixo do
  OCR no numero ("ti O design" -> "O design", "34 Metas" -> "3.4 Metas");
- citacao longa em letra menor sai como citacao, inteira, mesmo em itens;
- figura que so existe dentro da foto da pagina e recortada e aparece no
  lugar certo; o texto que o OCR leu DENTRO da ilustracao sai do fluxo;
- credito de foto escrito de lado, simbolos soltos e caixa de linha
  "inchada" pelo OCR nao embaralham mais a leitura;
- sumario volta a ter uma entrada por linha; "empregando-" + "-se" vira
  "empregando-se"; "p. 133)" no comeco da linha nao vira item de lista.
- O livro e classificado pelo que e (prosa), e nao mais como "tecnico".

## 2.4 — 2026-11-17

### Livros escaneados viram texto
- Livro so de imagens nao vai mais direto para o modo HQ: o Lumina reconhece
  3 paginas de amostra e, se ha paragrafos de verdade, le o livro como texto
  (OCR do Windows), no modo do assunto (programacao, prosa...).
- **Modo hibrido:** texto corrido vira texto (justifica, busca, grifa, le em
  voz alta); codigo, saida de console e tabelas aparecem como RECORTE fiel da
  pagina, recolorido para o tema -- o OCR picava essas listagens.
- O livro inteiro e reconhecido em segundo plano, num processo de prioridade
  baixa, a partir da pagina atual (~0,3 s por pagina). Cada pagina vai para o
  disco e nunca mais e refeita; ao fechar o app o processo para e retoma na
  proxima abertura.
- Cabecalho e numero de pagina do escaneado sao descartados; paragrafos
  partidos pelo OCR sao juntados; titulo so com letra bem maior (o tamanho
  estimado pelo OCR oscila); tempo restante calculado pelas palavras do OCR.

## 2.3.4 — 2026-11-17

Livros convertidos pelo Calibre (continuacao):
- Cabecalho que muda a cada capitulo ("Capitulo 1. Comece a programar hoje"
  em toda pagina par) e removido: o livro inteiro e varrido uma vez.
- Codigo achatado dentro do paragrafo ('if(x) { ... } Falta so...') e
  separado do texto e reformatado com quebras de linha e recuo.
- Titulo de secao grudado na primeira frase ("2.8 Revise o codigo: crie sua
  primeira funcao Vamos escrever...") e separado.
- Hifen de quebra de linha desfeito tambem quando a palavra so aparece
  partida ("pecu-liaridades"), preservando pronomes e compostos.

## 2.3.3 — 2026-11-17

- EPUB convertido pelo Calibre a partir de PDF: cabecalho, numero de pagina e
  marca d'agua (inclusive o e-mail sozinho, quando a marca se parte entre duas
  paginas) agora saem tambem no EPUB.
- Cabecalho de secao colado antes de um titulo ("4.2. Verifique... Casa do
  Codigo 4.2 Verifique...") e removido.

## 2.3.2 — 2026-11-17

### Livros que perderam a estrutura na conversao
PDFs gerados pelo Calibre a partir de e-book chegam com o livro inteiro numa
fonte so, sem fonte de codigo, e com cabecalho, rodape e marca d'agua do
original virados texto corrido. Agora o motor reconhece esse caso e:
- nao toma mais o negrito do corpo por titulo (o texto saia picado);
- remove linhas que se repetem em metade das paginas em qualquer posicao
  (numero de pagina, "Casa do Codigo", marca d'agua com nome e e-mail),
  inclusive coladas no meio de um paragrafo;
- reconstroi titulos pela forma ("1.8" + frase, "Capitulo 2" + nome);
- reconhece codigo pelo conteudo (`var ano = 2012;`, `document.write(...)`);
- junta paragrafos partidos pelo conversor (frase sem ponto + minuscula);
- desfaz hifens de quebra de linha que viraram texto ("pa-renteses"),
  quando o livro usa a palavra inteira em outro lugar.

## 2.3.1 — 2026-11-16

### Travamentos corrigidos
- **Folhas montadas com a janela sem altura:** logo apos abrir (ou maximizar)
  o texto media poucos pixels e a grade de 5 paginas virava ~200 passos de
  uma linha cada -- 6 a 12 s com a janela parada. Agora espera o layout.
- **Cascata de remontagens:** o `update_idletasks` dentro da montagem rodava
  callbacks pendentes (renderizar, montar de novo) por dentro. Removido;
  montagem com trava contra reentrada. Virar a folha: ~0,1 s.
- **IA local ligada na linha da janela:** o rotulo "Provedor" do assistente
  sondava portas e podia LIGAR o motor da IA local ao abrir o livro. Agora o
  rotulo nao liga nada; "Testar provedores" roda em segundo plano.

### EPUB abre na hora
- O EPUB e paginado UMA vez, ao importar (ou na primeira abertura dos ja
  importados), num processo separado -- a janela nao para. Depois disso abre
  em ~0,03 s em vez de 1-2 s, e indice, busca e analise deixam de travar a
  leitura. Sumario preservado; ligaduras da fonte ("ft", "fi") consertadas
  por livro, para a busca achar tudo.

## 2.3 — 2026-11-16

### Leitura
- **O texto flui entre as paginas.** Nos modos Rolagem continua, Folhear e
  Automatica a tela monta um trecho de paginas seguidas: sem buraco no fim
  de cada pagina, e o paragrafo cortado pela quebra de pagina e costurado
  ("...ou in" | "teligencia" vira "ou inteligencia", sem recuo falso). Grifos,
  notas e progresso continuam por pagina; a pagina atual e a do topo da tela.
- **Palavras partidas no EPUB** ("Co mo", "te clado") corrigidas: o hifen
  invisivel (U+00AD) agora e tratado na juncao das linhas.
- **Duas folhas lado a lado** no Folhear em janela larga, como um livro aberto.
- **Deslize** de ~120 ms ao virar a folha (desligavel no Ctrl+P).
- Codigo de EPUB nao e mais cortado na margem direita; linha longa quebra com
  recuo, como no word wrap dos editores.
- Titulos de capitulo de EPUB nao somem mais como "cabecalho repetido".
- Justificacao aceita um pouco mais de folga: menos linhas irregulares em
  coluna estreita.

### Estudo
- **Relacionar com meu codigo (VS Code):** acao do assistente que le o
  arquivo aberto no VS Code (do disco, pelo titulo da janela) e explica a
  pagina do livro aplicada a ele. Pede confirmacao no primeiro uso.
- **Enviar ao VS Code:** botao em cada bloco de codigo copia o trecho limpo e
  traz o VS Code para a frente.
- **Dicionario e traducao** da selecao (Free Dictionary, Wiktionary, MyMemory
  — gratuitos, sem chave).
- **Revisao espacada** (SM-2, como no Anki): cada grifo vira um cartao que
  volta no dia certo (`Ctrl+R`), e **estatisticas**: dias seguidos, minutos
  por dia, ritmo e tempo por livro.

### Arquivos
- **PDF com senha:** pede a senha uma vez e guarda cifrada pelo Windows
  (DPAPI, so a sua conta decifra).
- **Arrastar e soltar** PDF/EPUB (ou pastas) na estante.
- **Selecao multipla** na estante (Ctrl/Shift+clique): mover, remover e
  marcar como lido de uma vez.
- **OCR** de paginas digitalizadas com o reconhecedor do proprio Windows
  (gratuito, sem download; ~150-300 ms por pagina).

### IA
- **Escolha do modelo** de cada provedor em Configuracoes > IA: Claude Haiku
  5.5 / Sonnet 5.5 / Opus 5.5, GPT-4o mini / GPT-6 Luna, Gemini Flash-Lite /
  Flash / Pro, ou qualquer nome no campo "Outro".

### Distribuicao
- **Instalador** (`LuminaSetup-x.y.exe`, Inno Setup): instala por usuário e
  sem UAC em `%LOCALAPPDATA%\Programs\Lumina`, atalho no menu Iniciar
  (área de trabalho opcional) e desinstalador. O executável portátil
  continua publicado.
- **Abrir com**: PDF e EPUB passam a listar o Lumina no *Abrir com* e em
  *Aplicativos padrão*, sem trocar o leitor de PDF padrão; opção na
  instalação para tornar o Lumina o leitor padrão de EPUB.
- **Atualização automática**: uma consulta anônima por dia às Releases do
  GitHub; havendo versão nova, um aviso com **Atualizar** baixa o arquivo
  certo (instalador para quem instalou, `.exe` para o portátil), confere o
  sha256, fecha, troca e reabre. Interruptor e botão "Procurar atualizações"
  em *Configurações → Sobre*.
- Release do GitHub agora anexa `Lumina.exe` e `LuminaSetup-x.y.exe`;
  `python build.py --instalador` gera o instalador localmente.

## 2.2 — 2026-11-16

### Leitura
- **Modo Folhear (cabe na tela):** sem barra de rolagem; o texto vira por
  folhas com a roda, as setas, o espaço ou um clique na margem. A folha
  seguinte começa exatamente na linha que não coube, nenhuma linha aparece
  cortada no pé, e títulos/cabeçalhos de código descem junto com o texto
  (sem órfãos). Rodapé com `folha 2/4`; voltar abre a última folha da página
  anterior; a grade é refeita ao redimensionar, mantendo a frase do topo.
- **Rolagem contínua** (antigo "Livre"): vira com um toque ao encostar no fim
  (antes eram dois), ignora a inércia do gesto e, voltando, abre a página
  anterior pelo fim. Limites medidos na tela, não estimados pelo Tk.
- Setas ↑/↓ rolam (ou folheiam) o texto; atalhos não disparam mais enquanto
  se digita na resposta da IA ou nas notas.

### Formatos
- **EPUB**: abrir, capa, título/autor, sumário, busca, grifos e progresso.
  Paginação fixa (A5, letra 11) em todo o app, para os grifos não mudarem de
  lugar.

### Correções
- **Vazamento de memória na leitura da janela ao lado:** objetos COM e textos
  (BSTR) nunca eram liberados, e cada análise criava uma instância nova de UI
  Automation numa thread descartável. Medido em 80 leituras do VS Code: de
  +57 MB para +1 MB.
- Avisos de acessibilidade de editores ("O editor não está acessível…") não
  contam mais como assunto da janela.

## 2.1 — 2026-11-16

### Leitura e aparência
- **Texto justificado** nas duas margens (o Tk não oferece isso nativamente:
  a quebra é calculada com as métricas reais da fonte). Pode ser desligado em
  `Ctrl+P`.
- Entrelinha calculada pela métrica real da fonte (antes ficava ~20% mais
  aberta que o pedido) e respiro visível entre parágrafos.
- Linhas que o PDF entrega soltas (Word, geradores web) voltam a formar
  parágrafos; listas com marcador do Word (`` → •``) e recuo pendente.
- Parágrafos sobre fundo branco não viram mais "recorte" claro no tema escuro.
- Figuras do mesmo tamanho e posição não somem mais como se fossem marca
  d'água (a assinatura agora inclui o conteúdo da imagem).
- Código: coluna de numeração do PDF removida, linhas em branco preservadas,
  sem espaçamento duplo, rótulo de linguagem correto (Python não vira mais
  "HTML"), árvores de diretório identificadas.
- Nova identidade visual: azul-marinho e violeta da marca, barra de progresso
  com o gradiente do símbolo, ícones corretos no tema claro.

### Recursos
- Exportar grifos, notas e marcadores para Markdown (`Ctrl+E`).
- Histórico de saltos (`Alt+←` / `Alt+→`) e ir para página (`Ctrl+G`).
- Retomar a leitura na linha exata em que parou.
- Abrir PDF pelo "Abrir com" do Windows / argumento de linha de comando.
- Suporte a vários monitores no encaixe de janela.

### Correções
- "Responder pergunta" falhava com qualquer chave de nuvem (Claude/OpenAI/Gemini).
- Leitura quadro a quadro de HQ quebrava (`NameError`).
- Grifos salvos deslocados em páginas com imagem.
- Vazamento de memória em livros ilustrados.
- Expressão regular de citações podia congelar o app por segundos.
- Esc no editor de notas descartava a anotação (agora salva).
- Estado da busca, quadros e IA vazava de um livro para outro.
- Servidor de IA local podia subir duas vezes e ficar órfão.
- Exclusão de pasta-mãe, seletor de pastas com nomes repetidos, capa
  recriada sem salvar, notas órfãs ao remover livro, entre outros.
- Atualização de modelos de IA (Claude Opus 5.5, Gemini Flash atual).
