# services/ritmo_leitura.py
"""Ritmo de leitura DA PESSOA, para o "~N min restantes" do rodape.

O rodape estimava o tempo com 220 palavras por minuto fixas -- a media de um
adulto lendo prosa. Quem estuda um livro tecnico le na metade disso; quem le
romance, as vezes no dobro. O diario de leitura (`leitura_diaria`: segundos e
paginas por dia e por livro) ja tem o ritmo real; aqui ele vira palavras por
minuto.

PALAVRAS, NAO PAGINAS: uma pagina de romance de bolso e uma de livro tecnico
em A4 diferem por 3x. Cada livro aberto guarda suas palavras por pagina (a
mesma amostra que o leitor ja mede ao abrir) em `configuracoes`
(chave PREFIXO_PALAVRAS + id do livro); dias de livros que nunca foram
abertos desde entao ficam de fora da conta geral ate serem abertos.

ESTIMADOR: a soma das palavras dividida pela soma dos minutos. E a regressao
linear tempo ~ palavras pela origem (Geron, cap. 4) quando a variancia do
tempo cresce com o volume lido -- cada pagina soma o proprio ruido --, cuja
solucao de minimos quadrados ponderados e exatamente essa razao. Dias longos
pesam mais que dias curtos, como deve ser.

DO LIVRO, DOS OUTROS, OU O FIXO -- sem degrau: cada nivel parte do de cima e
caminha para os dados conforme eles chegam (pseudo-contagem):
  geral  = (palavras dos outros livros + 220 x K) / (minutos deles + K)
  livro  = (palavras deste livro + geral x K) / (minutos dele + K)
com K = MINUTOS_DE_CONFIANCA. Com 30 min lidos no livro, metade e o ritmo dele
e metade o geral; com 3 h, 86% e dele. Sem dado nenhum, da exatamente os 220
de antes. (O livro atual fica fora do "geral" para nao contar duas vezes.)
No proprio livro as palavras por pagina se cancelam: o tempo restante vira
"paginas que faltam x tempo medio por pagina NESTE livro", sem depender da
precisao da amostra.

O QUE NAO E RITMO DE LEITURA (descartado antes da conta):
  - dia curto: menos de MINIMO_SEGUNDOS_DIA (o mesmo das estatisticas) ou
    nenhuma pagina avancada;
  - impossivel: mais de SEGUNDOS_MAXIMOS_DIA num dia (versoes antigas, sem o
    teto de ociosidade, chegaram a somar dias de 70 h com o livro aberto);
  - fora da faixa de leitura: abaixo de PPM_MINIMO ou acima de PPM_MAXIMO.
    A marcha mais lenta de leitura de verdade (Carver: "memorizar") fica
    perto de 140 palavras/min; um terco disso (~45) ja nao e ler devagar, e
    livro aberto enquanto se faz outra coisa (anotar, exercicio, parado).
    Acima de ~600 e varredura; acima de 1000, folhear. No diario real ha
    dias de 14 h para 2 paginas e de 91 paginas em 12 min -- nenhum dos dois
    diz quanto tempo falta. Na duvida, o dia sai e fica o valor de antes:
    a estimativa nunca fica pior do que era;
  - atipico para o proprio livro: com 3 dias ou mais, o dia que destoa mais
    de FATOR_ATIPICO vezes da mediana do livro (um dia de releitura com
    anotacoes nao representa o ritmo).

Calculado UMA vez por abertura do livro (uma consulta pequena): o rodape e
redesenhado a cada pagina e so faz uma divisao.
"""
import statistics
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from configuracoes import PALAVRAS_POR_MINUTO
# O teto do dia impossivel e o mesmo da correcao do diario no banco.
from database.sqlite_db import SEGUNDOS_MAXIMOS_DIA, conexao
# O mesmo piso das estatisticas: abrir por engano e fechar nao e leitura.
from services.revisao import MINIMO_SEGUNDOS_DIA

PREFIXO_PALAVRAS = "palavras_pagina:"
# Mesmo corte do leitor: abaixo disso e HQ/livro de imagens, sem ritmo de
# palavras (o rodape mostra paginas restantes).
MINIMO_PALAVRAS_PAGINA = 30
PPM_MINIMO = 40.0
PPM_MAXIMO = 1000.0
FATOR_ATIPICO = 3.0
MINIMO_DIAS_MEDIANA = 3
MINUTOS_DE_CONFIANCA = 30.0


@dataclass
class RitmoLeitura:
    palavras_por_minuto: float
    origem: str                 # 'livro', 'geral' ou 'padrao'
    minutos_livro: float = 0.0  # minutos validos lidos neste livro
    minutos_outros: float = 0.0  # nos outros livros (com palavras por pagina conhecidas)


def dias_validos(dias: Iterable[Tuple[int, int]], palavras_pagina: float) -> List[Tuple[float, float]]:
    """(palavras, minutos) dos dias (segundos, paginas) que medem ritmo."""
    validos = []
    for segundos, paginas in dias:
        segundos, paginas = int(segundos or 0), int(paginas or 0)
        if (segundos < MINIMO_SEGUNDOS_DIA or paginas < 1
                or segundos > SEGUNDOS_MAXIMOS_DIA):
            continue
        palavras, minutos = paginas * float(palavras_pagina), segundos / 60.0
        if PPM_MINIMO <= palavras / minutos <= PPM_MAXIMO:
            validos.append((palavras, minutos))
    if len(validos) >= MINIMO_DIAS_MEDIANA:
        mediana = statistics.median(p / m for p, m in validos)
        validos = [(p, m) for p, m in validos
                   if mediana / FATOR_ATIPICO <= p / m <= mediana * FATOR_ATIPICO]
    return validos


def _aproximar(palavras, minutos, anterior, peso=MINUTOS_DE_CONFIANCA) -> float:
    """O `anterior` vale como se fossem `peso` minutos lidos nele."""
    return (palavras + anterior * peso) / (minutos + peso)


def calcular_ritmo(diario: Dict[str, List[Tuple[int, int]]],
                   palavras_por_livro: Dict[str, float],
                   id_livro: Optional[str]) -> RitmoLeitura:
    """Conta pura (sem banco). `diario`: id_livro -> [(segundos, paginas)];
    `palavras_por_livro`: id_livro -> palavras por pagina (so livros de texto)."""
    w_outros = m_outros = 0.0
    w_livro = m_livro = 0.0
    for livro, dias in diario.items():
        palavras_pagina = palavras_por_livro.get(livro)
        if not palavras_pagina or palavras_pagina < MINIMO_PALAVRAS_PAGINA:
            continue
        validos = dias_validos(dias, palavras_pagina)
        palavras = sum(p for p, _m in validos)
        minutos = sum(m for _p, m in validos)
        if livro == id_livro:
            w_livro, m_livro = palavras, minutos
        else:
            w_outros += palavras
            m_outros += minutos
    geral = _aproximar(w_outros, m_outros, float(PALAVRAS_POR_MINUTO))
    ritmo = _aproximar(w_livro, m_livro, geral)
    origem = "livro" if m_livro > 0 else ("geral" if m_outros > 0 else "padrao")
    return RitmoLeitura(ritmo, origem, round(m_livro, 1), round(m_outros, 1))


def estimar_ritmo(id_livro: str, palavras_pagina: float, gravar: bool = True) -> RitmoLeitura:
    """Ritmo para o livro que esta abrindo. Guarda as palavras por pagina dele
    (para a conta geral dos proximos livros) e le o diario inteiro -- poucas
    centenas de linhas, uma consulta."""
    texto = bool(palavras_pagina) and palavras_pagina >= MINIMO_PALAVRAS_PAGINA
    with conexao() as conn:
        palavras_por_livro = {}
        for linha in conn.execute("SELECT chave, valor FROM configuracoes WHERE chave LIKE ?",
                                  (PREFIXO_PALAVRAS + "%",)):
            try:
                palavras_por_livro[linha["chave"][len(PREFIXO_PALAVRAS):]] = float(linha["valor"])
            except (TypeError, ValueError):
                continue
        if texto:
            guardado = palavras_por_livro.get(id_livro)
            # So regrava se mudou de verdade (> 1%): abrir o livro nao deve
            # ser escrita no banco toda vez.
            if gravar and (not guardado or abs(guardado - palavras_pagina) > 0.01 * guardado):
                conn.execute("INSERT INTO configuracoes (chave, valor) VALUES (?, ?) "
                             "ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
                             (PREFIXO_PALAVRAS + id_livro, f"{float(palavras_pagina):.1f}"))
            palavras_por_livro[id_livro] = float(palavras_pagina)
        else:
            palavras_por_livro.pop(id_livro, None)
        diario: Dict[str, List[Tuple[int, int]]] = {}
        for linha in conn.execute("SELECT id_livro, segundos, paginas FROM leitura_diaria"):
            diario.setdefault(linha["id_livro"], []).append((linha["segundos"], linha["paginas"]))
    return calcular_ritmo(diario, palavras_por_livro, id_livro)
