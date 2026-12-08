"""Testes do gerador de QR code (services/qr.py).

Tres camadas de garantia:
  1. vetores conhecidos do padrao (bits de formato e de versao, Reed-Solomon);
  2. matrizes de ouro conferidas modulo a modulo com a biblioteca `segno`
     (que nao e dependencia do projeto: so os resultados ficaram aqui);
  3. um LEITOR independente, escrito neste arquivo, que le a matriz gerada de
     volta ate o texto -- formato, mascara, ziguezague, blocos e correcao.

Rodar:  python -m unittest tests.test_qr -v
"""
import hashlib
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import qr  # noqa: E402

ENDERECO = "http://192.168.100.123:8765/?t=Ab3dEf6hIj9kLm2nOp5qRs"


# ----------------------------------------------------------- LEITOR DE TESTE
# Nao reaproveita nada do gerador alem das tabelas de blocos: a aritmetica do
# corpo de Galois e refeita aqui "na mao" (multiplicacao russa), de proposito.
def _mult(a, b):
    produto = 0
    while b:
        if b & 1:
            produto ^= a
        a <<= 1
        if a & 0x100:
            a ^= 0x11D
        b >>= 1
    return produto


def _sindromes_zeradas(bloco, n_correcao):
    """Um bloco Reed-Solomon valido se anula em a^0 .. a^(n-1)."""
    raiz = 1
    for _ in range(n_correcao):
        valor = 0
        for byte in bloco:
            valor = _mult(valor, raiz) ^ byte
        if valor:
            return False
        raiz = _mult(raiz, 2)
    return True


def _formato_valido(bits):
    """Desfaz o embaralhamento e confere o BCH(15,5). Devolve (nivel, mascara)."""
    bits ^= 0x5412
    resto = bits
    for i in range(14, 9, -1):
        if resto & (1 << i):
            resto ^= 0x537 << (i - 10)
    assert resto == 0, "bits de formato com BCH invalido"
    return bits >> 13, (bits >> 10) & 7


def ler_qr(modulos):
    """Decodifica a matriz ate os bytes do texto (so modo byte, nivel M)."""
    lado = len(modulos)
    versao = (lado - 17) // 4
    assert lado == 17 + 4 * versao and all(len(linha) == lado for linha in modulos)

    # Formato: as duas copias tem de dizer a mesma coisa.
    primeira = [modulos[i][8] for i in range(6)] + [modulos[7][8], modulos[8][8], modulos[8][7]]
    primeira += [modulos[8][14 - i] for i in range(9, 15)]
    segunda = [modulos[8][lado - 1 - i] for i in range(8)]
    segunda += [modulos[lado - 15 + i][8] for i in range(8, 15)]
    assert primeira == segunda, "as duas copias do formato diferem"
    nivel, mascara = _formato_valido(sum(int(bit) << i for i, bit in enumerate(primeira)))
    assert nivel == 0, "nivel de correcao deveria ser M"
    assert modulos[lado - 8][8], "falta o modulo escuro fixo"

    # Mapa dos modulos de funcao, reconstruido pela geometria do padrao.
    funcao = [[False] * lado for _ in range(lado)]
    for y in range(lado):
        for x in range(lado):
            canto = (x < 9 and y < 9) or (x >= lado - 8 and y < 9) or (x < 9 and y >= lado - 8)
            funcao[y][x] = canto or x == 6 or y == 6
    centros = qr._ALINHAMENTO[versao]
    for i, cy in enumerate(centros):
        for j, cx in enumerate(centros):
            if (i, j) in ((0, 0), (0, len(centros) - 1), (len(centros) - 1, 0)):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    funcao[cy + dy][cx + dx] = True
    if versao >= 7:
        for i in range(18):
            a, b = lado - 11 + i % 3, i // 3
            funcao[b][a] = funcao[a][b] = True

    condicoes = [
        lambda x, y: (x + y) % 2 == 0, lambda x, y: y % 2 == 0, lambda x, y: x % 3 == 0,
        lambda x, y: (x + y) % 3 == 0, lambda x, y: (x // 3 + y // 2) % 2 == 0,
        lambda x, y: (x * y) % 2 + (x * y) % 3 == 0,
        lambda x, y: ((x * y) % 2 + (x * y) % 3) % 2 == 0,
        lambda x, y: ((x + y) % 2 + (x * y) % 3) % 2 == 0,
    ]
    inverte = condicoes[mascara]

    # Ziguezague: colunas duplas da direita para a esquerda, alternando o sentido.
    bits = []
    coluna, subindo = lado - 1, True
    while coluna > 0:
        if coluna == 6:
            coluna -= 1
        ordem = range(lado - 1, -1, -1) if subindo else range(lado)
        for y in ordem:
            for x in (coluna, coluna - 1):
                if not funcao[y][x]:
                    bits.append(int(modulos[y][x] != inverte(x, y)))
        coluna -= 2
        subindo = not subindo
    codewords = [int("".join(map(str, bits[i:i + 8])), 2)
                 for i in range(0, len(bits) - len(bits) % 8, 8)]

    # Desintercala e confere a correcao de cada bloco.
    n_correcao, grupos = qr._BLOCOS_M[versao]
    tamanhos = [tamanho for quantidade, tamanho in grupos for _ in range(quantidade)]
    assert len(codewords) == sum(tamanhos) + n_correcao * len(tamanhos)
    blocos = [[] for _ in tamanhos]
    posicao = 0
    for i in range(max(tamanhos)):
        for indice, tamanho in enumerate(tamanhos):
            if i < tamanho:
                blocos[indice].append(codewords[posicao])
                posicao += 1
    correcoes = [[] for _ in tamanhos]
    for _ in range(n_correcao):
        for indice in range(len(tamanhos)):
            correcoes[indice].append(codewords[posicao])
            posicao += 1
    for dados, correcao in zip(blocos, correcoes):
        assert _sindromes_zeradas(dados + correcao, n_correcao), "bloco Reed-Solomon invalido"

    fluxo = "".join(f"{byte:08b}" for bloco in blocos for byte in bloco)
    assert fluxo[:4] == "0100", "modo deveria ser byte"
    largura = 16 if versao >= 10 else 8
    tamanho = int(fluxo[4:4 + largura], 2)
    inicio = 4 + largura
    return bytes(int(fluxo[inicio + 8 * i:inicio + 8 * i + 8], 2) for i in range(tamanho))


def _linhas(modulos):
    return [int("".join("1" if modulo else "0" for modulo in linha), 2) for linha in modulos]


def _resumo(modulos):
    texto = "".join("1" if modulo else "0" for linha in modulos for modulo in linha)
    return hashlib.sha256(texto.encode()).hexdigest()[:16]


def _texto_cheio(versao):
    return "".join(chr(97 + (i * 7) % 26) for i in range(qr.capacidade(versao)))


class VetoresDoPadrao(unittest.TestCase):

    def test_bits_de_formato_nivel_m(self):
        # Tabela do padrao (ISO/IEC 18004, anexo C) para o nivel M.
        esperados = ["101010000010010", "101000100100101", "101111001111100",
                     "101101101001011", "100010111111001", "100000011001110",
                     "100111110010111", "100101010100000"]
        for mascara, bits in enumerate(esperados):
            self.assertEqual(f"{qr.bits_de_formato(mascara):015b}", bits, mascara)

    def test_bits_de_versao(self):
        # Anexo D do padrao.
        for versao, esperado in ((7, 0x07C94), (8, 0x085BC), (9, 0x09A99), (10, 0x0A4D3)):
            self.assertEqual(qr.bits_de_versao(versao), esperado, versao)

    def test_reed_solomon_exemplo_classico(self):
        # "HELLO WORLD" em 1-M: o exemplo que todo tutorial do padrao usa.
        dados = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
        self.assertEqual(qr.correcao(dados, 10),
                         [196, 35, 39, 119, 235, 215, 231, 226, 93, 23])

    def test_codewords_de_dados(self):
        # modo 0100 + tamanho 00000001 + 'a' 01100001 + terminador 0000, e o
        # enchimento alternado 0xEC / 0x11 ate completar os 16 da versao 1.
        self.assertEqual(qr.codewords_de_dados(b"a", 1),
                         [0x40, 0x16, 0x10] + [0xEC, 0x11] * 6 + [0xEC])
        # A partir da versao 10 o contador de tamanho tem 16 bits.
        self.assertEqual(qr.codewords_de_dados(b"a", 10)[:4], [0x40, 0x00, 0x16, 0x10])

    def test_capacidades(self):
        self.assertEqual([qr.capacidade(v) for v in range(1, 11)],
                         [14, 26, 42, 62, 84, 106, 122, 152, 180, 213])
        self.assertEqual(qr.escolher_versao(14), 1)
        self.assertEqual(qr.escolher_versao(15), 2)
        self.assertEqual(qr.escolher_versao(len(ENDERECO)), 4)
        with self.assertRaises(qr.TextoLongoDemais):
            qr.escolher_versao(214)
        with self.assertRaises(qr.TextoLongoDemais):
            qr.gerar("x" * 300)
        with self.assertRaises(qr.TextoLongoDemais):
            qr.gerar("x" * 40, versao=1)


class MatrizesDeOuro(unittest.TestCase):
    """Saidas identicas, modulo a modulo, as do `segno` 1.6.6."""

    def test_versao_1_inteira(self):
        esperado = [2082687, 1072193, 1525597, 1527389, 1528157, 1068609, 2086271, 1536,
                    1394706, 629213, 552823, 1288738, 1531016, 5597, 2082679, 1066531,
                    1531018, 1526238, 1529717, 1065506, 2088075]
        self.assertEqual(_linhas(qr.gerar("x" * 14, versao=1, mascara=0)), esperado)

    def test_versoes_com_varios_blocos(self):
        # 4 = dois blocos iguais; 7 = alinhamentos + bits de versao;
        # 10 = blocos de tamanhos diferentes + contador de 16 bits.
        esperados = {(4, 2): "af80243c78c8682b", (4, 5): "2b965894ead7b9b0",
                     (7, 2): "1eeb791e10f83f73", (7, 5): "3b177231d781541a",
                     (10, 2): "8a003db711b285fb", (10, 5): "dd46660af8db9904"}
        for (versao, mascara), resumo in esperados.items():
            matriz = qr.gerar(_texto_cheio(versao), versao=versao, mascara=mascara)
            self.assertEqual(_resumo(matriz), resumo, (versao, mascara))


class IdaEVolta(unittest.TestCase):

    def test_endereco_do_leitor(self):
        matriz = qr.gerar(ENDERECO)
        self.assertEqual(len(matriz), 33)                   # versao 4
        self.assertEqual(ler_qr(matriz).decode("utf-8"), ENDERECO)

    def test_todas_as_versoes_e_mascaras(self):
        for versao in range(1, 11):
            for texto in (_texto_cheio(versao), _texto_cheio(versao)[:-3], "Z"):
                for mascara in range(8):
                    matriz = qr.gerar(texto, versao=versao, mascara=mascara)
                    self.assertEqual(len(matriz), 17 + 4 * versao)
                    self.assertEqual(ler_qr(matriz).decode("utf-8"), texto,
                                     (versao, mascara, len(texto)))

    def test_mascara_automatica_e_acentos(self):
        for texto in ("a", "Lumina", "ação é ótima — leitura", "http://10.0.0.5:8765/?t=" + "k" * 22):
            self.assertEqual(ler_qr(qr.gerar(texto)).decode("utf-8"), texto)
        self.assertEqual(ler_qr(qr.gerar(b"\x00\xff\x10bytes")), b"\x00\xff\x10bytes")

    def test_desenho_fixo(self):
        matriz = qr.gerar(ENDERECO)
        lado = len(matriz)
        # Localizadores: anel escuro 7x7, anel claro, miolo 3x3 escuro.
        for ox, oy in ((0, 0), (lado - 7, 0), (0, lado - 7)):
            for dy in range(7):
                for dx in range(7):
                    distancia = max(abs(dx - 3), abs(dy - 3))
                    self.assertEqual(matriz[oy + dy][ox + dx], distancia != 2, (ox, oy, dx, dy))
        # Sincronismo alternado entre os localizadores.
        for i in range(8, lado - 8):
            self.assertEqual(matriz[6][i], i % 2 == 0)
            self.assertEqual(matriz[i][6], i % 2 == 0)
        # Nem tudo escuro nem tudo claro: a mascara equilibrou o desenho.
        escuros = sum(sum(linha) for linha in matriz) / (lado * lado)
        self.assertTrue(0.35 < escuros < 0.65, escuros)


if __name__ == "__main__":
    unittest.main()
