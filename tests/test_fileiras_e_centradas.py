"""Pedacos de linha do OCR dentro da listagem ("Python para analise de dados")
e frase continuada numa linha centrada (EPUB "Lord of the Mysteries").

Rodar:  python -m unittest tests.test_fileiras_e_centradas -v
"""
import os
import sys
import tempfile
import unittest

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fitz  # noqa: E402

from services import ocr  # noqa: E402
from services import reflow as R  # noqa: E402

PROSA = "combinação de valores observados. Passar o último valor de"


def _linha(texto, x0, y0, x1, altura=16):
    return {"bbox": (x0, y0, x1, y0 + altura),
            "spans": [{"text": texto, "size": 11.0, "flags": 0, "font": "OCR",
                       "bbox": (x0, y0, x1, y0 + altura)}]}


def _trecho(eh, *linhas):
    caixa = linhas[0]["bbox"]
    for l in linhas[1:]:
        caixa = R._uniao(caixa, l["bbox"])
    return eh, {"type": 0, "bbox": caixa, "lines": list(linhas)}


def _marcas(trechos, **kw):
    return {R._texto_da_linha(l): eh for eh, b in R._codigo_pela_fileira(trechos, 11.0, **kw)
            for l in b["lines"]}


class TestPedacoDaListagem(unittest.TestCase):

    def setUp(self):
        self.prosa = [_linha(PROSA, 56, 77, 539), _linha(PROSA + " novo", 56.5, 102, 539),
                      _linha("volverá a última:", 56, 127, 192)]
        # Ordem em que o OCR entregou: "data" antes de "In [51]:".
        self.trechos = [_trecho(False, *self.prosa, _linha("data", 132, 161, 162)),
                        _trecho(True, _linha("'k2'], keep='last')", 347, 161, 487),
                                _linha("In [51]:", 65, 162, 122)),
                        _trecho(False, _linha("one two", 80, 184, 130))]

    def test_pedaco_da_linha_de_codigo_vai_para_o_recorte(self):
        marcas = _marcas(self.trechos)
        self.assertTrue(marcas["data"])
        self.assertTrue(marcas["one two"])

    def test_prosa_na_margem_fica_no_texto(self):
        marcas = _marcas(self.trechos)
        for linha in self.prosa:
            self.assertFalse(marcas[R._texto_da_linha(linha)])

    def test_citacao_recuada_e_titulo_ficam_no_texto(self):
        citacao = "a citação do autor que fica recuada em relação ao texto"
        trechos = self.trechos + [_trecho(False, _linha(citacao, 80, 206, 480)),
                                  _trecho(False, _linha("Conclusão", 80, 228, 150))]
        marcas = _marcas(trechos, protegido=lambda t: t == "Conclusão")
        self.assertFalse(marcas[citacao])
        self.assertFalse(marcas["Conclusão"])

    def test_pagina_sem_codigo_nao_muda(self):
        trechos = [_trecho(False, *self.prosa, _linha("data", 132, 161, 162))]
        self.assertIs(R._codigo_pela_fileira(trechos, 11.0), trechos)


class TestOrdemDaLinha(unittest.TestCase):

    def test_pedacos_da_mesma_linha_da_esquerda_para_a_direita(self):
        # "e capaz de aplicar" tem o topo um decimo de ponto acima.
        pedacos = [{"bbox": (375.4, 288.0, 539, 309.2), "t": "é capaz"},
                   {"bbox": (55.7, 288.1, 136.3, 308.6), "t": "A função"},
                   {"bbox": (55.7, 314.2, 539, 335.4), "t": "transformações"}]
        self.assertEqual([s["t"] for s in ocr._por_fileiras(pedacos)],
                         ["A função", "é capaz", "transformações"])


class TestRestoDaFraseCentrado(unittest.TestCase):

    LARGA = "O infame pirata com uma recompensa de 6.000 libras congelou onde"

    def _paragrafos(self, resto):
        doc = fitz.open()
        for _ in range(3):
            pagina = doc.new_page(width=420, height=595)
            for i in range(12):
                pagina.insert_text((27, 60 + i * 14), "Uma linha comum de texto do livro, "
                                   "cheia ate a margem direita dele.", fontsize=11.6)
        pagina = doc.new_page(width=420, height=595)
        pagina.insert_text((27, 100), self.LARGA, fontsize=11.6)
        largura = fitz.get_text_length(resto, fontsize=11.6)
        direita = 27 + fitz.get_text_length(self.LARGA, fontsize=11.6)
        pagina.insert_text(((27 + direita - largura) / 2, 141), resto, fontsize=11.6)
        motor = R.MotorReflow(doc)
        return [b.texto for b in motor.pagina(3).blocos if b.texto]

    def test_continua_em_minuscula(self):
        textos = self._paragrafos("estava, sua garganta soltando um gemido.")
        self.assertEqual(len(textos), 1, textos)
        self.assertIn("congelou onde estava, sua garganta", textos[0])

    def test_maiuscula_centrada_e_outro_paragrafo(self):
        self.assertGreater(len(self._paragrafos("Capítulo novo da história")), 1)


if __name__ == "__main__":
    unittest.main()
