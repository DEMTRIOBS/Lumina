"""Testes baratos da interface: contraste dos temas, fila da thread do Tk,
lista de atalhos e os metodos do banco que a estante usa.

Rodar:  python -m unittest discover -s tests -v
"""
import contextlib
import io
import os
import sys
import tempfile
import threading
import unittest

# Isola a pasta de dados: os testes nunca tocam a biblioteca real.
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import configuracoes as cf  # noqa: E402
from database.biblioteca import BancoBiblioteca  # noqa: E402
from database.sqlite_db import conexao, inicializar_banco  # noqa: E402

SUPERFICIES = ("fundo", "superficie", "superficie_alt")


class TestContraste(unittest.TestCase):

    def test_extremos(self):
        self.assertAlmostEqual(cf.contraste("#FFFFFF", "#000000"), 21.0, places=1)
        self.assertAlmostEqual(cf.contraste("#777777", "#777777"), 1.0, places=3)
        # Simetrico.
        self.assertAlmostEqual(cf.contraste("#8B7CF6", "#0A0F1C"),
                               cf.contraste("#0A0F1C", "#8B7CF6"))

    def test_texto_sobre(self):
        self.assertEqual(cf.texto_sobre("#0A0F1C"), "#FFFFFF")
        self.assertEqual(cf.texto_sobre("#F7F3EA"), "#111111")

    def test_fundo_legivel(self):
        # Violeta do tema Escuro com texto branco: 3,3:1 antes do ajuste.
        fundo = cf.fundo_legivel("#8B7CF6", "#FFFFFF")
        self.assertGreaterEqual(cf.contraste("#FFFFFF", fundo), 4.5)
        # Ja legivel: nao mexe.
        self.assertEqual(cf.fundo_legivel("#1E3A8A", "#FFFFFF"), "#1E3A8A")
        # Texto escuro: o fundo clareia em vez de escurecer.
        claro = cf.fundo_legivel("#555555", "#111111")
        self.assertGreater(cf.luminancia(claro), cf.luminancia("#555555"))
        self.assertGreaterEqual(cf.contraste("#111111", claro), 4.5)

    def _checar_tema(self, nome, tema):
        for token in ("texto", "texto_suave"):
            for superficie in SUPERFICIES:
                razao = cf.contraste(tema[token], tema[superficie])
                self.assertGreaterEqual(
                    razao, 4.5, f"{nome}: {token} sobre {superficie} = {razao:.2f}")
        self.assertIn("perigo_hover", tema, nome)

    def test_temas_fixos(self):
        for nome, tema in cf.TEMAS.items():
            self._checar_tema(nome, tema)

    def test_temas_montados(self):
        # Inclui Solarized, de pouco contraste por natureza.
        for nome, (papel, texto, destaque) in cf.PALETAS_PRONTAS.items():
            self._checar_tema(nome, cf.montar_tema(papel, texto, destaque))
        # Casos feios de proposito: texto quase da cor do papel. (Papel cinza
        # medio, #808080, nao tem solucao: nem preto nem branco dao 4,5:1.)
        self._checar_tema("grafite", cf.montar_tema("#2B2B2B", "#3A3A3A", "#FF0000"))
        self._checar_tema("creme", cf.montar_tema("#F4EBD9", "#C9BEA8", "#8A5A2B"))


class TestFilaUI(unittest.TestCase):
    """A fila nao precisa de Tk: uma raiz falsa que so registra `after`."""

    class _RaizFalsa:
        def __init__(self):
            self.agendados = []

        def after(self, ms, funcao):
            self.agendados.append((ms, funcao))

    def setUp(self):
        import ui.componentes as C
        self.C = C
        self._raiz_antes = C._RAIZ_UI["raiz"]
        C._RAIZ_UI["raiz"] = None

    def tearDown(self):
        self.C._RAIZ_UI["raiz"] = self._raiz_antes

    def test_thread_principal_usa_after(self):
        raiz = self._RaizFalsa()
        chamadas = []
        self.C.na_ui(lambda: chamadas.append(1), raiz)
        self.assertEqual([ms for ms, _ in raiz.agendados], [0])
        self.assertEqual(chamadas, [])

    def test_thread_de_trabalho_enfileira_e_dreno_executa(self):
        raiz = self._RaizFalsa()
        self.C.iniciar_fila_ui(raiz)
        self.assertEqual(len(raiz.agendados), 1)
        _, drenar = raiz.agendados.pop()

        chamadas = []
        trabalho = threading.Thread(
            target=lambda: self.C.na_ui(lambda: chamadas.append("ok"), raiz))
        trabalho.start()
        trabalho.join()
        # Da thread de trabalho NAO chama `after`: so enfileira.
        self.assertEqual(raiz.agendados, [])
        self.assertEqual(chamadas, [])

        drenar()
        self.assertEqual(chamadas, ["ok"])
        # E se reagenda para a proxima rodada.
        self.assertEqual([ms for ms, _ in raiz.agendados], [40])

    def test_falha_numa_tarefa_nao_para_o_dreno(self):
        raiz = self._RaizFalsa()
        self.C.iniciar_fila_ui(raiz)
        _, drenar = raiz.agendados.pop()
        chamadas = []

        def explode():
            raise RuntimeError("de proposito")

        for funcao in (explode, lambda: chamadas.append(2)):
            t = threading.Thread(target=lambda f=funcao: self.C.na_ui(f, raiz))
            t.start()
            t.join()
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            drenar()
        self.assertEqual(chamadas, [2])
        self.assertIn("de proposito", saida.getvalue())


class TestAtalhos(unittest.TestCase):

    def test_lista_unica_e_bem_formada(self):
        from ui.modais import Modais
        grupos = Modais.grupos_de_atalhos()
        self.assertTrue(grupos)
        teclas = []
        for titulo, itens in grupos:
            self.assertTrue(titulo)
            for tecla, descricao in itens:
                self.assertTrue(tecla.strip() and descricao.strip())
                teclas.append(tecla)
        self.assertIn("F1", teclas)
        self.assertIn("Atalhos", Modais.ABAS_CONFIGURACOES)
        # Fala o nome atual do modo de virada, nao o antigo "Livre".
        texto = " ".join(d for _, itens in grupos for _, d in itens)
        self.assertIn(cf.MODO_LIVRE, texto)


class TestBancoEstante(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        inicializar_banco()
        cls.banco = BancoBiblioteca()

    def setUp(self):
        with conexao() as conn:
            conn.execute("DELETE FROM livros WHERE id_livro LIKE 'tok-%'")
        self.banco.adicionar_livro("tok-a", "a.pdf", "", "A", "", 100)
        self.banco.adicionar_livro("tok-b", "b.pdf", "", "B", "", 50)
        self.banco.adicionar_livro("tok-c", "c.pdf", "", "C", "", 0)

    def tearDown(self):
        with conexao() as conn:
            conn.execute("DELETE FROM livros WHERE id_livro LIKE 'tok-%'")

    def test_contar_livros(self):
        with conexao() as conn:
            esperado = conn.execute("SELECT COUNT(*) AS n FROM livros").fetchone()["n"]
        self.assertEqual(self.banco.contar_livros(), esperado)
        self.assertGreaterEqual(esperado, 3)

    def test_desfazer_marcar_como_lido(self):
        self.banco.definir_pagina("tok-a", 10)
        self.banco.definir_rolagem("tok-a", 345)
        self.banco.definir_pagina("tok-b", 3)

        antes = self.banco.posicoes_de_leitura(["tok-a", "tok-b", "tok-c", "nao-existe"])
        self.assertEqual(set(antes), {"tok-a", "tok-b", "tok-c"})
        self.assertEqual(antes["tok-a"], {"pagina_atual": 10, "rolagem": 345})

        self.assertEqual(self.banco.marcar_como_lido(["tok-a", "tok-b", "tok-c"]), 2)
        self.assertEqual(self.banco.obter_livro("tok-a")["pagina_atual"], 99)

        self.banco.restaurar_posicoes(antes)
        self.assertEqual(self.banco.posicoes_de_leitura(["tok-a", "tok-b", "tok-c"]), antes)

    def test_posicoes_vazias(self):
        self.assertEqual(self.banco.posicoes_de_leitura([]), {})
        self.assertEqual(self.banco.restaurar_posicoes({}), 0)

    def test_tempo_de_leitura_atualiza_ultimo_acesso(self):
        with conexao() as conn:
            conn.execute("UPDATE livros SET data_ultimo_acesso = '2000-01-01 00:00:00' "
                         "WHERE id_livro = 'tok-b'")
        self.banco.somar_tempo_leitura("tok-b", 0)      # zero nao conta
        self.assertEqual(self.banco.obter_livro("tok-b")["data_ultimo_acesso"],
                         "2000-01-01 00:00:00")
        self.banco.somar_tempo_leitura("tok-b", 90)
        livro = self.banco.obter_livro("tok-b")
        self.assertNotEqual(livro["data_ultimo_acesso"], "2000-01-01 00:00:00")
        self.assertGreaterEqual(livro["segundos_lidos"], 90)


class TestCapituloAtual(unittest.TestCase):
    """Capitulo mostrado na barra do leitor e quanto falta para ele acabar."""

    def _leitor(self, capitulos, pagina):
        import types
        from ui.leitor import TelaLeitor
        falso = types.SimpleNamespace(_capitulos=capitulos, pagina_atual=pagina,
                                      documento=object())
        falso._lista_de_capitulos = lambda: TelaLeitor._lista_de_capitulos(falso)
        return TelaLeitor._capitulo_atual(falso)

    CAPITULOS = [(0, 1, "Prefacio"), (4, 1, "Capitulo 1"), (6, 2, "1.1 Comeco"),
                 (9, 2, "1.2 Meio"), (14, 1, "Capitulo 2")]

    def test_antes_do_primeiro_capitulo(self):
        self.assertEqual(self._leitor([(3, 1, "Capitulo 1")], 1), (None, None))

    def test_secao_acaba_na_proxima_do_mesmo_nivel(self):
        self.assertEqual(self._leitor(self.CAPITULOS, 7), ("1.1 Comeco", 1))

    def test_subsecao_nao_encerra_o_capitulo(self):
        # Pagina 5: dentro do Capitulo 1, antes da secao 1.1. O capitulo so
        # acaba no Capitulo 2 (pagina 14), nao na subsecao da pagina 6.
        self.assertEqual(self._leitor(self.CAPITULOS, 5), ("Capitulo 1", 8))

    def test_ultima_secao_acaba_no_capitulo_seguinte(self):
        self.assertEqual(self._leitor(self.CAPITULOS, 13), ("1.2 Meio", 0))

    def test_ultimo_capitulo_nao_tem_fim_conhecido(self):
        self.assertEqual(self._leitor(self.CAPITULOS, 20), ("Capitulo 2", None))


if __name__ == "__main__":
    unittest.main()
