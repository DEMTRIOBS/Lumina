# services/qr.py
"""Gerador de QR code minimo, sem dependencias.

Existe por um unico motivo: mostrar na tela o endereco do leitor de celular
(ui/celular.py). Trazer uma biblioteca inteira para desenhar ~50 caracteres
seria mais um pacote para o PyInstaller empacotar e para quebrar no build.

Recorte deliberado do padrao (ISO/IEC 18004):
  - so o modo BYTE (o endereco tem letras minusculas, ":" "/" "?" "=");
  - so o nivel de correcao M (15%): folga suficiente para foto de tela;
  - versoes 1 a 10 (ate 213 bytes) -- um endereco usa a versao 3 ou 4.

A saida foi conferida modulo a modulo contra a biblioteca `segno` em todas as
versoes e mascaras; tests/test_qr.py guarda vetores conhecidos do padrao.
"""

VERSAO_MAXIMA = 10

# versao -> (codewords de correcao por bloco, [(n. de blocos, codewords de dados)])
_BLOCOS_M = {
    1: (10, [(1, 16)]),
    2: (16, [(1, 28)]),
    3: (26, [(1, 44)]),
    4: (18, [(2, 32)]),
    5: (24, [(2, 43)]),
    6: (16, [(4, 27)]),
    7: (18, [(4, 31)]),
    8: (22, [(2, 38), (2, 39)]),
    9: (22, [(3, 36), (2, 37)]),
    10: (26, [(4, 43), (1, 44)]),
}

# Centros dos padroes de alinhamento (a versao 1 nao tem).
_ALINHAMENTO = {
    1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34],
    7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50],
}

_BITS_NIVEL_M = 0b00


class TextoLongoDemais(ValueError):
    """O texto nao cabe na maior versao suportada."""


# ------------------------------------------------------------ CORPO DE GALOIS
# GF(256) com o polinomio 0x11D do padrao. Tabelas de log/antilog: a
# multiplicacao vira soma de expoentes.
_EXP = [0] * 512
_LOG = [0] * 256


def _montar_tabelas():
    valor = 1
    for expoente in range(255):
        _EXP[expoente] = valor
        _LOG[valor] = expoente
        valor <<= 1
        if valor & 0x100:
            valor ^= 0x11D
    for expoente in range(255, 512):
        _EXP[expoente] = _EXP[expoente - 255]


_montar_tabelas()


def _multiplicar(a, b):
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _gerador(grau):
    """Polinomio gerador de Reed-Solomon: (x - a^0)(x - a^1)...(x - a^(grau-1))."""
    polinomio = [1]
    for i in range(grau):
        proximo = [0] * (len(polinomio) + 1)
        for j, coeficiente in enumerate(polinomio):
            proximo[j] ^= coeficiente
            proximo[j + 1] ^= _multiplicar(coeficiente, _EXP[i])
        polinomio = proximo
    return polinomio


def correcao(dados, quantidade):
    """Codewords de correcao (resto da divisao pelo polinomio gerador)."""
    gerador = _gerador(quantidade)
    resto = [0] * quantidade
    for byte in dados:
        fator = byte ^ resto[0]
        resto = resto[1:] + [0]
        if fator:
            for i in range(quantidade):
                resto[i] ^= _multiplicar(gerador[i + 1], fator)
    return resto


# ------------------------------------------------------------------- DADOS
def capacidade(versao):
    """Quantos bytes de texto cabem na versao (modo byte, nivel M)."""
    _ec, grupos = _BLOCOS_M[versao]
    dados = sum(n * tamanho for n, tamanho in grupos)
    # 4 bits do indicador de modo + contador de 8 bits (16 a partir da v10).
    return dados - (3 if versao >= 10 else 2)


def escolher_versao(tamanho):
    for versao in range(1, VERSAO_MAXIMA + 1):
        if tamanho <= capacidade(versao):
            return versao
    raise TextoLongoDemais(
        f"{tamanho} bytes nao cabem em um QR ate a versao {VERSAO_MAXIMA}")


def codewords_de_dados(conteudo, versao):
    """Sequencia de bytes ANTES da correcao: modo, tamanho, texto, enchimento."""
    _ec, grupos = _BLOCOS_M[versao]
    total = sum(n * tamanho for n, tamanho in grupos)
    bits = [0, 1, 0, 0]                                   # modo byte
    largura_contador = 16 if versao >= 10 else 8
    bits += [(len(conteudo) >> i) & 1 for i in range(largura_contador - 1, -1, -1)]
    for byte in conteudo:
        bits += [(byte >> i) & 1 for i in range(7, -1, -1)]
    bits += [0] * min(4, total * 8 - len(bits))            # terminador
    bits += [0] * (-len(bits) % 8)
    saida = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    # Enchimento alternado definido pelo padrao: 0xEC, 0x11, 0xEC...
    enchimento = (0xEC, 0x11)
    indice = 0
    while len(saida) < total:
        saida.append(enchimento[indice % 2])
        indice += 1
    return saida


def _intercalar(dados, versao):
    """Parte em blocos, calcula a correcao de cada um e intercala tudo.

    Intercalar espalha um borrao (dedo, reflexo na tela) por varios blocos,
    cada um com a sua correcao -- em vez de destruir um bloco inteiro.
    """
    ec, grupos = _BLOCOS_M[versao]
    blocos, posicao = [], 0
    for quantidade, tamanho in grupos:
        for _ in range(quantidade):
            blocos.append(dados[posicao:posicao + tamanho])
            posicao += tamanho
    correcoes = [correcao(bloco, ec) for bloco in blocos]
    saida = []
    for i in range(max(len(bloco) for bloco in blocos)):
        saida += [bloco[i] for bloco in blocos if i < len(bloco)]
    for i in range(ec):
        saida += [bloco[i] for bloco in correcoes]
    return saida


# -------------------------------------------------------------- BITS DE CONTROLE
def bits_de_formato(mascara):
    """15 bits: nivel + mascara protegidos por BCH(15,5) e embaralhados."""
    dados = (_BITS_NIVEL_M << 3) | mascara
    resto = dados
    for _ in range(10):
        resto = (resto << 1) ^ ((resto >> 9) * 0x537)
    return ((dados << 10) | resto) ^ 0x5412


def bits_de_versao(versao):
    """18 bits (so a partir da versao 7): numero da versao + BCH(18,6)."""
    resto = versao
    for _ in range(12):
        resto = (resto << 1) ^ ((resto >> 11) * 0x1F25)
    return (versao << 12) | resto


# ------------------------------------------------------------------ MATRIZ
class _Matriz:
    def __init__(self, versao):
        self.versao = versao
        self.lado = 17 + 4 * versao
        self.modulos = [[False] * self.lado for _ in range(self.lado)]
        # Modulos de funcao (localizadores, sincronismo, formato): a mascara
        # e os dados nunca tocam neles.
        self.funcao = [[False] * self.lado for _ in range(self.lado)]

    def fixar(self, x, y, escuro):
        self.modulos[y][x] = bool(escuro)
        self.funcao[y][x] = True

    def desenhar_fixos(self):
        lado = self.lado
        for i in range(lado):                              # sincronismo
            self.fixar(6, i, i % 2 == 0)
            self.fixar(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (lado - 4, 3), (3, lado - 4)):   # localizadores
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < lado and 0 <= y < lado:
                        distancia = max(abs(dx), abs(dy))
                        self.fixar(x, y, distancia not in (2, 4))
        centros = _ALINHAMENTO[self.versao]
        ultimo = len(centros) - 1
        for i, cy in enumerate(centros):
            for j, cx in enumerate(centros):
                # Os tres cantos ja tem localizador.
                if (i, j) in ((0, 0), (0, ultimo), (ultimo, 0)):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.fixar(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)
        self.desenhar_formato(0)                           # reserva a area
        self.desenhar_versao()

    def desenhar_formato(self, mascara):
        bits = bits_de_formato(mascara)
        lado = self.lado

        def bit(i):
            return (bits >> i) & 1

        for i in range(6):
            self.fixar(8, i, bit(i))
        self.fixar(8, 7, bit(6))
        self.fixar(8, 8, bit(7))
        self.fixar(7, 8, bit(8))
        for i in range(9, 15):
            self.fixar(14 - i, 8, bit(i))
        for i in range(8):                                 # segunda copia
            self.fixar(lado - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self.fixar(8, lado - 15 + i, bit(i))
        self.fixar(8, lado - 8, True)                      # modulo sempre escuro

    def desenhar_versao(self):
        if self.versao < 7:
            return
        bits = bits_de_versao(self.versao)
        for i in range(18):
            escuro = (bits >> i) & 1
            a, b = self.lado - 11 + i % 3, i // 3
            self.fixar(a, b, escuro)
            self.fixar(b, a, escuro)

    def desenhar_dados(self, codewords):
        """Caminho em ziguezague, de baixo para cima, em colunas duplas."""
        lado, total, i = self.lado, len(codewords) * 8, 0
        direita = lado - 1
        while direita >= 1:
            if direita == 6:                               # pula o sincronismo
                direita = 5
            for passo in range(lado):
                for j in range(2):
                    x = direita - j
                    subindo = ((direita + 1) & 2) == 0
                    y = lado - 1 - passo if subindo else passo
                    if not self.funcao[y][x] and i < total:
                        self.modulos[y][x] = bool((codewords[i >> 3] >> (7 - (i & 7))) & 1)
                        i += 1
            direita -= 2

    def aplicar_mascara(self, mascara):
        """XOR com o padrao da mascara (aplicar duas vezes desfaz)."""
        teste = _MASCARAS[mascara]
        for y in range(self.lado):
            linha, funcao = self.modulos[y], self.funcao[y]
            for x in range(self.lado):
                if not funcao[x] and teste(x, y):
                    linha[x] = not linha[x]

    def penalidade(self):
        """Nota do padrao: quanto menor, mais facil para a camera ler."""
        lado, modulos = self.lado, self.modulos
        pontos = 0
        linhas = [list(linha) for linha in modulos]
        colunas = [[modulos[y][x] for y in range(lado)] for x in range(lado)]
        for sequencia in linhas + colunas:
            # Regra 1: cinco ou mais modulos iguais seguidos.
            corrida, anterior = 0, None
            for modulo in sequencia:
                if modulo == anterior:
                    corrida += 1
                    if corrida == 5:
                        pontos += 3
                    elif corrida > 5:
                        pontos += 1
                else:
                    corrida, anterior = 1, modulo
            # Regra 3: desenho parecido com um localizador (1:1:3:1:1).
            texto = "".join("1" if modulo else "0" for modulo in sequencia)
            for padrao in ("10111010000", "00001011101"):
                inicio = texto.find(padrao)
                while inicio >= 0:
                    pontos += 40
                    inicio = texto.find(padrao, inicio + 1)
        # Regra 2: blocos 2x2 de uma cor so.
        for y in range(lado - 1):
            for x in range(lado - 1):
                cor = modulos[y][x]
                if cor == modulos[y][x + 1] == modulos[y + 1][x] == modulos[y + 1][x + 1]:
                    pontos += 3
        # Regra 4: proporcao de escuros longe de 50%.
        escuros = sum(sum(linha) for linha in modulos)
        pontos += 10 * (abs(escuros * 20 - lado * lado * 10) // (lado * lado))
        return pontos


_MASCARAS = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)


def gerar(texto, versao=None, mascara=None):
    """Matriz do QR: lista de linhas, True = modulo escuro.

    `versao` e `mascara` so existem para os testes; no uso normal a menor
    versao que comporta o texto e a mascara de menor penalidade sao escolhidas.
    A margem clara em volta (4 modulos) fica por conta de quem desenha.
    """
    conteudo = texto.encode("utf-8") if isinstance(texto, str) else bytes(texto)
    minima = escolher_versao(len(conteudo))
    if versao is None:
        versao = minima
    elif not minima <= versao <= VERSAO_MAXIMA:
        raise TextoLongoDemais(f"o texto nao cabe na versao {versao}")

    matriz = _Matriz(versao)
    matriz.desenhar_fixos()
    matriz.desenhar_dados(_intercalar(codewords_de_dados(conteudo, versao), versao))

    if mascara is None:
        melhor = None
        for candidata in range(8):
            matriz.aplicar_mascara(candidata)
            matriz.desenhar_formato(candidata)
            nota = matriz.penalidade()
            if melhor is None or nota < melhor[0]:
                melhor = (nota, candidata)
            matriz.aplicar_mascara(candidata)              # desfaz
        mascara = melhor[1]
    matriz.aplicar_mascara(mascara)
    matriz.desenhar_formato(mascara)
    return matriz.modulos
