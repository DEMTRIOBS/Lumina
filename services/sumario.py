# services/sumario.py
"""Sumario do livro quando o PDF nao traz um embutido.

Livro escaneado, PDF convertido pelo Calibre e boa parte dos PDFs de editora
chegam sem os "marcadores" (outline) que o painel de sumario lia: a pessoa
via "Este livro nao traz indice embutido" num livro que tem sumario
IMPRESSO na pagina 6. Este modulo monta o sumario em duas tentativas:

  1. o sumario impresso -- a pagina com "1.1 O design centrado no usuario 15"
     -- lido linha a linha. O numero ali e o da pagina IMPRESSA; o PDF tem
     capa e pre-textuais antes, entao o deslocamento entre as duas numeracoes
     e descoberto pelo numero de pagina impresso na margem (ou, sem ele, pelo
     proprio titulo encontrado no texto);
  2. sem sumario impresso, os titulos que o motor de leitura reconhece no
     livro inteiro. E caro (o livro todo passa pelo motor), entao roda em
     segundo plano e fica guardado em disco.

O resultado tem o formato do `get_toc()` do PyMuPDF -- [[nivel, titulo,
pagina (1 = primeira)], ...] -- para o painel, o indice de busca e a
exportacao usarem sem saber de onde ele veio.
"""
import hashlib
import json
import os
import re
import threading
import time
import unicodedata
from collections import Counter

# v2: o motor passou a reconhecer a abertura de capitulo do tamanho do texto
# ("Capitulo 1: Carmesim" centrado); o sumario montado pelos titulos antes
# disso ficou sem os capitulos e precisa ser refeito.
_VERSAO = 2

# "1.1 O design centrado no usuario 15", "Referencias ....... 240".
_RE_ENTRADA = re.compile(
    r"^(?P<titulo>.*?[^\W\d_].*?)[\s.·…_\-–]*?\s(?P<pagina>\d{1,4})\s*$")
_RE_NUMERO = re.compile(r"^(?P<num>\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+(?P<resto>\S.*)$")
_RE_SO_NUMERO = re.compile(r"^\s*\d{1,2}(?:\.\d{1,2}){0,3}\.?\s*$")
_RE_ROTULO = re.compile(r"^\s*(sum[aá]rio|[ií]ndice|conte[uú]do|contents|table of contents)\s*$",
                        re.IGNORECASE)
_RE_NUM_MARGEM = re.compile(r"^\s*\d{1,4}\s*$")

# Livros cujo sumario de titulos ja foi pedido nesta sessao (evita montar
# duas vezes ao mesmo tempo).
_trava = threading.Lock()
_memoria = {}


# ------------------------------------------------------------------ util
def normalizar(texto: str) -> str:
    """Forma de comparacao: sem acento, minusculo, so letras e digitos."""
    sem_acento = unicodedata.normalize("NFKD", texto or "")
    sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", sem_acento.lower()).strip()


def _chave(caminho: str) -> str:
    try:
        info = os.stat(caminho)
        base = f"{os.path.abspath(caminho)}|{info.st_size}|{int(info.st_mtime)}"
    except OSError:
        base = os.path.abspath(caminho)
    return hashlib.md5(base.encode("utf-8", "replace")).hexdigest()


def _nome(documento) -> str:
    """Arquivo que identifica o sumario guardado do documento.

    O EPUB aberto direto (a copia paginada ainda nao existia) e a copia
    paginada sao o mesmo livro: os dois usam o sumario guardado da copia.
    Sem isso, o sumario montado pelos titulos (na copia) nao aparecia no
    painel do livro aberto pelo EPUB.
    """
    nome = getattr(documento, "name", "") or ""
    if nome.lower().endswith(".epub"):
        try:
            from services.pdf_service import epub_pronto
            nome = epub_pronto(nome) or nome
        except Exception:
            pass
    return nome


def _arquivo_cache(caminho: str) -> str:
    from core.paths import user_path
    return os.path.join(user_path("sumarios"), _chave(caminho) + ".json")


def _ler_cache(caminho):
    if not caminho:
        return None
    chave = _chave(caminho)
    if chave in _memoria:
        return _memoria[chave]
    try:
        with open(_arquivo_cache(caminho), encoding="utf-8") as arquivo:
            dados = json.load(arquivo)
        if dados.get("versao") != _VERSAO:
            return None
    except (OSError, ValueError):
        return None
    _memoria[chave] = dados
    return dados


def _gravar_cache(caminho, origem, itens):
    dados = {"versao": _VERSAO, "origem": origem, "itens": itens}
    if not caminho:
        return dados
    _memoria[_chave(caminho)] = dados
    try:
        destino = _arquivo_cache(caminho)
        temporario = destino + ".tmp"
        with open(temporario, "w", encoding="utf-8") as arquivo:
            json.dump(dados, arquivo, ensure_ascii=False)
        os.replace(temporario, destino)
    except OSError as erro:
        print(f"[Sumario] Nao foi possivel guardar: {erro}")
    return dados


def _normalizar_niveis(itens):
    """O primeiro nivel e 1 e nenhum salta mais de um degrau (regra do
    PyMuPDF e do painel, que recua pela profundidade)."""
    if not itens:
        return []
    menor = min(nivel for nivel, _t, _p in itens)
    saida, anterior = [], 0
    for nivel, titulo, pagina in itens:
        nivel = nivel - menor + 1
        nivel = max(1, min(nivel, anterior + 1))
        saida.append([nivel, titulo, pagina])
        anterior = nivel
    return saida


# ------------------------------------------------------------ linhas da pagina
def linhas_da_pagina(pagina):
    """Linhas VISUAIS da pagina, em ordem de leitura.

    O OCR entrega o numero do capitulo e o titulo como pedacos separados da
    mesma linha ("1" | "Experiencia do usuario 14"): juntos aqui pela faixa
    vertical, senao o numero ficava orfao."""
    try:
        dados = pagina.get_text("dict", flags=0)
    except Exception:
        return []
    pedacos = []
    for bloco in dados.get("blocks", []):
        for linha in bloco.get("lines", []):
            direcao = linha.get("dir") or (1.0, 0.0)
            if abs(direcao[0]) < 0.5:
                continue
            texto = "".join(s.get("text", "") for s in linha.get("spans", [])).strip()
            if texto:
                x0, y0, x1, y1 = linha["bbox"]
                pedacos.append(((y0 + y1) / 2, x0, max(1.0, y1 - y0), texto))
    pedacos.sort()
    linhas, atual = [], None
    for centro, x0, altura, texto in pedacos:
        if atual is not None and abs(centro - atual[0]) <= min(altura, atual[2]) * 0.45:
            atual[3].append((x0, texto))
            continue
        if atual is not None:
            linhas.append(" ".join(t for _x, t in sorted(atual[3])))
        atual = [centro, x0, altura, [(x0, texto)]]
    if atual is not None:
        linhas.append(" ".join(t for _x, t in sorted(atual[3])))
    return linhas


# --------------------------------------------------------- sumario impresso
def _entradas_da_pagina(linhas):
    """[(titulo, pagina_impressa)] das linhas de uma pagina de sumario."""
    entradas, pendentes = [], []
    for linha in linhas:
        limpa = re.sub(r"\s+", " ", linha.replace("\xad", "")).strip()
        if not limpa or _RE_ROTULO.match(limpa):
            continue
        achado = _RE_ENTRADA.match(limpa)
        if achado and not _RE_SO_NUMERO.match(limpa):
            proprio = achado.group("titulo")
            # Numero orfao antes de uma entrada que ja tem o seu: e de outra.
            if _RE_NUMERO.match(proprio):
                pendentes = [p for p in pendentes if not _RE_SO_NUMERO.match(p)]
            titulo = " ".join(pendentes + [proprio])
            titulo = re.sub(r"[\s.·…_]+$", "", titulo).strip()
            entradas.append((titulo, int(achado.group("pagina"))))
            pendentes = []
        elif (_RE_SO_NUMERO.match(limpa) and "." in limpa.strip().rstrip(".")
              and entradas and not pendentes and not _RE_NUMERO.match(entradas[-1][0])):
            # "3.1" que o OCR desalinhou para DEPOIS de "Restricoes e
            # narrativa 88": numero de subsecao volta para a entrada sem
            # numero logo acima. (Numero de capitulo, sem ponto, vem antes.)
            titulo, impressa = entradas[-1]
            entradas[-1] = (f"{limpa.strip().rstrip('.')} {titulo}", impressa)
        else:
            # Numero do capitulo sozinho ("1") ou titulo que quebrou antes do
            # numero da pagina ("Documentacao dos prototipos e a" | "...82").
            pendentes = (pendentes + [limpa])[-3:]
    return entradas


_RE_LETRA_SOLTA = re.compile(r"(?<!\S)[^\W\d_aeoàéyAEOÀÉY](?!\S)")
# Inicial do versalete separada do resto: "C ONFIGURACAO", "F ILTROS". I, V
# e X ficam de fora: "CAPITULO I INTRODUCAO" e numeral romano.
_RE_VERSALETE_PARTIDO = re.compile(r"(?<!\S)[^\W\d_aeoyivxAEOYIVX] [A-ZÀ-Ý]{2,}")
_RE_PONTILHADO_NO_MEIO = re.compile(r"(?:\.\s?){4,}|…{2,}")


def _entrada_ruim(titulo):
    """Extracao quebrada: versalete partido letra a letra ("F RAMEWORK D",
    "C ONCLUSAO DO C") ou duas colunas fundidas numa linha ("Ola, D!
    ........ Conclusao"). Mostrar isso no painel e pior que nao mostrar."""
    return (len(_RE_LETRA_SOLTA.findall(titulo)) >= 2
            or bool(_RE_VERSALETE_PARTIDO.search(titulo))
            or bool(_RE_PONTILHADO_NO_MEIO.search(titulo)))


def _parece_frase(titulo):
    """"Pronto!", "Certo?!" e "Por exemplo, suponha que voce queira..." saem
    em destaque no livro, mas nao sao secoes."""
    palavras = titulo.split()
    if re.match(r"(?:https?://|www\.)", titulo, re.IGNORECASE):
        return True
    if titulo.endswith("!") and (len(palavras) <= 3 or len(palavras) > 8):
        return True
    return titulo.endswith(".") and not titulo.endswith("...") and len(palavras) > 6


def _parece_sumario(entradas, total_paginas):
    if len(entradas) < 4:
        return False
    if sum(1 for titulo, _p in entradas if _entrada_ruim(titulo)) > len(entradas) * 0.25:
        return False
    paginas = [p for _t, p in entradas]
    if max(paginas) > total_paginas + 60:
        return False
    crescentes = sum(1 for a, b in zip(paginas, paginas[1:]) if b >= a)
    return crescentes >= (len(paginas) - 1) * 0.75


def _deslocamento_pela_margem(doc):
    """Indice do PDF - pagina impressa, pelo numero impresso na margem."""
    total = len(doc)
    passo = max(1, total // 40)
    votos = Counter()
    for indice in range(min(total - 1, 8), total, passo):
        try:
            pagina = doc.load_page(indice)
            altura = pagina.rect.height or 1
            dados = pagina.get_text("dict", flags=0)
        except Exception:
            continue
        for bloco in dados.get("blocks", []):
            for linha in bloco.get("lines", []):
                y0, y1 = linha["bbox"][1], linha["bbox"][3]
                if not (y1 < altura * 0.09 or y0 > altura * 0.91):
                    continue
                texto = "".join(s.get("text", "") for s in linha.get("spans", []))
                if _RE_NUM_MARGEM.match(texto):
                    votos[indice - (int(texto) - 1)] += 1
    if not votos:
        return None
    melhor, quantos = votos.most_common(1)[0]
    if quantos >= 3 and quantos >= sum(votos.values()) * 0.4:
        return melhor
    return None


def _deslocamento_pelos_titulos(doc, entradas, textos, inicio=0):
    """Pelo proprio titulo achado no texto. `inicio` e a primeira pagina
    depois do sumario: o titulo esta escrito NO sumario tambem, e cada
    entrada achada ali dava um voto diferente (e errado)."""
    votos = Counter()
    for titulo, impressa in entradas[:20]:
        alvo = " ".join(normalizar(_RE_NUMERO.sub(r"\g<resto>", titulo)).split()[:5])
        if len(alvo) < 6:
            continue
        for indice in range(max(inicio, impressa - 6), min(len(doc), impressa + 40)):
            if indice not in textos:
                try:
                    textos[indice] = normalizar(doc.load_page(indice).get_text("text"))
                except Exception:
                    textos[indice] = ""
            if alvo in textos[indice]:
                votos[indice - (impressa - 1)] += 1
                break
    if not votos:
        return None
    melhor, quantos = votos.most_common(1)[0]
    return melhor if quantos >= 2 else None


def sumario_impresso(doc):
    """Le o sumario impresso nas primeiras paginas. [] quando nao ha."""
    total = len(doc)
    if total < 4:
        return []
    limite = min(total, max(12, min(40, int(total * 0.15))))
    paginas_sumario = []
    for indice in range(limite):
        try:
            linhas = linhas_da_pagina(doc.load_page(indice))
        except Exception:
            continue
        entradas = _entradas_da_pagina(linhas)
        if _parece_sumario(entradas, total):
            paginas_sumario.append((indice, entradas))
        elif paginas_sumario and indice - paginas_sumario[-1][0] > 1:
            break                     # o sumario acabou
    if not paginas_sumario:
        return []
    entradas = [e for _i, lista in paginas_sumario for e in lista]

    textos = {}
    deslocamento = _deslocamento_pela_margem(doc)
    if deslocamento is None:
        deslocamento = _deslocamento_pelos_titulos(doc, entradas, textos,
                                                   inicio=paginas_sumario[-1][0] + 1)
    if deslocamento is None:
        # Sem pista nenhuma: a numeracao impressa costuma comecar depois dos
        # pre-textuais, nunca antes da propria pagina de sumario.
        deslocamento = max(0, paginas_sumario[-1][0] + 1 - min(p for _t, p in entradas) + 1)

    itens = []
    for titulo, impressa in entradas:
        numero = _RE_NUMERO.match(titulo)
        nivel = numero.group("num").count(".") + 1 if numero else 1
        indice = max(0, min(total - 1, impressa - 1 + deslocamento))
        itens.append([nivel, titulo, indice + 1])
    return _normalizar_niveis(itens)


# ------------------------------------------------------ sumario pelos titulos
_DESISTE_ESCANEADO = 60


def sumario_por_titulos(motor, cancelar=None, pausa=0.004):
    """Titulos que o motor reconhece no livro inteiro (fallback caro).

    `pausa` cede o processador a interface entre uma pagina e outra: isto
    roda em segundo plano enquanto a pessoa le."""
    itens = []
    vistos = Counter()
    for numero in range(len(motor.doc)):
        if cancelar is not None and cancelar.is_set():
            return None
        try:
            blocos = motor.pagina(numero).blocos
        except Exception:
            continue
        for bloco in blocos:
            if bloco.tipo != "titulo" or not bloco.texto:
                continue
            titulo = re.sub(r"\s+", " ", bloco.texto).strip()
            if not (3 <= len(titulo) <= 120) or sum(c.isalpha() for c in titulo) < 3:
                continue
            if _entrada_ruim(titulo) or _parece_frase(titulo):
                continue
            itens.append([max(1, min(3, bloco.nivel or 2)), titulo, numero + 1])
            vistos[normalizar(titulo)] += 1
        # Livro escaneado: cada pagina passa pelo OCR. Sessenta paginas sem
        # um titulo sequer e sinal de que o OCR nao distingue titulos neste
        # livro -- seguir ate o fim custava minutos para devolver nada.
        if (not itens and numero >= _DESISTE_ESCANEADO
                and getattr(motor, "escaneado_com_texto", False)):
            return []
        if pausa:
            time.sleep(pausa)
    # Titulo que aparece em muitas paginas e cabecalho corrido, nao secao; e
    # pagina com titulo demais e o proprio sumario (ou um indice remissivo).
    por_pagina = Counter(pagina for _n, _t, pagina in itens)
    itens = [i for i in itens if vistos[normalizar(i[1])] <= 2 and por_pagina[i[2]] <= 6]
    if len(itens) < 3:
        return []
    return _normalizar_niveis(itens)


# ------------------------------------------------------------------ fachada
def _toc_do_arquivo(documento):
    try:
        return documento.get_toc() or []
    except Exception:
        return []


def _so_marcador_do_arquivo(toc, documento) -> bool:
    """O sumario embutido e uma entrada so ("Comecar", "Inicio") num livro de
    muitas paginas? E o marcador que o conversor poe no arquivo, nao o
    sumario do livro: com ele o painel mostrava "Comecar" e nenhum capitulo."""
    try:
        paginas = len(documento)
    except Exception:
        paginas = 0
    return len(toc) <= 1 and paginas >= 30


def embutido(documento):
    toc = _toc_do_arquivo(documento)
    return [] if _so_marcador_do_arquivo(toc, documento) else toc


def _ou_o_marcador(itens, documento):
    """Sem nada melhor (nem impresso, nem titulos), o marcador do arquivo."""
    return itens or _toc_do_arquivo(documento)


def obter(documento):
    """Sumario para exibir: embutido > guardado > impresso (lido agora)."""
    toc = embutido(documento)
    if toc:
        return toc
    caminho = _nome(documento)
    guardado = _ler_cache(caminho)
    if guardado is not None:
        return _ou_o_marcador(guardado.get("itens") or [], documento)
    with _trava:
        guardado = _ler_cache(caminho)
        if guardado is not None:
            return _ou_o_marcador(guardado.get("itens") or [], documento)
        try:
            itens = sumario_impresso(documento)
        except Exception as erro:
            print(f"[Sumario] Leitura do sumario impresso falhou: {erro}")
            itens = []
        # "pendente": nao ha impresso; os titulos ainda serao montados.
        return _ou_o_marcador(
            _gravar_cache(caminho, "impresso" if itens else "pendente", itens)["itens"],
            documento)


def disponivel(documento):
    """O sumario que ja esta pronto (embutido ou guardado), sem montar nada.

    Para quem roda na interface a cada virada de pagina (capitulo atual na
    barra): `obter` pode ler o sumario impresso na hora, e isso leva tempo.
    """
    toc = embutido(documento)
    if toc:
        return toc
    guardado = _ler_cache(_nome(documento))
    return _ou_o_marcador((guardado or {}).get("itens") or [], documento)


def origem(documento):
    """'embutido', 'impresso', 'titulos', 'pendente' ou ''."""
    if embutido(documento):
        return "embutido"
    guardado = _ler_cache(_nome(documento))
    return (guardado or {}).get("origem", "")


def precisa_titulos(documento) -> bool:
    obter(documento)
    return origem(documento) == "pendente"


def montar_por_titulos(motor, cancelar=None):
    """Roda o fallback e guarda. Devolve os itens (ou None se cancelado)."""
    caminho = _nome(motor.doc)
    itens = sumario_por_titulos(motor, cancelar)
    if itens is None:
        return None
    _gravar_cache(caminho, "titulos", itens)
    return itens


def numeros_de_secao(documento):
    """{titulo normalizado sem numero: "1.2"} a partir do sumario.

    Usado pelo motor para devolver ao titulo o numero que o OCR comeu.
    Titulo que se repete com numeros diferentes ("2.1 Introducao", "3.1
    Introducao") fica de fora: nao ha como saber qual e."""
    mapa, ambiguos = {}, set()
    for _nivel, titulo, _pagina in obter(documento):
        achado = _RE_NUMERO.match(titulo.strip())
        if achado and "." in achado.group("num"):
            chave = normalizar(achado.group("resto"))
            if len(chave) < 6:
                continue
            if mapa.get(chave, achado.group("num")) != achado.group("num"):
                ambiguos.add(chave)
            mapa.setdefault(chave, achado.group("num"))
    for chave in ambiguos:
        del mapa[chave]
    return mapa
