"""Livro tecnico diagramado no InDesign (caso real: "Mãos à Obra:
Aprendizado de Máquina", 577 paginas), em PDFs minimos montados aqui.

Antes destes consertos o verificador achava 375 sinais de defeito nesse
livro (639 na biblioteca inteira):
  * o rodape "110 | Capítulo 4: Treinando Modelos" no meio do texto em 521
    das 577 paginas;
  * a bolinha de lista composta em duas fontes ("••"), e a lista inteira
    num paragrafo so;
  * o BEL (U+0007) abrindo cada nota de rodape;
  * a equacao composta na fonte do texto partida em titulo, notas e
    paragrafo;
  * os nomes escritos por cima dos graficos ("PIB per capita") soltos antes
    da legenda, em 92 das 200 figuras.

Rodar:  python -m unittest tests.test_livro_tecnico -v
"""
import io
import os
import sys
import tempfile
import unittest

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fitz  # noqa: E402
from PIL import Image  # noqa: E402

from services import reflow as R  # noqa: E402
from services.reflow import MotorReflow  # noqa: E402

FRASE = ("Este e um paragrafo de teste com texto suficiente para ocupar a "
         "largura inteira da coluna e quebrar em varias linhas seguidas. ")


def _png(cor="gray", tamanho=(600, 300)):
    buf = io.BytesIO()
    Image.new("RGB", tamanho, cor).save(buf, "PNG")
    return buf.getvalue()


def _span(texto, x0, x1, y0=545.0, y1=559.0, fonte="MinionPro-Regular", tamanho=10.5):
    return {"text": texto, "bbox": (x0, y0, x1, y1), "font": fonte, "size": tamanho,
            "flags": 0, "origin": (x0, y1 - 3)}


def _linha(*spans):
    caixa = (min(s["bbox"][0] for s in spans), min(s["bbox"][1] for s in spans),
             max(s["bbox"][2] for s in spans), max(s["bbox"][3] for s in spans))
    return {"bbox": caixa, "dir": (1.0, 0.0), "spans": list(spans)}


def _bloco(*linhas):
    caixa = (min(l["bbox"][0] for l in linhas), min(l["bbox"][1] for l in linhas),
             max(l["bbox"][2] for l in linhas), max(l["bbox"][3] for l in linhas))
    return {"type": 0, "bbox": caixa, "lines": list(linhas)}


def _textos(blocos):
    return [b.texto for b in blocos if b.texto]


class TestNumeroDaFolhaNaPonta(unittest.TestCase):
    def test_numero_com_separador(self):
        casos = {
            "110\u2003 |\u2003 Capítulo 4: Treinando Modelos": ("arabico", 110),
            "Regressão Linear\u2003 |\u2003 111": ("arabico", 111),
            "xiv | Prefácio": ("romano", 14),
            "Sumário | xv": ("romano", 15),
            "12 — Introdução": ("arabico", 12),
            "Capítulo 3\t45": ("arabico", 45),
        }
        for texto, esperado in casos.items():
            with self.subTest(texto=texto):
                self.assertEqual(R._valor_de_folha_na_ponta(texto), esperado)

    def test_espaco_simples_nao_e_separador(self):
        for texto in ("Capítulo 4", "ver a página 23", "23 de maio", "Python 3"):
            with self.subTest(texto=texto):
                self.assertIsNone(R._valor_de_folha_na_ponta(texto))

    def test_faixa_com_as_partes_ja_juntas(self):
        corpo = _bloco(_linha(_span(FRASE[:80], 57, 428, 560, 574)))
        rodape = _bloco(_linha(_span("110\u2003 |\u2003 Capítulo 4: Treinando Modelos",
                                     57, 180, 642, 652, "MyriadPro-SemiboldCond", 9.0)))
        faixa = R._faixa_de_folha([corpo, rodape], em_cima=False)
        self.assertIsNotNone(faixa)
        self.assertEqual(faixa[0], ("arabico", 110))


def _texto_da_pagina(n, frases=6):
    """Texto diferente em cada pagina: o mesmo texto em todas e, para o
    motor, cabecalho repetido (e sai)."""
    import random
    palavras = (FRASE * frases).split()
    random.Random(n).shuffle(palavras)
    return "Este e um paragrafo de teste. " + " ".join(palavras) + "."


def _livro_com_rodape_corrido(paginas=8):
    doc = fitz.open()
    for n in range(paginas):
        pg = doc.new_page(width=481, height=680)
        pg.insert_textbox(fitz.Rect(57, 54, 428, 520), _texto_da_pagina(n), fontsize=10.5)
        # Cada rodape com um titulo diferente, como num livro em que ele traz
        # o nome do capitulo e da secao: nenhum se repete o bastante para
        # sair como "recorrente" -- so o numero da folha denuncia.
        impresso = 100 + n
        assunto = ("Treinando Modelos", "Regressão Linear", "Gradiente Descendente",
                   "Regressão Polinomial", "Curvas de Aprendizado", "Modelos Lineares",
                   "Regressão Logística", "Regressão Softmax")[n]
        if n % 2 == 0:
            pg.insert_text((57, 650), f"{impresso}  |  {assunto}", fontsize=9)
        else:
            pg.insert_text((300, 650), f"{assunto}  |  {impresso}", fontsize=9)
    return doc


class TestRodapeCorrido(unittest.TestCase):
    def test_rodape_com_titulo_do_capitulo_sai(self):
        doc = _livro_com_rodape_corrido()
        motor = MotorReflow(doc)
        for n in range(1, 7):
            textos = " ".join(_textos(motor.pagina(n).blocos))
            with self.subTest(pagina=n):
                self.assertNotIn(f"| {100 + n}", textos.replace("  ", " "))
                self.assertNotIn(f"{100 + n} |", textos.replace("  ", " "))
                self.assertIn("paragrafo de teste", textos)


class TestBolinhaDobrada(unittest.TestCase):
    def test_bolinha_em_duas_fontes_vira_uma(self):
        # Medidas reais: SymbolMT em 70,9-75,7 e MinionPro em 75,7-78,1.
        spans = [_span("\u2022", 75.7, 78.1, fonte="MinionPro-It6"),
                 _span("\u2022", 70.9, 75.7, fonte="SymbolMT")]
        self.assertEqual(len(R._sem_glifo_dobrado(spans)), 1)

    def test_texto_repetido_de_verdade_fica(self):
        for texto in ("a", "1", "-", "*", "."):
            with self.subTest(texto=texto):
                spans = [_span(texto, 70, 75), _span(texto, 75, 80)]
                self.assertEqual(len(R._sem_glifo_dobrado(spans)), 2)

    def test_bolinhas_afastadas_ficam(self):
        spans = [_span("\u2022", 70, 75), _span("\u2022", 120, 125)]
        self.assertEqual(len(R._sem_glifo_dobrado(spans)), 2)


class TestLimparSpans(unittest.TestCase):
    def test_controle_e_acento_estragado(self):
        dados = {"blocks": [_bloco(_linha(
            _span("1\u2003 ", 57, 69), _span("\x07Não raro um algoritmo", 69, 300),
            _span(" e reaÃ§Ã£o", 300, 360)))]}
        R._limpar_spans(dados)
        texto = "".join(s["text"] for s in dados["blocks"][0]["lines"][0]["spans"])
        self.assertNotIn("\x07", texto)
        self.assertIn("Não raro", texto)
        self.assertIn("reação", texto)

    def test_del_fica(self):
        # Num livro real o DEL ocupa o lugar do "fi" ("in\x7fnito"): apagar
        # fazia "innito". Fica como estava.
        dados = {"blocks": [_bloco(_linha(_span("in\x7fnito", 57, 100)))]}
        R._limpar_spans(dados)
        self.assertEqual(dados["blocks"][0]["lines"][0]["spans"][0]["text"], "in\x7fnito")


def _pagina_com_equacao(pg, formula=True, codigo=False, prosa_recuada=False):
    pg.insert_textbox(fitz.Rect(72, 60, 523, 200), FRASE * 3, fontsize=11, fontname="tiro")
    pg.insert_text((86, 230), "Equação 4-1. Previsão do modelo de Regressão Linear",
                   fontsize=11, fontname="tiit")
    y = 258
    if formula:
        x = 86
        for texto, fonte, tamanho, desce in (("y", "tiit", 11, 0), (" = ", "tiro", 11, 0),
                                             ("a", "tiit", 11, 0), ("0", "tiro", 7, 3),
                                             (" + ", "tiro", 11, 0), ("b", "tiit", 11, 0),
                                             ("x", "tiit", 11, 0), ("1", "tiro", 7, 3)):
            pg.insert_text((x, y + desce), texto, fontsize=tamanho, fontname=fonte)
            x += fitz.get_text_length(texto, fontname=fonte, fontsize=tamanho)
    if codigo:
        pg.insert_text((86, y), "x = a + b", fontsize=11, fontname="cour")
    if prosa_recuada:
        pg.insert_text((86, y), "onde y = a e b sao as constantes do modelo linear",
                       fontsize=11, fontname="tiro")
    pg.insert_textbox(fitz.Rect(72, 290, 523, 500), FRASE * 3, fontsize=11, fontname="tiro")


def _livro_com_equacao(**opcoes):
    doc = fitz.open()
    for n in range(6):
        pg = doc.new_page(width=595, height=842)
        if n == 2:
            _pagina_com_equacao(pg, **opcoes)
        else:
            pg.insert_textbox(fitz.Rect(72, 60, 523, 700), FRASE * 8, fontsize=11, fontname="tiro")
    return doc


class TestEquacaoNaFonteDoTexto(unittest.TestCase):
    def test_vira_recorte_e_legenda_fica_texto(self):
        blocos = MotorReflow(_livro_com_equacao()).pagina(2).blocos
        imagens = [b for b in blocos if b.tipo == "imagem"]
        self.assertEqual(len(imagens), 1, [(b.tipo, b.texto) for b in blocos])
        self.assertIn("=", imagens[0].texto)              # a formula vai como texto da imagem
        textos = _textos([b for b in blocos if b.tipo != "imagem"])
        self.assertTrue(any(t.startswith("Equação 4-1.") for t in textos), textos)
        self.assertFalse(any("= a" in t for t in textos), textos)

    def test_codigo_nao_vira_formula(self):
        blocos = MotorReflow(_livro_com_equacao(formula=False, codigo=True)).pagina(2).blocos
        self.assertFalse(any(b.tipo == "imagem" for b in blocos))
        self.assertTrue(any("x = a + b" in b.texto for b in blocos))

    def test_prosa_recuada_nao_vira_formula(self):
        blocos = MotorReflow(_livro_com_equacao(formula=False, prosa_recuada=True)).pagina(2).blocos
        self.assertFalse(any(b.tipo == "imagem" for b in blocos))
        self.assertTrue(any("constantes do modelo" in b.texto for b in blocos))

    def test_sinais_pela_forma(self):
        italico = _span("y", 0, 5, fonte="MinionPro-It7", tamanho=10)
        indice = _span("0", 5, 8, tamanho=8)
        palavra = _span("Linear", 0, 30, tamanho=10)
        codigo = _span("x = 1", 0, 30, fonte="UbuntuMono-Regular", tamanho=10)
        self.assertEqual(R._sinais_pela_forma(italico, 10), (1, True))
        self.assertEqual(R._sinais_pela_forma(indice, 10), (1, True))
        self.assertEqual(R._sinais_pela_forma(palavra, 10), (0, False))
        self.assertEqual(R._sinais_pela_forma(codigo, 10), (0, False))
        # "Literata" tem "it" no nome e nao e italico.
        self.assertEqual(R._sinais_pela_forma(_span("y", 0, 5, fonte="Literata-Regular"), 10.5),
                         (0, False))
        # Sinal do teclado conta, mas nao prova formula sozinho.
        self.assertEqual(R._sinais_pela_forma(_span("</body>", 0, 30), 10.5), (2, False))
        self.assertEqual(R._sinais_pela_forma(_span("\u2211", 0, 8), 10.5), (1, True))

    def _caixas(self, *linhas_da_formula):
        """Prosa na margem, legenda e as linhas dadas recuadas."""
        prosa = [_linha(_span(FRASE[:90], 57, 428, y, y + 14)) for y in (100, 114, 128)]
        legenda = _linha(_span("Equação 4-1. Previsão do modelo", 71, 300, 150, 164,
                               "MinionPro-It6"))
        depois = [_linha(_span(FRASE[:90], 57, 428, y, y + 14)) for y in (210, 224)]
        blocos = [_bloco(*prosa), _bloco(legenda), _bloco(*linhas_da_formula), _bloco(*depois)]
        return R._caixas_de_formula(blocos, 10.5)

    def test_html_e_tabuada_nao_sao_formula(self):
        html = _linha(_span("</body>", 71, 110, 175, 189), )
        html2 = _linha(_span("</html>", 71, 110, 189, 203))
        self.assertEqual(self._caixas(html, html2), [])
        tabuada = [_linha(_span("\u2022 7 x 1 = 7", 71, 140, y, y + 14)) for y in (175, 189)]
        self.assertEqual(self._caixas(*tabuada), [])

    def test_formula_com_indice_e_italico(self):
        formula = _linha(_span("y", 71, 76, 175, 189, "MinionPro-It7", 10),
                         _span(" = ", 76, 88, 175, 189, "MinionPro-Regular13", 10),
                         _span("\u03b8", 88, 94, 175, 189, "MinionPro-It7", 10),
                         _span("0", 94, 98, 178, 189, "MinionPro-Regular13", 8),
                         _span(" + ", 98, 110, 175, 189, "MinionPro-Regular13", 10),
                         _span("x", 110, 115, 175, 189, "MinionPro-It7", 10))
        self.assertEqual(len(self._caixas(formula)), 1)


def _livro_com_grafico(paragrafo_por_cima=False):
    doc = fitz.open()
    for n in range(6):
        pg = doc.new_page(width=595, height=842)
        pg.insert_textbox(fitz.Rect(72, 60, 523, 260), FRASE * 4, fontsize=11, fontname="tiro")
        if n != 2:
            pg.insert_textbox(fitz.Rect(72, 280, 523, 700), FRASE * 6, fontsize=11, fontname="tiro")
            continue
        pg.insert_image(fitz.Rect(150, 300, 450, 450), stream=_png("lightgray"))
        # Rotulos em letra de grafico: um dentro, outro logo abaixo (eixo).
        pg.insert_text((260, 340), "Noruega Suíça", fontsize=7, fontname="helv")
        pg.insert_text((250, 462), "PIB per capita", fontsize=8, fontname="helv")
        if paragrafo_por_cima:
            pg.insert_textbox(fitz.Rect(160, 360, 440, 440), FRASE * 2, fontsize=11,
                              fontname="tiro")
        pg.insert_text((72, 490), "Figura 1-21. Uma amostra de treinamento mais representativa",
                       fontsize=11, fontname="tiit")
        pg.insert_textbox(fitz.Rect(72, 510, 523, 700), FRASE * 3, fontsize=11, fontname="tiro")
    return doc


class TestRotulosDoGrafico(unittest.TestCase):
    def test_rotulos_entram_na_figura(self):
        blocos = MotorReflow(_livro_com_grafico()).pagina(2).blocos
        soltos = [b.texto for b in blocos if b.tipo != "imagem"
                  and ("PIB per capita" in b.texto or "Noruega" in b.texto)]
        self.assertEqual(soltos, [])
        imagens = [b for b in blocos if b.tipo == "imagem"]
        self.assertEqual(len(imagens), 1)
        self.assertIn("PIB per capita", imagens[0].texto)   # busca e voz
        self.assertTrue(any(b.texto.startswith("Figura 1-21.") for b in blocos))

    def test_paragrafo_por_cima_da_imagem_fica_texto(self):
        blocos = MotorReflow(_livro_com_grafico(paragrafo_por_cima=True)).pagina(2).blocos
        textos = " ".join(b.texto for b in blocos if b.tipo != "imagem")
        self.assertIn("PIB per capita", textos)
        self.assertIn("paragrafo de teste", textos)


class TestFiguraComMoldura(unittest.TestCase):
    def test_imagem_dentro_do_desenho_entra_uma_vez(self):
        doc = fitz.open()
        for n in range(6):
            pg = doc.new_page(width=595, height=842)
            pg.insert_textbox(fitz.Rect(72, 60, 523, 260), FRASE * 4, fontsize=11, fontname="tiro")
            if n == 2:
                pg.draw_rect(fitz.Rect(120, 280, 480, 480), color=(0, 0, 0), width=1)
                for k in range(5):
                    pg.draw_rect(fitz.Rect(130 + k * 66, 440, 180 + k * 66, 470),
                                 color=(0, 0, 0), width=1)
                pg.insert_image(fitz.Rect(150, 290, 450, 430), stream=_png("lightgray"))
                pg.insert_text((72, 505), "Figura 1-3. Adaptando-se automaticamente",
                               fontsize=11, fontname="tiit")
            pg.insert_textbox(fitz.Rect(72, 520, 523, 760), FRASE * 3, fontsize=11, fontname="tiro")
        blocos = MotorReflow(doc).pagina(2).blocos
        self.assertEqual(sum(1 for b in blocos if b.tipo == "imagem"), 1,
                         [(b.tipo, b.texto[:30]) for b in blocos])


if __name__ == "__main__":
    unittest.main()
