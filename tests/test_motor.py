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
        # ... e, elevado, volta a ser expoente em vez de "100 m2"
        self.assertTrue(any("100 m² e depois" in b.texto for b in blocos))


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


# As fontes embutidas do PDF nao tem travessao; estas (do sistema) tem.
_FONTE_COM_TRAVESSAO = next((c for c in (
    os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "times.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "/System/Library/Fonts/Supplemental/Times New Roman.ttf") if os.path.exists(c)), None)


def _linhas(pg, linhas, y=100, passo=15, tamanho=11, arquivo=None):
    """Linhas em posicoes exatas: (x, texto). Devolve o y seguinte."""
    for x, texto in linhas:
        if arquivo:
            pg.insert_text((x, y), texto, fontsize=tamanho, fontname="sistema",
                           fontfile=arquivo)
        else:
            pg.insert_text((x, y), texto, fontsize=tamanho, fontname="tiro")
        y += passo
    return y


_CHEIA = "linha cheia de texto corrido que vai de uma margem ate a outra da coluna sem"


class TestParagrafosEHifens(unittest.TestCase):
    """Regras de montagem do paragrafo: recuo, hifen de fim de linha, travessao."""

    def _motor(self, montar, paginas=6):
        doc = fitz.open()
        for n in range(paginas):
            montar(doc.new_page(width=595, height=842), n)
        return MotorReflow(doc)

    def _paragrafos(self, montar, pagina=2):
        return [b.texto for b in self._motor(montar).pagina(pagina).blocos
                if b.tipo == "paragrafo"]

    def test_recuo_da_primeira_linha_abre_paragrafo(self):
        def montar(pg, n):
            y = 100
            for _ in range(4):
                y = _linhas(pg, [(96, "Primeira " + _CHEIA), (72, _CHEIA + " parar e"),
                                 (72, "termina aqui com a largura quase toda ocupada pelo texto.")], y)
        paragrafos = self._paragrafos(montar)
        self.assertEqual(len(paragrafos), 4, paragrafos)

    def test_hifen_de_enclise_e_de_endereco_ficam(self):
        def montar(pg, n):
            _linhas(pg, [
                (72, "Este apendice mostra muitos exemplos e voce pode sempre usá-"),
                (72, "la em seus proprios testes; a pagina original fica no endereco"),
                (72, "http://bit.ly/getting-started-"),
                (72, "with-sql e a quebra comum de silaba continua sendo desfei-"),
                (72, "ta como sempre foi, sem deixar o traco no meio da palavra.")])
        texto = " ".join(self._paragrafos(montar))
        self.assertIn("usá-la", texto)
        self.assertIn("getting-started-with-sql", texto)
        self.assertIn("desfeita", texto)

    @unittest.skipUnless(_FONTE_COM_TRAVESSAO, "sem fonte com travessao")
    def test_travessao_no_meio_da_frase_nao_vira_lista(self):
        def montar(pg, n):
            _linhas(pg, arquivo=_FONTE_COM_TRAVESSAO, linhas=[
                (72, "A primeira mencao conhecida de um quadrado magico desse tipo"),
                (72, "— um quadrado de ordem tres — e de um texto chines muito antigo"),
                (72, "que os historiadores situam por volta do seculo sete antes de Cristo.")])
        blocos = self._motor(montar).pagina(2).blocos
        self.assertFalse(any(b.tipo == "lista" for b in blocos), [(b.tipo, b.texto) for b in blocos])
        self.assertEqual(len([b for b in blocos if b.tipo == "paragrafo"]), 1)

    @unittest.skipUnless(_FONTE_COM_TRAVESSAO, "sem fonte com travessao")
    def test_falas_de_dialogo_sao_paragrafos_e_nao_lista(self):
        def montar(pg, n):
            y = 100
            for _ in range(6):
                y = _linhas(pg, [
                    (96, "— Voce vai mesmo embora amanha cedo? — perguntou ela, sem olhar."),
                    (96, "— Vou. Ja esta tudo arrumado e o carro vem me buscar as seis horas"),
                    (72, "da manha, antes de o sol nascer."),
                    (96, "Ela ficou em silencio por um longo tempo, olhando a chuva cair la fora"),
                    (72, "e pensando em tudo o que ainda queria dizer a ele.")], y,
                    arquivo=_FONTE_COM_TRAVESSAO)
        motor = self._motor(montar)
        self.assertTrue(motor.travessao_dialogo)
        blocos = motor.pagina(2).blocos
        self.assertFalse(any(b.tipo == "lista" for b in blocos), [(b.tipo, b.texto) for b in blocos])
        falas = [b.texto for b in blocos if b.texto.startswith("—")]
        self.assertEqual(len(falas), 12, falas)
        self.assertTrue(any(f.endswith("antes de o sol nascer.") for f in falas), falas)

    def test_cabecalho_colado_respeita_mencao_de_verdade(self):
        motor = MotorReflow(fitz.open())
        motor.recorrentes_corpo = {"Casa do Código"}
        motor._re_cabecalhos = None
        tirar = motor._tirar_cabecalho_colado
        self.assertEqual(tirar("Casa do Código Há a tecla de atalho para abrir."),
                         "Há a tecla de atalho para abrir.")
        self.assertEqual(tirar("Faça tabuadas Casa do Código Nesse momento, o código é este."),
                         "Faça tabuadas Nesse momento, o código é este.")
        self.assertEqual(tirar("no console do Chrome Casa do Código não haverá erro."),
                         "no console do Chrome não haverá erro.")
        for fica in ("Conheça os livros da Casa do Código Editora neste endereço.",
                     "O Casa do Código Futebol Clube completou cem anos.",
                     "Veja outros livros na Casa do Código."):
            self.assertEqual(tirar(fica), fica)

    def test_linha_de_codigo_repetida_nao_e_cabecalho(self):
        from services.reflow import _RE_ASSINATURA_DE_CODIGO as codigo
        for linha in ("var ano = #;", "for(var i = #; i < segredos.length; i = i + #) {",
                      "desenhaquadradoverde(x, #);", "var botaoclicado = function() {"):
            self.assertTrue(codigo.search(linha), linha)
        for cabecalho in ("casa do código", "capítulo #. comece a programar hoje",
                          "e-book gerado especialmente para fulano de tal - fulano#@gma"):
            self.assertFalse(codigo.search(cabecalho), cabecalho)

    def test_tamanho_infinito_do_epub_e_corrigido(self):
        from services.reflow import _consertar
        doc = fitz.open()
        pg = doc.new_page(width=400, height=600)
        dados = _consertar({"width": 4.29e9, "height": 4.29e9, "blocks": []}, pg)
        self.assertEqual((dados["width"], dados["height"]), (400, 600))


def _livro_nativo(montar, paginas=6):
    """Livro de texto nativo; `montar(pg)` desenha a pagina 2 (indice 2)."""
    doc = fitz.open()
    for n in range(paginas):
        pg = doc.new_page(width=595, height=842)
        if n == 2:
            montar(pg)
        else:
            _caixa(pg, 80, FRASE * 8)
    return doc


class TestCapaEmLivroNativo(unittest.TestCase):

    def test_capa_de_livro_nativo_sai_so_como_imagem(self):
        # A capa e uma imagem com letreiro: o OCR lia "COMPETENTE O
        # suncltNTt" e trocava a capa por titulos de lixo.
        rascunho = fitz.open()
        capa = rascunho.new_page(width=595, height=842)
        capa.draw_rect(capa.rect, fill=(0.1, 0.1, 0.4))
        capa.insert_text((60, 300), "HISTORIAS DA", fontsize=48, color=(1, 1, 1))
        capa.insert_text((60, 360), "MATEMATICA", fontsize=48, color=(1, 1, 1))
        capa.insert_text((60, 420), "Da contagem nos dedos a inteligencia artificial",
                         fontsize=20, color=(1, 1, 1))
        foto = capa.get_pixmap(matrix=fitz.Matrix(1.5, 1.5)).tobytes("png")
        doc = fitz.open()
        pg = doc.new_page(width=595, height=842)
        pg.insert_image(pg.rect, stream=foto)
        for _ in range(6):
            _caixa(doc.new_page(width=595, height=842), 80, FRASE * 8)
        motor = MotorReflow(doc)
        self.assertTrue(motor.texto_nativo)
        resultado = motor.pagina(0)
        self.assertTrue(resultado.digitalizada)
        self.assertEqual([b.tipo for b in resultado.blocos], ["imagem"])

    def test_livro_so_de_imagens_nao_e_nativo(self):
        doc = fitz.open()
        for _ in range(6):
            pg = doc.new_page(width=595, height=842)
            pg.insert_image(pg.rect, stream=_png("navy", (600, 850)))
        self.assertFalse(MotorReflow(doc).texto_nativo)


def _texto_com_marca(pg, y, antes, marca, depois, desvio=-4, tamanho_marca=7):
    """`antes` + marca miuda (elevada: desvio < 0; rebaixada: > 0) + `depois`."""
    pg.insert_text((72, y), antes, fontname="tiro", fontsize=11)
    x = 72 + fitz.get_text_length(antes, fontname="tiro", fontsize=11)
    pg.insert_text((x, y + desvio), marca, fontname="tiro", fontsize=tamanho_marca)
    x += fitz.get_text_length(marca, fontname="tiro", fontsize=tamanho_marca)
    pg.insert_text((x, y), depois, fontname="tiro", fontsize=11)


class _DocFalso:
    """So o que a tabela de ligaduras consulta: paginas de texto e metadados."""

    class _Pagina:
        def __init__(self, texto):
            self.texto = texto

        def get_text(self, *_a, **_k):
            return self.texto

    def __init__(self, paginas, metadata=None):
        self.paginas = paginas
        self.metadata = metadata or {}

    def __len__(self):
        return len(self.paginas)

    def load_page(self, numero):
        return self._Pagina(self.paginas[numero])


class TestLigadurasDoEpub(unittest.TestCase):
    """O MuPDF troca ligaduras por um caractere qualquer ao paginar o EPUB."""

    EPUB = ["O paraiso infinito e o problema dos 36 oficiais.\n"
            "Leonardo baseou sua Última ceia numa composicao.\n",
            "O sueco Mittag-Leffler refletiu sobre o infinito.\n"
            "A formula n(n2 + 1)/2 define o fluxo.\n"] + [
            "Mittag-Leffler e o infinito refletido.\n"] * 3

    @classmethod
    def setUpClass(cls):
        import json
        from services import pdf_service
        cls.servico = pdf_service
        # fi -> "\x7f" (titulos) e "Ö"; fl -> "Ø"; ffl -> "Ú" (que tambem e
        # letra de verdade em "Última"); o 2 da formula -> "Ɓ".
        cls.pdf = [p.replace("Leffler", "LeÚer").replace("fi", "Ö").replace("fl", "Ø")
                   .replace("n2", "nƁ") for p in cls.EPUB]
        cls.pdf[0] = cls.pdf[0].replace("inÖnito", "in\x7fnito")
        cls.tabela = pdf_service._descobrir_ligaduras(_DocFalso(cls.EPUB), _DocFalso(cls.pdf))
        cls.doc = _DocFalso(cls.pdf, {
            "producer": pdf_service._PRODUTOR_EPUB,
            "keywords": pdf_service._MARCA_LIGADURAS + json.dumps(cls.tabela)})

    def test_ligadura_que_sai_como_caractere_de_controle(self):
        self.assertEqual(self.tabela.get("\x7f"), "fi")
        self.assertEqual(self.tabela.get("Ö"), "fi")
        self.assertEqual(self.tabela.get("Ɓ"), "2")

    def test_letra_de_verdade_nao_e_trocada_no_comeco_da_palavra(self):
        self.assertNotIn("Ú", self.tabela)
        self.assertEqual(self.tabela.get("meio:Ú"), "ffl")
        for numero, esperado in enumerate(self.EPUB):
            self.assertEqual(self.servico.texto_da_pagina(self.doc, numero), esperado)

    def test_ligadura_no_comeco_do_trecho_usa_o_trecho_anterior(self):
        # o extrator parte a linha na ligadura: "Mittag-Le" | "Úer"
        consertar = self.servico.consertar_texto
        self.assertEqual(consertar(self.doc, "Úer", "Mittag-Le"), "ffler")
        self.assertEqual(consertar(self.doc, "Última", "sua "), "Última")


class TestNotasComAsteriscoEExpoentes(unittest.TestCase):

    def _blocos(self, montar):
        return MotorReflow(_livro_nativo(montar)).pagina(2).blocos

    def test_nota_com_asterisco_em_letra_menor_nao_e_lista(self):
        def montar(pg):
            y = _caixa(pg, 80, FRASE * 3)
            pg.insert_text((72, y + 20), "O trabalho era proibido pela Igreja.* Tambem fica "
                           "explicado o nome da terca.", fontname="tiro", fontsize=11)
            _caixa(pg, y + 40, FRASE * 3)
            pg.insert_text((72, 700), "* Em italiano, os dias uteis sao chamados feriali.\n"
                           "** Ja discutimos essa questao em outro capitulo.\n"
                           "*** Ver a saga dos numeros imaginarios.",
                           fontname="tiro", fontsize=8)
        blocos = self._blocos(montar)
        self.assertFalse(any(b.tipo == "lista" for b in blocos),
                         [(b.tipo, b.texto[:40]) for b in blocos])
        notas = [b.texto for b in blocos if b.tipo == "nota"]
        self.assertEqual(len(notas), 3, notas)
        self.assertTrue(notas[1].startswith("** Ja discutimos"))
        # a chamada "Igreja.*" abre a nota "*"
        com_link = [b for b in blocos if b.notas]
        self.assertEqual(len(com_link), 1)
        inicio, fim, texto = com_link[0].notas[0]
        self.assertEqual(com_link[0].texto[inicio - 7:fim], "Igreja.*")
        self.assertEqual(texto, "Em italiano, os dias uteis sao chamados feriali.")

    def test_nota_com_asterisco_no_corpo_do_texto(self):
        # Mesmo tamanho do texto: e nota porque esta sozinha e a pagina tem
        # a chamada ("traduzida*").
        def montar(pg):
            pg.insert_text((72, 100), "A palavra foi traduzida* de forma livre nesta edicao.",
                           fontname="tiro", fontsize=11)
            _caixa(pg, 120, FRASE * 4)
            pg.insert_text((72, 700), "* Nota do tradutor: no original, a palavra e outra.",
                           fontname="tiro", fontsize=11)
        blocos = self._blocos(montar)
        self.assertEqual([b.tipo for b in blocos if b.texto.startswith("*")], ["nota"])

    def test_lista_com_asterisco_continua_lista(self):
        def montar(pg):
            _caixa(pg, 80, FRASE * 2)
            for i, item in enumerate(("* primeiro item da lista de compras",
                                      "* segundo item da lista de compras",
                                      "* terceiro item da lista de compras")):
                pg.insert_text((72, 200 + i * 30), item, fontname="tiro", fontsize=8)
        blocos = self._blocos(montar)
        self.assertEqual([b.tipo for b in blocos if b.texto.startswith("*")], ["lista"] * 3)

    def test_expoente_e_indice_sem_nota_nao_ficam_colados(self):
        def montar(pg):
            _texto_com_marca(pg, 100, "O teorema diz que a soma a", "2",
                             " e sempre positiva no caso real.")
            _texto_com_marca(pg, 140, "Desta forma temos que f", "3",
                             " = 2 na sequencia de Fibonacci.", desvio=3)
            _texto_com_marca(pg, 180, "Um numero muito grande como 10", "23",
                             " bytes de informacao.")
            _caixa(pg, 220, FRASE * 4)
        texto = " ".join(b.texto for b in self._blocos(montar))
        self.assertIn("soma a² e sempre", texto)
        self.assertIn("que f₃ = 2", texto)
        self.assertIn("como 10²³ bytes", texto)

    def test_chamadas_proximas_sao_todas_achadas(self):
        from services.reflow import _localizar_chamadas
        texto = "a soma f1 x f2 + f2 x f3 da certo"
        chamadas = [(" soma f1", "1", -1), ("oma f1 x f2", "2", -1),
                    (" x f2 + f2", "2", -1), (" + f2 x f3", "3", -1)]
        self.assertEqual([texto[i:f] for i, f, _m, _s in _localizar_chamadas(texto, chamadas)],
                         ["1", "2", "2", "3"])


class TestLegendasEFimDeParagrafo(unittest.TestCase):

    def _blocos(self, montar):
        return MotorReflow(_livro_nativo(montar)).pagina(2).blocos

    def test_legenda_nao_vira_comeco_do_paragrafo_seguinte(self):
        def montar(pg):
            y = _caixa(pg, 80, FRASE * 3)
            _linhas(pg, [(180, "Figura 3.5 - Procurando e abrindo arquivos."),
                         (72, "Depois de abrir o arquivo, " + _CHEIA),
                         (72, _CHEIA + " parar e"),
                         (72, "termina aqui com a largura quase toda ocupada pelo texto.")], y + 30)
        blocos = self._blocos(montar)
        resumo = [(b.tipo, b.texto[:50]) for b in blocos]
        figura = [b for b in blocos if b.texto.startswith("Figura 3.5")]
        self.assertEqual(len(figura), 1, resumo)
        self.assertEqual(figura[0].texto, "Figura 3.5 - Procurando e abrindo arquivos.", resumo)
        self.assertEqual(figura[0].tipo, "legenda", resumo)
        self.assertTrue(any(b.tipo == "paragrafo" and b.texto.startswith("Depois de abrir")
                            for b in blocos), resumo)

    def test_legenda_citada_no_fim_da_linha_continua_no_paragrafo(self):
        # "...conforme ilustra a" | "Figura 2.1 - ..." e a frase continuando.
        def montar(pg):
            _linhas(pg, [(72, _CHEIA + " conforme ilustra a"),
                         (72, "Figura 2.1 - que aparece logo adiante e mostra o resultado final,"),
                         (72, "e o texto corrido segue normalmente depois dela ate acabar aqui.")])
            _caixa(pg, 200, FRASE * 3)
        blocos = self._blocos(montar)
        self.assertTrue(any("ilustra a Figura 2.1" in b.texto for b in blocos),
                        [(b.tipo, b.texto[:60]) for b in blocos])

    def test_legenda_achatada_e_separada_da_frase_seguinte(self):
        from services.reflow import _separar_legenda
        antes, legenda, depois = _separar_legenda(
            "O resultado e previsivel: Figura 1.6: Resultado das nossas mudancas "
            "Repare que o titulo mudou de cor.")
        self.assertEqual(antes, "O resultado e previsivel:")
        self.assertEqual(legenda, "Figura 1.6: Resultado das nossas mudancas")
        self.assertEqual(depois, "Repare que o titulo mudou de cor.")
        # figura apenas citada: nada a separar
        self.assertIsNone(_separar_legenda("Como mostra a Figura 2: Ela tem tres partes."))

    def test_linha_curta_seguida_de_maiuscula_fecha_o_paragrafo(self):
        # Paragrafos sem recuo e sem espaco entre eles: o unico sinal e a
        # ultima linha curta.
        def montar(pg):
            _linhas(pg, [(72, "Comeco " + _CHEIA), (72, _CHEIA + " parar e"),
                         (72, "termina aqui."),
                         (72, "Outro " + _CHEIA), (72, _CHEIA + " parar e"),
                         (72, "acaba neste ponto.")])
        paragrafos = [b.texto for b in self._blocos(montar) if b.tipo == "paragrafo"]
        self.assertEqual(len(paragrafos), 2, paragrafos)
        self.assertTrue(paragrafos[1].startswith("Outro linha cheia"), paragrafos)

    def test_linhas_recuadas_de_um_bloco_continuam_separadas(self):
        # "E por ai que o capitulo comeca." | "Outubro de 2026": duas linhas
        # recuadas depois de um paragrafo que acabou em linha curta.
        def montar(pg):
            _linhas(pg, [(86, "Abre " + _CHEIA), (72, _CHEIA + " parar e"),
                         (72, "por dentro."),
                         (86, "E por ai que o primeiro capitulo comeca."),
                         (86, "Outubro de 2026")])
            _caixa(pg, 300, FRASE * 3)
        textos = [b.texto for b in self._blocos(montar)]
        self.assertIn("E por ai que o primeiro capitulo comeca.", textos)
        self.assertIn("Outubro de 2026", textos)


class TestCodigoEmLetraMenor(unittest.TestCase):
    """Livro convertido: a listagem perdeu a fonte monoespacada e so sobrou
    a letra menor que a do texto."""

    @staticmethod
    def _linhas(*textos):
        return [{"texto": t} for t in textos]

    def test_listagem_e_codigo(self):
        from services.reflow import _linhas_sao_codigo
        self.assertTrue(_linhas_sao_codigo(self._linhas(
            "<script>", "var nome = prompt('Seu nome?');",
            "alert('Ola, ' + nome);", "</script>")))
        # Comentario no meio nao derruba a listagem.
        self.assertTrue(_linhas_sao_codigo(self._linhas(
            "// calcula a idade", "var idade = 2012 - 1987;",
            "document.write(idade);")))

    def test_prosa_em_letra_menor_nao_e_codigo(self):
        from services.reflow import _linhas_sao_codigo
        self.assertFalse(_linhas_sao_codigo(self._linhas(
            "Esta nota explica, em letra menor, por que o exemplo anterior",
            "funciona em qualquer navegador moderno sem nenhuma alteracao.")))
        self.assertFalse(_linhas_sao_codigo(self._linhas("", "   ")))
        # Um ");" sozinho e resto de listagem, nao uma listagem.
        self.assertFalse(_linhas_sao_codigo(self._linhas(");")))

    def test_pedacos_seguidos_viram_um_bloco_com_recuo(self):
        from services.reflow import Bloco, _unir_codigo_em_letra_menor
        antes = Bloco("paragrafo", "Veja o exemplo:")
        a = Bloco("codigo", "function saudar() {")
        a.linhas_menores = [(72.0, "function saudar() {", 8.0)]
        b = Bloco("codigo", "")
        b.linhas_menores = [(82.7, "if (nome) {", 8.0),
                            (93.4, "alert(nome);", 8.0),
                            (82.7, "}", 8.0)]
        c = Bloco("codigo", "}")
        c.linhas_menores = [(72.0, "}", 8.0)]
        depois = Bloco("paragrafo", "E o resultado aparece na tela.")
        saida = _unir_codigo_em_letra_menor([antes, a, b, c, depois])
        self.assertEqual([x.tipo for x in saida], ["paragrafo", "codigo", "paragrafo"])
        self.assertEqual(saida[1].texto.split("\n"), [
            "function saudar() {",
            "  if (nome) {",
            "    alert(nome);",
            "  }",
            "}"])
        # Quem nao e listagem passa intacto.
        self.assertEqual(saida[0].texto, "Veja o exemplo:")
        self.assertEqual(saida[2].texto, "E o resultado aparece na tela.")


class TestTituloPeloCabecalho(unittest.TestCase):
    """O numero da secao ("3.6") ficou sozinho e o titulo, colado no
    paragrafo; o cabecalho corrido das paginas diz onde o titulo acaba."""

    TITULO = "Descubra quantos dias seus amigos ja viveram"

    def _motor(self, cabecalho, pagina_do_cabecalho=1, paginas=6):
        doc = fitz.open()
        for n in range(paginas):
            pg = doc.new_page()
            if n == pagina_do_cabecalho and cabecalho:
                pg.insert_text((72, 40), cabecalho, fontsize=9)
            pg.insert_textbox(fitz.Rect(72, 80, 523, 700), FRASE * 6, fontsize=11)
        motor = MotorReflow(doc)
        motor._pagina_em_estrutura = 0
        return motor

    def test_titulo_sai_do_cabecalho_da_pagina_seguinte(self):
        motor = self._motor("3.6. " + self.TITULO + " Casa do Codigo")
        comeco = self.TITULO + " Agora que sabemos calcular a idade, vamos adiante."
        self.assertEqual(motor._titulo_pelo_cabecalho("3.6", comeco), self.TITULO)

    def test_outra_secao_nao_serve(self):
        motor = self._motor("3.7. " + self.TITULO + " Casa do Codigo")
        comeco = self.TITULO + " Agora que sabemos calcular a idade."
        self.assertEqual(motor._titulo_pelo_cabecalho("3.6", comeco), "")

    def test_paragrafo_que_nao_abre_com_o_titulo(self):
        motor = self._motor("3.6. " + self.TITULO + " Casa do Codigo")
        self.assertEqual(
            motor._titulo_pelo_cabecalho("3.6", "Outro assunto abre este paragrafo."), "")

    def test_cabecalho_longe_demais_e_ignorado(self):
        motor = self._motor("3.6. " + self.TITULO + " Casa do Codigo",
                            pagina_do_cabecalho=5)
        comeco = self.TITULO + " Agora que sabemos calcular a idade."
        self.assertEqual(motor._titulo_pelo_cabecalho("3.6", comeco), "")


class TestEpubQueNaoConverte(unittest.TestCase):
    """EPUB que o MuPDF nao consegue paginar: a falha e lembrada, e a
    conversao (lenta) nao e tentada de novo a cada abertura."""

    def setUp(self):
        from services import pdf_service
        self.servico = pdf_service
        self.caminho = os.path.join(tempfile.mkdtemp(prefix="lumina_epub_"), "livro.epub")
        _epub_minimo(self.caminho)
        self.marca = pdf_service._marca_de_falha(self.caminho)
        self.addCleanup(lambda: os.path.exists(self.marca) and os.remove(self.marca))

    def test_falha_e_lembrada(self):
        self.assertFalse(self.servico._paginacao_ja_falhou(self.caminho))
        self.servico._anotar_falha_de_paginacao(self.caminho)
        self.assertTrue(self.servico._paginacao_ja_falhou(self.caminho))

    def test_preparo_nao_tenta_de_novo(self):
        self.servico._anotar_falha_de_paginacao(self.caminho)
        respostas = []
        self.servico.preparar_epub(self.caminho, respostas.append)
        # Responde na hora, sem lancar o processo de conversao.
        self.assertEqual(respostas, [False])
        self.assertNotIn(self.caminho, self.servico._em_preparo)

    def test_arquivo_trocado_ganha_nova_chance(self):
        self.servico._anotar_falha_de_paginacao(self.caminho)
        futuro = time.time() + 3600
        os.utime(self.caminho, (futuro, futuro))
        # O cache leva a data do arquivo no nome ou a marca ficou mais velha:
        # nos dois casos a falha antiga nao vale para o arquivo novo.
        self.assertFalse(self.servico._paginacao_ja_falhou(self.caminho))
        outra = self.servico._marca_de_falha(self.caminho)
        self.addCleanup(lambda: os.path.exists(outra) and os.remove(outra))


class TestAnaliseGuardada(unittest.TestCase):
    """A analise do livro e feita uma vez e reaproveitada na abertura seguinte."""

    def _livro(self, texto=FRASE):
        caminho = os.path.join(tempfile.mkdtemp(prefix="lumina_analise_"), "livro.pdf")
        doc = fitz.open()
        for _ in range(6):
            pg = doc.new_page()
            pg.insert_textbox(fitz.Rect(72, 80, 523, 700), texto * 6, fontsize=11)
        doc.save(caminho)
        doc.close()
        return caminho

    @staticmethod
    def _estado(motor):
        return {n: v for n, v in vars(motor).items() if n not in ("doc", "_cache")}

    def test_segunda_abertura_nao_analisa_de_novo(self):
        caminho = self._livro()
        primeiro = MotorReflow(fitz.open(caminho))
        chamadas = []
        original = MotorReflow._analisar
        MotorReflow._analisar = lambda self, *a, **k: chamadas.append(1) or original(self, *a, **k)
        try:
            segundo = MotorReflow(fitz.open(caminho))
        finally:
            MotorReflow._analisar = original
        self.assertEqual(chamadas, [], "a analise foi refeita")
        self.assertEqual(self._estado(primeiro), self._estado(segundo))
        self.assertEqual([b.texto for b in primeiro.pagina(1).blocos],
                         [b.texto for b in segundo.pagina(1).blocos])

    def test_arquivo_alterado_e_analisado_de_novo(self):
        caminho = self._livro()
        MotorReflow(fitz.open(caminho))
        futuro = time.time() + 3600
        os.utime(caminho, (futuro, futuro))
        chamadas = []
        original = MotorReflow._analisar
        MotorReflow._analisar = lambda self, *a, **k: chamadas.append(1) or original(self, *a, **k)
        try:
            MotorReflow(fitz.open(caminho))
        finally:
            MotorReflow._analisar = original
        self.assertEqual(chamadas, [1])

    def test_documento_em_memoria_nao_usa_cache(self):
        from services import analise_cache
        doc = fitz.open()
        doc.new_page()
        self.assertIsNone(analise_cache.ler(doc, True))
        self.assertFalse(analise_cache.gravar(doc, True, {"x": 1}))

    def test_tipos_vao_e_voltam(self):
        from collections import Counter
        from services import analise_cache
        estado = {"a": {"x", "y"}, "b": ({"dc": "de"}, 3), "c": Counter({"sql": 2.5}),
                  "d": {(1, 2): "par"}, "e": {(10, 20, 30)}, "f": None, "g": [1, "dois"]}
        ida = analise_cache.codificar(estado)
        import json
        volta = analise_cache.decodificar(json.loads(json.dumps(ida)))
        self.assertEqual(volta, estado)
        self.assertIsInstance(volta["c"], Counter)
        with self.assertRaises(TypeError):
            analise_cache.codificar(object())

    def test_arquivo_corrompido_e_ignorado(self):
        from services import analise_cache
        caminho = self._livro()
        doc = fitz.open(caminho)
        MotorReflow(doc)
        destino = analise_cache._arquivo(doc, MotorReflow.ocr_ativo)
        with open(destino, "w", encoding="utf-8") as arq:
            arq.write("{ isto nao e json")
        self.assertIsNone(analise_cache.ler(doc, MotorReflow.ocr_ativo))
        self.assertTrue(MotorReflow(fitz.open(caminho)).pagina(0).blocos)


def _desenhar_tabela(pg, linhas, x0=72, y0=200, largura_col=150, altura_lin=24, fonte="helv"):
    """Grade com reguas + texto em cada celula, como um PDF de livro tecnico."""
    colunas = len(linhas[0])
    x1 = x0 + largura_col * colunas
    y1 = y0 + altura_lin * len(linhas)
    for i in range(len(linhas) + 1):
        pg.draw_line((x0, y0 + i * altura_lin), (x1, y0 + i * altura_lin), width=0.7)
    for j in range(colunas + 1):
        pg.draw_line((x0 + j * largura_col, y0), (x0 + j * largura_col, y1), width=0.7)
    for i, linha in enumerate(linhas):
        for j, celula in enumerate(linha):
            pg.insert_text((x0 + j * largura_col + 6, y0 + i * altura_lin + 16), celula,
                           fontsize=9, fontname=fonte)
    return y1


class TestTabelas(unittest.TestCase):
    """Tabela com grade sai como recorte da pagina, nao como texto embaralhado."""

    TABELA = [["Operador", "Descricao", "Exemplo"],
              ["AND", "Todas verdadeiras", "x AND y"],
              ["OR", "Alguma verdadeira", "x OR y"],
              ["NOT", "Inverte o valor", "NOT x"]]

    def _livro(self, montar):
        doc = fitz.open()
        for n in range(6):
            pg = doc.new_page()
            pg.insert_textbox(fitz.Rect(72, 72, 523, 180), FRASE * 2, fontsize=11)
            if n == 2:
                montar(pg)
            pg.insert_textbox(fitz.Rect(72, 420, 523, 700), FRASE * 4, fontsize=11)
        return MotorReflow(doc).pagina(2).blocos

    def test_tabela_vira_recorte(self):
        blocos = self._livro(lambda pg: _desenhar_tabela(pg, self.TABELA))
        imagens = [b for b in blocos if b.tipo == "imagem"]
        self.assertEqual(len(imagens), 1, [(b.tipo, b.texto[:30]) for b in blocos])
        self.assertTrue(imagens[0].recolorir)
        texto = " ".join(b.texto for b in blocos if b.texto and b.tipo != "imagem")
        for celula in ("Operador", "Alguma verdadeira", "NOT x"):
            self.assertNotIn(celula, texto)
            # O texto da tabela vai junto do recorte (busca, indice, voz),
            # sem ser exibido: a interface so desenha a imagem.
            self.assertIn(celula, imagens[0].texto)
        self.assertEqual(len(imagens[0].texto.split("\n")), len(self.TABELA))
        # A prosa em volta continua texto.
        self.assertIn("paragrafo de teste", texto)
        tipos = [b.tipo for b in blocos]
        self.assertLess(tipos.index("paragrafo"), tipos.index("imagem"))
        self.assertEqual(tipos[-1], "paragrafo")

    def test_listagem_numerada_com_borda_continua_codigo(self):
        codigo = [["1", "x = 1"], ["2", "y = 2"], ["3", "print(x + y)"], ["4", "print(y)"]]
        blocos = self._livro(lambda pg: _desenhar_tabela(pg, codigo, fonte="cour"))
        self.assertFalse([b for b in blocos if b.tipo == "imagem"],
                         "a caixa de codigo virou imagem")
        self.assertIn("print(x + y)", " ".join(b.texto for b in blocos if b.texto))

    def test_o_que_conta_como_tabela(self):
        from services.reflow import _celulas_formam_tabela
        self.assertTrue(_celulas_formam_tabela(self.TABELA))
        # So o cabecalho coube nesta pagina.
        self.assertTrue(_celulas_formam_tabela([["Operador", "Descricao", "Exemplo"]]))
        self.assertFalse(_celulas_formam_tabela([["Titulo", ""]]))
        # Moldura em volta de um paragrafo: uma coluna so tem conteudo.
        self.assertFalse(_celulas_formam_tabela([["Agora falta migrar.", None], ["", None]]))
        # Numeros de linha + codigo.
        self.assertFalse(_celulas_formam_tabela([["1", "a = 1"], ["2", "b = 2"], ["3", "c"]]))
        # Quase tudo vazio.
        self.assertFalse(_celulas_formam_tabela([["a", "", ""], ["", "", ""], ["", "b", ""]]))
        self.assertFalse(_celulas_formam_tabela([]))


class TestTituloPeloSumarioImpresso(unittest.TestCase):
    """Secao cujo numero ficou sozinho: o sumario impresso diz o titulo."""

    SUMARIO = ("Sumario\n"
               "3.3\nRevise o codigo: calculando o IMC . . . . . . . . .\n38\n"
               "3.4\nTrabalhe com dados capturados: pergunte a altura do usuario\n40\n"
               "3.6\nDescubra quantos dias seus amigos ja viveram\n. . . . . . . .\n43\n"
               "4.3\nRevisando nosso codigo: pontos do campeonato . . . .\n58\n")

    def _motor(self):
        doc = fitz.open()
        for n in range(8):
            pg = doc.new_page()
            if n == 1:
                pg.insert_text((72, 80), self.SUMARIO, fontsize=10)
            else:
                pg.insert_textbox(fitz.Rect(72, 80, 523, 600), FRASE * 5, fontsize=11)
            if n == 4:
                pg.insert_text((72, 700), "4.3", fontsize=11)
        motor = MotorReflow(doc)
        motor._pagina_em_estrutura = 5
        return motor

    def test_le_os_itens_do_sumario(self):
        mapa = self._motor()._titulos_do_sumario()
        self.assertEqual(mapa.get("3.3"), "Revise o codigo: calculando o IMC")
        self.assertEqual(mapa.get("3.4"),
                         "Trabalhe com dados capturados: pergunte a altura do usuario")
        self.assertEqual(mapa.get("3.6"), "Descubra quantos dias seus amigos ja viveram")

    def test_titulo_sai_do_comeco_do_paragrafo(self):
        motor = self._motor()
        comeco = "Revise o codigo: calculando o IMC Vamos escrever nosso codigo."
        self.assertEqual(motor._titulo_pelo_sumario("3.3", comeco),
                         "Revise o codigo: calculando o IMC")
        # Paragrafo que nao abre com o titulo, ou titulo de outra secao.
        self.assertEqual(motor._titulo_pelo_sumario("3.3", "Outro assunto aqui."), "")
        self.assertEqual(motor._titulo_pelo_sumario("9.9", comeco), "")
        # So bate em palavra inteira.
        self.assertEqual(motor._titulo_pelo_sumario(
            "3.3", "Revise o codigo: calculando o IMCorporal e mais"), "")

    def test_no_proprio_sumario_nada_vira_titulo(self):
        motor = self._motor()
        motor._pagina_em_estrutura = 1
        self.assertTrue(motor._no_sumario_impresso())
        self.assertEqual(motor._titulo_pelo_sumario(
            "3.3", "Revise o codigo: calculando o IMC . . . ."), "")

    def test_titulo_que_abre_a_pagina_seguinte_sai_do_paragrafo(self):
        from services.reflow import Bloco
        motor = self._motor()
        blocos = [Bloco("paragrafo", "Revisando nosso codigo: pontos do campeonato Nesse "
                                     "momento, temos um arquivo.")]
        motor._tirar_titulo_da_pagina_anterior(blocos)      # pagina 4 acaba em "4.3"
        self.assertEqual(blocos[0].texto, "Nesse momento, temos um arquivo.")
        # Sem o numero no fim da pagina anterior, o paragrafo fica como esta.
        motor._pagina_em_estrutura = 3
        outro = [Bloco("paragrafo", "Revisando nosso codigo: pontos do campeonato Nesse "
                                    "momento.")]
        motor._tirar_titulo_da_pagina_anterior(outro)
        self.assertTrue(outro[0].texto.startswith("Revisando nosso codigo"))


def _livro_de_prosa(montar, paginas=6, pagina_do_teste=2):
    """Livro de texto corrido; `montar(pg)` desenha a pagina do teste."""
    doc = fitz.open()
    for n in range(paginas):
        pg = doc.new_page()
        if n == pagina_do_teste:
            montar(pg)
        else:
            pg.insert_textbox(fitz.Rect(72, 80, 523, 700), FRASE * 12, fontsize=11,
                              fontname="tiro")
    return doc


class TestVersos(unittest.TestCase):
    """Poema: cada verso fica na sua linha; prosa nunca e picada."""

    VERSOS = ["Joao amava Teresa que amava Raimundo",
              "Que amava Maria que amava Joaquim",
              "Que amava Lili que nao amava ninguem",
              "Joao foi para os Estados Unidos"]

    def _pagina(self, fonte):
        def montar(pg):
            pg.insert_textbox(fitz.Rect(72, 80, 523, 200), FRASE * 3, fontsize=11,
                              fontname="tiro")
            pg.insert_text((110, 240), "\n".join(self.VERSOS), fontsize=11, fontname=fonte)
            pg.insert_textbox(fitz.Rect(72, 330, 523, 460), FRASE * 3, fontsize=11,
                              fontname="tiro")
        return _blocos(_livro_de_prosa(montar), 2)

    def test_versos_em_italico_ficam_um_por_linha(self):
        blocos = self._pagina("tiit")
        versos = [b.texto for b in blocos if b.tipo == "citacao"]
        self.assertEqual(versos, self.VERSOS)
        # A prosa em volta continua inteira.
        prosa = [b for b in blocos if b.tipo == "paragrafo"]
        self.assertEqual(len(prosa), 2)

    def test_linhas_curtas_sem_italico_nao_sao_verso(self):
        blocos = self._pagina("tiro")
        self.assertFalse([b for b in blocos if b.tipo == "citacao"
                          and b.texto in self.VERSOS])

    def test_paragrafo_em_italico_nao_e_verso(self):
        # Citacao longa em italico vai ate a margem direita: e prosa.
        def montar(pg):
            pg.insert_textbox(fitz.Rect(72, 80, 523, 200), FRASE * 3, fontsize=11,
                              fontname="tiro")
            pg.insert_textbox(fitz.Rect(72, 240, 523, 400), FRASE * 3, fontsize=11,
                              fontname="tiit")
        blocos = _blocos(_livro_de_prosa(montar), 2)
        self.assertLessEqual(len([b for b in blocos if b.texto]), 3)


class TestSumarioEBibliografia(unittest.TestCase):
    """Sumario impresso e lista de referencias: uma entrada por linha."""

    ENTRADAS = ["1.1 Instalando o Python . . . . . . . . . . . . . . . . . 3",
                "1.2 Primeiro programa . . . . . . . . . . . . . . . . . . 7",
                "1.3 Variaveis e tipos de dados . . . . . . . . . . . . . 12",
                "1.4 Entrada de dados pelo teclado e uso do console do navegador que vem no",
                "Chrome . . . . . . . . . . . . . . . . . . . . . . . . . 18",
                "1.5 Operadores . . . . . . . . . . . . . . . . . . . . . 22",
                "1.6 Condicoes . . . . . . . . . . . . . . . . . . . . . . 27",
                "1.7 Repeticoes . . . . . . . . . . . . . . . . . . . . . 31"]

    def test_cada_entrada_do_sumario_e_um_paragrafo(self):
        def montar(pg):
            pg.insert_text((72, 80), "Sumario", fontsize=16, fontname="hebo")
            pg.insert_text((72, 120), "\n".join(self.ENTRADAS), fontsize=11, fontname="tiro")
        textos = [b.texto for b in _blocos(_livro_de_prosa(montar), 2) if b.texto]
        entradas = [t for t in textos if t[:1].isdigit()]
        self.assertEqual(len(entradas), 7)
        self.assertTrue(entradas[0].startswith("1.1 Instalando o Python"))
        # A entrada que nao coube numa linha continua inteira.
        quebrada = [t for t in entradas if t.startswith("1.4")][0]
        self.assertIn("que vem no Chrome", quebrada)
        self.assertFalse([t for t in textos if t.startswith("Chrome")])

    def test_forma_de_sumario(self):
        from services.reflow import _forma_de_sumario
        self.assertTrue(_forma_de_sumario(self.ENTRADAS))
        # Prosa: linhas que continuam em minuscula e terminam frase.
        prosa = ["Este e um paragrafo de teste com texto suficiente para",
                 "ocupar a largura inteira da coluna e quebrar em varias",
                 "linhas seguidas. Outra frase vem logo depois desta e",
                 "continua na linha de baixo, como em qualquer livro.",
                 "Mais um paragrafo comeca aqui e segue pela pagina,",
                 "sem nenhuma cara de sumario ou de indice remissivo,",
                 "ate o fim da pagina."]
        self.assertFalse(_forma_de_sumario(prosa))
        self.assertFalse(_forma_de_sumario(self.ENTRADAS[:3]))      # pouca linha

    def test_pagina_de_prosa_nao_e_sumario(self):
        motor = MotorReflow(_livro_de_prosa(lambda pg: None))
        self.assertFalse(motor._pagina_de_sumario(1))

    REFERENCIAS = [
        "ALMEIDA, Joao. Historia da tipografia no Brasil e seus primeiros impressores, com notas",
        "e comentarios de varios autores convidados. Sao Paulo: Editora Teste de Livros, 2019.",
        "BARBOSA, Maria; COSTA, Pedro. O livro e a leitura: ensaios sobre a pagina impressa e o",
        "que veio depois dela nas telas de hoje. Rio de Janeiro: Outra Editora de Livros, 2015.",
        "CARVALHO, Ana. Manual de diagramacao para quem nunca diagramou nada na vida e quer",
        "aprender sem sofrer com os programas. Porto Alegre: Mais Uma Editora do Sul, 2021.",
        "DUARTE, Luis. A arte de compor paginas de livro. Curitiba: Editora do Sul, 2008."]

    def test_cada_referencia_e_um_paragrafo(self):
        def montar(pg):
            pg.insert_text((72, 80), "Referencias", fontsize=16, fontname="hebo")
            pg.insert_text((72, 120), "\n".join(self.REFERENCIAS), fontsize=11,
                           fontname="tiro")
        textos = [b.texto for b in _blocos(_livro_de_prosa(montar), 2) if b.tipo == "paragrafo"]
        self.assertEqual(len(textos), 4)
        self.assertTrue(textos[0].startswith("ALMEIDA, Joao."))
        self.assertTrue(textos[0].endswith("Editora Teste de Livros, 2019."))
        self.assertTrue(textos[3].startswith("DUARTE, Luis."))

    def test_sigla_no_meio_da_prosa_nao_parte_o_paragrafo(self):
        # Uma linha so que comeca com sigla nao faz da pagina uma bibliografia.
        linhas = ["O relatorio foi publicado pela organizacao no ano passado e citado pela",
                  "ONU. A repercussao foi grande em varios paises, e o texto acabou sendo",
                  "traduzido para outras linguas logo em seguida, com apoio de editoras."]

        def montar(pg):
            pg.insert_text((72, 120), "\n".join(linhas), fontsize=11, fontname="tiro")
        textos = [b.texto for b in _blocos(_livro_de_prosa(montar), 2) if b.tipo == "paragrafo"]
        self.assertEqual(len(textos), 1)


class TestTituloDeCapituloNumerado(unittest.TestCase):
    """"1. O texto e a pagina" em letra grande e titulo, nao item de lista."""

    def test_numero_e_ponto_em_letra_grande_e_titulo(self):
        def montar(pg):
            pg.insert_text((72, 110), "1. O texto e a pagina", fontsize=22, fontname="hebo")
            pg.insert_textbox(fitz.Rect(72, 150, 523, 400), FRASE * 5, fontsize=11,
                              fontname="tiro")
        blocos = _blocos(_livro_de_prosa(montar), 2)
        achado = [b for b in blocos if b.texto == "1. O texto e a pagina"]
        self.assertEqual([b.tipo for b in achado], ["titulo"])

    def test_lista_numerada_no_tamanho_do_texto_continua_lista(self):
        itens = ["1. Abra o arquivo no leitor.", "2. Escolha o tamanho da letra.",
                 "3. Leia ate o fim do capitulo."]

        def montar(pg):
            pg.insert_textbox(fitz.Rect(72, 80, 523, 200), FRASE * 3, fontsize=11,
                              fontname="tiro")
            _uma_linha_por_bloco(pg, itens, y=240, passo=30)
        blocos = _blocos(_livro_de_prosa(montar), 2)
        self.assertEqual([b.texto for b in blocos if b.tipo == "lista"], itens)
        self.assertFalse([b for b in blocos if b.tipo == "titulo"])


def _bloco_ocr(linhas, corpo=11.0, y=100.0, passo=16.0):
    """Bloco como `ocr.blocos_da_pagina` entrega: linhas (x1, texto[, razao])."""
    saida = []
    for indice, item in enumerate(linhas):
        x1, texto = item[0], item[1]
        razao = item[2] if len(item) > 2 else 1.0
        topo = y + indice * passo
        saida.append({"bbox": (72.0, topo, float(x1), topo + 12.0),
                      "spans": [{"text": texto, "size": round(corpo * razao, 2),
                                 "flags": 0, "font": "OCR"}]})
    return {"type": 0,
            "bbox": (72.0, y, max(l["bbox"][2] for l in saida), saida[-1]["bbox"][3]),
            "lines": saida}


class TestTitulosDoLivroEscaneado(unittest.TestCase):
    """Livro so de imagem, lido pelo OCR: o sumario impresso diz o que e titulo."""

    SUMARIO = ["Sumario",
               "3.1 Estruturas de dados e sequencias . . . . . 120",
               "3.2 Funcoes . . . . . 140",
               "Semantica da linguagem . . . . . 150",
               "3.3 Arquivos e o sistema operacional . . . . . 160",
               "3.4 Conclusao . . . . . 171",
               "4.1 O ndarray do NumPy . . . . . 180",
               "4.2 Funcoes universais . . . . . 190"]
    PROSA = [(520, "Este capitulo apresentou as ferramentas principais para trabalhar com os dados"),
             (520, "no dia a dia de quem analisa informacoes e precisa conferir cada resultado"),
             (520, "antes de seguir adiante com o restante do trabalho que ainda esta por vir no"),
             (300, "livro, sem pressa nenhuma.")]
    SECAO = [(160, "3.4 Conclusao"),
             (520, "De posse agora dessas ferramentas, podemos seguir para o proximo capitulo do"),
             (520, "livro e continuar aprendendo com exemplos praticos de analise de dados reais"),
             (250, "tirados da internet.")]

    def _paginas(self, corpo):
        return {
            0: [_bloco_ocr([(400, t) for t in self.SUMARIO], corpo)],
            2: [_bloco_ocr(self.PROSA, corpo, y=100),
                _bloco_ocr(self.SECAO, corpo, y=200),
                _bloco_ocr([(210, "Semantica da linguagem")], corpo, y=300),
                _bloco_ocr(self.PROSA, corpo, y=350)],
        }

    def _motor(self, com_sumario=True):
        from unittest import mock
        doc = fitz.open()
        for _n in range(6):
            doc.new_page()

        def reconhecer(pagina, corpo=11.0):
            paginas = self._paginas(corpo)
            if not com_sumario:
                paginas.pop(0)
            return paginas.get(pagina.number, [_bloco_ocr(self.PROSA, corpo)])

        for alvo, troca in (("services.ocr.disponivel", {"return_value": True}),
                            ("services.ocr.blocos_da_pagina", {"side_effect": reconhecer})):
            remendo = mock.patch(alvo, **troca)
            remendo.start()
            self.addCleanup(remendo.stop)
        motor = MotorReflow(doc)
        motor.escaneado_com_texto = True
        motor.invalidar_cache()
        return motor

    def test_le_o_sumario_reconhecido(self):
        numeradas, nomes = self._motor()._sumario_do_escaneado()
        self.assertEqual(numeradas.get("3.4"), "conclusao")
        self.assertEqual(numeradas.get("3.1"), "estruturas de dados e sequencias")
        self.assertIn("semantica da linguagem", nomes)

    def test_titulo_numerado_sai_do_paragrafo(self):
        blocos = self._motor().pagina(2).blocos
        titulos = [(b.texto, b.nivel) for b in blocos if b.tipo == "titulo"]
        self.assertIn(("3.4 Conclusao", 2), titulos)
        depois = blocos[[b.texto for b in blocos].index("3.4 Conclusao") + 1]
        self.assertEqual(depois.tipo, "paragrafo")
        self.assertTrue(depois.texto.startswith("De posse agora dessas ferramentas"))
        self.assertTrue(depois.texto.endswith("tirados da internet."))

    def test_subsecao_sem_numero_vira_titulo_pelo_sumario(self):
        blocos = self._motor().pagina(2).blocos
        self.assertIn("Semantica da linguagem",
                      [b.texto for b in blocos if b.tipo == "titulo"])
        # Sem sumario para confirmar, a linha curta continua texto comum.
        blocos = self._motor(com_sumario=False).pagina(2).blocos
        self.assertNotIn("Semantica da linguagem",
                         [b.texto for b in blocos if b.tipo == "titulo"])

    def test_sumario_reconhecido_fica_uma_entrada_por_linha(self):
        textos = [b.texto for b in self._motor().pagina(0).blocos if b.tipo != "aviso"]
        self.assertEqual(len([t for t in textos if t[:1].isdigit()]), 6)
        self.assertFalse([t for t in textos if "Funcoes" in t and "Arquivos" in t])

    def test_titulo_conhecido_nao_confunde_tabela_nem_frase(self):
        motor = self._motor()
        self.assertTrue(motor._titulo_conhecido("3.4 Conclusao"))
        self.assertTrue(motor._titulo_conhecido("3.4 Conclusão"))        # acento do OCR
        self.assertFalse(motor._titulo_conhecido("3.4 Outro assunto qualquer"))
        self.assertFalse(motor._titulo_conhecido("0.75 d"))
        self.assertFalse(motor._titulo_conhecido("Semantica da linguagem."))

    def test_corpo_pela_prosa_ignora_a_letra_miuda(self):
        from services.reflow import _corpo_pela_prosa
        # Pagina com mais codigo (letra 8) que prosa (letra 10): a referencia
        # e a prosa, e o titulo em 13 continua maior que o corpo.
        codigo = _bloco_ocr([(300, "In [%d]: x = %d" % (n, n)) for n in range(8)], 11.0)
        for linha in codigo["lines"]:
            linha["spans"][0]["size"] = 8.0
        prosa = _bloco_ocr(self.PROSA, 11.0)
        for linha in prosa["lines"]:
            linha["spans"][0]["size"] = 10.0
        titulo = _bloco_ocr([(200, "3.4 Conclusao")], 11.0)
        titulo["lines"][0]["spans"][0]["size"] = 13.0
        _corpo_pela_prosa([codigo, prosa, titulo], 11.0)
        self.assertEqual(prosa["lines"][0]["spans"][0]["size"], 11.0)
        self.assertAlmostEqual(titulo["lines"][0]["spans"][0]["size"], 14.3, places=1)
        self.assertLess(codigo["lines"][0]["spans"][0]["size"], 9.5)

    def test_rotulos_de_eixo_vao_para_o_recorte(self):
        from services.reflow import _absorver_fragmentos
        eixo = [(False, _bloco_ocr([(90, t)], y=100 + 20 * i))
                for i, t in enumerate(["1.0", "0.8", "0.6", "0.4"])]
        frase = (False, _bloco_ocr(self.PROSA, y=300))
        marcas = [m for m, _b in _absorver_fragmentos(eixo + [frase])]
        self.assertEqual(marcas, [True, True, True, True, False])
        # Um numero sozinho e o numero da pagina: continua no texto.
        pagina = (False, _bloco_ocr([(90, "171")], y=700))
        marcas = [m for m, _b in _absorver_fragmentos([frase, pagina])]
        self.assertEqual(marcas, [False, False])
        # Titulo conhecido ao lado de codigo nunca vai para o recorte.
        codigo = (True, _bloco_ocr([(300, "In [3]: x = 1")], y=100))
        titulo = (False, _bloco_ocr([(160, "3.4 Conclusao")], y=130))
        marcas = [m for m, _b in _absorver_fragmentos([codigo, titulo])]
        self.assertEqual(marcas, [True, True])
        marcas = [m for m, _b in _absorver_fragmentos(
            [codigo, titulo], lambda texto: texto == "3.4 Conclusao")]
        self.assertEqual(marcas, [True, False])


# --------------------------------------------------------------------------
# Defeitos achados pelo verificador (tools/verificar_motor.py) na biblioteca.
# --------------------------------------------------------------------------
def _linha_crua(x0, y0, x1, y1, pedacos, fonte="Serif"):
    """Linha como o extrator a entrega: pedacos = [(texto, tamanho)]."""
    spans = [{"text": texto, "size": float(tamanho), "font": fonte, "flags": 0,
              "bbox": (x0, y1 - tamanho, x1, y1)} for texto, tamanho in pedacos]
    return {"bbox": (x0, y0, x1, y1), "dir": (1.0, 0.0), "spans": spans}


def _bloco_cru(linhas):
    return {"type": 0, "lines": linhas,
            "bbox": (min(l["bbox"][0] for l in linhas), min(l["bbox"][1] for l in linhas),
                     max(l["bbox"][2] for l in linhas), max(l["bbox"][3] for l in linhas))}


def _texto_cru(linha):
    return "".join(s["text"] for s in linha["spans"])


def _centrada(pg, y, texto, fonte="tiro", tamanho=11, meio=297.5):
    largura = fitz.get_text_length(texto, fontname=fonte, fontsize=tamanho)
    pg.insert_text((meio - largura / 2, y), texto, fontsize=tamanho, fontname=fonte)


class TestCapitular(unittest.TestCase):
    """A letra grande que abre o capitulo volta ao tamanho do texto."""

    def _achatar(self, pedacos):
        from services.reflow import _achatar_capitular
        linha = _linha_crua(72, 100, 500, 131, pedacos)
        _achatar_capitular({"blocks": [_bloco_cru([linha])]})
        return linha

    def test_primeira_palavra_duplicada_fica_uma_so(self):
        linha = self._achatar([("– H", 31), ("onestamente,– Honestamente, este carro e pequeno", 11)])
        self.assertEqual(_texto_cru(linha), "– Honestamente, este carro e pequeno")
        self.assertEqual({s["size"] for s in linha["spans"]}, {11.0})

    def test_capitular_simples_perde_so_o_tamanho(self):
        linha = self._achatar([("E", 31), ("ra uma vez um carro pequeno demais", 11)])
        self.assertEqual(_texto_cru(linha), "Era uma vez um carro pequeno demais")
        self.assertEqual({s["size"] for s in linha["spans"]}, {11.0})
        # A caixa da linha passa a ser a do texto, nao a da letra gigante.
        self.assertLess(linha["bbox"][3] - linha["bbox"][1], 15)

    def test_titulo_em_letra_grande_nao_e_capitular(self):
        # Palavra inteira em letra grande, ou a linha toda: fica como esta.
        linha = self._achatar([("PARTE", 31), (" um: a viagem comeca aqui", 11)])
        self.assertEqual(linha["spans"][0]["size"], 31.0)
        linha = self._achatar([("O ", 31), ("comeco", 31)])
        self.assertEqual({s["size"] for s in linha["spans"]}, {31.0})

    def test_palavra_repetida_de_proposito_fica(self):
        # Sem capitular nao ha o que tirar ("Mayday Mayday Mayday").
        linha = self._achatar([("Mayday", 11), (" Mayday Mayday, disse o piloto", 11)])
        self.assertEqual(_texto_cru(linha), "Mayday Mayday Mayday, disse o piloto")


class TestTabelaEspremida(unittest.TestCase):
    """Tabela que o conversor espremeu em colunas de uma silaba por linha."""

    @staticmethod
    def _coluna(x0, largura, y, textos):
        linhas = []
        for texto in textos:
            linhas.append(_linha_crua(x0, y, x0 + largura, y + 13, [(texto, 9.9)]))
            y += 14.6
        return linhas, y

    def _tabela(self):
        shy = chr(0xAD)
        a1, fim_a = self._coluna(37, 16, 33, ["jan.", "1957"])
        b1, fim_b = self._coluna(48, 20, 33, ["Frank", "Ro" + shy, "sen" + shy, "blatt"])
        c1, fim_c = self._coluna(59, 18, 33, ["Ca" + shy, "pí" + shy, "tu" + shy, "lo 1"])
        y = max(fim_a, fim_b, fim_c) + 6
        a2, _ = self._coluna(37, 16, y, ["1966"])
        b2, _ = self._coluna(48, 20, y, ["Eli" + shy, "za"])
        c2, _ = self._coluna(59, 18, y, ["Ca" + shy, "pí" + shy, "tu" + shy, "lo 2"])
        # O extrator entrega cada silaba num bloco proprio.
        return [_bloco_cru([l]) for l in a1 + b1 + c1 + a2 + b2 + c2]

    def test_cada_linha_da_tabela_volta_inteira(self):
        from services.reflow import _desespremer_tabela
        saida = _desespremer_tabela(self._tabela(), 11.0)
        textos = [_texto_cru(b["lines"][0]) for b in saida]
        self.assertEqual(textos, ["jan. 1957 — Frank Rosenblatt — Capítulo 1",
                                  "1966 — Eliza — Capítulo 2"])
        self.assertTrue(all(b.get("fileira_de_tabela") for b in saida))

    def test_linhas_da_tabela_nao_emendam_uma_na_outra(self):
        motor = MotorReflow(_livro_de_prosa(lambda pg: None))
        from services.reflow import _desespremer_tabela
        saida = _desespremer_tabela(self._tabela(), 11.0)
        ordenados = [(b["bbox"], ("texto", b)) for b in saida]
        self.assertEqual(len(motor._unir_linhas_soltas(ordenados)), 2)

    def test_colunas_que_nao_se_sobrepoem_ficam_como_estao(self):
        # Lista em duas colunas estreitas, bem separadas: diagramacao normal.
        from services.reflow import _desespremer_tabela
        a, _ = self._coluna(72, 30, 100, ["um", "dois", "tres", "quatro"])
        b, _ = self._coluna(200, 30, 100, ["cinco", "seis", "sete", "oito"])
        blocos = [_bloco_cru([l]) for l in a + b]
        self.assertIs(_desespremer_tabela(blocos, 11.0), blocos)


class TestFraseQueContinua(unittest.TestCase):
    """Paragrafo que o extrator entrega em pedacos nao e cortado no meio."""

    def test_linhas_centradas_sao_um_paragrafo_so(self):
        def montar(pg):
            pg.insert_textbox(fitz.Rect(72, 80, 523, 200), FRASE * 3, fontsize=11,
                              fontname="tiro")
            _centrada(pg, 260, "Para todos os que leram a primeira versao deste livro e")
            _centrada(pg, 275, "mandaram as suas correcoes pelo correio")
            pg.insert_textbox(fitz.Rect(72, 330, 523, 460), FRASE * 3, fontsize=11,
                              fontname="tiro")
        textos = [b.texto for b in _blocos(_livro_de_prosa(montar), 2) if b.texto]
        self.assertIn("Para todos os que leram a primeira versao deste livro e mandaram "
                      "as suas correcoes pelo correio", textos)

    def test_linhas_centradas(self):
        from services.reflow import _linhas_centradas
        self.assertTrue(_linhas_centradas((100, 0, 400, 12), (180, 14, 320, 26)))
        # Mesma margem esquerda (texto comum) ou meios diferentes: nao.
        self.assertFalse(_linhas_centradas((72, 0, 523, 12), (72, 14, 300, 26)))
        self.assertFalse(_linhas_centradas((100, 0, 400, 12), (120, 14, 300, 26)))

    def test_palavra_de_codigo_no_comeco_da_linha_nao_corta_a_frase(self):
        # Como o extrator entrega a linha justificada: a primeira linha do
        # paragrafo (recuada) num bloco, com um espaco solto na margem, e a
        # segunda noutro bloco, em pedacos -- o primeiro em letra de codigo.
        def linha(x0, x1, y, texto, tamanho=11.0, fonte="Times-Roman"):
            return {"bbox": (x0, y, x1, y + 13), "dir": (1.0, 0.0),
                    "spans": [{"text": texto, "size": tamanho, "font": fonte, "flags": 4,
                               "bbox": (x0, y, x1, y + 13)}]}
        motor = MotorReflow(_livro_de_prosa(lambda pg: None))
        motor.pagina(1)
        motor._coluna_pagina = (57.0, 540.0)
        primeira = _bloco_cru([
            linha(57, 60, 350, " "),
            linha(92, 471, 350, "Ja as Class Based Views sao classes que herdam da classe do Django ")])
        segunda = _bloco_cru([
            linha(57, 260, 370, "django.view.generic.base.View", 10.5, "Courier"),
            linha(278, 287, 370, "e "), linha(305, 329, 370, "que "),
            linha(347, 540, 370, "agrupam diversas funcionalidades"),
            linha(57, 400, 390, "em um lugar so, para reaproveitar o codigo.")])
        self.assertTrue(motor._continua(primeira, segunda))
        # Com um respiro entre os dois, o de baixo e outro paragrafo.
        longe = _bloco_cru([
            linha(57, 260, 420, "django.view.generic.base.View", 10.5, "Courier"),
            linha(278, 540, 420, "e que agrupam diversas funcionalidades")])
        self.assertFalse(motor._continua(primeira, longe))

    def test_titulo_longe_do_endereco_nao_emenda_nele(self):
        # O endereco fecha o paragrafo sem ponto; o que vem depois de um
        # respiro, em negrito, e outro bloco -- mesmo comecando em minuscula.
        def montar(pg):
            pg.insert_textbox(fitz.Rect(72, 80, 523, 200), FRASE * 3, fontsize=11,
                              fontname="tiro")
            pg.insert_text((72, 240), "O codigo completo esta publicado em", fontsize=11,
                           fontname="tiro")
            pg.insert_text((72, 255), "https://exemplo.com/usuario/projeto/blob/main/", fontsize=11,
                           fontname="tiro")
            pg.insert_text((72, 300), "ai-memory: a memoria que e sua", fontsize=11,
                           fontname="tibo")
            pg.insert_textbox(fitz.Rect(72, 320, 523, 460), FRASE * 3, fontsize=11,
                              fontname="tiro")
        textos = [b.texto for b in _blocos(_livro_de_prosa(montar), 2) if b.texto]
        self.assertFalse([t for t in textos if "blob/main/" in t and "memoria" in t], textos)
        self.assertTrue([t for t in textos if t.startswith("ai-memory: a memoria")], textos)


class TestCodigoPeloConteudo(unittest.TestCase):
    """Livro convertido que perdeu a fonte do codigo: quem decide e o texto."""

    def test_doctype_e_codigo(self):
        from services.reflow import _RE_PREFIXO_CODIGO, _parece_linha_de_codigo
        self.assertTrue(_RE_PREFIXO_CODIGO.match("<!DOCTYPE html>"))
        self.assertTrue(_parece_linha_de_codigo('<!DOCTYPE html>'))
        self.assertTrue(_RE_PREFIXO_CODIGO.match("<!-- comentario -->"))

    def test_comando_no_comeco_do_paragrafo(self):
        from services.reflow import _separar_codigo_do_texto
        self.assertEqual(
            _separar_codigo_do_texto("alert(nome); Agora o programa mostra o nome na tela."),
            ("alert(nome);", "Agora o programa mostra o nome na tela."))
        self.assertEqual(_separar_codigo_do_texto("console.log(segredos.length);"),
                         ("console.log(segredos.length);", ""))
        self.assertIsNone(_separar_codigo_do_texto("Depois disso, vamos mostrar a idade."))

    def test_codigo_grudado_no_fim_da_frase(self):
        from services.reflow import _separar_codigo_no_fim
        self.assertEqual(
            _separar_codigo_no_fim("E mais comum declararmos funcoes dessa forma: "
                                   "function pulaLinha() {"),
            ("E mais comum declararmos funcoes dessa forma:", "function pulaLinha() {", ""))
        self.assertEqual(
            _separar_codigo_no_fim("Faca o teste em vez de: var imc = calculaIMC(altura, peso); "
                                   "Voce pode fazer de outro jeito."),
            ("Faca o teste em vez de:", "var imc = calculaIMC(altura, peso);",
             "Voce pode fazer de outro jeito."))
        # Nao termina como codigo: continua prosa.
        self.assertIsNone(_separar_codigo_no_fim("Use assim: import os"))
        self.assertIsNone(_separar_codigo_no_fim(
            "Ele disse: se voce quiser, pode vir amanha cedo."))

    def test_resto_da_listagem_volta_para_a_caixa(self):
        from services.reflow import _continua_codigo
        self.assertTrue(_continua_codigo('document.write("', '"); }'))
        self.assertTrue(_continua_codigo('imagem.src = "http://exemplo.com/imagens/"',
                                         '+ "fotos/retrato.jpg";'))
        self.assertFalse(_continua_codigo("var x = 1;", "Depois seguimos com o texto."))

    def test_chave_e_ponto_e_virgula_ficam_na_mesma_linha(self):
        from services.reflow import _formatar_codigo
        self.assertEqual(
            _formatar_codigo("var desenha = function() { limpa(); alvo = sorteia(600); };"),
            "var desenha = function() {\n    limpa();\n    alvo = sorteia(600);\n};")
        self.assertEqual(_formatar_codigo("botao.onclick(function() { limpa(); });"),
                         "botao.onclick(function() {\n    limpa();\n});")

    def test_hifen_invisivel_nao_sobra_na_listagem(self):
        # O paginador partiu a linha comprida da listagem com um hifen
        # condicional (U+00AD): a palavra volta inteira e o hifen some.
        fonte = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "cour.ttf")
        if not os.path.exists(fonte):
            self.skipTest("sem fonte monoespacada do sistema")

        def montar(pg):
            pg.insert_textbox(fitz.Rect(72, 80, 523, 200), FRASE * 3, fontsize=11,
                              fontname="tiro")
            pg.insert_text((72, 240), "Arquivos_pequenos_e_separados_por_respon" + chr(0xAD)
                           + "\nsabilidade.\nNomes_unicos.", fontsize=10, fontname="mono",
                           fontfile=fonte)
            pg.insert_textbox(fitz.Rect(72, 330, 523, 460), FRASE * 3, fontsize=11,
                              fontname="tiro")
        codigo = [b.texto for b in _blocos(_livro_de_prosa(montar), 2) if b.tipo == "codigo"]
        self.assertEqual(codigo, ["Arquivos_pequenos_e_separados_por_responsabilidade.\n"
                                  "Nomes_unicos."])

    def test_numero_de_pagina_em_romano(self):
        from services.reflow import _RE_PAGINA_ROMANA
        for texto in ("iii", "vii", "xiv", " ix "):
            self.assertTrue(_RE_PAGINA_ROMANA.match(texto), texto)
        for texto in ("i", "mil", "vivi", "civil", "VII", "vi."):
            self.assertFalse(_RE_PAGINA_ROMANA.match(texto), texto)

    def test_abertura_de_capitulo_numa_linha_so(self):
        from services.reflow import _RE_CAPITULO_COM_NOME
        achado = _RE_CAPITULO_COM_NOME.match("Capítulo 1 Comece a programar hoje")
        self.assertEqual(achado.groups(), ("Capítulo 1", "Comece a programar hoje"))
        # Frase que so comeca assim nao e abertura de capitulo.
        self.assertIsNone(_RE_CAPITULO_COM_NOME.match(
            "Capítulo 1 mostra como instalar o programa."))
        self.assertIsNone(_RE_CAPITULO_COM_NOME.match(
            "Capítulo 1 mostra como instalar o programa"))


def _livro_convertido(montar, paginas=8, cabecalho="Capitulo 5. Como repetir tarefas do programa?"):
    """Livro convertido de EPUB: tudo em negrito, cabecalho corrido no meio
    do texto. `montar(pg, n)` devolve True quando ja desenhou a pagina."""
    doc = fitz.open()
    for n in range(paginas):
        pg = doc.new_page()
        if montar(pg, n):
            continue
        pg.insert_textbox(fitz.Rect(72, 60, 523, 300), FRASE * 4, fontsize=11, fontname="tibo")
        pg.insert_text((72, 330), cabecalho, fontsize=11, fontname="tibo")
        pg.insert_textbox(fitz.Rect(72, 350, 523, 700), FRASE * 5, fontsize=11, fontname="tibo")
    return doc


class TestCabecalhoDeCapituloColado(unittest.TestCase):
    """ "Capitulo 5. Como repetir tarefas do programa?" no meio do texto de
    cada pagina: sai o cabecalho, fica o que veio colado nele."""

    CABECALHO = "Capitulo 5. Como repetir tarefas do programa?"

    def _pagina(self, linhas):
        def montar(pg, n):
            if n != 3:
                return False
            pg.insert_textbox(fitz.Rect(72, 60, 523, 300), FRASE * 4, fontsize=11,
                              fontname="tibo")
            y = 330
            for linha in linhas:
                pg.insert_text((72, y), linha, fontsize=11, fontname="tibo")
                y += 24
            pg.insert_textbox(fitz.Rect(72, y + 10, 523, 700), FRASE * 4, fontsize=11,
                              fontname="tibo")
            return True
        motor = MotorReflow(_livro_convertido(montar))
        self.assertTrue(motor.corpo_negrito)
        return [b for b in motor.pagina(3).blocos if b.texto]

    def test_cabecalho_sozinho_some(self):
        blocos = self._pagina([self.CABECALHO])
        self.assertFalse([b.texto for b in blocos if "Como repetir tarefas" in b.texto])

    def test_legenda_colada_no_cabecalho_fica(self):
        blocos = self._pagina([self.CABECALHO + " Figura 5.3: Um laco dentro do outro"])
        textos = [b.texto for b in blocos]
        self.assertFalse([t for t in textos if "Como repetir tarefas" in t], textos)
        self.assertIn("Figura 5.3: Um laco dentro do outro", textos)

    def test_frase_colada_no_cabecalho_fica(self):
        blocos = self._pagina([self.CABECALHO + " Entao, mostramos o resultado na tela "
                               "do navegador."])
        textos = [b.texto for b in blocos]
        self.assertFalse([t for t in textos if "Como repetir tarefas" in t], textos)
        self.assertTrue([t for t in textos if t.startswith("Entao, mostramos o resultado")],
                        textos)

    def test_codigo_logo_depois_do_cabecalho_fica(self):
        blocos = self._pagina([self.CABECALHO, "var media = somaDeIdades / totalDeFamiliares;",
                               'alert("A media e: " + media);'])
        textos = " ".join(b.texto for b in blocos)
        self.assertNotIn("Como repetir tarefas", textos)
        self.assertIn("var media = somaDeIdades / totalDeFamiliares;", textos)
        self.assertIn('alert("A media e: " + media);', textos)

    def test_abertura_de_capitulo_vira_titulo(self):
        blocos = self._pagina(["Capitulo 6 Comece a desenhar hoje"])
        self.assertIn(("titulo", "Capitulo 6: Comece a desenhar hoje"),
                      [(b.tipo, b.texto) for b in blocos])

    def test_quebra_de_pagina_do_livro_original_e_costurada(self):
        from services.reflow import Bloco
        motor = MotorReflow(_livro_de_prosa(lambda pg: None))
        saida = motor._costurar_quebra_de_pagina_original([
            Bloco("paragrafo", "Se o usuario errar, o programa emitira uma men-"),
            Bloco("paragrafo", "sagem de erro na tela.")])
        self.assertEqual([b.texto for b in saida],
                         ["Se o usuario errar, o programa emitira uma mensagem de erro na tela."])
        # O numero no fim so sai com a prova da numeracao impressa: as
        # paginas vizinhas trazem 78 e 80, e o 79 cai no buraco.
        motor._numeracao_original = [(n, 70 + n) for n in range(12) if n != 9]
        motor._pagina_em_estrutura = 9
        saida = motor._costurar_quebra_de_pagina_original([
            Bloco("paragrafo", "Depois disso o programa pede uma nova idade 79"),
            Bloco("paragrafo", "para o usuario e repete a conta.")])
        self.assertEqual([b.texto for b in saida],
                         ["Depois disso o programa pede uma nova idade para o usuario e "
                          "repete a conta."])
        # Numero que nao e o da pagina fica: os paragrafos se juntam inteiros.
        saida = motor._costurar_quebra_de_pagina_original([
            Bloco("paragrafo", "Quando comecou a programar, ele tinha 20"),
            Bloco("paragrafo", "anos de idade e nenhum computador.")])
        self.assertEqual([b.texto for b in saida],
                         ["Quando comecou a programar, ele tinha 20 anos de idade e nenhum "
                          "computador."])
        # Sem numeracao provada no livro, nem o 79 sai.
        motor._numeracao_original = []
        saida = motor._costurar_quebra_de_pagina_original([
            Bloco("paragrafo", "Depois disso o programa pede uma nova idade 79"),
            Bloco("paragrafo", "para o usuario e repete a conta.")])
        self.assertEqual([b.texto for b in saida],
                         ["Depois disso o programa pede uma nova idade 79 para o usuario e "
                          "repete a conta."])
        # Paragrafo novo (Maiuscula) ou frase terminada: nada muda.
        blocos = [Bloco("paragrafo", "O resultado da conta foi 79"),
                  Bloco("paragrafo", "Depois disso o programa termina.")]
        self.assertEqual(len(motor._costurar_quebra_de_pagina_original(blocos)), 2)
        blocos = [Bloco("paragrafo", "O programa terminou."),
                  Bloco("paragrafo", "e nada mais aconteceu.")]
        self.assertEqual(len(motor._costurar_quebra_de_pagina_original(blocos)), 2)


class TestProvaAntesDeApagar(unittest.TestCase):
    """Regra que APAGA texto do livro so age com prova de que nao e texto."""

    def test_numeracao_impressa_cresce_com_as_paginas(self):
        from services.reflow import _numeracao_impressa
        soltos = [(n, n - 9) for n in range(11, 40)]
        # Numeros que nao sao de pagina (um "300" de exemplo, um "2" de lista).
        soltos += [(20, 300), (31, 2)]
        cadeia = _numeracao_impressa(soltos)
        self.assertEqual(len(cadeia), 29)
        self.assertNotIn((20, 300), cadeia)
        self.assertNotIn((31, 2), cadeia)
        # Poucos numeros, ou numeros sem ordem: nao ha prova.
        self.assertEqual(_numeracao_impressa([(1, 5), (2, 6), (3, 7)]), [])
        desordem = [(n, (n * 37) % 23) for n in range(30)]
        self.assertEqual(_numeracao_impressa(desordem), [])
        # Pagina de sumario (varios numeros soltos) nao entra na conta.
        sumario = [(3, v) for v in (2, 5, 7, 9, 11, 12, 13, 16, 17)]
        self.assertFalse([par for par in _numeracao_impressa(soltos + sumario)
                          if par[0] == 3])

    def test_numero_de_pagina_antiga_exige_vizinhas(self):
        motor = MotorReflow(_livro_de_prosa(lambda pg: None))
        motor._numeracao_original = [(n, 70 + n) for n in range(12) if n != 9]
        self.assertTrue(motor._numero_de_pagina_antiga(79, pagina=9))
        self.assertFalse(motor._numero_de_pagina_antiga(20, pagina=9))
        self.assertFalse(motor._numero_de_pagina_antiga(81, pagina=9))
        # Longe de qualquer pagina numerada nao ha como saber.
        motor._numeracao_original = [(n, 70 + n) for n in range(8)] + [(40, 110)]
        self.assertFalse(motor._numero_de_pagina_antiga(95, pagina=25))

    def test_numero_romano_so_com_sequencia(self):
        from services.reflow import _numeracao_impressa, _valor_romano
        self.assertEqual([_valor_romano(t) for t in ("iii", "iv", "vi", "ix", "xiv")],
                         [3, 4, 6, 9, 14])
        # "iii", "vi", "vii" em paginas seguidas: numeracao pre-textual.
        self.assertEqual(len(_numeracao_impressa([(2, 3), (8, 6), (10, 7)], minimo=3)), 3)
        # Um "vi" sozinho no livro ("eu vi") nao prova nada.
        self.assertEqual(_numeracao_impressa([(40, 6)], minimo=3), [])

    def test_vi_no_meio_do_livro_fica(self):
        # Mesmo num livro convertido, a linha "vi" fora das paginas provadas
        # e texto: o motor so a tira onde `_paginas_com_romano` aponta.
        motor = MotorReflow(_livro_de_prosa(lambda pg: None))
        self.assertEqual(motor._paginas_com_romano, set())

    def test_cabecalho_de_capitulo_exige_repeticao(self):
        # A mesma frase em so duas paginas do livro nao e cabecalho corrido:
        # fica no texto.
        frase = "Capitulo 5. Como repetir tarefas do programa?"

        def montar(pg, n):
            pg.insert_textbox(fitz.Rect(72, 60, 523, 300), FRASE * 4, fontsize=11,
                              fontname="tibo")
            if n in (3, 5):
                pg.insert_text((72, 330), frase + " Entao, mostramos o resultado na tela.",
                               fontsize=11, fontname="tibo")
            pg.insert_textbox(fitz.Rect(72, 350, 523, 700), FRASE * 5, fontsize=11,
                              fontname="tibo")
            return True
        motor = MotorReflow(_livro_convertido(montar))
        textos = [b.texto for b in motor.pagina(3).blocos if b.texto]
        self.assertTrue([t for t in textos if "Como repetir tarefas do programa?" in t], textos)


class TestFigurasETabelasSemGrade(unittest.TestCase):

    def test_figura_do_alto_da_pagina_vai_para_a_legenda(self):
        from services.reflow import Bloco, _levar_figuras_as_legendas
        figura = Bloco("imagem", imagem=b"x")
        blocos = [figura, Bloco("paragrafo", "Abra o Notepad e crie o arquivo."),
                  Bloco("legenda", "Figura 1.4: Notepad criando o arquivo"),
                  Bloco("paragrafo", "Depois salve o arquivo.")]
        saida = _levar_figuras_as_legendas(blocos)
        self.assertEqual([b.tipo for b in saida], ["paragrafo", "imagem", "legenda", "paragrafo"])
        self.assertIs(saida[1], figura)

    def test_figura_so_muda_de_lugar_quando_a_conta_fecha(self):
        from services.reflow import Bloco, _levar_figuras_as_legendas
        # Duas figuras soltas para uma legenda: nao da para saber de quem e.
        blocos = [Bloco("imagem", imagem=b"x"), Bloco("paragrafo", "Texto."),
                  Bloco("imagem", imagem=b"y"), Bloco("paragrafo", "Mais texto."),
                  Bloco("legenda", "Figura 1.4: Notepad"), Bloco("paragrafo", "Fim.")]
        self.assertIs(_levar_figuras_as_legendas(blocos), blocos)
        # Figura DEPOIS da legenda: e de outra coisa.
        blocos = [Bloco("legenda", "Figura 1.4: Notepad"), Bloco("paragrafo", "Texto."),
                  Bloco("imagem", imagem=b"x")]
        self.assertIs(_levar_figuras_as_legendas(blocos), blocos)
        # Figura que ja esta ao lado da legenda fica onde esta.
        blocos = [Bloco("paragrafo", "Texto."), Bloco("imagem", imagem=b"x"),
                  Bloco("legenda", "Figura 1.4: Notepad")]
        self.assertIs(_levar_figuras_as_legendas(blocos), blocos)

    LINHAS = [("==", "Igual. Retorna verdadeiro se os dois valores forem iguais"),
              ("!=", "Diferente. Retorna verdadeiro se forem diferentes"),
              (">=", "Maior ou igual. Compara os dois numeros")]

    def _pagina(self, legenda, tamanho=8):
        def montar(pg):
            pg.insert_textbox(fitz.Rect(72, 80, 523, 200), FRASE * 3, fontsize=11,
                              fontname="tiro")
            if legenda:
                pg.insert_text((72, 240), legenda, fontsize=11, fontname="tiro")
            y = 260
            for simbolo, significado in self.LINHAS:
                pg.insert_text((80, y), simbolo, fontsize=tamanho, fontname="tiro")
                pg.insert_text((200, y), significado, fontsize=tamanho, fontname="tiro")
                y += 14
            pg.insert_textbox(fitz.Rect(72, 330, 523, 460), FRASE * 3, fontsize=11,
                              fontname="tiro")
        return _blocos(_livro_de_prosa(montar), 2)

    def test_tabela_sem_grade_vira_recorte(self):
        blocos = self._pagina("Tabela 3.1 - Operadores relacionais")
        self.assertFalse([b.texto for b in blocos if b.tipo != "imagem" and b.texto
                          and "Retorna verdadeiro" in b.texto])
        tipos = [b.tipo for b in blocos]
        legenda = [b.texto for b in blocos].index("Tabela 3.1 - Operadores relacionais")
        self.assertEqual(tipos[legenda + 1], "imagem")
        # O texto vai junto do recorte, uma linha da tabela por linha.
        self.assertEqual(blocos[legenda + 1].texto.split("\n")[0],
                         "== | Igual. Retorna verdadeiro se os dois valores forem iguais")

    def test_sem_legenda_ou_no_tamanho_do_texto_continua_texto(self):
        for blocos in (self._pagina(""), self._pagina("Tabela 3.1 - Operadores relacionais", 11)):
            self.assertTrue([b.texto for b in blocos
                             if b.texto and "Retorna verdadeiro" in b.texto])


def _linha_reconhecida(x0, x1, y, texto, tamanho=11.0):
    return {"bbox": (float(x0), float(y), float(x1), float(y) + 16.0),
            "spans": [{"text": texto, "size": tamanho, "flags": 0, "font": "OCR"}]}


class TestTabelaDoLivroEscaneado(unittest.TestCase):
    """Tabela sem reguas, lida pelo OCR: volta como recorte da pagina."""

    COLUNA = (56.0, 539.0)

    def _blocos(self, legenda="Tabela 5.2 — Alguns metodos e propriedades de Index",
                x_legenda=108, x_metodo=74):
        prosa = _bloco_cru([
            _linha_reconhecida(56, 539, 520, "Cada Index tem uma serie de metodos e propriedades"),
            _linha_reconhecida(56, 446, 546, "uteis, sintetizados na tabela a seguir."),
            _linha_reconhecida(x_legenda, 489, 580, legenda),
            _linha_reconhecida(x_metodo + 27, x_metodo + 65, 606, "Metodo")])
        celulas = [
            _bloco_cru([_linha_reconhecida(330, 375, 606, "Descricao"),
                        _linha_reconhecida(184, 522, 632, "Concatena com objetos Index adicionais, ge-")]),
            _bloco_cru([_linha_reconhecida(x_metodo, x_metodo + 43, 633, "append")]),
            _bloco_cru([_linha_reconhecida(183, 336, 650, "rando um novo Index"),
                        _linha_reconhecida(184, 522, 676, "Calcula a diferenca entre conjuntos")]),
            _bloco_cru([_linha_reconhecida(x_metodo, x_metodo + 73, 677, "difference")])]
        depois = _bloco_cru([
            _linha_reconhecida(56, 539, 720, "Depois da tabela o texto volta a margem da pagina e"),
            _linha_reconhecida(56, 300, 746, "continua normalmente.")])
        return [prosa] + celulas + [depois]

    def test_celulas_saem_do_texto_e_a_legenda_fica(self):
        from services.reflow import _tabelas_do_ocr
        saida = _tabelas_do_ocr(self._blocos(), self.COLUNA, 11.0)
        textos = [_texto_cru(l) for b in saida for l in b["lines"]]
        self.assertEqual(textos, [
            "Cada Index tem uma serie de metodos e propriedades",
            "uteis, sintetizados na tabela a seguir.",
            "Tabela 5.2 — Alguns metodos e propriedades de Index",
            "Depois da tabela o texto volta a margem da pagina e",
            "continua normalmente."])
        recortes = [b for b in saida if b.get("recorte_de_tabela")]
        self.assertEqual(len(recortes), 1)
        # O recorte vem logo depois da legenda e cobre a tabela inteira.
        self.assertEqual(saida.index(recortes[0]), 1)
        self.assertIn("append | Concatena com objetos Index adicionais, ge-",
                      recortes[0]["texto_da_tabela"])
        self.assertLessEqual(recortes[0]["bbox"][1], 606)
        self.assertGreaterEqual(recortes[0]["bbox"][3], 692)
        self.assertLess(recortes[0]["bbox"][3], 720)

    def test_legenda_como_o_ocr_entrega(self):
        from services.reflow import _tabelas_do_ocr
        for legenda in ("Tabela A. 1 Funcoes para concatenacao de arrays",
                        "Tabela B2 — Comandos do depurador", "Tabela B.I — Comandos do IPython"):
            saida = _tabelas_do_ocr(self._blocos(legenda), self.COLUNA, 11.0)
            self.assertEqual(len([b for b in saida if b.get("recorte_de_tabela")]), 1, legenda)

    def test_frase_que_cita_a_tabela_nao_e_legenda(self):
        from services.reflow import _tabelas_do_ocr
        # Na margem do texto, "Tabela 5.2 ..." e o comeco de uma frase.
        blocos = self._blocos("Tabela 5.2 Apresenta os metodos mais usados", x_legenda=56)
        self.assertIs(_tabelas_do_ocr(blocos, self.COLUNA, 11.0), blocos)

    def test_texto_na_margem_depois_da_legenda_nao_e_tabela(self):
        from services.reflow import _tabelas_do_ocr
        # "Tabela" cuja primeira coluna encosta na margem: sem prova, fica texto.
        blocos = self._blocos(x_metodo=56)
        saida = _tabelas_do_ocr(blocos, self.COLUNA, 11.0)
        self.assertFalse([b for b in saida if b.get("recorte_de_tabela")
                          and b["bbox"][3] > 660])


class TestEmendasDoLivroEscaneado(unittest.TestCase):
    """Blocos do OCR que voltam a ser um paragrafo, e o titulo que nao volta."""

    CHEIA = [(520, "Tenha em mente que a funcao devolve um gerador, que sera discutido com mais"),
             (520, "detalhes posteriormente no livro, portanto ele nao cria a sequencia invertida"),
             (520, "antes do tempo, como seria de esperar de qualquer outra funcao da linguagem")]

    def _blocos(self, blocos_da_pagina):
        from unittest import mock
        doc = fitz.open()
        for _n in range(6):
            doc.new_page()

        def reconhecer(pagina, corpo=11.0):
            if pagina.number == 2:
                return blocos_da_pagina
            return [_bloco_ocr(self.CHEIA + [(300, "e de todas as outras.")], corpo)]

        for alvo, troca in (("services.ocr.disponivel", {"return_value": True}),
                            ("services.ocr.blocos_da_pagina", {"side_effect": reconhecer})):
            remendo = mock.patch(alvo, **troca)
            remendo.start()
            self.addCleanup(remendo.stop)
        motor = MotorReflow(doc)
        motor.escaneado_com_texto = True
        motor.invalidar_cache()
        return [b for b in motor.pagina(2).blocos if b.tipo != "aviso"]

    def test_palavra_partida_entre_dois_blocos_volta_inteira(self):
        blocos = self._blocos([
            _bloco_ocr(self.CHEIA + [(520, "e por isso a sequencia so existe quando e materi-")],
                       y=100),
            _bloco_ocr([(400, "alizada (por exemplo, com list ou com um laco for).")], y=170)])
        textos = [b.texto for b in blocos]
        self.assertEqual(len(textos), 1, textos)
        self.assertIn("so existe quando e materializada (por exemplo", textos[0])

    def test_titulo_que_e_o_termo_nao_emenda_no_paragrafo(self):
        prosa = [(520, "dict provavelmente e a estrutura de dados embutida mais importante de"),
                 (520, "Python. Um nome mais comum para ele e hash map ou array associativo, e"),
                 (300, "consiste em pares chave-valor.")]
        blocos = self._blocos([
            _bloco_ocr(self.CHEIA + [(300, "e de todas as outras.")], y=100),
            _bloco_ocr([(96, "dict")], y=190),
            _bloco_ocr(prosa, y=215)])
        self.assertIn(("titulo", "dict"), [(b.tipo, b.texto) for b in blocos])
        self.assertTrue([b for b in blocos if b.tipo == "paragrafo"
                         and b.texto.startswith("dict provavelmente e a estrutura")])

    def test_titulo_gigante_de_varias_linhas(self):
        motor = MotorReflow(_livro_de_prosa(lambda pg: None))
        motor.tamanho_corpo = 14.6
        palavras = ["DOCUMENTACAO", "DOS PROTOTIPOS", "E A IMPORTANCIA", "DA REVISAO",
                    "DA DOCUMENTACAO"]
        linhas = [{"texto": p, "tamanho": 41.0, "fonte": "Arial", "y0": 86.0 + 42 * i}
                  for i, p in enumerate(palavras)]
        bloco = motor._classificar_ocr(linhas, " ".join(palavras), [], False)
        self.assertEqual((bloco.tipo, bloco.nivel), ("titulo", 1))
        # Cinco linhas no tamanho do texto continuam paragrafo.
        for linha in linhas:
            linha["tamanho"] = 14.6
        bloco = motor._classificar_ocr(linhas, " ".join(palavras) + " e mais texto corrido "
                                       "que segue pela pagina ate completar o paragrafo inteiro "
                                       "sem ter cara de titulo", [], False)
        self.assertEqual(bloco.tipo, "paragrafo")


class TestVerificadorDoMotor(unittest.TestCase):
    """tools/verificar_motor.py: o que acusa e o que deixa passar."""

    @staticmethod
    def _achados(paginas, render=""):
        from tools import verificar_motor
        return [(d, p) for d, p, _t in verificar_motor.suspeitas_do_livro(paginas, render)]

    def test_hifen_invisivel_sobrando(self):
        texto = "git com" + chr(0xAD) + "mit -m mensagem"
        self.assertIn(("hifen_invisivel", 0), self._achados({"0": [["codigo", 0, texto]]}))
        self.assertIn(("hifen_invisivel", 0), self._achados({"0": [["paragrafo", 0, texto + "."]]}))
        self.assertNotIn(("hifen_invisivel", 0),
                         self._achados({"0": [["codigo", 0, "git commit -m mensagem"]]}))

    def test_legenda_no_alto_da_pagina_com_a_figura_na_anterior(self):
        frase = ["paragrafo", 0, "Um paragrafo qualquer, com uma frase inteira."]
        legenda = ["legenda", 0, "Figura 2.1: O console do navegador"]
        paginas = {"0": [frase, ["imagem", 0, ""]], "1": [legenda, frase]}
        self.assertNotIn(("legenda_orfa", 1), self._achados(paginas))
        paginas = {"0": [["imagem", 0, ""], frase], "1": [legenda, frase]}
        self.assertIn(("legenda_orfa", 1), self._achados(paginas))

    def test_titulo_minusculo_so_quando_e_pedaco_de_frase(self):
        def titulo(texto):
            return self._achados({"0": [["titulo", 2, texto]]})
        self.assertNotIn(("titulo_minusculo", 0), titulo("ai-jail, a jaula do agente"))
        self.assertIn(("titulo_minusculo", 0), titulo("que comeca no meio da frase"))
        self.assertIn(("titulo_minusculo", 0), titulo("blob/main/ o titulo de verdade"))

    def test_rotulo_repetido_de_proposito_nao_e_cabecalho(self):
        def livro(rotulo):
            return {str(n): [["paragrafo", 0, rotulo],
                             ["paragrafo", 0, "Frase inteira numero %d do livro de teste." % n]]
                    for n in range(12)}
        self.assertNotIn("repetido", [d for d, _p in self._achados(livro("Utilizacao:"))])
        self.assertIn("repetido", [d for d, _p in self._achados(livro("Casa do Codigo"))])

    def test_entrada_de_sumario_pontilhada_nao_e_titulo_perdido(self):
        frase = ["paragrafo", 0, "Um paragrafo qualquer, com uma frase inteira."]
        entrada = ["paragrafo", 0, "5.4 Caracteres e numeros . . . . . . . . 67"]
        self.assertNotIn(("titulo_perdido", 0), self._achados({"0": [frase, entrada, frase]}))
        perdido = ["paragrafo", 0, "5.4 Caracteres e numeros"]
        self.assertIn(("titulo_perdido", 0), self._achados({"0": [frase, perdido, frase]}))


# ---------------------------------------------------------------------------
# Livros de fora da biblioteca (artigo com formulas, manual em LaTeX, poesia,
# livro tecnico em ingles): regras gerais, cada uma com a sua salvaguarda.

def _span_cru(texto, x0, y0, x1, y1, fonte="Serif", tamanho=10.0, flags=0):
    return {"text": texto, "size": float(tamanho), "font": fonte, "flags": flags,
            "bbox": (x0, y0, x1, y1)}


def _linha_de_spans(spans):
    return {"dir": (1.0, 0.0), "spans": spans,
            "bbox": (min(s["bbox"][0] for s in spans), min(s["bbox"][1] for s in spans),
                     max(s["bbox"][2] for s in spans), max(s["bbox"][3] for s in spans))}


def _linha_simples(texto, x0, y0, x1, y1, fonte="Serif", tamanho=10.0, flags=0):
    return _linha_de_spans([_span_cru(texto, x0, y0, x1, y1, fonte, tamanho, flags)])


class TestIndiceRemissivo(unittest.TestCase):
    """Indice remissivo: uma entrada por linha, com a lista de paginas."""

    ENTRADAS = ["cascading, 242", "case conversion, 61", "case keyword, 35",
                "catch method, 191", "celery, 379", "cell, 339", "Celsius, 111",
                "center, 280", "centering, 245", "certificate, 324",
                "character, 13, 14, 94, 95, 329", "character category, 151",
                "checkbox, 325, 330, 339, 418", "checked attribute, 325, 330",
                "canvas (HTML tag), 293, 340, 344,", "353, 354, 359, 419",
                "child node, 231, 232, 234", "choice, 157", "Chrome, 228"]

    def test_forma_de_indice(self):
        from services.reflow import _forma_de_indice
        self.assertTrue(_forma_de_indice(self.ENTRADAS))
        # Salvaguarda: prosa, mesmo com algumas linhas terminando em numero.
        prosa = ["O livro saiu em 1998, 2004 e 2011,"] * 3 + [FRASE.strip()] * 16
        self.assertFalse(_forma_de_indice(prosa))
        self.assertFalse(_forma_de_indice(self.ENTRADAS[:8]))

    def test_cada_entrada_numa_linha(self):
        def montar(pg):
            pg.insert_text((72, 80), "\n".join(self.ENTRADAS), fontsize=11, fontname="tiro")
        textos = [b.texto for b in MotorReflow(_livro_de_prosa(montar)).pagina(2).blocos]
        self.assertIn("checkbox, 325, 330, 339, 418", textos)
        self.assertIn("checked attribute, 325, 330", textos)
        # A lista de paginas que nao coube na linha volta para a entrada.
        self.assertIn("canvas (HTML tag), 293, 340, 344, 353, 354, 359, 419", textos)


class TestFormulasEAlgoritmos(unittest.TestCase):
    """Artigo com matematica: a linha partida pela formula volta inteira, e
    a formula em destaque e o quadro de algoritmo viram recorte."""

    def test_linha_partida_pelo_simbolo_e_emendada(self):
        from services.reflow import _reatar_linhas_partidas
        corpo = [_bloco_cru([_linha_simples(FRASE.strip()[:60], 100, 60 + i * 12, 480, 70 + i * 12)])
                 for i in range(3)]
        a = _bloco_cru([_linha_simples("updates parameters as g/", 100, 100, 300, 112)])
        raiz = _bloco_cru([_linha_simples("qP", 300, 88, 320, 126, fonte="CMEX10")])
        resto = _bloco_cru([_linha_de_spans([
            _span_cru("t", 321, 104, 326, 112, fonte="CMMI7", tamanho=7),
            _span_cru(" . Note that the rule holds", 326, 100, 480, 112)])])
        saida = _reatar_linhas_partidas(corpo + [a, raiz, resto])
        textos = [_texto_cru(l) for b in saida for l in b["lines"]]
        self.assertIn("updates parameters as g/qPt . Note that the rule holds", textos)
        # A caixa da linha fica na altura das letras, nao na do simbolo.
        linha = [l for b in saida for l in b["lines"] if "qP" in _texto_cru(l)][0]
        self.assertLessEqual(linha["bbox"][3] - linha["bbox"][1], 13)

    def test_celulas_vizinhas_nao_sao_emendadas(self):
        from services.reflow import _reatar_linhas_partidas
        # Mesma fonte dos dois lados da emenda: nao ha simbolo, e tabela.
        blocos = [_bloco_cru([_linha_simples("Produto", 100, 100, 160, 112)]),
                  _bloco_cru([_linha_simples("Preco", 164, 100, 200, 112)]),
                  _bloco_cru([_linha_simples("Estoque total", 204, 100, 280, 112)])]
        saida = _reatar_linhas_partidas(blocos)
        self.assertEqual(len([l for b in saida for l in b["lines"]]), 3)

    def _pagina_com_formula(self, x0_formula, na_faixa_da_prosa=False):
        prosa = "the matrix of outputs is then computed as follows here"
        y = 150 if na_faixa_da_prosa else 180
        formula = _linha_de_spans([
            _span_cru("Attention(", x0_formula, y, x0_formula + 50, y + 12, fonte="CMR10"),
            _span_cru("Q, K, V", x0_formula + 50, y, x0_formula + 90, y + 12, fonte="CMMI10"),
            _span_cru(") = softmax(", x0_formula + 90, y, x0_formula + 150, y + 12, fonte="CMR10"),
            _span_cru("QK", x0_formula + 150, y, x0_formula + 170, y + 12, fonte="CMMI10")])
        return [
            _bloco_cru([_linha_simples(prosa, 100, 150, 400 if na_faixa_da_prosa else 500, 162)]),
            _bloco_cru([formula]),
            _bloco_cru([_linha_simples("(1)", 485, 180, 500, 192)]),
            _bloco_cru([_linha_simples("The two most commonly used functions are these", 100, 210, 500, 222)]),
        ]

    def test_formula_em_destaque_vira_caixa_com_o_numero(self):
        from services.reflow import _caixas_de_formula
        caixas = _caixas_de_formula(self._pagina_com_formula(220), 10.0)
        self.assertEqual(len(caixas), 1)
        self.assertLessEqual(caixas[0][0], 220)
        self.assertGreaterEqual(caixas[0][2], 500)          # levou o "(1)"

    def test_formula_no_fim_do_paragrafo_continua_texto(self):
        from services.reflow import _caixas_de_formula
        # Na margem do texto (fim de paragrafo "onde A(Q, K, V) = ..."): fica.
        self.assertEqual(_caixas_de_formula(self._pagina_com_formula(100), 10.0), [])
        # Na mesma altura de uma linha de prosa (pedaco da frase): fica.
        self.assertEqual(
            _caixas_de_formula(self._pagina_com_formula(405, na_faixa_da_prosa=True), 10.0), [])

    def test_quadro_de_algoritmo_exige_as_tres_reguas(self):
        from services.reflow import _caixas_de_algoritmo
        blocos = [_bloco_cru([_linha_simples("Algorithm 1: Adam, our proposed algorithm",
                                             105, 105, 400, 116)])]
        reguas = [(105, 100, 490, 100.4), (105, 120, 490, 120.4), (105, 300, 490, 300.4)]
        caixas = _caixas_de_algoritmo(blocos, reguas)
        self.assertEqual(len(caixas), 1)
        self.assertLessEqual(caixas[0][1], 100)
        self.assertGreaterEqual(caixas[0][3], 300)
        # Sem a regua que fecha o quadro nao ha prova: continua texto.
        self.assertEqual(_caixas_de_algoritmo(blocos, reguas[:2]), [])
        # "Algorithm 1 shows..." no meio de um paragrafo, sem regua em cima.
        self.assertEqual(_caixas_de_algoritmo(blocos, [(105, 400, 490, 400.4)] * 3), [])


class TestCabecalhoComNumeroDaFolha(unittest.TestCase):
    """ "3.9. Stack diagrams ....... 23" no alto de cada pagina."""

    def _livro(self, com_sequencia=True):
        doc = fitz.open()
        for n in range(6):
            pg = doc.new_page()
            if com_sequencia or n == 2:
                pg.insert_text((72, 50), "Secao %d. Diagramas de pilha" % n, fontsize=10,
                               fontname="tiro")
                pg.insert_text((500, 50), str(20 + n), fontsize=10, fontname="tiro")
            pg.insert_textbox(fitz.Rect(72, 90, 523, 700), FRASE * 12, fontsize=11,
                              fontname="tiro")
        return doc

    def test_cabecalho_e_numero_saem_com_a_prova_da_sequencia(self):
        textos = " ".join(b.texto or "" for b in MotorReflow(self._livro()).pagina(2).blocos)
        self.assertNotIn("Diagramas de pilha", textos)
        self.assertNotIn("22", textos)

    def test_sem_sequencia_nas_vizinhas_nada_e_apagado(self):
        textos = " ".join(b.texto or ""
                          for b in MotorReflow(self._livro(com_sequencia=False)).pagina(2).blocos)
        self.assertIn("22", textos)
        self.assertIn("Diagramas de pilha", textos)

    def test_faixa_de_folha(self):
        from services.reflow import _faixa_de_folha
        corpo = _bloco_cru([_linha_simples(FRASE.strip()[:70], 72, 90 + i * 14, 520, 101 + i * 14)
                            for i in range(5)])
        cabecalho = _bloco_cru([_linha_simples("3.9. Stack diagrams", 72, 40, 180, 51)])
        numero = _bloco_cru([_linha_simples("23", 505, 40, 520, 51)])
        (especie, valor), linhas = _faixa_de_folha([cabecalho, numero, corpo], True)
        self.assertEqual((especie, valor, len(linhas)), ("arabico", 23, 2))
        # Sem respiro ate o texto (o numero e a primeira linha de uma lista).
        colado = _bloco_cru([_linha_simples("23", 72, 77, 90, 88)])
        self.assertIsNone(_faixa_de_folha([colado, corpo], True))


class TestAberturaDeCapitulo(unittest.TestCase):
    def test_numero_e_titulo_viram_um_titulo_so(self):
        from services.reflow import Bloco, _abrir_capitulos
        saida = _abrir_capitulos([Bloco("paragrafo", "Chapter 1"),
                                  Bloco("titulo", "Values, Types, and Operators", nivel=2),
                                  Bloco("paragrafo", "Inside the computer there is only data.")])
        self.assertEqual([(b.tipo, b.nivel, b.texto) for b in saida[:1]],
                         [("titulo", 1, "Chapter 1: Values, Types, and Operators")])
        saida = _abrir_capitulos([Bloco("titulo", "capítulo 6", nivel=1),
                                  Bloco("titulo", "GROUP BY e ORDER BY", nivel=1)])
        self.assertEqual([b.texto for b in saida], ["Capítulo 6: GROUP BY e ORDER BY"])

    def test_capitulo_citado_na_prosa_fica(self):
        from services.reflow import Bloco, _abrir_capitulos
        blocos = [Bloco("paragrafo", "Chapter 1"),
                  Bloco("paragrafo", "Inside the computer there is only data.")]
        self.assertEqual([b.texto for b in _abrir_capitulos(blocos)],
                         ["Chapter 1", "Inside the computer there is only data."])

    def test_entrada_pontilhada_do_sumario_nao_e_titulo(self):
        from services.reflow import Bloco, _abrir_capitulos
        saida = _abrir_capitulos([Bloco("titulo", "JSON . . . . . . . . . 79", nivel=3)])
        self.assertEqual(saida[0].tipo, "paragrafo")


class TestDiagramaComLegenda(unittest.TestCase):
    """Diagrama de caixas e setas com rotulos, logo acima de "Figure 3.1:"."""

    def _pagina(self, com_prosa=False):
        def montar(pg):
            pg.insert_textbox(fitz.Rect(72, 60, 523, 120), FRASE * 2, fontsize=11,
                              fontname="tiro")
            for i in range(3):
                pg.draw_rect(fitz.Rect(270, 140 + i * 40, 440, 170 + i * 40), color=(0, 0, 0),
                             fill=(0.9, 0.9, 0.9))
                pg.draw_line((300, 155 + i * 40), (320, 155 + i * 40))
                pg.insert_text((280, 158 + i * 40), "line%d" % i, fontsize=8, fontname="helv")
                pg.insert_text((325, 158 + i * 40), "'Bing tiddle'", fontsize=8, fontname="helv")
                pg.insert_text((215, 158 + i * 40), "print_twice", fontsize=8, fontname="helv")
            if com_prosa:
                pg.insert_text((90, 198), "esta frase de prosa atravessa o desenho pelo meio dele",
                               fontsize=11, fontname="tiro")
            pg.insert_text((280, 275), "Figure 3.1: Stack diagram.", fontsize=10, fontname="tiro")
            pg.insert_textbox(fitz.Rect(72, 300, 523, 700), FRASE * 6, fontsize=11,
                              fontname="tiro")
        return MotorReflow(_livro_de_prosa(montar)).pagina(2).blocos

    def test_rotulos_vao_com_a_figura(self):
        blocos = self._pagina()
        soltos = [b.texto for b in blocos if b.tipo != "imagem" and "line1" in (b.texto or "")]
        self.assertEqual(soltos, [])
        figura = [b for b in blocos if b.tipo == "imagem"]
        self.assertTrue(figura)
        # O texto dos rotulos nao some: vai junto da figura (busca e voz).
        self.assertIn("print_twice", figura[0].texto or "")

    def test_prosa_no_meio_do_desenho_cancela(self):
        blocos = self._pagina(com_prosa=True)
        self.assertTrue(any(b.tipo != "imagem" and "atravessa o desenho" in (b.texto or "")
                            for b in blocos))
        self.assertFalse(any(b.tipo == "imagem" and "print_twice" in (b.texto or "")
                             for b in blocos))


class TestListagens(unittest.TestCase):
    """Listagem de codigo: separada da prosa, com recuo, sem perder numeros."""

    MONO = dict(fonte="Courier", flags=8)

    def test_fim_da_listagem_grudado_no_enunciado(self):
        from services.reflow import _separar_codigo_da_prosa
        cima = _bloco_cru([_linha_simples("def any_lowercase(s):", 86, 100, 200, 110, **self.MONO),
                           _linha_simples("for c in s:", 107, 112, 165, 122, **self.MONO)])
        misto = _bloco_cru([
            _linha_simples("return True", 128, 124, 190, 134, **self.MONO),
            _linha_simples("Exercise 8.5. A Caesar cypher is a weak form of", 86, 150, 480, 160),
            _linha_simples("encryption that rotates each letter.", 86, 162, 300, 172)])
        saida = _separar_codigo_da_prosa([cima, misto])
        self.assertEqual([[_texto_cru(l) for l in b["lines"]] for b in saida[1:]],
                         [["return True"],
                          ["Exercise 8.5. A Caesar cypher is a weak form of",
                           "encryption that rotates each letter."]])

    def test_palavra_de_codigo_fechando_a_frase_fica_no_paragrafo(self):
        from services.reflow import _separar_codigo_da_prosa
        frase = _bloco_cru([
            _linha_simples("Crie as tabelas com a execucao do comando", 86, 100, 480, 110),
            _linha_simples("makemigrations.", 86, 112, 170, 122, **self.MONO)])
        self.assertEqual(_separar_codigo_da_prosa([frase]), [frase])
        # Nome de metodo servindo de titulo, sem listagem acima: fica.
        titulo = _bloco_cru([
            _linha_simples("process_view", 86, 100, 160, 110, **self.MONO),
            _linha_simples("Chamado antes de a view ser executada pelo servidor.", 86, 112, 480, 122)])
        self.assertEqual(_separar_codigo_da_prosa([frase, titulo]), [frase, titulo])

    def test_recuo_do_python_volta_pela_posicao(self):
        def montar(pg):
            pg.insert_textbox(fitz.Rect(72, 60, 523, 120), FRASE * 2, fontsize=11,
                              fontname="tiro")
            for i, (x, texto) in enumerate([(72, "def any_lowercase(s):"), (96, "for c in s:"),
                                            (120, "if c.islower():"), (144, "return True"),
                                            (96, "return False")]):
                pg.insert_text((x, 150 + i * 13), texto, fontsize=10, fontname="cour")
            pg.insert_textbox(fitz.Rect(72, 240, 523, 700), FRASE * 6, fontsize=11,
                              fontname="tiro")
        codigo = [b.texto for b in MotorReflow(_livro_de_prosa(montar)).pagina(2).blocos
                  if b.tipo == "codigo"]
        self.assertEqual(codigo, ["def any_lowercase(s):\n    for c in s:\n        if c.islower():\n"
                                  "            return True\n    return False"])

    def test_fonte_monoespacada_e_reconhecida_pela_medida(self):
        from services import reflow
        guardadas = set(reflow._FONTES_MONO_MEDIDAS)
        try:
            textos = ["git status", "git commit -m 'x'", "$ ls", "branch master is ahead",
                      "nothing to commit, working tree clean", "On branch master",
                      "git log --oneline", "Untracked files:", "modified: README", "git push"]
            fixa = [_span_cru(t.ljust(8), 0, 0, len(t.ljust(8)) * 5.5, 11, "mplus1mn-regular", 11.0)
                    for t in textos]
            # Fonte de texto: a largura depende das letras.
            larguras = [1.0, 0.82, 1.15, 0.93, 1.06, 0.88, 1.1, 0.97, 0.9, 1.2]
            comum = [_span_cru(t.ljust(8), 0, 0, len(t.ljust(8)) * 5.5 * k, 11, "NotoSerif", 11.0)
                     for t, k in zip(textos, larguras)]
            reflow._medir_fontes_mono(fixa + comum)
            self.assertIn("mplus1mn-regular", reflow._FONTES_MONO_MEDIDAS)
            self.assertNotIn("notoserif", reflow._FONTES_MONO_MEDIDAS)
            self.assertTrue(reflow._eh_mono({"font": "mplus1mn-regular", "flags": 0}))
        finally:
            reflow._FONTES_MONO_MEDIDAS.clear()
            reflow._FONTES_MONO_MEDIDAS.update(guardadas)

    def test_numero_da_saida_do_programa_nao_e_numeracao(self):
        from services.reflow import Bloco, _limpar_numeracao_de_codigo

        def limpar(blocos, **k):
            return [b.texto for b in _limpar_numeracao_de_codigo(blocos, **k)]
        # Uma linha so: e a saida do comando.
        self.assertEqual(limpar([Bloco("codigo", "1 file changed, 1 insertion(+)")]),
                         ["1 file changed, 1 insertion(+)"])
        # Resultado de uma conta numa caixa so dele.
        self.assertEqual(limpar([Bloco("codigo", "13"), Bloco("paragrafo", "E o resultado.")]),
                         ["13", "E o resultado."])
        # Saida de um laco, sem listagem depois.
        self.assertEqual(limpar([Bloco("codigo", "0\n1\n2"), Bloco("paragrafo", "Fim.")]),
                         ["0\n1\n2", "Fim."])
        # Numeracao de verdade: tres linhas em sequencia.
        self.assertEqual(limpar([Bloco("codigo", "1 let a = 1;\n2 let b = 2;\n3 soma(a, b);")]),
                         ["let a = 1;\nlet b = 2;\nsoma(a, b);"])
        # Coluna de numeros ao lado da listagem que ela numera.
        self.assertEqual(limpar([Bloco("codigo", "1\n2\n3"),
                                 Bloco("codigo", "let a = 1;\nlet b = 2;\nsoma(a, b);")]),
                         ["let a = 1;\nlet b = 2;\nsoma(a, b);"])
        # No livro que comprovadamente numera as listagens, a de uma linha
        # tambem perde o numero.
        self.assertEqual(limpar([Bloco("codigo", "1 django-admin startproject loja")],
                                livro_numerado=True), ["django-admin startproject loja"])

    def test_livro_numerado_e_medido_na_amostra(self):
        from services.reflow import _numeracao_de_listagem
        self.assertTrue(_numeracao_de_listagem(["1 import os", "2 import sys", "3 print(os.name)"]))
        self.assertTrue(_numeracao_de_listagem(["1", "2", "3", "4"]))
        self.assertFalse(_numeracao_de_listagem(["1 file changed, 1 insertion(+)", "create mode"]))
        self.assertFalse(_numeracao_de_listagem(["2 maçãs", "3 peras", "4 uvas"]))


class TestIconesDeNota(unittest.TestCase):
    def test_icone_sozinho_sai_e_o_marcador_fica(self):
        from services.reflow import _tirar_icones
        icone = _bloco_cru([_linha_simples("\uf05a", 66, 717, 90, 741, fonte="FontAwesome5Free",
                                           tamanho=24)])
        nota = _bloco_cru([_linha_simples("Este livro foi escrito usando o Git versao 2.",
                                          120, 720, 535, 734)])
        marcador = _bloco_cru([_linha_simples("\uf0b7 primeiro item da lista", 72, 100, 300, 112)])
        no_meio = _bloco_cru([_linha_simples("Clique em \ue900 para abrir", 72, 130, 300, 142)])
        saida, caixas = _tirar_icones([icone, nota, marcador, no_meio])
        self.assertEqual(saida, [nota, marcador, no_meio])
        self.assertEqual(len(caixas), 1)


class TestVersosDeEpub(unittest.TestCase):
    """Livro de poesia vindo de EPUB: cada verso na sua linha."""

    def _motor(self):
        motor = MotorReflow(_livro_de_prosa(lambda pg: None))
        motor._veio_de_epub = True
        motor._coluna_pagina = (33.0, 387.0)
        motor._largura_da_pagina = 420.0
        motor._sumario_nesta = False
        motor._pagina_tem_versos = False
        return motor

    @staticmethod
    def _linhas(dados, passo=13.0, x0=33.0):
        return [{"texto": texto, "x0": x0, "x1": x1, "y0": 30 + i * passo, "y1": 46 + i * passo,
                 "mono": 0.0, "negrito": 0.0, "tamanho": 11.0}
                for i, (texto, x1) in enumerate(dados)]

    ESTROFE = [("6", 39), ("Assim o Gentio diz. Responde o Gama:", 221),
               ("—\"Este que vês, pastor já foi de gado;", 217), ("Viriato sabemos que se chama,", 183),
               ("Destro na lança mais que no cajado;", 209)]

    def test_estrofe_com_numero_e_fala(self):
        self.assertTrue(self._motor()._versos_de_epub(self._linhas(self.ESTROFE)))

    def test_prosa_que_enche_a_linha_nao_e_verso(self):
        prosa = [("Não me pude ter. As pernas desceram-me os tres degraus que davam", 387),
                 ("para a chacara, e caminharam para o quintal visinho. Era costume", 387),
                 ("dellas, ás tardes, e ás manhãs tambem.", 240)]
        self.assertFalse(self._motor()._versos_de_epub(self._linhas(prosa)))

    def test_falas_de_dialogo_sao_paragrafos(self):
        # Cada fala e um paragrafo: vem com o respiro de paragrafo antes dela.
        falas = [("De repente, ouvi bradar uma voz de dentro da casa ao pé:", 315),
                 ("—Capitú!", 80), ("E no quintal:", 96), ("—Mamãe!", 83)]
        self.assertFalse(self._motor()._versos_de_epub(self._linhas(falas, passo=19.0)))
        # ... e o paragrafo de uma linha com recuo de paragrafo tambem.
        self.assertFalse(self._motor()._versos_de_epub(self._linhas(self.ESTROFE[1:], x0=44.0)))

    def test_livro_que_nao_veio_de_epub_fica_como_estava(self):
        motor = self._motor()
        motor._veio_de_epub = False
        self.assertFalse(motor._versos_de_epub(self._linhas(self.ESTROFE)))


class TestVerificadorEmLivrosDeFora(unittest.TestCase):
    """Criterios do verificador para o que e do livro, nao defeito."""

    FRASE = ["paragrafo", 0, "Esta e uma frase comum do livro, inteira e com ponto final."]

    def _achados(self, blocos, render="texto"):
        from tools import verificar_motor
        return [d for d, _p, _t in verificar_motor.suspeitas_do_livro({"0": blocos}, render)]

    def test_numero_da_estrofe(self):
        estrofe = [self.FRASE, ["paragrafo", 0, "9"], ["citacao", 0, "As armas e os baroes"]]
        self.assertNotIn("numero_solto", self._achados(estrofe))
        self.assertIn("numero_solto", self._achados([self.FRASE, ["paragrafo", 0, "9"], self.FRASE]))

    def test_sessao_de_terminal(self):
        saida = ("$ git branch -d testing\nerror: The branch 'testing' is not fully merged.\n"
                 "If you are sure you want to delete it, run 'git branch -D testing'.")
        self.assertNotIn("prosa_no_codigo", self._achados([["codigo", 0, saida]]))
        prosa = ("Este paragrafo inteiro foi parar numa caixa de codigo, mas e so uma frase comum "
                 "do livro, que continua por mais algumas palavras ate o ponto final.")
        self.assertIn("prosa_no_codigo", self._achados([["codigo", 0, prosa]]))

    def test_titulos_escritos_em_minuscula(self):
        for titulo in ("by Lewis Carroll", "git cherry-pick", "gitk e git-gui"):
            self.assertNotIn("titulo_minusculo", self._achados([["titulo", 2, titulo]]), titulo)
        self.assertIn("titulo_minusculo",
                      self._achados([["titulo", 2, "que continua a frase de cima"]]))

    def test_hifen_suspenso_e_assinatura(self):
        frase = ["paragrafo", 0, "The pattern allows both single- and double-digit days."]
        self.assertNotIn("hifen_solto", self._achados([frase]))
        cortada = ["paragrafo", 0, "O programa emite uma men- sagem de erro na tela."]
        self.assertIn("hifen_solto", self._achados([cortada]))
        self.assertNotIn("fragmento", self._achados([self.FRASE, ["paragrafo", 0, "—Donald Knuth"],
                                                     self.FRASE]))
        self.assertIn("fragmento", self._achados([self.FRASE, ["paragrafo", 0, "Donald Knuth"],
                                                  self.FRASE]))

    def test_frase_que_anuncia_a_formula(self):
        anuncio = ["paragrafo", 0, "This light advances in accordance with the equation"]
        formula = ["paragrafo", 0, "x = ct, i.e. with the velocity c."]
        self.assertNotIn("frase_cortada", self._achados([anuncio, formula]))
        resto = ["paragrafo", 0, "and then goes on in lower case as before."]
        self.assertIn("frase_cortada", self._achados([anuncio, resto]))

    def test_pasta_vale_por_todos_os_livros_dela(self):
        from tools import verificar_motor
        with tempfile.TemporaryDirectory() as pasta:
            os.makedirs(os.path.join(pasta, "sub"))
            for nome in ("b.pdf", "a.epub", "notas.txt", os.path.join("sub", "c.PDF")):
                with open(os.path.join(pasta, nome), "wb") as arquivo:
                    arquivo.write(b"x")
            livros = verificar_motor.livros_dos_caminhos([pasta])
            self.assertEqual(sorted(t.replace(os.sep, "/") for t, _c in livros),
                             ["a.epub", "b.pdf", "sub/c.PDF"])
            unico = verificar_motor.livros_dos_caminhos([os.path.join(pasta, "b.pdf")])
            self.assertEqual([t for t, _c in unico], ["b.pdf"])


class TestVerbeteEEndereco(unittest.TestCase):
    """Verbete de glossario com recuo pendente e endereco composto com espacos."""

    def _paragrafos(self, linhas):
        def montar(pg):
            pg.insert_textbox(fitz.Rect(72, 60, 523, 120), FRASE * 2, fontsize=11,
                              fontname="tiro")
            for i, (x, texto) in enumerate(linhas):
                pg.insert_text((x, 150 + i * 13.5), texto, fontsize=11, fontname="tiro")
            pg.insert_textbox(fitz.Rect(72, 260, 523, 700), FRASE * 6, fontsize=11,
                              fontname="tiro")
        return [b.texto for b in MotorReflow(_livro_de_prosa(montar)).pagina(2).blocos
                if b.tipo in ("paragrafo", "lista", "citacao")]

    def test_verbete_com_recuo_pendente_fica_inteiro(self):
        textos = self._paragrafos([
            (72, "function: A named sequence of statements that performs some useful operation. Functions may or"),
            (90, "may not take arguments and may or may not produce a result.")])
        self.assertTrue(any(t.startswith("function: A named") and t.endswith("produce a result.")
                            for t in textos), textos)

    def test_paragrafo_novo_recuado_nao_gruda_no_verbete(self):
        # Salvaguarda: frase acabada em cima e linha recuada comecando em
        # maiuscula e paragrafo novo, nao continuacao do verbete.
        textos = self._paragrafos([
            (72, "function: A named sequence of statements that performs a useful operation in a program."),
            (90, "Another paragraph starts here with its first line indented as usual in books.")])
        self.assertFalse(any("program. Another" in t for t in textos), textos)
        self.assertTrue(any(t.startswith("Another paragraph") for t in textos), textos)

    def test_endereco_espacado_volta_a_ser_um_so(self):
        from services.reflow import _colar_endereco
        self.assertEqual(
            _colar_endereco("Solution: https: // thinkpython. com/ code/ flower. py , also "
                            "requires https: // thinkpython. com/ code/ polygon. py ."),
            "Solution: https://thinkpython.com/code/flower.py, also "
            "requires https://thinkpython.com/code/polygon.py.")
        self.assertEqual(
            _colar_endereco("See http: // en. wikipedia. org/ wiki/ Ackermann_ function . Write it"),
            "See http://en.wikipedia.org/wiki/Ackermann_function. Write it")

    def test_endereco_nao_engole_a_frase_seguinte(self):
        from services.reflow import _colar_endereco
        # Frase nova depois do ponto final e palavra solta depois da barra.
        self.assertEqual(_colar_endereco("from http: // foo. com/ bar. Then we go"),
                         "from http://foo.com/bar. Then we go")
        self.assertEqual(_colar_endereco("em http: // foo. com/ e depois"),
                         "em http://foo.com/ e depois")
        # Sem "http: //" nada muda.
        for texto in ("Veja https://exemplo.com/a. Depois continue.",
                      "A razao 3: // nao e endereco", "arquivo. py e pasta/ nome"):
            self.assertEqual(_colar_endereco(texto), texto)


class TestTextoSumido(unittest.TestCase):
    """Palavra da pagina original que nao chega a saida do motor."""

    def _pagina(self):
        def montar(pg):
            pg.insert_textbox(fitz.Rect(72, 60, 523, 120), FRASE * 2, fontsize=11,
                              fontname="tiro")
            # Grafico desenhado, com palavras dentro e sem legenda embaixo.
            pg.draw_rect(fitz.Rect(150, 140, 450, 300), color=(0, 0, 0))
            for i in range(12):
                pg.draw_line((160 + i * 22, 160), (430 - i * 22, 280), color=(0.4, 0.2, 0.7))
            for i, palavra in enumerate(["governments", "registration", "difficult"]):
                pg.insert_text((165 + i * 95, 155), palavra, fontsize=8, fontname="helv")
                pg.insert_text((165 + i * 95, 293), palavra, fontsize=8, fontname="helv")
            pg.insert_textbox(fitz.Rect(72, 330, 523, 700), FRASE * 6, fontsize=11,
                              fontname="tiro")
        doc = _livro_de_prosa(montar)
        return doc, MotorReflow(doc).pagina(2).blocos

    def test_palavras_de_dentro_do_desenho_vao_com_a_figura(self):
        _doc, blocos = self._pagina()
        figuras = [b for b in blocos if b.tipo == "imagem"]
        self.assertTrue(figuras)
        self.assertFalse(any("governments" in (b.texto or "") for b in blocos if b.tipo != "imagem"))
        self.assertIn("governments", figuras[0].texto or "")
        self.assertIn("difficult", figuras[0].texto or "")

    def test_medida_nao_acusa_a_pagina_inteira(self):
        from tools import verificar_motor
        doc, blocos = self._pagina()
        palavras = [(p[1], p[3], p[4]) for p in doc[2].get_text("words")]
        total, sumidas, _amostra = verificar_motor.perda_da_pagina(
            palavras, doc[2].rect.height, [[b.tipo, b.nivel or 0, b.texto or ""] for b in blocos])
        self.assertGreater(total, 100)
        self.assertEqual(sumidas, 0)

    def test_medida_conta_o_que_sumiu(self):
        from tools import verificar_motor
        palavras = [(100 + i, 110 + i, "palavra%d" % i) for i in range(50)]
        blocos = [["paragrafo", 0, " ".join("palavra%d" % i for i in range(40))]]
        total, sumidas, amostra = verificar_motor.perda_da_pagina(palavras, 800, blocos)
        self.assertEqual((total, sumidas), (50, 10))
        self.assertIn("palavra45", amostra)
        achados = verificar_motor.suspeitas_do_livro({"0": blocos}, "texto",
                                                     {"0": [total, sumidas, amostra]})
        self.assertIn("texto_sumido", [d for d, _p, _t in achados])
        # Perda pequena (ate 8%) nao e acusada.
        achados = verificar_motor.suspeitas_do_livro({"0": blocos}, "texto", {"0": [50, 4, "x"]})
        self.assertNotIn("texto_sumido", [d for d, _p, _t in achados])

    def test_cabecalho_hifen_e_endereco_nao_sao_perda(self):
        from tools import verificar_motor
        palavras = ([(20, 30, "Cabecalho"), (20, 30, "corrente"), (770, 780, "123")]
                    + [(100, 110, t) for t in ("um", "exem-", "plo", "em", "https:", "//", "sitio.",
                                               "com/", "pasta", "de" + chr(0xFB01) + "nir", "12")])
        blocos = [["paragrafo", 0, "um exemplo em https://sitio.com/pasta definir"]]
        self.assertEqual(verificar_motor.perda_da_pagina(palavras, 800, blocos)[1], 0)

    def test_marca_repetida_no_livro_inteiro_nao_e_perda(self):
        from tools import verificar_motor
        por_pagina = {str(n): (100, ["comprador", "licenciado"]) for n in range(30)}
        por_pagina["7"] = (100, ["comprador", "licenciado", "teorema", "demonstrado"])
        self.assertEqual(verificar_motor.perdas_do_livro(por_pagina),
                         {"7": [100, 2, "teorema demonstrado"]})

    def test_comparacao_ignora_a_medida_que_a_base_nao_tem(self):
        from tools import verificar_motor
        pagina = {"0": [["paragrafo", 0, "Esta e uma frase comum do livro, inteira e com ponto final."]]}
        antiga = {"livro": {"render": "texto", "paginas": pagina}}
        nova = {"livro": {"render": "texto", "paginas": pagina, "perdas": {"0": [100, 50, "x"]}}}
        self.assertTrue(verificar_motor.comparar(antiga, nova, avisar=lambda _t: None))
        limpa = {"livro": {"render": "texto", "paginas": pagina, "perdas": {}}}
        self.assertFalse(verificar_motor.comparar(limpa, nova, avisar=lambda _t: None))


class TestTabelaQueContinua(unittest.TestCase):
    """Tabela partida entre duas paginas: o resto chega sem cabecalho."""

    def _blocos(self, separadores, topo=-120, mono=False):
        def montar(pg):
            def traco(x0, y0, x1, y1):
                pg.draw_rect(fitz.Rect(x0, y0, x1, y1), color=None, fill=(0, 0, 0))
            # Moldura: comeca acima da folha (ou no alto dela) e fecha em 150.
            traco(72, topo, 73, 150)
            traco(522, topo, 523, 150)
            traco(72, topo, 523, topo + 1)
            traco(72, 149, 523, 150)
            for x in separadores:
                traco(x, max(topo, 30), x + 1, 150)
            traco(72, 99, 523, 100)
            fonte = "cour" if mono else "tiro"
            for i, y in enumerate((70, 125)):
                pg.insert_text((80, y), "funcao%d()" % i, fontsize=10, fontname=fonte)
                pg.insert_text((190, y), "Devolve o valor numero %d da lista" % i, fontsize=10,
                               fontname=fonte)
                pg.insert_text((400, y), "resultado%d" % i, fontsize=10, fontname=fonte)
            pg.insert_textbox(fitz.Rect(72, 180, 523, 700), FRASE * 8, fontsize=11,
                              fontname="tiro")
        return MotorReflow(_livro_de_prosa(montar)).pagina(2).blocos

    def test_resto_da_tabela_no_alto_da_pagina_e_recorte(self):
        blocos = self._blocos([180, 390])
        self.assertEqual(blocos[0].tipo, "imagem")
        # Nada das celulas fica solto, e o texto vai junto do recorte.
        self.assertFalse(any("funcao0" in (b.texto or "") for b in blocos[1:]))
        self.assertIn("funcao0()", blocos[0].texto)
        self.assertIn("resultado1", blocos[0].texto)

    def test_tabela_de_duas_colunas_cortada_pela_pagina(self):
        blocos = self._blocos([180])
        self.assertEqual(blocos[0].tipo, "imagem")
        self.assertIn("funcao1()", blocos[0].texto)

    def test_moldura_fechada_no_alto_da_pagina(self):
        blocos = self._blocos([180, 390], topo=30)
        self.assertEqual(blocos[0].tipo, "imagem")
        self.assertIn("resultado0", blocos[0].texto)

    def test_caixa_sem_celulas_continua_texto(self):
        # Salvaguarda: moldura cortada pela pagina mas sem regua de celula
        # (caixa de destaque): o texto de dentro continua texto.
        blocos = self._blocos([])
        self.assertTrue(any(b.tipo != "imagem" and "funcao0" in (b.texto or "") for b in blocos))

    def test_listagem_com_borda_cortada_continua_codigo(self):
        blocos = self._blocos([180], mono=True)
        self.assertFalse(any(b.tipo == "imagem" for b in blocos))
        self.assertTrue(any(b.tipo == "codigo" and "funcao0" in (b.texto or "") for b in blocos))


class TestTextoDoQuadroEscaneado(unittest.TestCase):
    """Quadro de exemplo que o livro escaneado mostra como recorte."""

    def _blocos(self, linhas):
        return [_bloco_cru([_linha_simples(t, 100, 100 + i * 14, 400, 112 + i * 14)
                            for i, t in enumerate(linhas)])]

    def test_frases_do_quadro_sao_texto(self):
        from services.reflow import _ocr_legivel
        self.assertTrue(_ocr_legivel(self._blocos([
            "Questão: Os smartphones são prejudiciais para o desenvolvimento",
            "de crianças até os 8 anos:", "• Concordo plenamente.", "• Discordo."])))

    def test_ruido_de_dentro_da_foto_nao_e_texto(self):
        from services.reflow import _ocr_legivel
        self.assertFalse(_ocr_legivel(self._blocos([
            "0n 51t 5ai 9ve a5ô010f accwxt apefiaw", "c0i15ectetvf cvt eff0f eiit awet"])))
        # Meia duzia de letras soltas tambem nao.
        self.assertFalse(_ocr_legivel(self._blocos(["ROLL UP"])))


class TestLivroConvertidoDePdf(unittest.TestCase):
    """Romance convertido de PDF (e o PDF dele): capitulos do tamanho do
    texto, sumario sem pontilhado, paragrafo partido pela pagina."""

    def test_abertura_de_capitulo_do_tamanho_do_texto_e_titulo(self):
        def montar(pg):
            _centrada(pg, 90, "Capitulo 12: O Mordomo Klee")
            pg.insert_textbox(fitz.Rect(72, 120, 523, 700), FRASE * 10, fontsize=11,
                              fontname="tiro")
        blocos = _blocos(_livro_de_prosa(montar), 2)
        titulos = [(b.texto, b.nivel) for b in blocos if b.tipo == "titulo"]
        self.assertIn(("Capitulo 12: O Mordomo Klee", 1), titulos)

    def test_capitulo_citado_no_texto_nao_vira_titulo(self):
        # Mesma forma, mas alinhado a esquerda como o paragrafo: e texto.
        def montar(pg):
            pg.insert_text((72, 90), "Capitulo 12 mostra como o mordomo chegou", fontsize=11,
                           fontname="tiro")
            pg.insert_textbox(fitz.Rect(72, 120, 523, 700), FRASE * 10, fontsize=11,
                              fontname="tiro")
        blocos = _blocos(_livro_de_prosa(montar), 2)
        self.assertFalse(any(b.tipo == "titulo" and "mordomo" in (b.texto or "")
                             for b in blocos), [(b.tipo, b.texto) for b in blocos])

    def test_sumario_de_capitulos_sem_pontilhado(self):
        entradas = ["CAPITULO 40: CURRICULO DE MISTICISMO", "CAPITULO 41: AUDREY E SUA SUSIE",
                    "CAPITULO 42: O MORDOMO KLEE",
                    "CAPITULO 43: MELISSA, QUE TEM UMA VISAO DE LONGO", "PRAZO",
                    "CAPITULO 44: DESTINO", "CAPITULO 45: RETORNO", "CAPITULO 46: RETRATO",
                    "CAPITULO 47: A FALTA DE DINHEIRO DO VELHO NEIL"]

        def montar(pg):
            for i, entrada in enumerate(entradas):
                _centrada(pg, 90 + i * 22, entrada)
        textos = [(b.tipo, b.nivel, b.texto) for b in _blocos(_livro_de_prosa(montar), 2)
                  if b.texto]
        so_textos = [t for _tipo, _nivel, t in textos]
        # Uma entrada por linha; o titulo que nao coube volta inteiro.
        self.assertIn("CAPITULO 43: MELISSA, QUE TEM UMA VISAO DE LONGO PRAZO", so_textos)
        self.assertIn("CAPITULO 44: DESTINO", so_textos)
        self.assertEqual(len(so_textos), len(entradas) - 1, so_textos)
        # Entrada de sumario nao e abertura de capitulo.
        self.assertFalse(any(tipo == "titulo" and nivel == 1 for tipo, nivel, _t in textos))

    def test_sequencia_de_capitulos(self):
        from services.reflow import _sequencia_de_capitulos
        self.assertTrue(_sequencia_de_capitulos(
            ["CAPITULO %d: NOME" % n for n in range(40, 46)]))
        # Poucos, ou fora de ordem (texto que cita capitulos), nao.
        self.assertFalse(_sequencia_de_capitulos(["Capitulo 3: A", "Capitulo 4: B"]))
        self.assertFalse(_sequencia_de_capitulos(
            ["Capitulo %d" % n for n in (9, 2, 7, 1, 5, 3)]))

    @staticmethod
    def _bloco_justificado(fileira_final):
        linhas = [_linha_simples("linha cheia de texto corrido numero %d ate a margem" % i,
                                 32, 10 + i * 13, 370, 22 + i * 13) for i in range(3)]
        return _bloco_cru(linhas + fileira_final)

    def test_palavras_espalhadas_voltam_para_a_mesma_linha(self):
        from services.reflow import _reunir_palavras_espalhadas
        bloco = self._bloco_justificado([_linha_simples("seu", 32, 49, 50, 61),
                                         _linha_simples("passado.", 323, 49, 368, 61)])
        saida = _reunir_palavras_espalhadas([bloco])
        textos = [_texto_cru(l) for l in saida[0]["lines"]]
        self.assertEqual(len(textos), 4, textos)
        self.assertEqual(textos[-1], "seu passado.")

    def test_abertura_com_separador_na_margem_e_titulo(self):
        def montar(pg):
            pg.insert_text((72, 90), "Capitulo 9: O Caderno", fontsize=11, fontname="tiro")
            pg.insert_textbox(fitz.Rect(72, 120, 523, 700), FRASE * 10, fontsize=11,
                              fontname="tiro")
        blocos = _blocos(_livro_de_prosa(montar), 2)
        self.assertIn(("Capitulo 9: O Caderno", 1),
                      [(b.texto, b.nivel) for b in blocos if b.tipo == "titulo"])

    def test_espaco_igual_entre_as_palavras_e_linha_esticada(self):
        from services.reflow import _reunir_palavras_espalhadas
        # Bloco do alto da pagina: uma linha cheia e a esticada, com o mesmo
        # vao entre "terminando", "de" e "queimar.".
        bloco = _bloco_cru([
            _linha_simples("redor da mesa, assim como o Talisma dos Sonhos que estava", 32, 4, 370, 17),
            _linha_simples("terminando", 32, 17, 90, 30), _linha_simples("de", 201, 17, 215, 30),
            _linha_simples("queimar.", 326, 17, 368, 30)])
        textos = [_texto_cru(l) for l in _reunir_palavras_espalhadas([bloco])[0]["lines"]]
        self.assertEqual(textos[-1], "terminando de queimar.")
        # Duas linhas so, com um vao: a de baixo e a ultima e a unica partida.
        bloco = _bloco_cru([
            _linha_simples("agora confirmar que voce realmente perdeu partes de suas", 32, 4, 370, 17),
            _linha_simples("devido", 32, 17, 66, 30), _linha_simples("a", 362, 17, 368, 30)])
        textos = [_texto_cru(l) for l in _reunir_palavras_espalhadas([bloco])[0]["lines"]]
        self.assertEqual(textos[-1], "devido a")

    def test_tabela_sem_grade_nao_e_reunida(self):
        from services.reflow import _reunir_palavras_espalhadas
        # Quase toda linha em pedacos: celulas de tabela, nao linha esticada.
        linhas = []
        for i in range(4):
            y = 10 + i * 13
            linhas += [_linha_simples("Nome %d" % i, 32, y, 90, y + 12),
                       _linha_simples("Idade", 200, y, 240, y + 12),
                       _linha_simples("Cidade", 320, y, 370, y + 12)]
        bloco = _bloco_cru(linhas)
        self.assertIs(_reunir_palavras_espalhadas([bloco])[0], bloco)
        # ... nem a fileira que nao chega a margem direita.
        curta = self._bloco_justificado([_linha_simples("seu", 32, 49, 50, 61),
                                         _linha_simples("fim.", 200, 49, 230, 61)])
        self.assertEqual(len(_reunir_palavras_espalhadas([curta])[0]["lines"]), 5)

    def test_paragrafo_partido_pela_pagina_num_nome_proprio(self):
        from services.reflow import continua_na_pagina_seguinte as continua
        self.assertTrue(continua(
            "paragrafo", "Klein Moretti, um cidadao de Loen, no Continente do Norte", False,
            "paragrafo", "Reino, Condado de Awwa, Cidade de Tingen."))
        # A regra antiga continua valendo: minuscula, e hifen de quebra.
        self.assertTrue(continua("paragrafo", "Ele guardou lentamente", False,
                                 "paragrafo", "seus documentos."))
        self.assertTrue(continua("paragrafo", "uma men-", True, "paragrafo", "sagem de erro."))

    def test_o_que_nao_e_continuacao_entre_paginas(self):
        from services.reflow import continua_na_pagina_seguinte as continua
        longo = "e o caminho seguia pela estrada de terra ate a casa do velho Neil"
        casos = [
            ("A frase acabou com ponto final e tudo.", "Klein chegou."),
            ("Compre agora e leia", "Reuna o conhecimento de programacao."),  # curto
            (longo, "Table 4: The Transformer generalizes well."),            # legenda
            (longo, "CXLVII A exposicao retrospectiva"),                      # entrada
            (longo, "Scaled Dot-Product Attention"),                          # titulo
            ("Revisando o seu codigo: trabalhando com numeros e textos", "Crie um arquivo."),
            ("Figure 181. Botao de Create Branch no macOS e no Linux tambem",
             "No Windows, isto e feito ao digitar."),
            ("E as tuas maos, ao largo,\nungindo divindades sobre os tapetes velhos",
             "Scismam Ibis, pagaos."),                                        # verso
            ("talvez, e ja sabe para que servem os sonhos" + chr(0x2026), "(uma pausa)"),
        ]
        for fim, comeco in casos:
            self.assertFalse(continua("paragrafo", fim, False, "paragrafo", comeco), (fim, comeco))
        # Tipos diferentes (titulo, codigo) nunca se costuram.
        self.assertFalse(continua("titulo", longo, False, "paragrafo", "Reino, Condado."))

    def test_frase_que_acaba_em_preposicao_continua_em_maiuscula(self):
        from services.reflow import _frase_interrompida
        self.assertTrue(_frase_interrompida(
            "Eu tambem sou membro da equipe Falcoes Noturnos da Cidade de",
            "Tingen, especializado em lidar com incidentes."))
        # Curto (rotulo, verso) ou frase fechada: nao.
        self.assertFalse(_frase_interrompida("Rua da", "Oliveira"))
        self.assertFalse(_frase_interrompida("Ele chegou cedo na cidade de manha.", "Tingen"))
        # Estrofe (versos com quebra propria): o verso seguinte e outro verso.
        self.assertFalse(_frase_interrompida(
            "As armas e os baroes assinalados\nQue da ocidental praia de", "Lusitana"))

    def test_hifen_de_prefixo_fica(self):
        from collections import Counter
        motor = MotorReflow(_livro_de_prosa(lambda pg: None))
        motor._vocabulario = Counter({"guerra": 3, "formado": 2})
        motor._hifenizadas = Counter()
        self.assertTrue(motor._hifen_pertence("Ele tambem e um recém", "formado no curso"))
        self.assertTrue(motor._hifen_pertence("no periodo pós", "guerra a cidade"))
        # Silaba que parece prefixo: "pró-prio" e "próprio".
        self.assertFalse(motor._hifen_pertence("o seu pró", "prio quarto"))
        # O livro escreve a palavra junta em outro lugar: junta aqui tambem.
        motor._vocabulario["recémformado"] = 1
        self.assertFalse(motor._hifen_pertence("um recém", "formado"))
        # Sem o vocabulario do livro, so o prefixo que nunca e silaba.
        motor._vocabulario = None
        self.assertTrue(motor._hifen_pertence("um recém", "formado"))
        self.assertFalse(motor._hifen_pertence("no periodo pós", "guerra"))


class TestPaginaImagemEmLivroNativo(unittest.TestCase):
    """Sinopse desenhada, mapa, capa: no livro de texto a imagem fica."""

    def test_pagina_imagem_cheia_de_letreiro_nao_passa_pelo_ocr(self):
        from services import ocr
        chamadas = []
        originais = (ocr.disponivel, ocr.blocos_da_pagina)
        ocr.disponivel = lambda: True
        ocr.blocos_da_pagina = lambda *a, **k: chamadas.append(a) or []
        self.addCleanup(lambda: (setattr(ocr, "disponivel", originais[0]),
                                 setattr(ocr, "blocos_da_pagina", originais[1])))
        doc = fitz.open()
        pg = doc.new_page(width=595, height=842)
        pg.insert_image(pg.rect, stream=_png("navy", (600, 850)))
        for _ in range(6):
            _caixa(doc.new_page(width=595, height=842), 80, FRASE * 8)
        motor = MotorReflow(doc)
        motor.ocr_ativo = True
        self.assertTrue(motor.texto_nativo)
        chamadas.clear()
        resultado = motor.pagina(0)
        self.assertEqual([b.tipo for b in resultado.blocos], ["imagem"])
        self.assertEqual(chamadas, [], "o OCR rodou numa pagina-imagem de livro nativo")


class TestFilaDosEpubs(unittest.TestCase):
    """Preparo dos EPUBs: o livro aberto passa na frente e o aviso chega."""

    def setUp(self):
        from services import pdf_service
        self.ps = pdf_service
        self.addCleanup(self._limpar)

    def _limpar(self):
        for nome in ("a.epub", "b.epub", "c.epub", "x.epub"):
            self.ps._sair_da_fila(nome)
            self.ps._em_preparo.discard(nome)
            self.ps._avisar.pop(nome, None)

    def test_livro_aberto_passa_na_frente(self):
        for nome in ("a.epub", "b.epub", "c.epub"):
            self.ps._entrar_na_fila(nome)
        self.ps._passar_na_frente("c.epub")
        self.assertEqual(self.ps._fila_paginacao[:3], ["c.epub", "a.epub", "b.epub"])

    def test_aviso_de_livro_que_ja_estava_na_fila_e_guardado(self):
        # A importacao ja pos o livro na fila; o leitor pede o aviso depois.
        self.ps._em_preparo.add("x.epub")
        respostas = []
        self.ps.preparar_epub("x.epub", respostas.append, na_frente=True)
        self.assertEqual(self.ps._avisar.get("x.epub"), [respostas.append])
        self.assertIn("x.epub", self.ps._na_frente)


class TestCapitulosDoIndice(unittest.TestCase):

    def test_capitulos_chegam_depois_do_indice(self):
        from services.indice import IndiceLivro
        indice = IndiceLivro("teste")
        indice.total_paginas = 30
        indice.definir_capitulos([[1, "Comecar", 1]])
        for numero in (2, 12, 25):
            indice.indexar_pagina(numero, "Klein olhou para o caderno aberto sobre a mesa "
                                          "e leu a frase escrita na lingua Hermes. " * 4)
        indice.consolidar()
        self.assertEqual({b.capitulo for b in indice.blocos}, {"Comecar"})
        mudou = indice.trocar_capitulos([[1, "Capitulo 1: Carmesim", 1],
                                         [1, "Capitulo 2: Situacao", 11],
                                         [1, "Capitulo 3: Melissa", 21]])
        self.assertTrue(mudou)
        por_pagina = {b.pagina: b.capitulo for b in indice.blocos}
        self.assertEqual(por_pagina[2], "Capitulo 1: Carmesim")
        self.assertEqual(por_pagina[12], "Capitulo 2: Situacao")
        self.assertEqual(por_pagina[25], "Capitulo 3: Melissa")
        # O mesmo sumario de novo nao muda nada (e nao regrava o indice).
        self.assertFalse(indice.trocar_capitulos([[1, "Capitulo 1: Carmesim", 1],
                                                  [1, "Capitulo 2: Situacao", 11],
                                                  [1, "Capitulo 3: Melissa", 21]]))

    def test_epub_e_copia_paginada_usam_o_mesmo_sumario(self):
        from services import pdf_service, sumario
        pasta = tempfile.mkdtemp(prefix="lumina_sumario_")
        epub = os.path.join(pasta, "livro.epub")
        with open(epub, "wb") as arquivo:
            arquivo.write(b"PK livro de teste")
        copia = pdf_service.caminho_cache_epub(epub)
        with open(copia, "wb") as arquivo:
            arquivo.write(b"%PDF-1.4")
        self.addCleanup(lambda: os.path.exists(copia) and os.remove(copia))

        class Doc:
            name = epub
        self.assertEqual(sumario._nome(Doc()), copia)


class TestSumarioEmbutidoDeUmaEntrada(unittest.TestCase):
    """O marcador "Comecar" do conversor nao e o sumario do livro."""

    def _doc(self, paginas, toc):
        doc = fitz.open()
        for _ in range(paginas):
            doc.new_page()
        doc.set_toc(toc)
        return doc

    def test_marcador_unico_em_livro_grande_e_ignorado(self):
        from services import sumario
        doc = self._doc(40, [[1, "Comecar", 1]])
        self.assertEqual(sumario.embutido(doc), [])
        # Sem titulos nem sumario impresso, o painel ainda mostra o marcador.
        self.assertEqual(sumario.disponivel(doc), [[1, "Comecar", 1]])

    def test_sumario_de_verdade_fica(self):
        from services import sumario
        toc = [[1, "Um", 1], [1, "Dois", 5]]
        self.assertEqual(sumario.embutido(self._doc(40, toc)), toc)
        # Livro curto com uma entrada so tambem fica.
        self.assertEqual(sumario.embutido(self._doc(5, [[1, "Unico", 1]])), [[1, "Unico", 1]])


if __name__ == "__main__":
    unittest.main()
