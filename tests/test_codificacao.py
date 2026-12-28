"""Acentos estragados pelo arquivo ("HistÃ³rias"): o conserto e a regra de
nunca mexer em texto certo.

Caso real: o EPUB do volume 9 de Lord of the Mysteries traz no titulo os
bytes de "Histórias" gravados duas vezes (UTF-8 lido como Windows-1252).
O conserto foi passado nos 158.929 blocos de texto dos 20 livros da
biblioteca de quem usa o Lumina sem mudar nenhum.

Rodar:  python -m unittest tests.test_codificacao -v
"""
import os
import sys
import tempfile
import unittest

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.texto import consertar_codificacao as consertar  # noqa: E402
from database import sqlite_db  # noqa: E402
from database.biblioteca import BancoBiblioteca  # noqa: E402


def estragar(texto):
    """O que o programa de quem fez o arquivo faz: UTF-8 lido como 1252."""
    saida = []
    for byte in texto.encode("utf-8"):
        try:
            saida.append(bytes([byte]).decode("cp1252"))
        except UnicodeDecodeError:
            saida.append(chr(byte))
    return "".join(saida)


class TestConsertar(unittest.TestCase):
    def test_caso_real(self):
        self.assertEqual(
            consertar("Lord of the Mysteries - Vol. 9: HistÃ³rias Paralelas (Side Histories)"),
            "Lord of the Mysteries - Vol. 9: Histórias Paralelas (Side Histories)")

    def test_ida_e_volta(self):
        for certo in ("Ação e reação", "Ó céus, é útil", "Árvore à direita",
                      "“aspas” e ‘simples’ — travessão… e €", "It’s", "θ e λ", "ﬁm",
                      "PÃO NÃO SÃO", "Œuvre"):
            with self.subTest(certo=certo):
                self.assertEqual(consertar(estragar(certo)), certo)

    def test_estragado_duas_vezes(self):
        self.assertEqual(consertar(estragar(estragar("Histórias"))), "Histórias")

    def test_parte_certa_e_parte_estragada(self):
        self.assertEqual(consertar("Ação já está certa, Ãºnica coisa"),
                         "Ação já está certa, única coisa")

    def test_texto_certo_nao_muda(self):
        for certo in ("NÃO SÃO MAÇÃ", "a IRMÃ” disse", "café—“citação”", "Nº 1ª º",
                      "£ 100", "", "AÇÃO… e mais", "São Paulo", "ÉÉÉ", "Ãrvore"):
            with self.subTest(certo=certo):
                self.assertEqual(consertar(certo), certo)

    def test_none(self):
        self.assertIsNone(consertar(None))


class TestTitulosDaEstante(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.mkdtemp(prefix="lumina_cod_")
        sqlite_db.fechar_conexao()
        sqlite_db.ARQUIVO_BANCO = os.path.join(pasta, "teste.db")
        sqlite_db.ARQUIVO_BIBLIOTECA = os.path.join(pasta, "nao_existe.json")
        sqlite_db.ARQUIVO_CONFIG = os.path.join(pasta, "nao_existe_cfg.json")
        sqlite_db.inicializar_banco()
        self.banco = BancoBiblioteca()

    def tearDown(self):
        sqlite_db.fechar_conexao()

    def test_livro_ja_importado_e_consertado_ao_abrir(self):
        self.banco.adicionar_livro("A", "c:/a.epub", "", "Vol. 9: HistÃ³rias", "JoÃ£o", 10)
        self.banco.adicionar_livro("B", "c:/b.epub", "", "Título certo", "Ana", 10)
        sqlite_db.inicializar_banco()
        self.assertEqual(self.banco.obter_livro("A")["titulo"], "Vol. 9: Histórias")
        self.assertEqual(self.banco.obter_livro("A")["autor"], "João")
        self.assertEqual(self.banco.obter_livro("B")["titulo"], "Título certo")


if __name__ == "__main__":
    unittest.main()
