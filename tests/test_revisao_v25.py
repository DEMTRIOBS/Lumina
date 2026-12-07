"""Correcoes da revisao da 2.5: acentos, seguranca, IA, indice, erros.

Rodar:  python -m unittest tests.test_revisao_v25 -v
"""
import hashlib
import os
import sys
import tempfile
import unittest
from unittest import mock

# Isola a pasta de dados: os testes nunca tocam a biblioteca real.
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from configuracoes import adivinhar_categoria, normalizar_categoria  # noqa: E402
from core.erros import mensagem_amigavel  # noqa: E402
from database import cofre  # noqa: E402
from database.sqlite_db import conexao, inicializar_banco  # noqa: E402


class TestCategorias(unittest.TestCase):

    def test_grafia_antiga_vira_a_atual(self):
        self.assertEqual(normalizar_categoria("Computacao"), "Computação")
        self.assertEqual(normalizar_categoria("historia"), "História")
        self.assertEqual(normalizar_categoria("  Matemática "), "Matemática")

    def test_desconhecida_passa_intacta(self):
        self.assertEqual(normalizar_categoria("Culinária"), "Culinária")
        self.assertEqual(normalizar_categoria(None), "")

    def test_migracao_do_banco(self):
        inicializar_banco()
        with conexao() as conn:
            conn.execute("INSERT OR REPLACE INTO livros (id_livro, caminho_pdf, titulo, "
                         "categoria) VALUES ('a' || hex(randomblob(15)), 'x.pdf', 't', "
                         "'Computacao')")
        inicializar_banco()
        with conexao() as conn:
            restantes = conn.execute(
                "SELECT COUNT(*) FROM livros WHERE categoria = 'Computacao'").fetchone()[0]
            migradas = conn.execute(
                "SELECT COUNT(*) FROM livros WHERE categoria = 'Computação'").fetchone()[0]
        self.assertEqual(restantes, 0)
        self.assertGreaterEqual(migradas, 1)

    def test_palpite_ignora_acentos(self):
        # Nao pode quebrar com texto acentuado nem sem acento.
        adivinhar_categoria("Introdução à Programação em Python")
        adivinhar_categoria("Introducao a Programacao em Python")


@unittest.skipUnless(cofre.disponivel(), "DPAPI so existe no Windows")
class TestChavesCifradas(unittest.TestCase):

    def setUp(self):
        inicializar_banco()
        from database.config import BancoConfig
        self.config = BancoConfig()

    def test_ida_e_volta_sem_texto_puro_no_banco(self):
        self.config.definir_chave("Claude", "sk-teste-123")
        self.assertEqual(self.config.obter_chave("Claude"), "sk-teste-123")
        bruto = self.config.obter("api_key_Claude", "")
        self.assertTrue(bruto.startswith("dpapi:"))
        self.assertNotIn("sk-teste-123", bruto)

    def test_chave_antiga_em_texto_puro_e_migrada_na_leitura(self):
        self.config.definir("api_key_OpenAI", "sk-antiga")
        self.assertEqual(self.config.obter_chave("OpenAI"), "sk-antiga")
        self.assertTrue(self.config.obter("api_key_OpenAI", "").startswith("dpapi:"))


class TestAcoesDaIA(unittest.TestCase):

    def test_rotulo_acentuado_ou_nao_acha_o_mesmo_metodo(self):
        from ia import manager
        self.assertIn("Resumo da página", manager.ACOES)
        self.assertEqual(manager._ACOES_SEM_ACENTO[manager._sem_acento("Resumo da pagina")],
                         manager.ACOES["Resumo da página"])

    def test_sentinela_sem_resposta_reconhecida_sem_acento(self):
        from ia import roteador
        bruto = "Nao encontrei essa informacao neste livro."
        self.assertIn(roteador._sem_acento(roteador.FRASE_SEM_RESPOSTA)[:24],
                      roteador._sem_acento(bruto))

    def test_fila_nao_procura_a_ia_local_antes_da_nuvem(self):
        from ia import manager
        config = mock.Mock()
        config.obter_provedor.return_value = "Claude"
        config.obter_chave.side_effect = lambda nome: "k" if nome == "Claude" else ""
        config.obter.return_value = ""
        gerente = manager.AIManager(config)
        with mock.patch.object(gerente, "_provedor_local") as local:
            fila = gerente._montar_fila(adiar_local=True)
        local.assert_not_called()
        self.assertEqual(fila[0][0], "Claude")
        self.assertIs(fila[1][1], manager._LOCAL_ADIADO)


class TestIndiceEscaneado(unittest.TestCase):

    def test_indice_concluido_e_vazio_e_aceito_do_cache(self):
        from services.indice import IndiceLivro
        indice = IndiceLivro("f" * 32)
        indice.total_paginas = 10
        indice.concluido = True
        self.assertTrue(indice.salvar())
        carregado = IndiceLivro.carregar("f" * 32)
        self.assertIsNotNone(carregado)
        self.assertTrue(carregado.concluido)
        self.assertFalse(carregado.pronto)

    def test_roteador_explica_livro_sem_texto(self):
        from ia import roteador
        from services.indice import IndiceLivro
        indice = IndiceLivro("e" * 32)
        indice.concluido = True
        resposta = roteador._responder_pelo_livro("o que é X?", indice, None)
        self.assertIn("escaneado", resposta.texto)


class TestMensagens(unittest.TestCase):

    def test_erros_comuns_viram_frase(self):
        self.assertIn("permissão", mensagem_amigavel(PermissionError(13, "x")))
        self.assertIn("não encontrado", mensagem_amigavel(FileNotFoundError(2, "x")))
        self.assertIn("conexão",
                      mensagem_amigavel(OSError("<urlopen error [Errno 11001] "
                                                "getaddrinfo failed>")))
        self.assertIn("limite", mensagem_amigavel(RuntimeError("HTTP 429")))

    def test_texto_longo_e_cortado(self):
        self.assertLessEqual(len(mensagem_amigavel(ValueError("a" * 500), limite=50)), 50)


class TestSeguranca(unittest.TestCase):

    def test_arquivos_de_segredo_nao_vao_para_a_ia(self):
        from services import vscode
        for nome in (".env", ".env.local", "id_rsa", "server.pem", "chave.key",
                     "client_secret.json", "credentials.json"):
            self.assertTrue(vscode.eh_sensivel(os.path.join("C:\\proj", nome)), nome)
        for nome in ("main.py", "environment.ts", "README.md"):
            self.assertFalse(vscode.eh_sensivel(nome), nome)

    def test_ler_trecho_recusa_segredo(self):
        from services import vscode
        pasta = tempfile.mkdtemp()
        caminho = os.path.join(pasta, ".env")
        with open(caminho, "w", encoding="utf-8") as arquivo:
            arquivo.write("SENHA=123")
        with self.assertRaises(vscode.ArquivoIlegivel):
            vscode.ler_trecho(caminho)


class TestDicionario(unittest.TestCase):

    def test_corte_respeita_bytes_e_palavras(self):
        from services import dicionario
        texto = "ação " * 200
        cortado = dicionario._cortar_em_bytes(texto)
        self.assertLessEqual(len(cortado.encode("utf-8")), dicionario.MAX_BYTES_CONSULTA)
        self.assertTrue(cortado.endswith("ação"))


class _Resposta:
    def __init__(self, dados, status=200):
        self.dados = dados
        self.status_code = status
        self.headers = {"content-length": str(len(dados))}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size=1024):
        for i in range(0, len(self.dados), chunk_size):
            yield self.dados[i:i + chunk_size]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestDownloadIALocal(unittest.TestCase):

    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.destino = os.path.join(self.pasta, "motor.zip")

    def test_hash_errado_apaga_e_falha(self):
        from ia import local
        with mock.patch.object(local.requests, "get", return_value=_Resposta(b"abc")):
            with self.assertRaises(IOError):
                local._baixar("https://x/1", self.destino, sha256="0" * 64)
        self.assertFalse(os.path.exists(self.destino))
        self.assertFalse(os.path.exists(self.destino + ".part"))

    def test_hash_certo_conclui(self):
        from ia import local
        certo = hashlib.sha256(b"abc").hexdigest()
        with mock.patch.object(local.requests, "get", return_value=_Resposta(b"abc")):
            local._baixar("https://x/1", self.destino, sha256=certo)
        with open(self.destino, "rb") as arquivo:
            self.assertEqual(arquivo.read(), b"abc")

    def test_parcial_de_outra_url_e_descartado(self):
        from ia import local
        with open(self.destino + ".part", "wb") as arquivo:
            arquivo.write(b"lixo-de-outra-versao")
        with open(self.destino + ".part.url", "w", encoding="utf-8") as arquivo:
            arquivo.write("https://x/velha")
        with mock.patch.object(local.requests, "get", return_value=_Resposta(b"novo")):
            local._baixar("https://x/nova", self.destino)
        with open(self.destino, "rb") as arquivo:
            self.assertEqual(arquivo.read(), b"novo")

    def test_consulta_da_release_falha_com_o_erro_http(self):
        from ia import local
        with mock.patch.object(local.requests, "get", return_value=_Resposta(b"", 403)):
            with self.assertRaises(RuntimeError) as contexto:
                local._url_do_binario()
        self.assertIn("403", str(contexto.exception))


class TestPlural(unittest.TestCase):
    def test_concordancia(self):
        from core.texto import plural
        self.assertEqual(plural(1, "livro"), "1 livro")
        self.assertEqual(plural(4, "livro"), "4 livros")
        self.assertEqual(plural(0, "livro"), "0 livros")
        self.assertEqual(plural(2, "cartão", "cartões"), "2 cartões")
        self.assertEqual(plural(1, "livro volta", "livros voltam"), "1 livro volta")


class TestModoVirada(unittest.TestCase):
    def test_nome_antigo_sem_acento_continua_valendo(self):
        from configuracoes import MODO_LIVRE, normalizar_modo_virada
        self.assertEqual(MODO_LIVRE, "Rolagem contínua")
        self.assertEqual(normalizar_modo_virada("Rolagem continua"), MODO_LIVRE)
        self.assertEqual(normalizar_modo_virada("Livre"), MODO_LIVRE)


if __name__ == "__main__":
    unittest.main()
