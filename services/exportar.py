# services/exportar.py
"""Exporta grifos, anotacoes e marcadores de um livro para Markdown.

Estudar e grifar so vale metade se o que foi grifado fica preso dentro do
leitor. O Markdown abre em qualquer editor, cola no Notion/Obsidian e
imprime limpo.
"""
import time

from core.texto import plural


def _capitulo_por_pagina(sumario):
    """Funcao pagina(0-based) -> titulo do capitulo em que ela esta."""
    entradas = sorted((
        (max(0, int(item[2]) - 1), str(item[1]).strip())
        for item in (sumario or [])
        if len(item) >= 3 and item[1] and item[2]),
        # So pela pagina: em ordem alfabetica, "Capitulo 4" passava na frente
        # de "4.1" quando os dois comecam na mesma folha.
        key=lambda entrada: entrada[0])

    def capitulo(pagina):
        atual = ""
        for inicio, titulo in entradas:
            if inicio > pagina:
                break
            atual = titulo
        return atual

    return capitulo


# Grifo na cor do tema sai sem marca; as outras cores levam a sua.
_MARCA_COR = {"verde": "🟢", "azul": "🔵", "laranja": "🟠"}


def _citar(texto):
    linhas = " ".join((texto or "").split())
    return "> " + linhas


def gerar_markdown(livro, grifos, notas, marcadores, sumario=None):
    """Monta o documento.

    livro: dict com titulo/autor/total_paginas
    grifos: [(pagina, trecho, criado_em[, cor])]
    notas: [(pagina, texto)]
    marcadores: [(pagina, rotulo)]
    sumario: get_toc() do PyMuPDF, para agrupar por capitulo
    """
    titulo = (livro.get("titulo") or "Sem título").strip()
    autor = (livro.get("autor") or "").strip()
    capitulo = _capitulo_por_pagina(sumario)

    saida = [f"# {titulo}"]
    if autor:
        saida.append(f"*{autor}*")
    saida.append("")
    saida.append(f"Exportado pelo Lumina em {time.strftime('%d/%m/%Y %H:%M')} · "
                 f"{plural(len(grifos), 'grifo')} · "
                 f"{plural(len(notas), 'anotação', 'anotações')} · "
                 f"{plural(len(marcadores), 'marcador', 'marcadores')}")
    saida.append("")

    # Grifos e notas lado a lado, pagina por pagina: a nota da pagina
    # costuma comentar justamente o que foi grifado nela.
    por_pagina = {}
    cores_usadas = set()
    for pagina, trecho, *resto in grifos:
        # 4o campo (opcional): a cor do grifo. Vira uma marca no começo da
        # citação -- quem separa "definição" de "dúvida" por cor não perde
        # isso ao levar os grifos para outro lugar.
        cor = resto[1] if len(resto) > 1 else ""
        marca = _MARCA_COR.get(cor, "")
        if marca:
            cores_usadas.add(cor)
        por_pagina.setdefault(int(pagina), {"grifos": [], "nota": ""})["grifos"].append(
            (marca + " " if marca else "") + " ".join((trecho or "").split()))
    if cores_usadas:
        saida.append("Cores: " + " · ".join(
            f"{_MARCA_COR[cor]} {cor}" for cor in _MARCA_COR if cor in cores_usadas))
        saida.append("")
    for pagina, texto in notas:
        por_pagina.setdefault(int(pagina), {"grifos": [], "nota": ""})["nota"] = texto

    if por_pagina:
        saida.append("## Grifos e anotações")
        saida.append("")
        capitulo_atual = None
        for pagina in sorted(por_pagina):
            cap = capitulo(pagina)
            if cap and cap != capitulo_atual:
                saida.append(f"### {cap}")
                saida.append("")
                capitulo_atual = cap
            saida.append(f"**Página {pagina + 1}**")
            saida.append("")
            for trecho in por_pagina[pagina]["grifos"]:
                saida.append(_citar(trecho))
                saida.append("")
            nota = (por_pagina[pagina]["nota"] or "").strip()
            if nota:
                saida.append("📝 " + nota.replace("\n", "  \n"))
                saida.append("")

    if marcadores:
        saida.append("## Marcadores")
        saida.append("")
        for pagina, rotulo in marcadores:
            cap = capitulo(int(pagina))
            detalhe = rotulo or cap
            saida.append(f"- Página {int(pagina) + 1}" + (f" — {detalhe}" if detalhe else ""))
        saida.append("")

    if not por_pagina and not marcadores:
        saida.append("_Nenhum grifo, anotação ou marcador neste livro ainda._")
        saida.append("")

    return "\n".join(saida)
