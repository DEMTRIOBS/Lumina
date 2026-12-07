"""Offsets do livro x offsets da tela (grifos e posicao salva).

Numerar ou recolher um bloco de codigo muda o texto NA TELA, mas o grifo e a
posicao salva sao do texto do LIVRO. O mapa converte nos dois sentidos; se
ele errar, todo grifo depois do bloco cai sobre as palavras erradas.
"""
import os
import sys
import tempfile
import unittest

# Isola a pasta de dados: os testes nunca tocam a biblioteca real.
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import codigo_util  # noqa: E402
from ui.leitor import TelaLeitor  # noqa: E402


class _Falso:
    """So o que os conversores usam: _ajustes e _regiao."""

    def __init__(self, ajustes, regioes):
        self._ajustes = ajustes
        self._regioes = regioes

    def _regiao(self, pagina):
        for regiao in self._regioes:
            if regiao[0] == pagina:
                return regiao
        return None

    _render_para_canon = TelaLeitor._render_para_canon
    _canon_para_render = TelaLeitor._canon_para_render
    _render_para_local = TelaLeitor._render_para_local
    _local_para_render = TelaLeitor._local_para_render


def _montar(blocos):
    """Simula o renderizar: [("texto", s) | ("num", codigo) | ("dobra", codigo)]."""
    tela, livro, ajustes, desvio = "", "", [], 0
    for tipo, conteudo in blocos:
        canon = conteudo + "\n"
        if tipo == "texto":
            mostrado = canon
        elif tipo == "num":
            corpo, _faixas = codigo_util.numerar(conteudo)
            mostrado = corpo + "\n"
        else:
            linhas = conteudo.count("\n") + 1
            corpo = conteudo.split("\n")[0].rstrip() + f"   ⋯ ({linhas} linhas)"
            mostrado = corpo + "\n"
        if tipo != "texto":
            r_ini = len(tela)
            c_ini = r_ini - desvio
            dado = (codigo_util.mapear(conteudo) if tipo == "num"
                    else len(conteudo.split("\n")[0].rstrip()))
            ajustes.append((r_ini, r_ini + len(mostrado), c_ini,
                            c_ini + len(canon), tipo, dado))
            desvio += len(mostrado) - len(canon)
        tela += mostrado
        livro += canon
    return tela, livro, ajustes


class TestOffsets(unittest.TestCase):

    def test_texto_depois_do_codigo_numerado_volta_ao_mesmo_lugar(self):
        codigo = "def f():\n    return 1\n\nprint(f())"
        tela, livro, ajustes = _montar([("texto", "Antes do bloco."), ("num", codigo),
                                        ("texto", "Frase grifada depois.")])
        falso = _Falso(ajustes, [(0, 0, len(tela))])
        alvo = livro.index("grifada")
        na_tela = falso._canon_para_render(alvo)
        self.assertEqual(tela[na_tela:na_tela + 7], "grifada")
        self.assertEqual(falso._render_para_canon(na_tela), alvo)

    def test_dentro_do_codigo_numerado_o_caractere_e_o_mesmo(self):
        codigo = "x = 1\ny = 2\nz = x + y"
        tela, livro, ajustes = _montar([("num", codigo)])
        falso = _Falso(ajustes, [(0, 0, len(tela))])
        for alvo, letra in ((livro.index("y ="), "y"), (livro.index("z"), "z")):
            na_tela = falso._canon_para_render(alvo)
            self.assertEqual(tela[na_tela], letra)
            self.assertEqual(falso._render_para_canon(na_tela), alvo)

    def test_codigo_recolhido_nao_desloca_o_que_vem_depois(self):
        codigo = "linha um\nlinha dois\nlinha tres"
        tela, livro, ajustes = _montar([("dobra", codigo), ("texto", "Depois.")])
        falso = _Falso(ajustes, [(0, 0, len(tela))])
        alvo = livro.index("Depois")
        self.assertEqual(tela[falso._canon_para_render(alvo):][:6], "Depois")

    def test_local_da_pagina_considera_blocos_de_paginas_anteriores(self):
        codigo = "a = 1\nb = 2"
        tela, livro, ajustes = _montar([("num", codigo), ("texto", "Pagina dois.")])
        corte = tela.index("Pagina")
        falso = _Falso(ajustes, [(0, 0, corte), (1, corte, len(tela))])
        self.assertEqual(falso._render_para_local(1, corte + 7), 7)
        self.assertEqual(falso._local_para_render(1, 7), corte + 7)

    def test_sem_ajustes_e_identidade(self):
        falso = _Falso([], [(3, 100, 200)])
        self.assertEqual(falso._render_para_local(3, 150), 50)
        self.assertEqual(falso._local_para_render(3, 50), 150)


if __name__ == "__main__":
    unittest.main()
