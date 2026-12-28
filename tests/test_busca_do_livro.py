"""Busca e indice: palavra partida, ligadura, sigla, trecho curto, livro
escaneado ainda em reconhecimento; e o roteamento das perguntas."""
import os
import sys
import tempfile
import unittest
from unittest import mock

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fitz  # noqa: E402

from ia import roteador  # noqa: E402
from services import indice as I  # noqa: E402
from services.pdf_service import PDFService, texto_corrido  # noqa: E402


class TestTextoCorrido(unittest.TestCase):

    def test_palavra_partida_no_fim_da_linha(self):
        self.assertEqual(texto_corrido("a progra-\nmação em Python"), "a programação em Python")
        self.assertEqual(texto_corrido("vari\u00ad\naram"), "variaram")
        self.assertEqual(texto_corrido("\ufb01ltro e \ufb02uxo"), "filtro e fluxo")

    def test_hifen_que_pertence_a_palavra_fica(self):
        self.assertEqual(texto_corrido("é preciso usá-\nla já"), "é preciso usá-la já")
        self.assertEqual(texto_corrido("um recém-\nformado"), "um recém-formado")
        self.assertIn("norte-americano x", texto_corrido("norte-americano. O norte-\namericano x"))
        self.assertEqual(texto_corrido("de 1990-\n1995"), "de 1990-\n1995")

    def test_varredura_sem_acento_e_com_palavra_partida(self):
        doc = fitz.open()
        doc.new_page().insert_text((50, 60), ["Aqui a progra-", "mação começa."])
        achados = PDFService.buscar_no_documento(doc, "programacao")
        self.assertEqual(len(achados), 1)
        self.assertIn("[programação]", achados[0][1])


class TestIndice(unittest.TestCase):

    def _indice(self, paginas):
        indice = I.IndiceLivro("0" * 32)
        for n, texto in enumerate(paginas):
            indice.indexar_pagina(n, texto)
        indice.consolidar()
        indice.concluido = True
        return indice

    def test_trecho_curto_entra(self):
        indice = self._indice(["Parte II: borboletas", "x" * 3 + " outro assunto qualquer. " * 20])
        self.assertEqual([b.pagina for b, _s, _o in indice.buscar_unificado("borboletas")], [0])

    def test_siglas_e_palavras_de_codigo(self):
        indice = self._indice([
            "Os tipos de arroz fazem diferença na cozinha de cada dia, e muita. " * 4,
            "IA é a área que estuda máquinas capazes de aprender com exemplos. " * 4,
            "O laço for repete um bloco de comandos para cada item da lista. " * 4])
        self.assertEqual(indice.buscar("O que é IA?")[0][0].pagina, 1)
        self.assertEqual(indice.buscar("o que é o for?")[0][0].pagina, 2)
        fraco = indice.buscar("Qual a diferença entre IA e ML?")
        self.assertLess(max(s for _b, s in fraco), roteador.LIMIAR_REDIGIR)
        # "for" do verbo ser nao vira palavra de codigo.
        self.assertNotIn("for", I._termos("se for preciso aprender", pergunta=True))

    def test_escaneado_em_reconhecimento_nao_sai_pronto(self):
        doc = fitz.open()
        for texto in ("Primeira página já reconhecida, com texto. " * 2, ""):
            doc.new_page().insert_textbox((40, 40, 500, 500), texto)
        with mock.patch("services.ocr.pagina_pronta", return_value=False):
            incompleto = I.construir(doc, "1" * 32, pausa=0, esperar_ocr=True)
            final = I.construir(doc, "1" * 32, pausa=0)
        self.assertFalse(incompleto.concluido)
        self.assertEqual(incompleto.faltam_ocr, 1)
        self.assertTrue(final.concluido)


class TestRoteador(unittest.TestCase):

    def test_como_resolver_vai_ao_livro(self):
        for pergunta in ("Como resolver uma equação do segundo grau?",
                         "Como corrigir o solo ácido?"):
            self.assertEqual(roteador.rotear(pergunta), roteador.LIVRO)
        self.assertEqual(roteador.rotear("Como resolver o NameError?"), roteador.GERAL)

    def test_pergunta_com_assunto_proprio_nao_herda(self):
        conversa = roteador.Conversa()
        conversa.registrar("O que é QuerySet?", "QuerySet")
        for pergunta in ("E o que é polimorfismo?", "O que este livro diz sobre herança?"):
            self.assertEqual(conversa.completar(pergunta), pergunta)
        for pergunta in ("E como ele funciona?", "Tem exemplo?"):
            self.assertEqual(conversa.completar(pergunta), "QuerySet " + pergunta)


if __name__ == "__main__":
    unittest.main()
