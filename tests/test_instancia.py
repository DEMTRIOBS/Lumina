# tests/test_instancia.py
"""Instancia unica: a segunda copia entrega os arquivos a primeira."""
import json
import os
import sys
import tempfile
import threading
import unittest

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_teste_instancia_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import instancia  # noqa: E402


class TestInstanciaUnica(unittest.TestCase):

    def setUp(self):
        # Os outros modulos de teste trocam o APPDATA ao serem importados.
        self._appdata = os.environ.get("APPDATA")
        os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_teste_instancia_")
        os.makedirs(os.path.dirname(instancia._arquivo()), exist_ok=True)

    def tearDown(self):
        instancia.encerrar()
        os.environ["APPDATA"] = self._appdata

    def test_sem_ninguem_aberto_nao_entrega(self):
        self.assertFalse(instancia.entregar(["livro.pdf"]))

    def test_segunda_copia_entrega_e_a_primeira_recebe(self):
        recebidos, chegou = [], threading.Event()

        def ao_receber(arquivos):
            recebidos.extend(arquivos)
            chegou.set()

        self.assertTrue(instancia.escutar(ao_receber))
        self.assertTrue(instancia.entregar(["livro.pdf"]))
        self.assertTrue(chegou.wait(3))
        self.assertEqual(recebidos, [os.path.abspath("livro.pdf")])

    def test_sem_arquivos_so_chama_a_janela(self):
        chegou = threading.Event()
        instancia.escutar(lambda arquivos: chegou.set())
        self.assertTrue(instancia.entregar([]))
        self.assertTrue(chegou.wait(3))

    def test_senha_errada_e_recusada(self):
        recebidos = []
        instancia.escutar(recebidos.append)
        with open(instancia._arquivo(), "r", encoding="utf-8") as arq:
            dados = json.load(arq)
        dados["senha"] = "outra"
        with open(instancia._arquivo(), "w", encoding="utf-8") as arq:
            json.dump(dados, arq)
        self.assertFalse(instancia.entregar(["livro.pdf"]))
        self.assertEqual(recebidos, [])

    def test_anuncio_velho_nao_trava_a_abertura(self):
        instancia.escutar(lambda arquivos: None)
        anuncio = open(instancia._arquivo(), encoding="utf-8").read()
        instancia.encerrar()
        self.assertFalse(os.path.exists(instancia._arquivo()))
        # Fechamento brusco: o arquivo ficou, mas ninguem escuta na porta.
        with open(instancia._arquivo(), "w", encoding="utf-8") as arq:
            arq.write(anuncio)
        self.assertFalse(instancia.entregar(["livro.pdf"]))


if __name__ == "__main__":
    unittest.main()
