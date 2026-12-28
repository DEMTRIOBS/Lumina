# tools/avaliar_assistente.py
"""Mede o assistente de estudo: a busca acha o trecho certo? o Guardiao
decide bem quando deixar a IA redigir?

A ideia vem do Capitulo 2 e 3 do "Maos a Obra: Aprendizado de Maquina"
(Geron): antes de mexer num sistema que decide, monte um CONJUNTO DE TESTE
com a resposta conhecida, meca, e escolha os limiares pela curva de
precisao x revocacao -- nao "no olho".

As perguntas saem dos proprios livros, sem ninguem escrever gabarito:
  * titulo   -- cada secao do sumario vira uma pergunta; a resposta certa e
                um trecho das paginas daquela secao;
  * definicao -- cada conceito que o indice viu ser DEFINIDO ("X e ...")
                vira "o que e X?"; a resposta e a pagina da definicao;
  * fora     -- titulos de OUTROS livros que nao tem nada a ver com este
                (menos da metade das palavras existe aqui): o Guardiao
                deveria recusar;
  * natural  -- perguntas escritas com palavras de leitor, de
                tools/perguntas_assistente.json, quando houver para o livro.

Medidas:
  * acerto@1, acerto@3 (os 3 trechos que vao para a IA) e MRR;
  * decisao do Guardiao para quem esta no livro e para quem esta fora -- o
    erro grave e a IA REDIGIR sobre pergunta de fora;
  * a curva: para cada limiar, a precisao (de tudo que passa, quanto e
    pergunta coberta com o trecho certo entre os 3) e a revocacao.

Uso:
    python tools/avaliar_assistente.py --biblioteca [--livros "SQL,Django"] [--json saida.json]
    python tools/avaliar_assistente.py livro.pdf [outro.epub ...] [--json saida.json]
    python tools/avaliar_assistente.py --comparar antes.json depois.json
    python tools/avaliar_assistente.py --biblioteca --livros "SQL" --reescrever
        (liga a IA local instalada e mede a busca com a pergunta reescrita em
        palavras do livro -- ver ia/roteador.termos_de_busca)

A biblioteca e aberta SO PARA LEITURA; os indices sao montados de novo numa
pasta temporaria (assim a medicao ve o codigo atual da busca).
"""
import json
import os
import random
import re
import sys
import tempfile
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)

# Titulos que nao dizem do que a secao trata.
_GENERICOS = re.compile(
    r"^(?:introdu[cç][aã]o|conclus[aã]o|conclus[oõ]es|resumo|exerc[ií]cios?|pref[aá]cio|"
    r"sum[aá]rio|agradecimentos?|refer[eê]ncias|bibliografia|[ií]ndice|sobre o autor|"
    r"sobre os autores|ap[eê]ndice.*|anexo.*|gloss[aá]rio|apresenta[cç][aã]o|"
    r"pr[oó]logo|ep[ií]logo|dedicat[oó]ria|capa|come[cç]ar|cr[eé]ditos|notas?|"
    r"para saber mais|considera[cç][oõ]es finais|pr[oó]ximos passos|revis[aã]o|"
    r"o que vem a seguir|direitos autorais|sinopse|contents|index)$", re.IGNORECASE)
_NUMERACAO = re.compile(
    r"^\s*(?:(?:cap[ií]tulo|chapter|parte|part|se[cç][aã]o)\s+[\dIVXLC]+\s*[:.\-–—]?\s*|"
    r"\d+(?:\.\d+)*\s*[.\-–—:]?\s+)", re.IGNORECASE)

POSITIVOS_POR_LIVRO = 40
DEFINICOES_POR_LIVRO = 20
FORA_POR_LIVRO = 30


def _limpar_titulo(titulo):
    titulo = re.sub(r"\s+", " ", str(titulo or "")).strip()
    titulo = _NUMERACAO.sub("", titulo).strip(" .:-–—")
    return titulo


# ------------------------------------------------------------ montar livros
def _livros(argumentos):
    sys.path.insert(0, AQUI)
    import verificar_motor
    if "--biblioteca" in argumentos:
        livros = verificar_motor.livros_da_biblioteca()
        if "--livros" in argumentos:
            filtros = [f.strip().lower()
                       for f in argumentos[argumentos.index("--livros") + 1].split(",") if f.strip()]
            livros = [(t, c) for t, c in livros if any(f in t.lower() for f in filtros)]
        return livros
    caminhos = [a for i, a in enumerate(argumentos)
                if not a.startswith("--") and (i == 0 or argumentos[i - 1] not in ("--json", "--livros"))]
    return verificar_motor.livros_dos_caminhos(caminhos)


def preparar(livros, avisar=print):
    """[{titulo, paginas, secoes, indice}] com o indice montado agora."""
    os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_avaliar_")
    if RAIZ not in sys.path:
        sys.path.insert(0, RAIZ)
    from services import indice as modulo_indice, pdf_service, sumario
    from services.reflow import MotorReflow
    prontos = []
    for titulo, caminho in livros:
        inicio = time.time()
        try:
            doc = pdf_service.abrir(caminho, usar_guardada=False)
            indice = modulo_indice.construir(doc, "avaliacao", pausa=0)
            toc = [e for e in (sumario.obter(doc) or []) if len(e) >= 3]
            if len(toc) <= 1:
                motor = MotorReflow(doc)
                motor.ocr_ativo = False
                toc = sumario.sumario_por_titulos(motor, pausa=0) or toc
            total = len(doc)
            entradas = sorted(((int(p) - 1, _limpar_titulo(t)) for _n, t, p in toc
                               if p and int(p) >= 1), key=lambda e: e[0])
            secoes = []
            for i, (pagina, nome) in enumerate(entradas):
                fim = entradas[i + 1][0] if i + 1 < len(entradas) else min(total - 1, pagina + 10)
                secoes.append((nome, pagina, max(pagina, fim)))
            prontos.append({"titulo": titulo, "paginas": total, "secoes": secoes,
                            "indice": indice})
            avisar("%-50s %5d pag  %3d secoes  %5d trechos  %5.1fs" % (
                titulo[:50], total, len(secoes), len(indice.blocos), time.time() - inicio))
        except Exception as erro:
            avisar("%s: nao foi possivel montar (%s)" % (titulo, erro))
    return prontos


# --------------------------------------------------------------- perguntas
def _termos(texto):
    from services.indice import _termos as termos
    return list(dict.fromkeys(termos(texto)))


def _naturais():
    caminho = os.path.join(AQUI, "perguntas_assistente.json")
    if not os.path.exists(caminho):
        return {}
    with open(caminho, encoding="utf-8") as arquivo:
        return json.load(arquivo)


def perguntas_do_livro(livro, outros, naturais=None):
    """[(tipo, pergunta, (pagina_ini, pagina_fim) ou None)] -- None = de fora."""
    sorteio = random.Random(livro["titulo"])
    indice = livro["indice"]
    vistos, positivos = set(), []
    for nome, inicio, fim in livro["secoes"]:
        chave = nome.lower()
        if not nome or chave in vistos or _GENERICOS.match(nome) or len(_termos(nome)) < 2:
            continue
        vistos.add(chave)
        positivos.append(("titulo", nome, (inicio, fim)))
    sorteio.shuffle(positivos)
    saida = positivos[:POSITIVOS_POR_LIVRO]

    definicoes = sorted((c for c in indice.entidades.values()
                         if c.definicao and c.pagina_definicao >= 0 and len(c.nome) >= 4),
                        key=lambda c: c.importancia, reverse=True)
    for conceito in definicoes[:DEFINICOES_POR_LIVRO]:
        p = conceito.pagina_definicao
        saida.append(("definicao", "o que é %s?" % conceito.nome, (max(0, p - 1), p + 1)))

    estranhos = []
    for outro in outros:
        for nome, _i, _f in outro["secoes"]:
            termos = _termos(nome)
            if len(termos) < 3 or _GENERICOS.match(nome):
                continue
            presentes = sum(1 for t in termos if t in indice.invertido)
            if presentes * 2 < len(termos):
                estranhos.append(("fora", nome, None))
    sorteio.shuffle(estranhos)
    saida += estranhos[:FORA_POR_LIVRO]

    for chave, lista in (naturais or {}).items():
        if not chave.startswith("_") and chave.lower() in livro["titulo"].lower():
            for item in lista:
                paginas = item.get("paginas")
                faixa = (int(paginas[0]) - 1, int(paginas[-1]) - 1) if paginas else None
                saida.append(("natural" if faixa else "natural_fora", item["pergunta"], faixa))
    return saida


# ------------------------------------------------------- IA local (opcional)
def _cliente_local(pasta_ia_real, avisar=print):
    """(cliente, servidor) da IA local instalada na pasta de dados REAL (so
    leitura: o modelo e o executavel sao lidos, nada e gravado ali)."""
    from ia import local
    from ia.providers import LocalProvider
    local.pasta_ia = lambda: pasta_ia_real
    for chave in ("1.5b", "1b", "0.5b"):
        if os.path.exists(os.path.join(pasta_ia_real, local.MODELOS[chave]["arquivo"])):
            local.definir_modelo(chave)
            break
    servidor = local.ServidorProprio.instancia()
    url = servidor.garantir_no_ar(espera=180)
    if not url:
        raise RuntimeError("a IA local nao subiu")
    avisar("IA local: %s em %s" % (local.modelo_atual()["nome"], url))
    return LocalProvider(url, local.modelo_atual()["nome"]), servidor


REESCRITAS_DE_FORA_POR_LIVRO = 10


# ----------------------------------------------------------------- medir
def avaliar(prontos, avisar=print, cliente=None):
    """{titulo: [registro por pergunta]}. Com `cliente` (IA local), as
    perguntas de leitor e uma amostra das de fora tambem sao buscadas com as
    palavras-chave que a IA sugere (so as que ficaram abaixo do limiar de
    redacao, como faria o assistente)."""
    naturais = _naturais()
    resultado = {}
    redigir = _limiares()[0] if cliente is not None else None
    for livro in prontos:
        outros = [o for o in prontos if o is not livro]
        registros = []
        for tipo, pergunta, faixa in perguntas_do_livro(livro, outros, naturais):
            achados = livro["indice"].buscar(pergunta, 10)
            confianca = achados[0][1] if achados else 0.0
            posicao = None
            if faixa is not None:
                for i, (bloco, _nota) in enumerate(achados):
                    if faixa[0] <= bloco.pagina <= faixa[1]:
                        posicao = i
                        break
            registro = {"tipo": tipo, "pergunta": pergunta, "faixa": faixa,
                        "confianca": round(confianca, 4), "posicao": posicao,
                        "paginas": [b.pagina for b, _n in achados[:3]]}
            if (cliente is not None and confianca < redigir
                    and (tipo.startswith("natural")
                         or (tipo == "fora" and sum(1 for r in registros if r.get("termos") is not None
                                                    and r["tipo"] == "fora") < REESCRITAS_DE_FORA_POR_LIVRO))):
                from ia.roteador import termos_de_busca
                termos = termos_de_busca(cliente, pergunta)
                registro["termos"] = termos
                for nome, consulta in (("so", " ".join(termos)), ("junto", pergunta + " " + " ".join(termos))):
                    alternativa = livro["indice"].buscar(consulta, 10) if termos else []
                    nota = alternativa[0][1] if alternativa else 0.0
                    pos = None
                    if faixa is not None:
                        for i, (bloco, _n) in enumerate(alternativa):
                            if faixa[0] <= bloco.pagina <= faixa[1]:
                                pos = i
                                break
                    registro["confianca_" + nome] = round(nota, 4)
                    registro["posicao_" + nome] = pos
            registros.append(registro)
        resultado[livro["titulo"]] = registros
    return resultado


def _limiares():
    if RAIZ not in sys.path:
        sys.path.insert(0, RAIZ)
    from ia import roteador
    return roteador.LIMIAR_REDIGIR, roteador.LIMIAR_TRECHOS


def medidas(registros, redigir=None, trechos=None):
    if redigir is None or trechos is None:
        padrao = _limiares()
        redigir = padrao[0] if redigir is None else redigir
        trechos = padrao[1] if trechos is None else trechos
    dentro = [r for r in registros if r["faixa"] is not None]
    fora = [r for r in registros if r["faixa"] is None]
    m = {"perguntas": len(registros), "dentro": len(dentro), "fora": len(fora)}
    if dentro:
        m["acerto@1"] = sum(1 for r in dentro if r["posicao"] == 0) / len(dentro)
        m["acerto@3"] = sum(1 for r in dentro if r["posicao"] is not None and r["posicao"] < 3) / len(dentro)
        m["mrr"] = sum(1.0 / (r["posicao"] + 1) for r in dentro if r["posicao"] is not None) / len(dentro)
        m["dentro_redige"] = sum(1 for r in dentro if r["confianca"] >= redigir) / len(dentro)
        m["dentro_recusa"] = sum(1 for r in dentro if r["confianca"] < trechos) / len(dentro)
        redigidas = [r for r in dentro if r["confianca"] >= redigir]
        if redigidas:
            m["redige_com_trecho_certo"] = sum(
                1 for r in redigidas if r["posicao"] is not None and r["posicao"] < 3) / len(redigidas)
    if fora:
        m["fora_redige"] = sum(1 for r in fora if r["confianca"] >= redigir) / len(fora)
        m["fora_mostra"] = sum(1 for r in fora if trechos <= r["confianca"] < redigir) / len(fora)
        m["fora_recusa"] = sum(1 for r in fora if r["confianca"] < trechos) / len(fora)
    return m


def curva(registros):
    """[(limiar, precisao, revocacao, fora_passa)]. Bom = pergunta coberta
    com o trecho certo entre os 3; precisao = de tudo que passa, quanto e bom."""
    def bom(r):
        return r["faixa"] is not None and r["posicao"] is not None and r["posicao"] < 3
    total_bons = sum(1 for r in registros if bom(r)) or 1
    fora = [r for r in registros if r["faixa"] is None]
    pontos = []
    for passo in range(20, 100, 5):
        limiar = passo / 100
        passam = [r for r in registros if r["confianca"] >= limiar]
        bons = sum(1 for r in passam if bom(r))
        precisao = bons / len(passam) if passam else 1.0
        fora_passa = (sum(1 for r in fora if r["confianca"] >= limiar) / len(fora)) if fora else 0.0
        pontos.append((limiar, precisao, bons / total_bons, fora_passa))
    return pontos


def sugerir(registros):
    """Limiares pela curva: redigir = menor limiar com precisao >= 0,95 e
    nenhuma pergunta de fora passando; trechos = menor limiar que recusa ao
    menos 90% das perguntas de fora."""
    pontos = curva(registros)
    redigir = next((l for l, p, _r, f in pontos if p >= 0.95 and f == 0.0), None)
    trechos = next((l for l, _p, _r, f in pontos if f <= 0.10), None)
    return redigir, trechos


# --------------------------------------------------------------- relatorio
def _pct(valor):
    return "  -  " if valor is None else "%4.0f%%" % (valor * 100)


def resumo(resultado, avisar=print):
    redigir, trechos = _limiares()
    todos = []
    avisar("\nLimiares atuais: redigir >= %.2f, trechos >= %.2f" % (redigir, trechos))
    avisar("%-42s %5s %6s %6s %6s %7s %7s %7s %7s" % (
        "livro", "perg", "ac@1", "ac@3", "MRR", "dentro", "redige", "fora", "fora"))
    avisar("%-42s %5s %6s %6s %6s %7s %7s %7s %7s" % (
        "", "", "", "", "", "recusa", "certo", "redige", "recusa"))
    for titulo, registros in resultado.items():
        todos += registros
        m = medidas(registros)
        avisar("%-42s %5d %6s %6s %6s %7s %7s %7s %7s" % (
            titulo[:42], m["perguntas"], _pct(m.get("acerto@1")), _pct(m.get("acerto@3")),
            _pct(m.get("mrr")), _pct(m.get("dentro_recusa")), _pct(m.get("redige_com_trecho_certo")),
            _pct(m.get("fora_redige")), _pct(m.get("fora_recusa"))))
    if not todos:
        return
    m = medidas(todos)
    avisar("%-42s %5d %6s %6s %6s %7s %7s %7s %7s" % (
        "TOTAL", m["perguntas"], _pct(m.get("acerto@1")), _pct(m.get("acerto@3")),
        _pct(m.get("mrr")), _pct(m.get("dentro_recusa")), _pct(m.get("redige_com_trecho_certo")),
        _pct(m.get("fora_redige")), _pct(m.get("fora_recusa"))))
    for tipo in ("titulo", "definicao", "natural"):
        sub = [r for r in todos if r["tipo"] == tipo]
        if sub:
            ms = medidas(sub)
            avisar("  %-10s %4d perguntas: acerto@3 %s  MRR %s  recusadas %s" % (
                tipo, len(sub), _pct(ms.get("acerto@3")), _pct(ms.get("mrr")),
                _pct(ms.get("dentro_recusa"))))
    avisar("\nCurva (todas as perguntas): limiar | precisao | revocacao | de fora que passa")
    for limiar, precisao, revocacao, fora in curva(todos):
        marca = ""
        if abs(limiar - redigir) < 1e-9:
            marca = "  <- redigir hoje"
        elif abs(limiar - trechos) < 1e-9:
            marca = "  <- trechos hoje"
        avisar("   %.2f   %s   %s   %s%s" % (limiar, _pct(precisao), _pct(revocacao), _pct(fora), marca))
    novo_redigir, novo_trechos = sugerir(todos)
    avisar("\nSugestao pela curva: redigir >= %s, trechos >= %s" % (
        "%.2f" % novo_redigir if novo_redigir else "?", "%.2f" % novo_trechos if novo_trechos else "?"))


def com_reescrita(registros, estrategia):
    """Os registros como ficariam com a reescrita: quando a busca com as
    palavras da IA da nota MAIOR que a original, vale a dela."""
    saida = []
    for r in registros:
        nota = r.get("confianca_" + estrategia)
        if nota is not None and nota > r["confianca"]:
            r = dict(r, confianca=nota, posicao=r.get("posicao_" + estrategia))
        saida.append(r)
    return saida


def resumo_reescrita(resultado, avisar=print):
    todos = [r for regs in resultado.values() for r in regs]
    if not any("termos" in r for r in todos):
        return
    redigir, trechos = _limiares()
    avisar("\nReescrita pela IA local (so perguntas abaixo de %.2f):" % redigir)
    for rotulo, regs in (("sem reescrita", todos), ("so palavras da IA", com_reescrita(todos, "so")),
                         ("pergunta + palavras", com_reescrita(todos, "junto"))):
        nat = [r for r in regs if r["tipo"] == "natural"]
        fora = [r for r in regs if r["faixa"] is None]
        mn, mf = medidas(nat), medidas(fora)
        avisar("  %-20s leitor: acerto@3 %s MRR %s recusadas %s | fora: redige %s mostra %s recusa %s" % (
            rotulo, _pct(mn.get("acerto@3")), _pct(mn.get("mrr")), _pct(mn.get("dentro_recusa")),
            _pct(mf.get("fora_redige")), _pct(mf.get("fora_mostra")), _pct(mf.get("fora_recusa"))))
    exemplos = [r for r in todos if r.get("termos")][:12]
    for r in exemplos:
        avisar("    %r -> %s" % (r["pergunta"][:55], ", ".join(r["termos"])[:90]))


def comparar(antes, depois, avisar=print):
    todos_a, todos_d = [], []
    for titulo in depois:
        if titulo not in antes:
            continue
        todos_a += antes[titulo]
        todos_d += depois[titulo]
        a, d = medidas(antes[titulo]), medidas(depois[titulo])
        avisar("%-42s acerto@3 %s -> %s   MRR %s -> %s   fora redige %s -> %s" % (
            titulo[:42], _pct(a.get("acerto@3")), _pct(d.get("acerto@3")), _pct(a.get("mrr")),
            _pct(d.get("mrr")), _pct(a.get("fora_redige")), _pct(d.get("fora_redige"))))
    if todos_a:
        a, d = medidas(todos_a), medidas(todos_d)
        avisar("%-42s acerto@3 %s -> %s   MRR %s -> %s   fora redige %s -> %s" % (
            "TOTAL", _pct(a.get("acerto@3")), _pct(d.get("acerto@3")), _pct(a.get("mrr")),
            _pct(d.get("mrr")), _pct(a.get("fora_redige")), _pct(d.get("fora_redige"))))
        for tipo in ("titulo", "definicao", "natural"):
            sa = [r for r in todos_a if r["tipo"] == tipo]
            sd = [r for r in todos_d if r["tipo"] == tipo]
            if sa and sd:
                avisar("  %-10s acerto@3 %s -> %s   MRR %s -> %s" % (
                    tipo, _pct(medidas(sa).get("acerto@3")), _pct(medidas(sd).get("acerto@3")),
                    _pct(medidas(sa).get("mrr")), _pct(medidas(sd).get("mrr"))))


def main(argumentos):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--comparar" in argumentos:
        i = argumentos.index("--comparar")
        with open(argumentos[i + 1], encoding="utf-8") as a, open(argumentos[i + 2], encoding="utf-8") as b:
            comparar(json.load(a), json.load(b))
        return 0
    if "--ler" in argumentos:
        with open(argumentos[argumentos.index("--ler") + 1], encoding="utf-8") as arquivo:
            resultado = json.load(arquivo)
    else:
        livros = _livros(argumentos)
        if not livros:
            print("Nenhum livro.")
            return 1
        pasta_ia_real = os.path.join(os.environ.get("APPDATA", ""), "Lumina", "ia")
        prontos = preparar(livros)
        cliente = servidor = None
        if "--reescrever" in argumentos:
            cliente, servidor = _cliente_local(pasta_ia_real)
        try:
            resultado = avaliar(prontos, cliente=cliente)
        finally:
            if servidor is not None:
                servidor.parar()
        if "--json" in argumentos:
            with open(argumentos[argumentos.index("--json") + 1], "w", encoding="utf-8") as arquivo:
                json.dump(resultado, arquivo, ensure_ascii=False)
    resumo(resultado)
    resumo_reescrita(resultado)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
