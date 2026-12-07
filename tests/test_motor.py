"""Testes do motor de leitura (sem interface grafica).

Cada teste monta um PDF minimo, em memoria, que reproduz um problema real
encontrado em livros -- e confere que o reflow entrega o resultado certo.

Rodar:  python -m unittest discover -s tests -v
"""
import io
import os
import sys
import tempfile
import time
import unittest

# Isola a pasta de dados: os testes nunca tocam a biblioteca real.
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fitz  # noqa: E402
from PIL import Image  # noqa: E402

from services import realce  # noqa: E402
from services.deteccao_academico import _RE_ABNT_PARENTESES  # noqa: E402
from services.exportar import gerar_markdown  # noqa: E402
from services.reflow import MotorReflow  # noqa: E402
from ia.roteador import rotear  # noqa: E402

FRASE = ("Este e um paragrafo de teste com texto suficiente para ocupar a "
         "largura inteira da coluna e quebrar em varias linhas seguidas. ")


def _png(cor, tamanho=(400, 200)):
    buf = io.BytesIO()
    Image.new("RGB", tamanho, cor).save(buf, "PNG")
    return buf.getvalue()


def _uma_linha_por_bloco(pagina, linhas, x=72, y=100, passo=16, tamanho=11):
    """Como o Word exporta: cada linha e um bloco de texto separado."""
    for i, linha in enumerate(linhas):
        pagina.insert_text((x, y + i * passo), linha, fontsize=tamanho)


def _blocos(doc, numero=0):
    return MotorReflow(doc).pagina(numero).blocos


class TestReflow(unittest.TestCase):

    def test_linhas_soltas_viram_um_paragrafo(self):
        doc = fitz.open()
        pg = doc.new_page()
        _uma_linha_por_bloco(pg, [
            "A leitura de um livro tecnico exige atencao e o texto precisa",
            "fluir de uma linha para a outra sem quebrar a frase no meio de",
            "uma ideia, porque cada quebra obriga o leitor a recomecar."])
        paragrafos = [b for b in _blocos(doc) if b.tipo == "paragrafo"]
        self.assertEqual(len(paragrafos), 1, [b.texto for b in paragrafos])
        self.assertIn("precisa fluir", paragrafos[0].texto)

    def test_fundo_branco_atras_do_texto_nao_vira_imagem(self):
        doc = fitz.open()
        pg = doc.new_page()
        for i in range(6):
            y = 100 + i * 40
            pg.draw_rect(fitz.Rect(60, y - 14, 540, y + 20), color=None,
                         fill=(1, 1, 1))
            pg.insert_text((72, y), "Paragrafo numero %d com texto comum." % i,
                           fontsize=11)
        blocos = _blocos(doc)
        self.assertFalse(any(b.imagem for b in blocos),
                         "retangulos brancos de fundo viraram recorte de imagem")

    def test_coluna_de_numeros_de_linha_e_removida(self):
        doc = fitz.open()
        pg = doc.new_page()
        pg.insert_text((60, 100), "1\n2\n3", fontname="cour", fontsize=9)
        pg.insert_text((80, 100), "x = 1\ny = 2\nprint(x + y)", fontname="cour",
                       fontsize=9)
        codigos = [b for b in _blocos(doc) if b.tipo == "codigo"]
        self.assertTrue(codigos)
        self.assertFalse(any(b.texto.replace("\n", "").strip().isdigit()
                             for b in codigos), [b.texto for b in codigos])

    def test_marcador_do_word_vira_lista(self):
        #  = marcador da fonte Symbol, como o extrator entrega os PDFs
        # do Word. Testado na estrutura que o PyMuPDF devolve por linha.
        from services.reflow import _RE_MARCADOR, _texto_da_linha
        linha = {"spans": [{"text": ""}, {"text": " Primeiro item da lista"}]}
        texto = _texto_da_linha(linha)
        self.assertTrue(texto.startswith("•"), repr(texto))
        self.assertTrue(_RE_MARCADOR.match(texto))

    def test_figuras_de_mesmo_tamanho_nao_somem_como_marca_dagua(self):
        doc = fitz.open()
        cores = ["red", "green", "blue", "orange", "purple", "gray"]
        for cor in cores:
            pg = doc.new_page()
            pg.insert_image(fitz.Rect(100, 300, 500, 500), stream=_png(cor))
            pg.insert_textbox(fitz.Rect(72, 80, 520, 280), FRASE * 4, fontsize=11)
        motor = MotorReflow(doc)
        visiveis = sum(1 for n in range(len(doc))
                       for b in motor.pagina(n).blocos if b.imagem)
        self.assertEqual(visiveis, len(cores))

    def test_logo_repetido_e_removido(self):
        doc = fitz.open()
        logo = _png("red", (200, 80))
        for _ in range(8):
            pg = doc.new_page()
            pg.insert_image(fitz.Rect(450, 20, 560, 64), stream=logo)
            pg.insert_textbox(fitz.Rect(72, 100, 520, 700), FRASE * 10, fontsize=11)
        motor = MotorReflow(doc)
        self.assertEqual(sum(1 for n in range(8)
                             for b in motor.pagina(n).blocos if b.imagem), 0)


def _caixa(pg, y, texto, fonte="tiro", tam=11, x0=72, x1=523, h=400):
    r = fitz.Rect(x0, y, x1, y + h)
    sobra = pg.insert_textbox(r, texto, fontname=fonte, fontsize=tam)
    return (r.y1 - sobra + 6) if sobra >= 0 else y + h


class TestClassificacao(unittest.TestCase):
    """Cada tipo de livro precisa cair no modo de exibicao certo."""

    def _tipo(self, montar, paginas=10):
        doc = fitz.open()
        for n in range(paginas):
            montar(doc.new_page(width=595, height=842), n)
        return MotorReflow(doc).render_detectado

    def test_romance_com_dialogos_e_prosa(self):
        def montar(pg, n):
            y = 80
            for _ in range(8):
                y = _caixa(pg, y, "- Voce vai embora amanha? - perguntou ela.", h=30)
                y = _caixa(pg, y, FRASE * 2, h=70)
        self.assertEqual(self._tipo(montar), "prosa")

    def test_livro_tecnico(self):
        def montar(pg, n):
            y = 70
            for s in range(3):
                y = _caixa(pg, y, "%d.%d Estrutura" % (n, s), "hebo", 15, h=26)
                y = _caixa(pg, y, FRASE * 2, "helv", 10.5, h=90)
        self.assertEqual(self._tipo(montar), "tecnico")

    def test_programacao(self):
        codigo = ("def carregar(caminho):\n    with open(caminho) as arq:\n"
                  "        return [l.strip() for l in arq]\n\nclass Leitor:\n"
                  "    def __init__(self, fonte):\n        self.fonte = fonte\n")

        def montar(pg, n):
            y = _caixa(pg, 70, FRASE * 3, h=120)
            y = _caixa(pg, y, codigo, "cour", 9.5, x0=90, h=130)
            _caixa(pg, y, FRASE * 3, h=140)
        self.assertEqual(self._tipo(montar), "programacao")

    def test_manual(self):
        def montar(pg, n):
            y = 70
            for i in range(1, 5):
                y = _caixa(pg, y, "%d. Conecte o cabo e aguarde o indicador." % i,
                           "helv", 10.5, h=30)
            y = _caixa(pg, y, "Atencao: nao remova a tampa ligada.", "helv", 10.5, h=26)
            _caixa(pg, y, "Cuidado: superficie quente.", "helv", 10.5, h=26)
        self.assertEqual(self._tipo(montar), "manual")

    def test_revista(self):
        def montar(pg, n):
            pg.insert_image(fitz.Rect(40, 40, 555, 330), stream=_png("teal", (900, 500)))
            _caixa(pg, 350, FRASE * 6, "tiro", 9.5, x0=40, x1=290, h=460)
            _caixa(pg, 350, FRASE * 6, "tiro", 9.5, x0=305, x1=555, h=460)
        self.assertEqual(self._tipo(montar), "revista")

    def test_hq(self):
        def montar(pg, n):
            pg.insert_image(pg.rect, stream=_png((200, 60 + n * 10, 90), (600, 850)))
            pg.insert_text((100, 120), "Onde voce estava?!", fontsize=12)
        self.assertEqual(self._tipo(montar), "hq")

    def test_fonte_do_latex_nao_e_formula(self):
        from services.reflow import _eh_matematica
        self.assertFalse(_eh_matematica({"font": "CMR10"}))
        self.assertFalse(_eh_matematica({"font": "CMBX12"}))
        self.assertTrue(_eh_matematica({"font": "CMMI10"}))
        self.assertTrue(_eh_matematica({"font": "CambriaMath"}))


class TestRealce(unittest.TestCase):

    def test_python_nao_herda_html_do_livro(self):
        self.assertNotEqual(realce.detectar("DATABASES = {\n  'a': 1\n}", "html"), "html")

    def test_html_continua_html(self):
        self.assertEqual(realce.detectar('<div class="x">oi</div>', "python"), "html")

    def test_arvore_de_diretorios(self):
        arvore = "/projeto\n  - __init__.py\n  - settings.py\n  - urls.py"
        self.assertEqual(realce.detectar(arvore), "arvore")


class TestRoteador(unittest.TestCase):

    CASOS = {
        "O que e uma ForeignKey?": "livro",
        "o que e o terror jacobino?": "livro",
        "como funciona o manage.py migrate": "livro",
        "Rodei manage.py migrate e deu OperationalError": "geral",
        "O livro fala de QuerySet mas meu codigo deu AttributeError": "hibrido",
        "pip install django falhou": "geral",
    }

    def test_rotas(self):
        for pergunta, esperado in self.CASOS.items():
            with self.subTest(pergunta=pergunta):
                self.assertEqual(rotear(pergunta), esperado)


def _epub_minimo(caminho, capitulos=4):
    import zipfile
    par = "<p>" + FRASE * 3 + "</p>"
    with zipfile.ZipFile(caminho, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:'
                   'names:tc:opendocument:xmlns:container"><rootfiles><rootfile '
                   'full-path="c.opf" media-type="application/oebps-package+xml"/>'
                   '</rootfiles></container>')
        itens = espinha = ""
        for n in range(capitulos):
            z.writestr(f"c{n}.xhtml",
                       '<html xmlns="http://www.w3.org/1999/xhtml"><body>'
                       f"<h1>Capitulo {n + 1}</h1>{par * 6}</body></html>")
            itens += f'<item id="c{n}" href="c{n}.xhtml" media-type="application/xhtml+xml"/>'
            espinha += f'<itemref idref="c{n}"/>'
        z.writestr("c.opf",
                   '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
                   'unique-identifier="i"><metadata xmlns:dc="http://purl.org/dc/'
                   'elements/1.1/"><dc:identifier id="i">x</dc:identifier>'
                   '<dc:title>Livro EPUB de Teste</dc:title><dc:creator>Autora</dc:creator>'
                   f'</metadata><manifest>{itens}</manifest><spine>{espinha}</spine></package>')


class TestEpub(unittest.TestCase):

    def setUp(self):
        self.caminho = os.path.join(tempfile.mkdtemp(), "teste.epub")
        _epub_minimo(self.caminho)

    def test_paginacao_e_estavel(self):
        """Grifo e progresso apontam para paginas: abrir duas vezes tem que
        paginar igual, senao a "pagina 3" muda de lugar."""
        from services.pdf_service import abrir
        with abrir(self.caminho) as a, abrir(self.caminho) as b:
            self.assertGreater(len(a), 1)
            self.assertEqual(len(a), len(b))
            ultima = len(a) - 1
            self.assertEqual(a.load_page(ultima).get_text(), b.load_page(ultima).get_text())

    def test_metadados_e_reflow(self):
        from services.pdf_service import PDFService, abrir, eh_livro
        self.assertTrue(eh_livro(self.caminho))
        meta = PDFService.extrair_metadados(self.caminho)
        self.assertEqual(meta["titulo"], "Livro EPUB de Teste")
        with abrir(self.caminho) as doc:
            blocos = MotorReflow(doc).pagina(0).blocos
            self.assertTrue(any(b.tipo == "titulo" for b in blocos))
            self.assertTrue(any(b.tipo == "paragrafo" for b in blocos))


class TestLivroSemEstrutura(unittest.TestCase):
    """PDF gerado pelo Calibre: tudo numa fonte so, cabecalho no meio do texto."""

    def test_linha_de_codigo_pelo_conteudo(self):
        from services.reflow import _parece_linha_de_codigo
        self.assertTrue(_parece_linha_de_codigo("var ano = 2012;"))
        self.assertTrue(_parece_linha_de_codigo('document.write("oi");'))
        self.assertTrue(_parece_linha_de_codigo('");'))
        self.assertFalse(_parece_linha_de_codigo("importante experimentar alem das licoes."))
        self.assertFalse(_parece_linha_de_codigo("Variavel e um nome para um valor."))

    def test_frase_interrompida(self):
        from services.reflow import _frase_interrompida
        self.assertTrue(_frase_interrompida("e de dois cliques nele. O", "navegador deve abrir"))
        self.assertTrue(_frase_interrompida("falando numa", '"lingua" que ele'))
        self.assertFalse(_frase_interrompida("Fim do paragrafo.", "outro comeco"))

    def test_corpo_negrito_e_cabecalho_corrido(self):
        doc = fitz.open()
        for n in range(12):
            pg = doc.new_page()
            y = 80
            for _ in range(5):
                y = _caixa(pg, y, FRASE * 2, "hebo", 14, h=120)
            _caixa(pg, y, "%d" % (n + 10), "hebo", 14, h=20)
            _caixa(pg, y + 24, "E-book gerado especialmente para Fulano de Tal", "hebo", 14, h=20)
        motor = MotorReflow(doc)
        self.assertTrue(motor.corpo_negrito)
        blocos = motor.pagina(5).blocos
        self.assertFalse(any(b.tipo == "titulo" for b in blocos), [b.texto[:40] for b in blocos])
        self.assertFalse(any("E-book gerado" in b.texto for b in blocos))


_CORPO_OCR = [
    # (x, texto) -- primeira linha de cada paragrafo recuada, como no livro.
    (96, "A experiencia do usuario tornou-se um campo de estudos no ramo de"),
    (72, "desenvolvimento de projetos, principalmente na area digital, e a"),
    (72, "internet ampliou o uso dos computadores em empresas e em casa."),
    (96, "No entanto, esse cenario somente sera vantajoso para quem desen-"),
    (72, "volver interfaces de navegacao agradavel para o usuario final, e"),
    (72, "e papel do design cuidar de todos os aspectos dessa interacao."),
]
_CITACAO_OCR = [
    "As pessoas estao cada vez menos pacientes com paginas que demoram",
    "para carregar, e o mesmo se aplica a aplicativos e a sites lentos",
    "que fazem o usuario desistir. (Teixeira, 2014, p. 158)",
]


def _linha_ocr(pg, x, y, texto, fonte, tamanho, invisivel, oscila=True):
    """Escreve palavra a palavra, cada uma num tamanho -- como o ABBYY
    grava a camada de texto (o tamanho de cada palavra e uma estimativa)."""
    # Oscilacao medida no livro real: 14,3 / 19,7 / 15,0 pt na mesma linha.
    for i, palavra in enumerate(texto.split()):
        t = tamanho * (1 + (0.32 if i % 4 == 1 else -0.05 if i % 4 == 2 else 0)) \
            if oscila else tamanho
        # Com o espaco: o ABBYY grava o espaco como texto (num tamanho
        # absurdo, alias) -- e o que separa as palavras na extracao.
        pg.insert_text((x, y), palavra + " ", fontname=fonte, fontsize=t,
                       render_mode=3 if invisivel else 0)
        x += fitz.get_text_length(palavra + " ", fontname=fonte, fontsize=tamanho)


def _pagina_ocr(pg, invisivel, figura=True):
    _linha_ocr(pg, 72, 80, "1.2 Design centrado no usuario", "helv", 17, invisivel)
    y = 120
    for x, texto in _CORPO_OCR[:3]:
        _linha_ocr(pg, x, y, texto, "tiro", 14, invisivel)
        y += 21
    y += 8
    for texto in _CITACAO_OCR:
        _linha_ocr(pg, 96, y, texto, "helv", 10, invisivel)
        y += 17
    y += 12
    for x, texto in _CORPO_OCR[3:]:
        _linha_ocr(pg, x, y, texto, "tiro", 14, invisivel)
        y += 21
    if figura and not invisivel:
        # A ilustracao so existe na FOTO da pagina, como no Acrobat/OCRmyPDF.
        pg.draw_rect(fitz.Rect(150, 520, 450, 700), color=(0, 0, 0), fill=(0.2, 0.3, 0.6))


def _livro_escaneado_com_ocr(paginas=6, figura=True):
    """Foto da pagina inteira + camada de texto invisivel por cima."""
    doc = fitz.open()
    for _ in range(paginas):
        rascunho = fitz.open()
        _pagina_ocr(rascunho.new_page(width=595, height=842), False, figura)
        foto = rascunho[0].get_pixmap(matrix=fitz.Matrix(1.5, 1.5)).tobytes("png")
        pg = doc.new_page(width=595, height=842)
        pg.insert_image(pg.rect, stream=foto)
        _pagina_ocr(pg, True, figura)
    return doc


class TestCamadaOcr(unittest.TestCase):
    """Escaneado que ja traz o texto do OCR (ABBYY FineReader & cia)."""

    @classmethod
    def setUpClass(cls):
        cls.motor = MotorReflow(_livro_escaneado_com_ocr())
        cls.blocos = cls.motor.pagina(2).blocos

    def _tipos(self, tipo):
        return [b for b in self.blocos if b.tipo == tipo]

    def test_reconhece_a_camada(self):
        self.assertTrue(self.motor.camada_ocr)
        self.assertNotEqual(self.motor.render_detectado, "hq")
        self.assertFalse(self.motor.escaneado_com_texto)

    def test_tamanho_oscilando_nao_faz_titulo(self):
        titulos = self._tipos("titulo")
        self.assertEqual([t.texto for t in titulos], ["1.2 Design centrado no usuario"])

    def test_linhas_viram_paragrafos_inteiros(self):
        paragrafos = self._tipos("paragrafo")
        self.assertEqual(len(paragrafos), 2, [p.texto[:50] for p in paragrafos])
        self.assertIn("ramo de desenvolvimento", paragrafos[0].texto)
        # hifen de quebra de linha desfeito
        self.assertIn("quem desenvolver interfaces", paragrafos[1].texto)

    def test_citacao_em_letra_menor_fica_inteira(self):
        citacoes = self._tipos("citacao")
        self.assertEqual(len(citacoes), 1, [c.texto[:50] for c in citacoes])
        self.assertTrue(citacoes[0].texto.endswith("(Teixeira, 2014, p. 158)"))

    def test_figura_que_so_existe_na_foto_aparece(self):
        imagens = self._tipos("imagem")
        self.assertEqual(len(imagens), 1)
        self.assertEqual(self.blocos[-1].tipo, "imagem")

    def test_sem_figura_nada_vira_imagem(self):
        motor = MotorReflow(_livro_escaneado_com_ocr(figura=False))
        self.assertFalse(any(b.imagem for b in motor.pagina(1).blocos))

    def test_pdf_nativo_nao_e_camada_ocr(self):
        doc = fitz.open()
        for _ in range(6):
            _pagina_ocr(doc.new_page(width=595, height=842), False, figura=False)
        self.assertFalse(MotorReflow(doc).camada_ocr)

    def test_detalhes_do_texto(self):
        from services.reflow import _RE_MARCADOR, _tamanho_tipico
        # "p. 133)" e citacao de pagina, nao item "p." de lista
        self.assertIsNone(_RE_MARCADOR.match("p. 133), nao e o numero"))
        self.assertTrue(_RE_MARCADOR.match("a) primeiro item"))
        # mediana, nao o maximo: um espaco de 20 pt nao conta
        linha = {"spans": [{"text": "corpo", "size": 14.5}, {"text": " ", "size": 20.9},
                           {"text": "de", "size": 19.7}, {"text": "texto", "size": 14.7}]}
        self.assertEqual(_tamanho_tipico(linha), 14.7)

    def test_pagina_so_de_imagem_nao_passa_pelo_ocr(self):
        # Abertura de capitulo / ilustracao: o programa de OCR ja leu o que
        # havia; o OCR do Windows so cuspiria letras soltas do desenho.
        doc = _livro_escaneado_com_ocr()
        pg = doc.new_page(width=595, height=842)
        pg.insert_image(pg.rect, stream=_png("navy", (600, 850)))
        motor = MotorReflow(doc)
        self.assertTrue(motor.camada_ocr)
        resultado = motor.pagina(len(doc) - 1)
        self.assertTrue(resultado.digitalizada)
        self.assertEqual([b.tipo for b in resultado.blocos], ["imagem"])

    def test_numero_da_secao_volta_pelo_sumario(self):
        motor = MotorReflow(_livro_escaneado_com_ocr(paginas=4, figura=False))
        motor._numeros_secao = {"o design centrado no usuario": "1.1"}
        # o OCR comeu o numero miudo
        self.assertEqual(motor._numerar_pelo_sumario("O design centrado no usuario"),
                         "1.1 O design centrado no usuario")
        # ... ou o entortou ("11", "l.1")
        self.assertEqual(motor._numerar_pelo_sumario("11 O design centrado no usuario"),
                         "1.1 O design centrado no usuario")
        # numero bem formado e de confianca: nao e trocado
        self.assertEqual(motor._numerar_pelo_sumario("2.4 O design centrado no usuario"),
                         "2.4 O design centrado no usuario")
        self.assertEqual(motor._numerar_pelo_sumario("Outro assunto"), "Outro assunto")


class TestCorrecaoOcr(unittest.TestCase):
    """Trocas tipicas do OCR, aprendidas com o vocabulario do proprio livro."""

    @classmethod
    def setUpClass(cls):
        from collections import Counter
        from services.reflow import _mapa_de_correcoes
        vocabulario = Counter({
            "de": 900, "dc": 12, "em": 300, "cm": 3, "bugs": 6, "hugs": 1,
            "fluxo": 8, "Huxo": 1, "software": 20, "sofiware": 1, "um": 400, "urn": 2,
            "uma": 500, "urna": 4, "hit": 3, "bit": 40, "estruturada": 2, "estrutu": 1,
            "rada": 1, "DC": 2})
        cls.correcoes = _mapa_de_correcoes(vocabulario)

    def _corrigir(self, texto):
        from services.reflow import _corrigir_texto_ocr
        return _corrigir_texto_ocr(texto, *self.correcoes)

    def test_trocas_aprendidas_no_livro(self):
        self.assertEqual(self._corrigir("O sofiware tern hugs dc interface"),
                         "O software tern bugs de interface")
        self.assertEqual(self._corrigir("Dc acordo com urn Huxo"), "De acordo com um fluxo")
        self.assertEqual(self._corrigir("cm seguida"), "em seguida")

    def test_palavras_certas_ficam(self):
        # unidade depois de numero, sigla, e palavra real que viraria outra
        self.assertEqual(self._corrigir("mede 10 cm de altura"), "mede 10 cm de altura")
        self.assertEqual(self._corrigir("corrente DC continua"), "corrente DC continua")
        self.assertEqual(self._corrigir("a urna e o cache hit"), "a urna e o cache hit")

    def test_padroes_impossiveis_em_portugues(self):
        self.assertEqual(self._corrigir("Eles sâo e nâo poderíam"), "Eles são e não poderiam")
        self.assertEqual(self._corrigir("Eles saíam e caíam"), "Eles saíam e caíam")
        self.assertEqual(self._corrigir("Fim. 0 usuario sabe"), "Fim. O usuario sabe")

    def test_hifen_perdido_na_quebra(self):
        self.assertEqual(self._corrigir("uma lista estrutu rada aqui"),
                         "uma lista estruturada aqui")


def _pagina_com_chamada(pg, marca="1", nota=True, depois_de="Norman"):
    """Paragrafo com chamada sobrescrita e a nota no pe da pagina."""
    pg.insert_textbox(fitz.Rect(72, 80, 523, 300), FRASE * 4, fontname="tiro", fontsize=11)
    antes = "O conceito de affordance foi popularizado por " + depois_de
    pg.insert_text((72, 320), antes, fontname="tiro", fontsize=11)
    x = 72 + fitz.get_text_length(antes, fontname="tiro", fontsize=11)
    pg.insert_text((x, 316), marca, fontname="tiro", fontsize=7)
    x += fitz.get_text_length(marca, fontname="tiro", fontsize=7)
    pg.insert_text((x, 320), " e depois ampliado por outros autores da area.",
                   fontname="tiro", fontsize=11)
    pg.insert_textbox(fitz.Rect(72, 335, 523, 600), FRASE * 3, fontname="tiro", fontsize=11)
    if nota:
        pg.insert_text((72, 780), marca + " NORMAN, D. O design do dia a dia. Rocco, 2006.",
                       fontname="tiro", fontsize=8)


class TestNotasDeRodape(unittest.TestCase):

    def _blocos_com_chamada(self, **opcoes):
        doc = fitz.open()
        for _ in range(4):
            _pagina_com_chamada(doc.new_page(width=595, height=842), **opcoes)
        return MotorReflow(doc).pagina(1).blocos

    def test_chamada_vira_link_para_a_nota(self):
        blocos = self._blocos_com_chamada()
        com_nota = [b for b in blocos if b.notas]
        self.assertEqual(len(com_nota), 1, [(b.tipo, b.texto[:40]) for b in blocos])
        inicio, fim, texto = com_nota[0].notas[0]
        self.assertEqual(com_nota[0].texto[inicio - 6:fim], "Norman1")
        self.assertEqual(texto, "NORMAN, D. O design do dia a dia. Rocco, 2006.")

    def test_numero_pequeno_sem_nota_nao_vira_link(self):
        # "m2" de area, expoente: nao ha nota "2" na pagina
        blocos = self._blocos_com_chamada(marca="2", nota=False, depois_de="100 m")
        self.assertFalse(any(b.notas for b in blocos))


_SUMARIO_IMPRESSO = [
    ("1 Introducao", 1), ("1.1 Primeiros passos", 2), ("1.2 Conceitos basicos", 4),
    ("1.3 Leituras complementares", 5), ("2 Metodos de pesquisa", 7),
    ("2.1 Coleta de dados", 8), ("2.2 Analise dos resultados", 10),
    ("2.3 Leituras complementares", 12),
]


def _livro_com_sumario_impresso(margem=True, paginas_texto=14):
    """Capa + sumario impresso; a numeracao impressa (1, 2, ...) so comeca
    na terceira pagina do PDF -- deslocamento de 2."""
    doc = fitz.open()
    doc.new_page(width=595, height=842).insert_text(
        (72, 300), "MANUAL DE PESQUISA", fontname="tiro", fontsize=28)
    pg = doc.new_page(width=595, height=842)
    pg.insert_text((72, 80), "Sumario", fontname="tiro", fontsize=18)
    for i, (titulo, impressa) in enumerate(_SUMARIO_IMPRESSO):
        pg.insert_text((72, 130 + i * 22), titulo + " " + "." * 30, fontname="tiro", fontsize=11)
        pg.insert_text((500, 130 + i * 22), str(impressa), fontname="tiro", fontsize=11)
    titulos = {}
    for titulo, impressa in _SUMARIO_IMPRESSO:
        titulos.setdefault(impressa, titulo)
    for impressa in range(1, paginas_texto + 1):
        pg = doc.new_page(width=595, height=842)
        y = 80
        if impressa in titulos:
            pg.insert_text((72, y), titulos[impressa], fontname="tiro", fontsize=18)
            y += 40
        _caixa(pg, y, FRASE * 6)
        if margem:
            pg.insert_text((290, 815), str(impressa), fontname="tiro", fontsize=9)
    return doc


_TITULOS_SEM_SUMARIO = ["Introducao ao tema", "Historia do metodo", "Ferramentas basicas",
                        "Estudos de caso", "Resultados obtidos", "Consideracoes finais"]


def _livro_sem_sumario():
    doc = fitz.open()
    for titulo in _TITULOS_SEM_SUMARIO:
        pg = doc.new_page(width=595, height=842)
        pg.insert_text((72, 90), titulo, fontname="tiro", fontsize=20)
        _caixa(pg, 130, FRASE * 8)
    return doc


class TestSumario(unittest.TestCase):
    """Sumario montado quando o PDF nao traz um embutido."""

    ESPERADO = [[1, "1 Introducao", 3], [2, "1.1 Primeiros passos", 4],
                [2, "1.2 Conceitos basicos", 6], [2, "1.3 Leituras complementares", 7],
                [1, "2 Metodos de pesquisa", 9], [2, "2.1 Coleta de dados", 10],
                [2, "2.2 Analise dos resultados", 12], [2, "2.3 Leituras complementares", 14]]

    def test_sumario_impresso_com_numero_na_margem(self):
        from services import sumario
        self.assertEqual(sumario.sumario_impresso(_livro_com_sumario_impresso()),
                         self.ESPERADO)

    def test_sumario_impresso_sem_numero_na_margem(self):
        # Deslocamento descoberto pelos proprios titulos -- sem contar o
        # titulo escrito na pagina do sumario.
        from services import sumario
        self.assertEqual(sumario.sumario_impresso(_livro_com_sumario_impresso(margem=False)),
                         self.ESPERADO)

    def test_numeros_de_secao(self):
        from services import sumario
        mapa = sumario.numeros_de_secao(_livro_com_sumario_impresso())
        self.assertEqual(mapa.get("primeiros passos"), "1.1")
        # aparece com dois numeros (1.3 e 2.3): ambiguo, fica de fora
        self.assertNotIn("leituras complementares", mapa)

    def test_livro_sem_sumario_usa_os_titulos(self):
        from services import sumario
        doc = _livro_sem_sumario()
        self.assertEqual(sumario.sumario_impresso(doc), [])
        itens = sumario.sumario_por_titulos(MotorReflow(doc), pausa=0)
        self.assertEqual([[t, p] for _n, t, p in itens],
                         [[t, n + 1] for n, t in enumerate(_TITULOS_SEM_SUMARIO)])

    def test_sumario_montado_fica_guardado(self):
        from services import sumario
        caminho = os.path.join(tempfile.mkdtemp(prefix="lumina_sumario_"), "livro.pdf")
        _livro_sem_sumario().save(caminho)
        doc = fitz.open(caminho)
        try:
            self.assertTrue(sumario.precisa_titulos(doc))
            itens = sumario.montar_por_titulos(MotorReflow(doc))
            self.assertEqual(sumario.origem(doc), "titulos")
            self.assertFalse(sumario.precisa_titulos(doc))
            self.assertEqual(sumario.obter(doc), itens)
        finally:
            doc.close()

    def test_extracao_quebrada_nao_vira_sumario(self):
        # Versalete partido letra a letra e duas colunas fundidas (livro
        # real): melhor nenhum sumario impresso que um ilegivel.
        from services import sumario
        quebrado = [("F RAMEWORK D", 9), ("C ONFIGURACAO", 12),
                    ("I H , D ! ........ C ONCLUSAO DO C", 23), ("Introducao", 30),
                    ("Camada model", 40)]
        self.assertFalse(sumario._parece_sumario(quebrado, 130))
        self.assertFalse(sumario._entrada_ruim("CAPITULO I INTRODUCAO"))
        self.assertFalse(sumario._entrada_ruim("Apendice A e anexo B"))
        # destaque que nao e secao
        self.assertTrue(sumario._parece_frase("Pronto!"))
        self.assertTrue(sumario._parece_frase("https://exemplo.com/blog/"))
        self.assertFalse(sumario._parece_frase("Mas o que e slug?"))

    def test_sumario_embutido_tem_prioridade(self):
        from services import sumario
        doc = _livro_com_sumario_impresso()
        doc.set_toc([[1, "Capitulo embutido", 3]])
        self.assertEqual(sumario.obter(doc), [[1, "Capitulo embutido", 3]])
        self.assertEqual(sumario.origem(doc), "embutido")


class TestDiversos(unittest.TestCase):

    def test_modo_livre_antigo_vira_rolagem_continua(self):
        from configuracoes import MODO_LIVRE, MODO_VIRADA_PADRAO, normalizar_modo_virada
        self.assertEqual(normalizar_modo_virada("Livre"), MODO_LIVRE)
        self.assertEqual(normalizar_modo_virada("modo-que-nao-existe"), MODO_VIRADA_PADRAO)

    def test_regex_de_citacao_nao_trava(self):
        inicio = time.time()
        _RE_ABNT_PARENTESES.search("(" + "SILVA ; " * 40)
        self.assertLess(time.time() - inicio, 0.5)
        m = _RE_ABNT_PARENTESES.search("(SILVA et al., 2015)")
        self.assertIsNotNone(m)

    def test_exportar_markdown(self):
        md = gerar_markdown({"titulo": "Livro", "autor": "Autora"},
                            [(4, "trecho grifado", "")], [(4, "minha nota")],
                            [(9, "")], [[1, "Capitulo 1", 1], [1, "Capitulo 2", 5]])
        self.assertIn("### Capitulo 2", md)
        self.assertIn("> trecho grifado", md)
        self.assertIn("minha nota", md)
        self.assertIn("Página 10", md)


if __name__ == "__main__":
    unittest.main()
