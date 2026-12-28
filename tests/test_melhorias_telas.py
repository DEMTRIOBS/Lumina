"""Banco, configuracao, exportacao e processos: regressoes da rodada 2.12."""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import processos  # noqa: E402
from database.biblioteca import BancoBiblioteca  # noqa: E402
from database.config import BancoConfig  # noqa: E402
from database.sqlite_db import conexao, inicializar_banco  # noqa: E402
from services import exportar  # noqa: E402


class TestBanco(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        inicializar_banco()

    def test_perfil_temporario_nao_herda_o_banco_antigo(self):
        with conexao() as conn:
            chaves = conn.execute("SELECT COUNT(*) FROM configuracoes WHERE chave LIKE "
                                  "'api_key_%' AND valor <> ''").fetchone()[0]
        self.assertEqual(chaves, 0)

    def test_desfazer_devolve_o_cartao_de_revisao(self):
        banco = BancoBiblioteca()
        banco.adicionar_livro("a" * 32, "x.pdf", "", "Livro", "", 5)
        grifo = banco.adicionar_grifo("a" * 32, 1, 0, 9, "um trecho", "verde")
        with conexao() as conn:
            conn.execute("INSERT INTO cartoes_revisao (id_grifo, id_livro, repeticoes, "
                         "facilidade) VALUES (?, ?, 4, 2.9)", (grifo, "a" * 32))
        foto = banco.fotografar_grifo(grifo)
        banco.remover_grifo_por_id(grifo)
        self.assertEqual(banco.fotografar_grifo(grifo), {"grifos": [], "cartoes_revisao": []})
        self.assertTrue(banco.restaurar_grifo(foto))
        self.assertEqual(banco.fotografar_grifo(grifo), foto)
        self.assertFalse(banco.restaurar_grifo(None))

    def test_configuracao_que_nao_gravou_e_tentada_de_novo(self):
        cfg = BancoConfig()
        with mock.patch("database.config.conexao", side_effect=OSError("banco ocupado")):
            cfg.definir("tema_teste", "x")
        self.assertEqual(cfg.obter("tema_teste"), "x")
        cfg.definir("tema_teste", "x")
        self.assertEqual(BancoConfig().obter("tema_teste"), "x")


class TestExportar(unittest.TestCase):

    def test_secao_da_mesma_pagina_vale_a_ultima_do_sumario(self):
        capitulo = exportar._capitulo_por_pagina(
            [(1, "Capítulo 4", 10), (2, "4.1 Começo", 10)])
        self.assertEqual(capitulo(9), "4.1 Começo")


@unittest.skipUnless(os.name == "nt", "job do Windows")
class TestProcessos(unittest.TestCase):

    def test_o_filho_do_processo_morre_junto(self):
        """No .exe quem trabalha e o FILHO do processo que o Popen devolve."""
        marca = os.path.join(tempfile.mkdtemp(prefix="lumina_testes_"), "vivo.txt")
        neto = ("import time\nwhile True:\n open(r'%s', 'a').write('.')\n time.sleep(0.05)" % marca)
        pai = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {neto!r}])"
        processo, job = processos.abrir([sys.executable, "-c", pai])
        self.assertTrue(job)
        limite = time.time() + 20
        while not os.path.exists(marca) and time.time() < limite:
            time.sleep(0.05)
        self.assertTrue(os.path.exists(marca))
        processos.encerrar(processo, job)
        processo.wait(timeout=10)
        time.sleep(0.3)
        antes = os.path.getsize(marca)
        time.sleep(0.5)
        self.assertEqual(os.path.getsize(marca), antes)


if __name__ == "__main__":
    unittest.main()
