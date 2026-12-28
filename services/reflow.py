# services/reflow.py
"""Motor de reflow: converte a diagramacao rigida do PDF em texto de livro.

O PDF guarda posicoes absolutas, nao paragrafos. Ler isso cru (que era o que a
versao anterior fazia) produz linhas quebradas, palavras hifenizadas partidas,
numeros de pagina no meio do texto e colunas embaralhadas.

Este modulo reconstroi a estrutura logica:
  1. mede o corpo tipografico do documento inteiro;
  2. descobre cabecalhos/rodapes recorrentes e os descarta;
  3. detecta layout em duas colunas e reordena a leitura;
  4. junta linhas em paragrafos e desfaz hifenizacao de fim de linha;
  5. classifica cada paragrafo (titulo, lista, citacao, nota, corpo);
  6. coloca CADA FIGURA no ponto do texto onde ela aparece na pagina.

O resultado e uma lista de blocos semanticos que a interface renderiza com a
tipografia escolhida pelo usuario -- reflow real, adaptado a largura da janela.

SOBRE AS FIGURAS (o passo 6):
a versao anterior empilhava todas as imagens no fim da pagina. Era simples de
escrever e errado de ler: num livro tecnico a frase "a figura abaixo mostra..."
ficava a tres paragrafos de distancia da figura. Agora imagem e texto sao
ordenados JUNTOS pela geometria, entao a ilustracao cai exatamente onde o autor
a colocou.

Tres problemas aparecem junto com essa mudanca, e os tres sao tratados aqui:

  * o PDF fatia UMA figura em varios XObjects (mapas e capturas de tela vem
    quase sempre em tiras). Caixas que se tocam sao fundidas antes de virar
    figura, senao a mesma imagem apareceria em quatro pedacos empilhados;

  * logotipo e marca d'agua sao imagens legitimas do arquivo e lixo no meio da
    leitura. O que reaparece no mesmo lugar em boa parte das paginas e
    descartado;

  * diagramas VETORIAIS (fluxogramas, graficos, esquemas) nao sao imagens: sao
    centenas de tracos soltos. O extrator ignorava os tracos e cuspia os
    rotulos internos no meio da prosa -- e por isso que um livro tecnico
    aparecia com palavras soltas sem sentido entre os paragrafos. Agrupando os
    tracos e rasterizando a regiao, o diagrama volta inteiro e os rotulos param
    de poluir o texto.
"""
import io
import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from typing import List, Optional

import fitz

import services.realce as realce
from core.texto import consertar_codificacao

# ------------------------------------------------------------------ CONSTANTES

# Fracao da altura da pagina considerada zona de cabecalho / rodape.
_ZONA_MARGEM = 0.075
# Um texto so e descartado como cabecalho se reaparecer em pelo menos esta
# fracao das paginas amostradas.
_LIMIAR_RECORRENCIA = 0.30
# Imagens menores que isso sao icones, filetes e artefatos de diagramacao.
_IMAGEM_MIN_PX = 55
# Abaixo disto a pagina e considerada digitalizada (imagem pura).
_MIN_CHARS_PAGINA = 25

# ------------------------------------------------------------------- FIGURAS
# Medida em PONTOS da pagina, e nao em pixels da imagem: um logotipo de 2000 px
# pode estar desenhado num quadrado de 10 pontos, e o criterio em pixels
# sozinho deixaria ele passar.
_FIGURA_MIN_PT = 42.0
# Acima desta fracao da pagina a "imagem" e fundo, moldura ou papel de parede.
_FIGURA_MAX_FRACAO = 0.92
# Folga para considerar duas caixas parte da MESMA figura. Um pouco de folga e
# necessario porque as tiras de um mapa fatiado costumam encostar sem se
# sobrepor -- e as vezes ficam a um ponto de distancia.
_FOLGA_UNIAO = 7.0
# Largura desejada, em pixels, da figura rasterizada. Rasterizar a regiao da
# pagina (em vez de usar os bytes embutidos) resolve de uma vez transparencia,
# fatiamento e texto desenhado dentro do grafico.
_FIGURA_PX_ALVO = 1000
_FIGURA_ESCALA_MAX = 4.0
# Uma imagem so e considerada marca d'agua se reaparecer, no mesmo lugar e no
# mesmo tamanho, em pelo menos esta fracao das paginas amostradas.
_LIMIAR_IMAGEM_RECORRENTE = 0.35
# Grade de quantizacao da posicao, em pontos, ao montar a assinatura.
_GRADE_IMAGEM = 8.0

# ---- diagramas vetoriais
# Traco mais fino que isto e filete, sublinhado ou regua de tabela.
_TRACO_MIN_PT = 3.0
# Pagina com mais tracos que isso e mapa vetorial ou grafico gigante; agrupar
# tudo custaria caro e o resultado seria a pagina inteira virando uma figura.
_MAX_TRACOS = 1500
# Um diagrama e maior que um icone e menor que a pagina.
_FIGURA_VETOR_MIN_PT = 70.0
# Quando o agrupamento engole texto, ele precisa parecer MESMO um diagrama:
# muitos tracos e poucos caracteres. Uma caixa de fundo atras de um paragrafo
# tem um traco so; um fluxograma tem uma dezena.
_MIN_TRACOS_COM_TEXTO = 5
_MAX_CHARS_FIGURA = 600
# Texto majoritariamente monoespacado dentro da area = fundo de bloco de
# codigo, nao diagrama. Virar imagem ali tiraria o realce e o botao de copiar.
_MAX_MONO_FIGURA = 0.40

# Letra como marcador ("a) ", "b. ") nunca vem seguida de numero: "p. 133)"
# e a citacao de pagina que sobrou no comeco da linha, nao item de lista.
_RE_MARCADOR = re.compile(r"^\s*([•‣◦⁃∙•·▪●◦\-\*–—]|"
                          r"\(?\d{1,2}[\.\)]|[a-zA-Z][\.\)](?!\s+\d))\s+")
# Travessao no comeco da linha: em portugues e FALA de dialogo ("— Venha
# ca — disse ela."), nao item de lista.
# Linha de codigo que se repete no livro ("var ano = 2012;", "for(var i = 0;
# ...) {") nao e cabecalho: tratada como tal, sumia dos exemplos.
_RE_ASSINATURA_DE_CODIGO = re.compile(r"[{};]\s*$|\w\(.*\)|\s=\s|\w\[")
# Assinatura (ver `_normalizar_assinatura`) de um cabecalho de capitulo:
# "capitulo #. comece a programar hoje".
_RE_ASSINATURA_DE_CAPITULO = re.compile(r"^(?:cap[ií]tulo|chapter) #\. \S")
# Abertura de capitulo que veio numa linha so: "Capitulo 1 Comece a programar".
_RE_ABERTURA_CAPITULO = re.compile(
    r"^(?:cap[ií]tulo|chapter)\s+(?:\d{1,4}|[IVXLCDM]{1,7})\b"
    r"(?:\s*[:.\-–—]\s*\S.*[^,;]|\s+\S.*[^,;])?$", re.IGNORECASE)
# "Capitulo 9: O Caderno", "Chapter 3 - The Hedge": rotulo, numero,
# separador e um nome que nao termina em ponto (frase).
_RE_CAPITULO_COM_SEPARADOR = re.compile(
    r"^(?:cap[ií]tulo|chapter)\s+\d{1,4}\s*[:–—]\s*\S.{0,80}[^.,;]$", re.IGNORECASE)
_RE_CAPITULO_COM_NOME = re.compile(
    r"^((?i:cap[ií]tulo|chapter)\s+\d{1,3})\s+([A-ZÀ-Ý][^.!?;:]{2,80})$")
# Numero de pagina em algarismos romanos minusculos, sozinho na linha (as
# paginas pre-textuais do livro original): "iii", "vii", "xiv".
_RE_PAGINA_ROMANA = re.compile(r"^\s*(?=[ivx]{2,7}\s*$)x{0,3}(?:ix|iv|v?i{0,3})\s*$")
_RE_TRAVESSAO = re.compile(r"^\s*[–—]\s+")
# Palavra que "chama" um nome proprio logo depois (artigo/preposicao).
_CHAMA_NOME = (r"(?:a|o|as|os|da|do|das|dos|na|no|nas|nos|de|em|e|à|ao|com|para|"
               r"pela|pelo|por|sobre)\s")
_TRACOS = "-–—"

# Pronomes que se ligam ao verbo por hifen ("sentou-se", "utiliza-las").
_ENCLITICOS = {"lo", "la", "los", "las", "se", "me", "lhe", "lhes"}
# Como termina a forma verbal que recebe o pronome.
_RE_FIM_DE_VERBO = re.compile(
    r"(?:[áéíêô]|ou|eu|iu|ei|ava|avam|aram|eram|iram|ndo|\w{2}[aei]r)$")
# Palavras comuns que TERMINAM como verbo+pronome ("alar-me" e "alarme").
_NAO_SAO_ENCLISE = {"alarme", "converse", "disperse", "epiderme", "verme", "germe",
                    "detalhe", "detalhes", "escolhe", "trabalhe", "compartilhe"}
# Primeiros elementos que, no portugues, so se escrevem com hifen: a linha que
# acaba neles quebrou no hifen da palavra ("recem-" | "formado").
_PREFIXOS_SEMPRE_COM_HIFEN = {"recém", "além", "aquém", "vice", "grã", "grão"}
# ...e os que tambem podem ser so a primeira silaba ("pós-" de "pós-guerra" e
# de "pós-tumo"; "sem-" de "sem-teto" e de "sem-pre"): decide o vocabulario.
_PREFIXOS_TALVEZ_COM_HIFEN = {"pós", "pré", "pró", "ex", "sem", "bem", "mal"}
_RE_ENDERECO = re.compile(r"://|www\.|/")
_RE_RESTO_DE_ENDERECO = re.compile(
    r"[\w\-.%~]*(?:/|\.(?:html?|php|aspx?|pdf|com|org|net|io|br)\b)", re.IGNORECASE)

# Faixas Unicode de escritas que nao aparecem num livro latino. Quando um PDF
# usa fonte embutida sem tabela ToUnicode completa, o extrator devolve o
# identificador cru do glifo, que costuma cair justamente nestes blocos --
# foi assim que "Capitulo" virou uma sequencia de letras cingalesas.
_FAIXAS_IMPOSSIVEIS = (
    (0x0900, 0x0DFF),   # devanagari, bengali, gurmukhi, oriya, tamil, cingales
    (0x0E00, 0x0FFF),   # tai, laosiano, tibetano
    (0x1000, 0x109F),   # birmanes
    (0x1200, 0x139F),   # etiope
    (0x1780, 0x17FF),   # khmer
    (0xA000, 0xA4CF),   # yi
)
# Acima desta fracao de letras impossiveis a PALAVRA e considerada ilegivel.
_LIMIAR_ILEGIVEL = 0.30
# Ate este tamanho o bloco corrompido vira imagem; acima disso so limpamos
# as palavras quebradas, para nao congelar um paragrafo inteiro numa figura.
_MAX_CHARS_RECORTE = 300


# Mesma faixa em forma de regex: uma varredura em C em vez de uma chamada de
# funcao por caractere. Sem isto, verificar cada bloco custava ~6 ms por pagina.
_RE_IMPOSSIVEL = re.compile("[" + "".join(
    chr(inicio) + "-" + chr(fim) for inicio, fim in _FAIXAS_IMPOSSIVEIS) + "]")


def _impossivel(caractere: str) -> bool:
    ponto = ord(caractere)
    return any(inicio <= ponto <= fim for inicio, fim in _FAIXAS_IMPOSSIVEIS)
_RE_SO_NUMERO = re.compile(r"^[\svixlcdmIVXLCDM\d\.\-–—|]+$")
_RE_DIGITOS = re.compile(r"\d+")
# Legenda de figura. Exige o NUMERO logo depois da palavra: "Figura 4.3" e
# legenda, "Figuras ajudam a entender" e corpo de texto.
_RE_LEGENDA = re.compile(
    r"^\s*(figuras?|fig\.?|ilustra[cç][aã]o|esquemas?|diagramas?|mapas?|"
    r"tabelas?|quadros?|gr[aá]ficos?|imagens?|fotos?|listagens?|exemplos?)"
    r"\s*\.?\s*\d", re.IGNORECASE)
# Legenda com cara de legenda: numero e SEPARADOR ("Figura 3.5 – Procurando
# arquivos", "Figura 7.7: Documentacao"). "Figura 2.1. Pressione Tab" e
# "Figura 4.3 mostra" sao o corpo citando a figura; "Exemplo 1:" costuma
# abrir um paragrafo comum, e fica de fora.
_RE_LEGENDA_FORTE = re.compile(
    r"^\s*(?:figuras?|fig\.?|ilustra[cç][aã]o|esquemas?|diagramas?|mapas?|"
    r"tabelas?|quadros?|gr[aá]ficos?|imagens?|fotos?|listagens?)"
    r"\s*\.?\s*\d+(?:[.\-]\d+)*\s*[:–—\-]\s*\S", re.IGNORECASE)
# Legenda de figura, em portugues ou ingles, com separador.
_RE_LEGENDA_DE_DIAGRAMA = re.compile(
    r"^\s*(?:figuras?|figures?|fig\.?)\s*\.?\s*\d+(?:[.\-]\d+)*\s*[:.–—\-]", re.IGNORECASE)
# Legenda de TABELA: e ela que anuncia a tabela sem grade logo abaixo.
_RE_LEGENDA_DE_TABELA = re.compile(
    r"^\s*(?:tabela|quadro)\s*\.?\s*\d+(?:[.\-]\d+)*\s*[:–—\-]\s*\S", re.IGNORECASE)
# A linha termina chamando a figura ("conforme ilustra a" | "Figura 2.1: ...").
_RE_CHAMA_FIGURA = re.compile(
    r"(?:^|\s)(?:a|as|na|nas|da|das|à|às|pela|pelas|o|os|no|nos|do|dos|ao|aos|"
    r"pelo|pelos|e|ou|com|ver|veja|vide|em|de)\s*$", re.IGNORECASE)
# Legenda que o conversor achatou no meio do paragrafo ("...e previsivel:
# Figura 1.6: Resultado das nossas mudancas Nao se preocupe...").
_RE_LEGENDA_NO_MEIO = re.compile(
    r"(?:^|(?<=\s))(?:Figura|Tabela|Quadro|Gráfico|Listagem)\s+\d+(?:\.\d+)*:\s+"
    r"(?=[A-ZÁÉÍÓÚÂÊÔÃÕÇ])")
_PALAVRAS_DE_LIGACAO = frozenset(
    "a o as os um uma uns umas de do da dos das em no na nos nas ao aos à às por "
    "pelo pela pelos pelas para com sem sobre entre e ou que se como".split())


def _fracao_italico(linha) -> float:
    total = italico = 0
    for span in linha.get("spans", []):
        n = len(span.get("text", "").strip())
        total += n
        if span.get("flags", 0) & 2 or "italic" in span.get("font", "").lower() \
                or "oblique" in span.get("font", "").lower():
            italico += n
    return italico / total if total else 0.0


def _legenda_acabou(fim, proxima, x0_a, x1_a, x0_b, x1_b, italico_a, italico_b) -> bool:
    """A legenda termina na linha `fim`, e `proxima` ja e outra coisa?

    `fim`/`proxima` sao os textos; x0/x1, as margens das duas linhas (ou, em
    `x1_b`, a margem direita do bloco). Legenda de varias linhas existe --
    centrada ("...pai de CUSTOMER_ORDER, porque" | "CUSTOMER_ORDER depende
    dela...") ou alinhada a esquerda -- e nao pode ser partida so porque a
    segunda linha comeca com Maiuscula.
    """
    if _frase_interrompida(fim, proxima):
        return False
    if fim.rstrip().endswith((".", "!", "?")):
        return True
    centrada = abs((x0_a + x1_a) - (x0_b + x1_b)) <= 8 and abs(x0_a - x0_b) > 4
    if centrada:
        # Mesma coluna centrada: so acaba se a letra muda (legenda em
        # italico, paragrafo em redondo).
        return (italico_a > 0.6) != (italico_b > 0.6)
    if abs(x0_a - x0_b) <= 4:
        # Mesma margem: acabou se a linha ficou curta ("Figura 7.7:
        # Documentacao no site da Mozilla" | "Repare que ele da uma breve").
        return x1_a < x1_b - max(40.0, (x1_b - x0_b) * 0.15)
    return True


def _fim_da_legenda(texto) -> int:
    """Onde acaba a legenda em "Figura 1.6: Legenda Frase seguinte...".

    O conversor colou a legenda na frase que vinha depois dela, sem ponto no
    meio. A frase nova comeca numa palavra com Maiuscula que nao e nome
    proprio dentro da legenda: nome proprio e chamado por artigo ou
    preposicao ("no Chrome", "da Mozilla") ou vem seguido de outro nome
    ("Google Chrome"); comeco de frase e seguido de minuscula ("Repare
    que") ou e ele mesmo artigo/preposicao ("No Firefox, clique").
    Devolve len(texto) quando o texto inteiro e a legenda.
    """
    palavras = list(re.finditer(r"\S+", texto))
    # palavras[0..1] = "Figura", "1.6:"; a legenda tem pelo menos duas palavras.
    for i in range(4, len(palavras) - 2):
        palavra = palavras[i].group()
        if not (palavra[0].isupper() and (len(palavra) == 1 or palavra[1:2].islower()
                                          or not palavra[1:2].isalpha())):
            continue
        anterior = palavras[i - 1].group()
        if anterior[-1:] in ".!?":
            return palavras[i].start()
        if anterior.lower() in _PALAVRAS_DE_LIGACAO:
            continue
        seguinte = palavras[i + 1].group()
        if palavra.lower().strip(",") in _PALAVRAS_DE_LIGACAO or seguinte[:1].islower():
            return palavras[i].start()
    return len(texto)


def _separar_legenda(texto):
    """(antes, legenda, depois) da primeira legenda achatada em `texto`.

    None quando nao ha legenda ou quando ela esta sendo CITADA ("como mostra
    a Figura 2: Ela..."), e nao impressa ali."""
    for achado in _RE_LEGENDA_NO_MEIO.finditer(texto):
        antes = texto[:achado.start()].rstrip()
        if antes and _RE_CHAMA_FIGURA.search(antes):
            continue
        resto = texto[achado.start():]
        fim = _fim_da_legenda(resto)
        legenda = resto[:fim].strip()
        if len(legenda) > 200:
            continue
        return antes, legenda, resto[fim:].strip()
    return None
_RE_ESPACOS = re.compile(r"[ \t ]+")


_RE_LINHA_SO_NUMERO = re.compile(r"^\s*\d{1,4}\s*$")
_RE_PREFIXO_NUMERO = re.compile(r"^\s*(\d{1,4})(?:\s+|$)")


def _limpar_numeracao_do_livro_numerado(blocos):
    saida = []
    for bloco in blocos:
        if bloco.tipo != "codigo" or not bloco.texto:
            saida.append(bloco)
            continue
        linhas = bloco.texto.split("\n")
        if all(_RE_LINHA_SO_NUMERO.match(l) for l in linhas if l.strip()):
            continue                      # coluna de numeros solta
        numeros = [_RE_PREFIXO_NUMERO.match(l) for l in linhas]
        validas = [m for m in numeros if m]
        if (validas and len(validas) == len([l for l in linhas if l.strip()])
                and [int(m.group(1)) for m in validas]
                == list(range(int(validas[0].group(1)),
                              int(validas[0].group(1)) + len(validas)))):
            bloco.texto = "\n".join(
                l[m.end():] if m else l for l, m in zip(linhas, numeros))
        saida.append(bloco)
    return saida


def _numeracao_de_listagem(textos) -> bool:
    """As linhas (de um bloco da pagina) trazem a numeracao de uma listagem:
    tres ou mais seguidas abrindo com 1, 2, 3...?"""
    esperado = 1
    for texto in textos:
        achado = _RE_PREFIXO_NUMERO.match(texto or "")
        if achado and int(achado.group(1)) == esperado:
            esperado += 1
            if esperado > 3:
                return True
        elif (texto or "").strip():
            esperado = 1
    return False


def _limpar_numeracao_de_codigo(blocos, livro_numerado=False):
    """Remove a numeracao de linha que o PDF imprime ao lado das listagens.

    Livros de programacao trazem "1 2 3 4" numa coluna propria: o extrator a
    entrega como um bloco de codigo separado, e a leitura mostrava uma caixa
    de codigo VAZIA so com numeros antes do codigo de verdade. Quando os
    numeros vem grudados no comeco da linha ("1 django-admin.py ..."), eles
    sujam a copia. A propria interface numera as linhas quando pedido.

    Apagar numero exige prova de que e numeracao, e nao conteudo:
      * no comeco das linhas: pelo menos tres linhas, numeradas em
        sequencia ("1 file changed, 1 insertion(+)", sozinha, e a saida de
        um comando, e fica inteira);
      * coluna solta: pelo menos tres numeros em sequencia E a listagem que
        ela numera logo em seguida ("0 1 2", a saida de um laco, fica).
    No livro que comprovadamente numera as listagens (`livro_numerado`: a
    amostra do livro tem varias numeradas 1, 2, 3...), a listagem de uma ou
    duas linhas tambem perde o numero.
    """
    if livro_numerado:
        return _limpar_numeracao_do_livro_numerado(blocos)
    saida = []
    for indice, bloco in enumerate(blocos):
        if bloco.tipo != "codigo" or not bloco.texto:
            saida.append(bloco)
            continue
        linhas = bloco.texto.split("\n")
        cheias = [l for l in linhas if l.strip()]
        if all(_RE_LINHA_SO_NUMERO.match(l) for l in cheias):
            valores = [int(l) for l in cheias]
            seguinte = blocos[indice + 1] if indice + 1 < len(blocos) else None
            if (len(valores) >= 3
                    and valores == list(range(valores[0], valores[0] + len(valores)))
                    and seguinte is not None and seguinte.tipo == "codigo"
                    and len([l for l in (seguinte.texto or "").split("\n") if l.strip()])
                    >= len(valores) * 0.6):
                continue                  # coluna de numeros solta
            saida.append(bloco)
            continue
        numeros = [_RE_PREFIXO_NUMERO.match(l) for l in linhas]
        validas = [m for m in numeros if m]
        if (len(validas) >= 3 and len(validas) == len(cheias)
                and [int(m.group(1)) for m in validas]
                == list(range(int(validas[0].group(1)),
                              int(validas[0].group(1)) + len(validas)))):
            bloco.texto = "\n".join(
                l[m.end():] if m else l for l, m in zip(linhas, numeros))
        saida.append(bloco)
    return saida


def _chars_do_bloco(bloco) -> int:
    return sum(len(_texto_da_linha(l).strip()) for l in bloco.get("lines", []))


def _layout_em_colunas(blocos, largura) -> bool:
    """A pagina esta mesmo em duas colunas?

    Mede o VOLUME de texto de cada lado do meio da pagina. Contar "blocos
    estreitos" (o criterio anterior) confundia titulo, item de lista e linha
    de codigo -- todos curtos -- com coluna, e deixava passar a revista de
    verdade, em que cada coluna e um bloco unico e alto.
    """
    meio = largura / 2
    folga = largura * 0.04
    esquerda = direita = cruza = total = 0
    for bloco in blocos:
        caixa = bloco.get("bbox")
        if not caixa:
            continue
        n = _chars_do_bloco(bloco)
        if not n:
            continue
        total += n
        if caixa[2] <= meio + folga:
            esquerda += n
        elif caixa[0] >= meio - folga:
            direita += n
        else:
            cruza += n
    return (total >= 200 and esquerda >= total * 0.2 and direita >= total * 0.2
            and cruza <= total * 0.25)


_SIMBOLOS_MATEMATICOS = set("∫∬∮∑∏√∂∇∞≤≥≠≈≡∝∈∉∋⊂⊃⊆⊇∪∩∀∃∄∅→⇒⇔↦±∓×÷∘′″‰"
                            "ℝℕℤℚℂ∧∨¬⊥∥∠∡⟨⟩⌊⌋⌈⌉")
_RE_PASSO = re.compile(r"^\s*(?:\d{1,2}[.)]|passo\s+\d+|etapa\s+\d+)\s", re.IGNORECASE)
_RE_AVISO = re.compile(
    r"^\s*(?:aten[cç][aã]o|cuidado|importante|aviso|advert[eê]ncia|perigo|nota|"
    r"observa[cç][aã]o|dica|warning|caution|note|tip)\s*[:!\u2014\-]", re.IGNORECASE)


def _eh_simbolo_matematico(caractere) -> bool:
    if caractere in _SIMBOLOS_MATEMATICOS:
        return True
    ponto = ord(caractere)
    return (0x0391 <= ponto <= 0x03C9          # letras gregas
            or 0x1D400 <= ponto <= 0x1D7FF     # alfanumericos matematicos
            or 0x2200 <= ponto <= 0x22FF)      # operadores matematicos


def _eh_fundo_de_texto(desenho, largura_pt, altura_pt, largura_pag, corpo):
    """Forma que so pinta o FUNDO de um trecho de texto, nao um desenho.

    PDFs exportados do Word/Google Docs poem um retangulo branco atras de cada
    paragrafo. Agrupados, eles passavam por "diagrama" e o paragrafo inteiro
    virava um recorte de pagina -- um retangulo branco no meio do tema escuro,
    sem busca nem grifo.
    """
    preenchimento = desenho.get("fill")
    contorno = desenho.get("color")
    if preenchimento is None or contorno is not None:
        return False
    # Preenchimento invisivel sobre papel branco.
    if all(c >= 0.94 for c in preenchimento[:3]):
        return True
    # Faixa larga e baixa (marca-texto, fundo de linha/paragrafo) feita de
    # um unico retangulo.
    itens = desenho.get("items") or []
    so_retangulo = len(itens) == 1 and itens[0] and itens[0][0] in ("re", "qu")
    return (so_retangulo and largura_pt > largura_pag * 0.5
            and altura_pt < corpo * 4.5)


# ------------------------------------------------------------------ GEOMETRIA

def _uniao(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _area(caixa):
    return max(0.0, caixa[2] - caixa[0]) * max(0.0, caixa[3] - caixa[1])


def _area_comum(a, b):
    return (max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
            * max(0.0, min(a[3], b[3]) - max(a[1], b[1])))


def _fracao_dentro(interna, externa):
    """Quanto da caixa `interna` cai dentro de `externa` (0.0 a 1.0)."""
    total = _area(interna)
    if total <= 0:
        return 0.0
    return _area_comum(interna, externa) / total


def _proximas(a, b, folga):
    """Se as duas caixas se tocam, se sobrepoem ou quase -- a menos de `folga`."""
    return (a[0] - folga < b[2] and b[0] - folga < a[2]
            and a[1] - folga < b[3] and b[1] - folga < a[3])


def _agrupar_caixas(itens, folga):
    """Funde caixas vizinhas em grupos. Cada item e um par (caixa, carga).

    Repete ate estabilizar de proposito: numa passada so, A e C ficariam
    separados mesmo quando B -- que cresceu no meio do caminho -- encosta nos
    dois. E exatamente o caso do mapa fatiado em tiras.
    """
    grupos = [{"bbox": caixa, "partes": 1, "carga": [carga]}
              for caixa, carga in itens]
    for _ in range(6):
        fundiu = False
        saida = []
        for grupo in grupos:
            alvo = None
            for existente in saida:
                if _proximas(existente["bbox"], grupo["bbox"], folga):
                    alvo = existente
                    break
            if alvo is None:
                saida.append(grupo)
                continue
            alvo["bbox"] = _uniao(alvo["bbox"], grupo["bbox"])
            alvo["partes"] += grupo["partes"]
            alvo["carga"].extend(grupo["carga"])
            fundiu = True
        grupos = saida
        if not fundiu:
            break
    return grupos


# Sem esta bandeira o extrator DECODIFICA cada imagem da pagina para entregar
# os bytes junto com o texto -- e como toda figura daqui e rasterizada da
# propria pagina, esses bytes seriam decodificados para nada.
#
# Atencao: sem `TEXT_PRESERVE_IMAGES` o dicionario nao traz apenas os pixels a
# menos; ele omite o BLOCO DE IMAGEM inteiro. A geometria das figuras tem que
# vir de `get_image_info`, que e justamente a consulta barata (so metadados).
_FLAGS_SEM_IMAGEM = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES


def _png(pix) -> bytes:
    """PNG sem perda, na compactacao rapida.

    O nivel padrao do MuPDF levava 100-130 ms por pagina escaneada com a
    janela parada; o nivel 3 leva a metade e o arquivo sai do mesmo tamanho.
    """
    modo = {1: "L", 3: "RGB"}.get(pix.n)
    if modo is None or pix.alpha:
        return pix.tobytes("png")
    try:
        import io
        from PIL import Image
        saida = io.BytesIO()
        Image.frombuffer(modo, (pix.width, pix.height), pix.samples, "raw", modo,
                         pix.stride, 1).save(saida, "PNG", compress_level=3)
        return saida.getvalue()
    except Exception:
        return pix.tobytes("png")


def _imagens_da_pagina(pagina, com_digest=True) -> list:
    """Geometria das imagens da pagina + impressao digital do conteudo.

    O `digest` (md5 dos pixels decodificados) separa a marca d'agua -- a MESMA
    imagem em toda pagina, ainda que recodificada -- das figuras de um livro
    que so tem o mesmo tamanho e posicao (capturas de tela de um tutorial).
    """
    # O digest obriga o MuPDF a decodificar cada imagem (11 ms por pagina num
    # livro escaneado): so vale a pena quando ha marca d'agua para comparar.
    try:
        informacoes = (pagina.get_image_info(hashes=True) if com_digest
                       else pagina.get_image_info())
    except Exception:
        try:
            informacoes = pagina.get_image_info()
        except Exception:
            return []
    saida = []
    for info in informacoes:
        caixa = info.get("bbox")
        if caixa:
            if pagina.rotation:
                caixa = fitz.Rect(caixa) * pagina.rotation_matrix
            digest = info.get("digest")
            saida.append({"bbox": tuple(float(v) for v in caixa),
                          "width": int(info.get("width") or 0),
                          "height": int(info.get("height") or 0),
                          "digest": digest.hex() if isinstance(digest, bytes) else ""})
    return saida


def _marcar_legendas(blocos) -> None:
    """Promove a legenda encostada numa figura ao seu proprio tipo.

    Legenda nao e paragrafo: e um rotulo curto que pertence a imagem. Sem
    marca-la, "Figura 4.3 - Arquitetura do Django" era lida como se fosse a
    continuacao do texto, no mesmo corpo e com a mesma entrelinha, e o leitor
    tropecava nela a cada figura.

    So vale para o bloco COLADO na figura (antes ou depois): mais longe que
    isso ja e o corpo do capitulo, mesmo comecando com a palavra "Figura".
    """
    for indice, bloco in enumerate(blocos):
        # Com numero e separador ("Figura 1.6: Resultado das mudancas") e
        # legenda mesmo longe da figura: a imagem pode ter ficado na pagina
        # vizinha, e o bloco curto nesse formato nunca e corpo de texto.
        # (Centrada em duas linhas, a legenda chega aqui como "citacao".)
        if (bloco.tipo in ("paragrafo", "nota", "citacao") and len(bloco.texto) <= 200
                and _RE_LEGENDA_FORTE.match(bloco.texto)):
            bloco.tipo = "legenda"
            continue
        if bloco.tipo not in ("paragrafo", "nota"):
            continue
        if len(bloco.texto) > 300 or not _RE_LEGENDA.match(bloco.texto):
            continue
        vizinhos = []
        if indice > 0:
            vizinhos.append(blocos[indice - 1])
        if indice + 1 < len(blocos):
            vizinhos.append(blocos[indice + 1])
        if any(v.tipo == "imagem" for v in vizinhos):
            bloco.tipo = "legenda"


def _unificar_citacoes(blocos) -> None:
    """Linha curta em letra menor colada a uma citacao e parte DELA.

    Uma citacao longa em itens ("Frequencia - Sempre; ...", "Valor - Muito
    alto; ...") saia alternando nota e citacao: o item de uma linha so nao
    tinha como saber que estava dentro do recuo. Nota de rodape de verdade
    ("1 Disponivel em: ...") e legenda ficam como estao.
    """
    mudou = True
    while mudou:
        mudou = False
        for indice, bloco in enumerate(blocos):
            if bloco.tipo != "nota" or _RE_NOTA_RODAPE.match(bloco.texto or ""):
                continue
            vizinhos = blocos[max(0, indice - 1):indice] + blocos[indice + 1:indice + 2]
            if any(v.tipo == "citacao" for v in vizinhos):
                bloco.tipo = "citacao"
                mudou = True


# ------------------------------------------------------ notas de rodape
_RE_MARCA_NOTA = re.compile(r"\d{1,2}|[*†‡]{1,3}")
# A propria nota no pe da pagina: "1 Disponivel em: ..." ou "¹Texto".
_RE_NOTA_COM_NUMERO = re.compile(r"^\s*(\d{1,2}|[*†‡]{1,3})[.)]?\s*(?=[^\W\d_<\"'(])(.+)$",
                                 re.DOTALL)


# Nota de rodape marcada com asterisco ("* Em italiano, os dias uteis...",
# "** Ja discutimos..."): o asterisco no comeco da linha NAO e marcador de
# lista. Exige letra (ou aspas) logo depois: "*/" e "* 2" ficam de fora.
_RE_NOTA_ASTERISCO = re.compile(r"^\s*([*†‡]{1,3})\s*(?=[^\W\d_]|[\"'“‘«(])")
# Numero miudo sem nota na pagina: expoente ("a2 + b2 = c2") ou indice
# ("f3 = 2"). Os digitos elevados/rebaixados do Unicode dizem a mesma coisa
# sem depender de formatacao -- e tem o mesmo comprimento do original.
_SOBRESCRITOS = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
_SUBSCRITOS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")


def _chamadas_de_nota(linha, tamanho_linha, limite=0.78) -> list:
    """[(prefixo, marca, sentido)] das chamadas de nota de uma linha.

    Chamada = numero (ou asterisco) colado a palavra anterior, sem espaco, e
    menor que o texto (o OCR nao marca sobrescrito; o tamanho denuncia) ou
    marcado como sobrescrito pelo PDF. O prefixo -- o fim da palavra antes
    dela -- e o que permite achar a chamada de novo depois que as linhas
    viram um paragrafo.

    `sentido`: +1 elevado (chamada de nota, expoente), -1 rebaixado (indice:
    "f3"), 0 quando o arquivo nao diz (camada de OCR: tudo na mesma linha de
    base). Sai da linha de base do numero comparada a do texto antes dele."""
    saida = []
    anterior = ""
    base_anterior = None
    for span in linha.get("spans", []):
        texto = span.get("text", "")
        if not texto:
            continue
        marca = texto.strip()
        base = (span.get("origin") or (0.0, None))[1]
        elevado = bool(span.get("flags", 0) & 1)
        pequeno = (elevado
                   or (tamanho_linha and span.get("size", 0) <= tamanho_linha * limite))
        if (marca and pequeno and _RE_MARCA_NOTA.fullmatch(marca)
                and anterior and not anterior[-1].isspace() and not texto[0].isspace()):
            sentido = 1 if elevado else 0
            if base is not None and base_anterior is not None:
                if base > base_anterior + 0.5:
                    sentido = -1
                elif base < base_anterior - 0.5:
                    sentido = 1
            apos_palavra = anterior[-1].isalpha() or anterior[-1] in ").,;:\"'”»"
            # Depois de um NUMERO ("7 = 12 + 12 + 12 + 22" e 1² + 1² + 1² +
            # 2²; "em 20103" e a chamada 3 depois do ano) so quando a linha
            # de base prova que o digito SUBIU. Rebaixado depois de numero e
            # o denominador de uma fracao composta ("7/10"), e fica.
            if apos_palavra or (anterior[-1].isdigit() and sentido > 0 and marca.isdigit()):
                saida.append((anterior[-10:] + marca, marca, sentido))
        elif marca and base is not None:
            base_anterior = base
        anterior += texto
    return saida


def _localizar_chamadas(texto, chamadas) -> list:
    """(inicio, fim, marca, sentido) de cada chamada no texto ja refluido."""
    saida, cursor = [], 0
    for prefixo, marca, sentido in chamadas:
        alvo = _limpar(prefixo)
        if len(alvo) < len(marca) + 1:
            continue
        # O prefixo pode comecar ANTES do cursor: em "f1 × f2 + f2 × f3" as
        # chamadas ficam a menos de dez letras uma da outra, e procurando so
        # dali em diante metade delas nao era achada. A MARCA e que tem de
        # vir depois da anterior.
        posicao = texto.find(alvo, max(0, cursor - (len(alvo) - len(marca))))
        if posicao < 0:
            continue
        fim = posicao + len(alvo)
        inicio = fim - len(marca)
        if inicio >= cursor and texto[inicio:fim] == marca:
            saida.append((inicio, fim, marca, sentido))
            cursor = fim
    return saida


def _notas_de_asterisco(blocos) -> None:
    """Separa a nota de rodape com asterisco do item de lista com asterisco.

    Dois casos, decididos olhando a pagina inteira:
      * varias linhas seguidas em letra miuda, todas com "* " -- lista de
        verdade dentro de um quadro, que `_montar_bloco_base` marcou como
        nota pelo tamanho: volta a ser lista;
      * "* Nota do tradutor..." no MESMO corpo do texto, sozinha, e com a
        chamada ("palavra*") num bloco anterior da pagina: e nota, nao lista.
    """
    def marca_de(bloco):
        achado = _RE_NOTA_ASTERISCO.match(bloco.texto or "")
        return achado.group(1) if achado else None

    marcas = [marca_de(b) if b.tipo in ("nota", "lista", "paragrafo") else None
              for b in blocos]
    # Tipos como chegaram: a troca de um item nao pode mudar a decisao do
    # vizinho (o ultimo "* item" da lista ficaria sozinho como nota).
    tipos = [b.tipo for b in blocos]
    for i, bloco in enumerate(blocos):
        marca = marcas[i]
        if not marca:
            continue
        vizinhos = [j for j in (i - 1, i + 1) if 0 <= j < len(blocos)]
        repetida = any(marcas[j] == marca and tipos[j] == tipos[i]
                       for j in vizinhos)
        if bloco.tipo == "nota":
            if repetida and marca == "*":
                bloco.tipo = "lista"
            continue
        if repetida:
            continue
        chamada = re.compile(r"(?<=[\w.,;:!?\"'”»)])" + re.escape(marca)
                             + r"(?![\w*†‡])")
        if any(b.tipo in ("paragrafo", "citacao", "lista") and b.texto
               and chamada.search(b.texto) for b in blocos[:i]):
            bloco.tipo = "nota"
            bloco.mono = []


def _ligar_notas(blocos) -> bool:
    """Troca a marca de cada chamada pelo texto da nota da MESMA pagina.

    Chamada sem nota correspondente nao vira link (so vira link o que tem
    destino). Se o arquivo diz que o numero esta elevado ou rebaixado, ele
    era expoente ou indice: "a2 + b2 = c2" volta a ser "a² + b² = c²" e
    "f3 = 2", "f₃ = 2" -- colado como digito comum, lia-se "a2" e "f3".
    Devolve se algum texto mudou."""
    textos = {}
    for bloco in blocos:
        if bloco.tipo == "nota" and bloco.texto:
            achado = _RE_NOTA_COM_NUMERO.match(bloco.texto)
            if achado:
                textos.setdefault(achado.group(1), achado.group(2).strip())
    mudou = False
    for bloco in blocos:
        if bloco.notas:
            ligadas = []
            for inicio, fim, marca, sentido in bloco.notas:
                # Indice rebaixado nunca e chamada, mesmo havendo a nota "2".
                if marca in textos and sentido >= 0:
                    ligadas.append((inicio, fim, textos[marca]))
                elif sentido and marca.isdigit():
                    bloco.texto = (bloco.texto[:inicio]
                                   + marca.translate(_SOBRESCRITOS if sentido > 0
                                                     else _SUBSCRITOS)
                                   + bloco.texto[fim:])
                    mudou = True
            bloco.notas = ligadas
    # Chamada com asterisco ("...proibido pela Igreja.*"): vem no mesmo
    # tamanho do texto, entao nao e achada pelo tamanho -- e procurada aqui,
    # e so quando a pagina tem a nota com a mesma marca.
    for marca, nota in textos.items():
        if marca.isdigit():
            continue
        chamada = re.compile(r"(?<=[\w.,;:!?\"'”»)])" + re.escape(marca)
                             + r"(?![\w*†‡])")
        for bloco in blocos:
            if bloco.tipo not in ("paragrafo", "citacao", "lista") or not bloco.texto:
                continue
            novas = [(m.start(), m.end(), nota) for m in chamada.finditer(bloco.texto)
                     if not any(i < m.end() and m.start() < f for i, f, _t in bloco.notas)]
            if novas:
                bloco.notas = sorted(list(bloco.notas) + novas)
    return mudou


# ------------------------------------------------- correcao do texto do OCR
_RE_PALAVRA_OCR = re.compile(r"[^\W\d_]+")
# Padroes que o portugues nao tem: "sâo"/"nâo" (o ^ no lugar do til) e o
# acento que o OCR poe no "-iam" do imperfeito ("poderíam"). "saíam" e
# "caíam" tem vogal antes do í e ficam.
_RE_AO_CIRCUNFLEXO = re.compile(r"(?<=[^\W\d_])âo\b")
_RE_IAM_ACENTUADO = re.compile(r"\b([^\W\d_]*[bcdfghjklmnpqrstvwxz])íam\b")
# Zero no lugar do "O" no comeco da frase ("0 usuario sabe onde esta?").
_RE_ZERO_INICIO = re.compile(r"(^|[.!?:]\s+)0(?=\s+[a-zà-ÿ])")
_RE_UNIDADE_ANTES = re.compile(r"\d\s?$")
# Palavras de verdade que as trocas transformariam em OUTRA palavra de
# verdade ("urna" -> "uma", "em torno" -> "em tomo", "cache hit" -> "bit"):
# num livro onde a forma "certa" e muito mais comum, a regra de frequencia
# sozinha nao as protege.
_PALAVRAS_REAIS = frozenset(
    "urna urnas torno retorno retornos corno cornos torna tornam tornar tornou "
    "tornei tornado tornada tornados tornadas tornando "
    "hit hits hack hacks hash hall halls hand hands hold hat hats hot hora horas".split())


def _vocabulario_do_livro(doc) -> Counter:
    """Palavras do livro inteiro, com a contagem (diferencia maiusculas).

    Hifen de quebra de linha e desfeito antes de contar, senao os pedacos
    ("estrutu" + "rada") entrariam como palavras."""
    vocabulario = Counter()
    for numero in range(len(doc)):
        try:
            bruto = doc.load_page(numero).get_text("text")
        except Exception:
            continue
        bruto = re.sub(r"[\xad-]\s*\n\s*", "", bruto)
        vocabulario.update(_RE_PALAVRA_OCR.findall(bruto))
    return vocabulario


def _mapa_de_correcoes(vocabulario: Counter):
    """(mapa_minusculo, mapa_exato, contagem_minuscula) das trocas do OCR.

    So entra a troca em que a forma certa e MUITO mais frequente no proprio
    livro que a errada -- e o livro que diz o que e palavra, nao uma lista
    de fora: "dc" 16 vezes contra "de" 2409; "hugs" 1 contra "bugs" 5."""
    minusculas = Counter()
    for palavra, quantas in vocabulario.items():
        minusculas[palavra.lower()] += quantas

    def aceita(errada, certa):
        n_errada, n_certa = minusculas[errada.lower()], minusculas[certa.lower()]
        if n_certa < 3:
            return False
        return n_certa >= (5 * n_errada if n_errada <= 3 else 15 * n_errada)

    mapa = {}
    for palavra in minusculas:
        if len(palavra) < 2 or palavra in _PALAVRAS_REAIS:
            continue
        candidatas = []
        for i, letra in enumerate(palavra):
            if letra == "c":                       # c <-> e: "dc", "cm"
                candidatas.append(palavra[:i] + "e" + palavra[i + 1:])
        for errado, certo in (("rn", "m"), ("fi", "ft")):   # "rnais", "sofiware"
            inicio = palavra.find(errado)
            while inicio >= 0:
                candidatas.append(palavra[:inicio] + certo + palavra[inicio + len(errado):])
                inicio = palavra.find(errado, inicio + 1)
        if palavra[0] == "h":                      # h <-> b: "hugs", "hackend"
            candidatas.append("b" + palavra[1:])
        validas = [c for c in candidatas if aceita(palavra, c)]
        if validas:
            mapa[palavra] = max(validas, key=lambda c: minusculas[c])
    exato = {}
    for palavra in vocabulario:
        # "H" maiusculo no lugar de "fl": "Huxo" = fluxo.
        if (len(palavra) >= 3 and palavra[0] == "H" and palavra[1:].islower()
                and palavra.lower() not in _PALAVRAS_REAIS):
            certa = "fl" + palavra[1:]
            if aceita(palavra, certa):
                exato[palavra] = certa
    return mapa, exato, minusculas


def _corrigir_texto_ocr(texto, mapa, exato, minusculas) -> str:
    texto = _RE_AO_CIRCUNFLEXO.sub("ão", texto)
    texto = _RE_IAM_ACENTUADO.sub(r"\1iam", texto)
    texto = _RE_ZERO_INICIO.sub(r"\1O", texto)

    def trocar(achado):
        palavra = achado.group(0)
        if palavra in exato:
            return exato[palavra]
        # Sigla ("DC", "CRM") fica: as confusoes do OCR (c/e, rn/m, h/b) sao
        # de letra minuscula.
        if len(palavra) > 1 and palavra.isupper():
            return palavra
        certa = mapa.get(palavra.lower())
        if not certa:
            return palavra
        # "10 cm" e unidade, nao "em" mal lido.
        if _RE_UNIDADE_ANTES.search(texto[max(0, achado.start() - 3):achado.start()]):
            return palavra
        if palavra[0].isupper():
            return certa[0].upper() + certa[1:]
        return certa

    texto = _RE_PALAVRA_OCR.sub(trocar, texto)

    # Hifen que o OCR perdeu na quebra de linha: "estrutu rada". Os dois
    # pedacos sao raros (aparecem so ali) e juntos formam palavra do livro.
    palavras = list(_RE_PALAVRA_OCR.finditer(texto))
    if len(palavras) < 2:
        return texto
    partes, cursor, i = [], 0, 0
    while i < len(palavras) - 1:
        a, b = palavras[i], palavras[i + 1]
        if (texto[a.end():b.start()] == " " and len(a.group()) >= 2 and len(b.group()) >= 2
                and b.group()[0].islower()
                and minusculas[a.group().lower()] <= 1 and minusculas[b.group().lower()] <= 1
                and minusculas[(a.group() + b.group()).lower()] >= 1):
            partes.append(texto[cursor:a.end()])
            cursor = b.start()
            i += 2
            continue
        i += 1
    partes.append(texto[cursor:])
    return "".join(partes)


def _assinatura_imagem(caixa, bloco):
    """Identidade de uma imagem para efeito de recorrencia.

    Junta TAMANHO, POSICAO e CONTEUDO. So tamanho e posicao nao bastavam: um
    livro com tres capturas de tela do mesmo tamanho, no mesmo lugar da
    pagina, perdia as tres como se fossem marca d'agua. O digest e dos pixels
    decodificados, entao a marca d'agua recodificada a cada pagina continua
    com a mesma assinatura.
    """
    return (bloco.get("digest") or "",
            int(bloco.get("width") or 0), int(bloco.get("height") or 0),
            int(caixa[0] / _GRADE_IMAGEM), int(caixa[1] / _GRADE_IMAGEM),
            int((caixa[2] - caixa[0]) / _GRADE_IMAGEM),
            int((caixa[3] - caixa[1]) / _GRADE_IMAGEM))


@dataclass
class Bloco:
    """Unidade semantica renderizavel."""
    tipo: str                      # titulo | paragrafo | lista | citacao | nota | imagem | aviso
    texto: str = ""
    nivel: int = 0                 # 1..3 para titulos
    imagem: Optional[bytes] = None
    largura_img: int = 0
    altura_img: int = 0
    # Recorte de texto que nao pode ser extraido: a interface pinta a imagem
    # com a cor do tema em vez de exibir o retangulo branco original.
    recolorir: bool = False
    # Altura do recorte medida em multiplos do corpo do texto, para a imagem
    # acompanhar o tamanho de fonte escolhido pelo leitor.
    altura_em_corpos: float = 0.0
    # Trechos monoespacados DENTRO de um paragrafo comum -- as mencoes a
    # codigo no meio da prosa ("use o metodo list_display"). Deslocamentos de
    # caractere relativos ao texto do bloco.
    mono: List[tuple] = field(default_factory=list)
    # A ultima palavra do bloco foi partida por hifenizacao ("in-" ... na
    # pagina seguinte "teligencia"). O leitor usa isso para costurar o
    # paragrafo que atravessa a quebra de pagina sem espaco no meio.
    hifen_final: bool = False
    # Chamadas de nota de rodape ("...grifo do original)¹:"): (inicio, fim,
    # texto da nota), com deslocamentos relativos ao texto do bloco, como
    # `mono`. A interface sobe o numero e abre a nota com um clique.
    notas: List[tuple] = field(default_factory=list)


@dataclass
class PaginaReflow:
    numero: int
    blocos: List[Bloco] = field(default_factory=list)
    texto_puro: str = ""
    digitalizada: bool = False
    palavras: int = 0


# ------------------------------------------------------------------ AUXILIARES

def _normalizar_assinatura(texto: str) -> str:
    """'Pagina 12' e 'Pagina 87' viram a mesma assinatura."""
    return _RE_DIGITOS.sub("#", texto.strip().lower())[:70]


def _recorte(pagina):
    """Area de extracao. No EPUB, sem recorte: o MuPDF nao quebra blocos
    <pre>, e a linha de codigo mais larga que a pagina A5 era cortada pelo
    extrator ("on_delete=models.CAS"). No PDF, a pagina e o limite -- o que
    fica fora dela e lixo de diagramacao, nao conteudo."""
    try:
        from services.pdf_service import veio_de_epub
        if veio_de_epub(pagina.parent):
            return fitz.INFINITE_RECT()
    except Exception:
        pass
    return None


def _girada(objeto, matriz):
    """Ponto, retangulo ou quadrilatero do MuPDF levado para a pagina girada."""
    if isinstance(objeto, (fitz.Point, fitz.Rect, fitz.Quad)):
        return objeto * matriz
    return objeto


def _endireitar(dados, pagina):
    """Pagina com rotacao (/Rotate 90, 180, 270): o MuPDF entrega o texto nas
    coordenadas da pagina SEM a rotacao, mas a desenha (e recorta) girada.
    Num livro escaneado com seis paginas de ponta-cabeca, o texto delas saia
    de tras para a frente -- a ultima linha da folha primeiro -- e cada
    recorte pegava o lado oposto da pagina. Tudo passa para a pagina como
    ela e vista."""
    if not pagina.rotation:
        return dados
    matriz = pagina.rotation_matrix
    giro = fitz.Matrix(matriz.a, matriz.b, matriz.c, matriz.d, 0, 0)
    for bloco in dados.get("blocks", []):
        if bloco.get("bbox"):
            bloco["bbox"] = tuple(fitz.Rect(bloco["bbox"]) * matriz)
        for linha in bloco.get("lines", []):
            if linha.get("bbox"):
                linha["bbox"] = tuple(fitz.Rect(linha["bbox"]) * matriz)
            if linha.get("dir"):
                linha["dir"] = tuple(fitz.Point(linha["dir"]) * giro)
            for span in linha.get("spans", []):
                if span.get("bbox"):
                    span["bbox"] = tuple(fitz.Rect(span["bbox"]) * matriz)
                if span.get("origin"):
                    span["origin"] = tuple(fitz.Point(span["origin"]) * matriz)
    dados["width"], dados["height"] = pagina.rect.width, pagina.rect.height
    return dados


def _desenhos_da_pagina(pagina) -> list:
    """`get_drawings()` na pagina como ela e vista (ver `_endireitar`)."""
    desenhos = pagina.get_drawings()
    if not pagina.rotation:
        return desenhos
    matriz = pagina.rotation_matrix
    for desenho in desenhos:
        if desenho.get("rect") is not None:
            desenho["rect"] = fitz.Rect(desenho["rect"]) * matriz
        desenho["items"] = [tuple(_girada(parte, matriz) for parte in item)
                            for item in desenho.get("items") or []]
    return desenhos


def _consertar(dados, pagina):
    """Aplica a tabela de ligaduras do EPUB paginado (ver pdf_service) e poe
    o texto na pagina como ela e vista (ver `_endireitar`)."""
    try:
        from services.pdf_service import consertar_texto, tabela_de_texto
        tabela = tabela_de_texto(pagina.parent)
    except Exception:
        tabela = None
    if tabela:
        documento = pagina.parent
        for bloco in dados.get("blocks", []):
            for linha in bloco.get("lines", []):
                anterior = ""
                for span in linha.get("spans", []):
                    span["text"] = consertar_texto(documento, span["text"], anterior)
                    anterior = span["text"] or anterior
    # EPUB e extraido com recorte infinito (ver _recorte) e o MuPDF devolve o
    # tamanho DO RECORTE como tamanho da pagina: 4 bilhoes de pontos. Toda
    # linha caia "na margem superior" e a analise do livro (titulos, listas,
    # dialogo) ficava sem nenhuma linha para medir.
    if (dados.get("height") or 0) > 1e6 or (dados.get("width") or 0) > 1e6:
        dados["width"], dados["height"] = pagina.rect.width, pagina.rect.height
    return _endireitar(dados, pagina)


def _reatar_linhas_partidas(blocos_texto):
    """Devolve os blocos com as linhas que a formula partiu emendadas.

    No artigo com matematica, o PDF quebra a LINHA no meio toda vez que
    aparece um simbolo alto (raiz, somatorio) ou um indice: "...updates
    parameters as theta = theta - alfa . g /" num bloco, a raiz em outro, o
    resto da frase num terceiro. Cada pedaco saia como paragrafo proprio
    ("p", "qPt") e a frase ficava cortada em tres.

    Prova exigida para emendar -- tabela e colunas nunca tem as tres juntas:
      * o pedaco comeca onde o anterior acabou (ate 8 pt de distancia);
      * os dois estao na mesma altura da pagina;
      * a emenda cai num simbolo: um dos lados esta em fonte diferente da
        do texto da pagina, ou em tamanho de indice.
    Nada e apagado: os pedacos so mudam de linha.
    """
    conta = {}
    for bloco in blocos_texto:
        for linha in bloco.get("lines", []):
            for span in linha.get("spans", []):
                texto = (span.get("text") or "").strip()
                if texto:
                    chave = (span.get("font"), round(span.get("size") or 0))
                    conta[chave] = conta.get(chave, 0) + len(texto)
    if not conta:
        return blocos_texto
    fonte, tamanho = max(conta, key=conta.get)

    def especial(span):
        return (span.get("font") != fonte
                or (span.get("size") or 0) <= tamanho * 0.85)

    def ponta(linha, fim):
        spans = [sp for sp in linha.get("spans", []) if (sp.get("text") or "").strip()]
        if not spans:
            return None
        return spans[-1] if fim else spans[0]

    def horizontal(linha):
        return abs((linha.get("dir") or (1.0, 0.0))[0]) >= 0.99

    pontas = {}     # id(linha de saida) -> caixa do ultimo pedaco emendado
    saida = []
    mudou = False
    for bloco in blocos_texto:
        destino = None
        for linha in bloco.get("lines", []):
            ultima = saida[-1]["lines"][-1] if saida and saida[-1]["lines"] else None
            if ultima is not None and horizontal(ultima) and horizontal(linha):
                caixa_a = pontas.get(id(ultima), ultima["bbox"])
                caixa_b = linha["bbox"]
                distancia = caixa_b[0] - caixa_a[2]
                comum = min(caixa_a[3], caixa_b[3]) - max(caixa_a[1], caixa_b[1])
                menor = min(caixa_a[3] - caixa_a[1], caixa_b[3] - caixa_b[1])
                fim, inicio = ponta(ultima, True), ponta(linha, False)
                if (-8.0 <= distancia <= 8.0 and menor > 0 and comum >= menor * 0.5
                        and caixa_b[0] > ultima["bbox"][0] + 1
                        and fim is not None and inicio is not None
                        and (especial(fim) or especial(inicio))):
                    spans = list(linha.get("spans", []))
                    texto_a = _texto_da_linha(ultima)
                    texto_b = _texto_da_linha(linha)
                    if (distancia > 1.0 and spans and not texto_a.endswith(" ")
                            and not texto_b.startswith(" ")):
                        spans[0] = dict(spans[0], text=" " + (spans[0].get("text") or ""))
                    # O espaco fino entre a formula e a pontuacao ("g2 ." no
                    # PDF) nao e espaco de texto.
                    for i in range(len(spans) - 2, 0, -1):
                        if (not (spans[i].get("text") or "").strip()
                                and (spans[i + 1].get("text") or "")[:1] in (".", ",", ";", ":")
                                and especial(spans[i - 1])):
                            del spans[i]
                    ultima["spans"] = list(ultima.get("spans", [])) + spans
                    caixa = ultima["bbox"]
                    ultima["bbox"] = (caixa[0], caixa[1], max(caixa[2], caixa_b[2]), caixa[3])
                    pontas[id(ultima)] = caixa_b
                    if destino is None:
                        destino = saida[-1]
                    mudou = True
                    continue
            if destino is None:
                destino = dict(bloco, lines=[])
                saida.append(destino)
            destino["lines"].append(dict(linha))
    # Linha "alta" por causa do simbolo (raiz, chapeu, somatorio): a caixa
    # dela invade a linha de cima e a de baixo, e a ordem de leitura trocava
    # ("2.1 Titulo | segunda linha | primeira linha"). Vale a altura das
    # letras do texto, nao a do simbolo.
    for bloco in saida:
        for linha in bloco["lines"]:
            caixa = linha["bbox"]
            if caixa[3] - caixa[1] <= tamanho * 1.6 or not horizontal(linha):
                continue
            letras = [sp["bbox"] for sp in linha.get("spans", [])
                      if (sp.get("text") or "").strip() and not especial(sp)
                      and sp.get("bbox")]
            if not letras:
                continue
            topo = min(c[1] for c in letras)
            base = max(c[3] for c in letras)
            if base - topo < (caixa[3] - caixa[1]) - 1:
                linha["bbox"] = (caixa[0], topo, caixa[2], base)
                mudou = True
    if not mudou:
        return blocos_texto
    for bloco in saida:
        caixas = [l["bbox"] for l in bloco["lines"]]
        bloco["bbox"] = (min(c[0] for c in caixas), min(c[1] for c in caixas),
                         max(c[2] for c in caixas), max(c[3] for c in caixas))
    return saida


def _reunir_palavras_espalhadas(blocos_texto):
    """Linha justificada que o PDF espalhou volta a ser UMA linha.

    Na ultima linha da pagina, o gerador do PDF estica a linha justificada
    ate a margem e desenha cada palavra solta ("...simboliza o seu" ........
    "passado."). O MuPDF entrega cada pedaco como uma linha propria, e a
    frase saia partida em dois paragrafos ("...o seu" | "passado.").

    Prova exigida -- tabela sem grade tambem poe pedacos lado a lado. Sempre:
      * os pedacos estao na mesma altura e seguem da esquerda para a direita;
      * juntos vao ate a margem direita do bloco (linha justificada);
      * nenhum pedaco e monoespacado (codigo alinhado com espacos).
    E mais uma destas:
      * o espaco entre os pedacos e o MESMO (92 pt, 92 pt): e o espaco que a
        justificacao distribuiu. Entre celulas ele depende do tamanho de cada
        palavra;
      * o bloco e prosa: duas linhas inteiras de margem a margem, e no maximo
        um terco das linhas partido (na tabela, quase toda linha e partida);
      * e a ultima linha do bloco, a unica partida, embaixo de uma linha cheia
        (o paragrafo que continua na pagina seguinte, ou que veio da anterior).
    Nada e apagado: os pedacos so passam para a mesma linha.
    """
    def horizontal(linha):
        return abs((linha.get("dir") or (1.0, 0.0))[0]) >= 0.99

    def mono(linha):
        return any("mono" in (sp.get("font") or "").lower()
                   or "courier" in (sp.get("font") or "").lower()
                   for sp in linha.get("spans", []))

    def mesma_altura(a, b):
        comum = min(a[3], b[3]) - max(a[1], b[1])
        menor = min(a[3] - a[1], b[3] - b[1])
        return menor > 0 and comum >= menor * 0.6

    saida = []
    mudou = False
    for bloco in blocos_texto:
        linhas = bloco.get("lines", [])
        if len(linhas) < 2 or not all(horizontal(l) and l.get("bbox") for l in linhas):
            saida.append(bloco)
            continue
        # Fileiras: pedacos consecutivos na mesma altura, da esquerda para a direita.
        fileiras = []
        for linha in linhas:
            anterior = fileiras[-1][-1] if fileiras else None
            if (anterior is not None and mesma_altura(anterior["bbox"], linha["bbox"])
                    and linha["bbox"][0] >= anterior["bbox"][2] - 1):
                fileiras[-1].append(linha)
            else:
                fileiras.append([linha])
        partidas = [f for f in fileiras if len(f) > 1]
        if not partidas:
            saida.append(bloco)
            continue
        esquerda = min(l["bbox"][0] for l in linhas)
        direita = max(l["bbox"][2] for l in linhas)
        largura = max(1.0, direita - esquerda)
        cheias = sum(1 for f in fileiras if len(f) == 1
                     and f[0]["bbox"][2] - f[0]["bbox"][0] >= largura * 0.9)
        prosa = cheias >= 2 and len(partidas) * 3 <= len(fileiras)

        def esticada(fileira, indice):
            if (any(mono(l) for l in fileira)
                    or fileira[-1]["bbox"][2] < direita - largura * 0.03
                    or any(not any(c.isalpha() for c in _texto_da_linha(l)) for l in fileira)):
                return False
            vaos = [b["bbox"][0] - a["bbox"][2] for a, b in zip(fileira, fileira[1:])]
            if len(vaos) >= 2 and max(vaos) - min(vaos) <= max(1.5, largura * 0.01):
                return True
            if prosa:
                return True
            return (len(vaos) == 1 and indice == len(fileiras) - 1 and len(partidas) == 1
                    and cheias >= 1)

        reunir = {i for i, f in enumerate(fileiras) if len(f) > 1 and esticada(f, i)}
        if not reunir:
            saida.append(bloco)
            continue
        novas = []
        for indice, fileira in enumerate(fileiras):
            if indice not in reunir:
                novas.extend(fileira)
                continue
            primeira = dict(fileira[0])
            spans = list(primeira.get("spans", []))
            for pedaco in fileira[1:]:
                extra = list(pedaco.get("spans", []))
                if (extra and not _texto_da_linha(primeira).endswith(" ")
                        and not (extra[0].get("text") or "").startswith(" ")):
                    extra[0] = dict(extra[0], text=" " + (extra[0].get("text") or ""))
                spans += extra
                primeira["spans"] = spans
            caixas = [l["bbox"] for l in fileira]
            primeira["bbox"] = (min(c[0] for c in caixas), min(c[1] for c in caixas),
                                max(c[2] for c in caixas), max(c[3] for c in caixas))
            novas.append(primeira)
        saida.append(dict(bloco, lines=novas))
        mudou = True
    return saida if mudou else blocos_texto


# Caracteres de controle: nenhum texto de livro os usa e, na tela, viram um
# quadrado. Um livro inteiro abria cada nota de rodape com o BEL (U+0007).
# Tabulacao e quebra de linha ficam -- e o DEL (U+007F) tambem: ha livro em
# que ele ocupa o lugar da ligadura "fi" ("in\x7fnito"), e apagar fazia
# "innito".
_CONTROLES = str.maketrans({codigo: None for codigo in
                            [*range(0, 9), 11, 12, *range(14, 32)]})


def _limpar_spans(dados):
    """Primeira passada na pagina, em cada trecho de texto do extrator:
      * tira os caracteres de controle;
      * desfaz os acentos estragados por quem fez o arquivo ("Ã§" -> "ç",
        core/texto.py; texto certo volta igual);
      * tira o glifo desenhado duas vezes no mesmo lugar -- a bolinha de
        lista composta em duas fontes, uma por cima da outra, saia "••" e a
        lista inteira virava um paragrafo so.
    """
    for bloco in dados.get("blocks", []):
        if bloco.get("type") != 0:
            continue
        for linha in bloco.get("lines", []):
            spans = linha.get("spans") or []
            for span in spans:
                texto = span.get("text") or ""
                if texto:
                    limpo = consertar_codificacao(texto.translate(_CONTROLES))
                    if limpo != texto:
                        span["text"] = limpo
            if len(spans) >= 2:
                linha["spans"] = _sem_glifo_dobrado(spans)


# Sinais de lista: so eles saem quando dobrados. "--", "**" e ".." podem ser
# texto (opcao de linha de comando, enfase, reticencias).
_SINAIS_DE_LISTA = set("•‣◦⁃∙·▪●○■□"
                       "◆◇►▸✓✔➢➤")


def _sem_glifo_dobrado(spans):
    """O mesmo sinal de lista em dois trechos seguidos, encostados (no
    mesmo lugar ou um colado no outro), e um desenho so: o livro compunha a
    bolinha em duas fontes e o extrator devolvia "••"."""
    saida = [spans[0]]
    for span in spans[1:]:
        texto = (span.get("text") or "").strip()
        anterior = saida[-1]
        if (len(texto) == 1 and texto in _SINAIS_DE_LISTA
                and texto == (anterior.get("text") or "").strip()):
            a, b = anterior.get("bbox"), span.get("bbox")
            if a and b and max(a[0], b[0]) - min(a[2], b[2]) <= 1.5:
                continue
        saida.append(span)
    return saida


def _achatar_capitular(dados):
    """Capitular (a letra grande que abre o capitulo) volta ao corpo do texto.

    A linha "– H" (31 pt) + "onestamente, este carro..." (11 pt) tinha o
    tamanho da letra grande: nao se juntava ao resto do paragrafo ("...–
    Meus" | "cabelos bateram") e as vezes virava titulo. Alguns EPUBs ainda
    repetem a primeira palavra -- uma vez para a capitular, outra para o
    texto ("– Honestamente,– Honestamente, este carro"): fica uma so.
    """
    for bloco in dados.get("blocks", []):
        if bloco.get("type") != 0:
            continue
        for linha in bloco.get("lines", [])[:1]:
            spans = [s for s in linha.get("spans", []) if s.get("text")]
            corpo = _tamanho_tipico(linha)
            if len(spans) < 2 or not corpo:
                continue
            grandes = 0
            while grandes < len(spans) and spans[grandes].get("size", 0.0) >= corpo * 1.6:
                grandes += 1
            capitular = "".join(s["text"] for s in spans[:grandes])
            resto = spans[grandes:]
            texto_resto = "".join(s["text"] for s in resto)
            if (not grandes or not (1 <= len(capitular.strip()) <= 4)
                    or not any(c.isalpha() for c in capitular)
                    or len(texto_resto.strip()) < 6
                    or any(s.get("size", 0.0) >= corpo * 1.6 for s in resto)):
                continue
            for span in spans[:grandes]:
                span["size"] = corpo
                span["font"] = resto[0].get("font", span.get("font", ""))
                span["flags"] = resto[0].get("flags", span.get("flags", 0))
            # A caixa da linha passa a ser a do texto, sem a altura da letra.
            caixas = [s["bbox"] for s in resto if s.get("bbox") and s["text"].strip()]
            if caixas and linha.get("bbox"):
                linha["bbox"] = (linha["bbox"][0], min(c[1] for c in caixas),
                                 linha["bbox"][2], max(c[3] for c in caixas))
            # Primeira palavra escrita duas vezes: sai a primeira copia.
            inteiro = capitular + texto_resto
            for corte in range(min(40, len(inteiro) // 2), len(capitular), -1):
                if (inteiro[corte:corte * 2] == inteiro[:corte]
                        and not inteiro[corte * 2:corte * 2 + 1].isalnum()
                        and not inteiro[corte - 1:corte].isspace()):
                    sobra = corte
                    for span in spans:
                        tirar = min(sobra, len(span["text"]))
                        span["text"] = span["text"][tirar:]
                        sobra -= tirar
                        if not sobra:
                            break
                    break


def _desespremer_tabela(blocos_texto, corpo):
    """Tabela que o conversor espremeu em colunas de uma silaba por linha.

    Ao paginar um EPUB, a tabela larga sai com colunas de poucos pontos de
    largura, uma EM CIMA da outra: "jan." | "Frank" | "Ca-" na primeira
    linha, "1957" | "Ro-" | "pi-" na segunda... Lido linha a linha virava
    "jan.Frank 1957Ro", "Caseph", "piWei". Aqui cada coluna e lida de cima
    para baixo (desfazendo a divisao silabica) e as celulas da mesma linha
    da tabela voltam juntas, separadas por travessao: "jan. 1957 — Frank
    Rosenblatt descreve o Perceptron... — Capitulo 1".

    So age com a prova de que a pagina esta quebrada: colunas estreitas
    cujas letras se SOBREPOEM na horizontal -- o que nenhuma diagramacao de
    verdade faz. Devolve a lista de blocos (a mesma, se nao houver nada).
    """
    estreitas = []
    for bloco in blocos_texto:
        for linha in bloco.get("lines", []):
            texto = _texto_da_linha(linha).strip()
            caixa = linha.get("bbox")
            if (texto and caixa and caixa[2] - caixa[0] <= corpo * 4.5 and len(texto) <= 14
                    and abs((linha.get("dir") or (1.0, 0.0))[0]) >= 0.5):
                estreitas.append((bloco, linha))
    if len(estreitas) < 4:
        return blocos_texto
    # Colunas: linhas que comecam no mesmo x.
    colunas = []
    for _bloco, linha in sorted(estreitas, key=lambda par: par[1]["bbox"][0]):
        if colunas and abs(colunas[-1][0]["bbox"][0] - linha["bbox"][0]) <= 1.5:
            colunas[-1].append(linha)
        else:
            colunas.append([linha])

    def sobrepostas(coluna_a, coluna_b, minimo=3.0):
        for a in coluna_a:
            for b in coluna_b:
                ca, cb = a["bbox"], b["bbox"]
                altura = min(ca[3] - ca[1], cb[3] - cb[1])
                if (altura > 0 and min(ca[3], cb[3]) - max(ca[1], cb[1]) >= altura * 0.6
                        and min(ca[2], cb[2]) - max(ca[0], cb[0]) >= minimo):
                    return True
        return False

    quebradas = set()
    for i, coluna in enumerate(colunas):
        for outra in colunas[i + 1:]:
            if outra[0]["bbox"][0] - coluna[0]["bbox"][0] > corpo * 3:
                break
            if sobrepostas(coluna, outra):
                quebradas.update((id(coluna), id(outra)))
    if len(quebradas) < 2:
        return blocos_texto
    # Com a tabela provada, a coluna vizinha que apenas ENCOSTA numa das
    # quebradas (um ponto de sobreposicao) e da mesma tabela: sem isso a
    # primeira coluna ficava de fora e saia aos pedacos ("Es", "tudo da").
    mudou = True
    while mudou:
        mudou = False
        for coluna in colunas:
            if id(coluna) in quebradas:
                continue
            if any(id(outra) in quebradas
                   and abs(outra[0]["bbox"][0] - coluna[0]["bbox"][0]) <= corpo * 3
                   and sobrepostas(coluna, outra, 1.0) for outra in colunas):
                quebradas.add(id(coluna))
                mudou = True
    colunas = [c for c in colunas if id(c) in quebradas]

    # Linhas da tabela. Dentro da celula as linhas vem encostadas; a celula
    # seguinte comeca um pouco mais abaixo (o respiro da tabela). Na coluna
    # de texto mais comprido esse respiro e de poucos pontos, mas a divisa
    # vale para TODAS as colunas: basta uma delas mostrar o salto.
    divisas = set()
    for coluna in colunas:
        coluna.sort(key=lambda l: l["bbox"][1])
        for a, b in zip(coluna, coluna[1:]):
            altura = max(1.0, a["bbox"][3] - a["bbox"][1])
            if b["bbox"][1] - a["bbox"][3] > altura * 0.4:
                divisas.add(round(b["bbox"][1], 1))
    divisas = sorted(divisas)

    def fileira_de(linha):
        return sum(1 for d in divisas if d <= linha["bbox"][1] + 2.0)

    celulas = []
    grupos = {}
    for ordem, coluna in enumerate(colunas):
        for linha in coluna:
            chave = (fileira_de(linha), ordem)
            if chave not in grupos:
                grupos[chave] = []
                celulas.append((chave, grupos[chave]))
            grupos[chave].append(linha)
    celulas.sort(key=lambda par: par[0])
    fileiras = []
    for (indice, ordem), linhas in celulas:
        if fileiras and fileiras[-1]["indice"] == indice:
            fileiras[-1]["celulas"].append((ordem, linhas))
        else:
            fileiras.append({"indice": indice, "celulas": [(ordem, linhas)]})

    def texto_da_celula(linhas):
        partes = ""
        for linha in linhas:
            pedaco = _texto_da_linha(linha).strip()
            if partes.endswith("­"):
                partes = partes[:-1] + pedaco
            elif partes.endswith("-") and pedaco[:1].islower():
                partes += pedaco
            else:
                partes += (" " if partes else "") + pedaco
        return partes.replace("­", "")

    usadas = {id(l) for _o, linhas in celulas for l in linhas}
    saida = []
    for bloco in blocos_texto:
        sobra = [l for l in bloco.get("lines", []) if id(l) not in usadas]
        if len(sobra) == len(bloco.get("lines", [])):
            saida.append(bloco)
        elif sobra:
            caixas = [l["bbox"] for l in sobra if l.get("bbox")]
            saida.append(dict(bloco, lines=sobra, bbox=(
                min(c[0] for c in caixas), min(c[1] for c in caixas),
                max(c[2] for c in caixas), max(c[3] for c in caixas))) if caixas else bloco)
    for fileira in fileiras:
        partes = sorted(fileira["celulas"], key=lambda par: par[0])
        linhas = [l for _o, ls in partes for l in ls]
        modelo = dict(linhas[0]["spans"][0])
        modelo["text"] = " — ".join(texto_da_celula(ls) for _o, ls in partes)
        caixa = (min(l["bbox"][0] for l in linhas), min(l["bbox"][1] for l in linhas),
                 max(l["bbox"][2] for l in linhas), max(l["bbox"][3] for l in linhas))
        saida.append({"type": 0, "bbox": caixa, "fileira_de_tabela": True,
                      "lines": [{"bbox": caixa, "dir": (1.0, 0.0), "spans": [modelo]}]})
    return saida


def _limpar(texto: str) -> str:
    texto = texto.replace("ﬁ", "fi").replace("ﬂ", "fl")
    texto = texto.replace("­", "")            # hifen condicional
    texto = texto.replace("’", "'").replace("‘", "'")
    texto = texto.replace("“", '"').replace("”", '"')
    texto = _RE_ESPACOS.sub(" ", texto)
    return texto.strip()


_RE_ENDERECO_ESPACADO = re.compile(r"\bhttps?: //\s?\S+")


def _colar_endereco(texto: str) -> str:
    """Devolve o texto com os enderecos espacados colados de volta.

    Alguns livros em LaTeX compoem o endereco com um espaco depois de cada
    ponto e de cada barra ("https: // thinkpython. com/ code/ flower. py"):
    na tela ficava ilegivel e o link nao abria.

    Prova de que e endereco espacado: "http: //" com o espaco no meio, que
    nenhum texto escreve assim. Dali em diante so se cola o pedaco que vem
    depois de ponto, barra ou sublinhado e comeca em minuscula ou numero --
    a palavra seguinte da frase ("...flower. py , also") fica separada, e a
    frase nova depois do ponto final ("...exemplo. Depois") tambem.
    """
    if ": //" not in texto:
        return texto

    def colar(achado):
        return achado.group(0).replace(": //", "://").replace(":// ", "://")

    texto = _RE_ENDERECO_ESPACADO.sub(colar, texto)
    partes = texto.split(" ")
    saida = []
    dentro = False
    for i, parte in enumerate(partes):
        ponta = saida[-1][-1:] if (dentro and saida) else ""
        seguinte = partes[i + 1] if i + 1 < len(partes) else "."
        # Depois de barra ou sublinhado o pedaco so e do endereco se ele mesmo
        # continua (acaba em ponto/barra) ou se a pontuacao da frase vem logo
        # atras -- "http://a.com/ e depois" fica como esta. Depois de ponto,
        # so em minuscula/numero.
        if parte and ((ponta in ("/", "_") and parte[:1].isalnum()
                       and (parte[-1:] in "./_"
                            or seguinte in (".", ",", ";", ":", ")")))
                      or (ponta == "." and (parte[:1].islower()
                                            or parte[:1].isdigit()))):
            saida[-1] += parte
            continue
        # A pontuacao da frase encosta no endereco que acabou.
        if dentro and saida and parte in (".", ",", ";", ":", ")"):
            saida[-1] += parte
            dentro = False
            continue
        dentro = "://" in parte
        saida.append(parte)
    return " ".join(saida)


# Marcadores desenhados com as fontes Symbol/Wingdings do Word: o extrator os
# devolve na area de uso privado do Unicode, que nenhuma fonte de leitura tem
# -- na tela viravam um quadrado vazio e a lista nao era reconhecida.
_MARCADORES_PRIVADOS = str.maketrans({
    "\uf0b7": "\u2022", "\uf0a7": "\u25aa", "\uf076": "\u2022", "\uf0d8": "\u2022",
    "\uf0a8": "\u2022", "\uf06e": "\u25aa", "\uf0fc": "\u2713", "\uf0e0": "\u2192",
    "\uf0ad": "\u2022", "\uf02d": "\u2013",
    # O MuPDF grava TODO hifen como inseparavel (U+2011) ao converter EPUB
    # para PDF; de volta ao hifen comum, a busca acha "Self-Play" e a quebra
    # de silaba no fim da linha e desfeita pela regra de sempre.
    "\u2011": "-",
})


def _texto_da_linha(linha) -> str:
    texto = "".join(span.get("text", "") for span in linha.get("spans", []))
    return texto.translate(_MARCADORES_PRIVADOS)


_FONTES_MONO = ("mono", "courier", "consol", "menlo", "inconsolata", "source code",
                "fira code", "dejavu sans mono", "andale")

# Fontes de formula e simbolo que o PDF costuma marcar como monoespacadas. Num
# livro de matematica elas cobrem boa parte da pagina; sem esta excecao, o
# livro inteiro seria classificado como tecnico e sairia pintado como codigo.
# So fontes de FORMULA. "cmr"/"cmbx" (Computer Modern Roman) ficaram de fora:
# sao o corpo de texto de todo PDF feito em LaTeX, e com elas qualquer tese
# ou artigo em prosa era classificado como livro de matematica.
_FONTES_MATEMATICA = ("cmmi", "cmsy", "cmex", "msam", "msbm", "mathematical",
                      "euclid", "mtsy", "mtmi", "wasy", "stixmath", "stixtwomath",
                      "mathjax", "xits", "asana", "latinmodernmath",
                      "latinmodern math", "cambriamath", "cambria math", "math")
_FONTES_SIMBOLO = ("symbol", "dingbat", "wingding", "marlett")
_FONTES_NAO_MONO = _FONTES_MATEMATICA + _FONTES_SIMBOLO


def _eh_matematica(span) -> bool:
    nome = span.get("font", "").lower()
    return any(x in nome for x in _FONTES_MATEMATICA)


def _eh_negrito(span) -> bool:
    return bool(span.get("flags", 0) & 16) or "bold" in span.get("font", "").lower()


# Linha que parece codigo PELO CONTEUDO. Serve para livros em que o codigo
# perdeu a fonte monoespacada (PDF gerado pelo Calibre a partir de e-book:
# o livro inteiro numa fonte so).
_RE_PREFIXO_CODIGO = re.compile(
    # \b depois das palavras: sem ele, "importante" e "variavel" casavam.
    r"^(?:(?:var|let|const|function|return|else|import|export|def|class)\b|print\(|"
    r"if\s*\(|for\s*\(|while\s*\(|switch\s*\(|document\.|console\.|window\.|"
    r"alert\(|prompt\(|confirm\(|parseInt\(|parseFloat\(|Math\.|</?[a-zA-Z][\w-]*[\s>/]|"
    # Abertura de documento HTML e comentario: "<!DOCTYPE html>", "<!-- ... -->".
    r"<!(?:DOCTYPE\b|doctype\b|--)|"
    # Prompts de Python/IPython/terminal ("In [3]: df.head()", ">>> x = 1", "$ pip").
    r"(?:In|Out)\s*\[\d*\]:|>>>\s|\$\s+\w|from\s+\w+(?:\.\w+)*\s+import\s)")
_RE_SO_PONTUACAO_CODIGO = re.compile(r"^[\"'`)\]};,+\s]{1,8}$")
_RE_CHAMADA_OU_ATRIBUICAO = re.compile(r"^[\w.$\[\]]+\s*(?:=|\+=|-=|\+\+|--|\()")


def _centro_dentro(bbox, caixa) -> bool:
    if not bbox:
        return False
    cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    return caixa[0] <= cx <= caixa[2] and caixa[1] <= cy <= caixa[3]


def _texto_das_linhas(linhas) -> str:
    """Texto de um recorte (tabela), para busca, indice e leitura em voz
    alta: uma linha da tabela por linha de texto, celulas separadas por
    " | ". O recorte continua sendo o que se VE; este texto nao e exibido.
    """
    linhas = sorted((l for l in linhas if l.get("bbox") and _texto_da_linha(l).strip()),
                    key=lambda l: (l["bbox"][1], l["bbox"][0]))
    fileiras = []
    for linha in linhas:
        caixa = linha["bbox"]
        altura = max(1.0, caixa[3] - caixa[1])
        if fileiras and caixa[1] < fileiras[-1][0] - altura * 0.5:
            fileiras[-1][1].append(linha)
            fileiras[-1][0] = max(fileiras[-1][0], caixa[3])
        else:
            fileiras.append([caixa[3], [linha]])
    saida = []
    for _base, celulas in fileiras:
        celulas.sort(key=lambda l: l["bbox"][0])
        saida.append(" | ".join(_limpar(_texto_da_linha(l)) for l in celulas))
    return "\n".join(t for t in saida if t)


def _texto_da_caixa(blocos_texto, caixa) -> str:
    return _texto_das_linhas([l for b in blocos_texto for l in b.get("lines", [])
                              if _centro_dentro(l.get("bbox"), caixa)])


def _dentro(bbox, caixa, minimo) -> bool:
    """Pelo menos `minimo` da area de `bbox` esta dentro de `caixa`?"""
    largura = min(bbox[2], caixa[2]) - max(bbox[0], caixa[0])
    altura = min(bbox[3], caixa[3]) - max(bbox[1], caixa[1])
    area = max(1e-6, (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]))
    return largura > 0 and altura > 0 and largura * altura / area >= minimo


def _ocr_legivel(blocos) -> bool:
    """True se o texto que o OCR leu dentro de uma figura sao palavras.

    Dentro de uma foto o OCR inventa letras ("a5ô010f", "c0i15ectetvf",
    "51t"): isso nao deve ir para a busca nem para a voz. Dentro de um
    quadro de exemplo ele le frases de verdade. Sinal usado: no ruido, letra
    e numero aparecem misturados na mesma "palavra"; no texto, quase nunca.
    """
    palavras = [p.strip(".,;:!?()[]\"'•-–—") for b in blocos for l in b.get("lines", [])
                for p in _texto_da_linha(l).split()]
    palavras = [p for p in palavras if p]
    if len(palavras) < 8:
        return False
    misturadas = sum(1 for p in palavras
                     if any(c.isdigit() for c in p) and any(c.isalpha() for c in p))
    de_letras = sum(1 for p in palavras if len(p) >= 2 and p.isalpha()
                    and any(c in "aeiouáéíóúâêôãõàAEIOUÁÉÍÓÚÂÊÔÃÕÀ" for c in p))
    return misturadas <= len(palavras) * 0.03 and de_letras >= len(palavras) * 0.75


def _tabela_que_vem_de_cima(desenhos, altura_pag: float) -> Optional[tuple]:
    """Caixa da tabela que continua da pagina anterior, ou None.

    A tabela partida entre duas paginas chega sem cabecalho e sem a regua de
    cima: o localizador de tabelas perdia a primeira fileira (ou a tabela
    toda) e as celulas saiam como paragrafos soltos ("random()", "7328249")
    no alto da pagina.

    Prova de que e continuacao de tabela, e nao texto comum -- uma das duas:
      a) as duas reguas verticais da moldura COMECAM ACIMA da folha (a
         moldura foi desenhada inteira e a pagina a cortou), acabam na mesma
         altura e ha pelo menos uma regua vertical de celula entre elas;
      b) a moldura abre no alto da folha (primeiros 12%), fechada por regua
         em cima e embaixo, com pelo menos duas reguas de celula em posicoes
         diferentes.
    Nos dois casos a regua de baixo fecha a moldura (ou a moldura segue alem
    do pe da folha: a tabela continua de novo). A caixa de codigo com borda,
    que tambem pode vir cortada, e barrada por quem chama (`_texto_e_codigo`).
    """
    caixas = [d["rect"] for d in desenhos if d.get("rect") is not None]
    verticais = [r for r in caixas if r.width < 3 and r.height > 10]

    def moldura(candidatas):
        if len(candidatas) < 2:
            return None
        esquerda = min(candidatas, key=lambda r: r.x0)
        direita = max(candidatas, key=lambda r: r.x0)
        largura = direita.x0 - esquerda.x0
        if (largura < 100 or abs(esquerda.y1 - direita.y1) > 3
                or abs(esquerda.y0 - direita.y0) > 3):
            return None
        return esquerda, direita, largura

    def regua(y, largura):
        return any(r.height < 3 and r.width > largura * 0.9 and abs(r.y0 - y) < 3
                   for r in caixas)

    minimo = 1
    achada = moldura([r for r in verticais if r.y0 < -2 and r.y1 > 15])
    if achada is None:
        minimo = 2
        achada = moldura([r for r in verticais
                          if -2 <= r.y0 < altura_pag * 0.12 and r.height > 30])
        if achada is None or not regua(achada[0].y0, achada[2]):
            return None
    esquerda, direita, largura = achada
    fundo = esquerda.y1
    if fundo <= altura_pag and not regua(fundo, largura):
        return None
    internas = [r for r in verticais if r.y0 >= -2 and r.y1 <= fundo + 2
                and esquerda.x0 + 5 < r.x0 < direita.x0 - 5]
    if len({round(r.x0 / 4) for r in internas}) < minimo:
        return None
    topo = max(0.0, min(r.y0 for r in internas) if minimo == 1 else esquerda.y0)
    return (float(esquerda.x0), float(topo), float(direita.x1), float(min(fundo, altura_pag)))


def _celulas_formam_tabela(linhas) -> bool:
    """As celulas extraidas (lista de linhas) sao de uma tabela de verdade?

    Pelo menos duas colunas com conteudo na maioria das linhas e a maior
    parte das celulas preenchida. Primeira coluna so de numeros e a
    numeracao de linhas de uma listagem de codigo, nao uma tabela.
    """
    def cheia(celula):
        return bool(celula and str(celula).strip())

    linhas = [l for l in (linhas or []) if l]
    if len(linhas) == 1:
        # Tabela partida entre duas paginas: so o cabecalho coube nesta.
        return len(linhas[0]) >= 3 and all(cheia(c) for c in linhas[0])
    if len(linhas) < 2:
        return False
    colunas = max(len(l) for l in linhas)
    if colunas < 2:
        return False

    total = sum(len(l) for l in linhas)
    if sum(1 for l in linhas for c in l if cheia(c)) < total * 0.6:
        return False
    com_conteudo = sum(
        1 for j in range(colunas)
        if sum(1 for l in linhas if j < len(l) and cheia(l[j])) >= len(linhas) * 0.5)
    if com_conteudo < 2:
        return False
    primeira = [str(l[0]).replace(" ", "").replace(chr(10), "") for l in linhas if cheia(l[0])]
    if primeira and sum(1 for p in primeira if p.isdigit()) >= len(primeira) * 0.6:
        return False
    return True


# Fontes que so servem a formula (simbolos, italico matematico, sinais
# grandes). O texto corrido nunca e composto nelas.
_RE_FONTE_DE_FORMULA = re.compile(
    r"(?i)(?:^|\+)(?:cm(?:mi|sy|ex|mib|bsy)\d|msam|msbm|eufm|eusm|rsfs|stmary"
    r"|lmmath|[a-z ]*math|mtextra|mt ?sy|txsy|pxsy|symbol)")
_RE_NUMERO_DE_EQUACAO = re.compile(r"^\(\d{1,3}(?:\.\d{1,3})?[a-z]?\)$")
_RE_PALAVRA_DE_PROSA = re.compile(r"[^\W\d_]{3,}")
_RE_SINAL_DE_RELACAO = re.compile("[=<>\u2264\u2265\u2248\u2261\u223c\u221d\u2192\u2190"
                                  "\u21d2\u21d4\u2208\u2282\u2286\u225c\u2260]")
_RE_NUMERO_DE_PASSO = re.compile(r"^\(?\d{1,2}\s?[.)]\)?$")
_RE_LEGENDA_DE_EQUACAO = re.compile(
    r"^\s*(?:equa[cç][aã]o|equation|eq\.)\s*\(?\d+(?:[.\-]\d+)*\)?\s*[:.–—\-]", re.IGNORECASE)
_RE_LEGENDA_DE_ALGORITMO = re.compile(r"^(?:Algorithm|Algoritmo)\s+\d+\s*[:.]?(?:\s|$)")


# Formula composta na fonte do proprio texto (InDesign, Word): sem fonte de
# formula para denunciar, ela se reconhece pela FORMA de cada trecho.
# "MinionPro-It6", "Times-Italic", "Arial-ItalicMT" -- e nao "Literata".
_RE_FONTE_ITALICA = re.compile(r"(?i)italic|oblique|[-_,]it\d*(?:$|[-_,])")
_SINAIS_DE_CONTA = set("=+<>^|\u2212\u00b7\u00d7\u00f7\u2264\u2265\u2260\u2248")


def _sinais_pela_forma(span, maior_da_linha):
    """(caracteres de formula, prova forte) de um trecho em fonte comum:
      * indice e expoente: trecho de ate dois caracteres em letra menor que a
        da linha ("θ" + "0", "x" + "i") -- prova forte;
      * variavel: uma letra so, em italico ("y", "n") -- prova forte;
      * letra grega ou operador matematico ("∑", "√") -- prova forte;
      * sinal de conta do teclado ("=", "+", "<") -- conta, mas sozinho nao
        prova nada: "</body>" e "7 x 1 = 7" tambem os tem.
    Codigo nunca conta: "x = 1" em letra de maquina e programa."""
    if _eh_mono(span):
        return 0, False
    texto = (span.get("text") or "").replace(" ", "")
    if not texto:
        return 0, False
    tamanho = span.get("size") or 0
    if len(texto) <= 2 and maior_da_linha and tamanho <= maior_da_linha * 0.85:
        return len(texto), True
    if (len(texto) == 1 and texto.isalpha()
            and (span.get("flags", 0) & 2 or _RE_FONTE_ITALICA.search(span.get("font") or ""))):
        return 1, True
    fortes = sum(1 for ch in texto if _eh_simbolo_matematico(ch))
    fracos = sum(1 for ch in texto if ch in _SINAIS_DE_CONTA and not _eh_simbolo_matematico(ch))
    return fortes + fracos, fortes > 0


def _caixas_de_formula(blocos_texto, corpo) -> list:
    """Caixas das formulas em destaque (a equacao numa linha so dela).

    A formula tem andares -- fracao, raiz, somatorio com limites em cima e
    embaixo -- e o PDF entrega cada pedaco como uma linha solta: saiam
    paragrafos "Xt", "i=1", "(8)" numa ordem que nao e a da formula. Texto
    corrido nao representa isso; a regiao entra como RECORTE da pagina,
    exatamente como impressa, com o texto junto (busca e voz).

    Prova exigida de cada linha, pela forma:
      * tem sinais em fonte de formula (pelo menos um quarto da linha);
      * tem no maximo tres palavras de texto;
      * comeca recuada em relacao as linhas de prosa vizinhas (a equacao em
        destaque e centrada; o fim de paragrafo "onde x = 2." nao e);
      * nao divide a altura com texto comum (o pedaco de formula no meio
        da frase e a celula de tabela dividem).
    E a caixa final nao pode conter nenhuma linha de prosa.
    """
    linhas = [l for b in blocos_texto for l in b.get("lines", [])
              if l.get("bbox") and _texto_da_linha(l).strip()
              and abs((l.get("dir") or (1.0, 0.0))[0]) >= 0.99]
    medidas = {}
    for linha in linhas:
        sinais = prosa = total = 0
        maior = max(((s.get("size") or 0) for s in linha.get("spans", [])), default=0)
        forma, forte = 0, False
        for span in linha.get("spans", []):
            texto = span.get("text") or ""
            tamanho = len(texto.replace(" ", ""))
            total += tamanho
            if _RE_FONTE_DE_FORMULA.search(span.get("font") or ""):
                sinais += tamanho
            else:
                prosa += len(_RE_PALAVRA_DE_PROSA.findall(texto))
                quantos, prova = _sinais_pela_forma(span, maior)
                forma += quantos
                forte = forte or prova
        # Pela forma, so com prova forte, e nunca em linha de programa
        # ("</body>") nem em item de lista ("• 7 x 1 = 7").
        texto_linha = _texto_da_linha(linha)
        if forte and not (_parece_linha_de_codigo(texto_linha) or _RE_MARCADOR.match(texto_linha)):
            sinais += forma
        medidas[id(linha)] = (sinais, prosa, total)
    de_prosa = [l for l in linhas if medidas[id(l)][1] >= 4]
    if not de_prosa:
        return []
    # A legenda "Equação 4-1. ..." tem o recuo da propria formula: medido
    # contra ela, nenhuma equacao do livro parecia recuada.
    vizinhas = [l for l in de_prosa
                if not _RE_LEGENDA_DE_EQUACAO.match(_texto_da_linha(l))] or de_prosa

    def recuada(linha):
        caixa = linha["bbox"]
        acima = abaixo = None
        for outra in vizinhas:
            c = outra["bbox"]
            if min(c[2], caixa[2]) - max(c[0], caixa[0]) <= 0:
                continue
            if c[3] <= caixa[1] + 2 and (acima is None or c[3] > acima[3]):
                acima = c
            if c[1] >= caixa[3] - 2 and (abaixo is None or c[1] < abaixo[1]):
                abaixo = c
        margens = [c[0] for c in (acima, abaixo) if c is not None]
        return bool(margens) and caixa[0] >= min(margens) + 12

    def de_formula(linha):
        sinais, prosa, total = medidas[id(linha)]
        if sinais >= 1 and prosa <= 3 and sinais * 4 >= total:
            return True
        # "= lim", "= max": o nome do operador vem na fonte do texto.
        return (prosa <= 1 and total <= 12
                and bool(_RE_SINAL_DE_RELACAO.search(_texto_da_linha(linha))))

    def sozinha(linha):
        caixa = linha["bbox"]
        for outra in linhas:
            if outra is linha or de_formula(outra):
                continue
            c = outra["bbox"]
            comum = min(c[3], caixa[3]) - max(c[1], caixa[1])
            if comum < min(c[3] - c[1], caixa[3] - caixa[1]) * 0.5:
                continue
            texto = _texto_da_linha(outra).strip()
            if _RE_NUMERO_DE_EQUACAO.match(texto) or not any(ch.isalpha() for ch in texto):
                continue
            # "mB" em cima do somatorio, "x i": nome de variavel, nao frase.
            if medidas[id(outra)][1] == 0 and len(texto.replace(" ", "")) <= 3:
                continue
            return False
        return True

    candidatas = [l for l in linhas if de_formula(l) and recuada(l) and sozinha(l)]
    candidatas.sort(key=lambda l: l["bbox"][1])
    grupos = []
    for linha in candidatas:
        caixa = linha["bbox"]
        if grupos and caixa[1] <= grupos[-1]["caixa"][3] + corpo * 0.8:
            g = grupos[-1]
            g["linhas"].append(linha)
            g["caixa"] = (min(g["caixa"][0], caixa[0]), min(g["caixa"][1], caixa[1]),
                          max(g["caixa"][2], caixa[2]), max(g["caixa"][3], caixa[3]))
        else:
            grupos.append({"linhas": [linha], "caixa": tuple(caixa)})
    caixas = []
    for grupo in grupos:
        if sum(medidas[id(l)][0] for l in grupo["linhas"]) < 3:
            continue
        # Formula em destaque afirma alguma coisa ("=", "<="): o numerador
        # solto de uma fracao no meio da frase nao.
        if not any(_RE_SINAL_DE_RELACAO.search(_texto_da_linha(l)) for l in grupo["linhas"]):
            continue
        caixa = grupo["caixa"]
        # O lado esquerdo que comeca na margem ("R(T) <=") e o numero da
        # equacao, na margem direita, sao da formula.
        for linha in linhas:
            c = linha["bbox"]
            meio = (c[1] + c[3]) / 2
            if not caixa[1] <= meio <= caixa[3]:
                continue
            texto = _texto_da_linha(linha).strip()
            if ((c[0] >= caixa[2] - 2 and _RE_NUMERO_DE_EQUACAO.match(texto))
                    or (de_formula(linha) and sozinha(linha))
                    # O parentese grande que fecha a formula (")", ")2").
                    or (len(texto) <= 3 and not any(ch.isalpha() for ch in texto)
                        and c[0] >= caixa[0] and sozinha(linha))
                    # O numero do passo, a esquerda ("1.", "2."), do algoritmo
                    # escrito em formulas: sem ele, sobrava "1 ." solto.
                    or (_RE_NUMERO_DE_PASSO.match(texto) and c[2] <= caixa[0] + 2
                        and caixa[0] - c[2] <= corpo * 4)
                    # O limite do somatorio que sobe acima da linha ("mB" em
                    # cima do ∑): curto, sem palavra e encostado na formula.
                    or (len(texto.replace(" ", "")) <= 3 and medidas[id(linha)][1] == 0
                        and _area_comum(c, caixa) > 0)):
                caixa = (min(caixa[0], c[0]), min(caixa[1], c[1]),
                         max(caixa[2], c[2]), max(caixa[3], c[3]))
        caixa = (caixa[0] - 2, caixa[1] - 2, caixa[2] + 2, caixa[3] + 2)
        if any(_centro_dentro(l["bbox"], caixa) for l in de_prosa):
            continue
        # A linha de fora colada na formula (a legenda "Equação 4-3." logo
        # acima) nao entra no recorte: a folga pegava a perna das letras dela.
        meio = (caixa[1] + caixa[3]) / 2
        for linha in linhas:
            c = linha["bbox"]
            if min(c[2], caixa[2]) - max(c[0], caixa[0]) <= 0 or _centro_dentro(c, caixa):
                continue
            centro = (c[1] + c[3]) / 2
            if centro < meio and c[3] > caixa[1] - 2:
                caixa = (caixa[0], min(c[3] + 2.5, meio), caixa[2], caixa[3])
            elif centro > meio and c[1] < caixa[3] + 2:
                caixa = (caixa[0], caixa[1], caixa[2], max(c[1] - 2.5, meio))
        caixas.append(caixa)
    return caixas


def _caixas_de_algoritmo(blocos_texto, reguas) -> list:
    """Caixas dos quadros de algoritmo ("Algorithm 1: ..." entre reguas).

    O pseudocodigo e alinhado por recuo e cheio de formulas; refluido como
    prosa, as linhas se emendavam ("Require: a Require: b m0 <- 0 ...").
    Prova: a legenda "Algorithm N" logo abaixo de uma regua horizontal, e
    mais duas reguas da MESMA largura abaixo dela (a que fecha a legenda e
    a que fecha o quadro). `reguas` sao caixas (x0, y0, x1, y1).
    """
    caixas = []
    for bloco in blocos_texto:
        for linha in bloco.get("lines", []):
            if not _RE_LEGENDA_DE_ALGORITMO.match(_texto_da_linha(linha).strip()):
                continue
            c = linha["bbox"]
            altura = max(1.0, c[3] - c[1])
            topo = [r for r in reguas if c[1] - altura * 1.5 <= r[1] <= c[1] + 2
                    and r[0] <= c[0] + 2]
            if not topo:
                continue
            topo = max(topo, key=lambda r: r[1])
            abaixo = sorted((r for r in reguas if r[1] > c[1] + 2
                             and abs(r[0] - topo[0]) <= 4 and abs(r[2] - topo[2]) <= 4),
                            key=lambda r: r[1])
            if len(abaixo) < 2:
                continue
            caixas.append((topo[0] - 2, topo[1] - 1, topo[2] + 2, abaixo[1][3] + 1))
    return caixas


def _sem_o_texto_das_tabelas(blocos_texto, tabelas) -> list:
    """Tira dos blocos as linhas que estao dentro de alguma tabela."""
    saida = []
    for bloco in blocos_texto:
        linhas = [l for l in bloco.get("lines", [])
                  if not any(_centro_dentro(l.get("bbox"), caixa) for caixa in tabelas)]
        if len(linhas) == len(bloco.get("lines", [])):
            saida.append(bloco)
        elif linhas:
            novo = dict(bloco)
            novo["lines"] = linhas
            novo["bbox"] = (min(l["bbox"][0] for l in linhas), min(l["bbox"][1] for l in linhas),
                            max(l["bbox"][2] for l in linhas), max(l["bbox"][3] for l in linhas))
            saida.append(novo)
    return saida


def _limpar_papel(pix):
    """PNG do recorte em cinza de uma pagina ESCANEADA com o papel branco.

    A interface usa o recorte como mascara (o escuro vira a cor do texto do
    tema). No escaneado o papel nao e branco puro e o verso da folha aparece
    por transparencia: no tema escuro, o codigo vinha sobre um veu com o
    texto da outra pagina por tras. O tom do papel (o mais comum no recorte)
    e o que for mais claro que ele viram branco; a tinta fica mais firme.
    """
    try:
        from PIL import Image
        imagem = Image.frombytes("L", (pix.width, pix.height), bytes(pix.samples),
                                 "raw", "L", pix.stride)
        contagem = imagem.histogram()
        total, acumulado, preto, papel = sum(contagem), 0, None, None
        for valor, quantos in enumerate(contagem):
            acumulado += quantos
            if preto is None and acumulado >= total * 0.02:
                preto = valor
            if papel is None and acumulado >= total * 0.5:
                papel = valor
                break
        branco = max(papel - 18, 120)
        preto = min(preto, branco - 60)
        if branco <= preto:
            return None
        escala = 255.0 / (branco - preto)
        tabela = [0 if v <= preto else 255 if v >= branco else int((v - preto) * escala)
                  for v in range(256)]
        saida = io.BytesIO()
        imagem.point(tabela).save(saida, "PNG")
        return saida.getvalue()
    except Exception:
        return None


def _sem_as_linhas(blocos_texto, fora) -> list:
    """Tira dos blocos as linhas cujo id esta em `fora`."""
    saida = []
    for bloco in blocos_texto:
        linhas = [l for l in bloco.get("lines", []) if id(l) not in fora]
        if len(linhas) == len(bloco.get("lines", [])):
            saida.append(bloco)
        elif linhas:
            saida.append(dict(bloco, lines=linhas, bbox=(
                min(l["bbox"][0] for l in linhas), min(l["bbox"][1] for l in linhas),
                max(l["bbox"][2] for l in linhas), max(l["bbox"][3] for l in linhas))))
    return saida


_RE_COMENTARIO_DE_CODIGO = re.compile(r"^(?://|/\*|\*/|\*\s|<!--|-->|#\s)")


def _linhas_sao_codigo(linhas) -> bool:
    """A maioria das linhas do grupo e codigo (ou comentario de codigo)?"""
    textos = [l["texto"].strip() for l in linhas if l["texto"].strip()]
    if not textos:
        return False
    codigo = sum(1 for t in textos
                 if _parece_linha_de_codigo(t) or _RE_COMENTARIO_DE_CODIGO.match(t))
    if len(textos) == 1:
        return codigo == 1 and not _RE_SO_PONTUACAO_CODIGO.match(textos[0])
    return codigo / len(textos) >= 0.6


def _unir_codigo_em_letra_menor(blocos):
    """Junta os pedacos seguidos de uma listagem em letra menor e devolve o
    recuo de cada linha (pela posicao dela na pagina: 2 espacos por nivel).

    O conversor entrega a listagem em varios blocos ("<script>" | "var nome
    = ...; alert(...);" | "</script>"); cada um virava uma caixa de codigo.
    """
    saida = []
    for bloco in blocos:
        linhas = getattr(bloco, "linhas_menores", None)
        anterior = saida[-1] if saida else None
        if linhas and anterior is not None and getattr(anterior, "linhas_menores", None):
            anterior.linhas_menores = anterior.linhas_menores + linhas
            continue
        saida.append(bloco)
    for bloco in saida:
        linhas = getattr(bloco, "linhas_menores", None)
        if not linhas:
            continue
        margem = min(x0 for x0, _t, _s in linhas)
        partes = []
        for x0, texto, tamanho in linhas:
            passo = max(3.0, (tamanho or 8.0) * 0.67)       # ~1 nivel = 2 espacos
            partes.append("  " * int(round((x0 - margem) / (passo * 2))) + texto)
        bloco.texto = "\n".join(partes)
    return saida


_RE_LEGENDA_DE_FIGURA = re.compile(
    r"^\s*(?:figuras?|fig\.?|ilustra[cç][aã]o|imagens?|fotos?)\s*\.?\s*\d", re.IGNORECASE)


def _levar_figuras_as_legendas(blocos):
    """Figura que o conversor empurrou para o alto da pagina volta para
    junto da legenda dela.

    No livro convertido as imagens da pagina vinham todas em cima e as
    legendas ficavam no meio do texto, sozinhas ("Figura 1.4: Notepad
    criando o arquivo" sem figura nenhuma por perto). So mexe quando a conta
    fecha: tantas figuras soltas quantas legendas soltas, cada figura antes
    da sua legenda.
    """
    def ao_lado(indice, tipos):
        return any(0 <= j < len(blocos) and blocos[j].tipo in tipos
                   for j in (indice - 1, indice + 1))

    legendas = [i for i, b in enumerate(blocos)
                if b.tipo == "legenda" and _RE_LEGENDA_DE_FIGURA.match(b.texto or "")
                and not ao_lado(i, ("imagem",))]
    figuras = [i for i, b in enumerate(blocos)
               if b.tipo == "imagem" and not b.recolorir and not ao_lado(i, ("legenda",))]
    if (not legendas or len(legendas) != len(figuras)
            or any(f > l for f, l in zip(figuras, legendas))):
        return blocos
    destino = dict(zip(legendas, figuras))
    saida = []
    for indice, bloco in enumerate(blocos):
        if indice in figuras:
            continue
        if indice in destino:
            saida.append(blocos[destino[indice]])
        saida.append(bloco)
    return saida


def _parece_linha_de_codigo(texto) -> bool:
    linha = (texto or "").strip()
    if not linha or len(linha) > 110:
        return False
    if _RE_PREFIXO_CODIGO.match(linha) or _RE_SO_PONTUACAO_CODIGO.match(linha):
        return True
    return bool(_RE_CHAMADA_OU_ATRIBUICAO.match(linha)
                and linha.endswith((";", "{", "}", ")")))


def _frase_interrompida(texto_a, texto_b) -> bool:
    """A termina no meio da frase e B a continua.

    B em minuscula continua A. B em Maiuscula so quando A acaba numa palavra
    que nao fecha frase nenhuma -- artigo, preposicao, conjuncao: "...membro
    da equipe Falcoes Noturnos da Cidade de" | "Tingen, especializado...".
    (Nome proprio depois de "de" e o caso comum; frase nova depois de "de",
    nunca.)
    """
    a = (texto_a or "").rstrip()
    b = (texto_b or "").lstrip().lstrip("\"'“‘«(")
    if not a or a[-1] in ".!?:;\"'”»)" or _parece_linha_de_codigo(a) \
            or _parece_linha_de_codigo(b):
        return False
    if b[:1].islower():
        return True
    return b[:1].isupper() and _acaba_sem_fechar_frase(a)


# Palavras que nao terminam frase: quem acaba nelas foi cortado no meio.
_NAO_FECHAM_FRASE = frozenset((
    "a o as os um uma uns umas de da do das dos em na no nas nos num numa ao aos "
    "à às pela pelo pelas pelos para por com sem sob sobre entre até e que mas "
    "nem como seu sua seus suas meu minha the an of and to in on at by for with "
    "from into than").split())


def _acaba_sem_fechar_frase(texto) -> bool:
    """O texto acaba numa palavra que nao fecha frase (ver `_NAO_FECHAM_FRASE`)?

    Exige ao menos quatro palavras antes: "Rua da" sozinha pode ser rotulo,
    e verso curto termina como quiser.
    """
    palavras = texto.split()
    return (len(palavras) >= 5 and "\n" not in texto
            and palavras[-1].lower() in _NAO_FECHAM_FRASE)


# "Table 4: ...", "Figure 2.1 - ...", "Listing 3." (os rotulos em portugues
# estao em `_RE_LEGENDA_FORTE`).
_RE_LEGENDA_EM_INGLES = re.compile(
    r"^\s*(?:figures?|tables?|charts?|listings?|exhibits?)\s*\.?\s*\d+(?:[.\-]\d+)*"
    r"\s*[:.–—\-]", re.IGNORECASE)


def continua_na_pagina_seguinte(tipo_anterior, texto_anterior, hifen_final, tipo, texto) -> bool:
    """O primeiro bloco da pagina continua o ultimo da pagina anterior?

    Usado pelo leitor do computador e pelo do celular para costurar o
    paragrafo que a quebra de pagina partiu. Continua quando:
      * o de cima terminou em hifen de quebra e o de baixo vem em minuscula;
      * o de cima nao fechou a frase e o de baixo vem em minuscula, ou em
        Maiuscula depois de uma palavra que nao fecha frase ("...da Cidade
        de" | "Tingen");
      * o de cima e um paragrafo de prosa (sete palavras ou mais, sem quebra
        de verso, sem ser legenda) que parou numa letra ou virgula, e o de
        baixo comeca em Maiuscula: a pagina cortou a frase num nome proprio
        ("...um cidadao de Loen, no Continente do Norte" | "Reino, Condado
        de Awwa"). Titulo e verso tem tipo proprio ou sao curtos ("Compre
        agora e leia", "A Autora"); paragrafo de prosa que acaba sem
        pontuacao e paragrafo cortado.
    """
    if tipo_anterior not in ("paragrafo", "citacao") or tipo != tipo_anterior:
        return False
    texto = (texto or "").lstrip()
    if not texto:
        return False
    if hifen_final:
        return texto[:1].islower()
    fim = (texto_anterior or "").rstrip()
    if not fim or fim[-1] in ".!?:;\"'”»)…":
        return False
    if texto[:1].islower() or _frase_interrompida(fim, texto):
        return True
    if not (texto[:1].isupper() and len(fim) >= 45 and len(fim.split()) >= 7
            and "\n" not in fim and (fim[-1].isalpha() or fim[-1] == ",")
            and not _RE_LEGENDA_FORTE.match(fim) and not _RE_LEGENDA_EM_INGLES.match(fim)
            and not _RE_ENTRADA_NOVA.match(fim) and not _parece_linha_de_codigo(fim)):
        return False
    # Titulo de secao que ficou como paragrafo ("Revisando o seu codigo:
    # trabalhando com numeros"): curto e partido por dois-pontos.
    if len(fim) < 80 and ":" in fim[:-1]:
        return False
    # O de baixo nao pode ser outra coisa que comeca a pagina: legenda
    # ("Table 4: ..."), entrada numerada ("CXLVII A exposicao", "3 Metodos")
    # ou linha curta sem ponto final, com cara de titulo ("Scaled Dot-Product
    # Attention"). A continuacao de verdade traz o resto da frase.
    palavras = texto.split()
    primeira = palavras[0].strip(".,;:—–-")
    if (_RE_LEGENDA_FORTE.match(texto) or _RE_LEGENDA_EM_INGLES.match(texto)
            or _RE_ENTRADA_NOVA.match(texto) or primeira.isdigit() or re.fullmatch(r"[IVXLCDM]{2,7}", primeira)
            or (len(palavras) < 6 and texto.rstrip()[-1:] not in ".!?…\"”»)")):
        return False
    return True


_RE_ROTULO_DE_SECAO = re.compile(
    r"^(?:cap[ií]tulo|chapter|parte|part|livro|se[cç][aã]o|section|aula|li[cç][aã]o)\s+#\.?$",
    re.IGNORECASE)

# Rotulo de eixo de grafico ou celula de tabela: so um numero.
_RE_ROTULO_DE_EIXO = re.compile(r"^[-–+]?\d[\d.,]*\s?%?$")
_RE_PROMPT_OU_DADO = re.compile(r"(?:In|Out)\s*\[\s*\d*\s*\]|>>>|^\s*[-\d.]+(?:\s+[-\d.NaN]+){1,}\s*$")


def _linha_ocr_de_codigo(linha) -> bool:
    """Linha reconhecida pelo OCR que e codigo, saida de console ou tabela.

    Prosa tem ~80% de letras; codigo e numeros tem bem menos, e trazem
    prompts (In [3]:, >>>), chamadas ou simbolos de programacao.
    """
    texto = linha.strip()
    sem_espaco = [c for c in texto if not c.isspace()]
    # Numero sozinho e numero de pagina: segue para o texto, onde a regra de
    # rodape o descarta (como recorte ele aparecia no meio da leitura).
    if len(sem_espaco) < 3 or _RE_SO_NUMERO.match(texto):
        return False
    letras = sum(c.isalpha() for c in sem_espaco) / len(sem_espaco)
    simbolos = sum(c in "=()[]{}'\"_<>:;,." for c in sem_espaco) / len(sem_espaco)
    palavras = texto.split()
    numeros = sum(1 for p in palavras if any(c.isdigit() for c in p))
    return (_parece_linha_de_codigo(texto) or bool(_RE_PROMPT_OU_DADO.search(texto))
            or letras < 0.6
            or (simbolos >= 0.18 and len(palavras) <= 6)
            # linha de tabela: varios numeros soltos entre poucas palavras
            or (numeros >= 2 and numeros >= len(palavras) * 0.3))


def _corpo_pela_prosa(blocos, corpo):
    """Reescala os tamanhos da pagina reconhecida pelo corpo da PROSA dela.

    O OCR mede o corpo da pagina pela mediana de todas as linhas. Em pagina
    com mais codigo (ou rotulos de grafico) que texto, a mediana e a letra
    miuda: o texto corrido saia "maior que o corpo" e paragrafos comuns
    viravam titulo, enquanto o titulo de verdade ficava com uma proporcao
    diferente a cada pagina. A referencia passa a ser a linha longa e cheia
    de letras -- que so a prosa tem.
    """
    if not corpo:
        return
    prosa = []
    for bloco in blocos:
        for linha in bloco.get("lines", []):
            texto = _texto_da_linha(linha).strip()
            if len(texto) >= 45 and sum(c.isalpha() for c in texto) >= len(texto) * 0.7:
                prosa.append(_tamanho_tipico(linha))
    if len(prosa) < 3:
        return
    referencia = statistics.median(prosa)
    if not referencia or abs(referencia - corpo) < 0.05:
        return
    for bloco in blocos:
        for linha in bloco.get("lines", []):
            for span in linha.get("spans", []):
                razao = span.get("size", corpo) / referencia
                # Mesma faixa de oscilacao que o OCR ja tolera.
                if 0.86 <= razao <= 1.18:
                    razao = 1.0
                span["size"] = round(corpo * razao, 2)


# Legenda de tabela como o OCR a entrega: o travessao some ("Tabela A. 1
# Funcoes para..."), o numero do apendice vem com letra ("B2") e o 1 vira I
# ("B.I"). So vale para a linha recuada, acima de celulas lado a lado.
_RE_LEGENDA_DE_TABELA_OCR = re.compile(
    r"^\s*(?:tabela|quadro)\s+(?:[A-Z]\.?\s?)?[\dIl]{1,3}(?:[.\-]\s?[\dIl]{1,3})*"
    r"\s*[:–—\-]?\s*[A-ZÀ-Ý]", re.IGNORECASE)


def _tabelas_do_ocr(blocos, coluna, corpo):
    """Troca as linhas de cada tabela da pagina reconhecida por um recorte.

    O livro escaneado nao tem as reguas da tabela, e o OCR le as celulas na
    ordem que quer: "Concatena com objetos Index adicionais, ge- append rando
    um novo Index" (o nome do metodo, da primeira coluna, caia no meio da
    palavra partida da segunda). Como o codigo, a tabela volta como RECORTE
    da pagina -- do jeito que foi impressa. Para nao tomar texto por tabela:
      * a legenda "Tabela 5.2 -- ..." (ou "Quadro") logo acima;
      * dali para baixo, linhas que comecam DENTRO da margem do texto (a
        tabela e recuada); a primeira que volta a margem encerra a tabela;
      * pelo menos duas alturas com celulas lado a lado.
    Devolve a lista de blocos com um bloco {"recorte_de_tabela": True} no
    lugar das linhas da tabela (a mesma lista, se nao houver tabela).
    """
    if not coluna or not corpo:
        return blocos
    esquerda = coluna[0]
    todas = [(indice, linha) for indice, bloco in enumerate(blocos)
             for linha in bloco.get("lines", [])
             if linha.get("bbox") and _texto_da_linha(linha).strip()]
    tiradas, recortes, textos = set(), {}, {}
    for indice, legenda in todas:
        if (id(legenda) in tiradas or legenda["bbox"][0] <= esquerda + corpo * 0.6
                or not _RE_LEGENDA_DE_TABELA_OCR.match(_texto_da_linha(legenda))):
            continue
        base = legenda["bbox"][3]
        abaixo = sorted((l for _i, l in todas
                         if l is not legenda and l["bbox"][1] >= base - corpo * 0.3),
                        key=lambda l: l["bbox"][1])
        celulas, fim, ancora = [], base, legenda
        for linha in abaixo:
            caixa = linha["bbox"]
            # Segunda linha da legenda, encostada na primeira: fica no texto.
            if (not celulas and 0 <= caixa[1] - fim <= corpo * 0.35
                    and caixa[0] > esquerda + corpo * 0.6):
                base = fim = caixa[3]
                ancora = linha
                continue
            if (caixa[0] <= esquerda + corpo * 0.6 or caixa[1] - fim > corpo * 3
                    or _RE_LEGENDA_FORTE.match(_texto_da_linha(linha))):
                break
            celulas.append(linha)
            fim = max(fim, caixa[3])
        lado_a_lado = set()
        for a in celulas:
            for b in celulas:
                altura = min(a["bbox"][3] - a["bbox"][1], b["bbox"][3] - b["bbox"][1])
                comum = min(a["bbox"][3], b["bbox"][3]) - max(a["bbox"][1], b["bbox"][1])
                if (altura > 0 and comum >= altura * 0.5
                        and b["bbox"][0] - a["bbox"][2] >= corpo):
                    lado_a_lado.add(round(a["bbox"][1] / corpo))
        if len(celulas) < 3 or len(lado_a_lado) < 2:
            continue
        tiradas.update(id(l) for l in celulas)
        textos[id(ancora)] = _texto_das_linhas(celulas)
        recortes[id(ancora)] = (
            min(esquerda, min(l["bbox"][0] for l in celulas)), base + 0.5,
            max(coluna[1], max(l["bbox"][2] for l in celulas)), fim)
    if not recortes:
        return blocos
    saida = []
    for bloco in blocos:
        parte = []

        def fechar():
            if parte:
                caixa = parte[0]["bbox"]
                for linha in parte[1:]:
                    caixa = _uniao(caixa, linha["bbox"])
                saida.append(dict(bloco, bbox=caixa, lines=list(parte)))
                parte.clear()

        for linha in bloco.get("lines", []):
            if id(linha) in tiradas:
                continue
            parte.append(linha)
            if id(linha) in recortes:
                fechar()
                saida.append({"type": 0, "bbox": recortes[id(linha)], "lines": [],
                              "recorte_de_tabela": True,
                              "texto_da_tabela": textos.get(id(linha), "")})
        fechar()
    return saida


# Prompt do console como o OCR o entrega: ">>>" vira "»>", ">»" ou "»".
_RE_PROMPT_DO_OCR = re.compile(r"^\s*(?:>>>|»>|>»|»|>>\s)")
_RE_COMENTARIO_DO_OCR = re.compile(r"^\s*#\s?\S")


# Comeco de linha de programa: chamada ("print(", "cursor.execute("),
# atribuicao ("saldo= float(") ou palavra reservada ("with open(...)").
_RE_COMECO_DE_CODIGO = re.compile(
    r"^\s*(?:[\w.\[\]]+(?:\(|\s?(?:=(?!=)|\+=|-=|\*=|/=))|\w+\s\.\w[\w.]*\("
    r"|(?:with|for|while|if|elif|else|def|class|return|import|from|try|except|raise"
    r"|lambda|yield|assert|global|create|insert|select|update|delete)\b)")
_SINAIS_DE_CODIGO = frozenset("()[]{}=_#<>\"'")
_RE_PONTO_DO_OCR = re.compile(r"(?<=[a-z])\.(?=[a-z])")


def _comeca_como_codigo(texto) -> bool:
    # O OCR deste tipo de livro le o "i" do codigo como "i." ("i.f",
    # "pri.nt", "i.nput"): o ponto entre letras sai antes de comparar.
    return bool(_RE_COMECO_DE_CODIGO.match(texto)
                or _RE_COMECO_DE_CODIGO.match(_RE_PONTO_DO_OCR.sub("", texto)))


def _densidade_de_programa(texto) -> float:
    """Sinais de programa por caractere. Parentese conta meio: a frase em
    portugues tambem os usa ("not (nao), and (e), or (ou)")."""
    sem_espaco = [c for c in texto if not c.isspace()]
    if not sem_espaco:
        return 0.0
    pontos = sum(0.5 if c in "()" else 1.0 for c in sem_espaco if c in _SINAIS_DE_CODIGO)
    return pontos / len(sem_espaco)


def _cara_de_codigo(texto) -> bool:
    """Linha longa de programa que, pelas letras, passaria por prosa:
    'pri.nt(f"Valor invalido, favor digitar entre {inicio} e {fim}")'.
    Precisa do comeco de codigo E de sinais de programa espalhados nela --
    "Python (a linguagem)" no comeco de uma frase nao basta."""
    sem_espaco = [c for c in texto if not c.isspace()]
    if not sem_espaco:
        return False
    densidade = sum(c in _SINAIS_DE_CODIGO for c in sem_espaco) / len(sem_espaco)
    comeco = _comeca_como_codigo(texto)
    ponto_e_virgula = texto.rstrip().endswith(";")
    return ((comeco and (densidade >= 0.05 or ponto_e_virgula))
            or (ponto_e_virgula and densidade >= 0.05))


# Palavras que so a frase tem: as palavras reservadas do programa ("is",
# "not", "in", "for", "and", "or", "as") ficam de fora de proposito.
_PALAVRAS_DE_FRASE = frozenset(
    "que de do da dos das para com um uma uns umas não se é em no na nos nas ao aos "
    "pelo pela pelos pelas mas como isso este esta esse essa são foi ser você vamos "
    "the of to that this which are be can will you we".split())


def _tem_cara_de_frase(texto) -> bool:
    palavras = texto.split()
    return (len(palavras) >= 4 and _fracao_de_letras(texto) >= 0.75
            and sum(1 for p in palavras if p.lower().strip(".,;:!?") in _PALAVRAS_DE_FRASE) >= 2)


def _fracao_de_letras(texto) -> float:
    sem_espaco = [c for c in texto if not c.isspace()]
    return sum(c.isalpha() for c in sem_espaco) / len(sem_espaco) if sem_espaco else 0.0


def _fileiras_do_ocr(blocos_texto):
    """As linhas da camada de OCR agrupadas pela altura, de cima para baixo.

    O OCR entrega em blocos proprios o comentario a direita do codigo ("# a
    recebe 1"), cada coluna de uma tabela e cada rotulo de uma tela: o que
    esta na mesma altura da pagina e uma fileira so. Cada fileira e
    {"caixa", "texto", "linhas"}.
    """
    linhas = sorted((l for b in blocos_texto for l in b.get("lines", [])
                     if l.get("bbox") and _texto_da_linha(l).strip()),
                    key=lambda l: (l["bbox"][1] + l["bbox"][3]) / 2)
    fileiras = []
    for linha in linhas:
        caixa = linha["bbox"]
        dona = None
        for fileira in fileiras[-3:]:
            outra = fileira["caixa"]
            comum = min(caixa[3], outra[3]) - max(caixa[1], outra[1])
            if comum >= min(caixa[3] - caixa[1], outra[3] - outra[1]) * 0.5:
                dona = fileira
        if dona is None:
            fileiras.append({"caixa": tuple(caixa), "linhas": [linha]})
        else:
            dona["caixa"] = _uniao(dona["caixa"], caixa)
            dona["linhas"].append(linha)
    for fileira in fileiras:
        fileira["linhas"].sort(key=lambda l: l["bbox"][0])
        fileira["texto"] = " ".join(_texto_da_linha(l).strip() for l in fileira["linhas"])
    fileiras.sort(key=lambda f: f["caixa"][1])
    return fileiras


def _fileira_de_codigo(texto) -> bool:
    """Fileira do escaneado que e codigo, saida do console ou linha de tabela."""
    return bool(_RE_PROMPT_DO_OCR.match(texto) or _RE_COMENTARIO_DO_OCR.match(texto)
                or _linha_ocr_de_codigo(texto))


def _codigo_sem_duvida(texto) -> bool:
    """Uma linha so ja basta para ser codigo: prompt, comentario ou chamada."""
    return bool(_RE_PROMPT_DO_OCR.match(texto) or _RE_COMENTARIO_DO_OCR.match(texto)
                or _parece_linha_de_codigo(texto) or _RE_PROMPT_OU_DADO.search(texto)
                or _RE_CHAMADA_OU_ATRIBUICAO.match(texto.strip()))


def _inicios_das_celulas(fileira, corpo) -> List[float]:
    """Onde comeca cada pedaco lado a lado (separados por mais de um corpo)."""
    inicios, fim = [], None
    for linha in fileira["linhas"]:
        if fim is None or linha["bbox"][0] - fim > corpo:
            inicios.append(float(linha["bbox"][0]))
        fim = linha["bbox"][2] if fim is None else max(fim, linha["bbox"][2])
    return inicios


def _celulas_da_fileira(fileira, corpo) -> int:
    """Quantos pedacos lado a lado, separados por mais de um corpo, a fileira tem."""
    return len(_inicios_das_celulas(fileira, corpo))


def _colunas_alinhadas(fileiras, corpo) -> bool:
    """Cada fileira divide uma coluna com a de baixo: alguma celula, fora a
    primeira, comeca no mesmo ponto (a menos de um corpo) nas duas."""
    inicios = [_inicios_das_celulas(f, corpo)[1:] for f in fileiras]
    return all(any(abs(a - b) <= corpo for a in cima for b in baixo)
               for cima, baixo in zip(inicios, inicios[1:]))


def _valor_romano(texto) -> int:
    """Valor de "iii", "xiv"... (so minusculas, como em `_RE_PAGINA_ROMANA`)."""
    valores = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}
    total = 0
    letras = texto.strip().lower()
    for atual, seguinte in zip(letras, letras[1:] + " "):
        valor = valores.get(atual, 0)
        total += -valor if valores.get(seguinte, 0) > valor else valor
    return total


_RE_NUMERO_DE_FOLHA = re.compile(r"^\s*(?:\d{1,4}|[ivxlc]{1,7}|[IVXLC]{1,7})\s*$")


def _valor_de_folha(texto):
    """Numero de pagina impresso ("12", "iv", "IV") -> (especie, valor), ou
    None quando a linha nao e so um numero."""
    texto = (texto or "").strip()
    if not _RE_NUMERO_DE_FOLHA.match(texto):
        return None
    if texto.isdigit():
        return ("arabico", int(texto))
    valor = _valor_romano(texto)
    return ("romano", valor) if valor > 0 else None


# Numero da folha numa PONTA da linha do cabecalho corrido, separado do resto
# por um separador de diagramacao: "110 | Capítulo 4: Treinando Modelos",
# "Regressão Linear | 111", "xiv • Prefácio", "12 — Introdução", ou um espaco
# largo (eme, tabulacao, dois espacos). As tres partes vem em linhas soltas
# do PDF, mas `_reatar_linhas_partidas` as junta numa so -- e o numero
# "sozinho" deixava de existir: o rodape ficava no meio do texto em 521 das
# 577 paginas de um livro. Espaco simples nao basta: "Capítulo 4" e titulo.
_NUMERO_DE_FOLHA = r"(\d{1,4}|[ivxlc]{1,7}|[IVXLC]{1,7})"
_SEPARADOR_DE_FOLHA = (r"(?:\s*[|•·]\s*|\s+[–—]\s+|[\u2002\u2003\u2007\t]\s*"
                       r"|\s*[\u2002\u2003\u2007\t]|\s{2,})")
_RE_FOLHA_NO_COMECO = re.compile(r"^\s*" + _NUMERO_DE_FOLHA + _SEPARADOR_DE_FOLHA + r"(?=\S)")
_RE_FOLHA_NO_FIM = re.compile(r"(?<=\S)" + _SEPARADOR_DE_FOLHA + _NUMERO_DE_FOLHA + r"\s*$")


def _valor_de_folha_na_ponta(texto):
    """(especie, valor) do numero da folha que abre ou fecha a linha do
    cabecalho corrido ("110 | Capítulo 4"), ou None."""
    texto = texto or ""
    for regra in (_RE_FOLHA_NO_COMECO, _RE_FOLHA_NO_FIM):
        achado = regra.search(texto)
        if achado:
            valor = _valor_de_folha(achado.group(1))
            if valor:
                return valor
    return None


def _faixa_de_folha(blocos_texto, em_cima, respiro_minimo=0.8):
    """((especie, valor), linhas da faixa) quando a linha mais alta
    (`em_cima`) ou a mais baixa da pagina traz o numero da folha; senao None.

    A faixa sao as linhas na mesma altura da linha da ponta. O numero tem
    de estar sozinho numa das pontas dela (esquerda ou direita), o resto da
    faixa -- o cabecalho corrido -- e curto, e ha um respiro entre a faixa
    e o texto da pagina. `respiro_minimo` em alturas da linha da ponta: na
    camada de OCR a caixa de cada linha inclui a entrelinha, e o respiro
    medido entre caixas encolhe.
    """
    # Linha sem letra nem algarismo ("...", ".,") e sujeira do papel que o
    # OCR leu na borda da pagina: nao e a ponta da pagina.
    linhas = [l for b in blocos_texto for l in b.get("lines", [])
              if l.get("bbox") and _texto_da_linha(l).strip()
              and abs((l.get("dir") or (1.0, 0.0))[0]) >= 0.99
              and any(c.isalnum() for c in _texto_da_linha(l))]
    if len(linhas) < 2:
        return None
    if em_cima:
        ponta = min(linhas, key=lambda l: l["bbox"][1])
    else:
        ponta = max(linhas, key=lambda l: l["bbox"][3])
    caixa = ponta["bbox"]
    altura = max(1.0, caixa[3] - caixa[1])

    def na_faixa(linha):
        c = linha["bbox"]
        comum = min(c[3], caixa[3]) - max(c[1], caixa[1])
        return comum >= min(c[3] - c[1], altura) * 0.5

    faixa = sorted((l for l in linhas if na_faixa(l)), key=lambda l: l["bbox"][0])
    fora = [l for l in linhas if not na_faixa(l)]
    if not fora or len(faixa) > 4:
        return None
    valor = None
    for candidata in (faixa[0], faixa[-1]):
        valor = _valor_de_folha(_texto_da_linha(candidata))
        if valor:
            break
    if not valor and len(faixa) == 1:
        valor = _valor_de_folha_na_ponta(_texto_da_linha(faixa[0]))
    if not valor:
        return None
    if sum(len(_texto_da_linha(l).strip()) for l in faixa) > 110:
        return None
    topo = min(l["bbox"][1] for l in faixa)
    base = max(l["bbox"][3] for l in faixa)
    if em_cima:
        respiro = min(l["bbox"][1] for l in fora) - base
    else:
        respiro = topo - max(l["bbox"][3] for l in fora)
    if respiro < altura * respiro_minimo:
        return None
    return valor, faixa


def _abrir_capitulos(blocos):
    """ "Chapter 1" | "Values, Types, and Operators": a linha do numero e o
    titulo logo abaixo sao a abertura do capitulo -- um titulo so, de nivel
    1. Sozinha, "Chapter 1" ficava como paragrafo solto acima do titulo.
    Tambem tira de titulo a entrada pontilhada de sumario ("JSON . . . 79"),
    que e uma linha do sumario, nao uma secao do livro.
    """
    saida = []
    for bloco in blocos:
        anterior = saida[-1] if saida else None
        if (bloco.tipo == "titulo" and anterior is not None
                and anterior.tipo in ("paragrafo", "titulo")
                and _RE_CAPITULO.match((anterior.texto or "").strip())
                and bloco.texto and len(bloco.texto) <= 120
                and not _RE_CAPITULO.match(bloco.texto.strip())):
            rotulo = anterior.texto.strip()
            # "capitulo 1" em versalete: o titulo abre com maiuscula.
            bloco.texto = rotulo[:1].upper() + rotulo[1:] + ": " + bloco.texto.strip()
            bloco.nivel = 1
            saida[-1] = bloco
            continue
        if (bloco.tipo == "titulo" and bloco.texto
                and _RE_PONTILHADO.search(bloco.texto)
                and re.search(r"\d\s*$", bloco.texto)):
            bloco.tipo, bloco.nivel = "paragrafo", 0
        saida.append(bloco)
    return saida


def _numeracao_impressa(soltos, minimo=8):
    """Numeracao de pagina do livro ORIGINAL que ficou dentro do texto.

    `soltos`: [(pagina, numero)] -- cada linha da pagina que e so um numero.
    Num livro convertido, a maior parte dessas linhas e o numero da pagina
    impressa, e eles CRESCEM com as paginas (2, 3, 4... 79, 80, 81). Devolve
    a maior sequencia crescente [(pagina, numero)], ou [] quando ela nao
    prova nada (curta demais, ou minoria entre os numeros soltos do livro).
    """
    import bisect
    # Pagina com varios numeros soltos e sumario ou tabela, nao numeracao.
    por_pagina = Counter(pagina for pagina, _valor in soltos)
    soltos = sorted(par for par in soltos if por_pagina[par[0]] <= 2)
    if len(soltos) < minimo:
        return []
    # Maior subsequencia estritamente crescente (em pagina e em numero).
    pontas, indices, anterior = [], [], [None] * len(soltos)
    for i, (_pagina, valor) in enumerate(soltos):
        j = bisect.bisect_left(pontas, valor)
        if j == len(pontas):
            pontas.append(valor)
            indices.append(i)
        else:
            pontas[j] = valor
            indices[j] = i
        anterior[i] = indices[j - 1] if j else None
    cadeia, i = [], indices[-1] if indices else None
    while i is not None:
        cadeia.append(soltos[i])
        i = anterior[i]
    cadeia.reverse()
    # Uma pagina so pode ter um numero impresso.
    limpa = []
    for pagina, valor in cadeia:
        if limpa and limpa[-1][0] == pagina:
            continue
        limpa.append((pagina, valor))
    if len(limpa) < minimo or len(limpa) < len({p for p, _v in soltos}) * 0.6:
        return []
    return limpa


def _codigo_pela_fileira(trechos, corpo, protegido=None):
    """Pedaco de texto que esta DENTRO de uma listagem vai para o recorte.

    O OCR le a linha "In [51]: data.drop_duplicates(...)" em pedacos fora de
    ordem, e "data", sozinho, nao parece codigo: saia colado no paragrafo de
    cima, repetindo o que o recorte ja mostra. Quem decide aqui e a FILEIRA
    inteira e a posicao dela: a listagem e recuada em relacao a prosa. Numa
    sequencia de fileiras recuadas em que ha codigo, tudo e listagem -- menos
    a que tem cara de frase (citacao, item de lista) e o titulo protegido.
    """
    blocos = [b for _eh, b in trechos if not b.get("recorte_de_tabela")]
    codigo = {id(l) for eh, b in trechos if eh for l in b.get("lines", [])}
    prosa = sorted(l["bbox"][0] for b in blocos for l in b.get("lines", [])
                   if id(l) not in codigo and len(_texto_da_linha(l)) >= 45
                   and _fracao_de_letras(_texto_da_linha(l)) >= 0.7)
    # A margem precisa de duas linhas de prosa nela.
    if not codigo or len(prosa) < 2 or prosa[1] - prosa[0] > 4:
        return trechos
    margem, forcadas = prosa[0], set()

    def fechar(grupo):
        if any(id(l) in codigo for f in grupo for l in f["linhas"]):
            forcadas.update(id(l) for f in grupo for l in f["linhas"])

    grupo = []
    for fileira in _fileiras_do_ocr(blocos):
        texto, caixa = fileira["texto"], fileira["caixa"]
        tem_codigo = any(id(l) in codigo for l in fileira["linhas"])
        entra = (caixa[0] >= margem + corpo * 0.4
                 and not _RE_LEGENDA_FORTE.match(texto)
                 and not _RE_MARCADOR.match(texto)
                 and (tem_codigo or not _tem_cara_de_frase(texto))
                 and not (protegido is not None and protegido(texto)))
        if grupo and (not entra or caixa[1] - grupo[-1]["caixa"][3] > corpo * 2.5):
            fechar(grupo)
            grupo = []
        if entra:
            grupo.append(fileira)
    fechar(grupo)
    saida = []
    for eh, bloco in trechos:
        if eh or not any(id(l) in forcadas for l in bloco.get("lines", [])):
            saida.append((eh, bloco))
            continue
        parte = []
        for linha in bloco["lines"]:
            marca = id(linha) in forcadas
            if parte and parte[-1][0] == marca:
                parte[-1][1].append(linha)
            else:
                parte.append((marca, [linha]))
        for marca, linhas in parte:
            caixa = linhas[0]["bbox"]
            for linha in linhas[1:]:
                caixa = _uniao(caixa, linha["bbox"])
            saida.append((marca, dict(bloco, bbox=caixa, lines=linhas)))
    return saida


def _absorver_fragmentos(trechos, protegido=None):
    """Fragmento curto sem cara de frase, colado a codigo, vai junto pro recorte.

    "dtype: float64", "c NaN", "df" sobravam como paragrafos de uma palavra
    entre dois recortes -- sao o fim da saida do console. `protegido(texto)`
    diz que a linha e titulo de secao ("3.4 Conclusao" logo depois de uma
    listagem): essa nunca vai para o recorte.
    """
    def curto(bloco):
        textos = [_texto_da_linha(l).strip() for l in bloco.get("lines", [])]
        total = " ".join(textos)
        if protegido is not None and textos and protegido(textos[0]):
            return False
        # A legenda da tabela fica no texto, acima do recorte dela.
        if textos and _RE_LEGENDA_FORTE.match(textos[0]):
            return False
        return (len(textos) <= 2 and len(total) <= 40
                and not total.rstrip().endswith((".", "!", "?", ":")))

    def so_numeros(bloco):
        textos = [_texto_da_linha(l).strip() for l in bloco.get("lines", [])]
        return (0 < len(textos) <= 3
                and all(len(t) <= 12 and _RE_ROTULO_DE_EIXO.match(t) for t in textos))

    marcas = [eh for eh, _b in trechos]
    # Tres ou mais numeros soltos em seguida ("1.0" | "0.8" | "0.6"...) sao
    # os rotulos dos eixos de um grafico ou as celulas de uma tabela: saiam
    # como uma fila de paragrafos de um numero so, e o grafico nem aparecia.
    # Juntos num recorte, a area que eles cercam volta como foi impressa.
    # (Numero de pagina e um so, e continua no texto para ser descartado.)
    inicio = None
    for i in range(len(trechos) + 1):
        numerico = i < len(trechos) and not marcas[i] and so_numeros(trechos[i][1])
        if numerico and inicio is None:
            inicio = i
        elif not numerico and inicio is not None:
            if i - inicio >= 3:
                for j in range(inicio, i):
                    marcas[j] = True
            inicio = None
    for i, (eh, bloco) in enumerate(trechos):
        if eh or not curto(bloco):
            continue
        vizinho_codigo = ((i > 0 and marcas[i - 1]) or
                          (i + 1 < len(marcas) and marcas[i + 1]))
        if vizinho_codigo:
            marcas[i] = True
    return [(m, b) for m, (_eh, b) in zip(marcas, trechos)]


def _trechos_do_bloco_ocr(bloco, protegido=None):
    """[(eh_codigo, bloco)] partindo o bloco do OCR onde prosa e codigo trocam.

    Linha de prosa ISOLADA entre codigo (comentario curto, "pelas colunas:")
    fica com o texto; uma de codigo isolada entre prosa ("'dwarf')") vai para
    o recorte -- o recorte mostra a linha como impressa, sem perder nada.
    `protegido(texto)`: titulo de secao conhecido nunca e codigo.
    """
    linhas = [l for l in bloco.get("lines", []) if _texto_da_linha(l).strip()]
    if not linhas:
        return []
    marcas = [_linha_ocr_de_codigo(_texto_da_linha(l))
              and not (protegido is not None and protegido(_texto_da_linha(l)))
              for l in linhas]
    trechos = []
    for linha, marca in zip(linhas, marcas):
        if trechos and trechos[-1][0] == marca:
            trechos[-1][1].append(linha)
        else:
            trechos.append((marca, [linha]))
    saida = []
    for marca, grupo in trechos:
        caixa = grupo[0]["bbox"]
        for linha in grupo[1:]:
            caixa = _uniao(caixa, linha["bbox"])
        saida.append((marca, dict(bloco, bbox=caixa, lines=grupo)))
    return saida


_RE_TITULO_NUMERADO = re.compile(r"^(\d{1,2}(?:\.\d{1,2})+)\.?\s+([A-ZÁÉÍÓÚÂÊÔÃÕÇ].*)$")
# Inclui palavra de uma letra: "...de futebol O nosso grande rival".
_RE_PALAVRA_MAIUSCULA = re.compile(r"\s([A-ZÁÉÍÓÚÂÊÔÃÕÇ][a-zà-ÿ]*)\s")


def _separar_titulo_numerado(texto):
    """("2.8 Titulo", resto) para "2.8 Titulo da secao Primeira frase."

    No EPUB convertido, numero e titulo de secao vem num paragrafo so -- as
    vezes grudados na primeira frase do texto. Titulo curto sem ponto final
    e titulo inteiro; senao corta onde comeca uma frase (Maiuscula depois de
    pelo menos 3 palavras), desde que o resto seja uma frase completa --
    assim "Utilize o Chrome e o Notepad++" nao e partido no nome proprio.
    """
    m = _RE_TITULO_NUMERADO.match((texto or "").strip())
    if not m:
        return None, texto
    numero, corpo = m.group(1), m.group(2).strip()
    if len(corpo) <= 80 and not corpo.endswith((".", "!", ":", ";", ",")):
        return f"{numero} {corpo}", ""
    for achado in _RE_PALAVRA_MAIUSCULA.finditer(corpo):
        titulo, resto = corpo[:achado.start()].strip(), corpo[achado.start():].strip()
        if (len(titulo.split()) >= 3 and len(titulo) <= 90
                and len(resto.split()) >= 3 and resto.endswith((".", "!", "?", ":"))):
            return f"{numero} {titulo}", resto
        break
    return None, texto


_RE_INICIO_DE_PROSA = re.compile(
    r"[;}]\s+(?=[A-ZÁÉÍÓÚÂÊÔÃÕÇ][a-zà-ÿ]+(?:[,]?\s+[a-zà-ÿ]|[?!]\s))")
# Onde a prosa acaba e pode comecar um codigo grudado nela ("...dessa
# forma: function pulaLinha() {").
_RE_FIM_DE_FRASE_ANTES_DE_CODIGO = re.compile(r"[:!?.]\s+(?=\S)")


def _separar_codigo_do_texto(texto):
    """(codigo, resto) quando o paragrafo COMECA com codigo grudado.

    O conversor juntou a listagem e o paragrafo seguinte numa linha so:
    'if(pontos < 28) { mostra("..."); } Falta so uma comparacao...'. O corte
    e no primeiro ';' ou '}' seguido de uma frase (Maiuscula + minuscula).
    """
    linha = texto.strip()
    if not _RE_PREFIXO_CODIGO.match(linha):
        # Sem palavra reservada no comeco, so a chamada ou atribuicao que
        # termina em ponto e virgula e codigo com certeza: 'mostra("Meu imc
        # e " + imc); Faca o teste.' ou 'segredos[0] = 20;'.
        if not _RE_CHAMADA_OU_ATRIBUICAO.match(linha):
            return None
        corte = _RE_INICIO_DE_PROSA.search(linha)
        if corte and linha[corte.start()] == ";":
            return linha[:corte.start() + 1].strip(), linha[corte.end():].strip()
        if not corte and len(linha) <= 300 and linha.endswith(";"):
            return linha, ""
        return None
    corte = _RE_INICIO_DE_PROSA.search(linha)
    if corte:
        return linha[:corte.start() + 1].strip(), linha[corte.end():].strip()
    if len(linha) <= 300 and linha.endswith((";", "}", ")")):
        return linha, ""
    return None


def _separar_codigo_no_fim(texto):
    """(prosa, codigo, resto) quando o codigo vem grudado DEPOIS da frase.

    'E mais comum declararmos funcoes dessa forma: function pulaLinha() {'
    ou '...em vez de: var imc = calculaIMC(altura, peso); Voce pode fazer:'.
    O codigo comeca depois de um fim de frase, numa palavra reservada, e vai
    ate o fim do paragrafo (ou ate a frase seguinte comecar). Exige que o
    trecho TERMINE como codigo -- "Use assim: import os" continua prosa.
    """
    linha = (texto or "").strip()
    for achado in _RE_FIM_DE_FRASE_ANTES_DE_CODIGO.finditer(linha):
        prosa, codigo = linha[:achado.start() + 1].strip(), linha[achado.end():]
        # "forma: var botao = ..." -- a frase comecou na pagina anterior.
        if ((len(prosa.split()) < 3 and not prosa.endswith(":"))
                or not _RE_PREFIXO_CODIGO.match(codigo)):
            continue
        if codigo.startswith("<") or _RE_PREFIXO_CODIGO.match(prosa):
            continue
        resto = ""
        corte = _RE_INICIO_DE_PROSA.search(codigo)
        if corte:
            codigo, resto = codigo[:corte.start() + 1], codigo[corte.end():].strip()
        codigo = codigo.strip()
        if len(codigo) <= 400 and codigo.endswith((";", "{", "}", '("', "(")):
            return prosa, codigo, resto
    return None


def _continua_codigo(codigo, texto) -> bool:
    """O paragrafo `texto` e o resto da listagem `codigo` que veio antes?

    O conversor parte a listagem onde havia uma tag ("document.write(" |
    '"); }') ou uma linha comprida ('imagem.src = "http://..."' | '+
    "fotos/x.jpg";'). So vale para o que nao tem como ser frase.
    """
    texto = (texto or "").strip()
    if not texto or len(texto) > 200:
        return False
    if _RE_SO_PONTUACAO_CODIGO.match(texto):
        return True
    if _RE_INICIO_DE_PROSA.search(texto) or not texto.endswith((";", "}", ")")):
        return False
    if texto[0] in "+.}])" or texto.startswith(("&&", "||")):
        return True
    aberto = (codigo.count("{") > codigo.count("}") or codigo.count("(") > codigo.count(")")
              or codigo.rstrip().endswith(("+", ",", "(", "=")))
    return aberto and _parece_linha_de_codigo(texto)


def _formatar_codigo(codigo):
    """Devolve as quebras de linha e o recuo a um codigo achatado.

    Corta depois de ';' (fora de parenteses e strings), depois de '{' e
    antes de '}'. "} else {" fica numa linha, como se escreve.
    """
    if "\n" in codigo:
        return codigo
    linhas, atual = [], ""
    nivel = parenteses = 0
    aspas = None
    i = 0
    while i < len(codigo):
        ch = codigo[i]
        if aspas:
            atual += ch
            if ch == aspas and codigo[i - 1] != "\\":
                aspas = None
        elif ch in "\"'`":
            aspas = ch
            atual += ch
        elif ch == "(":
            parenteses += 1
            atual += ch
        elif ch == ")":
            parenteses = max(0, parenteses - 1)
            atual += ch
        elif ch == ";" and parenteses == 0:
            # "};" e "});" fecham o bloco na mesma linha da chave.
            if atual.strip() in ("", ")", "))") and linhas and linhas[-1].strip() == "}":
                linhas[-1] += atual.strip() + ";"
                atual = ""
                i += 1
                continue
            linhas.append("    " * nivel + (atual + ";").strip())
            atual = ""
        elif ch == "{":
            linhas.append("    " * nivel + (atual.rstrip() + " {").strip())
            nivel += 1
            atual = ""
        elif ch == "}":
            if atual.strip():
                linhas.append("    " * nivel + atual.strip())
            nivel = max(0, nivel - 1)
            resto = codigo[i + 1:].lstrip()
            if resto.startswith("else"):
                atual = "} "
                i += 1
                while i < len(codigo) and codigo[i] == " ":
                    i += 1
                continue
            linhas.append("    " * nivel + "}")
            atual = ""
        else:
            atual += ch
        i += 1
    if atual.strip():
        linhas.append("    " * nivel + atual.strip())
    return "\n".join(l for l in linhas if l.strip())


_RE_NUM_SECAO = re.compile(r"^\d{1,2}(?:\.\d{1,3})+\.?$")
# Item do sumario impresso como o extrator o entrega, em linhas separadas:
# "3.4" | "Trabalhe com dados capturados . . . ." | [". . . ."] | "40".
_RE_ITEM_DE_SUMARIO = re.compile(
    r"^(\d{1,2}\.\d{1,2})[ \t]*\n([^\n]{6,160})\n(?:[. \t…]+\n)?[ \t]*\d{1,4}[ \t]*$",
    re.MULTILINE)
_RE_PONTILHADO_FINAL = re.compile(r"\s*(?:(?:\.\s?){3,}|…{2,}).*$")
# Pontilhado que liga o titulo ao numero da pagina no sumario impresso.
_RE_PONTILHADO = re.compile(r"(?:\.\s){4,}|\.{5,}|…{2,}")


def _eh_numero_solto(texto) -> bool:
    """Linha que e so um numero de pagina ("85") ou de secao ("7.6")."""
    texto = texto.strip()
    return bool(_RE_LINHA_SO_NUMERO.match(texto) or _RE_NUM_SECAO.match(texto))
_RE_FIM_PAGINA_SUMARIO = re.compile(r"[^\W\d_][\s.…]+\d{1,4}\s*$")
_RE_INICIO_SECAO = re.compile(r"^\s*\d{1,2}(?:\.\d{1,2})+\.?\s+[^\W\d_]")
# Nota de rodape: numero de chamada e texto ("1 Disponivel em: ...").
_RE_NOTA_RODAPE = re.compile(r"^\s*(?:\d{1,2}|\*{1,3})\s+\S")
_RE_CAPITULO = re.compile(r"^(?:cap[ií]tulo|chapter)\s+\d{1,3}$", re.IGNORECASE)

# ------------------------------------------ sumario, bibliografia e verso
# Rotulo que abre o sumario impresso (ou o indice do fim do livro).
_RE_ROTULO_SUMARIO = re.compile(
    r"^\s*(?:sum[aá]rio|[ií]ndices?(?:\s+(?:geral|remissivo|onom[aá]stico|anal[ií]tico))?|"
    r"conte[uú]do|contents|table\s+of\s+contents)\s*$", re.IGNORECASE)
# Linha do sumario que e so o pontilhado e/ou o numero da pagina.
_RE_SO_PONTILHADO = re.compile(r"^[\s.…·_]*\d{0,4}[\s.…·_]*$")
# Comeco de uma entrada nova: "3.2 Funcoes", "Capitulo 4", "Parte II".
_RE_ENTRADA_NOVA = re.compile(
    r"^\s*(?:\d{1,2}(?:\.\d{1,3})*\.?\s|(?:cap[ií]tulo|chapter|parte|part|ap[eê]ndice)\b)",
    re.IGNORECASE)
# Autor de uma referencia bibliografica no padrao ABNT, no comeco da linha:
# "SILVA, Mauricio.", "ACADEMY OF MOTION PICTURE ARTS AND SCIENCES. The...",
# "______. Outro livro" (autor repetido).
_RE_AUTOR_BIBLIOGRAFIA = re.compile(
    r"^\s*(?:_{3,}\s*\.|[A-ZÀ-Ý][A-ZÀ-Ý0-9'&\-]+(?:\s+[A-ZÀ-Ý0-9'&\-]+){0,9}[,.;])(?:\s|$)")
_RE_SECAO_COM_NOME = re.compile(r"^(\d{1,2}\.\d{1,2})\.?\s+(\S.*)$")
# Legenda como o OCR a entrega: "Figura 9.3 Visualizacao...", "Tabela 5.4 —
# Opcoes de indexacao". A Maiuscula depois do numero separa a legenda da
# frase que cita a figura ("Figura 4.3 mostra...").
_RE_LEGENDA_DO_OCR = re.compile(
    r"^(?:Figura|Tabela|Quadro|Gráfico|Listagem)\s+\d{1,2}[.,]\d{1,3}\s*[—–\-:]?\s*[A-ZÀ-Ý]")


def _entrada_sem_pagina(texto) -> str:
    """Entrada de sumario sem o pontilhado e sem o numero da pagina."""
    entrada = re.sub(r"\s+\d{1,4}$", "", (texto or "").strip())
    return _RE_PONTILHADO_FINAL.sub("", entrada).strip()


# Linha que abre com o rotulo e o numero de um capitulo ("CAPITULO 12:
# O MORDOMO", "Chapter 3"). Varias delas em sequencia sao um sumario.
_RE_ROTULO_CAPITULO_NUM = re.compile(r"^\s*(?:cap[ií]tulo|chapter)\s+(\d{1,4})\b", re.IGNORECASE)


def _sequencia_de_capitulos(textos, minimo=5) -> bool:
    """As linhas trazem uma serie de capitulos numerados em ordem crescente?

    "CAPITULO 40: ..." | "CAPITULO 41: ..." | "CAPITULO 42: ..." so existe
    num sumario: no texto do livro cada capitulo abre numa pagina sua. E a
    prova de sumario de quem nao tem o rotulo "Sumario" nem o pontilhado
    ate o numero da pagina (o conversor os perdeu).
    """
    numeros = []
    for texto in textos:
        achado = _RE_ROTULO_CAPITULO_NUM.match(texto or "")
        if achado:
            numeros.append(int(achado.group(1)))
    if len(numeros) < minimo:
        return False
    crescentes = sum(1 for a, b in zip(numeros, numeros[1:]) if b > a)
    return crescentes >= (len(numeros) - 1) * 0.8


def _forma_de_sumario(textos) -> bool:
    """As linhas da pagina tem cara de sumario (ou indice)?

    Sumario e uma pilha de entradas curtas: quase toda linha comeca com
    Maiuscula ou numero e quase nenhuma termina frase. Na prosa e o
    contrario -- a linha seguinte continua a anterior, em minuscula. So a
    forma nao basta (poema e lista tambem sao assim): quem chama ainda exige
    o rotulo "Sumario", o pontilhado ou a pagina anterior ja ser sumario.
    """
    uteis = []
    for texto in textos:
        linha = (texto or "").strip()
        if len(linha) < 2 or _RE_SO_NUMERO.match(linha) or _RE_SO_PONTILHADO.match(linha):
            continue
        entrada = _entrada_sem_pagina(linha)
        if entrada:
            uteis.append(entrada)
    if len(uteis) < 6:
        return False
    abrem = sum(1 for u in uteis
                if u.lstrip("\"'“‘«([")[:1].isupper() or u[:1].isdigit())
    fecham = sum(1 for u in uteis if u.endswith((".", ",", ";")))
    longas = sum(1 for u in uteis if len(u) > 110)
    return (abrem >= len(uteis) * 0.75 and fecham <= len(uteis) * 0.12
            and longas <= len(uteis) * 0.1)


# Entrada de indice remissivo: termina na lista de paginas ("closure, 219,
# 411", "match method, 154, 165", "left (CSS), 244-246, 248") ou e so a
# continuacao dessa lista ("353, 354, 359, 419").
_RE_ENTRADA_DE_INDICE = re.compile(
    r"^(?:.*[^\W\d_)].*,\s*)?\d{1,4}(?:[–-]\d{1,4})?(?:,\s*\d{1,4}(?:[–-]\d{1,4})?)*,?$")


def _forma_de_indice(textos) -> bool:
    """A pagina e de indice remissivo: quase toda linha e um termo seguido
    das paginas em que aparece. Prosa nenhuma tem essa forma -- uma linha
    de texto corrido so termina em ", 219, 411" por acaso, nao quinze vezes
    na mesma pagina."""
    uteis = [t.strip() for t in textos if len((t or "").strip()) >= 2]
    if len(uteis) < 15:
        return False
    entradas = sum(1 for u in uteis if len(u) <= 90 and _RE_ENTRADA_DE_INDICE.match(u))
    return entradas >= len(uteis) * 0.7


def _chave_de_titulo(texto) -> str:
    """Forma de comparacao de um titulo: sem acento, minusculo, so letras
    e digitos (o OCR troca acento e pontuacao de uma leitura para outra)."""
    import unicodedata
    sem_acento = unicodedata.normalize("NFKD", texto or "")
    sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", sem_acento.lower()).strip()


def _titulos_parecidos(a, b, minimo=0.86) -> bool:
    """Duas leituras do MESMO titulo ("Quais tipos de dados?" no texto,
    "Ouais tipos de dados?" no sumario): iguais a menos de poucas letras."""
    if a == b:
        return True
    if not a or not b or abs(len(a) - len(b)) > max(2, len(a) * 0.15):
        return False
    import difflib
    comparador = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return comparador.quick_ratio() >= minimo and comparador.ratio() >= minimo


# Fontes que o PDF nao marca como monoespacadas nem trazem isso no nome
# ("mplus1mn-regular"), mas que MEDIDAS tem toda letra da mesma largura.
_FONTES_MONO_MEDIDAS = set()


def _medir_fontes_mono(paginas_de_spans):
    """Acha, medindo, as fontes monoespacadas e as guarda em
    `_FONTES_MONO_MEDIDAS`. `paginas_de_spans` e uma lista de spans.

    Na fonte monoespacada a largura do trecho dividida pelo numero de
    letras da sempre o mesmo valor, qualquer que seja o texto; na fonte de
    texto, "illi" e "mwmw" dao larguras bem diferentes. Exige pelo menos
    oito trechos, de cinco comprimentos diferentes, tres deles curtos (em
    trecho longo a media da fonte de texto tambem quase nao varia), e
    variacao menor que 0,6% em nove de cada dez -- na monoespacada ela e
    zero.
    """
    medidas = {}
    for span in paginas_de_spans:
        texto = span.get("text") or ""
        caixa = span.get("bbox")
        tamanho = span.get("size") or 0
        if len(texto) < 8 or not caixa or tamanho <= 0 or not texto.strip():
            continue
        nome = (span.get("font") or "").lower()
        if not nome or any(x in nome for x in _FONTES_NAO_MONO):
            continue
        medidas.setdefault(nome, []).append(
            ((caixa[2] - caixa[0]) / len(texto) / tamanho, len(texto)))
    for nome, valores in medidas.items():
        if (len(valores) < 8 or len(set(n for _a, n in valores)) < 5
                or sum(1 for _a, n in valores if n <= 25) < 3):
            continue
        avancos = sorted(a for a, _n in valores)
        meio = avancos[len(avancos) // 2]
        # (Nove em cada dez: a linha com um ideograma ou um traco de moldura,
        # de largura dupla, foge da conta sem desmentir a fonte.)
        iguais = sum(1 for a in avancos if abs(a - meio) <= meio * 0.006)
        if meio > 0 and iguais >= len(avancos) * 0.9:
            _FONTES_MONO_MEDIDAS.add(nome)


def _eh_mono(span) -> bool:
    nome = span.get("font", "").lower()
    if any(x in nome for x in _FONTES_NAO_MONO):
        return False
    return (bool(span.get("flags", 0) & 2 ** 3) or any(m in nome for m in _FONTES_MONO)
            or nome in _FONTES_MONO_MEDIDAS)


def _spans_mono(linha):
    """Textos dos spans monoespacados de uma linha (mencoes a codigo)."""
    saida = []
    for span in linha.get("spans", []):
        texto = span.get("text", "")
        if not texto.strip():
            continue
        if _eh_mono(span):
            saida.append(texto)
    return saida


def _juntar_linhas_visuais(linhas, largura_bloco):
    """Junta os pedacos que o extrator devolveu para uma MESMA linha da pagina.

    Texto justificado -- o caso de todo PDF gerado a partir de EPUB -- chega
    com cada palavra numa "linha" propria, porque o gerador posiciona palavra
    por palavra para esticar a linha ate a margem. Sem juntar antes de
    analisar, a regra de recuo de primeira linha dispara em cada palavra e o
    capitulo inteiro sai picado em paragrafos de uma palavra so:

        declarar
        uma
        variavel
        numero1

    Era o defeito mais visivel do leitor, e nao tinha nada a ver com o reflow
    em si: o texto ja chegava quebrado antes de qualquer decisao nossa.

    A folga horizontal limite existe para nao colar as duas colunas de uma
    pagina diagramada, que compartilham a faixa vertical mas nao a leitura.
    """
    if len(linhas) < 2:
        return linhas

    limite_folga = max(24.0, largura_bloco * 0.25)
    grupos = []
    for linha in sorted(linhas, key=lambda l: (round(l["bbox"][1], 1), l["bbox"][0])):
        caixa = linha["bbox"]
        atual = grupos[-1] if grupos else None
        if atual is not None and _mesma_faixa(atual["bbox"], caixa, limite_folga):
            atual["linhas"].append(linha)
            atual["bbox"] = _uniao(atual["bbox"], caixa)
        else:
            grupos.append({"bbox": caixa, "linhas": [linha]})

    saida = []
    for grupo in grupos:
        pedacos = grupo["linhas"]
        if len(pedacos) == 1:
            saida.append(pedacos[0])
            continue
        pedacos.sort(key=lambda l: l["bbox"][0])
        spans, fim_anterior = [], None
        for pedaco in pedacos:
            atuais = [dict(s) for s in pedaco.get("spans", []) if s.get("text")]
            if not atuais:
                continue
            # O espaco entre as palavras foi embora junto com a quebra: sem
            # recoloca-lo, "declarar uma variavel" viraria "declararumavariavel".
            if spans and fim_anterior is not None:
                corpo = atuais[0].get("size") or 10.0
                if (pedaco["bbox"][0] - fim_anterior > corpo * 0.18
                        and not spans[-1]["text"].endswith(" ")
                        and not atuais[0]["text"].startswith(" ")):
                    spans[-1]["text"] += " "
            spans.extend(atuais)
            fim_anterior = pedaco["bbox"][2]
        nova = dict(pedacos[0])
        nova["spans"] = spans
        nova["bbox"] = grupo["bbox"]
        saida.append(nova)
    return saida


def _mesma_faixa(caixa_grupo, caixa, limite_folga) -> bool:
    """Se a caixa pertence a mesma linha visual do grupo."""
    altura = min(caixa_grupo[3] - caixa_grupo[1], caixa[3] - caixa[1])
    if altura <= 0:
        return False
    comum = min(caixa_grupo[3], caixa[3]) - max(caixa_grupo[1], caixa[1])
    if comum / altura < 0.6:
        return False
    # Distancia ate o fim do que ja foi juntado. Negativa quando se sobrepoem.
    return (caixa[0] - caixa_grupo[2]) <= limite_folga


_RE_SUFIXO_FONTE = re.compile(r"(?:psmt|mt|ps|std|pro|lt)$")
# Programas que gravam a camada de texto invisivel do OCR sobre a foto da
# pagina. Basta um deles no produtor/criador para confirmar a camada.
_PRODUTORES_OCR = ("finereader", "abbyy", "tesseract", "ocrmypdf", "paper capture",
                   "readiris", "omnipage", "scansnap", "naps2", "pdfsandwich",
                   "clearscan", "ocr")


def _familia_fonte(nome: str) -> str:
    """'TimesNewRomanPSMT' -> 'timesnewroman'; 'Arial-BoldMT' -> 'arial'.

    No OCR a familia e o unico sinal tipografico estavel: o ABBYY escolhe uma
    fonte por TRECHO da pagina (corpo, citacao, titulo), enquanto o tamanho
    oscila palavra a palavra."""
    nome = (nome or "").split("+")[-1]
    nome = re.split(r"[-,]", nome, maxsplit=1)[0].lower().replace(" ", "")
    return _RE_SUFIXO_FONTE.sub("", nome)


def _centrada_na_coluna(caixa, coluna) -> bool:
    """A linha esta no meio da coluna, longe da margem esquerda."""
    largura = max(1.0, coluna[1] - coluna[0])
    meio = (caixa[0] + caixa[2]) / 2
    return (abs(meio - (coluna[0] + coluna[1]) / 2) <= max(3.0, largura * 0.015)
            and caixa[0] >= coluna[0] + 4)


def _linhas_centradas(caixa_a, caixa_b) -> bool:
    """Duas linhas centradas uma sobre a outra: o meio coincide e as duas
    margens diferem (linhas de mesma margem sao texto comum)."""
    meio_a = (caixa_a[0] + caixa_a[2]) / 2
    meio_b = (caixa_b[0] + caixa_b[2]) / 2
    return (abs(meio_a - meio_b) <= 2.5 and abs(caixa_a[0] - caixa_b[0]) > 4
            and abs(caixa_a[2] - caixa_b[2]) > 4)


def _tamanho_tipico(linha) -> float:
    """Tamanho da linha pela MEDIANA ponderada pelos caracteres.

    Na camada de OCR cada palavra tem um tamanho estimado (14,3 / 19,7 / 15,0
    na mesma linha do corpo) e o espaco entre elas vira um span com tamanho
    absurdo. O maximo -- que serve ao PDF nativo, onde todo span da linha tem
    o mesmo tamanho -- transformava paragrafos inteiros em titulo."""
    pesos = []
    for span in linha.get("spans", []):
        n = len(span.get("text", "").strip())
        if n:
            pesos.append((span.get("size", 0.0), n))
    if not pesos:
        return 0.0
    pesos.sort()
    metade = sum(n for _t, n in pesos) / 2
    acumulado = 0
    for tamanho, n in pesos:
        acumulado += n
        if acumulado >= metade:
            return tamanho
    return pesos[-1][0]


def _familia_da_linha(linha) -> str:
    """Familia de fonte que cobre mais caracteres da linha."""
    pesos = Counter()
    for span in linha.get("spans", []):
        n = len(span.get("text", "").strip())
        if n:
            pesos[_familia_fonte(span.get("font", ""))] += n
    return pesos.most_common(1)[0][0] if pesos else ""


def _oscila(linha) -> Optional[bool]:
    """Se o tamanho das palavras oscila dentro da linha (assinatura do OCR).

    None quando a linha tem palavras de menos para dizer."""
    tamanhos = [s.get("size", 0.0) for s in linha.get("spans", [])
                if len(s.get("text", "").strip()) >= 2]
    if len(tamanhos) < 3 or min(tamanhos) <= 0:
        return None
    return max(tamanhos) / min(tamanhos) > 1.10


def _metricas_da_linha(linha):
    """Retorna (tamanho_max, fracao_negrito, fracao_monoespacada) da linha."""
    maior = 0.0
    chars_negrito = 0
    chars_mono = 0
    chars_total = 0
    for span in linha.get("spans", []):
        n = len(span.get("text", ""))
        if n == 0:
            continue
        maior = max(maior, span.get("size", 0.0))
        chars_total += n
        flags = span.get("flags", 0)
        nome = span.get("font", "").lower()
        if flags & 2 ** 4 or "bold" in nome or "black" in nome or "heavy" in nome:
            chars_negrito += n
        if _eh_mono(span):
            chars_mono += n
    if not chars_total:
        return maior, 0.0, 0.0
    return maior, chars_negrito / chars_total, chars_mono / chars_total


def _uso_privado(caractere) -> bool:
    codigo = ord(caractere)
    return 0xE000 <= codigo <= 0xF8FF or codigo >= 0xF0000


def _tirar_icones(blocos_texto):
    """(blocos sem os icones, caixas dos icones tirados).

    O quadro de nota/dica/aviso de muitos manuais traz um ICONE desenhado
    com fonte de icones (FontAwesome): o extrator devolve um caractere da
    area de uso privado do Unicode, que nao e letra de lingua nenhuma. Na
    leitura saia um quadradinho vazio em tamanho de titulo, no MEIO do
    texto da nota (o icone fica centrado na altura dela).

    Prova para tirar: a linha inteira sao ate tres caracteres de uso
    privado -- que nao tem significado como texto -- e nenhum deles e um
    marcador de lista conhecido (esses viram "•"). Icone no meio de uma
    frase fica onde esta.
    """
    caixas = []
    saida = []
    for bloco in blocos_texto:
        ficam = []
        for linha in bloco.get("lines", []):
            texto = "".join(sp.get("text", "") for sp in linha.get("spans", [])).strip()
            if (texto and len(texto) <= 3 and linha.get("bbox")
                    and all(_uso_privado(c) and ord(c) not in _MARCADORES_PRIVADOS
                            for c in texto)):
                caixas.append(tuple(linha["bbox"]))
                continue
            ficam.append(linha)
        if len(ficam) == len(bloco.get("lines", [])):
            saida.append(bloco)
        elif ficam:
            novo = dict(bloco, lines=ficam)
            novo["bbox"] = (min(l["bbox"][0] for l in ficam), min(l["bbox"][1] for l in ficam),
                            max(l["bbox"][2] for l in ficam), max(l["bbox"][3] for l in ficam))
            saida.append(novo)
    return saida, caixas


def _separar_codigo_da_prosa(blocos_texto):
    """Devolve os blocos com a listagem separada do paragrafo que o PDF
    entregou no MESMO bloco.

    A ultima linha da listagem ("return True") vinha grudada no enunciado
    seguinte ("Exercicio 8.5. Uma cifra de Cesar..."): o bloco deixava de
    ser maioria monoespacada, e a listagem INTEIRA, ja unida a ele, saia
    como prosa, linha por linha ("def any_lowercase1(s):", "for c in s:").

    Salvaguarda: a palavra de codigo sozinha na linha, fechando a frase
    ("...com o comando" | "makemigrations."), continua no paragrafo. So
    separa a linha toda monoespacada que abre o bloco, ou que vem depois de
    frase terminada (":" ou "."), e que nao termina ela mesma em ponto ou
    virgula.
    """
    saida = []
    for bloco in blocos_texto:
        brutas = [l for l in bloco.get("lines", []) if l.get("bbox")]
        if len(brutas) < 2 or bloco.get("fileira_de_tabela"):
            saida.append(bloco)
            continue
        # Linhas visuais: pedacos na mesma altura sao uma linha so.
        visuais = []
        for linha in brutas:
            if visuais and _mesma_faixa(visuais[-1][-1]["bbox"], linha["bbox"], 1e9):
                visuais[-1].append(linha)
            else:
                visuais.append([linha])
        if len(visuais) < 2:
            saida.append(bloco)
            continue

        def texto_de(pedacos):
            return " ".join(_texto_da_linha(l).strip() for l in pedacos).strip()

        def mono(pedacos):
            return bool(texto_de(pedacos)) and all(
                _metricas_da_linha(l)[2] > 0.9 for l in pedacos if _texto_da_linha(l).strip())

        marcas = [mono(v) for v in visuais]
        # Linha em branco da listagem acompanha a linha de cima.
        for i, pedacos in enumerate(visuais):
            if not texto_de(pedacos):
                marcas[i] = marcas[i - 1] if i else (marcas[1] if len(marcas) > 1 else False)
        if all(marcas) or not any(marcas):
            saida.append(bloco)
            continue

        def tamanho_de(pedacos):
            return max([_metricas_da_linha(l)[0] for l in pedacos] or [0.0])
        acima = [l for l in (saida[-1].get("lines", []) if saida else [])
                 if l.get("bbox") and _texto_da_linha(l).strip()]
        acima_e_codigo = bool(acima) and all(
            _metricas_da_linha(l)[2] > 0.9 for l in acima)
        # Cada trecho monoespacado: e listagem ou e palavra da frase?
        especies = []
        i = 0
        while i < len(visuais):
            j = i
            while j < len(visuais) and marcas[j] == marcas[i]:
                j += 1
            codigo = False
            if marcas[i]:
                ultimo = texto_de(visuais[j - 1])
                antes = texto_de(visuais[i - 1]) if i else ""
                if i == 0:
                    # No alto do bloco: e o fim da listagem de cima (o
                    # bloco anterior e todo codigo). Sem ela, e o nome do
                    # metodo servindo de titulo, ou a celula de uma tabela.
                    codigo = acima_e_codigo and (
                        j - i >= 2 or not ultimo.endswith((".", ",", ";")))
                elif antes.endswith((":", ".")):
                    codigo = j - i >= 2 or not ultimo.endswith((".", ",", ";"))
                    # Nome de metodo em letra MAIOR que a do texto e titulo.
                    if tamanho_de(visuais[i]) > tamanho_de(visuais[i - 1]) * 1.1:
                        codigo = False
                # Depois da listagem vem frase nova, nao o resto da de cima.
                if codigo and j < len(visuais) and texto_de(visuais[j])[:1].islower():
                    codigo = False
            especies.extend([codigo] * (j - i))
            i = j
        if not any(especies):
            saida.append(bloco)
            continue
        i = 0
        while i < len(visuais):
            j = i
            while j < len(visuais) and especies[j] == especies[i]:
                j += 1
            linhas = [l for v in visuais[i:j] for l in v]
            novo = dict(bloco, lines=linhas)
            novo["bbox"] = (min(l["bbox"][0] for l in linhas), min(l["bbox"][1] for l in linhas),
                            max(l["bbox"][2] for l in linhas), max(l["bbox"][3] for l in linhas))
            saida.append(novo)
            i = j
    return saida


# --------------------------------------------------------------- MOTOR PRINCIPAL

class MotorReflow:
    """Mantem as estatisticas de um documento para reusar entre paginas."""

    # Pagina digitalizada vira texto pelo OCR do Windows quando disponivel.
    # Atributo de classe para a interface poder desligar (e religar) para
    # todos os documentos de uma vez.
    ocr_ativo = True

    def __init__(self, documento: fitz.Document):
        self.doc = documento
        self.tamanho_corpo = 11.0
        self.recorrentes = set()
        # Logotipos e marcas d'agua: imagem que reaparece no mesmo lugar e no
        # mesmo tamanho pagina apos pagina nunca e ilustracao.
        self.imagens_recorrentes = set()
        # Livro que perdeu a estrutura na conversao (ver _analisar).
        self.corpo_negrito = False
        # Livro de texto escaneado (paginas so com imagem, mas o OCR le
        # paragrafos nelas): ver _sondar_escaneado.
        self.escaneado_com_texto = False
        self._amostra_ocr = ""
        # Livro de texto NATIVO: quase toda pagina amostrada traz texto de
        # verdade. Nele, pagina sem texto e capa ou ilustracao de pagina
        # inteira, nao digitalizacao (ver _extrair).
        self.texto_nativo = False
        # Livro escaneado que JA traz o texto reconhecido (ABBYY FineReader,
        # Acrobat, OCRmyPDF): foto da pagina inteira + camada de texto por
        # baixo. Cada linha e um bloco e o tamanho da letra oscila palavra a
        # palavra -- as regras do PDF nativo picavam os paragrafos e faziam
        # titulo de corpo de texto. Ver _analisar.
        self.camada_ocr = False
        self.fonte_corpo = ""
        # Trocas do OCR aprendidas com o proprio livro (ver _mapa_de_correcoes)
        # e o numero de cada secao segundo o sumario (o OCR come o "1.1").
        self._correcoes_ocr = None
        self._numeros_secao = None
        self.recorrentes_corpo = set()
        # Numeros de pagina do livro original achados no meio do texto (ver
        # `_numeracao_impressa`): [(pagina, numero)], em ordem.
        self._numeracao_original = []
        # Paginas com o numero em algarismos romanos ("iii", "vi", "vii"...)
        # das paginas pre-textuais do livro original.
        self._paginas_com_romano = set()
        self._pagina_em_leitura = None
        self.codigo_por_conteudo = False
        self._vocabulario = None
        self._re_cabecalhos = None
        self.predominante_latino = True
        # Perfil do livro: manda no realce de codigo e nas mencoes inline.
        # Sem isso, um romance com uma fonte mal marcada como monoespacada
        # aparecia todo pintado como se fosse manual de programacao.
        self.fracao_mono = 0.0
        self.render_detectado = "prosa"
        self.pontuacao_codigo = 0.0
        self.fracao_matematica = 0.0
        self.fracao_titulos = 0.0
        self.fracao_imagem = 0.0
        self.fracao_pag_ilustradas = 0.0
        self.fracao_duas_colunas = 0.0
        self.titulos_por_pagina = 0.0
        self.fracao_linhas_lista = 0.0
        # Livro com dialogo: linha que comeca com travessao e fala, nao lista.
        self.travessao_dialogo = False
        self.fracao_passos = 0.0
        self.avisos_por_pagina = 0.0
        self.fracao_simbolos_mat = 0.0
        self.chars_por_pagina = 0.0
        self._votos_lingua = Counter()
        self._cache = {}
        # Da pagina em montagem: se e pagina de sumario (cada linha e uma
        # entrada) e onde ficam as margens da coluna de texto.
        self._sumario_nesta = False
        self._coluna_pagina = None
        # A analise so depende do arquivo e do motor: feita uma vez, fica
        # guardada e a proxima abertura do livro e imediata.
        if not self._restaurar_analise():
            self._analisar()
            self._guardar_analise()

    # O que NAO e resultado da analise: o documento e as paginas ja montadas.
    _FORA_DA_ANALISE = ("doc", "_cache")

    def _restaurar_analise(self) -> bool:
        from services import analise_cache
        estado = analise_cache.ler(self.doc, self.ocr_ativo)
        if not estado:
            return False
        for nome, valor in estado.items():
            if nome not in self._FORA_DA_ANALISE:
                setattr(self, nome, valor)
        return True

    def _guardar_analise(self):
        from services import analise_cache
        analise_cache.gravar(self.doc, self.ocr_ativo,
                             {nome: valor for nome, valor in vars(self).items()
                              if nome not in self._FORA_DA_ANALISE})

    @property
    def linguagem_dominante(self):
        """Linguagem mais votada pelos blocos ja lidos do livro.

        Trechos curtos ("manage.py runserver") nao se identificam sozinhos;
        herdam daqui."""
        if not self._votos_lingua:
            return None
        return self._votos_lingua.most_common(1)[0][0]

    def _sondar_escaneado(self):
        """Paginas so com imagem: e quadrinho ou livro de texto escaneado?

        Reconhece duas paginas do miolo. Se as duas derem paragrafos de
        verdade, e livro de texto -- o leitor reflui pelo OCR em vez de
        mostrar a foto da pagina. Pagina ja reconhecida vem do disco.
        """
        if not self.ocr_ativo or len(self.doc) < 4:
            return
        try:
            from services import ocr
            if not ocr.disponivel():
                return
            total = len(self.doc)
            textos, linhas_codigo = [], []
            for numero in (total // 3, total // 2, (total * 2) // 3):
                blocos = ocr.blocos_da_pagina(self.doc.load_page(numero), self.tamanho_corpo)
                linhas = [_texto_da_linha(l) for b in blocos for l in b.get("lines", [])]
                textos.append(" ".join(linhas))
                linhas_codigo += [l for l in linhas if _parece_linha_de_codigo(l)]
            if sum(len(t) >= 600 and ocr.parece_texto(t) for t in textos) >= 2:
                self.escaneado_com_texto = True
                self._amostra_ocr = "\n".join(linhas_codigo) or "\n".join(textos)
                # O OCR nao sabe que fonte era monoespacada: o codigo do livro
                # escaneado e reconhecido pelo conteudo, como no Calibre.
                if len(linhas_codigo) >= 4:
                    self.codigo_por_conteudo = True
        except Exception as erro:
            print(f"[Reflow] Sondagem de OCR falhou: {erro}")

    def _classificar_renderizacao(self):
        """Escolhe COMO o livro deve ser exibido, nao sobre o que ele fala.

        A ordem importa: os tipos mais especificos sao testados primeiro, e o
        ultimo caso e sempre prosa. Cada teste usa medidas do proprio arquivo,
        nunca o titulo -- "Calculo I" pode ser uma apostila digitalizada e
        "Django" pode nao ter uma linha de codigo em texto.
        """
        # Quase sem texto e quase tudo imagem: quadrinho, album -- ou um livro
        # de TEXTO escaneado. Este ultimo nao e HQ: com OCR ele vira texto de
        # verdade, e o modo sai do assunto que o reconhecimento revelou.
        # Escaneado que ja traz o texto do OCR nao e HQ, por mais que cada
        # pagina seja uma foto: o texto esta ali e e ele que se le.
        if (self.fracao_pag_ilustradas >= 0.6 and self.chars_por_pagina < 700
                and not (self.camada_ocr and self.chars_por_pagina >= 300)):
            if self.escaneado_com_texto:
                pontos = realce.pontuar(self._amostra_ocr[:4000]) if self._amostra_ocr else {}
                if self.codigo_por_conteudo or (pontos and max(pontos.values()) >= 8):
                    return "programacao"
                return "prosa"
            return "hq"
        # Muita figura + duas colunas + texto medio: revista/diagramacao rica,
        # que o reflow destruiria.
        if (self.fracao_imagem >= 0.25 and self.fracao_duas_colunas >= 0.4
                and self.chars_por_pagina < 3000):
            return "revista"
        # Formula: fonte de formula (LaTeX) OU densidade de simbolos
        # matematicos (equacoes do Word/Docs, que usam Unicode comum).
        if self.fracao_matematica >= 0.06 or self.fracao_simbolos_mat >= 0.008:
            return "matematica"
        # Codigo de verdade: monoespacado E pontuando como linguagem.
        if 0.004 <= self.fracao_mono <= 0.60 and self.pontuacao_codigo >= 8.0:
            return "programacao"
        # Manual: avisos ("Atencao:", "Cuidado:") e passos numerados.
        if (self.avisos_por_pagina >= 0.8
                or (self.fracao_passos >= 0.08 and self.avisos_por_pagina >= 0.25)):
            return "manual"
        # Livro tecnico/didatico: secoes frequentes, muitas vezes com listas.
        if (self.titulos_por_pagina >= 1.5
                or (self.titulos_por_pagina >= 0.7 and self.fracao_linhas_lista >= 0.06)
                or self.fracao_titulos >= 0.16):
            return "tecnico"
        return "prosa"

    # ------------------------------------------------------------- diagnostico
    def palavras_quebradas(self, texto: str) -> list:
        """Palavras que vieram como identificador de glifo em vez de texto.

        A conta e por PALAVRA, nao pelo trecho inteiro: em "Capitulo 2
        Primeiros passos com Django" so uma palavra estava corrompida, o que
        diluia para 21% num limiar de bloco -- e o defeito passava batido.

        So vale para livros predominantemente latinos: num livro em cingales
        de verdade essas letras sao o conteudo, nao um defeito.
        """
        if not self.predominante_latino or not texto:
            return []
        # Saida barata: a esmagadora maioria dos blocos nao tem nada suspeito.
        if not _RE_IMPOSSIVEL.search(texto):
            return []
        achadas = []
        for palavra in re.split(r"\s+", texto or ""):
            letras = [c for c in palavra if c.isalpha()]
            if len(letras) < 2:
                continue
            quebradas = sum(1 for c in letras if _impossivel(c))
            if quebradas and quebradas / len(letras) >= _LIMIAR_ILEGIVEL:
                achadas.append(palavra)
        return achadas

    def texto_ilegivel(self, texto: str) -> bool:
        return bool(self.palavras_quebradas(texto))

    def limpar_quebradas(self, texto: str) -> str:
        """Remove as palavras corrompidas de um trecho longo demais para virar
        imagem. Melhor uma lacuna honesta que uma sequencia de simbolos."""
        quebradas = set(self.palavras_quebradas(texto))
        if not quebradas:
            return texto
        saida = [("…" if p in quebradas else p) for p in re.split(r"(\s+)", texto)]
        return _RE_ESPACOS.sub(" ", "".join(saida)).strip()

    # ---------------------------------------------------------------- analise
    def _analisar(self, amostra_max: int = 24):
        total = len(self.doc)
        if total == 0:
            return

        # Amostra distribuida: inicio, meio e fim tem diagramacoes diferentes.
        passo = max(1, total // amostra_max)
        indices = list(range(0, total, passo))[:amostra_max]

        # Antes de tudo: quais fontes sao monoespacadas de fato (medindo).
        # As paginas da amostra sao lidas uma vez so e guardadas para o laco
        # de baixo.
        lidas = {}
        spans = []
        for i in indices:
            try:
                pagina = self.doc.load_page(i)
                dados = _consertar(pagina.get_text("dict", flags=_FLAGS_SEM_IMAGEM, clip=_recorte(pagina)), pagina)
            except Exception:
                continue
            lidas[i] = (pagina, dados)
            spans.extend(sp for b in dados.get("blocks", []) if b.get("type") == 0
                         for l in b.get("lines", []) for sp in l.get("spans", []))
        _medir_fontes_mono(spans)
        del spans

        blocos_numerados = 0
        pesos_tamanho = Counter()
        pesos_negrito = Counter()
        contagem_margem = Counter()
        # Linhas que se repetem em qualquer POSICAO da pagina: cabecalho e
        # rodape que viraram texto corrido (PDF do Calibre: "15", "Casa do
        # Codigo", marca d'agua com o nome de quem comprou o e-book).
        contagem_corpo = Counter()
        ocorrencias_corpo = Counter()
        linhas_codigo = []
        contagem_imagem = Counter()
        paginas_validas = 0
        latinas = impossiveis = 0
        chars_mono = chars_todos = 0
        chars_matematica = chars_titulo = 0
        amostra_mono = []
        area_imagem = area_pagina = 0.0
        paginas_com_muita_imagem = paginas_duas_colunas = 0
        # (tamanho, negrito, texto) de cada linha: titulos so podem ser
        # contados depois que o corpo real do livro for conhecido.
        linhas_info = []
        simbolos_mat = 0
        # Camada de OCR: pagina = uma foto que cobre tudo + texto, e linhas em
        # que o tamanho das palavras oscila.
        paginas_foto_com_texto = 0
        paginas_com_texto = 0
        linhas_medidas = linhas_oscilando = 0
        pesos_fonte = Counter()
        tamanhos_por_fonte = Counter()

        for i in indices:
            # (Lidas acima, sem os BYTES das imagens: aqui so interessam
            # geometria e texto, e decodificar cada figura de 24 paginas era
            # o passo mais caro da abertura do livro.)
            if i not in lidas:
                continue
            pagina, dados = lidas.pop(i)

            altura = dados.get("height") or pagina.rect.height or 1
            largura_pag = dados.get("width") or pagina.rect.width or 1
            paginas_validas += 1
            vistos_nesta = set()
            vistos_corpo = set()
            imagens_nesta = set()

            area_pagina += largura_pag * altura
            area_desta = 0.0
            maior_imagem = 0.0
            for imagem in _imagens_da_pagina(pagina):
                caixa = imagem["bbox"]
                area_desta += _area(caixa)
                maior_imagem = max(maior_imagem, _area(caixa))
                imagens_nesta.add(_assinatura_imagem(caixa, imagem))
            area_imagem += area_desta
            if area_desta > largura_pag * altura * 0.55:
                paginas_com_muita_imagem += 1
            if maior_imagem >= largura_pag * altura * 0.8 and sum(
                    len(s.get("text", "").strip())
                    for b in dados.get("blocks", []) if b.get("type") == 0
                    for l in b.get("lines", []) for s in l.get("spans", [])) >= 80:
                paginas_foto_com_texto += 1
            blocos_txt = [b for b in dados.get("blocks", []) if b.get("type") == 0]
            if sum(_chars_do_bloco(b) for b in blocos_txt) >= _MIN_CHARS_PAGINA:
                paginas_com_texto += 1
            if _layout_em_colunas(blocos_txt, largura_pag):
                paginas_duas_colunas += 1

            for bloco in dados.get("blocks", []):
                if bloco.get("type") != 0:
                    continue
                y0, y1 = bloco["bbox"][1], bloco["bbox"][3]
                na_margem = (y1 < altura * _ZONA_MARGEM or
                             y0 > altura * (1 - _ZONA_MARGEM))

                if _numeracao_de_listagem(
                        [_texto_da_linha(l) for l in bloco.get("lines", [])]):
                    blocos_numerados += 1
                texto_bloco = []
                for linha in bloco.get("lines", []):
                    texto_linha = _texto_da_linha(linha)
                    texto_bloco.append(texto_linha)
                    limpa = texto_linha.strip()
                    if limpa and len(limpa) <= 90:
                        assinatura_linha = _normalizar_assinatura(_limpar(limpa))
                        vistos_corpo.add(assinatura_linha)
                        ocorrencias_corpo[assinatura_linha] += 1
                    if len(linhas_codigo) < 600 and _parece_linha_de_codigo(limpa):
                        linhas_codigo.append(limpa)
                    if texto_linha.strip() and not na_margem and len(linhas_info) < 6000:
                        tam, negr, _m = _metricas_da_linha(linha)
                        linhas_info.append((tam or 0, negr, texto_linha.strip(),
                                            _tamanho_tipico(linha) or tam or 0))
                        oscila = _oscila(linha)
                        if oscila is not None:
                            linhas_medidas += 1
                            linhas_oscilando += oscila
                    for span in linha.get("spans", []):
                        conteudo = span.get("text", "")
                        n = len(conteudo.strip())
                        if n:
                            pesos_tamanho[round(span.get("size", 0), 1)] += n
                            familia = _familia_fonte(span.get("font", ""))
                            pesos_fonte[familia] += n
                            tamanhos_por_fonte[(familia, round(span.get("size", 0), 1))] += n
                            if _eh_negrito(span):
                                pesos_negrito[round(span.get("size", 0), 1)] += n
                            chars_todos += n
                            if _eh_mono(span):
                                chars_mono += n
                                if len(amostra_mono) < 4000:
                                    amostra_mono.append(conteudo)
                            if _eh_matematica(span):
                                chars_matematica += n
                        for caractere in conteudo:
                            if _eh_simbolo_matematico(caractere):
                                simbolos_mat += 1
                            if not caractere.isalpha():
                                continue
                            if _impossivel(caractere):
                                impossiveis += 1
                            elif ord(caractere) < 0x0250:
                                latinas += 1

                inteiro = _limpar(" ".join(texto_bloco))
                if na_margem and 0 < len(inteiro) <= 120:
                    vistos_nesta.add(_normalizar_assinatura(inteiro))

            for assinatura in vistos_nesta:
                contagem_margem[assinatura] += 1
            for assinatura in vistos_corpo:
                contagem_corpo[assinatura] += 1
            for assinatura in imagens_nesta:
                contagem_imagem[assinatura] += 1

        # Camada de OCR: a maioria das paginas e uma foto inteira com texto
        # e (a) o tamanho das palavras oscila dentro da linha ou (b) o arquivo
        # diz que saiu de um programa de OCR. So a foto nao basta: ha livros
        # nativos com papel de parede em toda pagina.
        if paginas_validas >= 2 and paginas_foto_com_texto >= max(2, paginas_validas * 0.6):
            meta = self.doc.metadata or {}
            produtor = f"{meta.get('producer', '')} {meta.get('creator', '')}".lower()
            oscilam = linhas_medidas >= 20 and linhas_oscilando / linhas_medidas >= 0.25
            self.camada_ocr = oscilam or any(p in produtor for p in _PRODUTORES_OCR)
        self.texto_nativo = (not self.camada_ocr and paginas_validas >= 4
                             and paginas_com_texto >= paginas_validas * 0.7)
        if pesos_fonte:
            self.fonte_corpo = pesos_fonte.most_common(1)[0][0]
        if self.camada_ocr:
            # Uma passada no livro (~0,5 s em 250 paginas) para saber o que e
            # palavra: e o que separa "dc" (erro) de "de" sem lista externa.
            try:
                self._correcoes_ocr = _mapa_de_correcoes(_vocabulario_do_livro(self.doc))
            except Exception as erro:
                print(f"[Reflow] Vocabulario do OCR falhou: {erro}")

        if pesos_tamanho:
            # O tamanho que cobre mais caracteres e, por definicao, o corpo.
            self.tamanho_corpo = max(pesos_tamanho.items(), key=lambda kv: kv[1])[0]
            if self.camada_ocr:
                # No OCR o tamanho de cada palavra e uma estimativa: o corpo e a
                # MEDIANA da fonte do corpo, nao o valor exato mais frequente.
                do_corpo = sorted((t, n) for (f, t), n in tamanhos_por_fonte.items()
                                  if f == self.fonte_corpo)
                metade, acumulado = sum(n for _t, n in do_corpo) / 2, 0
                for tamanho, n in do_corpo:
                    acumulado += n
                    if acumulado >= metade:
                        self.tamanho_corpo = tamanho
                        break
            # Corpo do texto TODO em negrito: o negrito deixa de ser sinal de
            # titulo. Sem isto, qualquer linha curta virava titulo e o texto
            # saia picado.
            self.corpo_negrito = (pesos_negrito[self.tamanho_corpo]
                                  > pesos_tamanho[self.tamanho_corpo] * 0.6)
            # Titulo = maior que o corpo REAL. Medido durante o laco, o corpo
            # ainda era o padrao de 11 pt: um livro em 14 pt virava "tecnico"
            # (tudo parecia titulo) e um em 9 pt perdia os titulos de verdade.
            chars_titulo = sum(n for tamanho, n in pesos_tamanho.items()
                               if tamanho >= self.tamanho_corpo * 1.2)

        if paginas_validas >= 3:
            minimo = max(2, int(paginas_validas * _LIMIAR_RECORRENCIA))
            self.recorrentes = {a for a, c in contagem_margem.items() if c >= minimo}
            # EPUB nao tem cabecalho nem rodape: quem pagina e o MuPDF. O que
            # se "repete na margem" ali sao titulos de capitulo ("Capitulo 1",
            # "Capitulo 2" -> mesma assinatura) -- e eles sumiam do livro.
            from services.pdf_service import veio_de_epub
            if veio_de_epub(self.doc):
                self.recorrentes = set()
            # O limiar da imagem e mais alto que o do texto: cabecalho se repete
            # em toda pagina, mas uma ilustracao legitima pode reaparecer em
            # varias (o mesmo diagrama retomado a cada secao de um capitulo).
            # Repetidas em metade das paginas, em qualquer lugar delas. So
            # frases (2+ palavras) -- "Exemplo:" pode se repetir de verdade --
            # e numero solto apenas quando o livro perdeu a estrutura. Vale
            # tambem para EPUB: o Calibre converte PDF em EPUB levando junto o
            # cabecalho e a marca d'agua como paragrafos. Titulo de capitulo
            # ("Capitulo #") nao chega a metade das paginas.
            if paginas_validas >= 8:
                minimo_corpo = max(4, int(paginas_validas * 0.5))
                self.recorrentes_corpo = {
                    a for a, c in contagem_corpo.items()
                    # Titulo de capitulo/parte nunca e cabecalho, mesmo num
                    # livro curto em que "Capitulo #" aparece em meia pagina.
                    # Cabecalho aparece UMA vez por pagina; texto repetido de
                    # proposito (refrao, exemplo) aparece varias -- e fica.
                    if c >= minimo_corpo and not _RE_ROTULO_DE_SECAO.match(a)
                    and ocorrencias_corpo[a] <= c * 1.5
                    and (len(a.split()) >= 2 or "@" in a
                                              or (self.corpo_negrito and not any(
                                                  ch.isalpha() for ch in a)))}
            if self.corpo_negrito:
                self._varrer_livro_inteiro()
            minimo_img = max(3, int(paginas_validas * _LIMIAR_IMAGEM_RECORRENTE))
            self.imagens_recorrentes = {a for a, c in contagem_imagem.items()
                                        if c >= minimo_img}

        total_letras = latinas + impossiveis
        self.predominante_latino = (not total_letras) or (latinas / total_letras) > 0.7

        # Dois sinais precisam concordar para o livro ser "tecnico":
        #   1. existe texto monoespacado em quantidade plausivel;
        #   2. esse texto PARECE codigo de alguma linguagem.
        # So o primeiro sinal classificaria errado livros de matematica,
        # dicionarios e qualquer obra com tabelas em fonte de maquina.
        if chars_todos:
            self.fracao_mono = chars_mono / chars_todos
        # O livro numera as linhas das listagens (ver
        # `_limpar_numeracao_de_codigo`).
        self.listagens_numeradas = blocos_numerados >= 3
        texto_mono = " ".join(amostra_mono)[:4000]
        pontos = realce.pontuar(texto_mono)
        self.pontuacao_codigo = max(pontos.values()) if pontos else 0.0
        # Sem fonte monoespacada nenhuma, mas com linhas que sao claramente
        # codigo ("var ano = 2012;", "document.write(...)"): o codigo perdeu
        # a fonte na conversao. Passa a ser reconhecido pelo conteudo.
        if (self.fracao_mono < 0.002 and paginas_validas
                and len(linhas_codigo) >= max(6, paginas_validas * 0.3)):
            amostra = "\n".join(linhas_codigo)[:4000]
            pontos_conteudo = realce.pontuar(amostra)
            if pontos_conteudo and max(pontos_conteudo.values()) >= 8:
                self.codigo_por_conteudo = True
                self.pontuacao_codigo = max(pontos_conteudo.values())
                self.fracao_mono = min(0.5, sum(map(len, linhas_codigo)) / max(1, chars_todos))
        if pontos:
            self._votos_lingua.update(pontos)
        # Sinais que separam COMO o livro deve ser exibido.
        if chars_todos:
            self.fracao_matematica = chars_matematica / chars_todos
            self.fracao_titulos = chars_titulo / chars_todos
        if area_pagina:
            self.fracao_imagem = area_imagem / area_pagina
        # Estrutura do texto: quantos titulos por pagina, quanto e lista,
        # passo numerado ou aviso ("Atencao:"). E o que separa prosa, livro
        # tecnico e manual -- a fracao de CARACTERES em titulo nao serve,
        # porque titulo e curto por natureza.
        if paginas_validas and linhas_info:
            corpo = self.tamanho_corpo
            # No OCR so a mediana da linha vale: o maximo pegava a palavra com
            # a estimativa mais alta e quase toda linha "virava titulo".
            titulos = sum(1 for tam, negr, txt, tipico in linhas_info
                          if len(txt) <= 120
                          and ((tipico if self.camada_ocr else tam) >= corpo * 1.2
                               or (negr > 0.8 and len(txt) <= 80
                                   and not self.corpo_negrito
                                   and not txt.endswith(".")
                                   and not _RE_AVISO.match(txt))))
            self.titulos_por_pagina = titulos / paginas_validas
            total_linhas = len(linhas_info)
            # Romance: as falas comecam com travessao. Contadas como lista,
            # 65% dos blocos de um livro inteiro saiam como item de lista.
            falas = sum(1 for _t, _n, txt, _ti in linhas_info if _RE_TRAVESSAO.match(txt))
            self.travessao_dialogo = falas >= 8 and falas / total_linhas >= 0.02
            self.fracao_linhas_lista = sum(
                1 for _t, _n, txt, _ti in linhas_info
                if self._marcador(txt)) / total_linhas
            self.fracao_passos = sum(
                1 for _t, _n, txt, _ti in linhas_info if _RE_PASSO.match(txt)) / total_linhas
            self.avisos_por_pagina = sum(
                1 for _t, _n, txt, _ti in linhas_info if _RE_AVISO.match(txt)) / paginas_validas
        if chars_todos and self.predominante_latino:
            self.fracao_simbolos_mat = simbolos_mat / chars_todos
        if paginas_validas:
            self.fracao_pag_ilustradas = paginas_com_muita_imagem / paginas_validas
            self.fracao_duas_colunas = paginas_duas_colunas / paginas_validas
            self.chars_por_pagina = chars_todos / paginas_validas
        if (self.fracao_pag_ilustradas >= 0.6 and self.chars_por_pagina < 700
                and not self.camada_ocr):
            self._sondar_escaneado()
        self.render_detectado = self._classificar_renderizacao()

    # ---------------------------------------------------------------- extracao
    def pagina(self, numero: int) -> PaginaReflow:
        if numero in self._cache:
            return self._cache[numero]
        resultado = self._extrair(numero)
        _notas_de_asterisco(resultado.blocos)
        if _ligar_notas(resultado.blocos):
            resultado.texto_puro = "\n\n".join(b.texto for b in resultado.blocos if b.texto)
        # Cache curto: paginas vizinhas sao as unicas com chance de reuso.
        if len(self._cache) > 12:
            self._cache.clear()
        self._cache[numero] = resultado
        return resultado

    def invalidar_cache(self):
        self._cache.clear()

    def _extrair(self, numero: int) -> PaginaReflow:
        resultado = PaginaReflow(numero=numero)
        self._pagina_em_leitura = numero
        try:
            pagina = self.doc.load_page(numero)
            # Toda figura e rasterizada da propria pagina (veja `_rasterizar`),
            # entao os bytes embutidos nao servem para nada aqui -- e pedi-los
            # obrigaria a decodificar cada imagem duas vezes.
            dados = _consertar(pagina.get_text("dict", flags=_FLAGS_SEM_IMAGEM, clip=_recorte(pagina)), pagina)
        except Exception as erro:
            resultado.blocos.append(Bloco("aviso", f"Não foi possível ler esta página.\n{erro}"))
            return resultado

        largura = dados.get("width") or pagina.rect.width or 1
        altura = dados.get("height") or pagina.rect.height or 1

        _limpar_spans(dados)
        if not self.camada_ocr:
            _achatar_capitular(dados)
        blocos_texto = [b for b in dados.get("blocks", [])
                        if b.get("type") == 0 and b.get("lines")]
        if not self.camada_ocr:
            _medir_fontes_mono([sp for b in blocos_texto for l in b["lines"]
                                for sp in l.get("spans", [])])
        caixas_de_formula = []
        if not self.camada_ocr:
            blocos_texto = _reatar_linhas_partidas(blocos_texto)
            blocos_texto = _reunir_palavras_espalhadas(blocos_texto)
        icones = []
        if not self.camada_ocr:
            blocos_texto, icones = _tirar_icones(blocos_texto)
            blocos_texto = _separar_codigo_da_prosa(blocos_texto)
        blocos_brutos = blocos_texto
        if not self.camada_ocr:
            # Antes de procurar tabela: os andares da formula ("X", "i=1",
            # "T") tem cara de colunas espremidas.
            caixas_de_formula = self._formulas_da_pagina(pagina, blocos_texto)
            if caixas_de_formula:
                blocos_texto = _sem_o_texto_das_tabelas(blocos_texto, caixas_de_formula)
            blocos_texto = _desespremer_tabela(blocos_texto, self.tamanho_corpo)
            blocos_texto = self._tirar_numero_da_folha(numero, blocos_texto)
        if self.camada_ocr:
            # Texto escrito de lado no escaneado e o credito da foto
            # ("iurii/Shutterstock") ou enfeite da margem -- e caia no meio
            # da leitura, antes da figura.
            for bloco in blocos_texto:
                bloco["lines"] = [l for l in bloco["lines"]
                                  if abs((l.get("dir") or (1.0, 0.0))[0]) >= 0.5]
            blocos_texto = [b for b in blocos_texto if b["lines"]]
            # Cabecalho corrido com o numero da folha ("104 Introducao a
            # Programacao com Python"): a mesma prova do PDF nativo.
            blocos_texto = self._tirar_numero_da_folha(numero, blocos_texto)
        blocos_imagem = _imagens_da_pagina(pagina, bool(self.imagens_recorrentes))

        chars = sum(len(_texto_da_linha(l)) for b in blocos_texto for l in b.get("lines", []))

        # Pagina digitalizada: nao ha texto para refluir, entao mostramos a
        # imagem renderizada em vez de uma pagina em branco silenciosa.
        if chars < _MIN_CHARS_PAGINA:
            resultado.digitalizada = True
            # Com OCR, a digitalizacao vira texto de verdade: reflui, justifica,
            # busca, grifa e le em voz alta. Os blocos reconhecidos passam pelo
            # MESMO `_blocos_do_bloco` do texto nativo (paragrafos, titulos,
            # hifenizacao, numero de pagina). Import tardio: o WinRT so e
            # carregado quando aparece a primeira pagina digitalizada.
            # No livro com camada de OCR, pagina sem texto nenhum e abertura de
            # capitulo, foto ou ilustracao -- o programa de OCR ja leu o que
            # havia para ler. Passar de novo pelo OCR so gastava tempo e
            # cuspia letras soltas do desenho.
            # Livro de texto nativo (EPUB, PDF digital): a pagina sem texto e
            # capa, sinopse desenhada, mapa ou arte de abertura. O OCR lia o
            # letreiro decorativo ("mt!lsterio$", "QQ5curidao", logotipos
            # como titulos) e trocava a arte por texto errado -- e, feito na
            # hora de mostrar a pagina, travava a leitura. A imagem original e
            # a fiel. (Antes so a pagina com pouco texto reconhecido ficava
            # como imagem; a sinopse de letra decorativa passava do limite.)
            if self.camada_ocr or self.texto_nativo:
                imagem = self._renderizar_pagina(pagina)
                if imagem:
                    resultado.blocos.append(imagem)
                return resultado
            if self.ocr_ativo:
                reconhecidos = []
                try:
                    from services import ocr
                    if ocr.disponivel():
                        # Codigo e tabela o OCR pica em pedacos ("In [45]:" de
                        # um lado, "'dwarf')" do outro): esses trechos entram
                        # como RECORTE da pagina, exatamente como impressos. O
                        # texto corrido continua texto (busca, grifo, voz).
                        grupo = None
                        # Linha a linha: o OCR junta prosa e codigo no mesmo
                        # bloco. Cada trecho continuo de codigo vira recorte;
                        # cada trecho de prosa vira um bloco de texto.
                        trechos = []
                        blocos_ocr = ocr.blocos_da_pagina(pagina, self.tamanho_corpo)
                        protegido = None
                        self._sumario_nesta = False
                        if self.escaneado_com_texto:
                            _corpo_pela_prosa(blocos_ocr, self.tamanho_corpo)
                            self._medir_coluna(blocos_ocr)
                            self._sumario_nesta = self._pagina_de_sumario(
                                numero, [_texto_da_linha(l) for b in blocos_ocr
                                         for l in b.get("lines", [])])
                            if not self._sumario_nesta:
                                protegido = self._titulo_conhecido
                                blocos_ocr = _tabelas_do_ocr(
                                    blocos_ocr, self._coluna_pagina, self.tamanho_corpo)
                        for bloco in blocos_ocr:
                            if bloco.get("recorte_de_tabela"):
                                trechos.append((True, bloco))
                                continue
                            if self._sumario_nesta:
                                # No sumario nada e codigo: "Apple (OS X,
                                # MacOS)" e "Python 2 e Python 3" sao entradas.
                                trechos.append((False, bloco))
                            else:
                                trechos.extend(_trechos_do_bloco_ocr(bloco, protegido))
                        if self.escaneado_com_texto and not self._sumario_nesta:
                            trechos = _codigo_pela_fileira(
                                trechos, self.tamanho_corpo, protegido)
                        # Texto das tabelas do recorte em andamento: vai
                        # junto dele, sem ser exibido (busca, indice, voz).
                        texto_grupo = []
                        for eh_codigo, bloco in _absorver_fragmentos(trechos, protegido):
                            if eh_codigo:
                                caixa = bloco["bbox"]
                                grupo = caixa if grupo is None else _uniao(grupo, caixa)
                                if bloco.get("texto_da_tabela"):
                                    texto_grupo.append(bloco["texto_da_tabela"])
                                continue
                            if grupo is not None:
                                recorte = self._recortar(pagina, grupo)
                                if recorte is not None:
                                    recorte.texto = "\n".join(texto_grupo)
                                    reconhecidos.append(recorte)
                                grupo, texto_grupo = None, []
                            reconhecidos.extend(self._blocos_do_bloco(bloco, altura))
                        if grupo is not None:
                            recorte = self._recortar(pagina, grupo)
                            if recorte is not None:
                                recorte.texto = "\n".join(texto_grupo)
                                reconhecidos.append(recorte)
                        # O OCR parte o paragrafo em blocos ("...o nivel" |
                        # "desempilhado passa a ser..."): junta de volta.
                        unidos = []
                        for item in reconhecidos:
                            anterior = unidos[-1] if unidos else None
                            if (self.escaneado_com_texto and not self._sumario_nesta
                                    and self._emendar_titulo(anterior, item)):
                                continue
                            # Titulo de secao que e o proprio termo ("dict", em
                            # negrito) e o paragrafo que comeca por ele ("dict
                            # provavelmente e a estrutura..."): o OCR nao ve o
                            # negrito, e os dois saiam emendados -- "dict dict
                            # provavelmente". A palavra repetida e a prova.
                            if (self.escaneado_com_texto and anterior is not None
                                    and anterior.tipo == "paragrafo" and item.tipo == "paragrafo"
                                    and anterior.texto and item.texto
                                    and not self._sumario_nesta):
                                termo = anterior.texto.strip()
                                if (3 <= len(termo) <= 40 and len(termo.split()) <= 3
                                        and termo[-1].isalnum()
                                        and item.texto.lstrip().startswith(termo + " ")
                                        and len(item.texto) >= len(termo) + 40):
                                    anterior.tipo, anterior.nivel = "titulo", 3
                                    unidos.append(item)
                                    continue
                            if (anterior is not None
                                    and anterior.tipo in ("paragrafo", "legenda")
                                    and item.tipo == "paragrafo" and anterior.texto
                                    and item.texto and not self._sumario_nesta
                                    and _frase_interrompida(anterior.texto, item.texto)):
                                antes = anterior.texto.rstrip()
                                depois = item.texto.lstrip()
                                # A palavra partida no fim do bloco ("materi-"
                                # | "alizada") volta inteira: com o espaco no
                                # meio sobrava "materi- alizada".
                                if (anterior.hifen_final and antes.endswith("-")
                                        and depois[:1].islower()):
                                    if not self._hifen_pertence(antes[:-1], depois):
                                        antes = antes[:-1]
                                    anterior.texto = antes + depois
                                else:
                                    anterior.texto = antes + " " + depois
                                anterior.hifen_final = item.hifen_final
                                continue
                            unidos.append(item)
                        reconhecidos = unidos
                        texto = "\n\n".join(b.texto for b in reconhecidos
                                            if b.texto and b.tipo != "imagem")
                        # Pouco texto ou letras soltas: foto, ilustracao ou
                        # quadrinho -- a imagem original e mais fiel.
                        if len(texto) < _MIN_CHARS_PAGINA or not ocr.parece_texto(texto):
                            reconhecidos = []
                except Exception:
                    reconhecidos = []
                if reconhecidos:
                    # No livro escaneado inteiro o aviso a cada pagina poluia o
                    # texto corrido: ali ele aparece so na primeira pagina.
                    if not self.escaneado_com_texto or numero == 0:
                        resultado.blocos.append(Bloco(
                            "aviso", "Texto reconhecido por OCR — pode conter erros."))
                    resultado.blocos.extend(reconhecidos)
                    resultado.texto_puro = texto
                    resultado.palavras = len(texto.split())
                    return resultado
            # No livro nativo a capa e so a capa: o aviso de "pagina sem
            # texto" em cima de cada ilustracao de abertura era ruido.
            if not self.texto_nativo:
                resultado.blocos.append(Bloco(
                    "aviso",
                    "Página sem texto selecionável (imagem ou digitalização). Exibindo o original."
                ))
            imagem = self._renderizar_pagina(pagina)
            if imagem:
                resultado.blocos.append(imagem)
            return resultado

        self._medir_coluna(blocos_texto)
        self._sumario_nesta = self._pagina_de_sumario(
            numero, [_texto_da_linha(l) for b in blocos_texto for l in b.get("lines", [])])
        self._largura_da_pagina = largura
        self._pagina_tem_versos = False
        if not self.camada_ocr and self._de_epub():
            # A pagina tem versos? (Vale para a estrofe de duas linhas que a
            # virada de pagina deixou no alto dela.)
            for bloco in blocos_texto:
                brutas = [l for l in bloco.get("lines", [])
                          if l.get("bbox") and _texto_da_linha(l).strip()]
                if len(brutas) < 3:
                    continue
                if self._versos_de_epub([
                        {"texto": _texto_da_linha(l), "x0": l["bbox"][0], "x1": l["bbox"][2],
                         "y0": l["bbox"][1], "y1": l["bbox"][3],
                         "mono": 0.0, "negrito": 0.0, "tamanho": self.tamanho_corpo}
                        for l in brutas]):
                    self._pagina_tem_versos = True
                    break

        # As figuras entram na fila JUNTO com o texto e sao ordenadas pela
        # mesma geometria -- e o que faz a ilustracao cair onde o autor a
        # colocou, em vez de num amontoado no rodape da pagina.
        # Tabela de verdade (com grade) entra como recorte da pagina: as
        # celulas, lidas como texto corrido, viravam frases embaralhadas.
        # Livro escaneado com camada de OCR: codigo, tabela e tela de programa
        # entram como recorte da foto da pagina (ver `_recortes_do_escaneado`).
        figuras_do_ocr, codigo_do_ocr = [], []
        if (self.camada_ocr and not self._sumario_nesta
                and not self._duas_colunas(blocos_texto, largura)):
            figuras_do_ocr, codigo_do_ocr = self._recortes_do_escaneado(
                pagina, blocos_texto, blocos_imagem)
            if figuras_do_ocr:
                blocos_texto = _sem_as_linhas(blocos_texto, {
                    id(l) for f in figuras_do_ocr for b in f["consumidos"] for l in b["lines"]})
        blocos_antes_das_tabelas = blocos_texto
        tabelas = self._tabelas_da_pagina(pagina, blocos_texto)
        tabelas += [caixa for caixa in self._tabelas_sem_grade(blocos_texto)
                    if not any(_dentro(caixa, outra, 0.5) for outra in tabelas)]
        if codigo_do_ocr:
            tabelas = [caixa for caixa in tabelas
                       if not any(_area_comum(caixa, outra) > 0 for outra in codigo_do_ocr)]
            tabelas += codigo_do_ocr
        # Formula em destaque e quadro de algoritmo: tambem como recorte.
        formulas = [caixa for caixa in caixas_de_formula
                    if not any(_dentro(caixa, outra, 0.5) for outra in tabelas)]
        tabelas += formulas
        if tabelas:
            blocos_texto = _sem_o_texto_das_tabelas(blocos_texto, tabelas)
        figuras = self._figuras_da_pagina(pagina, blocos_imagem, blocos_texto,
                                          largura, altura, previas=figuras_do_ocr,
                                          recortes=tabelas if self.camada_ocr else ())
        if tabelas:
            # O desenho da grade nao e tambem uma figura.
            figuras = [f for f in figuras
                       if not any(_dentro(f["bbox"], caixa, 0.5) for caixa in tabelas)]
        engolidos = set()
        for figura in figuras:
            engolidos.update(id(b) for b in figura["consumidos"])

        fila = [(b["bbox"], ("texto", b)) for b in blocos_texto
                if id(b) not in engolidos]
        fila += [(f["bbox"], ("figura", f)) for f in figuras]
        fila += [(caixa, ("tabela", caixa)) for caixa in tabelas]

        duas_colunas = self._duas_colunas(blocos_texto, largura)
        paragrafos = []
        ordenados = self._unir_linhas_soltas(
            list(self._ordenar_leitura(fila, largura, duas_colunas)))
        for _caixa, (especie, item) in ordenados:
            if especie == "figura":
                figura = self._rasterizar(pagina, item["bbox"])
                if figura is not None:
                    # As palavras escritas DENTRO do desenho saem do fluxo mas
                    # nao somem: vao como texto da figura (nao e exibido,
                    # serve a busca e a voz). No escaneado, so quando o que o
                    # OCR leu ali dentro sao palavras (o quadro de exemplo
                    # com perguntas e respostas), nao o ruido de uma foto.
                    if item.get("rotulos") or (item["consumidos"] and (
                            not self.camada_ocr or _ocr_legivel(item["consumidos"]))):
                        figura.texto = _texto_das_linhas(
                            [l for b in item["consumidos"] for l in b.get("lines", [])])
                    paragrafos.append(figura)
                continue
            if especie == "tabela":
                recorte = self._recortar(pagina, item)
                if recorte is not None:
                    # O texto da tabela vai junto do recorte (nao e exibido:
                    # serve a busca, ao indice e a leitura em voz alta).
                    recorte.texto = _texto_da_caixa(
                        blocos_brutos if caixas_de_formula else blocos_antes_das_tabelas, item)
                    if item in formulas:
                        recorte.texto = recorte.texto.replace(" | ", " ")
                    paragrafos.append(recorte)
                continue

            bloco = item
            # Texto que veio corrompido da fonte nao tem conserto confiavel:
            # em vez de exibir simbolos aleatorios, recortamos a area original
            # da pagina e mostramos como o livro realmente e.
            bruto = " ".join(_texto_da_linha(l) for l in bloco.get("lines", []))
            # Bloco curto (tipicamente um titulo) vira imagem inteira. Num
            # bloco longo, virar imagem destruiria o refluxo do paragrafo --
            # ali as palavras corrompidas apenas somem.
            if self.texto_ilegivel(bruto) and len(bruto) <= _MAX_CHARS_RECORTE:
                recorte = self._recortar(pagina, bloco["bbox"])
                if recorte is not None:
                    paragrafos.append(recorte)
                    continue
            novos = self._blocos_do_bloco(bloco, altura)
            # O texto ao lado do icone e a nota do quadro: sai destacado.
            if icones and any(
                    bloco["bbox"][1] <= (c[1] + c[3]) / 2 <= bloco["bbox"][3]
                    and -4 <= bloco["bbox"][0] - c[2] <= 90 for c in icones):
                for novo in novos:
                    if novo.tipo == "paragrafo":
                        novo.tipo = "citacao"
            paragrafos.extend(novos)

        _marcar_legendas(paragrafos)
        if self.camada_ocr:
            _unificar_citacoes(paragrafos)
        paragrafos = _limpar_numeracao_de_codigo(
            paragrafos, getattr(self, "listagens_numeradas", False))
        paragrafos = _unir_codigo_em_letra_menor(paragrafos)
        if self.corpo_negrito or self.codigo_por_conteudo:
            self._pagina_em_estrutura = numero
            paragrafos = self._estrutura_por_conteudo(paragrafos)
        paragrafos = _levar_figuras_as_legendas(paragrafos)
        if not self.camada_ocr:
            paragrafos = _abrir_capitulos(paragrafos)
            for bloco in paragrafos:
                if bloco.tipo in ("paragrafo", "lista", "citacao", "nota") and bloco.texto:
                    bloco.texto = _colar_endereco(bloco.texto)
        resultado.blocos = paragrafos
        resultado.texto_puro = "\n\n".join(b.texto for b in paragrafos if b.texto)
        resultado.palavras = len(resultado.texto_puro.split())
        return resultado

    def _formulas_da_pagina(self, pagina, blocos_texto) -> list:
        """Caixas das formulas em destaque e dos quadros de algoritmo."""
        caixas = []
        if any(_RE_LEGENDA_DE_ALGORITMO.match(_texto_da_linha(l).strip())
               for b in blocos_texto for l in b.get("lines", [])):
            try:
                desenhos = _desenhos_da_pagina(pagina)
            except Exception:
                desenhos = []
            if len(desenhos) <= _MAX_TRACOS:
                reguas = [tuple(d["rect"]) for d in desenhos if d.get("rect") is not None
                          and d["rect"].width > 60 and d["rect"].height < 3]
                caixas = _caixas_de_algoritmo(blocos_texto, reguas)
        resto = _sem_o_texto_das_tabelas(blocos_texto, caixas) if caixas else blocos_texto
        caixas += _caixas_de_formula(resto, self.tamanho_corpo)
        return caixas

    # ------------------------------------------------------------- tabelas
    def _tabelas_da_pagina(self, pagina, blocos_texto) -> list:
        """Caixas (x0, y0, x1, y1) das tabelas com grade desta pagina.

        So procura em pagina com reguas horizontais (o localizador de tabelas
        do MuPDF custa dezenas de ms; a maioria das paginas nao tem regua
        nenhuma). E so aceita o que e tabela mesmo: a caixa de codigo com
        borda tambem "tem grade" -- uma coluna de numeros de linha e outra
        com o codigo --, e viraria imagem, perdendo busca, grifo e realce.
        """
        try:
            desenhos = _desenhos_da_pagina(pagina)
        except Exception:
            return []
        if not desenhos or len(desenhos) > _MAX_TRACOS:
            return []
        reguas = sum(1 for d in desenhos if d.get("rect") is not None
                     and d["rect"].width > 60 and d["rect"].height < 3)
        if reguas < 3:
            return []
        try:
            achadas = pagina.find_tables().tables
        except Exception:
            return []
        caixas = []
        for tabela in achadas:
            try:
                if tabela.col_count < 2:
                    continue
                linhas = tabela.extract()
                caixa = tuple(float(v) for v in tabela.bbox)
            except Exception:
                continue
            if _celulas_formam_tabela(linhas) and not self._texto_e_codigo(blocos_texto, caixa):
                caixas.append(caixa)
        continuacao = _tabela_que_vem_de_cima(desenhos, pagina.rect.height)
        if continuacao is not None and not self._texto_e_codigo(blocos_texto, continuacao):
            # O pedaco que o localizador achou (sem a primeira fileira) e a
            # mesma tabela: fica uma caixa so.
            for caixa in [c for c in caixas if c[1] < continuacao[3] and c[3] > continuacao[1]
                          and c[0] < continuacao[2] and c[2] > continuacao[0]]:
                caixas.remove(caixa)
                continuacao = (min(caixa[0], continuacao[0]), min(caixa[1], continuacao[1]),
                               max(caixa[2], continuacao[2]), max(caixa[3], continuacao[3]))
            caixas.append(continuacao)
        return caixas

    def _tabelas_sem_grade(self, blocos_texto) -> list:
        """Caixas das tabelas SEM grade: so texto alinhado em colunas.

        O livro convertido de EPUB perde as reguas da tabela; as celulas
        saiam como frases embaralhadas ("== Igual. Retorna... != Diferente.
        Retorna...") e a primeira linha grudava na legenda. Para nao tomar
        texto comum por tabela, exige tres provas juntas:
          * a legenda "Tabela 3.1 – ..." (ou "Quadro") logo acima;
          * todas as linhas dali para baixo em letra menor que a do texto;
          * pelo menos uma linha com duas celulas lado a lado (um vao largo
            entre dois pedacos na mesma altura).
        A tabela acaba onde volta a letra do texto ou abre um respiro.
        """
        if self.camada_ocr or self.escaneado_com_texto or self.corpo_negrito:
            return []
        corpo = self.tamanho_corpo
        ordenados = sorted((b for b in blocos_texto if b.get("lines")),
                           key=lambda b: (b["bbox"][1], b["bbox"][0]))
        caixas = []
        for indice, bloco in enumerate(ordenados):
            linhas = [l for l in bloco["lines"] if _texto_da_linha(l).strip()]
            if not linhas or len(linhas) > 3 or not _RE_LEGENDA_DE_TABELA.match(
                    _texto_da_linha(linhas[0])):
                continue
            fim = bloco["bbox"][3]
            pedacos = []
            for seguinte in ordenados[indice + 1:]:
                do_bloco = [l for l in seguinte["lines"]
                            if l.get("bbox") and _texto_da_linha(l).strip()]
                if not do_bloco:
                    continue
                if (seguinte["bbox"][1] < bloco["bbox"][3] - corpo * 0.5
                        or seguinte["bbox"][1] - fim > corpo * 1.5
                        or _RE_LEGENDA_FORTE.match(_texto_da_linha(do_bloco[0]))
                        or any(_metricas_da_linha(l)[0] > corpo * 0.88 for l in do_bloco)):
                    break
                pedacos.extend(do_bloco)
                fim = max(fim, seguinte["bbox"][3])
            if len(pedacos) < 2:
                continue
            # Duas celulas na mesma altura, separadas por um vao.
            lado_a_lado = 0
            for a in pedacos:
                for b in pedacos:
                    altura = min(a["bbox"][3] - a["bbox"][1], b["bbox"][3] - b["bbox"][1])
                    comum = min(a["bbox"][3], b["bbox"][3]) - max(a["bbox"][1], b["bbox"][1])
                    if (altura > 0 and comum >= altura * 0.6
                            and b["bbox"][0] - a["bbox"][2] >= corpo * 1.2):
                        lado_a_lado += 1
            alturas = {round(l["bbox"][1]) for l in pedacos}
            # Tabela estreita ("p | !p", "V | F"): as celulas cabem numa
            # linha so do extrator, sem vao -- mas toda linha e curtinha.
            curtas = all(len(_texto_da_linha(l).strip()) <= 30 for l in pedacos)
            if len(alturas) < 2 or not (lado_a_lado or curtas):
                continue
            caixas.append((min(l["bbox"][0] for l in pedacos), bloco["bbox"][3] + 0.5,
                           max(l["bbox"][2] for l in pedacos), fim))
        return caixas

    @staticmethod
    def _texto_e_codigo(blocos_texto, caixa) -> bool:
        """O texto dentro da caixa e quase todo em fonte de maquina?"""
        mono = total = 0
        for bloco in blocos_texto:
            for linha in bloco.get("lines", []):
                if not _centro_dentro(linha.get("bbox"), caixa):
                    continue
                for span in linha.get("spans", []):
                    tamanho = len(span.get("text", "").strip())
                    total += tamanho
                    if _eh_mono(span):
                        mono += tamanho
        return total > 0 and mono / total > 0.7

    # --------------------------------------------- estrutura pelo conteudo
    def _titulo_pelo_cabecalho(self, numero_secao, comeco):
        """Titulo da secao `numero_secao` ("3.6"), sabendo que o paragrafo
        seguinte (`comeco`) abre com ele. Vem do cabecalho corrido das
        paginas da secao: "3.6. Descubra quantos dias... Casa do Codigo".
        O titulo e o trecho que o cabecalho e o paragrafo tem em comum."""
        padrao = re.compile(r"^\s*" + re.escape(numero_secao) + r"\.\s+(\S.{2,140})$",
                            re.MULTILINE)
        atual = getattr(self, "_pagina_em_estrutura", None)
        if atual is None:
            return ""
        for numero in range(atual, min(len(self.doc), atual + 4)):
            try:
                bruto = _limpar(self.doc.load_page(numero).get_text())
            except Exception:
                continue
            for achado in padrao.finditer(bruto):
                cabecalho = achado.group(1).strip()
                comum = 0
                while (comum < min(len(cabecalho), len(comeco))
                       and cabecalho[comum] == comeco[comum]):
                    comum += 1
                # Recua ate o fim de uma palavra inteira nos dois textos.
                while comum and not ((comum == len(cabecalho) or cabecalho[comum] == " ")
                                     and (comum == len(comeco) or comeco[comum] == " ")):
                    comum -= 1
                nome = cabecalho[:comum].strip()
                if len(nome) >= 8 and len(cabecalho[comum:].split()) <= 4:
                    return nome
        return ""

    def _titulos_do_sumario(self) -> dict:
        """{"3.4": "Trabalhe com dados capturados..."} do sumario impresso.

        Segunda fonte do titulo de uma secao, para o livro cujo cabecalho
        corrido traz o capitulo e nao a secao. Lido uma vez, das primeiras
        paginas (e onde o sumario fica).
        """
        mapa = getattr(self, "_titulos_sumario", None)
        if mapa is None:
            mapa = {}
            self._paginas_de_sumario = set()
            for numero in range(min(len(self.doc), 24)):
                try:
                    bruto = _limpar(self.doc.load_page(numero).get_text())
                except Exception:
                    continue
                itens = 0
                for achado in _RE_ITEM_DE_SUMARIO.finditer(bruto):
                    itens += 1
                    nome = _RE_PONTILHADO_FINAL.sub("", achado.group(2)).strip()
                    if len(nome) >= 8:
                        mapa.setdefault(achado.group(1), nome)
                if itens >= 3:
                    self._paginas_de_sumario.add(numero)
            self._titulos_sumario = mapa
        return mapa

    def _no_sumario_impresso(self) -> bool:
        """A pagina em montagem e do proprio sumario impresso? Ali "3.5" +
        titulo e uma linha do sumario, nao a abertura de uma secao."""
        self._titulos_do_sumario()
        atual = getattr(self, "_pagina_em_estrutura", None)
        if atual in self._paginas_de_sumario:
            return True
        # Sumario sem o numero da pagina em cada entrada (o conversor os
        # perdeu): reconhecido pela forma da pagina.
        return isinstance(atual, int) and self._pagina_de_sumario(atual)

    def _titulo_pelo_sumario(self, numero_secao, comeco):
        """Titulo da secao segundo o sumario impresso, se o paragrafo
        seguinte (`comeco`) abre mesmo com ele."""
        nome = self._titulos_do_sumario().get(numero_secao.rstrip("."))
        if self._no_sumario_impresso():
            return ""
        if nome and comeco.startswith(nome) and (
                len(comeco) == len(nome) or comeco[len(nome)] == " "):
            return nome
        return ""

    def _tirar_titulo_da_pagina_anterior(self, blocos):
        """A pagina anterior acabou no numero de uma secao ("4.3") e o titulo
        dela abre esta: o titulo ja saiu la, completo, e aqui sobra so o
        paragrafo."""
        atual = getattr(self, "_pagina_em_estrutura", None)
        primeiro = next((b for b in blocos[:2] if b.tipo == "paragrafo" and b.texto), None)
        if not atual or primeiro is None:
            return
        comeco = primeiro.texto.lstrip()
        candidatos = [(numero, nome) for numero, nome in self._titulos_do_sumario().items()
                      if comeco.startswith(nome + " ")]
        if not candidatos:
            return
        try:
            anterior = _limpar(self.doc.load_page(atual - 1).get_text())
        except Exception:
            return
        ultimas = [l.strip().rstrip(".") for l in anterior.splitlines() if l.strip()][-8:]
        for numero, nome in candidatos:
            if numero in ultimas:
                primeiro.texto = comeco[len(nome):].lstrip()
                return

    def _costurar_sumario(self, blocos):
        """Entrada do sumario partida pela virada de pagina: o numero da
        secao ("2.1") ficou na ultima linha de uma pagina e o titulo abre a
        seguinte. O numero sai do fim da primeira e volta para a frente do
        titulo, na segunda."""
        atual = getattr(self, "_pagina_em_estrutura", None)
        if not isinstance(atual, int) or not blocos or not self._no_sumario_impresso():
            return
        ultimo = blocos[-1]
        if (ultimo.tipo == "paragrafo" and _RE_NUM_SECAO.match((ultimo.texto or "").strip())
                and self._pagina_de_sumario(atual + 1)):
            del blocos[-1]
        primeiro = blocos[0] if blocos else None
        if (primeiro is None or primeiro.tipo != "paragrafo" or not primeiro.texto
                or not primeiro.texto[:1].isalpha() or not self._pagina_de_sumario(atual - 1)):
            return
        anteriores = self._linhas_de_texto(atual - 1)
        if anteriores and _RE_NUM_SECAO.match(anteriores[-1]):
            primeiro.texto = anteriores[-1].rstrip(".") + " " + primeiro.texto.strip()

    # ------------------------------------------------- paginas de sumario
    def _medir_coluna(self, blocos_texto):
        """Guarda (margem esquerda, margem direita) do texto da pagina.

        E a referencia para "linha curta": dentro de um bloco so de versos
        ou de entradas de sumario, a linha mais larga do proprio bloco nao
        diz onde a coluna acaba."""
        caixas = [l["bbox"] for b in blocos_texto for l in b.get("lines", [])
                  if l.get("bbox") and _texto_da_linha(l).strip()]
        if caixas:
            self._coluna_pagina = (min(c[0] for c in caixas), max(c[2] for c in caixas))
        else:
            self._coluna_pagina = None
        # Quantas linhas comecam em cada margem esquerda (de 2 em 2 pontos):
        # os niveis de recuo de um sumario.
        self._margens_pagina = Counter(round(c[0] / 2) for c in caixas)
        # Sumario em que quase toda entrada abre com o numero da secao.
        textos = [_texto_da_linha(l).strip() for b in blocos_texto for l in b.get("lines", [])]
        textos = [t for t in textos if t]
        # (Ou com o rotulo do capitulo: "CAPITULO 156: MELISSA, QUE TEM UMA
        # VISAO DE LONGO" | "PRAZO" -- a linha sem rotulo e o resto do titulo.)
        self._sumario_numerado = bool(textos) and sum(
            1 for t in textos if _RE_INICIO_SECAO.match(t) or _RE_ROTULO_CAPITULO_NUM.match(t)
        ) >= len(textos) * 0.6

    def _linhas_de_texto(self, numero) -> list:
        """Linhas de texto da pagina `numero`, como o extrator as entrega
        (ou o OCR, na pagina sem texto de um livro escaneado)."""
        try:
            pagina = self.doc.load_page(numero)
            linhas = [l.strip() for l in pagina.get_text().splitlines() if l.strip()]
        except Exception:
            return []
        if (self.escaneado_com_texto and self.ocr_ativo
                and sum(map(len, linhas)) < _MIN_CHARS_PAGINA):
            try:
                from services import ocr
                if ocr.disponivel():
                    linhas = [_texto_da_linha(l).strip()
                              for b in ocr.blocos_da_pagina(pagina, self.tamanho_corpo)
                              for l in b.get("lines", [])]
            except Exception:
                return []
        return linhas

    def _pagina_de_sumario(self, numero, textos=None) -> bool:
        """A pagina `numero` e do sumario impresso (ou de um indice)?

        Precisa ter a FORMA de sumario (ver `_forma_de_sumario`) e mais uma
        prova: o rotulo "Sumario" no alto, o pontilhado que liga titulo e
        pagina, ou vir logo depois de outra pagina de sumario. Sem a segunda
        prova, um poema ou uma lista de nomes passariam por sumario.
        """
        memoria = self.__dict__.setdefault("_memo_sumario", {})
        pendentes, resultado = [], False
        atual = numero
        # Volta pagina a pagina enquanto a forma for de sumario, ate achar
        # uma que prove (ou negue). O limite evita percorrer um livro de
        # poesia inteiro atras de um rotulo que nao existe.
        while atual >= 0 and len(pendentes) < 40:
            if atual in memoria:
                resultado = memoria[atual]
                break
            linhas = textos if (atual == numero and textos is not None) \
                else self._linhas_de_texto(atual)
            if _forma_de_indice(linhas):
                memoria[atual] = True
                resultado = True
                break
            if not _forma_de_sumario(linhas):
                memoria[atual] = False
                resultado = False
                break
            cheias = [t for t in linhas if (t or "").strip()]
            if (any(_RE_ROTULO_SUMARIO.match(t) for t in cheias[:5])
                    or sum(1 for t in cheias if _RE_PONTILHADO.search(t)) >= 3
                    or _sequencia_de_capitulos(cheias)):
                memoria[atual] = True
                resultado = True
                break
            pendentes.append(atual)
            atual -= 1
        for pendente in pendentes:
            memoria[pendente] = resultado
        return memoria.get(numero, False)

    def _continua_entrada(self, anterior, linha, coluna=None, margens=None) -> bool:
        """Numa pagina de sumario, `linha` continua a entrada de `anterior`?

        Cada linha e uma entrada, menos quando o titulo nao coube: a linha de
        cima vai ate a margem direita sem numero de pagina e a de baixo vem
        em minuscula ou num recuo so dela ("...integrado (IDEs) e editores
        de" | "texto"). Recuo que outras linhas da pagina tambem usam e o
        nivel das subsecoes, nao continuacao. O pontilhado ou o numero da
        pagina sozinhos na linha de baixo tambem sao da entrada de cima.
        """
        texto_a = anterior["texto"].strip()
        texto_b = linha["texto"].strip()
        # Indice remissivo: a lista de paginas nao coube na linha ("canvas
        # (HTML tag), 293, 340, 344," | "353, 354, 359, 419").
        if texto_a.endswith(",") and re.match(r"\d{1,4}\b", texto_b):
            return True
        # ...e a entrada que ja terminou na pagina ("checkbox, 325, 418")
        # esta fechada, mesmo com a de baixo em minuscula.
        if "," in texto_a and _RE_ENTRADA_DE_INDICE.match(texto_a):
            return False
        # Rotulo ("Sumario"), entrada ja fechada pelo numero da pagina, ou o
        # proprio numero da pagina: o que vem depois e outra coisa.
        if (_RE_ROTULO_SUMARIO.match(texto_a) or _RE_FIM_PAGINA_SUMARIO.search(texto_a)
                or (_RE_SO_PONTILHADO.match(texto_a) and any(c.isdigit() for c in texto_a))):
            return False
        if _RE_SO_PONTILHADO.match(texto_b):
            return not _RE_NUM_SECAO.match(texto_a)
        if _RE_ENTRADA_NOVA.match(texto_b):
            return False
        coluna = coluna or self._coluna_pagina
        if not coluna:
            return False
        largura = max(1.0, coluna[1] - coluna[0])
        if anterior["x1"] < coluna[1] - largura * 0.12:
            return False
        if texto_b[:1].islower():
            return True
        # A linha de cima encheu a largura sem pontilhado e a de baixo traz o
        # pontilhado ou a pagina ("...use o console do" | "Chrome . . . 13").
        if (not _RE_PONTILHADO.search(texto_a)
                and (_RE_PONTILHADO.search(texto_b) or _RE_FIM_PAGINA_SUMARIO.search(texto_b))):
            return True
        # Sumario todo numerado: depois de "2.6.1 Uso de rotinas de
        # tratamento de eventos", a linha sem numero ("HTML") e o resto dela.
        if (getattr(self, "_sumario_numerado", False) and margens is None
                and _RE_ENTRADA_NOVA.match(texto_a) and linha["x0"] >= anterior["x0"] - 1):
            return True
        if margens is None:
            margens = getattr(self, "_margens_pagina", None) or {}
        nivel = round(linha["x0"] / 2)
        usado = sum(margens.get(n, 0) for n in (nivel - 1, nivel, nivel + 1))
        return linha["x0"] >= anterior["x0"] + 3 and usado <= 2

    # ------------------------------------------- titulos do livro escaneado
    def _sumario_do_escaneado(self):
        """({"3.4": chave do titulo}, {chave: titulo}) do sumario impresso de
        um livro escaneado, lido pelo OCR.

        O OCR nao entrega negrito nem familia de fonte, e o tamanho que ele
        estima oscila: o titulo de secao saia como paragrafo comum, colado
        na frase seguinte ("3.4 Conclusao De posse agora..."). O sumario
        impresso diz, sem depender de tipografia, quais linhas do livro sao
        titulos -- os numerados e os sem numero (subsecoes).
        """
        pronto = getattr(self, "_sumario_escaneado", None)
        if pronto is not None:
            return pronto
        numeradas, nomes = {}, {}
        self._sumario_escaneado = (numeradas, nomes)
        if not (self.escaneado_com_texto and self.ocr_ativo):
            return self._sumario_escaneado
        total = len(self.doc)
        primeira = next((n for n in range(min(total, 10)) if self._pagina_de_sumario(n)), None)
        if primeira is None:
            return self._sumario_escaneado
        try:
            from services import ocr
            numero = primeira
            while numero < min(total, primeira + 30) and self._pagina_de_sumario(numero):
                pagina = self.doc.load_page(numero)
                altura = pagina.rect.height or 1
                linhas = [{"texto": _texto_da_linha(l), "x0": l["bbox"][0], "x1": l["bbox"][2]}
                          for b in ocr.blocos_da_pagina(pagina, self.tamanho_corpo)
                          for l in b.get("lines", [])
                          if _texto_da_linha(l).strip()
                          and altura * 0.10 <= l["bbox"][3] and l["bbox"][1] <= altura * 0.92]
                coluna = ((min(l["x0"] for l in linhas),
                           max(l["x1"] for l in linhas)) if linhas else None)
                margens = Counter(round(l["x0"] / 2) for l in linhas)
                entradas = []
                for indice, linha in enumerate(linhas):
                    if (indice and entradas and self._continua_entrada(
                            linhas[indice - 1], linha, coluna, margens)):
                        entradas[-1] += " " + linha["texto"].strip()
                    else:
                        entradas.append(linha["texto"].strip())
                for entrada in entradas:
                    entrada = _entrada_sem_pagina(_limpar(entrada))
                    if (not entrada or _RE_ROTULO_SUMARIO.match(entrada)
                            or re.match(r"(?i)(?:cap[ií]tulo|parte|ap[eê]ndice)\s", entrada)):
                        continue
                    achado = _RE_SECAO_COM_NOME.match(entrada)
                    chave = _chave_de_titulo(achado.group(2) if achado else entrada)
                    if len(chave) < 4 or not any(c.isalpha() for c in chave):
                        continue
                    if achado:
                        numeradas.setdefault(achado.group(1), chave)
                    else:
                        nomes.setdefault(chave, entrada)
                numero += 1
        except Exception as erro:
            print(f"[Reflow] Sumario do livro escaneado falhou: {erro}")
        return self._sumario_escaneado

    def _nome_no_sumario(self, chave) -> bool:
        """`chave` e o nome de uma subsecao (sem numero) do sumario?"""
        nomes = self._sumario_do_escaneado()[1]
        if chave in nomes:
            return True
        # Nome curto so vale igual: com uma letra de folga, "Lista" e "Vista"
        # seriam o mesmo titulo.
        return len(chave) >= 10 and any(_titulos_parecidos(chave, nome) for nome in nomes)

    def _titulo_conhecido(self, texto) -> bool:
        """A linha reconhecida e um titulo de secao, pelo sumario do livro
        ou pela forma ("3.4 Conclusao")? Usado para ela nao ir parar dentro
        do recorte de uma listagem vizinha."""
        texto = _limpar(texto or "")
        if not (4 <= len(texto) <= 110) or texto.endswith((".", ",", ";")):
            return False
        numeradas, _nomes = self._sumario_do_escaneado()
        achado = _RE_TITULO_NUMERADO.match(texto)
        if achado:
            chave = _chave_de_titulo(achado.group(2))
            esperado = numeradas.get(achado.group(1))
            if esperado:
                return _titulos_parecidos(chave, esperado) or (
                    len(chave) >= 12 and esperado.startswith(chave))
            # Sem sumario: numero de secao + palavra de verdade ("8.4
            # Conclusao"), nao a linha de uma tabela ("0.75 d").
            return (not numeradas and int(achado.group(1).split(".")[0]) >= 1
                    and bool(re.match(r"[A-ZÀ-Ý][a-zà-ÿ]{3,}", achado.group(2))))
        return texto[:1].isupper() and self._nome_no_sumario(_chave_de_titulo(texto))

    def _marcar_titulos_do_escaneado(self, linhas):
        """Marca, nas linhas de um bloco reconhecido, as que sao titulo.

        linha["titulo_ocr"] = nivel na primeira linha do titulo e
        linha["titulo_cont"] = True na segunda (titulo que quebrou). Tres
        provas, da mais firme para a mais fraca:
          * numero + nome iguais aos do sumario impresso ("3.4 Conclusao");
          * numero de secao em letra maior que a do texto;
          * linha isolada cujo texto e o nome de uma subsecao do sumario.
        """
        numeradas, nomes = self._sumario_do_escaneado()
        corpo = self.tamanho_corpo
        coluna = self._coluna_pagina
        indice = 0
        while indice < len(linhas):
            linha = linhas[indice]
            texto = _limpar(linha["texto"])
            anterior = linhas[indice - 1] if indice else None
            seguinte = linhas[indice + 1] if indice + 1 < len(linhas) else None
            texto_seguinte = _limpar(seguinte["texto"]) if seguinte else ""
            nivel = extras = 0
            achado = _RE_TITULO_NUMERADO.match(texto)
            if _RE_NUM_SECAO.match(texto) and seguinte is not None:
                # "3.4" sozinho na linha e o nome na de baixo.
                esperado = numeradas.get(texto.rstrip("."))
                if esperado and _titulos_parecidos(_chave_de_titulo(texto_seguinte), esperado):
                    nivel, extras = 2, 1
            elif achado and len(texto) <= 110 and not texto.endswith((".", ",", ";")):
                chave = _chave_de_titulo(achado.group(2))
                esperado = numeradas.get(achado.group(1))
                maior = linha["tamanho"] >= corpo * 1.15
                if esperado and _titulos_parecidos(chave, esperado):
                    nivel = 2
                elif (esperado and seguinte is not None and _titulos_parecidos(
                        chave + " " + _chave_de_titulo(texto_seguinte), esperado)):
                    nivel, extras = 2, 1
                elif esperado and len(chave) >= 12 and esperado.startswith(chave):
                    nivel = 2           # o resto do titulo ficou na outra pagina
                elif maior:
                    nivel = 2
                    if (seguinte is not None and seguinte["tamanho"] >= corpo * 1.15
                            and len(texto_seguinte) <= 70
                            and not _RE_TITULO_NUMERADO.match(texto_seguinte)
                            and _frase_interrompida(texto, texto_seguinte)):
                        extras = 1
            elif (nomes and 4 <= len(texto) <= 90 and texto[:1].isupper()
                    and not texto.endswith((".", ",", ";", ":"))):
                isolada = ((anterior is None or anterior.get("titulo_ocr")
                            or anterior.get("titulo_cont")
                            or anterior["texto"].rstrip().endswith((".", "!", "?", ":")))
                           and not texto_seguinte[:1].islower())
                curta = (coluna is None or linha["x1"] < coluna[1]
                         - max(1.0, coluna[1] - coluna[0]) * 0.10)
                if isolada and curta and self._nome_no_sumario(_chave_de_titulo(texto)):
                    nivel = 3
            if nivel:
                linha["titulo_ocr"] = nivel
                for extra in range(1, extras + 1):
                    linhas[indice + extra]["titulo_cont"] = True
            indice += 1 + extras

    def _emendar_titulo(self, anterior, item) -> bool:
        """Junta em `anterior` o bloco `item` quando os dois sao o MESMO
        titulo que o OCR entregou em pedacos; devolve True se juntou.

          * titulo de capitulo em duas linhas ("Estruturas de dados
            embutidas," | "funcoes e arquivos");
          * numero da secao num bloco e o nome no seguinte ("3.4" |
            "Conclusao"), conferido no sumario impresso.
        """
        if anterior is None or not anterior.texto or not item.texto:
            return False
        if (anterior.tipo == "titulo" and item.tipo == "titulo"
                and anterior.nivel == item.nivel and len(anterior.texto) + len(item.texto) <= 140
                and _frase_interrompida(anterior.texto, item.texto)):
            anterior.texto = anterior.texto.rstrip() + " " + item.texto.lstrip()
            return True
        if (anterior.tipo == "paragrafo" and item.tipo in ("paragrafo", "titulo")
                and _RE_NUM_SECAO.match(anterior.texto.strip())):
            esperado = self._sumario_do_escaneado()[0].get(anterior.texto.strip().rstrip("."))
            if esperado and _titulos_parecidos(_chave_de_titulo(item.texto), esperado):
                anterior.tipo, anterior.nivel = "titulo", 2
                anterior.texto = anterior.texto.strip().rstrip(".") + " " + item.texto.strip()
                return True
        return False

    def _estrutura_por_conteudo(self, blocos):
        """Reconstroi titulos, codigo e palavras de um livro sem estrutura.

        Usado so quando o livro perdeu a diagramacao (corpo todo em negrito,
        codigo sem fonte monoespacada): ai a forma do texto e a unica pista.
          * "1.8" sozinho + frase curta -> titulo de secao;
          * "Capitulo 2" + frase curta -> titulo de capitulo;
          * linhas seguidas que sao codigo -> um bloco de codigo;
          * "pa-renteses" (hifen da quebra de linha do livro original, que
            virou texto) -> "parenteses", quando o livro usa a palavra inteira.
        """
        def curto(bloco):
            return (bloco is not None and bloco.tipo in ("paragrafo", "titulo")
                    and bloco.texto and len(bloco.texto) <= 90
                    and not bloco.texto.rstrip().endswith(".")
                    and not _RE_PONTILHADO.search(bloco.texto))

        def eh_codigo(bloco):
            return (bloco.tipo in ("paragrafo", "titulo", "lista") and bloco.texto
                    and _parece_linha_de_codigo(bloco.texto))

        if self.corpo_negrito:
            self._tirar_titulo_da_pagina_anterior(blocos)
            self._costurar_sumario(blocos)
        # Codigo reconhecido so pelo conteudo, em livro de texto nativo. (No
        # escaneado o codigo ja saiu como recorte da pagina.)
        por_conteudo = self.codigo_por_conteudo and not self.escaneado_com_texto

        saida = []
        i = 0
        while i < len(blocos):
            bloco = blocos[i]
            texto = (bloco.texto or "").strip()
            seguinte = blocos[i + 1] if i + 1 < len(blocos) else None
            # Cabecalho corrido ANTES de qualquer leitura do texto: "1.1.
            # Converse com seu navegador Casa do Codigo" tem cara de titulo
            # numerado, e virava um -- repetido a cada pagina da secao.
            sem_cabecalho = False
            if (self.corpo_negrito and self.recorrentes_corpo and texto
                    and bloco.tipo in ("paragrafo", "titulo")):
                limpo = self._tirar_cabecalho_colado(texto)
                if not limpo:
                    i += 1
                    continue
                if limpo != texto:
                    bloco.texto = texto = limpo
                sem_cabecalho = True
            if self.corpo_negrito and bloco.tipo == "paragrafo" and texto:
                # "Sumario Sumario": o cabecalho corrido e o titulo da pagina
                # vieram na mesma linha.
                dobrado = re.match(r"^(\S.{2,40}?)\s+\1$", texto)
                if dobrado and _RE_ROTULO_SUMARIO.match(dobrado.group(1)):
                    bloco.texto = texto = dobrado.group(1)
                # "Capitulo 1 Comece a programar hoje": abertura de capitulo
                # que chegou numa linha so, do tamanho do texto.
                abertura = _RE_CAPITULO_COM_NOME.match(texto)
                if abertura and not self._no_sumario_impresso():
                    saida.append(Bloco("titulo", abertura.group(1) + ": " + abertura.group(2),
                                       nivel=1))
                    i += 1
                    continue
            # Entrada de sumario impresso ("2.2" | "Trabalhe com numeros . . .
            # 18"): numero e titulo voltam para a mesma linha, sem virar
            # titulo de secao no meio do sumario.
            if (self.corpo_negrito and bloco.tipo == "paragrafo" and _RE_NUM_SECAO.match(texto)
                    and seguinte is not None and seguinte.tipo == "paragrafo"
                    and (_RE_PONTILHADO.search(seguinte.texto or "")
                         or self._no_sumario_impresso())):
                seguinte.texto = texto + " " + seguinte.texto.strip()
                i += 1
                continue
            if (self.corpo_negrito and bloco.tipo in ("paragrafo", "titulo")
                    and (_RE_NUM_SECAO.match(texto) or _RE_CAPITULO.match(texto))):
                nivel = 1 if _RE_CAPITULO.match(texto) else 2
                titulo, j = texto.rstrip("."), i + 1
                if curto(seguinte):
                    titulo += (": " if nivel == 1 else " ") + seguinte.texto.strip()
                    j += 1
                    resto = blocos[j] if j < len(blocos) else None
                    if curto(resto) and resto.texto[:1].islower():
                        titulo += " " + resto.texto.strip()
                        j += 1
                elif (nivel == 2 and seguinte is not None and seguinte.tipo == "paragrafo"
                        and seguinte.texto):
                    # O conversor pos o titulo na MESMA linha do paragrafo
                    # ("3.6" | "Descubra quantos dias... O prompt pode..."):
                    # so o cabecalho corrido ("3.6. Descubra quantos dias...
                    # Casa do Codigo") diz onde o titulo acaba.
                    comeco = seguinte.texto.lstrip()
                    nome = (self._titulo_pelo_cabecalho(titulo, comeco)
                            or self._titulo_pelo_sumario(titulo, comeco))
                    if nome and seguinte.texto.lstrip().startswith(nome):
                        titulo += " " + nome
                        seguinte.texto = seguinte.texto.lstrip()[len(nome):].lstrip()
                        if not seguinte.texto:
                            j += 1
                elif nivel == 2 and seguinte is None:
                    # O numero ficou na ultima linha da pagina e o titulo abre
                    # a seguinte: o sumario impresso diz qual e (e a pagina
                    # seguinte o tira do comeco do paragrafo).
                    nome = self._titulos_do_sumario().get(titulo)
                    if nome and not self._no_sumario_impresso():
                        titulo += " " + nome
                saida.append(Bloco("titulo", titulo, nivel=nivel))
                i = j
                continue
            # Resto de uma listagem que o conversor partiu em dois paragrafos
            # ('document.write("' | '"); }'): volta para a caixa de codigo.
            if (por_conteudo and bloco.tipo == "paragrafo" and saida
                    and saida[-1].tipo == "codigo"
                    and _continua_codigo(saida[-1].texto, texto)):
                saida[-1].texto += (texto if _RE_SO_PONTUACAO_CODIGO.match(texto)
                                    else "\n" + texto)
                i += 1
                continue
            # Fim de listagem que comecou na pagina anterior: "} tela.onclick
            # = desenhaCirculo;".
            if (por_conteudo and bloco.tipo == "paragrafo" and texto.startswith("}")
                    and len(texto) <= 160 and texto.endswith((";", "}"))
                    and not _RE_INICIO_DE_PROSA.search(texto)):
                saida.append(Bloco("codigo", _formatar_codigo(texto)))
                i += 1
                continue
            if self.codigo_por_conteudo and eh_codigo(bloco):
                linhas = [texto]
                j = i + 1
                while j < len(blocos) and eh_codigo(blocos[j]):
                    proxima = blocos[j].texto.strip()
                    # '");' sozinho e o fim da linha anterior que o conversor
                    # partiu (o "<br>" dentro da string sumiu).
                    if _RE_SO_PONTUACAO_CODIGO.match(proxima):
                        linhas[-1] += proxima
                    else:
                        linhas.append(proxima)
                    j += 1
                # Uma linha so tambem e codigo quando nao tem como ser frase:
                # so pontuacao ('");' -- o fim da listagem da pagina
                # anterior) ou comando terminado em ponto e virgula.
                if (j - i >= 2 or _RE_PREFIXO_CODIGO.match(texto)
                        or (por_conteudo and bloco.tipo == "paragrafo"
                            and ((_RE_SO_PONTUACAO_CODIGO.match(texto)
                                  and any(c in texto for c in "\")}]"))
                                 or texto.endswith(";")
                                 or (";" in texto and texto.endswith("}"))))):
                    if por_conteudo and len(linhas) == 1:
                        linhas = [_formatar_codigo(linhas[0])]
                    saida.append(Bloco("codigo", "\n".join(linhas)))
                    i = j
                    continue
            if (self.corpo_negrito and bloco.tipo == "paragrafo"
                    and not _RE_PONTILHADO.search(texto)):
                titulo, resto = _separar_titulo_numerado(texto)
                if titulo:
                    saida.append(Bloco("titulo", titulo, nivel=2))
                    if not resto:
                        i += 1
                        continue
                    bloco.texto = resto
            # Legenda achatada dentro do paragrafo ("...e previsivel: Figura
            # 1.6: Resultado das nossas mudancas Nao se preocupe com..."):
            # sai como legenda, entre o que vinha antes e o que vem depois.
            if self.corpo_negrito and bloco.tipo in ("paragrafo", "legenda") and bloco.texto:
                partes = _separar_legenda(bloco.texto)
                if partes and bloco.tipo == "legenda" and not partes[0] and not partes[2]:
                    partes = None           # ja e so a legenda
                if partes:
                    bloco.tipo = "paragrafo"
                    antes, legenda, depois = partes
                    antes = self._tirar_cabecalho_colado(antes) if antes else ""
                    if antes:
                        saida.append(Bloco("paragrafo", self._desfazer_hifen_interno(antes)
                                           if "-" in antes else antes))
                    saida.append(Bloco("legenda", legenda))
                    if not depois:
                        i += 1
                        continue
                    bloco.texto = depois
                    bloco.mono = []
            if self.codigo_por_conteudo and bloco.tipo == "paragrafo" and bloco.texto:
                partes = _separar_codigo_do_texto(bloco.texto)
                if partes:
                    codigo, resto = partes
                    saida.append(Bloco("codigo", _formatar_codigo(codigo)))
                    if not resto:
                        i += 1
                        continue
                    bloco.texto = resto
            if self.corpo_negrito and bloco.tipo in ("paragrafo", "citacao", "lista") \
                    and bloco.texto:
                if not sem_cabecalho:
                    bloco.texto = self._tirar_cabecalho_colado(bloco.texto)
                if not bloco.texto:
                    i += 1
                    continue
                if "-" in bloco.texto:
                    bloco.texto = self._desfazer_hifen_interno(bloco.texto)
            # Codigo grudado no FIM da frase ("...dessa forma: function
            # pulaLinha() {"): a frase fica, o codigo vai para a caixa e o
            # que sobrar depois dele volta a ser examinado.
            if por_conteudo and bloco.tipo == "paragrafo" and bloco.texto:
                partes = _separar_codigo_no_fim(bloco.texto)
                if partes:
                    prosa, codigo, resto = partes
                    saida.append(Bloco("paragrafo", prosa))
                    saida.append(Bloco("codigo", _formatar_codigo(codigo)))
                    if not resto:
                        i += 1
                        continue
                    bloco.texto = resto
                    bloco.mono, bloco.notas = [], []
                    continue
            saida.append(bloco)
            i += 1
        if self.corpo_negrito:
            saida = self._costurar_quebra_de_pagina_original(saida)
        return saida

    def _costurar_quebra_de_pagina_original(self, blocos):
        """Paragrafo que o livro ORIGINAL partiu entre duas paginas.

        O conversor deixou a quebra dentro do texto: a primeira metade acaba
        no hifen ou no numero da pagina antiga ("...emitira uma men-" ou
        "...uma nova idade 79") e, depois do cabecalho (ja descartado), vem a
        segunda, em minuscula ("sagem de erro."). As duas voltam a ser um
        paragrafo so.

        O numero so SAI com prova de que e numero de pagina (ver
        `_numero_de_pagina_antiga`). Sem ela os paragrafos se juntam e o
        numero fica: "quando ele tinha 20" | "anos de idade" nao perde o 20.
        """
        saida = []
        for bloco in blocos:
            anterior = saida[-1] if saida else None
            if (anterior is None or anterior.tipo != "paragrafo" or bloco.tipo != "paragrafo"
                    or not anterior.texto or not bloco.texto):
                saida.append(bloco)
                continue
            # Nenhum paragrafo comeca por virgula: e o resto da frase de cima,
            # que o conversor partiu onde havia uma tag ("...por exemplo," |
            # "," | ", etc). O importante..."). Nada e apagado, so emendado.
            if (bloco.texto.lstrip()[:1] == ","
                    and anterior.texto.rstrip()[-1:] not in ".!?:;"):
                anterior.texto = anterior.texto.rstrip() + " " + bloco.texto.lstrip()
                anterior.mono, anterior.notas = [], []
                continue
            if not bloco.texto.lstrip()[:1].islower():
                saida.append(bloco)
                continue
            antes, depois = anterior.texto.rstrip(), bloco.texto.lstrip()
            com_hifen = re.search(r"([^\W\d_]{2,})-$", antes)
            com_pagina = re.search(r"[^\W\d_][,]?\s+(\d{1,3})$", antes)
            if com_hifen:
                # Mesma decisao de `_desfazer_hifen_interno` para o hifen.
                junto = self._desfazer_hifen_interno(
                    com_hifen.group(1) + "-" + depois.split(" ", 1)[0])
                anterior.texto = antes[:com_hifen.start()] + junto + depois[
                    len(depois.split(" ", 1)[0]):]
            elif com_pagina:
                if self._numero_de_pagina_antiga(int(com_pagina.group(1))):
                    antes = antes[:com_pagina.start(1)].rstrip()
                anterior.texto = antes + " " + depois
            else:
                saida.append(bloco)
                continue
            anterior.mono, anterior.notas = [], []
        return saida

    def _pontas_da_pagina(self, numero):
        """Numeros de folha possiveis da pagina `numero`: o numero sozinho
        na faixa mais alta e na mais baixa da pagina (ver `_faixa_de_folha`)."""
        guardadas = self.__dict__.setdefault("_pontas_de_pagina", {})
        if numero not in guardadas:
            valores = set()
            if 0 <= numero < len(self.doc):
                try:
                    folha = self.doc.load_page(numero)
                    dados = _endireitar(folha.get_text("dict", flags=_FLAGS_SEM_IMAGEM), folha)
                    blocos = [b for b in dados.get("blocks", [])
                              if b.get("type") == 0 and b.get("lines")]
                    blocos = _reatar_linhas_partidas(blocos)
                except Exception:
                    blocos = []
                for em_cima in (True, False):
                    faixa = _faixa_de_folha(blocos, em_cima, self._respiro_da_folha)
                    if faixa:
                        valores.add(faixa[0])
            guardadas[numero] = valores
        return guardadas[numero]

    @property
    def _respiro_da_folha(self):
        return 0.4 if self.camada_ocr else 0.8

    def _tirar_numero_da_folha(self, numero, blocos_texto):
        """Tira o numero da pagina impresso quando ele fica FORA da faixa de
        margem (livro em LaTeX num A4: o numero vem 40 pontos abaixo do
        texto, mas longe da borda do papel) e sobrava como paragrafo "2",
        "3", "4"... no fim de cada pagina. Com ele sai o cabecalho corrido
        que divide a MESMA linha ("3.9. Stack diagrams ........ 23").

        Apagar um numero do livro exige prova, e sao tres juntas:
          * posicao: esta na linha mais alta ou na mais baixa da pagina,
            numa ponta dela, separada do texto por um respiro;
          * forma: so um numero (arabico ou romano);
          * sequencia: a pagina vizinha traz, na ponta dela, o numero
            anterior ou o seguinte (41 aqui, 40 na de tras ou 42 na da
            frente).
        "3" no fim de uma pagina cujas vizinhas nao seguem a conta fica.
        """
        for em_cima in (False, True):
            faixa = _faixa_de_folha(blocos_texto, em_cima, self._respiro_da_folha)
            if not faixa:
                continue
            (especie, impresso), linhas = faixa
            if ((especie, impresso - 1) in self._pontas_da_pagina(numero - 1)
                    or (especie, impresso + 1) in self._pontas_da_pagina(numero + 1)):
                fora = set(id(l) for l in linhas)
                saida = []
                for bloco in blocos_texto:
                    ficam = [l for l in bloco.get("lines", []) if id(l) not in fora]
                    if len(ficam) == len(bloco.get("lines", [])):
                        saida.append(bloco)
                    elif ficam:
                        novo = dict(bloco, lines=ficam)
                        novo["bbox"] = (min(l["bbox"][0] for l in ficam),
                                        min(l["bbox"][1] for l in ficam),
                                        max(l["bbox"][2] for l in ficam),
                                        max(l["bbox"][3] for l in ficam))
                        saida.append(novo)
                blocos_texto = saida
        return blocos_texto

    def _numero_de_pagina_antiga(self, valor, pagina=None) -> bool:
        """`valor`, achado no fim de um paragrafo desta pagina, e o numero de
        uma pagina do livro original?

        A prova e a numeracao impressa do proprio livro: os numeros soltos
        das paginas vizinhas crescem em ordem (..., 78 duas paginas antes, 81
        na seguinte) e `valor` cai exatamente no buraco entre eles. "20" numa
        pagina cujas vizinhas trazem 78 e 81 e texto, e fica.
        """
        if pagina is None:
            pagina = getattr(self, "_pagina_em_estrutura", None)
        cadeia = getattr(self, "_numeracao_original", None)
        if pagina is None or not cadeia:
            return False
        antes = [(p, v) for p, v in cadeia if p < pagina]
        depois = [(p, v) for p, v in cadeia if p > pagina]
        if not antes or not depois:
            return False
        (pagina_a, valor_a), (pagina_d, valor_d) = antes[-1], depois[0]
        # Vizinhas de verdade, e um buraco do tamanho do salto de paginas.
        if pagina_d - pagina_a > 6 or valor_d - valor_a > (pagina_d - pagina_a) + 3:
            return False
        return valor_a < valor < valor_d

    def _padroes_de_cabecalho(self):
        if getattr(self, "_re_cabecalhos", None) is None:
            padroes = []
            for frase in self.recorrentes_corpo:
                palavras = frase.split()
                if len(palavras) < 2 and "@" not in frase:
                    continue
                corpo = r"\s+".join(re.escape(p).replace("\\#", r"\d+")
                                    .replace("#", r"\d+") for p in palavras)
                padroes.append(corpo)
            self._re_cabecalhos = [re.compile(p, re.IGNORECASE) for p in padroes]
        return self._re_cabecalhos

    def _tirar_cabecalho_colado(self, texto):
        """Cabecalho corrido que o conversor colou no paragrafo.

        "...console do Chrome Casa do Codigo nao havera..." (titulo da secao +
        nome da editora, no meio da frase) ou um paragrafo que e so isso
        ("3.2. Utilize uma funcao... Casa do Codigo"). Mencao legitima
        ("livros na Casa do Codigo.") e seguida de pontuacao, e fica.
        """
        for padrao in self._padroes_de_cabecalho():
            # Cabecalho de capitulo abrindo o paragrafo ("Capitulo 3.
            # Pratique resolvendo problemas do seu dia a dia 3.7"): sai,
            # venha o que vier depois.
            if padrao.pattern.lower().startswith(
                    ("capítulo\\s+\\d+", "capitulo\\s+\\d+", "chapter\\s+\\d+")):
                comeco = padrao.match(texto)
                if comeco and texto[comeco.end():comeco.end() + 1] in ("", " "):
                    texto = texto[comeco.end():].lstrip()
                    if not texto:
                        return ""
            achado = None
            for achado in padrao.finditer(texto):
                pass
            if achado is None:
                continue
            fim = achado.end()
            # Paragrafo curto terminando na frase: e o cabecalho inteiro.
            # ("Veja outros livros na Casa do Codigo." e mencao, e fica.)
            if (len(texto) <= 170 and not texto[fim:].strip(" .,;:")
                    and not re.search(r"(?:^|\s)" + _CHAMA_NOME + "$",
                                      texto[:achado.start()], re.IGNORECASE)):
                return ""
            # Marca d'agua com e-mail logo depois: sai junto.
            seguinte = re.match(r"\s*\S*@\S+", texto[fim:])
            if seguinte:
                texto = texto[:achado.start()] + texto[fim + seguinte.end():]
                continue
            # Cabecalho de secao inteiro ("4.2. Verifique... Casa do Codigo"):
            # sai sempre, seja o que vier depois.
            texto = re.sub(r"\d+(?:\.\d+)+\.\s+[^.!?]{3,90}?\s+" + padrao.pattern,
                           " ", texto, flags=re.IGNORECASE)
            # No meio da frase: sai a frase repetida.
            # (?-i:...): a letra seguinte tem de ser MINUSCULA de verdade. Com
            # o IGNORECASE valendo tambem ali, "O Casa do Codigo Futebol
            # Clube completou" perdia o nome do clube.
            texto = re.sub(padrao.pattern + r"(?=\s+(?-i:[a-zà-ÿ]))", " ", texto,
                           flags=re.IGNORECASE)
            # Seguido de maiuscula ("Casa do Codigo Ha a tecla...", "Faca
            # tabuadas Casa do Codigo Nesse momento"): sai tambem, menos quando
            # um artigo ou preposicao o chama ("livros da Casa do Codigo
            # Editora") -- ai e mencao de verdade.
            texto = re.sub(r"(?<![\wÀ-ÿ])(?!" + _CHAMA_NOME + r")([\wÀ-ÿ.:;,!?\"”)-]*\s+|^)"
                           + padrao.pattern + r"(?=\s+[A-ZÀ-Ý])",
                           lambda m: m.group(1) or " ", texto, flags=re.IGNORECASE)
        return re.sub(r"\s{2,}", " ", texto).strip()

    def _varrer_livro_inteiro(self):
        """Uma passada no livro todo (so nos livros sem estrutura).

        A amostra da analise ve ~24 paginas -- pouco para achar o cabecalho
        que muda a cada capitulo ("Capitulo 1. Comece a programar hoje" em
        toda pagina par do capitulo 1). Aqui cada linha curta guarda em que
        paginas aparece; se ela volta em boa parte das paginas entre a
        primeira e a ultima vez, e cabecalho corrido. "Resumo do capitulo",
        uma vez por capitulo, fica.
        Aproveita a passada para o vocabulario do livro (palavras inteiras e
        palavras com hifen), usado para desfazer hifens de quebra de linha.
        """
        from collections import defaultdict
        from services.pdf_service import consertar_texto, tabela_de_texto
        tabela = tabela_de_texto(self.doc)
        paginas = defaultdict(list)
        palavras, hifenizadas = Counter(), Counter()
        numeros_soltos, romanos_soltos = [], []
        for numero in range(len(self.doc)):
            try:
                bruto = self.doc.load_page(numero).get_text("text")
            except Exception:
                continue
            if tabela:
                bruto = consertar_texto(self.doc, bruto)
            vistas = set()
            for linha in bruto.split("\n"):
                linha = linha.strip()
                if linha.isdigit() and len(linha) <= 4 and linha.isascii():
                    numeros_soltos.append((numero, int(linha)))
                elif _RE_PAGINA_ROMANA.match(linha):
                    romanos_soltos.append((numero, _valor_romano(linha)))
                if 6 <= len(linha) <= 90:
                    vistas.add(_normalizar_assinatura(_limpar(linha)))
            for assinatura in vistas:
                paginas[assinatura].append(numero)
            palavras.update(p.lower() for p in re.findall(r"[^\W\d_]+", bruto))
            hifenizadas.update(p.lower() for p in
                               re.findall(r"[^\W\d_]+-[^\W\d_]+", bruto))
        self._vocabulario = palavras
        self._hifenizadas = hifenizadas
        self._numeracao_original = _numeracao_impressa(numeros_soltos)
        # "vi" sozinho numa linha pode ser texto ("vi" de ver): so e numero
        # de pagina quando o livro traz tres ou mais, crescendo com as
        # paginas, e todos no comeco do livro (as paginas pre-textuais).
        romanos = _numeracao_impressa(romanos_soltos, minimo=3)
        if romanos and romanos[-1][0] < max(12, len(self.doc) * 0.25):
            self._paginas_com_romano = {p for p, _v in romanos}
        # Cabecalho de capitulo que quase nunca vem numa linha so dele: o
        # conversor o cola no que vier depois ("Capitulo 7. Graficos para
        # deixar tudo mais interessante Figura 7.1:"). Basta aparecer inteiro
        # uma vez; as outras paginas contam quando a linha COMECA com ele.
        # A linha mais comprida ("...interessante Figura #.#:") e o cabecalho
        # MAIS a legenda: so vale o cabecalho puro, o mais curto.
        candidatas = [a for a in paginas if _RE_ASSINATURA_DE_CAPITULO.match(a)]
        provadas = []
        for assinatura in candidatas:
            if any(assinatura.startswith(outra + " ") for outra in candidatas):
                continue
            onde = sorted({n for outra, lista in paginas.items()
                           if outra == assinatura or outra.startswith(assinatura + " ")
                           for n in lista})
            if len(onde) >= 3 and len(onde) / (onde[-1] - onde[0] + 1) >= 0.2:
                self.recorrentes_corpo.add(assinatura)
                provadas.append(assinatura)
        # Capitulo curto: o cabecalho so aparece em duas paginas, e sempre
        # colado no que vem depois ("Capitulo 8. Apendice - Animacoes e
        # pequenos jogos Isso mesmo!" | "... jogos Figura 8.2:"). Quando o
        # livro ja PROVOU que usa esse cabecalho (tres capitulos ou mais), o
        # comeco comum de duas linhas de paginas diferentes, que continuam
        # cada uma de um jeito, e o cabecalho desse capitulo.
        if len(provadas) >= 3:
            soltas = [a for a in candidatas
                      if not any(a == p or a.startswith(p + " ") for p in provadas)]
            familias = defaultdict(list)
            for assinatura in soltas:
                familias[" ".join(assinatura.split()[:3])].append(assinatura)
            for membros in familias.values():
                onde = {n for m in membros for n in paginas[m]}
                if len(membros) < 2 or len(onde) < 2:
                    continue
                comum = membros[0].split()
                for outra in membros[1:]:
                    palavras_outra = outra.split()
                    iguais = 0
                    while (iguais < min(len(comum), len(palavras_outra))
                           and comum[iguais] == palavras_outra[iguais]):
                        iguais += 1
                    comum = comum[:iguais]
                # A legenda que vem colada ("Figura #.#:") nao e cabecalho.
                for corte, palavra in enumerate(comum):
                    if corte >= 3 and _RE_LEGENDA.match(" ".join(comum[corte:corte + 2])):
                        comum = comum[:corte]
                        break
                if len(comum) >= 4 and all(len(m.split()) > len(comum) or m == " ".join(comum)
                                           for m in membros):
                    self.recorrentes_corpo.add(" ".join(comum))
        for assinatura, onde in paginas.items():
            if (len(onde) >= 3 and len(assinatura.split()) >= 2
                    and not assinatura.endswith((".", "?", "!", ":"))
                    and not _RE_ROTULO_DE_SECAO.match(assinatura)
                    and not _RE_ASSINATURA_DE_CODIGO.search(assinatura)
                    and len(onde) / (onde[-1] - onde[0] + 1) >= 0.3):
                self.recorrentes_corpo.add(assinatura)
        self._re_cabecalhos = None

    # Quem vem depois do hifen e faz parte da palavra: pronome ("omiti-lo")
    # ou segundo elemento de composto ("segunda-feira", "palavra-chave").
    _DEPOIS_DO_HIFEN = {"lo", "la", "los", "las", "se", "me", "te", "nos", "vos",
                        "lhe", "lhes", "no", "na", "o", "a", "os", "as", "feira",
                        "chave", "fonte", "texto", "mail", "book"}
    # Prefixos e primeiros elementos que levam hifen de verdade.
    _ANTES_DO_HIFEN = {"bem", "mal", "pre", "pré", "pos", "pós", "pro", "pró", "ex",
                       "vice", "auto", "anti", "sub", "super", "semi", "micro",
                       "macro", "multi", "pseudo", "recem", "recém", "alem", "além",
                       "sem", "guarda", "porta", "meio", "mini", "co", "inter",
                       "segunda", "terca", "terça", "quarta", "quinta", "sexta"}

    def _desfazer_hifen_interno(self, texto):
        """Hifen de quebra de linha do livro original que virou texto.

        "pecu-liaridades", "co-meçar": a palavra so aparece partida uma vez.
        Junta quando o livro tem a palavra inteira em outro lugar OU quando o
        hifenizado e unico e nao e pronome, prefixo ou composto conhecido.
        """
        if self._vocabulario is None:
            self._varrer_livro_inteiro()
        hifenizadas = getattr(self, "_hifenizadas", Counter())

        def trocar(m):
            a, b = m.group(1), m.group(2)
            if not b[:1].islower():
                return m.group(0)
            if self._vocabulario.get((a + b).lower(), 0) >= 1:
                return a + b
            if (len(a) >= 2 and len(b) >= 3
                    and b.lower() not in self._DEPOIS_DO_HIFEN
                    and a.lower() not in self._ANTES_DO_HIFEN
                    and hifenizadas.get(f"{a}-{b}".lower(), 0) <= 1):
                return a + b
            return m.group(0)
        # "cha-50 ... mado": o numero da pagina caiu dentro da palavra.
        texto = re.sub(r"([^\W\d_])-\s?\d{1,3}\b(?![.,]\d)", r"\1-", texto)
        # Hifen seguido de espaco e minuscula: sempre quebra de linha.
        texto = re.sub(r"([^\W\d_]{2,})-\s+([a-zà-ÿ]{2,})", r"\1\2", texto)
        return re.sub(r"([^\W\d_]+)-([^\W\d_]+)", trocar, texto)

    # ------------------------------------------------------------ ordem leitura
    def _duas_colunas(self, blocos_texto, largura_pagina) -> bool:
        """Se a pagina esta diagramada em duas colunas.

        Decidido SO pelo texto, de proposito: uma figura larga atravessando as
        duas colunas e comum, e conta-la como bloco derrubaria a deteccao
        justamente nas paginas mais ilustradas.
        """
        return _layout_em_colunas(blocos_texto, largura_pagina)

    def _unir_linhas_soltas(self, ordenados):
        """Junta blocos que sao so a CONTINUACAO do bloco anterior.

        PDFs exportados do Word e de alguns geradores web entregam cada linha
        como um bloco proprio. Cada bloco virava um "paragrafo": a frase
        quebrava no meio da tela e uma linha curta ("linha 6.") chegava a ser
        tomada por titulo. Unidas aqui, as linhas passam pelas mesmas regras
        de quebra de paragrafo de qualquer bloco (recuo, fim de frase, salto
        vertical, marcador de lista).
        """
        saida = []
        for caixa, (especie, item) in ordenados:
            anterior = saida[-1] if saida else None
            if (especie == "texto" and anterior is not None
                    and anterior[1][0] == "texto"
                    # Linha de tabela reconstruida nao emenda na de baixo.
                    and not item.get("fileira_de_tabela")
                    and not anterior[1][1].get("fileira_de_tabela")
                    and self._continua(anterior[1][1], item)):
                bloco = anterior[1][1]
                unido = dict(bloco)
                unido["lines"] = list(bloco.get("lines", [])) + list(item.get("lines", []))
                unido["bbox"] = _uniao(bloco["bbox"], item["bbox"])
                saida[-1] = (unido["bbox"], ("texto", unido))
                continue
            saida.append((caixa, (especie, item)))
        return saida

    def _continua(self, bloco_a, bloco_b) -> bool:
        linhas_a = bloco_a.get("lines") or []
        linhas_b = bloco_b.get("lines") or []
        if not linhas_a or not linhas_b:
            return False
        ultima, primeira = linhas_a[-1], linhas_b[0]
        if self.camada_ocr:
            return self._continua_ocr(linhas_a, ultima, primeira)
        # Sumario de capitulos, uma entrada por bloco: o titulo que nao coube
        # numa linha continua no bloco de baixo, sem o rotulo ("CAPITULO 156:
        # MELISSA, QUE TEM UMA VISAO DE LONGO" | "PRAZO"). Entrada nova sempre
        # abre com o rotulo; a linha sem ele, logo abaixo, e o resto do titulo.
        if self._sumario_nesta and ultima.get("bbox") and primeira.get("bbox"):
            entrada = " ".join(_texto_da_linha(l).strip() for l in linhas_a).strip()
            resto = _texto_da_linha(primeira).strip()
            altura = max(1.0, ultima["bbox"][3] - ultima["bbox"][1])
            if (_RE_ROTULO_CAPITULO_NUM.match(entrada) and resto
                    and not _RE_ENTRADA_NOVA.match(resto)
                    and not _RE_ROTULO_SUMARIO.match(resto)
                    and not _RE_SO_NUMERO.match(resto)
                    and 0 <= primeira["bbox"][1] - ultima["bbox"][3] <= altura * 0.9):
                return True
        # A linha justificada chega em pedacos (palavra por palavra, ou a
        # palavra de codigo num pedaco so dela): quem decide e a linha
        # INTEIRA. Medindo so o ultimo pedaco ("function", em letra menor)
        # ou so o primeiro ("django.views.View", monoespacado), a frase que
        # continuava na linha de baixo era cortada ali.
        largura_a = max(1.0, bloco_a["bbox"][2] - bloco_a["bbox"][0])
        largura_b = max(1.0, bloco_b["bbox"][2] - bloco_b["bbox"][0])
        ultima = _juntar_linhas_visuais(
            [l for l in linhas_a[-12:] if l.get("bbox")], largura_a)[-1:]
        primeira = _juntar_linhas_visuais(
            [l for l in linhas_b[:12] if l.get("bbox")], largura_b)[:1]
        if not ultima or not primeira:
            return False
        ultima, primeira = ultima[0], primeira[0]
        # O bloco A e uma linha so (ver a regra do paragrafo recuado, abaixo).
        um_so = len(linhas_a) <= 12 and all(
            _mesma_faixa(ultima["bbox"], l["bbox"], 1e9) for l in linhas_a if l.get("bbox"))
        # Legenda de figura num bloco proprio ("Figura 3.5 – Procurando e
        # abrindo arquivos." centrada, e o paragrafo logo abaixo): unida ao
        # paragrafo, a legenda virava o comeco dele. So continua quando a
        # frase claramente continua, ou na segunda linha de uma legenda
        # centrada.
        legenda_a = _texto_da_linha(linhas_a[0])
        legenda_b = _texto_da_linha(primeira)
        fim_a = _texto_da_linha(ultima).rstrip()
        if (len(linhas_a) <= 3 and _RE_LEGENDA_FORTE.match(legenda_a)
                and _legenda_acabou(fim_a, legenda_b, ultima["bbox"][0], ultima["bbox"][2],
                                    primeira["bbox"][0], primeira["bbox"][2],
                                    _fracao_italico(ultima), _fracao_italico(primeira))):
            return False
        # ... e a legenda que vem DEPOIS de outro bloco, salvo quando o bloco
        # termina chamando a figura ("conforme ilustra a" | "Figura 2.1: ...").
        if _RE_LEGENDA_FORTE.match(legenda_b) and not _RE_CHAMA_FIGURA.search(fim_a):
            return False
        ta, _na, ma = _metricas_da_linha(ultima)
        tb, _nb, mb = _metricas_da_linha(primeira)
        # Codigo fica de fora: ali a quebra de linha e conteudo. Excecao: uma
        # palavra de codigo sozinha continuando a frase ("...com a execucao
        # do comando" + "makemigrations.") -- virava uma caixa de codigo.
        if ma > 0.65 and mb > 0.65:
            # Duas metades da mesma listagem separadas por uma linha em
            # branco: viravam duas caixas, cada uma com seu rotulo.
            altura = max(1.0, ultima["bbox"][3] - ultima["bbox"][1])
            vao = primeira["bbox"][1] - ultima["bbox"][3]
            margem_a = min(l["bbox"][0] for l in linhas_a)
            return (-altura * 0.5 <= vao <= altura * 2.6
                    and primeira["bbox"][0] >= margem_a - 3)
        if ma > 0.65:
            return False
        if mb > 0.65:
            texto_b = _texto_da_linha(primeira).strip()
            texto_a = _texto_da_linha(ultima).rstrip()
            if not (len(linhas_b) == 1 and len(texto_b) <= 60
                    and texto_b.endswith((".", ",", ";", ")"))
                    and not texto_a.endswith((":", "."))):
                return False
        ta, tb = ta or self.tamanho_corpo, tb or self.tamanho_corpo
        if abs(ta - tb) > max(0.8, ta * 0.12):
            return False
        ya1 = ultima["bbox"][3]
        yb0 = primeira["bbox"][1]
        altura = max(1.0, ultima["bbox"][3] - ultima["bbox"][1])
        # Frase claramente interrompida: A termina sem pontuacao, B comeca
        # com minuscula, na mesma margem. Vale mesmo com um respiro de
        # paragrafo entre os dois -- o Calibre parte paragrafos assim
        # ("...dois cliques nele. O" | "navegador deve abrir...").
        texto_a = _texto_da_linha(ultima).rstrip()
        texto_b = _texto_da_linha(primeira).lstrip()
        # Dialogo: bloco que abre com travessao depois de uma frase fechada
        # e outra fala (ou a narracao que acabou) -- nunca continuacao.
        if (self.travessao_dialogo and _RE_TRAVESSAO.match(texto_b)
                and texto_a[-1:] in ".!?…:\"”»"):
            return False
        if (_frase_interrompida(texto_a, texto_b)
                and abs(primeira["bbox"][0] - min(l["bbox"][0] for l in linhas_a)) <= 3
                and -altura * 0.5 <= yb0 - ya1 <= altura * 2.6
                and not _parece_linha_de_codigo(texto_a)
                and not _parece_linha_de_codigo(texto_b)):
            return True
        # O mesmo corte, com o resto da frase CENTRADO: EPUB convertido de
        # PDF, uma <p> por linha, e o conversor deu a algumas delas
        # "text-align: center" e um respiro em cima ("...congelou onde" |
        # "estava, sua garganta soltando um gemido angustiado." no meio da
        # pagina). A vai da margem esquerda; B, centrada na coluna, abre em
        # minuscula -- paragrafo nenhum comeca assim.
        if (self._coluna_pagina
                and texto_b.lstrip("\"'“‘«(")[:1].islower()
                and _frase_interrompida(texto_a, texto_b)
                and abs(ultima["bbox"][0] - self._coluna_pagina[0]) <= 3
                and _centrada_na_coluna(primeira["bbox"], self._coluna_pagina)
                and -altura * 0.5 <= yb0 - ya1 <= altura * 2.6):
            return True
        # Verbete de glossario com recuo pendente ("funcao: Uma sequencia de
        # comandos... Fun-" | "coes podem ou nao receber argumentos."): a
        # primeira linha foi ate a margem direita sem fechar a frase, e a de
        # baixo, recuada e logo abaixo, continua em minuscula.
        # (A linha de codigo e descartada pela fonte: "function: Uma
        # sequencia..." abre com palavra reservada e e prosa.)
        if (texto_a and texto_a[-1] not in ".!?:;\"'”»)" and texto_b[:1].islower()
                and ma <= 0.65 and mb <= 0.65 and not self.codigo_por_conteudo
                and len(texto_a.split()) >= 6 and self._coluna_pagina
                and len(linhas_a) <= 12 and um_so
                and 3 < primeira["bbox"][0] - min(l["bbox"][0] for l in linhas_a) <= ta * 4
                and ultima["bbox"][2] >= self._coluna_pagina[1]
                - (self._coluna_pagina[1] - self._coluna_pagina[0]) * 0.03
                and -altura * 0.5 <= yb0 - ya1 <= altura * 0.9):
            return True
        # Proxima linha logo abaixo (nem sobreposta, nem depois de um respiro
        # de paragrafo grande).
        if not (-altura * 0.5 <= yb0 - ya1 <= altura * 0.9):
            return False
        # Texto CENTRADO (dedicatoria, epigrafe): cada linha vem num bloco e
        # nenhuma comeca na margem da outra -- o que coincide e o meio. A
        # frase que continua na linha de baixo e do mesmo paragrafo ("...e
        # historiador, que" | "muito tempo atras me sugeriu...").
        if _linhas_centradas(ultima["bbox"], primeira["bbox"]) \
                and _frase_interrompida(texto_a, texto_b):
            return True
        if (self._coluna_pagina and _frase_interrompida(texto_a, texto_b)
                and len(texto_a.split()) >= 6
                and not _parece_linha_de_codigo(texto_a)
                and not _parece_linha_de_codigo(texto_b)):
            esquerda, direita = self._coluna_pagina
            coluna = max(1.0, direita - esquerda)
            xa0, xa1 = ultima["bbox"][0], ultima["bbox"][2]
            xb0, xb1 = primeira["bbox"][0], primeira["bbox"][2]
            # Linha larga que para no meio da frase, e a de baixo -- em
            # minuscula -- cabe inteira debaixo dela: e o fim da celula de
            # uma tabela sem bordas ou de uma legenda ("...fornecer um
            # segundo" | "argumento que especifique um separador").
            if xa1 - xa0 >= coluna * 0.55 and xb0 >= xa0 - 1 and xb1 <= xa1 + 1:
                return True
            # Paragrafo cuja PRIMEIRA linha (recuada) veio num bloco e o
            # resto em outro: "Portanto, crie ... essa pasta" |
            # "(website/templatetags) e adicione:".
            if (um_so and 4 <= xa0 - xb0 <= coluna * 0.25
                    and xa1 >= direita - coluna * 0.12 and xb1 <= xa1 + 1):
                return True
        # Linha CURTA seguida de Maiuscula: o que estava em A acabou ali --
        # titulo ("Cansei de repetir codigo! Funcoes novamente" | "Vamos
        # desenhar varios quadrados..."), verso, entrada de sumario. Se a
        # frase continuasse, a palavra seguinte teria cabido na linha: a
        # folga exigida e maior que qualquer palavra.
        # Fica de fora o bloco B feito de varios paragrafos de uma linha,
        # todos recuados ("E por ai que o capitulo comeca." | "Outubro de
        # 2026"): separado de A, perdia a margem de referencia e as duas
        # linhas saiam fundidas. Unido a A, as regras de recuo de
        # _blocos_do_bloco separam cada uma.
        largura_b = primeira["bbox"][2] - primeira["bbox"][0]
        margem_a = min(l["bbox"][0] for l in linhas_a)
        so_recuadas = (len(linhas_b) >= 2
                       and primeira["bbox"][0] - margem_a >= max(4.0, self.tamanho_corpo * 0.5)
                       and all(abs(l["bbox"][0] - primeira["bbox"][0]) <= 2
                               for l in linhas_b[1:]))
        if (texto_b[:1].isupper() and not so_recuadas
                and ultima["bbox"][2] < primeira["bbox"][2] - max(60.0, largura_b * 0.25)
                and not _RE_CHAMA_FIGURA.search(texto_a)):
            return False
        # Paragrafo NOVO: A fechou a frase e B abre com recuo de primeira
        # linha. No EPUB paginado cada paragrafo ja vem num bloco; unidos
        # aqui, so se separavam de novo se o recuo passasse de 4,5% da
        # largura -- e o recuo comum (8 a 14 pt) fica abaixo disso. Dois, tres
        # paragrafos saiam fundidos num so.
        if len(linhas_a) >= 2 and texto_a.endswith((".", "!", "?", "…", '"', "”", "»")):
            margem_a = min(l["bbox"][0] for l in linhas_a)
            recuo_b = primeira["bbox"][0] - margem_a
            minimo = max(4.0, self.tamanho_corpo * 0.5)
            volta_a_margem = (len(linhas_b) < 2
                              or linhas_b[1]["bbox"][0] <= margem_a + minimo * 0.5)
            if (minimo <= recuo_b <= max(1.0, primeira["bbox"][2] - margem_a) * 0.25
                    and primeira["bbox"][0] - ultima["bbox"][0] >= minimo
                    and volta_a_margem
                    and (not _RE_MARCADOR.match(_texto_da_linha(linhas_a[0]))
                         # Fala de dialogo nao e item de lista: "– Ainda
                         # estamos sem entender [...] desconhecemos." | "A
                         # caligrafia elegante..." saiam num paragrafo so.
                         or (self.travessao_dialogo
                             and _RE_TRAVESSAO.match(_texto_da_linha(linhas_a[0]).lstrip())))):
                return False
        # Mesma coluna: as margens esquerdas se encontram dentro de um recuo
        # de primeira linha / de item de lista.
        xa0 = min(l["bbox"][0] for l in linhas_a)
        xa1 = max(l["bbox"][2] for l in linhas_a)
        largura = max(1.0, xa1 - xa0)
        xb0 = primeira["bbox"][0]
        # Recuo de primeira linha: o bloco A e so a primeira linha, recuada;
        # a margem do paragrafo fica alguns corpos a esquerda dela.
        recuo_permitido = largura * 0.06
        if len(linhas_a) == 1:
            recuo_permitido = max(recuo_permitido, self.tamanho_corpo * 4.5)
        if xb0 < xa0 - recuo_permitido or xb0 > xa0 + largura * 0.25:
            return False
        if primeira["bbox"][2] > xa1 + largura * 0.25:
            return False
        return True

    def _faixa_ocr(self, caixa):
        """(topo, base) efetivos de uma linha da camada de OCR.

        O OCR as vezes estica a caixa de uma linha ao triplo da altura,
        invadindo a vizinha de cima: o vao entre elas ficava "negativo" e a
        linha era tratada como de outro trecho. O centro e confiavel; a altura
        e limitada ao plausivel para o corpo do livro."""
        centro = (caixa[1] + caixa[3]) / 2
        meia = min(caixa[3] - caixa[1], self.tamanho_corpo * 1.5) / 2
        return centro - meia, centro + meia

    def _continua_ocr(self, linhas_a, ultima, primeira) -> bool:
        """Mesma coluna e logo abaixo: na camada de OCR cada LINHA e um bloco.

        Aqui so se junta pela geometria, de proposito largo; quem separa os
        paragrafos (recuo, troca de fonte, salto vertical, fim de frase) e o
        `_blocos_do_bloco`, que enxerga as linhas todas de uma vez. Tamanho de
        letra nao entra: no OCR ele oscila 30% dentro da mesma linha.
        """
        ya0, ya1 = self._faixa_ocr(ultima["bbox"])
        yb0, _yb1 = self._faixa_ocr(primeira["bbox"])
        altura = max(1.0, ya1 - ya0)
        vao = yb0 - ya1
        if not (-altura * 0.5 <= vao <= altura * 1.3):
            return False
        xa0 = min(l["bbox"][0] for l in linhas_a)
        xa1 = max(l["bbox"][2] for l in linhas_a)
        xb0, xb1 = primeira["bbox"][0], primeira["bbox"][2]
        comum = min(xa1, xb1) - max(xa0, xb0)
        return comum >= min(xa1 - xa0, xb1 - xb0) * 0.5

    def _ordenar_leitura(self, itens, largura_pagina, duas_colunas):
        """Ordena pares (caixa, carga) na ordem em que se le a pagina."""
        meio = largura_pagina / 2

        def chave(par):
            caixa = par[0]
            # No OCR a caixa da linha as vezes sai com o triplo da altura e
            # comeca ACIMA da linha anterior: pelo topo, as duas trocavam de
            # lugar. O centro da linha erra muito menos.
            if self.camada_ocr and par[1][0] == "texto":
                caixa = (caixa[0], (caixa[1] + caixa[3]) / 2, caixa[2], caixa[3])
            if not duas_colunas:
                return (0, round(caixa[1], 1), caixa[0])
            centro = (caixa[0] + caixa[2]) / 2
            coluna = 0 if centro < meio else 1
            # O que atravessa as duas colunas (titulo de secao, figura larga)
            # se le antes -- e vai para o topo da coluna da esquerda.
            if caixa[0] < meio * 0.92 and caixa[2] > meio * 1.08:
                coluna = 0
            return (coluna, round(caixa[1], 1), caixa[0])

        return sorted(itens, key=chave)

    # ----------------------------------------------------- linhas -> paragrafos
    def _blocos_do_bloco(self, bloco, altura_pagina) -> List[Bloco]:
        linhas = []
        brutas = [l for l in bloco.get("lines", [])
                  if l.get("bbox") and _texto_da_linha(l).strip()]
        largura_bruta = max(1.0, bloco["bbox"][2] - bloco["bbox"][0])
        if self.camada_ocr:
            # Pedacos da mesma linha visual (OCR que posiciona palavra por
            # palavra) sao juntados -- mas medindo pela faixa EFETIVA: pela
            # caixa crua, a linha de caixa inchada engolia a vizinha de cima.
            normalizadas = []
            for linha in brutas:
                topo, base = self._faixa_ocr(linha["bbox"])
                normalizadas.append(dict(linha, bbox=(linha["bbox"][0], topo,
                                                      linha["bbox"][2], base)))
            visuais = sorted(_juntar_linhas_visuais(normalizadas, largura_bruta),
                             key=lambda l: (l["bbox"][1] + l["bbox"][3]) / 2)
        else:
            visuais = _juntar_linhas_visuais(brutas, largura_bruta)
        for linha in visuais:
            texto = _texto_da_linha(linha)
            if not texto.strip():
                continue
            tamanho, negrito, mono = _metricas_da_linha(linha)
            bbox = linha.get("bbox", bloco["bbox"])
            if self.camada_ocr:
                tamanho = _tamanho_tipico(linha) or tamanho
                topo, base = self._faixa_ocr(bbox)
                bbox = (bbox[0], topo, bbox[2], base)
            linhas.append({
                "spans_mono": _spans_mono(linha),
                # No OCR o tamanho da chamada e estimado ("Awwwards2": 11,4 pt
                # numa linha de 14,3): a folga e um pouco maior.
                "chamadas": _chamadas_de_nota(linha, tamanho,
                                              0.82 if self.camada_ocr else 0.78),
                "texto": texto,
                "fonte": _familia_da_linha(linha),
                "italico": _fracao_italico(linha),
                "tamanho": tamanho or self.tamanho_corpo,
                "negrito": negrito,
                "mono": mono,
                "x0": bbox[0],
                "x1": bbox[2],
                "y0": bbox[1],
                "y1": bbox[3],
            })

        if not linhas:
            return []

        # Cabecalho/rodape que virou texto corrido (ver recorrentes_corpo).
        # Bloco curto com uma dessas linhas e o cabecalho inteiro ("1.8.
        # Socorro!... Casa do Codigo"): sai todo.
        if self.recorrentes_corpo:
            marcadas = [_normalizar_assinatura(_limpar(l["texto"])) in self.recorrentes_corpo
                        for l in linhas]
            # O cabecalho as vezes vem quebrado em outro ponto ("...amigos
            # Casa do" / "Codigo"): procura a frase no bloco curto inteiro.
            # A assinatura corta em 70 letras: em "5.12. Exercicios:
            # trabalhando com um loop dentro do outro Casa do Codigo" o nome
            # da editora fica depois disso, e o cabecalho virava titulo. Alem
            # dali a frase so vale no FIM do bloco, que e onde o cabecalho a
            # traz ("Veja outros livros na Casa do Codigo." nao e cabecalho).
            inteiro = _RE_DIGITOS.sub(
                "#", _limpar(" ".join(l["texto"] for l in linhas)).lower())
            # O cabecalho de capitulo ("Capitulo 7. Graficos para...") vem
            # colado no COMECO do que interessa -- a legenda da figura, a
            # primeira frase da pagina: ali o bloco fica, e quem tira so o
            # cabecalho e `_tirar_cabecalho_colado`.
            if (len(linhas) <= 3 and len(inteiro) <= 160 and any(
                    len(r.split()) >= 2 and (
                        inteiro == r if _RE_ASSINATURA_DE_CAPITULO.match(r)
                        else (r in inteiro[:70] or inteiro.endswith(" " + r)))
                    for r in self.recorrentes_corpo)):
                return []
            if any(marcadas):
                # (O cabecalho de capitulo e uma linha inteira: so ela sai, e
                # o codigo ou a frase que veio no mesmo bloco fica.)
                so_capitulo = all(
                    _RE_ASSINATURA_DE_CAPITULO.match(_normalizar_assinatura(_limpar(l["texto"])))
                    for l, m in zip(linhas, marcadas) if m)
                if len(linhas) <= 3 and not so_capitulo:
                    return []
                linhas = [l for l, m in zip(linhas, marcadas) if not m]
                if not linhas:
                    return []

        # Bloco de codigo: quebras de linha e indentacao SAO o conteudo, entao
        # ele escapa do reflow. Sem isso, listagens de codigo e arvores de
        # diretorio viravam uma papa ilegivel de tokens.
        chars = sum(len(l["texto"]) for l in linhas) or 1
        if sum(l["mono"] * len(l["texto"]) for l in linhas) / chars > 0.65:
            # Linha em branco da listagem original volta como linha vazia: o
            # extrator descarta a linha vazia, mas o vao vertical denuncia.
            alturas_cod = [l["y1"] - l["y0"] for l in linhas if l["y1"] > l["y0"]]
            passo = statistics.median(alturas_cod) if alturas_cod else self.tamanho_corpo
            # O recuo da listagem. O PDF feito em LaTeX nao grava os espacos
            # do comeco da linha: so POSICIONA a linha mais a direita. Sem
            # devolve-los, o Python saia todo na margem ("def f():" | "for c
            # in s:" | "return c") -- e em Python o recuo e o programa.
            margem_cod = min(l["x0"] for l in linhas)
            larguras = [(l["x1"] - l["x0"]) / len(l["texto"].strip()) for l in linhas
                        if len(l["texto"].strip()) >= 4 and l["x1"] > l["x0"]]
            letra = statistics.median(larguras) if larguras else 0.0

            def com_recuo(linha):
                texto = linha["texto"].rstrip()
                if letra > 0 and texto and not texto[0].isspace():
                    casas = int(round((linha["x0"] - margem_cod) / letra))
                    if 0 < casas <= 60:
                        return " " * casas + texto
                return texto

            saida_linhas = [com_recuo(linhas[0])]
            for anterior, linha in zip(linhas, linhas[1:]):
                # Hifen condicional no fim da linha: o paginador partiu uma
                # linha comprida ("...Separe por respon" | "sabilidade."). A
                # palavra volta inteira, na linha de cima.
                if saida_linhas[-1].endswith("­"):
                    saida_linhas[-1] = saida_linhas[-1][:-1] + linha["texto"].strip()
                    continue
                if linha["y0"] - anterior["y1"] > passo * 0.9:
                    saida_linhas.append("")
                saida_linhas.append(com_recuo(linha))
            corpo = "\n".join(saida_linhas).replace("­", "")
            return [Bloco("codigo", corpo)] if corpo.strip() else []

        # Descarte de cabecalho / rodape recorrente.
        y0, y1 = bloco["bbox"][1], bloco["bbox"][3]
        na_margem = (y1 < altura_pagina * _ZONA_MARGEM or
                     y0 > altura_pagina * (1 - _ZONA_MARGEM))
        if na_margem:
            inteiro = _limpar(" ".join(l["texto"] for l in linhas))
            if len(inteiro) <= 120:
                if _normalizar_assinatura(inteiro) in self.recorrentes:
                    return []
                # Numero de pagina solto. No sumario de um livro convertido,
                # "1.1" no alto da pagina e o numero da primeira entrada.
                if _RE_SO_NUMERO.match(inteiro) and not (
                        self._sumario_nesta and self.corpo_negrito
                        and _RE_NUM_SECAO.match(inteiro)):
                    return []
        elif len(linhas) == 1 and self._de_epub():
            # EPUB convertido de PDF traz o numero da pagina ORIGINAL no meio
            # do texto ("Seria isso um programa?" | "5" | marca d'agua): o
            # texto e refluido e a posicao na pagina nao diz nada.
            # "7.6" sozinho e o numero da SECAO (o titulo vem no bloco
            # seguinte): fica, para `_estrutura_por_conteudo` montar o titulo.
            sozinho = _limpar(linhas[0]["texto"])
            if _RE_SO_NUMERO.match(sozinho) and not _RE_NUM_SECAO.match(sozinho):
                return []
        # Livro escaneado: nao ha texto nativo para comparar paginas, entao a
        # linha curta no topo/pe da pagina e tratada como cabecalho/rodape
        # ("PYTHON PARA ANALISE DE DADOS: ...", "Capitulo 2", "87").
        if (self.escaneado_com_texto and len(linhas) <= 2
                and (y1 < altura_pagina * 0.10 or y0 > altura_pagina * 0.92)
                and len(_limpar(" ".join(l["texto"] for l in linhas))) <= 120):
            return []

        alturas = [l["y1"] - l["y0"] for l in linhas if l["y1"] > l["y0"]]
        altura_media = statistics.median(alturas) if alturas else self.tamanho_corpo
        x0_bloco = min(l["x0"] for l in linhas)
        x1_bloco = max(l["x1"] for l in linhas)
        largura_bloco = max(1.0, x1_bloco - x0_bloco)

        # Poema, letra de cancao: a quebra de cada linha e do autor. Cada
        # verso sai inteiro, numa linha so dele.
        if self._bloco_em_verso(linhas):
            versos = [self.limpar_quebradas(_limpar(l["texto"])) for l in linhas]
            return [Bloco("citacao", verso) for verso in versos if verso]
        if self._versos_de_epub(linhas):
            saida = []
            for linha in linhas:
                texto = self.limpar_quebradas(_limpar(linha["texto"]))
                if not texto:
                    continue
                # O numero da estrofe abre a estrofe, numa linha so dele.
                saida.append(Bloco("paragrafo" if _RE_LINHA_SO_NUMERO.match(texto)
                                   else "citacao", texto))
            return saida
        # Pagina de sumario: cada linha e uma entrada (ver regra 10).
        em_sumario = self._sumario_nesta
        # Lista de referencias: tres ou mais linhas do bloco abrem com o
        # autor em maiusculas ("SILVA, Mauricio.") -- ver regra 9.
        bibliografia = (not em_sumario and sum(
            1 for l in linhas if _RE_AUTOR_BIBLIOGRAFIA.match(l["texto"])) >= 3)
        if (self.escaneado_com_texto and not self._sumario_nesta
                and linhas[0]["fonte"] == "ocr"):
            self._marcar_titulos_do_escaneado(linhas)

        grupos = []
        atual = [linhas[0]]
        # Camada de OCR: a caixa de cada linha tem a altura que o OCR estimou
        # (13 a 20 pt no mesmo paragrafo), entao o vao entre caixas nao diz
        # nada. O PASSO entre o topo de uma linha e o da seguinte e estavel.
        passos = [b["y0"] - a["y0"] for a, b in zip(linhas, linhas[1:])
                  if b["y0"] - a["y0"] > 0]
        passo_mediano = statistics.median(passos) if passos else altura_media * 1.3
        numero_solto = None
        if self.corpo_negrito and self._de_epub():
            numero_solto = _eh_numero_solto
        # Numero romano so sai nas paginas em que o livro PROVOU que e numero
        # de pagina (ver `_varrer_livro_inteiro`).
        romano = self._pagina_em_leitura in self._paginas_com_romano

        for anterior, linha in zip(linhas, linhas[1:]):
            quebra = False

            # 1. Salto vertical maior que o entrelinhas normal -- salvo frase
            #    claramente interrompida (sem pontuacao no fim, minuscula no
            #    comeco): ali o salto e defeito do conversor, nao paragrafo.
            if self.camada_ocr:
                if (linha["y0"] - anterior["y0"] > passo_mediano * 1.4
                        and not (_frase_interrompida(anterior["texto"], linha["texto"])
                                 and linha["fonte"] == anterior["fonte"])):
                    quebra = True
                # 1b. Troca de fonte: o ABBYY escolhe uma por trecho (corpo
                #     serifado, citacao sem serifa, titulo). E o sinal mais
                #     firme de que a citacao comecou ou acabou. Mas o OCR
                #     tambem erra a fonte de UMA linha ("...surgiu na decada"
                #     em Arial, "dc 1960 e esta..." em Times): frase que
                #     claramente continua, no mesmo tamanho, nao se parte.
                if (linha["fonte"] != anterior["fonte"]
                        and len(linha["texto"].strip()) >= 12
                        and len(anterior["texto"].strip()) >= 12
                        and not (_frase_interrompida(anterior["texto"], linha["texto"])
                                 and abs(linha["tamanho"] - anterior["tamanho"])
                                 <= anterior["tamanho"] * 0.15)):
                    quebra = True
            elif (linha["y0"] - anterior["y1"] > altura_media * 0.75
                    and not _frase_interrompida(anterior["texto"], linha["texto"])):
                quebra = True
            # A linha anterior chegou a margem direita sem fechar a frase: esta
            # e a continuacao dela, mesmo que o autor tenha posto a palavra em
            # negrito ("na **linha 6**.") -- antes isso partia a frase e a
            # sobra curta virava titulo.
            # So vale no entrelinhas normal: depois de um respiro, a linha em
            # negrito e o titulo seguinte ("...perdi-90-tb-de-dados/" |
            # "ai-memory: a memoria que e sua"), nao o resto da frase.
            continua_frase = (
                anterior["x1"] >= x1_bloco - largura_bloco * 0.12
                and not anterior["texto"].rstrip().endswith((".", "!", "?", ":"))
                and (self.camada_ocr
                     or linha["y0"] - anterior["y1"] <= altura_media * 0.75))
            # 2. Mudanca real de corpo tipografico (titulo comecando).
            #    No escaneado o tamanho e ESTIMADO pelo OCR e oscila de linha
            #    para linha: ali so salto grande (titulo de verdade) quebra.
            limite_tamanho = (0.45 if self.escaneado_com_texto
                              else 0.22 if self.camada_ocr else 0.12)
            if (not continua_frase and abs(linha["tamanho"] - anterior["tamanho"])
                    > max(0.8, anterior["tamanho"] * limite_tamanho)):
                quebra = True
            # 3. Peso muda de normal para negrito e vice-versa.
            if not continua_frase and (linha["negrito"] > 0.6) != (anterior["negrito"] > 0.6):
                quebra = True
            # 4. Recuo de primeira linha marcando novo paragrafo -- exceto o
            #    recuo pendente de um item de lista: as linhas seguintes do
            #    item alinham com o texto depois do marcador, mais a direita.
            item_de_lista = (self._marcador(atual[0]["texto"])
                             and linha["x0"] > atual[0]["x0"] + 2)
            # No OCR, linha recuada que CONTINUA a frase e o recuo pendente
            # de titulo ou legenda de duas linhas ("1.4 Design ... nao" |
            # "e relatorio de problemas"), nao paragrafo novo.
            # O mesmo vale para o texto centrado: a linha mais curta comeca
            # mais a direita sem ser paragrafo novo.
            # ... e para a linha cheia que para no meio da frase: a de baixo,
            # em minuscula, e o resto dela (celula de tabela sem bordas).
            # (Prosa que abre com palavra reservada -- o verbete "function:
            # Uma sequencia de comandos..." -- nao e codigo: quem diz e a
            # fonte, que nao e monoespacada.)
            fim_a = anterior["texto"].rstrip()
            interrompida = _frase_interrompida(anterior["texto"], linha["texto"]) or (
                bool(fim_a) and fim_a[-1] not in ".!?:;\"'”»)"
                and linha["texto"].lstrip()[:1].islower()
                and anterior["mono"] <= 0.3 and linha["mono"] <= 0.3
                and len(fim_a.split()) >= 6 and not self.codigo_por_conteudo)
            # ... e para o resto da frase CENTRADO pelo conversor do EPUB,
            # abrindo em minuscula (ver `_continua`).
            caixa_linha = (linha["x0"], linha["y0"], linha["x1"], linha["y1"])
            resto_centrado = bool(
                self._coluna_pagina
                and linha["texto"].lstrip().lstrip("\"'“‘«(")[:1].islower()
                and abs(anterior["x0"] - self._coluna_pagina[0]) <= 3
                and _centrada_na_coluna(caixa_linha, self._coluna_pagina))
            pendente = (interrompida
                        and (self.camada_ocr or continua_frase or resto_centrado
                             or _linhas_centradas(
                                 (anterior["x0"], anterior["y0"], anterior["x1"], anterior["y1"]),
                                 caixa_linha)))
            if (not item_de_lista and not pendente and len(atual) > 0
                    and linha["x0"] - x0_bloco > largura_bloco * 0.045
                    and linha["x0"] - anterior["x0"] > largura_bloco * 0.02):
                quebra = True
            # 5. Linha anterior terminou a frase sem preencher a largura.
            if (anterior["texto"].rstrip().endswith((".", "!", "?", ":", '"'))
                    and anterior["x1"] < x1_bloco - largura_bloco * 0.12):
                quebra = True
            # 6. Nova linha comeca com marcador de lista. Um traco no comeco
            #    da linha no MEIO da frase e so a pontuacao dela ("A primeira
            #    mencao conhecida" | "— um quadrado de ordem 3 — e de..."):
            #    partia o paragrafo e a sobra virava item de lista.
            achado = self._marcador(linha["texto"])
            if achado and not (achado.group(1) in _TRACOS
                               and anterior["texto"].rstrip()[-1:] not in ".!?:;,\"”»"
                               and not self._marcador(atual[0]["texto"])):
                quebra = True
            # 6a. Notas de rodape com asterisco empilhadas no mesmo bloco
            #     ("* Em ..." | "** Ja discutimos ..." | "*** Ver ..."): cada
            #     uma e uma nota. So "* " casava com o marcador de lista, e as
            #     outras duas saiam fundidas numa nota so.
            elif (linha["tamanho"] <= self.tamanho_corpo * 0.85
                    and _RE_NOTA_ASTERISCO.match(linha["texto"])):
                quebra = True
            # 6b. Dialogo: a fala nova abre paragrafo (travessao com recuo de
            #     depois de uma frase fechada). So nao parte quando a linha
            #     esta na margem de um paragrafo que comecou recuado: ali o
            #     travessao apenas caiu no comeco da linha pela quebra.
            elif (self.travessao_dialogo and _RE_TRAVESSAO.match(linha["texto"])
                    and anterior["texto"].rstrip()[-1:] in ".!?…:\"”»"
                    and not atual[0]["x0"] > linha["x0"] + 2):
                quebra = True
            # 7. Sumario: a entrada termina no numero da pagina e a seguinte
            #    comeca com o numero da secao ("1.1 O design... 15" | "1.2
            #    Design... 21"). Sem isto o sumario virava um paragrafo so.
            #    So no OCR: no PDF do Calibre o sumario vem com as linhas
            #    partidas em outro ponto ("... 29 2.11") e a regra piorava.
            if (self.camada_ocr and _RE_FIM_PAGINA_SUMARIO.search(anterior["texto"])
                    and _RE_FIM_PAGINA_SUMARIO.search(linha["texto"])
                    and _RE_INICIO_SECAO.match(linha["texto"])):
                quebra = True
            # 7b. Livro convertido que perdeu a estrutura: a linha que e so um
            #     numero e o numero da pagina ORIGINAL ("...nesse navegador."
            #     | "3") ou o da secao ("7.6" | "Loops e funcoes para nos
            #     ajudar"). Fica num grupo proprio: o primeiro e descartado
            #     logo abaixo e o segundo vira titulo com a linha seguinte.
            if numero_solto:
                if (numero_solto(linha["texto"])
                        or _RE_LINHA_SO_NUMERO.match(anterior["texto"])
                        or (romano and (_RE_PAGINA_ROMANA.match(linha["texto"])
                                        or _RE_PAGINA_ROMANA.match(anterior["texto"])))):
                    quebra = True
                elif _RE_NUM_SECAO.match(atual[0]["texto"].strip()):
                    # "3.6" | "Descubra quantos dias seus amigos ja viveram":
                    # o numero fica COM o titulo (partir depois dele deixava
                    # um titulo "3.6" e o resto colado no paragrafo). O
                    # titulo acaba na primeira linha que nao enche a largura.
                    if len(atual) == 1:
                        quebra = False
                    elif len(atual) >= 3 or anterior["x1"] < x1_bloco - largura_bloco * 0.12:
                        quebra = True
            # 8. Legenda de figura no mesmo bloco do texto. Comeca na linha
            #    "Figura 9.24 — ..." (salvo quando a linha anterior a chama:
            #    "conforme ilustra a") e acaba onde a frase fecha, a linha
            #    fica curta ou a margem volta para a do paragrafo.
            if not self.camada_ocr:
                if _RE_LEGENDA_FORTE.match(linha["texto"]):
                    if not _RE_CHAMA_FIGURA.search(anterior["texto"].rstrip()):
                        quebra = True
                elif (len(atual) <= 3 and _RE_LEGENDA_FORTE.match(atual[0]["texto"])
                        and _legenda_acabou(anterior["texto"], linha["texto"],
                                            anterior["x0"], anterior["x1"],
                                            linha["x0"], max(linha["x1"], x1_bloco),
                                            anterior["italico"], linha["italico"])):
                    quebra = True
            # 9. Referencias bibliograficas sem recuo nem respiro entre uma e
            #    outra: a entrada nova comeca no autor em maiusculas, depois
            #    de a anterior ter fechado ("...Acesso em: 14 out. 2026." |
            #    "AKITA, Fabio. ..."). Quando a ultima linha da entrada enche
            #    a largura, a regra 5 nao via o fim dela e duas referencias
            #    saiam num paragrafo so.
            if (bibliografia and _RE_AUTOR_BIBLIOGRAFIA.match(linha["texto"])
                    and anterior["texto"].rstrip().endswith((".", ">", "]"))):
                quebra = True
            # 10. Pagina de sumario: cada linha e uma entrada, salvo o titulo
            #     que nao coube na linha. Vale mais que as regras acima: sem
            #     ponto final nem recuo, as entradas saiam emendadas ("1.1
            #     Logica de programacao 1.1.1 Compreender o que e pedido...").
            if em_sumario:
                quebra = not self._continua_entrada(anterior, linha)
            # 11. Titulo de secao do livro escaneado (ver
            #     `_marcar_titulos_do_escaneado`): fica num grupo so dele.
            if linha.get("titulo_cont"):
                quebra = False
            elif (linha.get("titulo_ocr") or anterior.get("titulo_ocr")
                    or anterior.get("titulo_cont")):
                quebra = True

            if quebra:
                grupos.append(atual)
                atual = [linha]
            else:
                atual.append(linha)

        grupos.append(atual)

        self._altura_pagina = altura_pagina
        saida = []
        for grupo in grupos:
            # Numero de pagina do livro original no meio do texto (ver 7b).
            if (numero_solto and len(grupo) == 1 and len(grupos) > 1
                    and (_RE_LINHA_SO_NUMERO.match(grupo[0]["texto"])
                         or (romano and _RE_PAGINA_ROMANA.match(grupo[0]["texto"])))):
                continue
            item = self._montar_bloco(grupo, x0_bloco, largura_bloco)
            if item and grupo[0].get("titulo_ocr") and item.texto:
                item = Bloco("titulo", item.texto, nivel=grupo[0]["titulo_ocr"])
            # Entrada de sumario em duas linhas, com a segunda recuada, tem
            # a geometria de uma citacao -- e nao e.
            if item and em_sumario and item.tipo == "citacao":
                item.tipo = "paragrafo"
            # ...e a entrada curta em maiusculas do indice ("CD, 10") nao e
            # titulo: termina na pagina, como as vizinhas.
            if (item and em_sumario and item.tipo == "titulo" and "," in (item.texto or "")
                    and _RE_ENTRADA_DE_INDICE.match(item.texto.strip())):
                item = Bloco("paragrafo", item.texto)
            if item:
                saida.append(item)
        return saida

    def _bloco_em_verso(self, linhas) -> bool:
        """O bloco inteiro e de versos (poema, cancao, epigrafe em versos)?

        Conservador de proposito -- prosa nunca pode sair picada:
          * tres linhas ou mais, todas em italico, na mesma margem esquerda
            e no mesmo corpo;
          * nenhuma chega perto da margem direita da pagina (na prosa, so a
            ultima linha do paragrafo fica curta);
          * quase todas abrem com Maiuscula (a linha seguinte de uma frase
            quebrada pela largura abre em minuscula).
        Fica de fora o que tem regra propria: codigo, lista, fala de
        dialogo, legenda, sumario e os livros lidos por OCR.
        """
        if (len(linhas) < 3 or self.camada_ocr or self.escaneado_com_texto
                or self.corpo_negrito or self._sumario_nesta or not self._coluna_pagina):
            return False
        esquerda, direita = self._coluna_pagina
        largura = direita - esquerda
        corpo = self.tamanho_corpo
        if largura < corpo * 12:
            return False
        folga = max(largura * 0.12, corpo * 2.0)
        primeira = linhas[0]
        abrem = 0
        for linha in linhas:
            texto = linha["texto"].strip()
            if (linha["italico"] < 0.8 or linha["mono"] > 0.3 or linha["negrito"] > 0.6
                    or abs(linha["x0"] - primeira["x0"]) > 2.5
                    or linha["x1"] > direita - folga
                    or abs(linha["tamanho"] - primeira["tamanho"]) > 0.6
                    or linha["tamanho"] > corpo * 1.2
                    or not (3 <= len(texto) <= 100)
                    or sum(c.isalpha() for c in texto) < len(texto) * 0.6
                    or self._marcador(texto) or _RE_TRAVESSAO.match(texto)
                    or _RE_LEGENDA.match(texto) or _RE_PONTILHADO.search(texto)):
                return False
            if texto.lstrip("\"'“‘«(")[:1].isupper():
                abrem += 1
        # Estrofes podem ter uma linha em branco entre elas, nao mais.
        alturas = [l["y1"] - l["y0"] for l in linhas if l["y1"] > l["y0"]]
        altura = statistics.median(alturas) if alturas else corpo
        if any(b["y0"] - a["y1"] > altura * 2.2 or b["y0"] < a["y0"]
               for a, b in zip(linhas, linhas[1:])):
            return False
        if sum(len(l["texto"].split()) for l in linhas) < len(linhas) * 2:
            return False
        if len(linhas) == 3:
            return abrem == 3
        return abrem >= len(linhas) * 0.6

    def _quebra_do_autor(self, linha, seguinte) -> bool:
        """No livro vindo de EPUB: a linha acabou porque o AUTOR quebrou ali,
        e nao porque a largura da pagina acabou?

        A pagina do EPUB e montada pelo proprio programa: a coluna de texto
        vai da margem esquerda ate a mesma distancia da borda direita. Se a
        primeira palavra da linha de baixo ainda cabia (com folga de 30%)
        no que sobrou da linha de cima, ninguem a mandou para baixo por
        falta de espaco -- a quebra esta no original (verso, endereco).
        """
        largura = getattr(self, "_largura_da_pagina", None)
        if not largura or not self._coluna_pagina:
            return False
        direita = largura - self._coluna_pagina[0]
        texto = seguinte["texto"].strip()
        if not texto or seguinte["x1"] <= seguinte["x0"]:
            return False
        letra = (seguinte["x1"] - seguinte["x0"]) / len(texto)
        palavra = len(texto.split()[0]) * letra * 1.3 + letra
        return linha["x1"] + palavra < direita - 1.0

    def _versos_de_epub(self, linhas) -> bool:
        """O bloco e de versos num livro vindo de EPUB?

        Prova: TODA linha do bloco foi quebrada pelo autor (ver
        `_quebra_do_autor`) -- na prosa refluida, so a ultima linha do
        paragrafo sobra curta. Vale com tres linhas ou mais; com duas, so
        na pagina que ja tem outro bloco de versos (a estrofe partida pela
        virada de pagina). Lista, codigo, titulo, legenda e sumario tem
        regra propria e ficam de fora; e tambem o que nao comeca na margem
        da pagina (cada fala de um dialogo e um paragrafo de uma linha, com
        o recuo de paragrafo).
        """
        if (not self._de_epub() or self._sumario_nesta or self.camada_ocr
                or len(linhas) < 2):
            return False
        if len(linhas) < 3 and not getattr(self, "_pagina_tem_versos", False):
            return False
        corpo = self.tamanho_corpo
        margem = self._coluna_pagina[0] if self._coluna_pagina else None
        for linha in linhas:
            texto = linha["texto"].strip()
            # Todo verso comeca na margem da pagina. O paragrafo de uma
            # linha so (a fala do dialogo, com o recuo de paragrafo) nao.
            if margem is None or abs(linha["x0"] - margem) > 2.5:
                return False
            # O numero da estrofe, numa linha so dele.
            if _RE_LINHA_SO_NUMERO.match(texto) and len(linhas) >= 3:
                continue
            if (linha["mono"] > 0.3 or linha["negrito"] > 0.6
                    or linha["tamanho"] > corpo * 1.2
                    or not (3 <= len(texto) <= 100)
                    or sum(c.isalpha() for c in texto) < len(texto) * 0.6
                    # (O travessao abre a fala dentro do poema.)
                    or (self._marcador(texto) and not _RE_TRAVESSAO.match(texto))
                    or _RE_LEGENDA.match(texto) or _RE_PONTILHADO.search(texto)):
                return False
        if not all(self._quebra_do_autor(a, b) for a, b in zip(linhas, linhas[1:])):
            return False
        # Verso e linha quebrada DENTRO do paragrafo: vem encostada na de
        # cima. A fala do dialogo e um paragrafo proprio, com o respiro de
        # paragrafo antes dela ("E no quintal:" | "-Mamae!") -- se a maior
        # parte das linhas vem com respiro, sao paragrafos curtos, nao versos.
        soltas = sum(1 for a, b in zip(linhas, linhas[1:]) if b["y0"] >= a["y1"])
        return soltas * 3 <= len(linhas) - 1

    def _de_epub(self) -> bool:
        if getattr(self, "_veio_de_epub", None) is None:
            try:
                from services.pdf_service import veio_de_epub
                self._veio_de_epub = bool(veio_de_epub(self.doc))
            except Exception:
                self._veio_de_epub = False
        return self._veio_de_epub

    def _marcador(self, texto):
        """Marcador de lista no comeco de `texto` (ou None). Em livro com
        dialogo, o travessao abre uma fala e nao conta."""
        achado = _RE_MARCADOR.match(texto)
        if achado and self.travessao_dialogo and _RE_TRAVESSAO.match(texto):
            return None
        return achado

    def _linha_centrada(self, linha) -> bool:
        """A linha esta centrada na coluna de texto da pagina (e nao so e
        curta, alinhada a esquerda)?"""
        coluna = self._coluna_pagina
        if not coluna or linha.get("x0") is None or linha.get("x1") is None:
            return False
        esquerda, direita = coluna
        largura = max(1.0, direita - esquerda)
        x0, x1 = linha["x0"], linha["x1"]
        return (x0 > esquerda + largura * 0.05 and x1 - x0 <= largura * 0.8
                and abs((x0 + x1) / 2 - (esquerda + direita) / 2) <= max(6.0, largura * 0.04))

    def _hifen_pertence(self, antes, depois) -> bool:
        """O hifen no fim da linha e da PALAVRA, nao da quebra?

        `antes` e a linha sem o hifen final; `depois`, a linha seguinte (que
        comeca com minuscula). Tirar o hifen sempre dava "Sentouse",
        "utilizalas" e enderecos quebrados ("how-tocreate").
        """
        partes_antes, partes_depois = antes.split(), depois.split()
        if not partes_antes or not partes_depois:
            return False
        token, seguinte = partes_antes[-1], partes_depois[0]
        # Endereco: o hifen faz parte dele.
        if _RE_ENDERECO.search(token) or _RE_RESTO_DE_ENDERECO.match(seguinte):
            return True
        achado_a = re.search(r"[^\W\d_]+$", token)
        achado_b = re.match(r"[^\W\d_]+", seguinte)
        if not achado_a or not achado_b:
            return False
        a, b = achado_a.group(0).lower(), achado_b.group(0).lower()
        junto = a + b
        vocabulario = self._vocabulario     # so existe se o livro ja foi varrido
        if b in _ENCLITICOS:
            # Pronome depois do verbo. "fra-se" e "no-me" tambem terminam
            # assim: decide o vocabulario do livro (quando ja foi lido) ou a
            # terminacao do verbo.
            if b in ("lo", "la", "los", "las") and a[-1:] not in "áéíêô":
                return False        # "cava-lo", "mode-lo": so apos vogal acentuada
            if vocabulario is not None:
                return (vocabulario.get(junto, 0) == 0
                        and (vocabulario.get(a, 0) >= 2
                             or bool(_RE_FIM_DE_VERBO.search(a))))
            return junto not in _NAO_SAO_ENCLISE and bool(_RE_FIM_DE_VERBO.search(a))
        # Prefixo que so existe com hifen ("recem-formado", "alem-mar",
        # "vice-rei"): a linha quebrou NO hifen da palavra. Tirar o hifen dava
        # "recemformado". So nao fica se o livro escreve a palavra junta.
        if a in _PREFIXOS_SEMPRE_COM_HIFEN and len(b) >= 2:
            return vocabulario is None or vocabulario.get(junto, 0) == 0
        # Prefixo que tambem e silaba ("pos-", "pre-", "ex-", "bem-", "sem-"):
        # so com o vocabulario do livro, e quando o resto e uma palavra que o
        # livro usa sozinha ("pos-guerra"; "pro-prio" junta, "prio" nao existe).
        if (a in _PREFIXOS_TALVEZ_COM_HIFEN and vocabulario is not None
                and len(b) >= 4 and vocabulario.get(junto, 0) == 0
                and vocabulario.get(b, 0) >= 2):
            return True
        if vocabulario is not None:
            # Composto que o livro escreve com hifen em outros lugares
            # ("norte-americano") e nunca junto.
            hifenizadas = getattr(self, "_hifenizadas", None) or {}
            return hifenizadas.get(f"{a}-{b}", 0) >= 2 and vocabulario.get(junto, 0) == 0
        return False

    def _montar_bloco(self, linhas, x0_bloco, largura_bloco) -> Optional[Bloco]:
        bloco = self._montar_bloco_base(linhas, x0_bloco, largura_bloco)
        # Chamadas de nota: acha cada uma no texto final do paragrafo. Quem
        # decide se vira link (se a nota existe na pagina) e `_ligar_notas`.
        if (bloco is not None and bloco.texto
                and bloco.tipo in ("paragrafo", "citacao", "lista")
                and self.render_detectado != "matematica"):
            chamadas = [c for linha in linhas for c in linha.get("chamadas", ())]
            if chamadas:
                bloco.notas = _localizar_chamadas(bloco.texto, chamadas)
        return bloco

    def _montar_bloco_base(self, linhas, x0_bloco, largura_bloco) -> Optional[Bloco]:
        # Juncao com desfazimento de hifenizacao de fim de linha.
        partes = []
        hifen_final = False
        for indice, linha in enumerate(linhas):
            texto = linha["texto"].rstrip()
            ultima = indice == len(linhas) - 1
            # Hifen condicional (U+00AD): o EPUB marca as silabas com ele e o
            # MuPDF o deixa no fim da linha quando parte a palavra ("Co\xad" +
            # "mo"). E invisivel -- antes so era apagado DEPOIS da juncao, e a
            # palavra virava "Co mo".
            # U+2011 (hifen inseparavel) no FIM da linha e o mesmo caso: e como
            # o MuPDF desenha essa quebra ao converter o EPUB para PDF -- um
            # hifen que nao deixa quebrar nunca termina linha por vontade do autor.
            if texto.endswith(("­", "‑")):
                if ultima:
                    hifen_final = True
                partes.append(texto[:-1])
                continue
            # Qualquer letra antes do hifen -- inclusive ligaduras ("enﬁ-"
            # + "ou"): so a-z deixava a palavra partida em dois.
            if re.search(r"[^\W\d_]-$", texto):
                if ultima:
                    hifen_final = True
                    partes.append(texto + " ")
                    continue
                proxima = linhas[indice + 1]["texto"].lstrip()
                if proxima[:1].islower():
                    # Cola sem espaco; o hifen so fica quando e da palavra
                    # (pronome, composto, endereco) e nao da quebra de linha.
                    partes.append(texto if self._hifen_pertence(texto[:-1], proxima)
                                  else texto[:-1])
                    continue
                # Composto partido no hifen: o portugues repete o hifen na
                # linha seguinte ("empregando-" | "-se"). Fica um so.
                if proxima.startswith("-") and proxima[1:2].isalpha():
                    partes.append(texto[:-1])
                    continue
            partes.append(texto + " ")

        texto = _limpar("".join(partes))
        if not texto:
            return None
        texto = self.limpar_quebradas(texto)
        if not texto:
            return None
        if self.camada_ocr and self._correcoes_ocr is not None:
            texto = _corrigir_texto_ocr(texto, *self._correcoes_ocr)

        # Onde cada trecho monoespacado foi parar depois do reflow. Procurar o
        # texto do span (em vez de rastrear indices durante a juncao) sobrevive
        # a desidifenizacao e a normalizacao de espacos.
        faixas_mono = []
        cursor = 0
        for pedaco in (p for l in linhas for p in l.get("spans_mono", [])):
            alvo = _limpar(pedaco)
            if len(alvo) < 2:
                continue
            posicao = texto.find(alvo, cursor)
            if posicao < 0:
                continue
            faixas_mono.append((posicao, posicao + len(alvo)))
            cursor = posicao + len(alvo)

        tamanho = max(l["tamanho"] for l in linhas)
        negrito = max(l["negrito"] for l in linhas)
        corpo = self.tamanho_corpo
        recuo = min(l["x0"] for l in linhas) - x0_bloco

        # ---- classificacao
        # Nota de rodape com asterisco, em letra menor que o corpo ("* Em
        # italiano, os dias uteis sao chamados feriali."): o asterisco casava
        # com o marcador de lista e a nota saia como item, no corpo do texto.
        # (Lista de verdade em letra miuda e desfeita em _notas_de_asterisco.)
        if (tamanho <= corpo * 0.85 and not self.corpo_negrito
                and not self.escaneado_com_texto and _RE_NOTA_ASTERISCO.match(texto)):
            return Bloco("nota", texto)
        marcador = self._marcador(texto)
        # "1. O texto e a pagina" em letra bem maior que o corpo e titulo de
        # capitulo numerado, nao o primeiro item de uma lista: item de lista
        # tem o tamanho do texto. (No OCR o tamanho e estimado: fica de fora.)
        titulo_numerado = bool(
            marcador and marcador.group(1)[-1:] in ".)" and marcador.group(1)[:-1].isdigit()
            and tamanho >= corpo * 1.22 and len(linhas) <= 2 and len(texto) <= 110
            and not self.camada_ocr and not self.escaneado_com_texto)
        if marcador and not titulo_numerado:
            return Bloco("lista", texto, mono=faixas_mono, hifen_final=hifen_final)
        # Fala de dialogo e sempre texto corrido: a capitular da abertura de
        # capitulo ("– Honestamente," em letra maior) nao faz dela um titulo.
        if self.travessao_dialogo and not self.camada_ocr and _RE_TRAVESSAO.match(texto):
            return Bloco("paragrafo", texto, mono=faixas_mono, hifen_final=hifen_final)

        if self.camada_ocr:
            return self._classificar_ocr(linhas, texto, faixas_mono, hifen_final)

        # Escaneado: o tamanho vem estimado do OCR. Titulo so com letra bem
        # maior, linha unica e curta -- senao "ou axis=1 faz a soma" virava
        # titulo so porque a estimativa daquela linha saiu alta.
        if self.escaneado_com_texto:
            letras = {c for c in texto.lower() if c.isalpha()}
            # O OCR "le" o desenho de uma figura como letras repetidas
            # ("aaaaaa", "naauaa aaaaau"): nao e texto do livro. Interjeicao
            # de verdade ("Aaah!", "Shhh.") tem Maiuscula ou pontuacao.
            if (len(letras) <= 2 and texto == texto.lower()
                    and all(c.isalpha() or c in " «»'\"" for c in texto)
                    and re.search(r"([^\W\d_])\1\1", texto)):
                return None
            # ... e duas ou tres letras soltas em letra grande ("asa", "5as")
            # nao fazem um titulo.
            if (tamanho >= corpo * 1.5 and len(linhas) == 1 and len(texto) <= 70
                    and (len(letras) >= 4 or (letras and texto.isupper()))):
                return Bloco("titulo", texto, nivel=2)
            # Legenda de figura ou tabela ("Figura 9.3 Visualizacao de dados
            # apos uma unica plotagem."): o travessao costuma sumir no OCR.
            if len(texto) <= 220 and _RE_LEGENDA_DO_OCR.match(texto):
                return Bloco("legenda", texto)
            return Bloco("paragrafo", texto, mono=faixas_mono, hifen_final=hifen_final)
        # Abertura de capitulo do tamanho do texto ("Capitulo 1: Carmesim"
        # centrado no alto da pagina): sem letra maior nem negrito, so a forma
        # diz que e titulo -- o rotulo com o numero, numa linha so dele,
        # centrada na coluna ou com o separador antes do nome ("Capitulo 9:
        # O Caderno" na margem: frase nenhuma tem essa forma). Na pagina de
        # sumario a mesma linha e entrada.
        if (len(linhas) == 1 and len(texto) <= 100 and _RE_ABERTURA_CAPITULO.match(texto)
                and not self._sumario_nesta
                and (self._linha_centrada(linhas[0]) or _RE_CAPITULO_COM_SEPARADOR.match(texto))):
            return Bloco("titulo", texto, nivel=1)
        if tamanho >= corpo * 1.55:
            return Bloco("titulo", texto, nivel=1)
        if tamanho >= corpo * 1.22:
            return Bloco("titulo", texto, nivel=2)
        if (negrito > 0.75 and len(texto) < 110 and tamanho >= corpo * 0.98
                and not self.corpo_negrito):
            return Bloco("titulo", texto, nivel=3)
        letras = [c for c in texto if c.isalpha()]
        if letras and len(texto) < 80 and sum(c.isupper() for c in letras) / len(letras) > 0.85:
            return Bloco("titulo", texto, nivel=3)

        # Livro sem estrutura: o tamanho menor e so OUTRA parte do livro
        # (pre-textuais, apendices), nao nota de rodape.
        if tamanho <= corpo * 0.82 and not self.corpo_negrito:
            # Listagem em letra menor e PROPORCIONAL (livro convertido em que
            # o <pre> perdeu a fonte monoespacada): pelo tamanho ela caia em
            # "nota", com as linhas emendadas numa frase so.
            if (self.codigo_por_conteudo and not _RE_LEGENDA.match(texto)
                    and _linhas_sao_codigo(linhas)):
                bloco = Bloco("codigo", "\n".join(l["texto"].strip() for l in linhas))
                bloco.linhas_menores = [(l["x0"], l["texto"].strip(), l["tamanho"])
                                        for l in linhas]
                return bloco
            return Bloco("nota", texto)

        # Bloco inteiro recuado = citacao.
        if recuo > largura_bloco * 0.08 and len(linhas) > 1:
            return Bloco("citacao", texto, mono=faixas_mono, hifen_final=hifen_final)

        return Bloco("paragrafo", texto, mono=faixas_mono, hifen_final=hifen_final)

    def _numerar_pelo_sumario(self, titulo):
        """Devolve ao titulo o numero da secao segundo o sumario do livro.

        O numero da secao e impresso miudo e o OCR o come ("O design
        centrado no usuario", sem o 1.1) ou o entorta ("34 Metas"). O sumario
        impresso diz qual e: o titulo sem numero e procurado la."""
        if self._numeros_secao is None:
            try:
                from services import sumario
                self._numeros_secao = sumario.numeros_de_secao(self.doc)
            except Exception as erro:
                print(f"[Reflow] Sumario para numerar titulos falhou: {erro}")
                self._numeros_secao = {}
        if not self._numeros_secao:
            return titulo
        from services.sumario import normalizar
        achado = re.match(r"^([\d.iIl|]+)\s+(.+)$", titulo)
        if achado and re.fullmatch(r"\d{1,2}(?:\.\d{1,2})+\.?", achado.group(1)):
            return titulo             # numero ja bem formado: o OCR acertou
        resto = (achado.group(2) if achado and any(c.isdigit() for c in achado.group(1))
                 else titulo)
        numero = self._numeros_secao.get(normalizar(resto))
        return f"{numero} {resto}" if numero else titulo

    def _classificar_ocr(self, linhas, texto, faixas_mono, hifen_final) -> Optional[Bloco]:
        """Classe do paragrafo vindo da camada de OCR (ABBYY & cia).

        O tamanho de cada linha ja e a mediana das palavras (ver
        `_tamanho_tipico`), e aqui ainda se toma a mediana das linhas: uma
        estimativa alta isolada nao faz titulo. A FONTE completa o quadro --
        o OCR troca de familia junto com o trecho (titulo em Calibri, corpo em
        Times, citacao em Arial menor).
        """
        # Simbolo solto ("•", "»") e o OCR lendo um enfeite da pagina.
        if sum(c.isalnum() for c in texto) < 2:
            return None
        corpo = self.tamanho_corpo
        tamanho = statistics.median(l["tamanho"] for l in linhas)
        pesos = Counter()
        for linha in linhas:
            pesos[linha.get("fonte", "")] += len(linha["texto"])
        fonte = pesos.most_common(1)[0][0] if pesos else ""
        outra_fonte = bool(self.fonte_corpo) and fonte != self.fonte_corpo

        curto = len(linhas) <= 3 and len(texto) <= 120
        # Abertura de capitulo em letra gigante ocupa mais linhas
        # ("DOCUMENTACAO | DOS PROTOTIPOS | E A IMPORTANCIA | DA REVISAO | DA
        # DOCUMENTACAO"): letra desse tamanho nunca e texto corrido.
        if tamanho >= corpo * 1.8 and len(linhas) <= 6 and len(texto) <= 160:
            curto = True
        if curto and not texto.rstrip().endswith((".", ",", ";")):
            nivel = 0
            if tamanho >= corpo * 1.8:
                nivel = 1
            elif tamanho >= corpo * 1.15:
                nivel = 2
            elif (outra_fonte and len(linhas) <= 2
                  and (tamanho >= corpo * 0.95 or _RE_TITULO_NUMERADO.match(texto))):
                nivel = 2 if _RE_TITULO_NUMERADO.match(texto) else 3
            if nivel:
                # O numero miudo da secao ("1.1") costuma sair do OCR como
                # lixo minusculo ("ti O design centrado..."): sai do titulo.
                limpo = re.sub(r"^[a-zà-ÿ]{1,3}\s+(?=[A-ZÀ-Ý\d])", "", texto)
                # Marcador/aspas soltos no comeco ("« Analise da tarefa").
                limpo = re.sub(r"^[^\w\"'(]+\s*", "", limpo)
                # O ponto do numero da secao some no OCR ("34 Metas" = 3.4)
                # ou o 1 vira letra ("3.i Restricoes" = 3.1).
                limpo = re.sub(r"^(\d)\.[iIl|]\s", r"\1.1 ", limpo)
                limpo = re.sub(r"^(\d)(\d)\s+(?=[A-ZÀ-Ý][a-zà-ÿ])", r"\1.\2 ", limpo)
                limpo = self._numerar_pelo_sumario(limpo)
                return Bloco("titulo", limpo or texto, nivel=nivel)
            letras = [c for c in texto if c.isalpha()]
            if (len(letras) >= 6 and len(texto) < 80
                    and sum(c.isupper() for c in letras) / len(letras) > 0.85):
                return Bloco("titulo", texto, nivel=3)

        if tamanho <= corpo * 0.85:
            # Legenda fica como nota curta: `_marcar_legendas` a promove se
            # estiver colada a uma figura.
            if _RE_LEGENDA.match(texto) and len(texto) <= 300:
                return Bloco("nota", texto)
            no_pe = linhas[0]["y0"] > getattr(self, "_altura_pagina", 1e9) * 0.75
            # Trecho menor e longo no meio da pagina: citacao recuada (ABNT).
            # No pe da pagina, ou curto: nota.
            if not no_pe and (len(linhas) >= 2 or len(texto) > 100):
                return Bloco("citacao", texto, mono=faixas_mono, hifen_final=hifen_final)
            return Bloco("nota", texto)

        return Bloco("paragrafo", texto, mono=faixas_mono, hifen_final=hifen_final)

    # ------------------------------------------------------------------ figuras
    def _figuras_da_pagina(self, pagina, blocos_imagem, blocos_texto,
                           largura_pag, altura_pag, previas=(), recortes=()) -> List[dict]:
        """Regioes da pagina que valem como ilustracao, na forma
        {"bbox": ..., "consumidos": [blocos de texto que ficam dentro dela]}.

        Junta as duas origens possiveis -- imagem embutida e desenho vetorial
        -- porque para quem le nao ha diferenca nenhuma entre as duas.
        `previas`: figuras ja achadas na foto da pagina escaneada (pela
        legenda), que as outras buscas nao repetem. `recortes`: caixas que
        ja entram como recorte (codigo, tabela) -- a tinta delas nao e figura.
        """
        figuras = list(previas) + self._figuras_embutidas(blocos_imagem, largura_pag, altura_pag)
        if not self.camada_ocr:
            usados = set()
            for figura in figuras:
                rotulos, caixa = self._rotulos_da_imagem(blocos_texto, figura["bbox"], usados)
                if rotulos:
                    figura.update(bbox=caixa, consumidos=rotulos, rotulos=True)
                    usados.update(id(b) for b in rotulos)
        ocupadas = [f["bbox"] for f in figuras]
        vetoriais = self._figuras_vetoriais(pagina, blocos_texto, ocupadas,
                                            largura_pag, altura_pag)
        if vetoriais:
            # Imagem DENTRO de um desenho (o grafico com moldura, o icone no
            # meio do fluxograma): o recorte do desenho ja a mostra, e a
            # figura entrava duas vezes seguidas.
            ficam = []
            for figura in figuras:
                dono = next((v for v in vetoriais
                             if _fracao_dentro(figura["bbox"], v["bbox"]) > 0.7), None)
                if dono is None:
                    ficam.append(figura)
                    continue
                dono["bbox"] = _uniao(dono["bbox"], figura["bbox"])
                dono["consumidos"] = list(dono["consumidos"]) + [
                    b for b in figura["consumidos"] if b not in dono["consumidos"]]
                if figura.get("rotulos"):
                    dono["rotulos"] = True
            figuras = ficam
        figuras.extend(vetoriais)
        if self.camada_ocr:
            # O OCR le tambem as letras DENTRO da ilustracao (o folder da
            # foto, a tela do celular) e as cuspia no meio do texto como
            # titulos sem sentido ("ROLL UP", "VEFITUT15 ET..."). A figura
            # ja mostra essas letras: o texto de dentro dela sai do fluxo.
            for figura in figuras:
                if not figura["consumidos"]:
                    dentro, chars, _mono = self._texto_na_area(blocos_texto, figura["bbox"])
                    if chars <= _MAX_CHARS_FIGURA * 2:
                        figura["consumidos"] = dentro
            ocupadas = [f["bbox"] for f in figuras] + list(recortes)
            figuras.extend(self._figuras_da_foto(pagina, blocos_texto, ocupadas,
                                                 largura_pag, altura_pag))
        return figuras

    def _figuras_da_foto(self, pagina, blocos_texto, ocupadas,
                         largura_pag, altura_pag) -> List[dict]:
        """Ilustracoes que so existem DENTRO da foto da pagina escaneada.

        Na camada de OCR a pagina e uma foto so; o texto refluido vem da
        camada, e a foto nao aparece. O ABBYY costuma recortar as ilustracoes
        em imagens proprias, mas Acrobat e OCRmyPDF as deixam na foto -- e elas
        sumiam da leitura. Aqui a pagina e desenhada pequena, em cinza, as
        linhas de texto sao apagadas, e o que sobra de tinta em faixa alta o
        bastante e figura. Sem numpy: `translate` + `count` rodam em C.
        """
        caixas_texto = [l["bbox"] for b in blocos_texto for l in b.get("lines", [])
                        if _texto_da_linha(l).strip()]
        if not caixas_texto:
            return []
        try:
            escala = 0.5
            pix = pagina.get_pixmap(matrix=fitz.Matrix(escala, escala),
                                    colorspace=fitz.csGRAY, alpha=False)
        except Exception:
            return []
        largura_px, altura_px, passo = pix.width, pix.height, pix.stride
        dados = bytearray(pix.samples)

        def apagar(caixa, folga):
            x0 = max(0, int((caixa[0] - folga) * escala))
            x1 = min(largura_px, int((caixa[2] + folga) * escala) + 1)
            y0 = max(0, int((caixa[1] - folga) * escala))
            y1 = min(altura_px, int((caixa[3] + folga) * escala) + 1)
            if x1 <= x0:
                return
            branco = b"\xff" * (x1 - x0)
            for y in range(y0, y1):
                dados[y * passo + x0:y * passo + x1] = branco

        for caixa in caixas_texto:
            apagar(caixa, 2.0)
        for caixa in ocupadas:
            apagar(caixa, 4.0)

        # So a mancha do texto conta: fora dela ficam a sombra da lombada, a
        # borda escura do scanner e o numero de pagina.
        cx0 = max(0, int((min(c[0] for c in caixas_texto) - 30) * escala))
        cx1 = min(largura_px, int((max(c[2] for c in caixas_texto) + 30) * escala))
        if cx1 - cx0 < 20:
            return []
        minimo_px = max(3, int((cx1 - cx0) * 0.02))
        tinta = bytes(1 if v < 190 else 0 for v in range(256))
        faixas = []
        for y in range(int(altura_pag * 0.06 * escala), int(altura_pag * 0.95 * escala)):
            if y >= altura_px:
                break
            linha = dados[y * passo + cx0:y * passo + cx1].translate(tinta)
            if linha.count(1) >= minimo_px:
                faixas.append((y, cx0 + linha.find(1), cx0 + linha.rfind(1)))

        # Linhas de tinta vizinhas (ate ~8 pt de branco) formam uma regiao.
        regioes, atual = [], None
        for y, x0, x1 in faixas:
            if atual is not None and y - atual[3] <= 8 * escala:
                atual = [min(atual[0], x0), atual[1], max(atual[2], x1), y]
            else:
                if atual is not None:
                    regioes.append(atual)
                atual = [x0, y, x1, y]
        if atual is not None:
            regioes.append(atual)

        figuras = []
        for x0, y0, x1, y1 in regioes:
            caixa = (x0 / escala, y0 / escala, (x1 + 1) / escala, (y1 + 1) / escala)
            largura_pt, altura_pt = caixa[2] - caixa[0], caixa[3] - caixa[1]
            # Faixa estreita e alta na margem e enfeite de abertura de
            # capitulo (ou o credito da foto, escrito de lado).
            if largura_pt < 80 or altura_pt < 40 or altura_pt > largura_pt * 5:
                continue
            # Moldura em volta de uma imagem que ja vai entrar inteira: viraria
            # a mesma figura duas vezes.
            if any(_area_comum(caixa, o) > 0 for o in ocupadas):
                continue
            # Sobra das letras (acento, perna do "g" fora da caixa do OCR) se
            # junta numa faixa alta e rala ATRAS de um paragrafo inteiro. Figura
            # de verdade tem pouco texto dentro -- no maximo os rotulos.
            area = _area(caixa)
            area_texto = sum(_area_comum(c, caixa) for c in caixas_texto)
            if area_texto > area * 0.35:
                continue
            dentro, chars, _mono = self._texto_na_area(blocos_texto, caixa)
            if chars > _MAX_CHARS_FIGURA:
                continue
            figuras.append({"bbox": caixa, "consumidos": dentro})
        return figuras

    # ------------------------------------------- livro escaneado com camada de OCR
    def _recortes_do_escaneado(self, pagina, blocos_texto, blocos_imagem):
        """(figuras, caixas de codigo) da pagina do livro escaneado que ja traz
        o texto reconhecido (Acrobat, ABBYY, OCRmyPDF).

        O OCR erra justamente onde nao ha frase para ajudar: o codigo sai com
        letras trocadas ("whHe True:", "pri.nt", "PrograMa"), a tabela sai
        embaralhada e a tela de programa vira letras sem sentido. Esses
        trechos entram como RECORTE da foto da pagina, exatamente como
        impressos; o texto do OCR vai junto, sem aparecer, para a busca. O
        texto corrido continua texto. (Mesma regra do livro que o proprio
        Lumina reconhece com o OCR do Windows, em `_extrair`.)
        """
        fileiras = _fileiras_do_ocr(blocos_texto)
        if len(fileiras) < 2:
            return [], []
        largura_pag, altura_pag = pagina.rect.width, pagina.rect.height
        tipos, altura_prosa, margem = self._tipos_das_fileiras(fileiras, altura_pag)
        ocupadas = [f["bbox"] for f in self._figuras_embutidas(blocos_imagem, largura_pag, altura_pag)]
        figuras = self._figuras_pela_legenda(pagina, fileiras, tipos, altura_prosa, margem, ocupadas)
        if not self.codigo_por_conteudo:
            return figuras, []
        tomadas = {id(l) for f in figuras for b in f["consumidos"] for l in b["lines"]}
        livres = {k for k, f in enumerate(fileiras)
                  if not any(id(l) in tomadas for l in f["linhas"])}
        codigo = [caixa for caixa in self._codigo_do_escaneado(fileiras, tipos, altura_prosa,
                                                               margem, livres)
                  if not any(_area_comum(caixa, f["bbox"]) > 0 for f in figuras)]
        return figuras, codigo

    def _tipos_das_fileiras(self, fileiras, altura_pag):
        """Classifica cada fileira da pagina escaneada.

        "prosa" (linha longa, cheia de letras, da largura da coluna),
        "codigo", "legenda", "titulo", "miuda" (letra bem menor que a do
        texto: rotulo de tela ou de desenho), "margem" (cabecalho e rodape)
        ou "outra". Devolve (tipos, altura da linha de prosa, margem esquerda
        da prosa -- None se a pagina nao tem prosa).
        """
        corpo = self.tamanho_corpo
        coluna = self._coluna_pagina or (min(f["caixa"][0] for f in fileiras),
                                         max(f["caixa"][2] for f in fileiras))
        largura_coluna = max(1.0, coluna[1] - coluna[0])
        # A altura da linha de texto vem das linhas LARGAS e cheias de letras:
        # numa pagina com uma tela de programa, as linhas miudas da tela sao
        # muitas e puxavam a mediana para baixo.
        cheias = [f for f in fileiras
                  if len(f["texto"]) >= 40 and _fracao_de_letras(f["texto"]) >= 0.7]
        largas = [f for f in cheias if f["caixa"][2] - f["caixa"][0] >= largura_coluna * 0.6]
        # Linha de tabela com celulas de duas linhas ("Pode repetir valores,
        # mas as chaves devem ser") e alta e larga: numa pagina quase so de
        # tabela, ela puxava a altura da prosa para cima e o resto da tabela
        # passava por letra miuda.
        inteiras = [f for f in largas if _celulas_da_fileira(f, corpo) == 1]
        if len(inteiras) >= 2:
            largas = inteiras
        alturas = [f["caixa"][3] - f["caixa"][1] for f in (largas if len(largas) >= 2 else cheias)]
        if len(alturas) < 2:
            alturas = [f["caixa"][3] - f["caixa"][1] for f in fileiras]
        altura_prosa = statistics.median(alturas) if alturas else corpo * 1.3
        tipos = []
        for fileira in fileiras:
            texto, caixa = fileira["texto"], fileira["caixa"]
            altura, largura = caixa[3] - caixa[1], caixa[2] - caixa[0]
            spans = [s for l in fileira["linhas"] for s in l.get("spans", [])
                     if s.get("text", "").strip()]
            chars = sum(len(s["text"].strip()) for s in spans) or 1
            negrito = sum(len(s["text"].strip()) for s in spans if _eh_negrito(s)) / chars
            tamanho = max((_tamanho_tipico(l) for l in fileira["linhas"]), default=0.0)
            if caixa[3] <= altura_pag * 0.075 or caixa[1] >= altura_pag * 0.94:
                tipo = "margem"
            elif _RE_LEGENDA.match(texto):
                tipo = "legenda"
            elif altura <= altura_prosa * 0.65:
                tipo = "miuda"
            elif _cara_de_codigo(texto):
                tipo = "codigo"
            # Prosa e UMA linha de texto: nem a fileira alta que o lixo do OCR
            # cria dentro de uma tela, nem a linha de tabela com celulas
            # afastadas ("a1   Sim   Embora contenha um numero...").
            elif (len(texto) >= 40 and _fracao_de_letras(texto) >= 0.72
                  and largura >= largura_coluna * 0.6
                  and altura_prosa * 0.75 <= altura <= altura_prosa * 1.5
                  and _celulas_da_fileira(fileira, corpo) == 1
                  and not _RE_PROMPT_DO_OCR.match(texto)
                  and not _RE_COMENTARIO_DO_OCR.match(texto)):
                tipo = "prosa"
            elif _fileira_de_codigo(texto):
                tipo = "codigo"
            elif (_RE_TITULO_NUMERADO.match(texto)
                  or (negrito >= 0.7 and tamanho >= corpo * 0.95 and len(texto) <= 90)):
                tipo = "titulo"
            else:
                tipo = "outra"
            tipos.append(tipo)
        def margem_da_prosa():
            # A margem precisa de duas linhas de prosa nela: numa pagina so
            # de programa, uma linha longa tomada por prosa nao vira margem.
            prosa = sorted(f["caixa"][0] for f, t in zip(fileiras, tipos) if t == "prosa")
            if len(prosa) < 2 or prosa[1] - prosa[0] > 4:
                return None
            return prosa[0]

        margem = margem_da_prosa()
        # Linha longa de programa com o comeco estragado pelo OCR ("wtth
        # open(...)", "ralse ValueError(...)", "i.f nulo_ou_vazio(...)") ou de
        # SQL ("create table tipos(id integer primary key,") passa por prosa
        # pelas letras. Mas e cheia de sinais de programa e nao ocupa a
        # coluna inteira, ou esta RECUADA como a listagem.
        for k, fileira in enumerate(fileiras):
            if tipos[k] != "prosa":
                continue
            texto, caixa = fileira["texto"], fileira["caixa"]
            sinais = _densidade_de_programa(texto) >= 0.08
            # Sem margem de prosa (pagina so de programa), basta a densidade.
            recuada = margem is None or caixa[0] >= margem + corpo * 0.6
            if ((recuada and (sinais or _comeca_como_codigo(texto)))
                    or (sinais and caixa[2] - caixa[0] < largura_coluna * 0.85)):
                tipos[k] = "codigo"
        return tipos, altura_prosa, margem_da_prosa()

    def _figuras_pela_legenda(self, pagina, fileiras, tipos, altura_prosa, margem, ocupadas):
        """Ilustracao da pagina escaneada achada pela legenda dela.

        A tela de programa (o site, a janela do instalador) tem letras: o OCR
        as le como texto miudo e sem sentido ("Pythc- l J. ~", "Voe~
        s~IMionou abrir.") e elas saiam no meio da leitura, com a legenda
        "Figura 2.2 - Pagina de download" sozinha logo depois. A tela nao
        aparecia: `_figuras_da_foto` so ve a tinta que o texto do OCR NAO
        cobre. Aqui, entre a legenda e a linha de texto corrido mais proxima
        (acima dela; abaixo, se acima nao houver espaco), o que tem tinta e a
        figura -- com tudo o que o OCR leu dentro dela.
        """
        corpo = self.tamanho_corpo
        altura_pag = pagina.rect.height

        def leitura(k):
            # Texto corrido (ou titulo, legenda, cabecalho): a figura para nele.
            tipo, fileira = tipos[k], fileiras[k]
            caixa = fileira["caixa"]
            if tipo in ("prosa", "legenda", "margem"):
                return True
            # Titulo de verdade e numerado ou comeca na margem; a palavra
            # grande dentro da tela ("python", "windows") nao para a figura.
            if tipo == "titulo":
                return bool(_RE_TITULO_NUMERADO.match(fileira["texto"])
                            or margem is None or caixa[0] <= margem + corpo * 0.6)
            # A ultima linha do paragrafo e curta, mas comeca na margem e tem
            # a letra do texto.
            return (tipo == "outra" and margem is not None
                    and caixa[0] <= margem + corpo * 0.6
                    and caixa[3] - caixa[1] >= altura_prosa * 0.75
                    and len(fileira["texto"]) >= 12
                    and _fracao_de_letras(fileira["texto"]) >= 0.7)

        figuras, usadas = [], set()
        for i, tipo in enumerate(tipos):
            if tipo != "legenda" or not _RE_LEGENDA_DE_FIGURA.match(fileiras[i]["texto"]):
                continue
            legenda = fileiras[i]["caixa"]
            for passo in (-1, 1):
                j, dentro = i + passo, []
                while 0 <= j < len(fileiras) and j not in usadas and not leitura(j):
                    dentro.append(j)
                    j += passo
                if passo < 0:
                    topo = fileiras[j]["caixa"][3] if j >= 0 else altura_pag * 0.06
                    base = legenda[1]
                else:
                    topo = legenda[3]
                    base = fileiras[j]["caixa"][1] if j < len(fileiras) else altura_pag * 0.95
                if base - topo < max(30.0, corpo * 3):
                    continue
                caixa = self._tinta_na_faixa(pagina, topo + 1, base - 1)
                if caixa is None or any(_area_comum(caixa, o) > 0 for o in ocupadas):
                    continue
                linhas = [l for k in dentro for l in fileiras[k]["linhas"]]
                figuras.append({"bbox": caixa, "consumidos": [{"lines": linhas}] if linhas else []})
                usadas.update(dentro)
                break
        return figuras

    def _tinta_na_faixa(self, pagina, topo, base):
        """Caixa do que esta impresso na foto da pagina entre `topo` e `base`,
        na largura da coluna de texto -- ou None se a faixa esta em branco."""
        coluna = self._coluna_pagina
        if not coluna or base - topo < 4:
            return None
        x0 = max(0.0, coluna[0] - 20)
        x1 = min(pagina.rect.width, coluna[1] + 20)
        escala = 0.5
        try:
            pix = pagina.get_pixmap(matrix=fitz.Matrix(escala, escala),
                                    clip=fitz.Rect(x0, topo, x1, base),
                                    colorspace=fitz.csGRAY, alpha=False)
        except Exception:
            return None
        dados, passo, largura_px = pix.samples, pix.stride, pix.width
        tinta = bytes(1 if v < 190 else 0 for v in range(256))
        linhas_com_tinta, esquerda, direita = [], largura_px, -1
        for y in range(pix.height):
            linha = dados[y * passo:y * passo + largura_px].translate(tinta)
            if linha.count(1) >= 2:
                linhas_com_tinta.append(y)
                esquerda = min(esquerda, linha.find(1))
                direita = max(direita, linha.rfind(1))
        if (len(linhas_com_tinta) < max(4, pix.height * 0.15)
                or (linhas_com_tinta[-1] - linhas_com_tinta[0]) / escala < 20):
            return None
        return (x0 + esquerda / escala, topo + linhas_com_tinta[0] / escala,
                x0 + (direita + 1) / escala, topo + (linhas_com_tinta[-1] + 1) / escala)

    def _codigo_do_escaneado(self, fileiras, tipos, altura_prosa, margem, livres):
        """Caixas dos trechos de codigo e das tabelas da pagina escaneada.

        Um trecho e uma sequencia de fileiras seguidas, sem prosa no meio,
        que o livro DESTACA do texto: recuadas em relacao a margem (a
        listagem e recuada; a ultima linha de um paragrafo, nao), centradas
        ("True or False and not True" no meio da coluna) ou com celulas lado
        a lado (tabela). Fileira de codigo curta entra mesmo sem recuo. As
        linhas sem cara de codigo ("break", "True", o "whHe True:" que o OCR
        estragou) entram quando estao no meio do trecho e recuadas como ele.
        O trecho vale se ao menos um terco das fileiras e codigo, se abre com
        o comentario da listagem ("# Programa 11.4"), se e uma tabela
        (legenda "Tabela N" logo acima; quase toda fileira com tres celulas;
        ou, na continuacao sem legenda, recuada e com as colunas alinhadas),
        ou se e um bloco centrado.
        """
        corpo = self.tamanho_corpo
        coluna = self._coluna_pagina or (min(f["caixa"][0] for f in fileiras),
                                         max(f["caixa"][2] for f in fileiras))
        largura_coluna = max(1.0, coluna[1] - coluna[0])
        meio_coluna = (coluna[0] + coluna[1]) / 2
        folga = max(corpo * 1.6, altura_prosa * 1.2)
        celulas = [_celulas_da_fileira(f, corpo) for f in fileiras]
        centradas = set()
        grupos, atual, tabela_aberta = [], [], False
        for k, fileira in enumerate(fileiras):
            tipo, caixa, texto = tipos[k], fileira["caixa"], fileira["texto"]
            if tipo == "legenda":
                tabela_aberta = bool(_RE_LEGENDA_DE_TABELA_OCR.match(texto))
            recuada = margem is None or caixa[0] >= margem + corpo * 0.6
            largura = caixa[2] - caixa[0]
            curta = largura <= largura_coluna * 0.6
            tamanho = max((_tamanho_tipico(l) for l in fileira["linhas"]), default=0.0)
            if (margem is not None and recuada and largura <= largura_coluna * 0.7
                    and abs((caixa[0] + caixa[2]) / 2 - meio_coluna) <= max(corpo, largura_coluna * 0.04)
                    and tamanho <= corpo * 1.05 and tipo in ("codigo", "outra", "titulo")):
                centradas.add(k)
            # Frase do texto que so PARECE recuada: o escaneado come as
            # primeiras letras da linha junto da lombada ("-antagem e que se
            # trocarmos L para:", de "A vantagem").
            frase = _tem_cara_de_frase(texto)
            # O codigo do livro vem em negrito: "True" sozinho na linha nao e
            # titulo. Titulo de verdade e numerado ("3.3.3 Expressoes").
            neutra = tipo == "outra" or (tipo == "titulo" and not _RE_TITULO_NUMERADO.match(texto))
            # A ultima linha do paragrafo comeca onde a linha de cima comecou;
            # a do item de lista ("4. A sintaxe do super() e diferente... /
            # classe como parametro:"), um pouco depois do numero.
            if neutra and k > 0 and tipos[k - 1] == "prosa":
                recuo = caixa[0] - fileiras[k - 1]["caixa"][0]
                if (abs(recuo) <= 3 or (0 < recuo <= corpo * 2.5
                                        and _RE_MARCADOR.match(fileiras[k - 1]["texto"]))):
                    neutra = False
            entra = k in livres and (
                (tipo == "codigo" and (recuada or curta))
                or (neutra and recuada and not _RE_MARCADOR.match(texto)
                    and (tabela_aberta or not frase))
                or (celulas[k] >= 2 and tipo in ("codigo", "outra", "titulo"))
                or k in centradas)
            if atual and (not entra or caixa[1] - fileiras[atual[-1]]["caixa"][3] > folga):
                grupos.append(atual)
                atual = []
            if entra:
                atual.append(k)
            elif tipo != "legenda":
                tabela_aberta = False
        if atual:
            grupos.append(atual)
        caixas = []
        for grupo in grupos:
            # Indice remissivo ("tuplas, 130", "TypeError, 236"): os numeros de
            # pagina dao cara de codigo a linha, mas e texto do livro. A
            # tabela so de numeros ("1   10,00") tambem tem essa forma; o
            # indice tem as palavras.
            pedacos = [_texto_da_linha(l).strip() for k in grupo for l in fileiras[k]["linhas"]]
            de_indice = [t for t in pedacos if _RE_ENTRADA_DE_INDICE.match(t)]
            if (len(pedacos) >= 4 and len(de_indice) >= len(pedacos) * 0.6
                    and sum(1 for t in de_indice if any(c.isalpha() for c in t)) >= len(pedacos) * 0.3):
                continue
            fortes = sum(1 for k in grupo if tipos[k] == "codigo")
            com_celulas = sum(1 for k in grupo if celulas[k] >= 2)
            anterior = grupo[0] - 1
            # Sem legenda, a tabela precisa de tres colunas: duas colunas lado
            # a lado sao tambem o indice remissivo.
            com_tres = sum(1 for k in grupo if celulas[k] >= 3)
            # Tabela sem legenda e RECUADA do texto. O indice remissivo, em
            # duas colunas, nao tem prosa na pagina (margem None).
            recuado = margem is not None and all(
                fileiras[k]["caixa"][0] >= margem + corpo * 0.6 for k in grupo)
            # A continuacao da tabela na pagina seguinte, ou a tabela que o
            # programa imprime: celulas lado a lado e colunas alinhadas de uma
            # fileira para a outra. O cabecalho fica de fora da conta: o
            # titulo da coluna vem centrado ("Descricao") ou junto do outro
            # ("Regiao Numero de Estados").
            corpo_da_tabela = grupo[1:]
            continuacao = (recuado and len(corpo_da_tabela) >= 2
                           and all(celulas[k] >= 2 for k in corpo_da_tabela)
                           and _colunas_alinhadas([fileiras[k] for k in corpo_da_tabela], corpo))
            # O rastreamento ("salario | base | imposto" e, embaixo, so os
            # valores que mudaram): cabecalho de tres colunas e o resto dentro
            # da largura dele.
            cabeca = fileiras[grupo[0]]["caixa"]
            sob_cabecalho = (recuado and len(grupo) >= 2 and celulas[grupo[0]] >= 3
                             and all(fileiras[k]["caixa"][0] >= cabeca[0] - corpo
                                     and fileiras[k]["caixa"][2] <= cabeca[2] + corpo
                                     for k in grupo[1:]))
            tabela = ((anterior >= 0 and tipos[anterior] == "legenda"
                       and _RE_LEGENDA_DE_TABELA_OCR.match(fileiras[anterior]["texto"])
                       and com_celulas >= 2)
                      or (len(grupo) >= 3 and com_tres >= len(grupo) * 0.6)
                      or (len(grupo) >= 2 and com_tres == len(grupo))
                      or continuacao or sob_cabecalho)
            centrado = all(k in centradas for k in grupo) and (len(grupo) >= 2 or fortes)
            # A listagem do livro abre com o comentario ("# Programa 11.4 -
            # Consulta"); o resto dela, com as palavras estragadas pelo OCR
            # ("lMport sqlite3", "wtth closing(...)"), ja entrou por estar
            # recuada como ele.
            listagem = len(grupo) >= 2 and bool(_RE_COMENTARIO_DO_OCR.match(fileiras[grupo[0]]["texto"]))
            if not (tabela or centrado or listagem):
                if fortes == 0 or fortes * 3 < len(grupo):
                    continue
                if len(grupo) == 1 and not _codigo_sem_duvida(fileiras[grupo[0]]["texto"]):
                    continue
            caixa = fileiras[grupo[0]]["caixa"]
            for k in grupo[1:]:
                caixa = _uniao(caixa, fileiras[k]["caixa"])
            caixas.append(caixa)
        return caixas

    def _figuras_embutidas(self, blocos_imagem, largura_pag, altura_pag) -> List[dict]:
        """Imagens do arquivo, ja sem icone nem marca d'agua e ja fundidas."""
        candidatas = []
        for bloco in blocos_imagem:
            caixa = tuple(float(v) for v in bloco["bbox"])
            largura_pt = caixa[2] - caixa[0]
            altura_pt = caixa[3] - caixa[1]
            if largura_pt < _FIGURA_MIN_PT or altura_pt < _FIGURA_MIN_PT:
                continue
            px_l = int(bloco.get("width") or 0)
            px_a = int(bloco.get("height") or 0)
            if px_l and px_a and (px_l < _IMAGEM_MIN_PX or px_a < _IMAGEM_MIN_PX):
                continue
            # Papel de parede e moldura de pagina: nunca sao a ilustracao.
            if largura_pt * altura_pt > largura_pag * altura_pag * _FIGURA_MAX_FRACAO:
                continue
            if _assinatura_imagem(caixa, bloco) in self.imagens_recorrentes:
                continue
            candidatas.append((caixa, None))

        return [{"bbox": grupo["bbox"], "consumidos": []}
                for grupo in _agrupar_caixas(candidatas, _FOLGA_UNIAO)]

    _RE_PALAVRA_DE_ROTULO = re.compile(r"[^\W_]+")

    def _rotulos_da_imagem(self, blocos_texto, caixa, ja_usados):
        """Rotulos de grafico escritos POR CIMA da imagem (eixos, nomes das
        series, palavras nas caixas de um fluxograma): (blocos, caixa da
        figura com eles) ou ([], caixa).

        O PDF guarda o grafico como imagem e as palavras dele como texto
        solto. A figura e um recorte da pagina, entao as palavras ja aparecem
        nela -- e apareciam DE NOVO como paragrafos soltos antes da legenda
        ("PIB per capita", "Satisfação de vida"): 92 das 200 figuras de um
        livro de aprendizado de maquina.

        Prova exigida de cada bloco, para nao engolir texto do livro:
          * fica dentro da imagem ou colado na borda dela (o titulo do eixo
            fica do lado de fora, a menos de uma linha e meia);
          * e rotulo: linhas de ate cinco palavras, nada de legenda
            ("Figura 1-2.") nem de codigo;
          * tem letra de rotulo: menor que a do corpo ou de outra familia.
        Um paragrafo de verdade por cima da imagem cancela tudo: ali a imagem
        e fundo, e o texto e do livro. Os rotulos nao somem: vao como texto
        da figura (busca e voz).
        """
        corpo = self.tamanho_corpo or 10.0
        familia_corpo = getattr(self, "fonte_corpo", "") or ""
        folga = corpo * 1.5
        perto = (caixa[0] - folga, caixa[1] - folga, caixa[2] + folga, caixa[3] + folga)

        def letra_de_rotulo(span):
            if (span.get("size") or corpo) <= corpo * 0.93:
                return True
            return bool(familia_corpo) and _familia_fonte(span.get("font", "")) != familia_corpo

        rotulos, chars = [], 0
        for bloco in blocos_texto:
            bbox = bloco.get("bbox")
            if id(bloco) in ja_usados or not bbox or _fracao_dentro(bbox, perto) < 0.8:
                continue
            textos = [_texto_da_linha(l).strip() for l in bloco.get("lines", [])]
            textos = [t for t in textos if t]
            if not textos:
                continue
            spans = [s for l in bloco.get("lines", []) for s in l.get("spans", [])
                     if (s.get("text") or "").strip()]
            # Palavras, nao pedacos: "Brasil — México" (a fileira que o
            # leitor de tabela montou com os nomes do grafico) sao duas.
            if (all(len(self._RE_PALAVRA_DE_ROTULO.findall(t)) <= 5 for t in textos)
                    and not any(_RE_LEGENDA.match(t) for t in textos)
                    and not any(_eh_mono(s) for s in spans)
                    and all(letra_de_rotulo(s) for s in spans)):
                rotulos.append(bloco)
                chars += sum(len(t) for t in textos)
            elif _fracao_dentro(bbox, caixa) >= 0.5:
                return [], caixa
        if not rotulos or chars > _MAX_CHARS_FIGURA:
            return [], caixa
        for bloco in rotulos:
            caixa = _uniao(caixa, tuple(bloco["bbox"]))
        return rotulos, caixa

    def _figuras_vetoriais(self, pagina, blocos_texto, ocupadas,
                           largura_pag, altura_pag) -> List[dict]:
        """Diagramas desenhados com tracos, e nao com uma imagem.

        Fluxograma, grafico de barras, esquema de arquitetura, arvore de
        diretorios com setas: o extrator de texto so ve os ROTULOS, e ate aqui
        eles caiam soltos no meio da prosa -- palavras sem frase entre dois
        paragrafos. Rasterizando a regiao inteira o desenho volta completo e
        os rotulos saem do fluxo de texto.

        Os limiares sao conservadores porque o erro caro e o oposto: virar
        imagem um paragrafo que tinha uma caixa de fundo atras dele custaria o
        reflow, a busca e o grifo daquele trecho.
        """
        try:
            desenhos = _desenhos_da_pagina(pagina)
        except Exception:
            return []
        if not desenhos or len(desenhos) > _MAX_TRACOS:
            return []

        tracos = []
        for desenho in desenhos:
            retangulo = desenho.get("rect")
            if retangulo is None:
                continue
            largura_pt = float(retangulo.width)
            altura_pt = float(retangulo.height)
            # Filete, sublinhado, regua de tabela e borda de celula.
            if largura_pt < _TRACO_MIN_PT or altura_pt < _TRACO_MIN_PT:
                continue
            # Moldura da pagina inteira.
            if (largura_pt > largura_pag * 0.95 and altura_pt > altura_pag * 0.95):
                continue
            if _eh_fundo_de_texto(desenho, largura_pt, altura_pt, largura_pag,
                                  self.tamanho_corpo):
                continue
            tracos.append(((float(retangulo.x0), float(retangulo.y0),
                            float(retangulo.x1), float(retangulo.y1)), None))

        figuras = self._diagramas_com_legenda(desenhos, blocos_texto, ocupadas, largura_pag)
        if figuras:
            ocupadas = list(ocupadas) + [f["bbox"] for f in figuras]
        if len(tracos) < 2:
            return figuras

        for grupo in _agrupar_caixas(tracos, _FOLGA_UNIAO):
            caixa = grupo["bbox"]
            largura_pt = caixa[2] - caixa[0]
            altura_pt = caixa[3] - caixa[1]
            if largura_pt < _FIGURA_VETOR_MIN_PT or altura_pt < _FIGURA_VETOR_MIN_PT:
                continue
            if largura_pt * altura_pt > largura_pag * altura_pag * _FIGURA_MAX_FRACAO:
                continue
            # Ja coberto por uma imagem embutida: o desenho ali por cima e
            # seta ou moldura da propria figura.
            if any(_fracao_dentro(caixa, area) > 0.7 for area in ocupadas):
                continue

            dentro, chars, mono = self._texto_na_area(blocos_texto, caixa)
            if dentro:
                # Engolir texto exige prova de que aquilo e mesmo um desenho.
                if grupo["partes"] < _MIN_TRACOS_COM_TEXTO:
                    continue
                if chars > _MAX_CHARS_FIGURA or mono > _MAX_MONO_FIGURA:
                    continue
            figuras.append({"bbox": caixa, "consumidos": dentro})
        return figuras

    def _diagramas_com_legenda(self, desenhos, blocos_texto, ocupadas, largura_pag):
        """Diagramas desenhados logo ACIMA de uma legenda "Figura N: ...".

        O diagrama de pilha, de estados ou de objetos e feito de caixas
        pequenas, setas finas e rotulos em letra de codigo, alguns FORA das
        caixas: nenhum grupo de tracos passava nos limiares de
        `_figuras_vetoriais`, e os rotulos saiam como paragrafos soltos
        ("line1", "'Bing tiddle '", "1") antes da legenda.

        Prova exigida para tirar os rotulos do texto:
          * a legenda de figura esta logo abaixo;
          * ha pelo menos cinco tracos encadeados subindo a partir dela;
          * todo texto dessa faixa e rotulo (linha de ate cinco palavras) --
            uma linha de prosa ali dentro cancela tudo.
        Os rotulos nao somem: vao como texto da figura (busca e voz).
        """
        corpo = self.tamanho_corpo or 10.0
        linhas = [(l, b) for b in blocos_texto for l in b.get("lines", [])
                  if l.get("bbox") and _texto_da_linha(l).strip()]
        caixas_de_traco = []
        for desenho in desenhos:
            r = desenho.get("rect")
            if r is None:
                continue
            # Regua da largura da pagina (cabecalho, tabela) nao e diagrama.
            if r.width > largura_pag * 0.6 and r.height < 3:
                continue
            if r.width > largura_pag * 0.95:
                continue
            caixas_de_traco.append((float(r.x0), float(r.y0), float(r.x1), float(r.y1)))
        if len(caixas_de_traco) < 5:
            return []
        figuras = []
        for legenda, bloco_da_legenda in linhas:
            if not _RE_LEGENDA_DE_DIAGRAMA.match(_texto_da_linha(legenda)):
                continue
            chao = legenda["bbox"][1]
            topo = chao
            usados = []
            for caixa in sorted((c for c in caixas_de_traco if c[3] <= chao + 2),
                                key=lambda c: -c[3]):
                # Entre a legenda e o desenho cabe um respiro maior do que
                # entre as pecas do proprio desenho.
                folga = corpo * 3.0 if not usados else max(12.0, corpo * 1.5)
                if caixa[3] < topo - folga:
                    break
                usados.append(caixa)
                topo = min(topo, caixa[1])
            if len(usados) < 5 or chao - topo < corpo * 2:
                continue
            regiao = (min(c[0] for c in usados), topo, max(c[2] for c in usados), chao)
            rotulos, prosa = [], False
            for bloco in blocos_texto:
                if bloco is bloco_da_legenda:
                    continue
                dentro = [l for l in bloco.get("lines", []) if _texto_da_linha(l).strip()
                          and topo - 2 <= (l["bbox"][1] + l["bbox"][3]) / 2 <= chao]
                if not dentro:
                    continue
                todas = [l for l in bloco.get("lines", []) if _texto_da_linha(l).strip()]
                if (len(dentro) != len(todas)
                        or any(len(_texto_da_linha(l).split()) > 5 for l in dentro)):
                    prosa = True
                    break
                rotulos.append(bloco)
            if prosa or not rotulos:
                continue
            if sum(len(_texto_da_linha(l)) for b in rotulos for l in b["lines"]) > _MAX_CHARS_FIGURA:
                continue
            for bloco in rotulos:
                regiao = _uniao(regiao, bloco["bbox"])
            # O rotulo pousado em cima da primeira caixa ("dict", "Point"):
            # letra menor que a do texto, curto e dentro da largura do desenho.
            for bloco in blocos_texto:
                if bloco is bloco_da_legenda or bloco in rotulos:
                    continue
                todas = [l for l in bloco.get("lines", []) if _texto_da_linha(l).strip()]
                if todas and all(
                        topo - corpo * 2 <= (l["bbox"][1] + l["bbox"][3]) / 2 < topo
                        and regiao[0] <= (l["bbox"][0] + l["bbox"][2]) / 2 <= regiao[2]
                        and len(_texto_da_linha(l).split()) <= 3
                        and all((sp.get("size") or corpo) <= corpo * 0.93
                                for sp in l.get("spans", []) if (sp.get("text") or "").strip())
                        for l in todas):
                    rotulos.append(bloco)
                    regiao = _uniao(regiao, bloco["bbox"])
            if any(_fracao_dentro(regiao, area) > 0.7 for area in ocupadas):
                continue
            figuras.append({"bbox": regiao, "consumidos": rotulos, "rotulos": True})
        return figuras

    def _texto_na_area(self, blocos_texto, caixa):
        """(blocos contidos, caracteres, fracao monoespacada) dentro da caixa."""
        dentro = []
        chars = mono = 0
        for bloco in blocos_texto:
            if _fracao_dentro(bloco["bbox"], caixa) < 0.8:
                continue
            dentro.append(bloco)
            for linha in bloco.get("lines", []):
                for span in linha.get("spans", []):
                    n = len(span.get("text", ""))
                    chars += n
                    if _eh_mono(span):
                        mono += n
        return dentro, chars, (mono / chars if chars else 0.0)

    def _rasterizar(self, pagina, caixa, folga: float = 3.0) -> Optional[Bloco]:
        """Desenha a regiao da pagina como PNG.

        Rasterizar em vez de reaproveitar os bytes embutidos resolve de uma so
        vez quatro problemas: transparencia com mascara (que sairia como
        retangulo preto), figura fatiada em varios XObjects, rotulo de eixo
        escrito em texto por cima do grafico, e desenho puramente vetorial --
        que nem bytes tem.
        """
        try:
            alvo = fitz.Rect(caixa)
            alvo = fitz.Rect(alvo.x0 - folga, alvo.y0 - folga,
                             alvo.x1 + folga, alvo.y1 + folga) & pagina.rect
            if alvo.is_empty or alvo.width < 4 or alvo.height < 4:
                return None
            # Resolucao proporcional ao tamanho de exibicao: uma figura
            # estreita precisa de mais aumento que uma de pagina inteira para
            # chegar legivel a tela.
            escala = min(_FIGURA_ESCALA_MAX,
                         max(1.0, _FIGURA_PX_ALVO / max(1.0, alvo.width)))
            pix = pagina.get_pixmap(matrix=fitz.Matrix(escala, escala), clip=alvo)
            return Bloco("imagem", imagem=_png(pix),
                         largura_img=pix.width, altura_img=pix.height)
        except Exception as erro:
            print(f"[Reflow] Falha ao rasterizar figura: {erro}")
            return None

    def pagina_inteira(self, numero: int, escala: float = 2.2):
        """A pagina como imagem, sem refluir.

        Serve a HQ e revista: ali a diagramacao E o conteudo, e remontar o
        texto em coluna destruiria a obra em vez de melhorar a leitura.
        """
        try:
            pagina = self.doc.load_page(numero)
            pix = pagina.get_pixmap(matrix=fitz.Matrix(escala, escala))
            return Bloco("imagem", imagem=_png(pix),
                         largura_img=pix.width, altura_img=pix.height)
        except Exception as erro:
            print(f"[Reflow] Falha ao renderizar pagina inteira: {erro}")
            return None

    def _recortar(self, pagina, bbox, escala: float = 3.0) -> Optional[Bloco]:
        """Recorta um pedaco da pagina original como imagem em tons de cinza.

        Sai em cinza de proposito: a interface usa o desenho como mascara e o
        pinta com a cor do tema, senao um titulo preto sobre papel branco
        apareceria como um retangulo claro no meio da leitura escura.
        """
        try:
            retangulo = fitz.Rect(bbox)
            folga = 2
            retangulo = fitz.Rect(retangulo.x0 - folga, retangulo.y0 - folga,
                                  retangulo.x1 + folga, retangulo.y1 + folga)
            pix = pagina.get_pixmap(matrix=fitz.Matrix(escala, escala),
                                    clip=retangulo, colorspace=fitz.csGRAY)
            if pix.width < 4 or pix.height < 4:
                return None
            altura_pt = max(1.0, retangulo.height)
            png = _png(pix)
            if self.camada_ocr or self.escaneado_com_texto:
                png = _limpar_papel(pix) or png
            return Bloco("imagem", imagem=png,
                         largura_img=pix.width, altura_img=pix.height,
                         recolorir=True,
                         altura_em_corpos=altura_pt / max(1.0, self.tamanho_corpo))
        except Exception as erro:
            print(f"[Reflow] Falha ao recortar bloco ilegivel: {erro}")
            return None

    def _renderizar_pagina(self, pagina, escala: float = 2.0) -> Optional[Bloco]:
        try:
            pix = pagina.get_pixmap(matrix=fitz.Matrix(escala, escala))
            return Bloco("imagem", imagem=_png(pix),
                         largura_img=pix.width, altura_img=pix.height)
        except Exception:
            return None
