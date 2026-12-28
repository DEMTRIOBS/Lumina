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

    def test_internet_temporaria_religa_na_abertura(self):
        # Escolha da pessoa: deixada ligada, volta ligada (o endereco e novo e
        # o aviso de ler o QR code vem de `_tunel_mudou`).
        celular = self.celular
        config = celular._config()
        config.definir_bool(celular._CHAVE_LIGADO, True)
        config.definir_bool(celular._CHAVE_INTERNET_LIGADA, True)
        self.assertTrue(celular.ligar_se_estava_ligado())
        self.assertTrue(celular.servidor().ativo)
        self.assertEqual(self.ligacoes, [(celular.servidor().porta, None)])

    def test_internet_desligada_continua_desligada_na_abertura(self):
        celular = self.celular
        config = celular._config()
        config.definir_bool(celular._CHAVE_LIGADO, True)
        config.definir_bool(celular._CHAVE_INTERNET_LIGADA, False)
        self.assertTrue(celular.ligar_se_estava_ligado())
        self.assertEqual(self.ligacoes, [])

    def test_temporario_nao_desliga_sozinho(self):
        # Ate a 2.9.1 havia um vigia que fechava o endereco depois de 8 horas
        # sem uso: o celular perdia o computador sem explicacao.
        celular = self.celular
        self.assertFalse(hasattr(celular, "_vigiar_internet"))
        self.assertFalse(hasattr(celular, "_HORAS_SEM_USO"))

    def test_endereco_novo_avisa_quem_estava_pareado(self):
        from services.aparelhos import INTERNET, REDE
        from services import tunel as modulo
        import ui.componentes as C
        celular = self.celular
        avisos = []
        originais = (celular.faixa_endereco_novo, C.na_ui, C._RAIZ_UI["raiz"])
        celular.faixa_endereco_novo = lambda raiz, quantos=1: avisos.append(quantos)
        C.na_ui = lambda funcao, widget=None: funcao()
        C._RAIZ_UI["raiz"] = None

        def restaurar():
            celular.faixa_endereco_novo, C.na_ui, C._RAIZ_UI["raiz"] = originais
        self.addCleanup(restaurar)
        srv = celular.servidor()
        srv.iniciar()
        registro = srv.aparelhos
        registro.parear(registro.novo_convite(INTERNET), "Mozilla/5.0 (iPhone)", "1.2.3.4",
                        origem=INTERNET)
        registro.parear(registro.novo_convite(), "Mozilla/5.0 (Android)", "10.0.0.9")
        config = celular._config()
        config.definir(celular._CHAVE_ULTIMO_ENDERECO, "https://antigo.trycloudflare.com")
        atual = celular._estado["tunel"]
        atual.estado, atual.url = modulo.ATIVO, "https://novo.trycloudflare.com"
        self.addCleanup(lambda: setattr(atual, "estado", modulo.PARADO))
        celular._tunel_mudou()
        # O pareado pela internet saiu e a pessoa e avisada; o do Wi-Fi fica.
        self.assertEqual(avisos, [1])
        self.assertEqual([a["origem"] for a in registro.listar()], [REDE])
        self.assertEqual(celular._config().obter(celular._CHAVE_ULTIMO_ENDERECO, ""),
                         "https://novo.trycloudflare.com")
        # O mesmo endereco de novo (o tunel so avisou outra mudanca): nada.
        celular._tunel_mudou()
        self.assertEqual(avisos, [1])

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
        # Leitor e internet estavam ligados ao fechar e ela nao conseguiu
        # voltar (o tunel de mentira nao liga): avisa.
        config.definir_bool(celular._CHAVE_LIGADO, True)
        config.definir_bool(celular._CHAVE_INTERNET_LIGADA, True)
        self.assertTrue(celular.ligar_se_estava_ligado())
        self.assertTrue(celular.internet_ficou_para_tras())
        # Voltando (o tunel esta ligando): nao ha o que avisar.
        from services import tunel as modulo
        atual = celular._estado["tunel"]
        atual.estado = modulo.LIGANDO
        self.addCleanup(lambda: setattr(atual, "estado", modulo.PARADO))
        self.assertFalse(celular.internet_ficou_para_tras())
        atual.estado = modulo.PARADO
        # A internet foi desligada pela pessoa (ou "Agora nao"): nao avisa.
        config.definir_bool(celular._CHAVE_INTERNET_LIGADA, False)
        self.assertFalse(celular.internet_ficou_para_tras())

    def test_frases_do_endereco_fixo(self):
        celular = self.celular
        self.assertIn("endereço fixo", celular.texto_do_tunel("ativo", fixo=True))
        self.assertNotIn("endereço fixo", celular.texto_do_tunel("ativo"))
        self.assertIn("endereço fixo", celular.texto_do_tunel("parado", fixo=True))
        self.assertFalse(celular.internet_no_ar())


if __name__ == "__main__":
    unittest.main()
