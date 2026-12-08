"""Cores de grifo: banco, exportacao e a regra de grifar por cima.

Grifar um trecho que ja tem grifo TROCA a cor do que existe (o cartao de
revisao continua) e so cria grifo nos vaos -- nunca empilha dois grifos.

Rodar:  python -m unittest tests.test_grifos_cores -v
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

# Isola a pasta de dados: os testes nunca tocam a biblioteca real.
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import configuracoes  # noqa: E402
from configuracoes import (CORES_GRIFO, TEMAS, T, contraste, cores_do_grifo,  # noqa: E402
                           normalizar_cor_grifo)
from database import sqlite_db  # noqa: E402
from database.biblioteca import BancoBiblioteca  # noqa: E402
from services import exportar  # noqa: E402
from ui.leitor import TelaLeitor, _tag_grifo  # noqa: E402

TEXTO = "Primeira frase do livro. Segunda frase, um pouco maior. Terceira e última."
LIVRO = "livro-cores"


class _LeitorFalso:
    """So o que grifar/remover usam, com uma pagina e sem widget."""

    def __init__(self, banco):
        self.banco = banco
        self.id_livro = LIVRO
        self._texto_render = TEXTO
        self.selecao = None

    def _intervalo_selecionado(self):
        if self.selecao is None:
            return None
        inicio, fim = self.selecao
        return inicio, fim, TEXTO[inicio:fim]

    def _fatiar_por_pagina(self, inicio, fim):
        return [(0, inicio, fim, TEXTO[inicio:fim])]

    def _local_para_render(self, _pagina, offset):
        return offset

    def _redesenhar_grifos(self):
        pass

    def _esconder_barra_selecao(self):
        pass

    def _oferecer_desfazer_acao(self, _descricao, desfazer):
        self.desfazer_ultimo = desfazer

    grifar_selecao = TelaLeitor.grifar_selecao
    remover_grifo = TelaLeitor.remover_grifo
    _gravar_grifo = TelaLeitor._gravar_grifo
    _trecho_local = TelaLeitor._trecho_local


class GrifosCoresTestes(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        sqlite_db.inicializar_banco()
        cls.banco = BancoBiblioteca()

    def setUp(self):
        with sqlite_db.conexao() as conn:
            # So o livro deste teste: o banco e compartilhado pela suite.
            conn.execute("DELETE FROM grifos WHERE id_livro = ?", (LIVRO,))
            conn.execute("DELETE FROM livros WHERE id_livro = ?", (LIVRO,))
            conn.execute("INSERT INTO livros (id_livro, titulo) VALUES (?, ?)", (LIVRO, "Cores"))
        self.leitor = _LeitorFalso(self.banco)
        aviso = mock.patch("ui.leitor.C.Toast.mostrar")
        self.aviso = aviso.start()
        self.addCleanup(aviso.stop)

    def _grifos(self):
        return [(g["inicio_char"], g["fim_char"], normalizar_cor_grifo(g["cor"]), g["trecho"])
                for g in self.banco.listar_grifos(LIVRO, 0)]

    def _grifar(self, inicio, fim, cor=None):
        self.leitor.selecao = (inicio, fim)
        self.leitor.grifar_selecao(cor=cor)

    # ------------------------------------------------------------------ banco
    def test_grifo_guarda_a_cor_e_o_padrao_e_o_do_tema(self):
        self._grifar(0, 8)
        self._grifar(25, 32, "verde")
        self.assertEqual([g[2] for g in self._grifos()], ["padrao", "verde"])

    def test_cor_desconhecida_cai_na_do_tema(self):
        self.assertEqual(normalizar_cor_grifo(None), "padrao")
        self.assertEqual(normalizar_cor_grifo("roxo-que-nao-existe"), "padrao")
        self.assertEqual(_tag_grifo(None), "grifo")
        self.assertEqual(_tag_grifo("azul"), "grifo_azul")

    # ------------------------------------------------------- grifar por cima
    def test_grifar_de_novo_o_mesmo_trecho_nao_empilha(self):
        self._grifar(0, 8)
        self._grifar(0, 8)
        self.assertEqual(len(self._grifos()), 1)

    def test_outra_cor_por_cima_troca_a_cor_e_mantem_o_grifo(self):
        self._grifar(0, 8)
        id_antes = self.banco.listar_grifos(LIVRO, 0)[0]["id_grifo"]
        self._grifar(2, 6, "azul")
        depois = self.banco.listar_grifos(LIVRO, 0)
        self.assertEqual(len(depois), 1)
        # Mesmo id: o cartao de revisao (ligado ao id) nao se perde.
        self.assertEqual(depois[0]["id_grifo"], id_antes)
        self.assertEqual(depois[0]["cor"], "azul")
        self.assertIn("trocada", self.aviso.call_args[0][1])

    def test_selecao_maior_preenche_so_os_vaos(self):
        self._grifar(10, 15)
        self._grifar(30, 40)
        self._grifar(5, 50, "laranja")
        grifos = self._grifos()
        self.assertEqual([(a, b) for a, b, _, _ in grifos],
                         [(5, 10), (10, 15), (15, 30), (30, 40), (40, 50)])
        self.assertEqual({cor for _, _, cor, _ in grifos}, {"laranja"})
        # Sem sobreposicao e cobrindo a selecao inteira.
        self.assertEqual("".join(TEXTO[a:b] for a, b, _, _ in grifos), TEXTO[5:50])

    def test_trecho_gravado_e_o_texto_coberto(self):
        self._grifar(25, 38, "verde")
        self.assertEqual(self._grifos()[0][3], TEXTO[25:38].strip())

    # ------------------------------------------------- remover mantem a cor
    def test_recortar_um_pedaco_mantem_a_cor_das_sobras(self):
        self._grifar(0, 40, "verde")
        self.leitor.selecao = (10, 20)
        self.leitor.remover_grifo()
        self.assertEqual([(a, b, cor) for a, b, cor, _ in self._grifos()],
                         [(0, 10, "verde"), (20, 40, "verde")])
        self.leitor.desfazer_ultimo()
        self.assertEqual([(a, b, cor) for a, b, cor, _ in self._grifos()],
                         [(0, 40, "verde")])

    def test_recortar_e_desfazer_mantem_o_grifo_e_o_cartao(self):
        from services import revisao
        self._grifar(0, 40)
        id_grifo = self.banco.listar_grifos(LIVRO, 0)[0]["id_grifo"]
        id_cartao = revisao.criar_cartao_de_grifo(id_grifo)
        revisao.registrar_resposta(id_cartao, 5)
        self.leitor.selecao = (10, 20)
        self.leitor.remover_grifo()
        # O grifo original encolheu (mesmo id); so o 2o pedaco e novo.
        self.assertEqual(self.banco.listar_grifos(LIVRO, 0)[0]["id_grifo"], id_grifo)
        self.assertEqual(revisao.obter_cartao(id_cartao).repeticoes, 1)
        self.leitor.desfazer_ultimo()
        self.assertEqual([(g["id_grifo"], g["inicio_char"], g["fim_char"])
                          for g in self.banco.listar_grifos(LIVRO, 0)], [(id_grifo, 0, 40)])
        self.assertEqual(revisao.obter_cartao(id_cartao).repeticoes, 1)

    def test_desfazer_nao_apaga_grifo_feito_depois(self):
        self._grifar(0, 8)
        self.leitor.selecao = (0, 8)
        self.leitor.remover_grifo()
        desfazer = self.leitor.desfazer_ultimo
        self._grifar(30, 40, "azul")
        desfazer()
        self.assertEqual([(a, b, cor) for a, b, cor, _ in self._grifos()],
                         [(0, 8, "padrao"), (30, 40, "azul")])

    # -------------------------------------------------------------- exportar
    def test_exportacao_marca_a_cor_e_traz_a_legenda(self):
        self._grifar(0, 8)
        self._grifar(25, 38, "verde")
        texto = exportar.gerar_markdown({"titulo": "Cores"},
                                        self.banco.listar_grifos_para_exportar(LIVRO), [], [])
        self.assertIn("> " + TEXTO[0:8].strip(), texto)
        self.assertIn("> 🟢 " + TEXTO[25:38].strip(), texto)
        self.assertIn("Cores: 🟢 verde", texto)

    def test_exportacao_aceita_grifos_sem_cor(self):
        texto = exportar.gerar_markdown({"titulo": "Antigo"}, [(0, "um trecho", "")], [], [])
        self.assertIn("> um trecho", texto)
        self.assertNotIn("Cores:", texto)

    # ----------------------------------------------------------------- temas
    def test_toda_cor_e_legivel_em_todo_tema(self):
        tema_antes = T.nome
        try:
            for tema in TEMAS:
                T.definir(tema)
                for cor, _nome in CORES_GRIFO:
                    fundo, texto = cores_do_grifo(cor)
                    if cor == "padrao":
                        continue        # e do tema, coberta em test_interface_tokens
                    self.assertGreaterEqual(contraste(texto, fundo), 4.5,
                                            f"{tema}/{cor}: {texto} sobre {fundo}")
                    # E o grifo se distingue do papel.
                    self.assertGreaterEqual(contraste(fundo, T.papel), 1.25,
                                            f"{tema}/{cor}: some no papel")
        finally:
            T.definir(tema_antes)
        self.assertTrue(configuracoes.amostra_cor_grifo("verde").startswith("#"))


if __name__ == "__main__":
    unittest.main()
