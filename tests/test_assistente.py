"""Testes da busca do assistente de estudo (services/indice.py) e da
ferramenta que a mede (tools/avaliar_assistente.py).

Rodar:  python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_assistente_")
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.join(RAIZ, "tools"))

from services import indice as modulo  # noqa: E402
from services.indice import IndiceLivro, _eh_sumario_ou_indice, _tipo_do_bloco  # noqa: E402

EXPLICACAO_HAVING = (
    "A instrução HAVING filtra os grupos criados pelo GROUP BY. Enquanto o WHERE "
    "filtra registros antes de agrupar, o HAVING é aplicado depois da agregação, "
    "sobre o resultado de funções como COUNT e SUM. Por exemplo, para mostrar só "
    "os anos com mais de dez registros, usamos HAVING COUNT(*) > 10 depois do "
    "agrupamento. Essa diferença entre filtrar antes e depois de agrupar confunde "
    "muita gente no começo, por isso vale praticar com exemplos pequenos.")
SUMARIO = (
    "Sumário Capítulo 5 GROUP BY e ORDER BY 46 Agrupando registros 46 Ordenando "
    "registros 48 Funções de agregação 48 A instrução HAVING 51 Obtendo registros "
    "distintos 52 Resumo 53 Capítulo 6 Instruções CASE 54 A instrução CASE 54")


class TestSumarioNaBusca(unittest.TestCase):
    """Sumario e indice remissivo citam todos os titulos: nao podem passar na
    frente da explicacao."""

    def test_reconhece_sumario_e_indice_remissivo(self):
        self.assertTrue(_eh_sumario_ou_indice(SUMARIO))
        self.assertTrue(_eh_sumario_ou_indice(
            "Regressão Linear, 110, 112 Regressão Logística, 136, 140 Ridge, 132 "
            "Lasso, 134, 135 Elastic Net, 136 SVM, 149"))
        self.assertTrue(_eh_sumario_ou_indice(
            "INSTALAÇÃO ................................ 12 HELLO WORLD ............ 13"))
        # Sumario de EPUB, sem numero de pagina.
        self.assertTrue(_eh_sumario_ou_indice(
            "Capítulo 6 ■ GROUP BY Agrupando registros Capítulo 7 ■ CASE A instrução "
            "CASE Capítulo 8 ■ JOIN Associando tabelas"))
        self.assertTrue(_eh_sumario_ou_indice(
            "1.1 Converse com seu navegador 1.2 Criando seu próprio arquivo HTML "
            "1.3 Um pouco mais de HTML 1.4 Dê olá ao mundo"))

    def test_prosa_com_numeros_nao_e_sumario(self):
        # Muitos numeros, mas em qualquer ordem: estatistica, nao paginas.
        self.assertFalse(_eh_sumario_ou_indice(
            "Em 2019, 45 alunos fizeram o teste e 12 passaram; a média foi de 7 "
            "pontos em 10, com 3 abstenções e 2 desistências no total do ano."))
        # Prosa que cita um ou dois capitulos.
        self.assertFalse(_eh_sumario_ou_indice(
            "Como vimos no Capítulo 3, e como veremos no Capítulo 5, o modelo aprende "
            "com os dados de treino e é avaliado no conjunto de teste."))
        self.assertEqual(_tipo_do_bloco(EXPLICACAO_HAVING), "prosa")
        self.assertEqual(_tipo_do_bloco(SUMARIO), "sumario")

    def test_explicacao_vem_antes_do_sumario(self):
        indice = IndiceLivro("teste")
        indice.indexar_pagina(4, SUMARIO)
        indice.indexar_pagina(51, EXPLICACAO_HAVING)
        indice.consolidar()
        achados = indice.buscar("A instrução HAVING", 5)
        self.assertEqual(achados[0][0].pagina, 51)
        # O sumario continua achavel: so nao passa na frente.
        self.assertIn(4, [b.pagina for b, _n in achados])

    def test_sumario_nao_vira_definicao(self):
        indice = IndiceLivro("teste")
        indice.indexar_pagina(5, "Sumário Learning e Florestas Aleatórias 185 Classificadores "
                                 "de Votação 186 Bagging e Pasting 189 Avaliação Out-of-Bag 191 "
                                 "Patches e Subespaços 192 Florestas Aleatórias 193")
        for bloco in indice.blocos:
            self.assertEqual(bloco.define, [])


class TestVariantesDaPalavra(unittest.TestCase):
    """A pergunta casa com as outras formas da palavra, valendo menos que a exata."""

    def _indice(self):
        indice = IndiceLivro("teste")
        indice.indexar_pagina(10, "Agrupando registros com GROUP BY: o agrupamento junta as "
                                  "linhas que têm o mesmo valor numa coluna, e cada grupo vira "
                                  "uma linha do resultado. É assim que se conta por categoria.")
        indice.indexar_pagina(20, "Agrupar registros é o primeiro passo de qualquer relatório: "
                                  "antes de agrupar, escolha a coluna que define o grupo.")
        indice.indexar_pagina(30, "O WHERE escolhe os registros pela condição informada; o texto "
                                  "fala de filtros e de comparação de valores numéricos.")
        indice.consolidar()
        return indice

    def test_forma_diferente_da_pergunta_acha_o_trecho(self):
        indice = self._indice()
        # "agrupei" nao esta no livro; "agrupando"/"agrupar" estao.
        achados = indice.buscar("como agrupei os registros?", 3)
        self.assertTrue(achados)
        self.assertIn(achados[0][0].pagina, (10, 20))

    def test_palavra_exata_vale_mais_que_a_variante(self):
        indice = self._indice()
        achados = indice.buscar("agrupar registros", 3)
        self.assertEqual(achados[0][0].pagina, 20)

    def test_radical(self):
        radical = modulo._radical
        self.assertEqual(radical("agrupando"), radical("agrupar"))
        self.assertEqual(radical("repetidas"), radical("repetir"))
        # Termo tecnico com numero ou sublinhado fica como esta.
        self.assertEqual(radical("user_id"), "user_id")
        self.assertEqual(radical("python3"), "python3")


class TestFerramentaDeAvaliacao(unittest.TestCase):

    def test_medidas_e_curva(self):
        import avaliar_assistente as a
        registros = [
            {"tipo": "titulo", "faixa": (10, 12), "confianca": 0.9, "posicao": 0},
            {"tipo": "titulo", "faixa": (20, 22), "confianca": 0.8, "posicao": 2},
            {"tipo": "natural", "faixa": (30, 31), "confianca": 0.42, "posicao": None},
            {"tipo": "fora", "faixa": None, "confianca": 0.1, "posicao": None},
            {"tipo": "fora", "faixa": None, "confianca": 0.5, "posicao": None},
        ]
        m = a.medidas(registros, redigir=0.7, trechos=0.4)
        self.assertAlmostEqual(m["acerto@1"], 1 / 3)
        self.assertAlmostEqual(m["acerto@3"], 2 / 3)
        self.assertAlmostEqual(m["fora_recusa"], 0.5)
        self.assertEqual(m["fora_redige"], 0.0)
        pontos = dict((l, (p, r, f)) for l, p, r, f in a.curva(registros))
        # Em 0,85 so passa a pergunta certa de nota 0,9.
        self.assertEqual(pontos[0.85], (1.0, 0.5, 0.0))

    def test_titulos_genericos_ficam_de_fora(self):
        import avaliar_assistente as a
        self.assertTrue(a._GENERICOS.match("Introdução"))
        self.assertTrue(a._GENERICOS.match("Resumo"))
        self.assertFalse(a._GENERICOS.match("A instrução HAVING"))
        self.assertEqual(a._limpar_titulo("Capítulo 4: Treinando Modelos"), "Treinando Modelos")
        self.assertEqual(a._limpar_titulo("2.3 Filtrando registros"), "Filtrando registros")


if __name__ == "__main__":
    unittest.main()
