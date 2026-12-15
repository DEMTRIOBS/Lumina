# tools/verificar_motor.py
"""Passa o motor de leitura por livros de verdade e aponta sinais de texto
estragado -- sem olhar para nenhum livro em particular.

Cada detector procura um defeito que o leitor PERCEBE: paragrafo cortado no
meio da frase, hifen de fim de linha que sobrou, cabecalho repetido, numero
solto, titulo que virou paragrafo... Nenhum deles prova um defeito sozinho
(um poema tem linhas curtas de proposito); o que importa e a contagem por
livro e a comparacao entre duas versoes do motor.

Uso:
    python tools/verificar_motor.py livro.pdf [outro.pdf ...]
    python tools/verificar_motor.py pasta_de_livros         (todo .pdf e .epub da pasta)
    python tools/verificar_motor.py livro.pdf --passo 1     (escaneado: todas as paginas)
    python tools/verificar_motor.py --biblioteca            (todos os livros da estante)
    python tools/verificar_motor.py --biblioteca --json saida.json
    python tools/verificar_motor.py --comparar antes.json depois.json

A biblioteca e aberta SO PARA LEITURA e o motor roda com a pasta de dados
apontada para uma pasta temporaria: nada do usuario e alterado.
"""
import collections
import glob
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import unicodedata

FIM_DE_FRASE = '.!?:;…"”’»)]—–'
HIFEN_INVISIVEL = chr(0xAD)
_RE_HIFEN_SOLTO = re.compile(r"[a-zà-ÿ]{2,}- [a-zà-ÿ]{2,}")
_RE_SO_NUMERO = re.compile(r"^[\d\s.,:%/()\-–—]+$")
# Separador de cena do romance ("...", "* * *", "~"): e do livro, nao defeito.
_RE_SEPARADOR_DE_CENA = re.compile(r"^[\s.…*·•~#◆◇❖⁂—–-]{1,12}$")
_RE_TITULO_NUMERADO = re.compile(r"^\d{1,2}(\.\d{1,2}){1,3}\.?\s+[A-ZÀ-Ý]")
_RE_CAPITULO = re.compile(r"^(cap[ií]tulo|chapter|parte|ap[êe]ndice)\s+[\dIVXLC]+\b", re.I)
_RE_ESPACO_PONTUACAO = re.compile(r"[a-zà-ÿ] [,;](\s|$)|[a-zà-ÿ] \.(\s|$)")
_RE_PALAVRA = re.compile(r"[A-Za-zÀ-ÿ]+")
_RE_LIXO = re.compile("[" + chr(0xFFFD) + chr(0xE000) + "-" + chr(0xF8FF) + "]|[" + chr(0) + "-" + chr(8) + chr(11) + chr(12) + chr(14) + "-" + chr(31) + "]|" + r"\(cid:\d+\)")
_RE_COLADAS = re.compile(r"[a-zà-ÿ]{3,}(?:[,;!?][A-Za-zÀ-ÿ]{3,}|\.[A-ZÀ-Ý][a-zà-ÿ]{2,}\s)")
_RE_DUPLICADO = re.compile(r"^((?:[–—-] ?\w[\w ,']{0,28}?[\w,])|(?:\w[\w ,']{3,28}?[\w,]))\s?\1(\s|\w)")
_RE_FIM_COM_PAGINA = re.compile(r"(\.\s?){3,}\s*\d{1,4}$|\s\d{1,4}$|\s[ivxlc]{1,6}$")
_RE_HTML = re.compile(r"^\s*<(!doctype|/?[a-z][a-z0-9]*)(\s[^>]*)?>", re.I)
_RE_MARCADOR = re.compile(r"^(\d{1,3}[.)]|[a-zA-Z][.)]|[•·▪■◦●○*–—-])\s*$")
_RE_CODIGO = re.compile(r"^\s*(def |class |import |from \w+ import |function |var |let |const |return |"
                        r"SELECT |INSERT |UPDATE |CREATE |</?\w+[ >]|[{}]\s*$|.*;\s*$)")
TIPOS_DE_TEXTO = ("paragrafo", "lista", "citacao", "nota", "aviso")

DESCRICAO = {
    "frase_cortada": "paragrafo termina no meio da frase e o seguinte comeca em minuscula",
    "fragmento": "paragrafo de uma ou duas palavras, sem pontuacao",
    "hifen_solto": "hifen de fim de linha que sobrou no meio da palavra (pala- vra)",
    "numero_solto": "paragrafo que e so um numero",
    "repetido": "mesmo trecho curto em muitas paginas (cabecalho ou rodape que escapou)",
    "titulo_perdido": "linha com cara de titulo (numerada ou CAPITULO N) classificada como texto",
    "titulo_longo": "titulo comprido demais ou com varias frases (paragrafo que virou titulo)",
    "titulo_minusculo": "titulo que comeca em minuscula (pedaco de frase)",
    "maiusculas": "linha curta toda em maiusculas classificada como paragrafo",
    "lixo": "caractere invalido ou resto de codificacao",
    "hifen_invisivel": "hifen condicional (U+00AD) que sobrou no texto ou no codigo",
    "palavra_gigante": "palavra com mais de 34 letras (palavras coladas)",
    "coladas": "pontuacao colada na palavra seguinte, varias vezes no paragrafo",
    "espaco_pontuacao": "espaco antes de virgula ou ponto",
    "marcador_vazio": "item de lista so com o marcador",
    "vazio": "bloco de texto vazio",
    "legenda_orfa": "legenda sem figura, tabela ou codigo por perto",
    "prosa_no_codigo": "bloco de codigo que parece prosa",
    "codigo_na_prosa": "paragrafo que parece codigo",
    "pagina_vazia": "pagina sem nenhum bloco (fora capa e paginas em branco)",
    "duplicado": "comeco do paragrafo escrito duas vezes (capitular ou versalete duplicado)",
    "erro": "o motor falhou na pagina",
    "texto_sumido": "mais de 8% das palavras da pagina original nao aparecem na saida do motor",
}

_RE_TOKEN = re.compile(r"\w+")
# Faixa de cima e de baixo da folha que nao entra na conta: e onde moram o
# cabecalho e o rodape, que o motor tira de proposito.
FAIXA_DE_MARGEM = 0.09
PERDA_ACEITA = 0.08
MINIMO_DE_PALAVRAS = 40


def _normal(texto):
    # "ﬁ" da pagina e "fi" do motor sao a mesma coisa.
    return unicodedata.normalize("NFKC", texto.replace(HIFEN_INVISIVEL, "")).lower()


def palavras_sumidas(palavras, altura, blocos):
    """Compara as palavras da pagina original com a saida do motor.

    `palavras`: [(y0, y1, texto), ...] como a pagina as entrega; `blocos`:
    [[tipo, nivel, texto], ...] do motor. Devolve (quantas palavras contam,
    lista das que sumiram).

    Nao conta o que esta na faixa do cabecalho e do rodape, nem os numeros
    (a numeracao das listagens sai de proposito), nem a palavra que so mudou
    de forma: a hifenizada que o motor colou ("exem-" + "plo") e o endereco
    que ele juntou aparecem dentro do texto sem os espacos.
    """
    em_cima, em_baixo = altura * FAIXA_DE_MARGEM, altura * (1 - FAIXA_DE_MARGEM)
    brutas = collections.Counter()
    for y0, y1, texto in palavras:
        if not em_cima <= (y0 + y1) / 2 <= em_baixo:
            continue
        brutas.update(t for t in _RE_TOKEN.findall(_normal(texto))
                      if len(t) > 1 and not t.isdigit())
    saida = _normal(" ".join(b[2] or "" for b in blocos))
    falta = brutas - collections.Counter(_RE_TOKEN.findall(saida))
    grudado = re.sub(r"[\W_]+", "", saida)
    return sum(brutas.values()), [t for t in sorted(falta.elements())
                                  if t.replace("_", "") not in grudado]


def perda_da_pagina(palavras, altura, blocos):
    """(quantas palavras contam, quantas sumiram, amostra das sumidas)."""
    total, sumidas = palavras_sumidas(palavras, altura, blocos)
    return total, len(sumidas), " ".join(sumidas)[:140]


def perdas_do_livro(por_pagina):
    """`por_pagina`: {numero: (total, [palavras sumidas])}. Devolve
    {numero: [total, sumidas, amostra]} so das paginas com perda.

    A palavra que some em muitas paginas do livro e elemento repetido que o
    motor tira de proposito (marca-d'agua com o nome do comprador, cabecalho
    fora da faixa): nao conta como perda.
    """
    onde = collections.Counter()
    for _total, sumidas in por_pagina.values():
        onde.update(set(sumidas))
    limite = max(5, len(por_pagina) // 20)
    saida = {}
    for numero, (total, sumidas) in por_pagina.items():
        restam = [t for t in sumidas if onde[t] < limite]
        if restam:
            saida[numero] = [total, len(restam), " ".join(restam)[:140]]
    return saida


_RE_PALAVRA_MINUSCULA = re.compile(r"^[a-zà-ÿ]+[\s,;]")
_RE_RESTO_DE_ENDERECO = re.compile(r"\S/\s")
_RE_ENTRADA_PONTILHADA = re.compile(r"(?:\.\s?){4,}\s*\d{1,4}$")


# Data, assinatura ou credito: "Outubro de 2026", "Napoleao Bonaparte, 1812",
# "(c) Fulano, 2024", "Lisboa 1913 -- Novembro 3".
_RE_DATA_OU_CREDITO = re.compile(r"(?<!\d)(1[0-9]|20)\d\d(?!\d)|^©")
# Entrada de indice remissivo: "Xiaotong, Wang, 64".
_RE_ENTRADA_DE_INDICE = re.compile(r",\s\d{1,4}(?:[-–]\d{1,4})?$")
# Pagina de creditos / ficha catalografica: tudo ali e linha curta e codigo.
_RE_FICHA = re.compile(r"\bISBN\b|\bCDD\b|\bCDU\b|\bCIP\b|[Ff]icha catalogr|"
                       r"Library of Congress|[Dd]ados [Ii]nternacionais de [Cc]ataloga")
# "Mayday Mayday Mayday", "Naomeusanguenaomeusangue...": tres repeticoes ou
# mais sao do autor; a capitular duplicada repete so uma vez.
_RE_TRES_VEZES = re.compile(r"(\w[\w ,']{1,28}?)\s?\1\s?\1")


def _minuscula_inicial(texto):
    for caractere in texto:
        if caractere.isalpha():
            return caractere.islower()
        if caractere.isdigit():
            return False
    return False


def _parece_prosa(texto):
    palavras = _RE_PALAVRA.findall(texto)
    if len(palavras) < 14:
        return False
    linhas = [linha for linha in texto.split("\n") if linha.strip()]
    codigo = sum(1 for linha in linhas if _RE_CODIGO.match(linha) or linha.startswith(("    ", "\t")))
    simbolos = sum(texto.count(c) for c in "{}()[]=<>;_#|\\/")
    return codigo == 0 and simbolos <= 2 and texto.rstrip()[-1:] in ".!?" and ", " in texto


def _pagina_de_sumario(blocos):
    """Pagina de sumario/indice: quase tudo e entrada curta, sem fim de frase.
    Ali, linha curta e numero no fim sao o esperado, nao defeito."""
    textos = [(b[2] or "").strip() for b in blocos if b[0] not in ("imagem", "tabela", "codigo")]
    textos = [t for t in textos if t]
    if len(textos) < 6:
        return False
    entradas = sum(1 for t in textos if len(t) <= 110 and t[-1] not in ".!?;:"
                   and (_RE_FIM_COM_PAGINA.search(t) or _RE_TITULO_NUMERADO.match(t)
                        or _RE_CAPITULO.match(t) or len(t) <= 60))
    return entradas >= 0.7 * len(textos)


def _vizinho(paginas, numero, passo):
    """Bloco da pagina vizinha que encosta nesta: o ultimo da anterior
    (passo -1) ou o primeiro da seguinte (+1). Avisos nao contam. Devolve
    ["?", 0, ""] quando a pagina vizinha existe no livro mas nao foi
    analisada (livro escaneado, lido por amostragem) e None quando nao ha
    pagina vizinha."""
    outra = str(int(numero) + passo)
    if outra not in paginas:
        numeros = [int(n) for n in paginas]
        return ["?", 0, ""] if min(numeros) < int(outra) < max(numeros) else None
    blocos = [b for b in paginas[outra] if b[0] not in ("aviso", "ERRO")]
    if not blocos:
        return None
    return blocos[-1] if passo < 0 else blocos[0]


# Criterios gerais de "isto e do livro, nao defeito do motor".
_RE_PROMPT = re.compile(r"^(?:\$|>>>|>|#|%|[A-Za-z]:\\[^ ]*>)\s")
_RE_CREDITO_DE_AUTOR = re.compile(r"^(?:by|por|de|di|von|par)\s+[A-ZÀ-Þ]")
_RE_NOME_DE_COMANDO = re.compile(
    r"^(?=.*[a-z0-9][-_.][a-z0-9])[a-z][a-z0-9_.-]*"
    r"(?:\s+(?:e|and|ou|or|[a-z][a-z0-9_.-]*[a-z0-9])){1,3}$")
_RE_HIFEN_SUSPENSO = re.compile(r"[^\W\d_]+-\s+(?:and|or|to|e|ou|a|und|oder|et|ou)\s+\w")
_RE_ASSINATURA_OU_MARCA = re.compile(r"^(?:[—–]\s?[A-ZÀ-Þ]|\*.+\*$|_.+_$)")
_RE_COMECO_DE_FORMULA = re.compile(
    r"^(?:\S{1,14}\s){0,2}\S{0,14}\s?[=<>≤≥≈]\s?\S")


def suspeitas_do_livro(paginas, render="", perdas=None):
    """`paginas`: {numero: [[tipo, nivel, texto], ...]}. Devolve a lista de
    (detector, pagina, trecho). `perdas`: {numero: [palavras, sumidas,
    amostra]} medido por `perda_da_pagina` ao rodar o motor."""
    achados = []

    def anotar(detector, pagina, texto):
        achados.append((detector, int(pagina), " ".join((texto or "").split())[:140]))

    for numero, (total, sumidas, amostra) in sorted((perdas or {}).items(), key=lambda par: int(par[0])):
        if total >= MINIMO_DE_PALAVRAS and sumidas > total * PERDA_ACEITA:
            anotar("texto_sumido", numero, "%d de %d palavras: %s" % (sumidas, total, amostra))

    vistos = collections.defaultdict(set)
    ordem = sorted(paginas, key=int)
    for numero in ordem:
        blocos = paginas[numero]
        sumario = _pagina_de_sumario(blocos)
        ficha = any(_RE_FICHA.search(b[2] or "") for b in blocos)
        # Primeiro bloco de texto da pagina que so continua a frase cortada
        # pela quebra de pagina ("(Instituto, " | "2026)."): nao e defeito do
        # motor, e a pagina do livro.
        continua_a_anterior = None
        textuais = [i for i, b in enumerate(blocos) if b[0] in TIPOS_DE_TEXTO and (b[2] or "").strip()]
        if textuais and not any(b[0] in ("imagem", "tabela", "codigo", "titulo")
                                for b in blocos[:textuais[0]]):
            antes = _vizinho(paginas, numero, -1)
            fim = ((antes[2] or "").strip()[-1:] if antes else "")
            if antes and antes[0] in TIPOS_DE_TEXTO and fim and fim not in ".!?:;…\"”»":
                continua_a_anterior = textuais[0]
        if not blocos and int(numero) > 0:
            anotar("pagina_vazia", numero, "")
        for indice, (tipo, nivel, texto) in enumerate(blocos):
            texto = texto or ""
            limpo = texto.strip()
            if tipo == "ERRO":
                anotar("erro", numero, limpo)
                continue
            if tipo in ("imagem", "tabela"):
                continue
            if not limpo:
                anotar("vazio", numero, tipo)
                continue
            if _RE_LIXO.search(limpo):
                anotar("lixo", numero, limpo)
            if HIFEN_INVISIVEL in limpo:
                posicao = limpo.index(HIFEN_INVISIVEL)
                anotar("hifen_invisivel", numero,
                       limpo[max(0, posicao - 30):posicao + 30].replace(HIFEN_INVISIVEL, "[SHY]"))
            proximo = blocos[indice + 1] if indice + 1 < len(blocos) else None
            anterior = blocos[indice - 1] if indice else None
            palavras = _RE_PALAVRA.findall(limpo)

            if tipo == "codigo":
                # Sessao de terminal ("$ git status" e a resposta do
                # programa, que vem em frases): e listagem mesmo.
                if _parece_prosa(limpo) and not _RE_PROMPT.match(limpo):
                    anotar("prosa_no_codigo", numero, limpo)
                continue
            if tipo == "legenda":
                # A figura pode ter ficado no fim da pagina anterior (ou no
                # comeco da seguinte): na leitura continua as duas se
                # encostam. Pagina vizinha fora da amostra conta como "nao
                # sei", e a legenda da ponta da pagina nao e acusada.
                antes = anterior or _vizinho(paginas, numero, -1)
                depois = proximo or _vizinho(paginas, numero, +1)
                perto = [b[0] for b in (antes, depois) if b]
                if not any(t in ("imagem", "tabela", "codigo", "legenda", "?") for t in perto):
                    anotar("legenda_orfa", numero, limpo)
                continue
            if tipo == "titulo":
                if len(limpo) > 170 or limpo.count(". ") >= 2:
                    anotar("titulo_longo", numero, limpo)
                elif (_minuscula_inicial(limpo) and len(palavras) > 2
                      and (_RE_PALAVRA_MINUSCULA.match(limpo) or _RE_RESTO_DE_ENDERECO.search(limpo))
                      # "by Lewis Carroll" (o credito na folha de rosto) e
                      # "git cherry-pick" (o nome do comando) sao titulos
                      # escritos assim mesmo.
                      and not _RE_CREDITO_DE_AUTOR.match(limpo)
                      and not _RE_NOME_DE_COMANDO.match(limpo)):
                    # "ai-jail, a jaula" e nome de ferramenta, escrito assim
                    # mesmo; pedaco de frase comeca por palavra comum, e o
                    # resto de endereco colado traz a barra ("blob/main/ o").
                    anotar("titulo_minusculo", numero, limpo)
                continue
            if tipo not in TIPOS_DE_TEXTO:
                continue

            # Rotulo que o livro repete de proposito em cada verbete
            # ("Utilizacao:", "Exemplo:") termina em dois-pontos; cabecalho
            # de pagina que vazou para o texto, nao.
            if (len(limpo) <= 60 and not sumario and not _RE_HTML.match(limpo)
                    and not limpo.endswith(":")):
                vistos[" ".join(limpo.lower().split())].add(int(numero))
            if any(len(p) > 34 and not _RE_TRES_VEZES.search(p.lower()) for p in palavras):
                anotar("palavra_gigante", numero, limpo)
            # (Hifen suspenso -- "single- and double-digit", "pre- e
            # pos-condicoes" -- e da lingua, nao sobra de quebra de linha.)
            solto = next((a for a in _RE_HIFEN_SOLTO.finditer(limpo)
                          if not _RE_HIFEN_SUSPENSO.match(limpo, a.start())), None)
            if solto:
                anotar("hifen_solto", numero, solto.group(0) + " | " + limpo)
            if len(_RE_COLADAS.findall(limpo)) >= 3 and "http" not in limpo and "www." not in limpo:
                anotar("coladas", numero, limpo)
            # (Linha de endereco da editora usa " . " como separador.)
            if (len(_RE_ESPACO_PONTUACAO.findall(limpo)) >= 2
                    and "@" not in limpo and "www." not in limpo):
                anotar("espaco_pontuacao", numero, limpo)
            if tipo == "lista" and _RE_MARCADOR.match(limpo):
                anotar("marcador_vazio", numero, limpo)
            if _RE_DUPLICADO.match(limpo) and not _RE_TRES_VEZES.match(limpo):
                anotar("duplicado", numero, limpo)
            if _RE_HTML.match(limpo) and limpo.rstrip().endswith(">"):
                anotar("codigo_na_prosa", numero, limpo)
                continue
            if tipo != "paragrafo" or sumario:
                continue
            if indice == continua_a_anterior and len(palavras) <= 3:
                continue
            curto_legitimo = (ficha or _RE_DATA_OU_CREDITO.search(limpo)
                              or _RE_ENTRADA_DE_INDICE.search(limpo))

            if _RE_SEPARADOR_DE_CENA.match(limpo):
                continue
            if _RE_SO_NUMERO.match(limpo):
                # O numero da estrofe, seguido dos versos dela, e do poema.
                depois = proximo or _vizinho(paginas, numero, +1)
                if not ficha and not (depois and depois[0] == "citacao"):
                    anotar("numero_solto", numero, limpo)
                continue
            if len(limpo) <= 90 and limpo[-1] not in ".!?;:" and (
                    _RE_TITULO_NUMERADO.match(limpo) or _RE_CAPITULO.match(limpo)):
                # Entrada de sumario com pontilhado e numero da pagina e
                # texto mesmo ("5.4 Caracteres e numeros . . . . 67").
                if not _RE_ENTRADA_PONTILHADA.search(limpo):
                    anotar("titulo_perdido", numero, limpo)
                continue
            if (len(palavras) >= 2 and len(limpo) <= 70 and limpo == limpo.upper()
                    and limpo[-1] not in ".!?;:,"):
                # Atribuicao de epigrafe ("-- PHILIPPE DE CLERMONT") nao e titulo.
                if limpo[:1] not in "–—-" and not curto_legitimo:
                    anotar("maiusculas", numero, limpo)
                continue
            if (len(palavras) <= 2 and limpo[-1] not in FIM_DE_FRASE and len(limpo) < 40
                    and "=" not in limpo and "@" not in limpo):
                # "-- Donald Knuth" assina a epigrafe; "*16*" e "*I--Sentido*"
                # numeram o poema no livro digitado em texto puro.
                if not curto_legitimo and not _RE_ASSINATURA_OU_MARCA.match(limpo):
                    anotar("fragmento", numero, limpo)
                continue
            # (A frase que anuncia a formula -- "...de acordo com a equacao" |
            # "x = ct" -- esta inteira: a formula vem na linha dela.)
            if (proximo is not None and proximo[0] == "paragrafo" and limpo[-1] not in FIM_DE_FRASE
                    and limpo[-1] != "," and _minuscula_inicial((proximo[2] or "").strip())
                    and len(palavras) >= 4
                    and not _RE_COMECO_DE_FORMULA.match((proximo[2] or "").strip())):
                anotar("frase_cortada", numero, limpo[-70:] + " ¶ " + (proximo[2] or "").strip()[:60])
            if render == "programacao" and "\n" not in limpo and _RE_CODIGO.match(limpo) \
                    and len(palavras) <= 12 and limpo[-1] in ";{}):":
                anotar("codigo_na_prosa", numero, limpo)

    total = max(1, len(ordem))
    for trecho, onde in vistos.items():
        if (len(onde) >= max(5, total // 12) and len(trecho) >= 3
                and not _RE_SEPARADOR_DE_CENA.match(trecho)):
            anotar("repetido", min(onde), "%s  (em %d paginas)" % (trecho, len(onde)))
    return achados


# ------------------------------------------------------------- rodar o motor
def _identidade(caminho):
    resumo = hashlib.md5()
    resumo.update(str(os.path.getsize(caminho)).encode())
    with open(caminho, "rb") as arquivo:
        resumo.update(arquivo.read(512 * 1024))
    return resumo.hexdigest()


def livros_da_biblioteca():
    """(titulo, arquivo a abrir) de cada livro da estante -- banco so para leitura."""
    base = os.path.join(os.environ["APPDATA"], "Lumina")
    banco = os.path.join(base, "meu_leitor.db").replace("\\", "/")
    conexao = sqlite3.connect("file:" + banco + "?mode=ro", uri=True)
    try:
        linhas = conexao.execute("select caminho_pdf, titulo from livros order by titulo").fetchall()
    finally:
        conexao.close()
    livros = []
    for caminho, titulo in linhas:
        abrir = caminho
        if str(caminho).lower().endswith(".epub") and os.path.exists(caminho):
            paginados = glob.glob(os.path.join(base, "epub_paginado", _identidade(caminho) + "_*.pdf"))
            abrir = paginados[0] if paginados else caminho
        if abrir and os.path.exists(abrir):
            livros.append((titulo or os.path.basename(caminho), abrir))
    return livros


def livros_dos_caminhos(caminhos):
    """(titulo, arquivo) de cada caminho dado. Uma PASTA vale por todos os
    .pdf e .epub que estao nela e nas subpastas, em ordem alfabetica."""
    livros = []
    for caminho in caminhos:
        if os.path.isdir(caminho):
            achados = []
            for raiz, _pastas, arquivos in os.walk(caminho):
                achados += [os.path.join(raiz, nome) for nome in arquivos
                            if nome.lower().endswith((".pdf", ".epub"))]
            livros += [(os.path.relpath(arquivo, caminho), arquivo) for arquivo in sorted(achados)]
        else:
            livros.append((os.path.basename(caminho), caminho))
    return livros


def rodar(livros, passo_escaneado=10, avisar=print):
    """Roda o motor e devolve {titulo: {"render", "paginas"}}."""
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_verificar_")
    if raiz not in sys.path:
        sys.path.insert(0, raiz)
    from services import pdf_service
    from services.reflow import MotorReflow
    saida = {}
    for titulo, caminho in livros:
        inicio = time.time()
        try:
            # EPUB sem copia paginada abre como no aplicativo (mesmas paginas).
            doc = pdf_service.abrir(caminho, usar_guardada=False)
            motor = MotorReflow(doc)
            passo = passo_escaneado if getattr(motor, "escaneado_com_texto", False) else 1
            paginas, perdas = {}, {}
            for numero in range(0, len(doc), passo):
                try:
                    paginas[str(numero)] = [[b.tipo, b.nivel or 0, b.texto or ""]
                                            for b in motor.pagina(numero).blocos]
                except Exception as erro:
                    paginas[str(numero)] = [["ERRO", 0, repr(erro)]]
                    continue
                try:
                    folha = doc[numero]
                    perdas[str(numero)] = palavras_sumidas(
                        [(p[1], p[3], p[4]) for p in folha.get_text("words")],
                        folha.rect.height, paginas[str(numero)])
                except Exception:
                    pass
            saida[titulo] = {"render": motor.render_detectado, "paginas": paginas,
                             "perdas": perdas_do_livro(perdas)}
            avisar("%-50s %5d pag %6.1fs" % (titulo[:50], len(doc), time.time() - inicio))
        except Exception as erro:
            avisar("%s: nao abriu (%s)" % (titulo, erro))
    return saida


def resumo(resultado, exemplos=4, avisar=print):
    geral = collections.Counter()
    for titulo, dados in resultado.items():
        achados = suspeitas_do_livro(dados["paginas"], dados.get("render", ""),
                                     dados.get("perdas"))
        por_tipo = collections.defaultdict(list)
        for detector, pagina, trecho in achados:
            por_tipo[detector].append((pagina, trecho))
        geral.update({d: len(v) for d, v in por_tipo.items()})
        avisar("\n=== %s (%s, %d paginas): %d suspeitas" % (
            titulo, dados.get("render", "?"), len(dados["paginas"]), len(achados)))
        for detector, itens in sorted(por_tipo.items(), key=lambda par: -len(par[1])):
            avisar("  %-18s %4d   %s" % (detector, len(itens), DESCRICAO[detector]))
            for pagina, trecho in itens[:exemplos]:
                avisar("      p.%d: %s" % (pagina + 1, trecho))
    avisar("\n=== TOTAL: %d" % sum(geral.values()))
    for detector, quantos in geral.most_common():
        avisar("  %-18s %5d" % (detector, quantos))
    return geral


def contagens(resultado):
    return {titulo: dict(collections.Counter(
        d for d, _p, _t in suspeitas_do_livro(dados["paginas"], dados.get("render", ""),
                                              dados.get("perdas"))))
        for titulo, dados in resultado.items()}


def comparar(antes, depois, avisar=print):
    """Mostra, por livro e detector, o que aumentou e o que diminuiu.
    Devolve True se nada piorou."""
    a, d = contagens(antes), contagens(depois)
    # Saida gravada antes de existir a medida de texto sumido: sem ela dos
    # dois lados nao ha o que comparar.
    for titulo in set(a) | set(d):
        if not ("perdas" in antes.get(titulo, {}) and "perdas" in depois.get(titulo, {})):
            a.get(titulo, {}).pop("texto_sumido", None)
            d.get(titulo, {}).pop("texto_sumido", None)
    piorou = False
    for titulo in sorted(set(a) | set(d)):
        linhas = []
        for detector in sorted(set(a.get(titulo, {})) | set(d.get(titulo, {}))):
            x, y = a.get(titulo, {}).get(detector, 0), d.get(titulo, {}).get(detector, 0)
            if x != y:
                linhas.append("  %-18s %4d -> %4d  %s" % (detector, x, y, "PIOROU" if y > x else "melhorou"))
                piorou = piorou or y > x
        if linhas:
            avisar(titulo)
            for linha in linhas:
                avisar(linha)
    avisar("Total: %d -> %d" % (sum(sum(v.values()) for v in a.values()),
                                sum(sum(v.values()) for v in d.values())))
    return not piorou


def main(argumentos):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--comparar" in argumentos:
        posicao = argumentos.index("--comparar")
        with open(argumentos[posicao + 1], encoding="utf-8") as a, \
                open(argumentos[posicao + 2], encoding="utf-8") as d:
            return 0 if comparar(json.load(a), json.load(d)) else 1
    destino = None
    if "--json" in argumentos:
        posicao = argumentos.index("--json")
        destino = argumentos[posicao + 1]
        del argumentos[posicao:posicao + 2]
    passo = 10
    if "--passo" in argumentos:
        posicao = argumentos.index("--passo")
        passo = max(1, int(argumentos[posicao + 1]))
        del argumentos[posicao:posicao + 2]
    if "--ler" in argumentos:                      # so reanalisa uma saida ja gravada
        with open(argumentos[argumentos.index("--ler") + 1], encoding="utf-8") as arquivo:
            resultado = json.load(arquivo)
    else:
        if "--biblioteca" in argumentos:
            livros = livros_da_biblioteca()
        else:
            livros = livros_dos_caminhos([c for c in argumentos if not c.startswith("--")])
        if not livros:
            print(__doc__)
            return 2
        resultado = rodar(livros, passo_escaneado=passo)
    if destino:
        with open(destino, "w", encoding="utf-8") as arquivo:
            json.dump(resultado, arquivo, ensure_ascii=False)
    resumo(resultado)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
