"""Testes do estudo "no ritmo da pessoa": revisao que aprende com o historico
(services/modelo_esquecimento.py + services/revisao.py) e tempo de leitura
pelo ritmo medido (services/ritmo_leitura.py + rodape do leitor).

Cada teste usa um banco novo numa pasta temporaria: nunca toca a biblioteca
real do usuario. Os dados de memoria sao sinteticos, gerados com semente fixa.

Rodar:  python -m unittest tests.test_estudo_pessoal -v
"""
import datetime as dt
import json
import math
import os
import random
import sys
import tempfile
import threading
import types
import unittest

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from configuracoes import PALAVRAS_POR_MINUTO  # noqa: E402
from database import sqlite_db  # noqa: E402
from database.biblioteca import BancoBiblioteca  # noqa: E402
from services import modelo_esquecimento as esq  # noqa: E402
from services import revisao, ritmo_leitura  # noqa: E402

HOJE = dt.date(2026, 11, 16)


def _novo_banco():
    pasta = tempfile.mkdtemp(prefix="lumina_estudo_")
    sqlite_db.fechar_conexao()
    sqlite_db.ARQUIVO_BANCO = os.path.join(pasta, "teste.db")
    sqlite_db.ARQUIVO_BIBLIOTECA = os.path.join(pasta, "nao_existe.json")
    sqlite_db.ARQUIVO_CONFIG = os.path.join(pasta, "nao_existe_cfg.json")
    sqlite_db.inicializar_banco()


# ------------------------------------------------------------ dados sinteticos
def _intervalo_sm2(repeticoes, facilidade):
    """O intervalo que o SM-2 teria marcado para um cartao neste estado."""
    if repeticoes <= 1:
        return 1
    if repeticoes == 2:
        return 6
    return max(1, round(6 * facilidade ** (repeticoes - 2)))


def gerar(n, verdade, semente=1):
    """`n` revisoes espacadas de uma pessoa cuja memoria segue `verdade`
    (dias, intervalo, repeticoes, facilidade, erros) -> chance de lembrar.
    Atraso de 0,7x a 2,5x o intervalo: gente real revisa fora do dia."""
    rnd = random.Random(semente)
    saida = []
    for _ in range(n):
        reps = rnd.choice([0, 1, 1, 2, 2, 3, 3, 4, 5, 6])
        fac = rnd.uniform(1.3, 3.0)
        erros = rnd.choice([0, 0, 0, 1, 1, 2, 3])
        intervalo = _intervalo_sm2(reps, fac)
        dias = max(1, round(intervalo * rnd.uniform(0.7, 2.5)))
        p = verdade(dias, intervalo, reps, fac, erros)
        saida.append(esq.Resposta(dias, intervalo, reps, fac, erros, rnd.random() < p))
    return saida


def memoria_pessoal(dias, intervalo, reps, fac, erros):
    """Memoria que NAO segue a curva do SM-2: depende da idade do cartao e
    dos erros de um jeito que a retencao fixa no dia marcado nao capta."""
    z = (2.4 - 1.1 * math.log1p(dias) + 1.3 * math.log1p(reps) + 0.6 * (fac - 2.5)
         - 0.9 * math.log1p(erros))
    return 1 / (1 + math.exp(-z))


def memoria_do_sm2(dias, intervalo, reps, fac, erros):
    """Exatamente a hipotese do SM-2: 88% no dia marcado, decaimento exponencial."""
    return 0.88 ** (dias / intervalo)


def memoria_ao_contrario(dias, intervalo, reps, fac, erros):
    """Absurdo de proposito: quanto mais tempo passa, mais lembra."""
    return min(0.97, 0.35 + 0.12 * math.log1p(dias))


# ===================================================================== modelo
class TestModeloEsquecimento(unittest.TestCase):
    def test_pouco_dado_nao_adota(self):
        av = esq.avaliar(gerar(esq.MINIMO_RESPOSTAS - 1, memoria_pessoal))
        self.assertFalse(av.adotado)
        self.assertEqual(av.codigo, "pouco_dado")
        self.assertIsNone(av.modelo)

    def test_so_revisoes_espacadas_contam(self):
        # Primeira vez do cartao (dias 0) e repeticao no mesmo dia nao testam
        # memoria de longo prazo: 200 respostas assim nao bastam.
        respostas = [esq.Resposta(0, 1, 0, 2.5, 0, True)] * 200
        av = esq.avaliar(respostas)
        self.assertEqual((av.adotado, av.codigo, av.respostas), (False, "pouco_dado", 0))

    def test_poucos_erros_nao_adota(self):
        respostas = gerar(400, lambda *a: 0.995, semente=3)
        av = esq.avaliar(respostas)
        self.assertFalse(av.adotado)
        self.assertEqual(av.codigo, "poucos_erros")

    def test_memoria_pessoal_e_adotada(self):
        av = esq.avaliar(gerar(1000, memoria_pessoal))
        self.assertTrue(av.adotado, av.motivo)
        self.assertEqual(av.codigo, "adotado")
        self.assertLess(av.perda_modelo, av.perda_sm2)
        self.assertGreaterEqual(av.z, esq.Z_ADOCAO)
        self.assertTrue(esq.modelo_valido(av.modelo))
        self.assertLess(av.modelo["pesos"][1], 0)          # tempo -> esquece
        self.assertEqual((av.treino, av.validacao), (800, 200))

    def test_dados_do_proprio_sm2_nao_adota(self):
        """Pessoa cuja memoria e exatamente a curva do SM-2: o modelo nao pode
        "vencer" -- empate fica com o SM-2."""
        for semente in (0, 2):
            av = esq.avaliar(gerar(1000, memoria_do_sm2, semente))
            self.assertFalse(av.adotado, av.motivo)
            self.assertIn(av.codigo, ("nao_melhor", "sem_esquecimento"))

    def test_esquecer_com_o_tempo_e_obrigatorio(self):
        av = esq.avaliar(gerar(800, memoria_ao_contrario, semente=5))
        self.assertFalse(av.adotado)
        self.assertEqual(av.codigo, "sem_esquecimento")

    def test_validacao_e_a_parte_mais_recente(self):
        respostas = gerar(500, memoria_pessoal)
        treino, validacao = esq.separar_por_tempo(respostas)
        self.assertEqual(validacao, respostas[-100:])
        self.assertEqual(treino, respostas[:400])
        # Com pouco dado a validacao nao fica abaixo do minimo.
        treino, validacao = esq.separar_por_tempo(respostas[:150])
        self.assertEqual(len(validacao), esq.MINIMO_VALIDACAO)

    def test_retencao_do_sm2_e_medida(self):
        r = esq.ajustar_retencao_sm2(gerar(3000, memoria_do_sm2, semente=7))
        self.assertAlmostEqual(r, 0.88, delta=0.02)

    def test_gradiente_descendente_converge(self):
        """No ponto devolvido o gradiente da perda (com L2) e ~zero."""
        respostas = gerar(600, memoria_pessoal, semente=11)
        linhas = [esq.atributos(r.dias, r.repeticoes, r.facilidade, r.erros) for r in respostas]
        medias, desvios = esq._padronizacao(linhas)
        X = [[(v - m) / s for v, m, s in zip(linha, medias, desvios)] for linha in linhas]
        ys = [r.lembrou for r in respostas]
        pesos = esq.treinar_logistica(X, ys)
        g = esq._gradiente([(1.0,) + tuple(x) for x in X], [1.0 if y else 0.0 for y in ys],
                           pesos, esq.REGULARIZACAO)
        self.assertLess(max(abs(v) for v in g), 1e-5)

    def test_limites_do_intervalo(self):
        self.assertEqual(esq.limites_do_intervalo(1), (1, 2))
        self.assertEqual(esq.limites_do_intervalo(6), (3, 12))
        self.assertEqual(esq.limites_do_intervalo(15), (8, 30))
        self.assertEqual(esq.limites_do_intervalo(0), (1, 2))

    def test_intervalo_conta_exata_e_limites(self):
        # Modelo feito a mao: p(t) = sigmoide(b - log(1+t)), com p = 0,90 em t = 8,5.
        b = math.log(0.9 / 0.1) + math.log1p(8.5)
        modelo = {"pesos": [b, -1.0, 0.0, 0.0, 0.0], "medias": [0.0] * 4,
                  "desvios": [1.0] * 4}
        self.assertEqual(esq.intervalo_personalizado(modelo, 3, 2.5, 0, 6), 8)    # dentro de 3..12
        self.assertEqual(esq.intervalo_personalizado(modelo, 3, 2.5, 0, 4), 8)    # = 2x o SM-2
        self.assertEqual(esq.intervalo_personalizado(modelo, 3, 2.5, 0, 3), 6)    # teto: 2x
        self.assertEqual(esq.intervalo_personalizado(modelo, 3, 2.5, 0, 30), 15)  # piso: metade
        self.assertEqual(esq.intervalo_personalizado(modelo, 0, 2.5, 1, 1), 2)    # errou: 1 a 2 dias
        # Meta mais alta, intervalo menor.
        self.assertLess(esq.intervalo_personalizado(modelo, 3, 2.5, 0, 6, meta=0.95), 8)

    def test_intervalo_e_o_maior_dia_acima_da_meta(self):
        modelo = esq.avaliar(gerar(1000, memoria_pessoal)).modelo
        casos = 0
        for meta in (0.6, 0.7, 0.8, 0.9):
            for reps in range(0, 8):
                for fac in (1.3, 2.0, 2.5, 3.0):
                    for erros in (0, 1, 3):
                        sm2 = _intervalo_sm2(reps, fac)
                        t = esq.intervalo_personalizado(modelo, reps, fac, erros, sm2, meta)
                        menor, maior = esq.limites_do_intervalo(sm2)
                        self.assertGreaterEqual(t, max(1, menor))
                        self.assertLessEqual(t, maior)
                        if menor < t < maior:
                            casos += 1
                            self.assertGreaterEqual(esq.prever(modelo, t, reps, fac, erros),
                                                    meta - 1e-9)
                            self.assertLess(esq.prever(modelo, t + 1, reps, fac, erros), meta)
        self.assertGreater(casos, 0)       # o teste exercitou a conta, nao so os limites

    def test_modelo_invalido_e_recusado(self):
        bom = esq.avaliar(gerar(1000, memoria_pessoal)).modelo
        self.assertTrue(esq.modelo_valido(bom))
        for ruim in (None, {}, {"pesos": [1, 2]}, dict(bom, desvios=[0, 1, 1, 1]),
                     dict(bom, pesos=[0.1, 0.5, 0, 0, 0]),          # tempo ajudando a lembrar
                     dict(bom, pesos=[0.1, float("nan"), 0, 0, 0])):
            self.assertFalse(esq.modelo_valido(ruim), ruim)

    def test_como_dict_e_json(self):
        av = esq.avaliar(gerar(1000, memoria_pessoal))
        dados = json.loads(json.dumps(av.como_dict()))
        self.assertTrue(dados["adotado"])
        self.assertEqual(dados["versao"], esq.VERSAO)
        self.assertTrue(esq.modelo_valido(dados["modelo"]))


# ======================================================= revisao com historico
class BaseRevisao(unittest.TestCase):
    def setUp(self):
        _novo_banco()
        self._fundo_antes = revisao.TREINO_EM_SEGUNDO_PLANO
        revisao.TREINO_EM_SEGUNDO_PLANO = False       # deterministico

    def tearDown(self):
        revisao.TREINO_EM_SEGUNDO_PLANO = self._fundo_antes
        sqlite_db.fechar_conexao()

    @staticmethod
    def _historico(id_cartao=None):
        with sqlite_db.conexao() as conn:
            if id_cartao is None:
                return conn.execute("SELECT * FROM historico_revisao "
                                    "ORDER BY id_resposta").fetchall()
            return conn.execute("SELECT * FROM historico_revisao WHERE id_cartao = ? "
                                "ORDER BY id_resposta", (id_cartao,)).fetchall()

    @staticmethod
    def _estado():
        with sqlite_db.conexao() as conn:
            linha = conn.execute("SELECT valor FROM configuracoes WHERE chave = ?",
                                 (revisao._CHAVE_MODELO,)).fetchone()
        return json.loads(linha["valor"]) if linha else None

    @staticmethod
    def _gravar_estado(estado):
        with sqlite_db.conexao() as conn:
            revisao._gravar_config(conn, revisao._CHAVE_MODELO, json.dumps(estado))

    @staticmethod
    def _inserir_historico(respostas, data=HOJE, id_cartao=900000):
        """Respostas sinteticas direto na tabela (como se fossem antigas)."""
        with sqlite_db.conexao() as conn:
            for i, r in enumerate(respostas):
                conn.execute("""
                    INSERT INTO historico_revisao
                        (id_cartao, data, nota, dias_desde_anterior, intervalo_agendado,
                         intervalo_sm2, repeticoes_antes, facilidade_antes, erros_antes,
                         intervalo_novo, agendamento)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'sm2')
                """, (id_cartao + i, (data - dt.timedelta(days=len(respostas) - i)).isoformat(),
                      4 if r.lembrou else 1, r.dias, r.intervalo_sm2, r.intervalo_sm2,
                      r.repeticoes, r.facilidade, r.erros, r.intervalo_sm2))


class TestHistorico(BaseRevisao):
    def test_tabela_nova_sem_mexer_nas_existentes(self):
        with sqlite_db.conexao() as conn:
            colunas = [linha["name"] for linha in conn.execute("PRAGMA table_info(cartoes_revisao)")]
            self.assertEqual(colunas, ["id_cartao", "id_grifo", "id_livro", "frente", "verso",
                                       "facilidade", "intervalo_dias", "repeticoes",
                                       "proxima_revisao", "ultima_revisao", "criado_em"])
            historico = {linha["name"] for linha in conn.execute(
                "PRAGMA table_info(historico_revisao)")}
        self.assertTrue({"id_cartao", "data", "nota", "dias_desde_anterior", "intervalo_agendado",
                         "intervalo_sm2", "repeticoes_antes", "facilidade_antes",
                         "erros_antes"} <= historico)
        sqlite_db.inicializar_banco()                  # idempotente

    def test_cada_resposta_grava_o_estado_de_antes(self):
        c = revisao.criar_cartao_livre("Pergunta", hoje=HOJE)
        revisao.registrar_resposta(c, 5, hoje=HOJE)                       # novo -> 1 dia
        revisao.registrar_resposta(c, 1, hoje=HOJE + dt.timedelta(days=1))   # errou
        revisao.registrar_resposta(c, 4, hoje=HOJE + dt.timedelta(days=3))   # 1 dia atrasado
        linhas = self._historico(c)
        self.assertEqual(len(linhas), 3)
        campos = ("data", "nota", "dias_desde_anterior", "intervalo_agendado", "intervalo_sm2",
                  "repeticoes_antes", "erros_antes", "intervalo_novo", "agendamento")
        self.assertEqual(tuple(linhas[0][k] for k in campos),
                         ("2026-11-16", 5, None, None, 0, 0, 0, 1, "sm2"))
        self.assertEqual(tuple(linhas[1][k] for k in campos),
                         ("2026-11-17", 1, 1, 1, 1, 1, 0, 1, "sm2"))
        self.assertEqual(tuple(linhas[2][k] for k in campos),
                         ("2026-11-19", 4, 2, 1, 1, 0, 1, 1, "sm2"))
        self.assertAlmostEqual(linhas[0]["facilidade_antes"], 2.5)
        self.assertAlmostEqual(linhas[1]["facilidade_antes"], 2.6)

    def test_nota_invalida_nao_grava_nada(self):
        c = revisao.criar_cartao_livre("x", hoje=HOJE)
        with self.assertRaises(ValueError):
            revisao.registrar_resposta(c, 9, hoje=HOJE)
        self.assertEqual(self._historico(c), [])

    def test_apagar_cartao_mantem_o_historico(self):
        c = revisao.criar_cartao_livre("x", hoje=HOJE)
        revisao.registrar_resposta(c, 4, hoje=HOJE)
        revisao.excluir_cartao(c)
        self.assertEqual(len(self._historico(c)), 1)


class TestAgendamento(BaseRevisao):
    def _sequencia(self, notas):
        """Responde o mesmo cartao no dia marcado, devolve [(EF, intervalo, reps, proxima)]."""
        c = revisao.criar_cartao_livre("SM-2", hoje=HOJE)
        dia, saida = HOJE, []
        for nota in notas:
            cartao = revisao.registrar_resposta(c, nota, hoje=dia)
            saida.append((cartao.facilidade, cartao.intervalo_dias, cartao.repeticoes,
                          cartao.proxima_revisao))
            dia = dt.date.fromisoformat(cartao.proxima_revisao)
        return saida

    @staticmethod
    def _sm2_puro(notas):
        ef, intervalo, reps, dia, saida = revisao.FACILIDADE_INICIAL, 0, 0, HOJE, []
        for nota in notas:
            ef, intervalo, reps = revisao.calcular_sm2(ef, intervalo, reps, nota)
            dia = dia + dt.timedelta(days=intervalo)
            saida.append((ef, intervalo, reps, dia.isoformat()))
        return saida

    NOTAS = (5, 4, 3, 5, 1, 4, 4, 5)

    def test_sem_historico_e_o_sm2_de_sempre(self):
        self.assertEqual(self._sequencia(self.NOTAS), self._sm2_puro(self.NOTAS))
        self.assertIsNone(self._estado())              # pouco dado: nem tentou treinar
        situacao = revisao.situacao_agendamento()
        self.assertFalse(situacao.personalizado)
        self.assertGreater(situacao.faltam, 0)
        self.assertIn("SM-2", situacao.texto)

    def test_modelo_nao_adotado_e_o_sm2_de_sempre(self):
        self._gravar_estado(esq.avaliar(gerar(1000, memoria_do_sm2, 2)).como_dict())
        self.assertEqual(self._sequencia(self.NOTAS), self._sm2_puro(self.NOTAS))

    def test_configuracao_corrompida_e_o_sm2_de_sempre(self):
        for valor in ("{nao e json", "[1, 2]", json.dumps({"adotado": True, "versao": esq.VERSAO,
                                                           "modelo": {"pesos": "x"}})):
            with sqlite_db.conexao() as conn:
                revisao._gravar_config(conn, revisao._CHAVE_MODELO, valor)
            self.assertEqual(self._sequencia(self.NOTAS), self._sm2_puro(self.NOTAS))

    def test_modelo_adotado_muda_so_a_data(self):
        av = esq.avaliar(gerar(1000, memoria_pessoal))
        self.assertTrue(av.adotado)
        self._gravar_estado(dict(av.como_dict(), treinado_em=HOJE.isoformat(), linhas=0))
        obtido, esperado = self._sequencia(self.NOTAS), self._sm2_puro(self.NOTAS)
        dia = HOJE
        for (ef, intervalo, reps, proxima), (ef_sm2, intervalo_sm2, reps_sm2, _p) in zip(
                obtido, esperado):
            # O estado do SM-2 continua o do SM-2 puro...
            self.assertEqual((ef, intervalo, reps), (ef_sm2, intervalo_sm2, reps_sm2))
            # ...e a data segue o modelo, dentro de metade a dobro do SM-2.
            dias = (dt.date.fromisoformat(proxima) - dia).days
            menor, maior = esq.limites_do_intervalo(intervalo_sm2)
            self.assertTrue(menor <= dias <= maior, (dias, intervalo_sm2))
            dia = dt.date.fromisoformat(proxima)
        linhas = self._historico()
        self.assertEqual({linha["agendamento"] for linha in linhas}, {"pessoal"})
        cartao = revisao.obter_cartao(linhas[-1]["id_cartao"])
        self.assertEqual(cartao.dias_agendados, linhas[-1]["intervalo_novo"])
        situacao = revisao.situacao_agendamento()
        self.assertTrue(situacao.personalizado)
        self.assertEqual(situacao.texto, "Intervalos ajustados ao seu histórico (1000 respostas).")
        self.assertTrue(revisao.estatisticas(7, hoje=HOJE).agendamento.personalizado)

    def test_retreino_automatico_por_quantidade_e_por_dia(self):
        self._inserir_historico(gerar(300, memoria_pessoal))
        c = revisao.criar_cartao_livre("gatilho", hoje=HOJE)
        revisao.registrar_resposta(c, 4, hoje=HOJE)
        estado = self._estado()
        self.assertEqual((estado["treinado_em"], estado["linhas"]), (HOJE.isoformat(), 301))
        self.assertEqual(estado["respostas"], 300)     # o cartao novo nao entra no treino

        # Mesmo dia, poucas respostas novas: nao treina de novo.
        for _ in range(3):
            c = revisao.criar_cartao_livre("mais", hoje=HOJE)
            revisao.registrar_resposta(c, 4, hoje=HOJE)
        self.assertEqual(self._estado()["linhas"], 301)

        # RETREINO_A_CADA respostas novas: treina no mesmo dia.
        for _ in range(revisao.RETREINO_A_CADA - 3):
            c = revisao.criar_cartao_livre("lote", hoje=HOJE)
            revisao.registrar_resposta(c, 4, hoje=HOJE)
        self.assertEqual(self._estado()["linhas"], 301 + revisao.RETREINO_A_CADA)

        # Dia seguinte: a primeira resposta nova ja dispara.
        amanha = HOJE + dt.timedelta(days=1)
        c = revisao.criar_cartao_livre("amanha", hoje=amanha)
        revisao.registrar_resposta(c, 4, hoje=amanha)
        estado = self._estado()
        self.assertEqual((estado["treinado_em"], estado["linhas"]),
                         (amanha.isoformat(), 302 + revisao.RETREINO_A_CADA))

    def test_treino_roda_em_fundo(self):
        self._inserir_historico(gerar(400, memoria_pessoal))
        revisao.TREINO_EM_SEGUNDO_PLANO = True
        c = revisao.criar_cartao_livre("fundo", hoje=HOJE)
        revisao.registrar_resposta(c, 4, hoje=HOJE)
        for thread in threading.enumerate():
            if thread.name == "lumina-modelo-revisao":
                thread.join(30)
        estado = self._estado()
        self.assertIsNotNone(estado)                    # a thread treinou e gravou
        self.assertEqual((estado["linhas"], estado["respostas"]), (401, 400))
        self.assertFalse(revisao._trava_treino.locked())

    def test_textos_da_situacao(self):
        self.assertEqual(revisao.situacao_agendamento().texto, "")    # nunca revisou
        self._inserir_historico(gerar(40, memoria_pessoal))
        situacao = revisao.situacao_agendamento()
        self.assertEqual(situacao.faltam, esq.MINIMO_RESPOSTAS - 40)
        self.assertIn("110 revisões", situacao.texto)
        self._inserir_historico(gerar(200, memoria_pessoal), id_cartao=950000)
        self._gravar_estado({"versao": esq.VERSAO, "adotado": False, "codigo": "poucos_erros"})
        self.assertIn("quase não erra", revisao.situacao_agendamento().texto)
        self._gravar_estado({"versao": esq.VERSAO, "adotado": False, "codigo": "nao_melhor"})
        self.assertIn("ainda acertam", revisao.situacao_agendamento().texto)


# ===================================================================== ritmo
class TestCalculoDoRitmo(unittest.TestCase):
    PPP = 300.0         # palavras por pagina

    def _dias(self, n, ppm, minutos=30):
        """`n` dias de `minutos` a `ppm` palavras por minuto, num livro de PPP."""
        paginas = round(ppm * minutos / self.PPP)
        return [(minutos * 60, paginas)] * n

    def test_sem_dados_e_o_valor_de_hoje(self):
        ritmo = ritmo_leitura.calcular_ritmo({}, {}, "L1")
        self.assertEqual((ritmo.palavras_por_minuto, ritmo.origem),
                         (float(PALAVRAS_POR_MINUTO), "padrao"))

    def test_ritmo_do_livro_com_dados_dele(self):
        diario = {"L1": self._dias(10, 110, 60)}          # 10 h a 110 ppm
        ritmo = ritmo_leitura.calcular_ritmo(diario, {"L1": self.PPP}, "L1")
        self.assertEqual(ritmo.origem, "livro")
        esperado = (110 * 600 + PALAVRAS_POR_MINUTO * 30) / (600 + 30)
        self.assertAlmostEqual(ritmo.palavras_por_minuto, esperado, places=6)
        self.assertLess(abs(ritmo.palavras_por_minuto - 110), 10)

    def test_pouco_dado_do_livro_caminha_aos_poucos(self):
        # 30 min no livro: metade do ritmo dele, metade do anterior.
        diario = {"L1": self._dias(1, 110, 30)}
        ritmo = ritmo_leitura.calcular_ritmo(diario, {"L1": self.PPP}, "L1")
        self.assertAlmostEqual(ritmo.palavras_por_minuto, (110 + PALAVRAS_POR_MINUTO) / 2, places=6)

    def test_livro_novo_usa_o_ritmo_dos_outros(self):
        # L3 tem paginas maiores (500 palavras): 18 paginas/h = os mesmos 150 ppm.
        diario = {"L2": self._dias(20, 150, 60), "L3": [(3600, 18)] * 5}
        ritmo = ritmo_leitura.calcular_ritmo(diario, {"L2": self.PPP, "L3": 500.0}, "L1")
        self.assertEqual(ritmo.origem, "geral")
        self.assertLess(ritmo.palavras_por_minuto, 160)
        self.assertGreater(ritmo.palavras_por_minuto, 140)

    def test_livro_sem_palavras_por_pagina_conhecidas_fica_de_fora(self):
        diario = {"L2": self._dias(20, 150, 60)}
        ritmo = ritmo_leitura.calcular_ritmo(diario, {}, "L1")
        self.assertEqual(ritmo.origem, "padrao")
        self.assertEqual(ritmo.palavras_por_minuto, float(PALAVRAS_POR_MINUTO))

    def test_dias_que_nao_medem_ritmo_sao_descartados(self):
        ppp = self.PPP
        descartados = [
            (59, 5),                 # abriu e fechou (abaixo de MINIMO_SEGUNDOS_DIA)
            (1800, 0),               # meia hora sem avancar pagina
            (70 * 3600, 10),         # 70 h num dia: livro esquecido aberto (versao antiga)
            (3600, 1),               # 300 palavras em 1 h = 5 ppm: parado
            (19291, 32),             # 9600 palavras em 5,4 h = 30 ppm: nao e leitura
            (600, 50),               # 15000 palavras em 10 min = 1500 ppm: folheando
        ]
        self.assertEqual(ritmo_leitura.dias_validos(descartados, ppp), [])
        diario = {"L1": descartados}
        ritmo = ritmo_leitura.calcular_ritmo(diario, {"L1": ppp}, "L1")
        self.assertEqual((ritmo.palavras_por_minuto, ritmo.origem),
                         (float(PALAVRAS_POR_MINUTO), "padrao"))

    def test_dia_atipico_do_proprio_livro_sai(self):
        normais = self._dias(4, 200, 30)
        atipico = (2 * 3600, 20)        # 6000 palavras em 2 h = 50 ppm (4x mais lento)
        validos = ritmo_leitura.dias_validos(normais + [atipico], self.PPP)
        self.assertEqual(len(validos), 4)
        # Com so 2 dias nao ha mediana confiavel: nada e cortado por atipico.
        self.assertEqual(len(ritmo_leitura.dias_validos(normais[:1] + [atipico], self.PPP)), 2)

    def test_hq_nao_entra(self):
        diario = {"HQ": [(1800, 40)]}
        ritmo = ritmo_leitura.calcular_ritmo(diario, {"HQ": 12.0}, "L1")
        self.assertEqual(ritmo.origem, "padrao")


class TestRitmoNoBanco(unittest.TestCase):
    def setUp(self):
        _novo_banco()
        self.banco = BancoBiblioteca()

    def tearDown(self):
        sqlite_db.fechar_conexao()

    def _ppp(self, id_livro):
        with sqlite_db.conexao() as conn:
            linha = conn.execute("SELECT valor FROM configuracoes WHERE chave = ?",
                                 (ritmo_leitura.PREFIXO_PALAVRAS + id_livro,)).fetchone()
        return None if linha is None else float(linha["valor"])

    def test_sem_leitura_e_o_valor_de_hoje(self):
        ritmo = ritmo_leitura.estimar_ritmo("L1", 320.0)
        self.assertEqual(ritmo.palavras_por_minuto, float(PALAVRAS_POR_MINUTO))
        self.assertEqual(self._ppp("L1"), 320.0)       # guardado para a conta geral

    def test_ritmo_de_um_livro_vale_para_o_proximo(self):
        dia = lambda n: (HOJE - dt.timedelta(days=n)).isoformat()  # noqa: E731
        for n in range(6):                              # 6 dias de 1 h a 100 ppm
            self.banco.registrar_leitura_diaria("A", 3600, 20, dia(n))
        self.assertEqual(ritmo_leitura.estimar_ritmo("B", 300.0).origem, "padrao")  # A sem ppp
        ritmo_leitura.estimar_ritmo("A", 300.0)        # abrir A guarda as palavras por pagina
        ritmo = ritmo_leitura.estimar_ritmo("B", 300.0)
        self.assertEqual(ritmo.origem, "geral")
        self.assertAlmostEqual(ritmo.palavras_por_minuto,
                               (100 * 360 + PALAVRAS_POR_MINUTO * 30) / 390, places=6)

    def test_hq_nao_e_guardado(self):
        ritmo_leitura.estimar_ritmo("HQ", 8.0)
        self.assertIsNone(self._ppp("HQ"))

    def test_regrava_so_quando_muda(self):
        ritmo_leitura.estimar_ritmo("L1", 300.0)
        ritmo_leitura.estimar_ritmo("L1", 301.0)        # < 1%: mantem
        self.assertEqual(self._ppp("L1"), 300.0)
        ritmo_leitura.estimar_ritmo("L1", 360.0)
        self.assertEqual(self._ppp("L1"), 360.0)


class TestRodape(unittest.TestCase):
    """O rodape do leitor usa o ritmo medido e, sem dado, o valor de hoje."""

    class _Rotulo:
        def __init__(self):
            self.texto = None

        def configure(self, text=None, **_):
            self.texto = text

    def _leitor(self, ppm, pagina=0, total=101, palavras=300.0):
        from ui.leitor import TelaLeitor
        falso = types.SimpleNamespace(
            pagina_atual=pagina, total_paginas=total, media_palavras=palavras,
            palavras_por_minuto=ppm, _compacto=False, lbl_pagina=self._Rotulo(),
            lbl_tempo=self._Rotulo(), lbl_flutuante=self._Rotulo(),
            progresso=types.SimpleNamespace(set=lambda *_: None))
        falso._em_folha = lambda: False
        falso._atualizar_capitulo = lambda: ""
        falso._texto_status_fundo = lambda: ""
        falso._conferir_meta_diaria = lambda: None
        TelaLeitor._atualizar_rodape(falso)
        return falso.lbl_tempo.texto

    def test_valor_de_hoje_sem_dado(self):
        # 100 paginas x 300 palavras / 220 ppm = 136 min, como sempre foi.
        self.assertEqual(self._leitor(float(PALAVRAS_POR_MINUTO)), "0%  ·  ~2h 16min restantes")

    def test_ritmo_da_pessoa(self):
        self.assertEqual(self._leitor(110.0), "0%  ·  ~4h 32min restantes")

    def test_medir_ritmo_sem_dado_da_o_valor_de_hoje(self):
        from ui.leitor import TelaLeitor
        _novo_banco()
        try:
            falso = types.SimpleNamespace(media_palavras=280.0, palavras_por_minuto=1.0)
            TelaLeitor._medir_ritmo(falso, "LIVRO")
            self.assertEqual(falso.palavras_por_minuto, float(PALAVRAS_POR_MINUTO))
        finally:
            sqlite_db.fechar_conexao()



class TestTetoDoIntervalo(unittest.TestCase):
    """Acertos seguidos sem fim nao podem estourar a data."""

    def test_intervalo_tem_teto(self):
        from services import revisao
        facilidade, intervalo, repeticoes = revisao.FACILIDADE_INICIAL, 0, 0
        for _ in range(60):
            facilidade, intervalo, repeticoes = revisao.calcular_sm2(
                facilidade, intervalo, repeticoes, 5)
        self.assertEqual(intervalo, revisao.INTERVALO_MAXIMO_DIAS)
        import datetime
        datetime.date(2026, 12, 28) + datetime.timedelta(days=intervalo)   # sem OverflowError

if __name__ == "__main__":
    unittest.main()
