# services/modelo_esquecimento.py
"""Modelo de esquecimento pessoal: quando ESTA pessoa esquece um cartao.

O SM-2 (services/revisao.py) e uma regra fixa, igual para todo mundo: acertou,
o intervalo cresce pela facilidade. Ele nao sabe se a pessoa ainda lembra no
dia marcado -- so marca a data. Com o historico das respostas (tabela
`historico_revisao`) da para MEDIR em que proporcao ela lembra depois de N
dias, para cartoes de tal idade e de tal historico de erros, e marcar a
proxima revisao no dia em que a chance de lembrar ainda esta na meta.

MODELO: regressao logistica (Geron, "Maos a Obra", cap. 4), treinada por
gradiente descendente em Python puro -- o instalador nao leva numpy. Ela da a
chance de lembrar (nota >= 3) a partir de quatro atributos:

  tempo       log(1 + dias desde a revisao anterior)  -- o esquecimento
  repeticoes  log(1 + acertos seguidos antes)         -- forca da memoria
  facilidade  facilidade do SM-2 antes da resposta    -- o quanto o cartao e facil
  erros       log(1 + erros anteriores do cartao)     -- cartao que ja escapou

Log nos contadores porque a memoria anda em proporcao: passar de 2 para 4
dias pesa como passar de 20 para 40. Os atributos sao padronizados (media 0,
desvio 1, medidos no treino) -- sem isso o gradiente descendente anda em
zigue-zague (cap. 4, "certifique-se de que os atributos tem escala parecida").

O INTERVALO AGENDADO NAO E ATRIBUTO, de proposito. Ele e justamente o que o
modelo vai escolher: com ele no modelo, a conta "qual o maior intervalo que
ainda da 90%?" fica circular -- o SM-2 da intervalos longos aos cartoes que ja
provaram ser fortes, e o modelo aprenderia que "intervalo longo = lembra",
recomendando intervalos cada vez maiores. Os atributos acima descrevem a
memoria sem depender da data escolhida; o intervalo fica no historico como
referencia da comparacao com o SM-2.

ADOCAO -- so com evidencia, nunca por palpite:
  1. Dados: pelo menos MINIMO_RESPOSTAS respostas espacadas (revisao de um
     cartao ja visto, em outro dia) e MINIMO_ERROS erros E acertos no treino.
     Com menos, a validacao teria poucas dezenas de casos -- pouco para
     separar um modelo bom de sorte -- e a regra classica de ~5 a 10 eventos
     por atributo da regressao logistica pede algumas dezenas de erros.
  2. Separacao POR TEMPO: as respostas mais recentes (FRACAO_VALIDACAO, no
     minimo MINIMO_VALIDACAO) ficam de fora do treino e servem so para
     validar. E o cenario real: o modelo preve respostas que ainda nao
     aconteceram. Nada e ajustado olhando a validacao (cap. 2: nao
     "bisbilhotar" os dados de teste) -- a regularizacao e fixa, a priori.
  3. Comparacao com o SM-2 pela perda logaritmica. O SM-2 nao da
     probabilidade nenhuma; usamos a hipotese embutida nele: a memoria decai
     exponencialmente (Ebbinghaus) e no dia marcado ainda resta uma retencao
     r, isto e, p = r ** (dias / intervalo_do_SM-2). r e MEDIDO no treino da
     propria pessoa (se ela acerta 87% no dia marcado, r ~ 0,87): o SM-2 entra
     na disputa ja calibrado, para o modelo nao ganhar de um espantalho.
  4. O modelo so vence se a perda media na validacao for menor E a melhora
     for estatisticamente clara: teste pareado, z >= Z_ADOCAO (95%
     unilateral). Empate ou vitoria apertada = continua o SM-2.
  5. Sanidade: o peso do tempo tem de ser negativo (mais dias, menos
     memoria). Um modelo que diz o contrario aprendeu ruido.
Adotado, o modelo e reajustado com TODAS as respostas (treino + validacao),
como no fim do cap. 2: a validacao decide, o modelo final usa tudo.

INTERVALO com o modelo adotado: o maior numero de dias em que a chance
prevista de lembrar ainda fica >= META_RETENCAO (0,90 -- o padrao do Anki/
FSRS e do SuperMemo). Como a chance cai com o tempo, a conta tem solucao
fechada (sem busca). Limites: entre FATOR_MINIMO e FATOR_MAXIMO vezes o que o
SM-2 daria, e nunca menos de 1 dia. Um modelo de poucas centenas de respostas
corrige a calibragem, mas nao merece poder de sumir com um cartao por meses
nem de soterrar a pessoa de revisoes.
"""
import math
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

VERSAO = 1
NOMES_ATRIBUTOS = ("tempo", "repeticoes", "facilidade", "erros")

META_RETENCAO = 0.90
MINIMO_RESPOSTAS = 150
MINIMO_ERROS = 20
FRACAO_VALIDACAO = 0.20
MINIMO_VALIDACAO = 30
Z_ADOCAO = 1.645
# L2 leve e FIXA: escolhe-la olhando a validacao seria usar a validacao duas
# vezes (para ajustar e para julgar).
REGULARIZACAO = 0.01
FATOR_MINIMO = 0.5
FATOR_MAXIMO = 2.0
# Teto do treino: as respostas mais recentes bastam (e acompanham a pessoa
# se a memoria dela muda), e o treino fica em fracao de segundo.
MAXIMO_RESPOSTAS = 5000

_EPS = 1e-6              # perda log: nunca log(0)
_ITERACOES = 3000
_TOLERANCIA = 1e-6


@dataclass(frozen=True)
class Resposta:
    """Uma revisao espacada, com o estado do cartao ANTES da resposta."""
    dias: int               # dias desde a revisao anterior (>= 1)
    intervalo_sm2: int      # intervalo que o SM-2 tinha marcado (>= 1)
    repeticoes: int         # acertos seguidos antes
    facilidade: float
    erros: int              # erros anteriores do cartao
    lembrou: bool           # nota >= 3


def atributos(dias, repeticoes, facilidade, erros) -> Tuple[float, float, float, float]:
    """Os quatro atributos, na ordem de NOMES_ATRIBUTOS (o tempo primeiro)."""
    return (math.log1p(max(0.0, float(dias))), math.log1p(max(0, int(repeticoes))),
            float(facilidade), math.log1p(max(0, int(erros))))


def _sigmoide(z):
    # Forma estavel: exp de numero grande positivo estoura.
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def perda_logaritmica(p, lembrou) -> float:
    p = min(1.0 - _EPS, max(_EPS, float(p)))
    return -math.log(p if lembrou else 1.0 - p)


# ================================================================== treino
def _padronizacao(linhas):
    m, d = len(linhas), len(linhas[0])
    medias = [sum(linha[j] for linha in linhas) / m for j in range(d)]
    desvios = []
    for j in range(d):
        variancia = sum((linha[j] - medias[j]) ** 2 for linha in linhas) / m
        # Atributo constante no treino (todo cartao com 0 erros): desvio 1
        # deixa a coluna em zero, sem dividir por zero.
        desvios.append(math.sqrt(variancia) if variancia > 1e-12 else 1.0)
    return medias, desvios


def _gradiente(X, ys, w, l2):
    """Gradiente da perda log media + L2 (o intercepto nao e penalizado)."""
    k = len(w)
    g = [0.0] * k
    for x, y in zip(X, ys):
        erro = _sigmoide(sum(wi * xi for wi, xi in zip(w, x))) - y
        for j in range(k):
            g[j] += erro * x[j]
    m = float(len(ys))
    g = [gj / m for gj in g]
    for j in range(1, k):
        g[j] += l2 * w[j]
    return g


def treinar_logistica(X, ys, l2=REGULARIZACAO, iteracoes=_ITERACOES,
                      tolerancia=_TOLERANCIA) -> List[float]:
    """Pesos [intercepto, w1..wd] por gradiente descendente.

    `X`: linhas JA padronizadas, sem a coluna do intercepto; `ys`: 0/1.
    Passo fixo 1/L, onde L = traco(X'X/m)/4 + l2 limita a curvatura da perda
    logistica -- com ele cada passo nunca piora a perda (nada de taxa de
    aprendizado "no chute"). Com o embalo de Nesterov (cap. 11 do Geron) e o
    reinicio quando o embalo passa do ponto, converge em poucas centenas de
    passos mesmo com atributos correlacionados.
    """
    X = [(1.0,) + tuple(x) for x in X]
    ys = [1.0 if y else 0.0 for y in ys]
    k = len(X[0])
    traco = sum(sum(v * v for v in x) for x in X) / len(X)
    passo = 1.0 / (0.25 * traco + l2)
    w = [0.0] * k
    anterior = list(w)
    embalo = 1.0
    for _ in range(iteracoes):
        proximo_embalo = (1.0 + math.sqrt(1.0 + 4.0 * embalo * embalo)) / 2.0
        beta = (embalo - 1.0) / proximo_embalo
        olhar = [wi + beta * (wi - ai) for wi, ai in zip(w, anterior)]
        g = _gradiente(X, ys, olhar, l2)
        novo = [oi - passo * gi for oi, gi in zip(olhar, g)]
        # Reinicio adaptativo (O'Donoghue e Candes): o embalo empurrou contra
        # o gradiente -- zera e segue como gradiente simples.
        if sum(gi * (ni - wi) for gi, ni, wi in zip(g, novo, w)) > 0:
            proximo_embalo = 1.0
        anterior, w, embalo = w, novo, proximo_embalo
        if max(abs(gi) for gi in g) < tolerancia:
            break
    return w


def ajustar(respostas: Sequence[Resposta]) -> dict:
    """Modelo {pesos, medias, desvios} treinado nestas respostas."""
    linhas = [atributos(r.dias, r.repeticoes, r.facilidade, r.erros) for r in respostas]
    medias, desvios = _padronizacao(linhas)
    X = [[(v - mu) / s for v, mu, s in zip(linha, medias, desvios)] for linha in linhas]
    pesos = treinar_logistica(X, [r.lembrou for r in respostas])
    return {"pesos": pesos, "medias": medias, "desvios": desvios}


def prever(modelo: dict, dias, repeticoes, facilidade, erros) -> float:
    """Chance (0..1) de lembrar depois de `dias`, para o cartao neste estado."""
    pesos, medias, desvios = modelo["pesos"], modelo["medias"], modelo["desvios"]
    z = pesos[0]
    for w, v, mu, s in zip(pesos[1:], atributos(dias, repeticoes, facilidade, erros),
                           medias, desvios):
        z += w * (v - mu) / s
    return _sigmoide(z)


# ======================================================= referencia: o SM-2
def prever_sm2(retencao, dias, intervalo_sm2) -> float:
    """Curva de esquecimento implicita no SM-2: no dia marcado resta
    `retencao`; antes, mais; depois, menos -- exponencial (Ebbinghaus)."""
    return float(retencao) ** (max(0.0, float(dias)) / max(1.0, float(intervalo_sm2)))


def ajustar_retencao_sm2(respostas: Sequence[Resposta]) -> float:
    """A retencao r que melhor explica estas respostas na curva do SM-2
    (maxima verossimilhanca, por secao aurea em [0,30; 0,995])."""
    def perda(r):
        return sum(perda_logaritmica(prever_sm2(r, x.dias, x.intervalo_sm2), x.lembrou)
                   for x in respostas)

    a, b = 0.30, 0.995
    razao = (math.sqrt(5.0) - 1.0) / 2.0
    c, d = b - razao * (b - a), a + razao * (b - a)
    fc, fd = perda(c), perda(d)
    for _ in range(40):          # 0,618^40: precisao muito abaixo de 0,001
        if fc < fd:
            b, d, fd = d, c, fc
            c = b - razao * (b - a)
            fc = perda(c)
        else:
            a, c, fc = c, d, fd
            d = a + razao * (b - a)
            fd = perda(d)
    return (a + b) / 2.0


# ================================================================== adocao
@dataclass
class Avaliacao:
    adotado: bool
    motivo: str                       # em portugues simples, para log/suporte
    # 'pouco_dado', 'poucos_erros', 'sem_esquecimento', 'nao_melhor' ou 'adotado'
    codigo: str = ""
    respostas: int = 0                # respostas espacadas usadas
    treino: int = 0
    validacao: int = 0
    erros_treino: int = 0
    perda_modelo: Optional[float] = None    # media na validacao
    perda_sm2: Optional[float] = None       # media na validacao
    z: Optional[float] = None
    retencao_sm2: Optional[float] = None
    modelo: Optional[dict] = field(default=None)   # so quando adotado

    def como_dict(self) -> dict:
        dados = {"versao": VERSAO, "adotado": bool(self.adotado), "motivo": self.motivo,
                 "codigo": self.codigo, "respostas": self.respostas, "treino": self.treino,
                 "validacao": self.validacao, "erros_treino": self.erros_treino}
        for nome in ("perda_modelo", "perda_sm2", "z", "retencao_sm2"):
            valor = getattr(self, nome)
            if valor is not None and math.isfinite(valor):
                dados[nome] = round(valor, 5)
        if self.adotado and self.modelo:
            dados["modelo"] = self.modelo
        return dados


def respostas_utilizaveis(respostas: Sequence[Resposta]) -> List[Resposta]:
    """So revisoes espacadas: a primeira vez de um cartao e aprendizado, e a
    repeticao no mesmo dia (errou e viu de novo na sessao) nao testa memoria
    de longo prazo."""
    uteis = [r for r in respostas if r.dias >= 1 and r.intervalo_sm2 >= 1]
    return uteis[-MAXIMO_RESPOSTAS:]


def separar_por_tempo(respostas: Sequence[Resposta]):
    """(treino, validacao): as MAIS RECENTES validam. Sortear as linhas
    misturaria o futuro no treino -- o modelo pareceria melhor do que e."""
    n_validacao = max(MINIMO_VALIDACAO, int(round(len(respostas) * FRACAO_VALIDACAO)))
    return list(respostas[:-n_validacao]), list(respostas[-n_validacao:])


def avaliar(respostas: Sequence[Resposta]) -> Avaliacao:
    """Treina, valida contra o SM-2 e decide. `respostas` em ordem cronologica."""
    respostas = respostas_utilizaveis(respostas)
    n = len(respostas)
    if n < MINIMO_RESPOSTAS:
        return Avaliacao(False, f"pouco dado: {n} de {MINIMO_RESPOSTAS} respostas",
                         "pouco_dado", respostas=n)

    treino, validacao = separar_por_tempo(respostas)
    erros = sum(1 for r in treino if not r.lembrou)
    resultado = Avaliacao(False, "", respostas=n, treino=len(treino),
                          validacao=len(validacao), erros_treino=erros)
    if min(erros, len(treino) - erros) < MINIMO_ERROS:
        resultado.codigo = "poucos_erros"
        resultado.motivo = (f"poucos erros e acertos para medir o esquecimento: {erros} erros "
                            f"em {len(treino)} respostas de treino (mínimo {MINIMO_ERROS} de cada)")
        return resultado

    modelo = ajustar(treino)
    retencao = ajustar_retencao_sm2(treino)
    diferencas, soma_modelo, soma_sm2 = [], 0.0, 0.0
    for r in validacao:
        perda_modelo = perda_logaritmica(
            prever(modelo, r.dias, r.repeticoes, r.facilidade, r.erros), r.lembrou)
        perda_sm2 = perda_logaritmica(prever_sm2(retencao, r.dias, r.intervalo_sm2), r.lembrou)
        soma_modelo += perda_modelo
        soma_sm2 += perda_sm2
        diferencas.append(perda_sm2 - perda_modelo)
    m = len(validacao)
    media = sum(diferencas) / m
    variancia = sum((d - media) ** 2 for d in diferencas) / max(1, m - 1)
    erro_padrao = math.sqrt(variancia / m)
    if erro_padrao > 0:
        z = media / erro_padrao
    else:
        z = math.inf if media > 0 else 0.0
    resultado.perda_modelo = soma_modelo / m
    resultado.perda_sm2 = soma_sm2 / m
    resultado.z = z
    resultado.retencao_sm2 = retencao

    if modelo["pesos"][1] >= 0:
        resultado.codigo = "sem_esquecimento"
        resultado.motivo = "o modelo não encontrou esquecimento com o passar dos dias (ruído)"
        return resultado
    if not (resultado.perda_modelo < resultado.perda_sm2 and z >= Z_ADOCAO):
        resultado.codigo = "nao_melhor"
        resultado.motivo = (f"não foi claramente melhor que o SM-2 na validação "
                            f"(perda {resultado.perda_modelo:.3f} x {resultado.perda_sm2:.3f}, "
                            f"z = {z:.2f})")
        return resultado

    final = ajustar(respostas)
    if final["pesos"][1] >= 0:
        resultado.codigo = "sem_esquecimento"
        resultado.motivo = "o modelo final não encontrou esquecimento com o passar dos dias"
        return resultado
    resultado.adotado = True
    resultado.codigo = "adotado"
    resultado.modelo = final
    resultado.motivo = (f"melhor que o SM-2 na validação (perda {resultado.perda_modelo:.3f} x "
                        f"{resultado.perda_sm2:.3f}, z = {z:.2f})")
    return resultado


# =============================================================== intervalo
def modelo_valido(modelo) -> bool:
    """Confere a forma do modelo lido da configuracao (pode vir corrompido)."""
    try:
        pesos, medias, desvios = modelo["pesos"], modelo["medias"], modelo["desvios"]
        d = len(NOMES_ATRIBUTOS)
        return (len(pesos) == d + 1 and len(medias) == d and len(desvios) == d
                and all(math.isfinite(float(v)) for v in (*pesos, *medias, *desvios))
                and all(float(s) > 0 for s in desvios) and float(pesos[1]) < 0)
    except (KeyError, TypeError, ValueError):
        return False


def limites_do_intervalo(intervalo_sm2) -> Tuple[int, int]:
    """(menor, maior) intervalo permitido ao modelo, a partir do SM-2."""
    intervalo_sm2 = max(1, int(intervalo_sm2))
    menor = max(1, math.ceil(intervalo_sm2 * FATOR_MINIMO))
    maior = max(menor, int(intervalo_sm2 * FATOR_MAXIMO))
    return menor, maior


def intervalo_personalizado(modelo: dict, repeticoes, facilidade, erros, intervalo_sm2,
                            meta: float = META_RETENCAO) -> int:
    """Maior numero de dias com chance prevista de lembrar >= `meta`, dentro
    de limites_do_intervalo(intervalo_sm2). O estado e o DEPOIS da resposta
    (repeticoes, facilidade e erros ja atualizados)."""
    menor, maior = limites_do_intervalo(intervalo_sm2)
    pesos, medias, desvios = modelo["pesos"], modelo["medias"], modelo["desvios"]
    peso_tempo = float(pesos[1])
    if peso_tempo >= 0:
        return max(1, int(intervalo_sm2))
    # Parte do z que nao depende do tempo.
    _tempo, *outros = atributos(0, repeticoes, facilidade, erros)
    resto = float(pesos[0])
    for w, v, mu, s in zip(pesos[2:], outros, medias[1:], desvios[1:]):
        resto += w * (v - mu) / s
    # sigmoide(resto + w_t * (log1p(t) - mu_t)/s_t) >= meta
    #   <=> log1p(t) <= mu_t + s_t * (logit(meta) - resto) / w_t   (w_t < 0)
    logit_meta = math.log(meta / (1.0 - meta))
    limite_log = medias[0] + desvios[0] * (logit_meta - resto) / peso_tempo
    if limite_log >= math.log1p(maior):
        return maior
    if limite_log < math.log1p(menor):
        return menor
    # +1e-9: expm1(log1p(6)) pode dar 5,9999999 e o floor perderia um dia.
    return max(menor, min(maior, int(math.floor(math.expm1(limite_log) + 1e-9))))
