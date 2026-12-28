# services/pdf_service.py
"""Acesso ao arquivo PDF: identidade, metadados, capa e busca global."""
import hashlib
import os
import re
import unicodedata
import threading

import fitz

from configuracoes import PASTA_CAPAS
from core.texto import consertar_codificacao

_RE_ESPACOS = re.compile(r"\s+")

# ------------------------------------------------------------------ FORMATOS
# Tudo o que o Lumina abre. O EPUB nao tem paginas: o MuPDF as monta a partir
# de um tamanho de pagina e de letra. Esse tamanho PRECISA ser sempre o mesmo
# -- se cada parte do app paginasse de um jeito, a "pagina 40" do progresso,
# dos grifos e das notas apontaria para trechos diferentes. Por isso todo
# arquivo e aberto por `abrir()`, nunca por fitz.open direto.
EXTENSOES = (".pdf", ".epub")
TIPOS_ARQUIVO = [("Livros (PDF, EPUB)", "*.pdf *.epub"), ("PDF", "*.pdf"),
                 ("EPUB", "*.epub")]
# Formato A5 com letra de livro: paginas do tamanho das de um PDF comum, o
# que mantem estaveis o motor de leitura e a estimativa de tempo restante.
_LAYOUT_REFLUIVEL = {"width": 420, "height": 595, "fontsize": 11}


def eh_livro(caminho) -> bool:
    return str(caminho).lower().endswith(EXTENSOES)


def abrir(caminho: str, senha: str = None, usar_guardada: bool = True):
    """Abre PDF ou EPUB. Use SEMPRE isto no lugar de fitz.open.

    PDF protegido e destrancado aqui, com a senha informada ou com a que o
    usuario ja digitou uma vez (memoria da sessao ou banco, cifrada). Assim
    leitor, capa, metadados e buscas abrem o livro sem saber que ele tem
    senha. Se nenhuma servir, o documento volta trancado: use `bloqueado()`.
    """
    paginado = epub_pronto(caminho)
    if paginado:
        try:
            return fitz.open(paginado)
        except Exception:
            pass                       # cache corrompido: cai no EPUB
    doc = fitz.open(caminho)
    if bloqueado(doc):
        candidatas = [senha] if senha else []
        if usar_guardada and not candidatas:
            candidatas.append(_senha_guardada(caminho))
        for tentativa in candidatas:
            if tentativa and doc.authenticate(tentativa):
                break
    if doc.is_reflowable:
        doc.layout(**_LAYOUT_REFLUIVEL)
    return doc


# ------------------------------------------------------- EPUB JA PAGINADO
# Abrir um EPUB obriga o MuPDF a paginar o livro INTEIRO (674 paginas: 1 a 2 s
# de CPU) -- e o leitor abre o arquivo varias vezes (tela, indice, analise,
# busca). Como o MuPDF segura o Python enquanto pagina, cada abertura, mesmo
# em segundo plano, congelava a janela. A saida: paginar UMA vez, ao importar,
# e guardar o resultado como PDF (abre em milissegundos, mesmas paginas).
#
# A paginacao roda num PROCESSO separado: numa thread ela seguraria o Python
# os ~8 s inteiros e a janela pararia do mesmo jeito.
# Muda se _LAYOUT_REFLUIVEL mudar -- ou se mudar o que e gravado junto com o
# PDF. v2: a tabela de ligaduras passou a cobrir a ligadura que sai como
# caractere de controle ("in\x7fnito") e a que coincide com uma letra de
# verdade ("Última"); as paginas sao as mesmas da v1, so a tabela muda.
_VERSAO_PAGINACAO = "a5v2"
_PRODUTOR_EPUB = "Lumina EPUB paginado"
_em_preparo = set()
_trava_preparo = threading.Lock()
# Quem pediu para saber quando cada preparo acabar: {caminho: [ao_terminar]}.
# O leitor pede o aviso de um livro que a importacao ja tinha posto na fila;
# antes o pedido era descartado e o leitor nunca sabia que o livro ficou pronto.
_avisar = {}
# Um paginador por vez: importar 10 EPUBs disparava 10 processos de ~150 MB
# ao mesmo tempo e travava maquinas modestas. Os demais esperam na FILA, na
# ordem -- salvo o livro que a pessoa abriu, que passa para a frente.
_fila_paginacao = []
_paginando = []
_na_frente = set()
_vez_de_paginar = threading.Condition()


def _entrar_na_fila(caminho):
    with _vez_de_paginar:
        if caminho not in _fila_paginacao and caminho not in _paginando:
            if caminho in _na_frente:
                _fila_paginacao.insert(0, caminho)
            else:
                _fila_paginacao.append(caminho)
        _vez_de_paginar.notify_all()


def _passar_na_frente(caminho):
    """O livro aberto agora e paginado antes dos que so foram importados."""
    with _vez_de_paginar:
        _na_frente.add(caminho)
        if caminho in _fila_paginacao:
            _fila_paginacao.remove(caminho)
            _fila_paginacao.insert(0, caminho)
        _vez_de_paginar.notify_all()


def _esperar_a_vez(caminho):
    with _vez_de_paginar:
        while _paginando or not _fila_paginacao or _fila_paginacao[0] != caminho:
            _vez_de_paginar.wait(timeout=5)
        _fila_paginacao.pop(0)
        _paginando.append(caminho)


def _sair_da_fila(caminho):
    with _vez_de_paginar:
        for lista in (_fila_paginacao, _paginando):
            while caminho in lista:
                lista.remove(caminho)
        _na_frente.discard(caminho)
        _vez_de_paginar.notify_all()


def _pasta_epub():
    from configuracoes import user_path
    pasta = user_path("epub_paginado")
    os.makedirs(pasta, exist_ok=True)
    return pasta


def caminho_cache_epub(caminho):
    ident = PDFService.gerar_id_unico(caminho)
    return os.path.join(_pasta_epub(), f"{ident}_{_VERSAO_PAGINACAO}.pdf")


def epub_pronto(caminho):
    if not str(caminho).lower().endswith(".epub"):
        return None
    try:
        destino = caminho_cache_epub(caminho)
        return destino if os.path.exists(destino) else None
    except Exception:
        return None


def apagar_caches(id_livro, caminho=None):
    """Apaga o que o livro deixou em %APPDATA%\\Lumina fora do banco.

    Indice, OCR, EPUB paginado e sumario ficavam para tras ao remover um
    livro: centenas de MB orfaos depois de uma limpeza na estante. Rode fora
    da thread da interface -- o OCR de um livro grande sao milhares de
    arquivos.
    """
    import glob
    import shutil
    from configuracoes import user_path

    def sem_erro(funcao, alvo):
        try:
            funcao(alvo)
        except OSError:
            pass

    if not id_livro or not re.fullmatch(r"[0-9a-f]{32}", str(id_livro)):
        return          # so ids de conteudo: nada de apagar por padrao solto
    identidades = [id_livro]
    if caminho and str(caminho).lower().endswith(".epub"):
        # O OCR de um EPUB e guardado pelo id do PDF paginado.
        paginado = epub_pronto(caminho)
        if paginado:
            identidades.append(PDFService.gerar_id_unico(paginado))
        for arquivo in glob.glob(os.path.join(user_path("epub_paginado"),
                                              f"{glob.escape(id_livro)}_*.pdf*")):
            sem_erro(os.remove, arquivo)
        if paginado:
            sem_erro(os.remove, paginado)
    sem_erro(os.remove, os.path.join(user_path("indices"), f"{id_livro}.lumina"))
    for ident in identidades:
        for pasta in glob.glob(os.path.join(user_path("ocr_cache"),
                                            f"{glob.escape(ident)}_*")):
            shutil.rmtree(pasta, ignore_errors=True)
    if caminho:
        try:
            from services import sumario
            sem_erro(os.remove, sumario._arquivo_cache(caminho))
        except Exception:
            pass


def veio_de_epub(doc) -> bool:
    """O documento e um EPUB (direto ou ja paginado)? Ai nao ha cabecalho
    nem rodape de verdade, e o texto pode passar da margem da pagina."""
    try:
        if doc.is_reflowable:
            return True
        return (doc.metadata or {}).get("producer", "").startswith(_PRODUTOR_EPUB)
    except Exception:
        return False


# Ligaduras: ao converter, o MuPDF grava "fi", "fl", "ff" como um caractere
# so (U+FB01...) e TODO hifen como inseparavel (U+2011). Pior: com algumas
# fontes a ligadura "ft" sai com um caractere qualquer ("soƤware"). As padrao
# vao numa tabela fixa; as da fonte sao descobertas na conversao (comparando
# com o texto do EPUB) e gravadas DENTRO do PDF, no campo `keywords`.
_LIGADURAS_PADRAO = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi",
                     "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st", "‑": "-"}
# Versalete das fontes da Adobe: letra pequena em codigo proprio (U+F761 e
# "a", U+F7E0 e "à"). O "÷" (U+F7F7) nao tem versalete.
_LIGADURAS_PADRAO.update({chr(0xF700 + ord(c)): c for c in "abcdefghijklmnopqrstuvwxyz"
                          "àáâãäåæçèéêëìíîïðñòóôõöøùúûüýþ"})
_TABELA_LIGADURAS = str.maketrans({c: t for c, t in _LIGADURAS_PADRAO.items()
                                   if c != "\u2011"})
_MARCA_LIGADURAS = "lumina-ligaduras:"
# Prefixo, na tabela gravada, da troca que so vale no meio de palavra.
_MEIO_DE_PALAVRA = "meio:"


def _estranho(caractere) -> bool:
    """Caractere que so pode ter saido de uma fonte mal mapeada: fora do
    ASCII ("Ö" no lugar de "fi") ou de controle ("\\x7f" -- a ligadura do
    negrito dos titulos saia assim e "infinito" ficava "in nito")."""
    return not caractere.isspace() and (not caractere.isascii()
                                        or not caractere.isprintable())


def _descobrir_ligaduras(epub, pdf):
    """{caractere errado: texto certo} comparando o PDF com o EPUB.

    Chave de um caractere: troca incondicional. Chave "meio:X": o caractere
    X tambem existe DE VERDADE no livro (o "Ú" de "Última"), entao so e
    trocado no meio de palavra, depois de minuscula ("Mittag-LeÚer").
    """
    import difflib
    from collections import Counter
    contagem = Counter()
    legitimos = Counter()
    padrao = str.maketrans(_LIGADURAS_PADRAO)
    # Todas as paginas, mas o diff (caro) so roda onde aparece um caractere
    # que nao existe no EPUB -- as trocas raras (a ligadura do negrito, por
    # exemplo) escapavam de uma amostra.
    for numero in range(len(epub)):
        try:
            a = epub.load_page(numero).get_text().replace("­", "").replace("\xa0", " ")
            b = pdf.load_page(numero).get_text().translate(padrao).replace("\xa0", " ")
        except Exception:
            continue
        legitimos.update(a)
        if not any(_estranho(ch) for ch in set(b) - set(a)):
            continue
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(
                None, a, b, autojunk=False).get_opcodes():
            if op != "replace" or j2 - j1 != 1 or not _estranho(b[j1:j2]):
                continue
            certo = a[i1:i2]
            # 2-3 letras = ligadura; 1 letra ou digito = glifo solto que a
            # fonte mapeou errado ("n2" saindo "nƁ").
            if (2 <= len(certo) <= 3 and certo.isalpha()) or (
                    len(certo) == 1 and certo.isalnum()):
                contagem[(b[j1:j2], certo)] += 1
    tabela = {}
    for (errado, certo), vezes in contagem.most_common():
        if errado in tabela or _MEIO_DE_PALAVRA + errado in tabela:
            continue
        reais = legitimos[errado]
        if not reais:
            tabela[errado] = certo
        elif len(certo) == 1:
            continue
        elif errado.isupper() and certo.islower():
            # Maiuscula depois de minuscula nao existe em palavra nenhuma:
            # ali e a ligadura. No comeco da palavra e a letra de verdade
            # ("Última" virava "fflltima").
            tabela[_MEIO_DE_PALAVRA + errado] = certo
        elif vezes >= 5 * reais:
            tabela[errado] = certo
    return tabela


_HIFENS = "-\u00ad\u2010\u2011"
# Palavra com o hifen que a copia paginada grava (U+2011 para todos).
_PALAVRA_COM_HIFEN = re.compile("[\\w\u2011]*\u2011[\\w\u2011]*")


def _descobrir_hifens(epub, pdf):
    """{palavra como saiu na copia: palavra com os hifens certos}.

    O EPUB distingue o hifen de verdade ("guarda-chuva") do opcional, que so
    aparece quando a linha quebra ali ("vari\u00ad|aram"). Os dois usam o mesmo
    desenho, e na copia todos viravam hifen comum: "par\u00e2metros" saia
    "pa-r\u00e2-me-tros". So entram palavras com hifen opcional.
    """
    from collections import Counter, defaultdict
    vistos = defaultdict(Counter)
    for numero in range(len(epub)):
        try:
            original = epub.load_page(numero).get_text()
            if "\u00ad" not in original:
                continue
            copia = pdf.load_page(numero).get_text()
        except Exception:
            continue
        certos = [c for c in original if c in _HIFENS]
        if len(certos) != sum(c in _HIFENS for c in copia):
            continue                    # nao da para casar um a um
        fila = iter(certos)
        exato = "".join(next(fila) if c in _HIFENS else c for c in copia)
        for achado in _PALAVRA_COM_HIFEN.finditer(copia):
            vistos[achado.group()][exato[achado.start():achado.end()]] += 1
    escolhas = {errado: opcoes.most_common(1)[0][0] for errado, opcoes in vistos.items()}
    return {errado: certo for errado, certo in escolhas.items() if "\u00ad" in certo}


def tabela_de_texto(doc):
    """Tabela de `str.translate` que conserta o texto de um EPUB paginado.

    None para qualquer outro documento (nada a consertar). Fica guardada no
    proprio objeto: e consultada a cada pagina extraida. Para consertar um
    texto use `consertar_texto`, que aplica tambem as trocas de meio de
    palavra.
    """
    tabela = getattr(doc, "_lumina_tabela", False)
    if tabela is not False:
        return tabela
    tabela = None
    meio = None
    hifens = None
    try:
        meta = doc.metadata or {}
        if meta.get("producer", "").startswith(_PRODUTOR_EPUB):
            mapa = dict(_LIGADURAS_PADRAO)
            chaves = meta.get("keywords") or ""
            if _MARCA_LIGADURAS in chaves:
                import json
                descobertas = json.loads(chaves.split(_MARCA_LIGADURAS, 1)[1])
                mapa.update({k: v for k, v in descobertas.items() if len(k) == 1})
                trocas = {k[len(_MEIO_DE_PALAVRA):]: v for k, v in descobertas.items()
                          if k.startswith(_MEIO_DE_PALAVRA)
                          and len(k) == len(_MEIO_DE_PALAVRA) + 1}
                hifens = descobertas.get("hifens")
                if trocas:
                    meio = (re.compile("(?<=[a-zà-öø-ÿ])[" + re.escape("".join(trocas)) + "]"),
                            trocas)
            tabela = str.maketrans(mapa)
    except Exception:
        tabela = meio = hifens = None
    try:
        doc._lumina_tabela = tabela
        doc._lumina_meio = meio
        doc._lumina_hifens = hifens
    except Exception:
        pass
    return tabela


def consertar_texto(doc, texto, antes=""):
    """`texto` de um EPUB paginado com as ligaduras de volta no lugar.

    `antes` e o que vem logo antes dele na mesma linha: o extrator parte a
    linha em trechos justamente na ligadura ("Mittag-Le" | "Úer"), e a troca
    de meio de palavra precisa ver a minuscula do trecho anterior.
    """
    tabela = tabela_de_texto(doc)
    if not tabela or not texto:
        return texto
    hifens = getattr(doc, "_lumina_hifens", None)
    if hifens and "\u2011" in texto:
        texto = _PALAVRA_COM_HIFEN.sub(
            lambda achado: hifens.get(achado.group(), achado.group()), texto)
    texto = texto.translate(tabela)
    meio = getattr(doc, "_lumina_meio", None)
    if meio:
        contexto = antes[-1:]
        texto = meio[0].sub(lambda achado: meio[1][achado.group()],
                            contexto + texto)[len(contexto):]
    return texto


def texto_da_pagina(doc, numero):
    """Texto puro de uma pagina, ja consertado (use no lugar de get_text)."""
    texto = doc.load_page(numero).get_text("text")
    if not texto.strip():
        # Pagina escaneada: o texto que a pessoa le veio do OCR e mora no
        # cache em disco. Sem isto a busca (Ctrl+F), o indice e o assistente
        # nunca achavam nada num livro escaneado -- nem a palavra na tela.
        try:
            from services import ocr
            linhas = ocr._ler_disco(doc, numero)
            if linhas:
                return "\n".join(" ".join(palavra for palavra, _caixa in linha["palavras"])
                                 for linha in linhas)
        except Exception:
            pass
    return consertar_texto(doc, texto)


# Hifen de fim de linha que PERTENCE a palavra: pronome depois ("usa-|la") ou
# prefixo que pede hifen antes ("recem-|formado").
_RE_HIFEN_DE_LINHA = re.compile(r"(\w+)[-\u2010\u2011][ \t\xa0]*\n\s*(\w+)")
_PRONOMES = frozenset("me te se lhe lhes lo la los las nos vos no na".split())
_PREFIXOS = frozenset("recém pré pós pró ex vice sem além aquém bem mal guarda "
                      "auto micro mini anti inter super sub não".split())


def texto_corrido(texto):
    """Texto de pagina pronto para BUSCAR: palavra partida no fim da linha
    volta inteira e ligadura vira letra.

    "progra-|macao" era guardado como "progra- macao" e "ﬁltro" com a letra
    colada: quem procurava "programacao" ou "filtro" nao achava a palavra que
    estava lendo na tela.
    """
    texto = (texto or "").translate(_TABELA_LIGADURAS)
    texto = re.sub("\u00ad[ \t]*\n?", "", texto)
    if "\n" not in texto:
        return texto

    def juntar(achado):
        antes, depois = achado.groups()
        if not depois[0].islower() or not antes[-1].isalpha():
            return achado.group()
        composto = f"{antes}-{depois}"
        fica = (depois in _PRONOMES or antes.lower() in _PREFIXOS
                or texto.lower().count(composto.lower()) >= 1)
        return composto if fica else antes + depois
    return _RE_HIFEN_DE_LINHA.sub(juntar, texto)


def _nome_de_fonte(nome):
    return "".join(c for c in str(nome).split("+")[-1].lower() if c.isalnum())


def _anotar_ligaduras(epub, pdf):
    """Escreve no PDF que letras cada ligadura representa.

    O MuPDF grava o desenho de "fi" sem dizer que ele vale "fi" (falta a
    entrada no ToUnicode da fonte), e quem le o texto usa o NUMERO do desenho
    como letra: na Sabon, "fim" virava "\u00e0m". No EPUB a resposta existe --
    cada caractere sabe o desenho que o mostra --, entao ela e copiada para a
    tabela da fonte. So entram desenhos que a tabela nao conhece.
    """
    desenhos = {}                       # fonte -> {desenho: texto ou None}
    for numero in range(len(epub)):
        try:
            trechos = epub.load_page(numero).get_texttrace()
        except Exception:
            continue
        for trecho in trechos:
            mapa = desenhos.setdefault(_nome_de_fonte(trecho["font"]), {})
            atual, texto = None, ""
            for codigo, desenho, *_resto in list(trecho["chars"]) + [(0, 0)]:
                if desenho is not None and desenho < 0:
                    texto += chr(codigo)        # resto da ligadura
                    continue
                if atual and mapa.setdefault(atual, texto) != texto:
                    mapa[atual] = None          # dois sentidos: nao da para saber
                atual, texto = desenho, chr(codigo) if codigo > 0 else ""
    fontes = {}
    for numero in range(len(pdf)):
        for fonte in pdf.get_page_fonts(numero):
            fontes[fonte[0]] = fonte
    for xref, fonte in fontes.items():
        tipo, valor = pdf.xref_get_key(xref, "ToUnicode")
        if fonte[2] != "Type0" or tipo != "xref":
            continue
        alvo = int(valor.split()[0])
        cmap = pdf.xref_stream(alvo).decode("latin-1")
        conhecidos = set()
        for miolo in re.findall(r"beginbfrange(.*?)endbfrange", cmap, re.S):
            for a, b in re.findall(r"<(\w+)>\s*<(\w+)>\s*(?:<\w+>|\[[^\]]*\])", miolo):
                conhecidos.update(range(int(a, 16), int(b, 16) + 1))
        for miolo in re.findall(r"beginbfchar(.*?)endbfchar", cmap, re.S):
            conhecidos.update(int(a, 16) for a in re.findall(r"<(\w+)>\s*<\w+>", miolo))
        novos = [(d, t) for d, t in sorted(desenhos.get(_nome_de_fonte(fonte[3]), {}).items())
                 if t and d not in conhecidos and "\ufffd" not in t]
        if not novos or "endcmap" not in cmap:
            continue
        blocos = []
        for i in range(0, len(novos), 100):
            parte = novos[i:i + 100]
            blocos.append(f"{len(parte)} beginbfchar\n" + "".join(
                f"<{d:04x}> <{t.encode('utf-16-be').hex()}>\n" for d, t in parte)
                + "endbfchar\n")
        antes, depois = cmap.rsplit("endcmap", 1)
        pdf.update_stream(alvo, (antes + "".join(blocos) + "endcmap" + depois).encode("latin-1"))


def _gravar_pagina(origem, escritor):
    """Desenha uma pagina do EPUB no `fitz.DocumentWriter`."""
    pagina = escritor.begin_page(origem.rect)
    fitz.mupdf.fz_run_page(origem.this, getattr(pagina, "this", pagina),
                           fitz.mupdf.FzMatrix(), fitz.mupdf.FzCookie())
    escritor.end_page()


def _refazer_pagina(origem, pdf, indice):
    """A mesma pagina com as fontes padrao do PDF: cada trecho no lugar e na
    largura em que estava, e as figuras."""
    nova = pdf.new_page(indice, width=origem.rect.width, height=origem.rect.height)
    fontes = {}
    for bloco in origem.get_text("dict")["blocks"]:
        if bloco.get("type") == 1:
            try:
                nova.insert_image(bloco["bbox"], stream=bloco["image"])
            except Exception as erro:
                print(f"[PDFService] figura da pagina {indice + 1}: {erro}")
            continue
        for linha in bloco.get("lines", []):
            for trecho in linha["spans"]:
                texto = trecho["text"]
                if not texto.strip():
                    continue
                negrito, italico = trecho["flags"] & 16, trecho["flags"] & 2
                nome = ("tibi" if negrito and italico else "tibo" if negrito
                        else "tiit" if italico else "tiro")
                # Fonte inteira, e nao a padrao de 256 letras: nela o
                # travessao saia como ponto.
                fonte = fontes.setdefault(nome, fitz.Font(nome))
                tamanho = trecho["size"]
                largura = fonte.text_length(texto, fontsize=tamanho)
                x0, x1 = trecho["bbox"][0], trecho["bbox"][2]
                origem_texto = fitz.Point(trecho["origin"])
                ajuste = (x1 - x0) / largura if largura > 0 and x1 > x0 else 1.0
                escrita = fitz.TextWriter(nova.rect)
                escrita.append(origem_texto, texto, font=fonte, fontsize=tamanho)
                escrita.write_text(nova, morph=(origem_texto, fitz.Matrix(ajuste, 1)))


def _converter_por_paginas(doc):
    """PDF do EPUB em que alguma fonte nao pode ser gravada.

    O MuPDF desiste do LIVRO por causa de uma fonte ("substitute font
    creation is not implemented yet"): 45 paginas de 1927 deixavam a "Trilogia
    das Almas" sem copia paginada, e cada abertura refazia o livro inteiro.
    Aqui as paginas boas saem como sempre e so as outras sao refeitas com
    fonte comum. A numeracao nao muda: posicao e grifos continuam certos.
    """
    import io
    ruins = []
    for numero in range(len(doc)):
        try:
            escritor = fitz.DocumentWriter(io.BytesIO())
            _gravar_pagina(doc.load_page(numero), escritor)
            escritor.close()
        except Exception:
            ruins.append(numero)
    if len(ruins) == len(doc):
        raise RuntimeError("nenhuma pagina do EPUB pode ser gravada como PDF")
    separadas = set(ruins)
    memoria = io.BytesIO()
    escritor = fitz.DocumentWriter(memoria)
    for numero in range(len(doc)):
        if numero not in separadas:
            _gravar_pagina(doc.load_page(numero), escritor)
    escritor.close()
    pdf = fitz.open("pdf", memoria.getvalue())
    for numero in ruins:
        _refazer_pagina(doc.load_page(numero), pdf, numero)
    if len(pdf) != len(doc):
        raise RuntimeError("a conversao por paginas perdeu paginas")
    return pdf


def converter_epub(entrada, saida):
    """Pagina o EPUB e grava como PDF (sumario e metadados preservados).

    Chamada pelo processo auxiliar (`Lumina.exe --paginar-epub ...`).
    """
    import json
    doc = fitz.open(entrada)
    doc.layout(**_LAYOUT_REFLUIVEL)
    try:
        pdf = fitz.open("pdf", doc.convert_to_pdf())
    except Exception as erro:
        print(f"[PDFService] conversao direta do EPUB falhou ({erro}); por paginas")
        doc.close()
        doc = fitz.open(entrada)
        doc.layout(**_LAYOUT_REFLUIVEL)
        pdf = _converter_por_paginas(doc)
    try:
        pdf.set_toc(doc.get_toc())
    except Exception:
        pass
    meta = {k: v for k, v in (doc.metadata or {}).items()
            if k in ("title", "author", "subject") and v}
    meta["producer"] = _PRODUTOR_EPUB
    try:
        _anotar_ligaduras(doc, pdf)
        # Relido: as fontes ja abertas guardam a tabela antiga.
        pdf = fitz.open("pdf", pdf.tobytes())
    except Exception as erro:
        print(f"[PDFService] ligaduras do EPUB: {erro}")
    descobertas = _descobrir_ligaduras(doc, pdf)
    hifens = _descobrir_hifens(doc, pdf)
    if hifens:
        descobertas["hifens"] = hifens
    meta["keywords"] = _MARCA_LIGADURAS + json.dumps(descobertas)
    pdf.set_metadata(meta)
    temporario = saida + ".parcial"
    pdf.save(temporario, garbage=3, deflate=True)
    pdf.close()
    doc.close()
    os.replace(temporario, saida)
    # A paginacao de uma versao anterior do MESMO livro ("<id>_a5v1.pdf")
    # nao sera mais aberta: sem apagar, ficava orfa ate o livro ser removido.
    achado = re.fullmatch(r"([0-9a-f]{32})_\w+\.pdf", os.path.basename(saida))
    if achado:
        import glob
        for antigo in glob.glob(os.path.join(os.path.dirname(saida) or ".",
                                             achado.group(1) + "_*.pdf")):
            if os.path.abspath(antigo) != os.path.abspath(saida):
                try:
                    os.remove(antigo)
                except OSError:
                    pass                # aberto em outra janela: fica


def _marca_de_falha(caminho):
    # O 2 invalida as marcas de antes da conversao por paginas (2.12).
    return caminho_cache_epub(caminho) + ".falhou2"


def _paginacao_ja_falhou(caminho) -> bool:
    """Este EPUB ja foi tentado e o MuPDF nao consegue grava-lo como PDF?

    Ha livros em que a conversao SEMPRE falha ("substitute font creation is
    not implemented"). Sem lembrar disso, cada abertura lancava de novo um
    processo que trabalhava varios segundos para falhar igual. A marca vale
    enquanto o arquivo for o mesmo (e some com a versao da paginacao).
    """
    try:
        return os.path.getmtime(_marca_de_falha(caminho)) >= os.path.getmtime(caminho)
    except OSError:
        return False


def _anotar_falha_de_paginacao(caminho):
    try:
        with open(_marca_de_falha(caminho), "w", encoding="utf-8") as arq:
            arq.write("a conversao deste EPUB para PDF falhou; o livro abre direto do EPUB")
    except OSError:
        pass


def preparar_epub(caminho, ao_terminar=None, na_frente=False):
    """Garante o EPUB paginado em segundo plano. Nao bloqueia.

    `ao_terminar(ok)` e chamado numa thread de trabalho (quem chama leva para
    a interface). Se ja estiver pronto, chama na hora com True. Se o livro ja
    esta na fila (importado agora ha pouco), o aviso fica guardado e chega
    quando ele ficar pronto. `na_frente`: o livro que a pessoa abriu passa na
    frente dos outros que esperam.
    """
    if not str(caminho).lower().endswith(".epub"):
        return
    if epub_pronto(caminho):
        if ao_terminar:
            ao_terminar(True)
        return
    if _paginacao_ja_falhou(caminho):
        if ao_terminar:
            ao_terminar(False)
        return
    if na_frente:
        _passar_na_frente(caminho)
    with _trava_preparo:
        if ao_terminar:
            _avisar.setdefault(caminho, []).append(ao_terminar)
        if caminho in _em_preparo:
            return
        _em_preparo.add(caminho)

    def trabalhador():
        import subprocess
        import sys
        ok = False
        avisos = []
        try:
            destino = caminho_cache_epub(caminho)
            if getattr(sys, "frozen", False):
                comando = [sys.executable, "--paginar-epub", caminho, destino]
            else:
                raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                comando = [sys.executable, os.path.join(raiz, "main.py"),
                           "--paginar-epub", caminho, destino]
            # subprocess.run espera SEM segurar o Python: a janela segue viva.
            # Sem a splash do executavel: o processo auxiliar nao tem janela.
            ambiente = dict(os.environ, PYINSTALLER_SUPPRESS_SPLASH_SCREEN="1")
            _entrar_na_fila(caminho)
            _esperar_a_vez(caminho)
            # Outro preparo pode ter gerado o mesmo destino enquanto
            # esperavamos a vez.
            if not epub_pronto(caminho):
                # Prioridade baixa: com o computador livre ele vai na
                # velocidade toda; com a pessoa lendo, a janela vem antes.
                from core.processos import rodar
                codigo = rodar(
                    comando, timeout=600, env=ambiente,
                    creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0)
                                   | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)))
                if codigo != 0 and not os.path.exists(destino):
                    _anotar_falha_de_paginacao(caminho)
            ok = os.path.exists(destino)
        except Exception as erro:
            print(f"[PDFService] Paginacao do EPUB falhou: {erro}")
        finally:
            _sair_da_fila(caminho)
            with _trava_preparo:
                _em_preparo.discard(caminho)
                avisos = _avisar.pop(caminho, [])
        for aviso in avisos:
            try:
                aviso(ok)
            except Exception as erro:
                print(f"[PDFService] Aviso de EPUB pronto falhou: {erro}")

    threading.Thread(target=trabalhador, daemon=True, name="paginar-epub").start()


def bloqueado(doc) -> bool:
    """Documento ainda pede senha para ser lido.

    `needs_pass` continua verdadeiro mesmo DEPOIS de `authenticate()` dar
    certo; quem diz se o conteudo ja esta acessivel e `is_encrypted`. E PDF
    so com senha de dono (restricao de impressao, copia) abre direto.

    A ORDEM importa: no PyMuPDF 1.28, ler `needs_pass` depois de autenticar
    refaz a checagem com senha vazia e estraga a chave de decifragem -- as
    paginas passam a sair vazias ("aes padding out of range"). Com
    `is_encrypted` na frente, o `and` nunca chega a ele num documento ja
    destrancado.
    """
    return bool(doc.is_encrypted) and bool(doc.needs_pass)


# ----------------------------------------------------------- SENHAS LEMBRADAS
# caminho normalizado -> senha. Evita ir ao banco (e ao DPAPI) a cada abertura:
# o leitor reabre o arquivo em threads de busca, indice e exportacao.
_SENHAS = {}
_TRAVA_SENHAS = threading.Lock()


def _chave_senha(caminho: str) -> str:
    return os.path.normcase(os.path.abspath(str(caminho)))


def lembrar_senha(caminho: str, senha: str):
    """Guarda a senha so na memoria desta sessao (o banco e com o chamador)."""
    with _TRAVA_SENHAS:
        _SENHAS[_chave_senha(caminho)] = senha


def _senha_guardada(caminho: str):
    chave = _chave_senha(caminho)
    with _TRAVA_SENHAS:
        if chave in _SENHAS:
            return _SENHAS[chave]
    # Busca pela identidade do CONTEUDO, nao pelo caminho: o livro movido de
    # pasta continua abrindo, e a senha pode ser gravada antes de a linha do
    # livro existir na estante. Import tardio: o servico nao depende do banco
    # para nada alem disso (os testes do motor o usam sem banco nenhum).
    try:
        from database.biblioteca import BancoBiblioteca
        senha = BancoBiblioteca().obter_senha(PDFService.gerar_id_unico(caminho))
    except Exception as erro:
        print(f"[PDFService] Senha guardada indisponivel: {erro}")
        senha = None
    if senha:
        lembrar_senha(caminho, senha)
    return senha

# Titulos que geradores de PDF gravam sozinhos e nao dizem nada sobre o livro.
# Sem esta lista a estante exibe coisas como "PDF Content" no lugar do nome.
_TITULOS_LIXO = (
    "microsoft word", "microsoft powerpoint", "microsoft excel",
    "pdf content", "untitled", "sem titulo", "sem título", "no title",
    "document1", "documento1", "novo documento", "new document",
    "print", "impressao", "impressão", "layout 1", "book1", "output",
)


def _titulo_e_lixo(titulo: str) -> bool:
    baixo = titulo.strip().lower()
    if any(baixo.startswith(lixo) for lixo in _TITULOS_LIXO):
        return True
    # "C:\Users\...\arquivo.pdf" ou "arquivo.indd" tambem nao sao titulos.
    if baixo.endswith((".pdf", ".doc", ".docx", ".indd", ".tex", ".qxd")):
        return True
    return bool(re.match(r"^[a-z]:[\\/]", baixo))


class PDFService:

    # ------------------------------------------------------------- identidade
    @staticmethod
    def gerar_id_unico(caminho: str) -> str:
        """Identidade baseada no conteudo, nao no caminho.

        Assim mover ou renomear o arquivo preserva progresso, grifos e notas --
        antes qualquer mudanca de pasta criava um livro duplicado do zero.
        """
        digest = hashlib.md5()
        try:
            tamanho = os.path.getsize(caminho)
            digest.update(str(tamanho).encode())
            with open(caminho, "rb") as arquivo:
                digest.update(arquivo.read(512 * 1024))
        except Exception:
            digest.update(os.path.abspath(caminho).encode("utf-8", "ignore"))
        return digest.hexdigest()

    # -------------------------------------------------------------- metadados
    @staticmethod
    def extrair_metadados(caminho: str) -> dict:
        info = {
            "titulo": os.path.splitext(os.path.basename(caminho))[0],
            "autor": "",
            "total_paginas": 0,
        }
        try:
            with abrir(caminho) as doc:
                info["total_paginas"] = len(doc)
                meta = doc.metadata or {}
                titulo = (meta.get("title") or "").strip()
                autor = (meta.get("author") or "").strip()
                if titulo and len(titulo) > 3 and not _titulo_e_lixo(titulo):
                    info["titulo"] = _RE_ESPACOS.sub(" ", titulo)[:120]
                if autor and len(autor) > 2:
                    info["autor"] = _RE_ESPACOS.sub(" ", autor)[:80]
        except Exception as erro:
            print(f"[PDFService] Metadados indisponiveis: {erro}")
        # Acentos estragados por quem fez o arquivo ("HistÃ³rias").
        info["titulo"] = consertar_codificacao(info["titulo"])
        info["autor"] = consertar_codificacao(info["autor"])
        return info

    # ------------------------------------------------------------------- capa
    @staticmethod
    def extrair_capa(caminho_pdf: str, id_livro: str, forcar: bool = False):
        caminho_capa = os.path.join(PASTA_CAPAS, f"{id_livro}.png")
        if os.path.exists(caminho_capa) and not forcar:
            return caminho_capa
        try:
            with abrir(caminho_pdf) as doc:
                if len(doc) == 0:
                    return None
                pagina = doc.load_page(0)
                # Escala fixa por altura: capas ficam nitidas em qualquer PDF.
                escala = min(2.0, max(0.6, 420 / max(1.0, pagina.rect.height)))
                pix = pagina.get_pixmap(matrix=fitz.Matrix(escala, escala))
                pix.save(caminho_capa)
            return caminho_capa
        except Exception as erro:
            print(f"[PDFService] Erro ao extrair capa: {erro}")
            return None

    # ------------------------------------------------------------------ abrir
    @staticmethod
    def abrir_documento(caminho_pdf: str):
        """Documento pronto para ler, ou None. Protegido abre com a senha lembrada."""
        try:
            doc = abrir(caminho_pdf)
            if bloqueado(doc):
                doc.close()
                return None
            return doc
        except Exception as erro:
            print(f"[PDFService] Erro ao abrir PDF: {erro}")
            return None

    @staticmethod
    def esta_protegido(caminho_pdf: str) -> bool:
        """O arquivo tem senha de abertura (lembrada ou nao)."""
        # EPUB nao tem senha no MuPDF; abrir um so para perguntar custaria a
        # paginacao inteira do livro.
        if not str(caminho_pdf).lower().endswith(".pdf"):
            return False
        try:
            with abrir(caminho_pdf, usar_guardada=False) as doc:
                return bloqueado(doc)
        except Exception:
            return False

    @staticmethod
    def precisa_senha(caminho_pdf: str) -> bool:
        """Protegido E sem senha lembrada que funcione: hora de perguntar."""
        if not str(caminho_pdf).lower().endswith(".pdf"):
            return False
        try:
            with abrir(caminho_pdf) as doc:
                return bloqueado(doc)
        except Exception:
            return False

    @staticmethod
    def testar_senha(caminho_pdf: str, senha: str) -> bool:
        """A senha destranca o arquivo? Ignora qualquer senha ja lembrada."""
        if not senha:
            return False
        try:
            with abrir(caminho_pdf, senha=senha, usar_guardada=False) as doc:
                return not bloqueado(doc)
        except Exception:
            return False

    @staticmethod
    def lembrar_senha(caminho_pdf: str, senha: str):
        lembrar_senha(caminho_pdf, senha)

    # ------------------------------------------------------------ busca global
    @staticmethod
    def _sem_acento(texto):
        """Minusculas sem acento, com o MESMO comprimento do original."""
        saida = []
        for c in texto:
            base = unicodedata.normalize("NFD", c)[0].lower()
            saida.append(base if len(base) == 1 else c)
        return "".join(saida)

    @staticmethod
    def buscar_no_documento(documento, termo: str, cancelar: threading.Event = None,
                            limite: int = 400):
        """Percorre o livro inteiro e devolve [(pagina, trecho), ...].

        A busca antiga so enxergava a pagina aberta, o que a tornava inutil em
        livros longos.
        """
        resultados = []
        if not documento or not termo or len(termo.strip()) < 2:
            return resultados

        alvo = PDFService._sem_acento(_RE_ESPACOS.sub(" ", termo.strip()))
        for numero in range(len(documento)):
            if cancelar is not None and cancelar.is_set():
                break
            try:
                texto = texto_corrido(texto_da_pagina(documento, numero))
            except Exception:
                continue
            if not texto:
                continue

            plano = _RE_ESPACOS.sub(" ", texto)
            minusculo = PDFService._sem_acento(plano)
            inicio = 0
            while True:
                pos = minusculo.find(alvo, inicio)
                if pos < 0:
                    break
                antes = plano[max(0, pos - 55):pos]
                achado = plano[pos:pos + len(alvo)]
                depois = plano[pos + len(alvo):pos + len(alvo) + 55]
                prefixo = "..." if pos > 55 else ""
                resultados.append((numero, f"{prefixo}{antes}[{achado}]{depois}..."))
                inicio = pos + len(alvo)
                if len(resultados) >= limite:
                    return resultados
        return resultados

    # ---------------------------------------------------------------- sumario
    @staticmethod
    def obter_sumario(documento):
        """Embutido; sem ele, o sumario impresso ou o montado pelos titulos
        (ver services/sumario.py)."""
        try:
            from services import sumario
            return sumario.obter(documento)
        except Exception:
            try:
                return documento.get_toc() or []
            except Exception:
                return []

    @staticmethod
    def contar_palavras_amostra(documento, amostra: int = 12) -> float:
        """Media de palavras por pagina, para estimar tempo restante de leitura."""
        total = len(documento)
        if total == 0:
            return 0.0
        passo = max(1, total // amostra)
        indices = list(range(0, total, passo))[:amostra]
        soma = 0
        lidas = 0
        for i in indices:
            try:
                soma += len(texto_da_pagina(documento, i).split())
                lidas += 1
            except Exception:
                continue
        return soma / lidas if lidas else 0.0
