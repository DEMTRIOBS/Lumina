"""Testes do acesso pela internet com endereco fixo (services/tunel.py e
ui/celular.py). Nenhum tunel e aberto: so as decisoes sao conferidas.

Rodar:  python -m unittest tests.test_celular_internet -v
"""
import os
import sys
import tempfile
import unittest

# Isola a pasta de dados: os testes nunca tocam a biblioteca real.
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import sqlite_db  # noqa: E402
from services import tunel  # noqa: E402

_TOKEN = "eyJ" + "hIjoiYWJj" * 14


class EnderecoFixoTestes(unittest.TestCase):

    def test_endereco_e_normalizado(self):
        normalizar = tunel.normalizar_endereco
        self.assertEqual(normalizar("ler.exemplo.com"), "https://ler.exemplo.com")
        self.assertEqual(normalizar(" HTTPS://Ler.Meu-Site.com.br/ "),
                         "https://ler.meu-site.com.br")
        self.assertEqual(normalizar("http://ler.exemplo.com"), "https://ler.exemplo.com")
        # So o nome do site: nada de caminho, porta, usuario ou texto solto.
        for ruim in ("", None, "exemplo", "ler.exemplo.com/livros", "ler.exemplo.com:8080",
                     "eu@exemplo.com", "-a.com", "a..com", "ler exemplo.com", "127.0.0.1"):
            self.assertEqual(normalizar(ruim), "", ruim)

    def test_chave_e_achada_ate_no_comando_colado_inteiro(self):
        self.assertEqual(tunel.extrair_token(_TOKEN), _TOKEN)
        self.assertEqual(tunel.extrair_token(f"  {_TOKEN}\n"), _TOKEN)
        self.assertEqual(
            tunel.extrair_token(f"cloudflared.exe service install {_TOKEN}"), _TOKEN)
        self.assertEqual(tunel.extrair_token(f'cloudflared tunnel run --token "{_TOKEN}"'),
                         _TOKEN)
        for ruim in ("", None, "abc", "cloudflared.exe service install", "eyJ curto"):
            self.assertEqual(tunel.extrair_token(ruim), "", ruim)

    def test_chave_nao_vai_na_linha_de_comando(self):
        comando, ambiente = tunel.Tunel._comando(
            8765, {"endereco": "https://ler.exemplo.com", "token": _TOKEN})
        self.assertEqual(comando[1:], ["tunnel", "--no-autoupdate", "run"])
        self.assertNotIn(_TOKEN, " ".join(comando))
        self.assertEqual(ambiente, {"TUNNEL_TOKEN": _TOKEN})
        # Sem endereco fixo: tunel temporario para a porta do servidor.
        comando, ambiente = tunel.Tunel._comando(8765)
        self.assertEqual(comando[-2:], ["--url", "http://127.0.0.1:8765"])
        self.assertEqual(ambiente, {})

    def test_endereco_fixo_incompleto_vira_temporario(self):
        atual = tunel.Tunel()
        chamadas = []
        atual._trabalhar = lambda porta, geracao, fixo=None: chamadas.append(fixo)
        atual.ligar(8765, {"endereco": "https://ler.exemplo.com", "token": ""})
        atual._geracao += 1                       # "desliga" sem processo nenhum
        atual.estado = tunel.PARADO
        import time
        fim = time.time() + 3
        while not chamadas and time.time() < fim:
            time.sleep(0.02)
        self.assertEqual(chamadas, [None])
        self.assertFalse(atual.fixo)


class JanelaTestes(unittest.TestCase):
    """As decisoes de ui/celular.py sobre o endereco fixo, sem abrir janela."""

    @classmethod
    def setUpClass(cls):
        cls.pasta = tempfile.mkdtemp(prefix="lumina_fixo_")
        sqlite_db.fechar_conexao()
        sqlite_db.ARQUIVO_BANCO = os.path.join(cls.pasta, "teste.db")
        sqlite_db.ARQUIVO_BIBLIOTECA = os.path.join(cls.pasta, "nao_existe.json")
        sqlite_db.ARQUIVO_CONFIG = os.path.join(cls.pasta, "nao_existe_cfg.json")
        sqlite_db.inicializar_banco()
        import ui.celular as celular
        cls.celular = celular

    @classmethod
    def tearDownClass(cls):
        sqlite_db.fechar_conexao()

    def setUp(self):
        self.ligacoes = []
        self.addCleanup(self._limpar)
        celular = self.celular
        celular._estado["servidor"] = None
        celular._estado["tunel"] = None
        # O tunel de mentira so anota o pedido: nada e baixado nem aberto.
        falso = tunel.Tunel()
        falso.ligar = lambda porta, fixo=None: self.ligacoes.append((porta, fixo))
        celular._estado["tunel"] = falso

    def _limpar(self):
        celular = self.celular
        celular.parar_servidor()
        celular._estado["servidor"] = None
        celular._estado["tunel"] = None
        celular.guardar_endereco_fixo("", "")
        config = celular._config()
        config.definir_bool(celular._CHAVE_LIGADO, False)
        config.definir_bool(celular._CHAVE_INTERNET_LIGADA, False)

    def test_endereco_fixo_fica_guardado_com_a_chave_cifrada(self):
        celular = self.celular
        self.assertIsNone(celular.endereco_fixo())
        celular.guardar_endereco_fixo("https://ler.exemplo.com", _TOKEN)
        self.assertEqual(celular.endereco_fixo(),
                         {"endereco": "https://ler.exemplo.com", "token": _TOKEN})
        guardado = celular._config().obter("api_key_" + celular._NOME_DA_CHAVE_DO_TUNEL)
        from database import cofre
        if cofre.disponivel():
            self.assertNotIn(_TOKEN, guardado)
        # Endereco sem chave (ou chave sem endereco) nao e endereco fixo.
        celular.guardar_endereco_fixo("https://ler.exemplo.com", "")
        self.assertIsNone(celular.endereco_fixo())
        celular.guardar_endereco_fixo("", "")
        self.assertIsNone(celular.endereco_fixo())

    def test_internet_temporaria_nao_religa_na_abertura(self):
        celular = self.celular
        config = celular._config()
        config.definir_bool(celular._CHAVE_LIGADO, True)
        config.definir_bool(celular._CHAVE_INTERNET_LIGADA, True)
        self.assertTrue(celular.ligar_se_estava_ligado())
        self.assertTrue(celular.servidor().ativo)
        self.assertEqual(self.ligacoes, [])

    def test_internet_com_endereco_fixo_religa_na_abertura(self):
        celular = self.celular
        celular.guardar_endereco_fixo("https://ler.exemplo.com", _TOKEN)
        config = celular._config()
        config.definir_bool(celular._CHAVE_LIGADO, True)
        # Deixada desligada: continua desligada.
        config.definir_bool(celular._CHAVE_INTERNET_LIGADA, False)
        self.assertTrue(celular.ligar_se_estava_ligado())
        self.assertEqual(self.ligacoes, [])
        celular.parar_servidor()
        celular._estado["servidor"] = None
        # Deixada ligada: volta, ja no endereco fixo.
        celular._config().definir_bool(celular._CHAVE_INTERNET_LIGADA, True)
        self.assertTrue(celular.ligar_se_estava_ligado())
        self.assertEqual(len(self.ligacoes), 1)
        porta, fixo = self.ligacoes[0]
        self.assertEqual(porta, celular.servidor().porta)
        self.assertEqual(fixo["endereco"], "https://ler.exemplo.com")

    def test_ligar_internet_exige_o_leitor_ligado(self):
        celular = self.celular
        self.assertFalse(celular.ligar_internet())
        self.assertEqual(self.ligacoes, [])
        celular.servidor().iniciar()
        self.assertTrue(celular.ligar_internet())
        self.assertEqual(self.ligacoes, [(celular.servidor().porta, None)])
        self.assertTrue(celular._config().obter_bool(celular._CHAVE_INTERNET_LIGADA, False))

    def test_aviso_na_abertura_quando_a_internet_ficou_para_tras(self):
        celular = self.celular
        config = celular._config()
        # Nada ligado: nada a avisar.
        self.assertFalse(celular.internet_ficou_para_tras())
        # Leitor e internet (temporaria) estavam ligados ao fechar: avisa.
        config.definir_bool(celular._CHAVE_LIGADO, True)
        config.definir_bool(celular._CHAVE_INTERNET_LIGADA, True)
        self.assertTrue(celular.ligar_se_estava_ligado())
        self.assertTrue(celular.internet_ficou_para_tras())
        # A internet foi desligada pela pessoa (ou "Agora nao"): nao avisa.
        config.definir_bool(celular._CHAVE_INTERNET_LIGADA, False)
        self.assertFalse(celular.internet_ficou_para_tras())
        # Com endereco fixo ela volta sozinha: nao ha o que perguntar.
        config.definir_bool(celular._CHAVE_INTERNET_LIGADA, True)
        celular.guardar_endereco_fixo("https://ler.exemplo.com", _TOKEN)
        self.assertFalse(celular.internet_ficou_para_tras())

    def test_frases_do_endereco_fixo(self):
        celular = self.celular
        self.assertIn("endereço fixo", celular.texto_do_tunel("ativo", fixo=True))
        self.assertNotIn("endereço fixo", celular.texto_do_tunel("ativo"))
        self.assertIn("endereço fixo", celular.texto_do_tunel("parado", fixo=True))
        self.assertFalse(celular.internet_no_ar())


if __name__ == "__main__":
    unittest.main()
