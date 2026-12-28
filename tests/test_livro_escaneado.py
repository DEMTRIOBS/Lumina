"""Livro escaneado que ja traz o texto reconhecido (caso real: "Introducao a
programacao com Python", 330 paginas, foto de cada pagina com a camada de OCR
do Acrobat por baixo).

Antes destes consertos o verificador achava 211 sinais de defeito nesse
livro (o pior da estante); depois, 16:
  * o codigo saia com as letras que o OCR trocou ("whHe True:", "pri.nt",
    "PrograMa 6.6") e picado em paragrafos, notas e citacoes;
  * a tabela saia embaralhada ("> maior que >", "a1 Sim Embora contenha...");
  * a tela de programa (o site, o instalador) virava letras sem sentido e a
    legenda "Figura 2.2 - Pagina de download" ficava sozinha;
  * o cabecalho "104 Introducao a Programacao com Python" no meio do texto;
  * seis paginas giradas (/Rotate 180) saiam de tras para a frente.

Rodar:  python -m unittest tests.test_livro_escaneado -v
"""
import os
import sys
import tempfile
import unittest

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fitz  # noqa: E402

from services import reflow as R  # noqa: E402
from services.reflow import MotorReflow  # noqa: E402

PROSA = ("Esse simples programa e capaz de ler e imprimir um numero de valores que "
         "nao conhecemos antes")


def _linha(texto, x0, y0, x1=None, altura=14.8, fonte="Times-Roman", tamanho=11.1):
    x1 = x1 if x1 is not None else x0 + len(texto) * 4.6
    span = {"text": texto, "bbox": (x0, y0, x1, y0 + altura), "font": fonte,
            "size": tamanho, "flags": 16 if "Bold" in fonte else 0,
            "origin": (x0, y0 + altura - 3)}
    return {"bbox": (x0, y0, x1, y0 + altura), "dir": (1.0, 0.0), "spans": [span]}


def _blocos(*linhas):
    return [{"type": 0, "bbox": l["bbox"], "lines": [l]} for l in linhas]


def _motor():
    doc = fitz.open()
    doc.new_page(width=495, height=662).insert_text((90, 100), "x")
    motor = MotorReflow(doc)
    motor.tamanho_corpo = 11.2
    motor.camada_ocr = True
    motor.codigo_por_conteudo = True
    return motor


def _caixas_de_codigo(motor, blocos, altura_pag=662):
    motor._medir_coluna(blocos)
    fileiras = R._fileiras_do_ocr(blocos)
    tipos, altura, margem = motor._tipos_das_fileiras(fileiras, altura_pag)
    caixas = motor._codigo_do_escaneado(fileiras, tipos, altura, margem,
                                        set(range(len(fileiras))))
    return caixas, fileiras


def _dentro(linha, caixas):
    return any(R._centro_dentro(linha["bbox"], c) for c in caixas)


class TestCodigoDoEscaneado(unittest.TestCase):
    """Pagina 104 do livro: listagem recuada entre paragrafos."""

    def setUp(self):
        self.motor = _motor()
        y = iter(range(60, 660, 15))
        self.prosa_1 = _linha(PROSA, 90, next(y), 466)
        self.prosa_2 = _linha(PROSA, 90, next(y), 466)
        self.ultima = _linha("conforme necessario.", 90, next(y), 190)
        next(y)
        self.codigo = [
            _linha("# PrograMa 6.6 - Adicao de eleMentos a lista", 104, next(y),
                   fonte="Times-Bold", tamanho=9.8),
            _linha("L = []", 104, next(y)),
            _linha("whHe True:", 104, next(y), fonte="Times-Bold", tamanho=11.4),
            _linha('n = int(input("Digite UM nuMero (0 sai):"))', 122, next(y)),
            _linha("if n == 0:", 122, next(y)),
            _linha("break", 139, next(y), fonte="Times-Bold", tamanho=11.4),
            _linha("L. append(n)", 122, next(y)),
        ]
        next(y)
        self.prosa_3 = _linha(PROSA, 90, next(y), 466)
        self.prosa_4 = _linha(PROSA, 90, next(y), 466)

    def _pagina(self):
        return _blocos(self.prosa_1, self.prosa_2, self.ultima, *self.codigo,
                       self.prosa_3, self.prosa_4)

    def test_listagem_vira_um_recorte_so(self):
        caixas, _f = _caixas_de_codigo(self.motor, self._pagina())
        self.assertEqual(len(caixas), 1)
        for linha in self.codigo:
            self.assertTrue(_dentro(linha, caixas), linha["spans"][0]["text"])

    def test_prosa_e_ultima_linha_do_paragrafo_ficam_no_texto(self):
        caixas, _f = _caixas_de_codigo(self.motor, self._pagina())
        for linha in (self.prosa_1, self.prosa_2, self.ultima, self.prosa_3, self.prosa_4):
            self.assertFalse(_dentro(linha, caixas), linha["spans"][0]["text"])

    def test_frase_que_parece_recuada_fica_no_texto(self):
        # O escaneado comeu "A v" de "A vantagem": a linha comeca recuada.
        cortada = _linha("-antagem e que se trocarmos L para:", 104, 117, 290)
        blocos = _blocos(self.prosa_1, cortada, *self.codigo[1:3], self.prosa_3, self.prosa_4)
        caixas, _f = _caixas_de_codigo(self.motor, blocos)
        self.assertFalse(_dentro(cortada, caixas))

    def test_livro_sem_codigo_nao_recorta(self):
        self.motor.codigo_por_conteudo = False
        figuras, codigo = self.motor._recortes_do_escaneado(
            self.motor.doc[0], self._pagina(), [])
        self.assertEqual(codigo, [])

    def test_pagina_so_de_programa(self):
        # Sem prosa nenhuma, uma linha longa do programa nao vira "margem" e
        # o programa inteiro sai num recorte so.
        y = iter(range(60, 660, 15))
        linhas = [
            _linha("def apaga():", 55, next(y)),
            _linha("global agenda", 72, next(y)),
            _linha("noMe = pede_noMe()", 72, next(y)),
            _linha("tf p is not None:", 72, next(y)),
            _linha("del agenda[p]", 89, next(y)),
            _linha('wtth open(noMe_arquivo, "w", encoding="utf-8") as arquivo:', 72, next(y), 322),
            _linha("for e in agenda:", 89, next(y)),
            _linha('arquivo.write(f"{e[0]}#{e[1]}")', 106, next(y)),
        ]
        caixas, _f = _caixas_de_codigo(self.motor, _blocos(*linhas))
        self.assertEqual(len(caixas), 1)
        self.assertTrue(all(_dentro(l, caixas) for l in linhas))

    def test_listagem_estragada_pelo_ocr_abre_com_comentario(self):
        # Pagina 272: so o comentario "# Programa 11.4" parece codigo; o OCR
        # estragou o resto ("lMport", "froí'l", "wtth"). A listagem e recuada.
        prosa = [_linha(PROSA, 34, 470 + 14.5 * i, 411, tamanho=10.3) for i in range(2)]
        ultima = _linha('nome = "Nilo". O Programa 11.4 mostra o programa com essa modificação.',
                        34.1, 499, 383.6, tamanho=10.3)
        codigo = [
            _linha("# PrograMa 11.4 - Consulta coí'l ftltro de seleção", 48, 518.3, 264.5,
                   tamanho=10.3),
            _linha("lMport sqlite3", 48, 532.7, 111, fonte="Times-Bold", tamanho=10.3),
            _linha("froí'l contextlib lr'lport closing", 48, 547.3, 179.5,
                   fonte="Times-Bold", tamanho=10.3),
            _linha('wtth sqli te3. connect( "agenda. db") as conexão:', 47.8, 575.9, 241,
                   fonte="Times-Bold", tamanho=10.1),
            _linha("wtth closing(conexão.cursor()) as cursor:", 64.8, 590.3, 241.4,
                   fonte="Times-Bold", tamanho=10.3),
        ]
        caixas, _f = _caixas_de_codigo(self.motor, _blocos(*prosa, ultima, *codigo))
        self.assertEqual(len(caixas), 1)
        self.assertTrue(all(_dentro(l, caixas) for l in codigo))
        self.assertFalse(any(_dentro(l, caixas) for l in prosa + [ultima]))

    def test_ultima_linha_do_item_de_lista_fica_no_texto(self):
        # Pagina 323: "4. A sintaxe do super() e diferente... / classe como
        # parametro:" -- a segunda linha comeca depois do numero do item.
        prosa = [_linha(PROSA, 40.3, 246 + 14.4 * i, 417) for i in range(2)]
        item = _linha("4. A sintaxe do super() é diferente em Python 2.7, você deve passar o nome da",
                      54.4, 414.8, 418)
        resto = _linha("classe como parâmetro:", 68.7, 429.2, 182.4)
        codigo = [_linha("Python 3.x:", 68.8, 448.2, 124.7),
                  _linha("super(). __ i.ni.t __ ()", 68.9, 465.9, 148.3),
                  _linha("Python 2.7:", 68.8, 485.2, 123.6),
                  _linha("super(No~eDaClasse, self). __ i.ni.t __ ()", 68.7, 503, 224.8)]
        caixas, _f = _caixas_de_codigo(self.motor, _blocos(*prosa, item, resto, *codigo))
        self.assertFalse(_dentro(resto, caixas))
        self.assertFalse(_dentro(item, caixas))
        self.assertTrue(all(_dentro(l, caixas) for l in codigo[1:]))


class TestTabelaDoEscaneado(unittest.TestCase):

    def setUp(self):
        self.motor = _motor()

    def test_tabela_com_legenda_vira_recorte(self):
        y = iter(range(60, 660, 15))
        prosa = [_linha(PROSA, 72, next(y), 450) for _ in range(2)]
        legenda = _linha("Tabela 3.1 - Exemplo de nomes validos e invalidos", 119, next(y), 402,
                         fonte="Times-Italic")
        linhas = []
        for nome, valido, nota in (("Nome", "Valido", "Comentarios"),
                                   ("a1", "Sim", "Embora contenha um numero, o nome a1 inicia com letra."),
                                   ("velocidade", "Sim", "Nome formado por letras.")):
            topo = next(y)
            linhas += [_linha(nome, 75, topo), _linha(valido, 148, topo),
                       _linha(nota, 178, topo, 440)]
        depois = [_linha(PROSA, 72, next(y), 450) for _ in range(2)]
        caixas, _f = _caixas_de_codigo(self.motor, _blocos(*prosa, legenda, *linhas, *depois))
        self.assertEqual(len(caixas), 1)
        self.assertTrue(all(_dentro(l, caixas) for l in linhas))
        self.assertFalse(_dentro(legenda, caixas))
        self.assertFalse(any(_dentro(l, caixas) for l in prosa + depois))

    def test_indice_em_duas_colunas_nao_e_tabela(self):
        y = iter(range(60, 660, 15))
        linhas = []
        for i in range(12):
            topo = next(y)
            linhas += [_linha("variaveis, %d" % (40 + i), 82, topo, 200),
                       _linha("tuplas, %d" % (130 + i), 290, topo, 400)]
        caixas, _f = _caixas_de_codigo(self.motor, _blocos(*linhas))
        self.assertEqual(caixas, [])

    def test_tabela_so_de_numeros_nao_e_indice(self):
        # Pagina 80: "Categoria | Preco" e cinco linhas "1 | 10,00". Os
        # numeros tem a forma da entrada de indice ("353, 354"), mas o indice
        # tem as palavras.
        y = iter(range(40, 660, 15))
        prosa = [_linha(PROSA, 40, next(y), 411) for _ in range(2)]
        legenda = _linha("Tabela 4.1 - Categorias de produto e preço", 129, next(y), 315,
                         fonte="Times-Italic")
        topo = next(y)
        linhas = [_linha("Categoria", 177, topo, 216, fonte="Helvetica-Bold", tamanho=8),
                  _linha("Preço", 236, topo, 259, fonte="Helvetica-Bold", tamanho=8)]
        for i, preco in enumerate(("10,00", "18,00", "23,00", "26,00", "31,00"), 1):
            topo = next(y)
            linhas += [_linha(str(i), 191, topo, 196), _linha(preco, 236, topo, 262)]
        depois = [_linha(PROSA, 40, next(y), 411) for _ in range(2)]
        caixas, _f = _caixas_de_codigo(self.motor, _blocos(*prosa, legenda, *linhas, *depois))
        self.assertEqual(len(caixas), 1)
        self.assertTrue(all(_dentro(l, caixas) for l in linhas))
        self.assertFalse(any(_dentro(l, caixas) for l in prosa + depois))

    def test_continuacao_da_tabela_sem_legenda(self):
        # Pagina 215: a tabela 9.2 continua no alto da pagina, sem legenda.
        # Recuada do texto e com as colunas alinhadas de uma fileira a outra.
        def fileira(topo, *celulas, **kw):
            return [_linha(t, x0, topo, x1, altura=13, **kw) for t, x0, x1 in celulas]
        linhas = (fileira(56, ("Posição", 126.4, 152.0), ("Nome", 167.4, 187.9),
                          ("Descrição", 309.7, 341.9), fonte="Helvetica-Bold", tamanho=7.8)
                  + fileira(72.5, ("6", 136.0, 143.3), ("tm_wday", 160.1, 190.9),
                            ("dia da semana entre 0 e 6, em que segunda-feira é 0", 199.6, 415.2),
                            tamanho=9.7)
                  + fileira(89.5, ("7", 136.0, 143.9), ("tm_yday", 160.1, 191.0),
                            ("dia do ano, varia de 1 a 366.", 199.6, 315.2), tamanho=9.7)
                  + fileira(106.2, ("8", 135.7, 144.2),
                            ("tm_isdst horário de verão, em que 1 indica estar no horário de verão.",
                             160.1, 444.2), tamanho=9.7))
        prosa = [_linha(PROSA, 99.5, 126 + 15 * i, 476) for i in range(3)]
        caixas, _f = _caixas_de_codigo(self.motor, _blocos(*linhas, *prosa))
        self.assertEqual(len(caixas), 1)
        self.assertTrue(all(_dentro(l, caixas) for l in linhas))
        self.assertFalse(any(_dentro(l, caixas) for l in prosa))

    def test_continuacao_com_titulo_da_coluna_centrado(self):
        # Pagina 217: "Codigo | Descricao", com "Descricao" no meio da coluna;
        # o texto das celulas comeca bem antes dele.
        linhas = [_linha("Código", 96.6, 50, 120.6, altura=12.6, fonte="Helvetica-Bold", tamanho=7.9),
                  _linha("Descrição", 223.8, 50, 255.9, altura=12.6, fonte="Helvetica-Bold",
                         tamanho=7.9)]
        for i, (codigo, texto) in enumerate((("%w", "dia da semana (0-6), em que 0 é o domingo"),
                                             ("%x", "representação regional da data"),
                                             ("%X", "representação regional da hora"),
                                             ("%y", "ano (00-99)"),
                                             ("%Z", "nome do fuso horário"))):
            topo = 67 + 17 * i
            linhas += [_linha(codigo, 103.4, topo, 113, altura=13, tamanho=6.8),
                       _linha(texto, 130.6, topo, 130.6 + len(texto) * 4.4, altura=13, tamanho=9.7)]
        prosa = [_linha(PROSA, 32, 160 + 14.5 * i, 409) for i in range(3)]
        caixas, _f = _caixas_de_codigo(self.motor, _blocos(*linhas, *prosa))
        self.assertEqual(len(caixas), 1)
        self.assertTrue(all(_dentro(l, caixas) for l in linhas))
        self.assertFalse(any(_dentro(l, caixas) for l in prosa))

    def test_tabela_impressa_pelo_programa(self):
        # Pagina 284: "Regiao Numero de Estados" (o OCR juntou as duas colunas
        # do cabecalho) e embaixo "CO 4", "N 7", "NE 9"...
        cabeca = _linha("Região Número de Estados", 44.8, 62.8, 148.1)
        valores = []
        for i, (sigla, n) in enumerate((("CO", "4"), ("N", "7"), ("NE", "9"), ("S", "3"),
                                        ("SE", "4"))):
            topo = 80 + 17 * i
            valores += [_linha(sigla, 44.7, topo, 44.7 + 6 * len(sigla)),
                        _linha(n, 142, topo, 149)]
        prosa = [_linha(PROSA, 30.2, 175 + 14.5 * i, 407) for i in range(2)]
        antes = _linha("Resultado da execução do programa:", 30.4, 44, 207)
        caixas, _f = _caixas_de_codigo(self.motor, _blocos(antes, cabeca, *valores, *prosa))
        self.assertEqual(len(caixas), 1)
        self.assertTrue(all(_dentro(l, caixas) for l in [cabeca] + valores))
        self.assertFalse(any(_dentro(l, caixas) for l in prosa + [antes]))

    def test_rastreamento_com_fileiras_incompletas(self):
        # Pagina 78: embaixo de "salario | base | imposto" so aparecem os
        # valores que mudaram ("3000 | 700", depois so "1100").
        prosa = [_linha(PROSA, 44, 100 + 14.5 * i, 421) for i in range(2)]
        pedido = _linha("Para um salário de R$ 5.000,00:", 45, 132, 194)
        tabela = [_linha(t, x0, 162, x1, altura=12.4, fonte="Helvetica-Bold", tamanho=8.1)
                  for t, x0, x1 in (("salário", 164, 195), ("base", 225, 245),
                                    ("imposto", 270, 303))]
        tabela += [_linha(t, x0, 173, x1, altura=20, tamanho=13)
                   for t, x0, x1 in (("5000", 164, 186), ("5000", 225, 247), ("0", 285, 296))]
        tabela += [_linha("3000", 220.6, 195, 242, altura=14), _linha("700", 280, 195, 299, altura=14),
                   _linha("1100", 279.5, 212, 299.5, altura=14)]
        depois = [_linha(PROSA, 44, 257 + 14.5 * i, 421) for i in range(2)]
        caixas, _f = _caixas_de_codigo(self.motor, _blocos(*prosa, pedido, *tabela, *depois))
        self.assertEqual(len(caixas), 1)
        self.assertTrue(all(_dentro(l, caixas) for l in tabela))
        self.assertFalse(any(_dentro(l, caixas) for l in prosa + depois + [pedido]))

    def test_tabela_de_duas_fileiras_com_tres_colunas(self):
        # Pagina 77: o rastreamento "salario | base | imposto" / "500 | 500 | 0".
        prosa = [_linha(PROSA, 70, 400 + 15 * i, 447) for i in range(3)]
        cabeca = [_linha(t, x0, 490, x1, altura=12.8, fonte="Helvetica-Bold", tamanho=8.1)
                  for t, x0, x1 in (("salário", 189, 220), ("base", 250, 270),
                                    ("imposto", 295, 328))]
        valores = [_linha(t, x0, 502, x1, altura=19, tamanho=13.7)
                   for t, x0, x1 in (("500", 192, 210), ("500", 250, 268), ("0", 310, 322))]
        depois = [_linha(PROSA, 70, 531 + 15 * i, 447) for i in range(2)]
        caixas, _f = _caixas_de_codigo(self.motor, _blocos(*prosa, *cabeca, *valores, *depois))
        self.assertEqual(len(caixas), 1)
        self.assertTrue(all(_dentro(l, caixas) for l in cabeca + valores))
        self.assertFalse(any(_dentro(l, caixas) for l in prosa + depois))

    def test_celula_de_duas_linhas_nao_encolhe_o_resto_da_tabela(self):
        # Pagina 136: quase so tabela. A fileira alta ("Pode repetir valores,
        # mas as chaves devem ser unicas") nao e a altura da linha de texto;
        # com ela, as outras fileiras da tabela passavam por letra miuda.
        prosa = [_linha(PROSA, 40, 66 + 15 * i, 410, altura=15) for i in range(2)]
        altas = [[_linha("Elementos repetidos", 36, y, 90, altura=36),
                  _linha("Sim   Sim", 100, y, 160, altura=36),
                  _linha("Pode repetir valores, mas as chaves devem ser únicas Não", 220, y, 400,
                         altura=36)] for y in (100, 140, 180)]
        baixas = [_linha("Tamanho Variável Fixo Variável Variável", 36, y, 350, altura=13)
                  for y in (230, 245)]
        blocos = _blocos(*prosa, *[l for f in altas for l in f], *baixas)
        self.motor._medir_coluna(blocos)
        fileiras = R._fileiras_do_ocr(blocos)
        tipos, altura, _m = self.motor._tipos_das_fileiras(fileiras, 662)
        self.assertAlmostEqual(altura, 15, delta=0.5)
        self.assertNotIn("miuda", tipos)


class TestFrasesECodigo(unittest.TestCase):

    def test_cara_de_codigo(self):
        for texto in ('pri.nt(f"Valor i.nvalido, favor digitar entre {i.ni.do} e {fiM}")',
                      'with open(noMe_arquivo, "r", encoding="utf-8") as arquivo:',
                      "create table ti.pos(i.d i.nteger pri.Mary key autoi.ncreMent, descricao text);",
                      'cur .execute("delete froM telefones where id = ?", (apagado,))'):
            self.assertTrue(R._cara_de_codigo(texto), texto)
        for texto in ("o metodo __ lt __ , uma vez que o metodo __ gt __ (greater than) nao foi",
                      "Python (a linguagem) e usada em muitos lugares e e simples de aprender"):
            self.assertFalse(R._cara_de_codigo(texto), texto)

    def test_frase_x_linha_de_programa(self):
        self.assertTrue(R._tem_cara_de_frase("-antagem e que se trocarmos L para:"))
        for texto in ("tf p is not None:", "for e tn agenda:", "except ValueError:",
                      "a and a O True O False a or c O True O False"):
            self.assertFalse(R._tem_cara_de_frase(texto), texto)

    def test_prompt_do_ocr(self):
        for texto in (">>> L = []", "»> L = L + [1]", ">» b > a"):
            self.assertTrue(R._fileira_de_codigo(texto), texto)


class TestFiguraPelaLegenda(unittest.TestCase):
    """A tela de programa: retangulo com letras miudas e a legenda embaixo."""

    def _pagina(self):
        doc = fitz.open()
        pagina = doc.new_page(width=490, height=666)
        y = 60
        for _ in range(4):
            pagina.insert_text((33, y), PROSA[:78], fontsize=11)
            y += 15
        pagina.draw_rect(fitz.Rect(120, 130, 380, 210), color=(0, 0, 0), fill=(0.6, 0.6, 0.6))
        for k in range(4):
            pagina.insert_text((140, 145 + k * 9), "Downla.d for Windows ~ Pythc", fontsize=4.5)
        pagina.insert_text((150, 232), "Figura 2.2 - Pagina de download.", fontsize=11)
        y = 260
        for _ in range(4):
            pagina.insert_text((33, y), PROSA[:78], fontsize=11)
            y += 15
        return doc, pagina

    def test_tela_vira_figura_com_as_letras_dentro(self):
        doc, pagina = self._pagina()
        motor = _motor()
        dados = pagina.get_text("dict")
        blocos = [b for b in dados["blocks"] if b.get("type") == 0 and b.get("lines")]
        motor._medir_coluna(blocos)
        figuras, _codigo = motor._recortes_do_escaneado(pagina, blocos, [])
        self.assertEqual(len(figuras), 1)
        caixa = figuras[0]["bbox"]
        self.assertTrue(R._dentro((125, 135, 375, 205), caixa, 0.9))
        tomadas = [R._texto_da_linha(l) for b in figuras[0]["consumidos"] for l in b["lines"]]
        self.assertTrue(tomadas and all("Downla.d" in t for t in tomadas))
        # A legenda e a prosa continuam no texto.
        for bloco in blocos:
            for linha in bloco["lines"]:
                texto = R._texto_da_linha(linha)
                if "Figura" in texto or "simples" in texto:
                    self.assertFalse(R._centro_dentro(linha["bbox"], caixa), texto)


class TestPaginaGirada(unittest.TestCase):

    def test_texto_desenho_e_imagem_na_pagina_como_ela_e_vista(self):
        doc = fitz.open()
        pagina = doc.new_page(width=400, height=600)
        pagina.insert_text((20, 40), "Topo esquerda", fontsize=12)
        pagina.draw_rect(fitz.Rect(20, 60, 120, 80))
        imagem = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 30, 30), False)
        imagem.clear_with(128)
        pagina.insert_image(fitz.Rect(20, 100, 80, 160), pixmap=imagem)
        pagina.set_rotation(180)
        dados = R._consertar(pagina.get_text("dict"), pagina)
        linha = [l for b in dados["blocks"] if b["type"] == 0 for l in b["lines"]][0]
        # Girada 180 graus, a linha do canto de cima vai para o de baixo.
        self.assertGreater(linha["bbox"][1], 540)
        self.assertGreater(linha["bbox"][0], 250)
        # Escrita em pe na pagina sem rotacao, ela e vista de ponta-cabeca.
        self.assertAlmostEqual(linha["dir"][0], -1.0)
        desenho = R._desenhos_da_pagina(pagina)[0]
        self.assertAlmostEqual(desenho["rect"].y0, 520, delta=1)
        caixa = R._imagens_da_pagina(pagina, com_digest=False)[0]["bbox"]
        self.assertAlmostEqual(caixa[1], 440, delta=1)

    def test_pagina_de_ponta_cabeca_le_na_ordem(self):
        # O escaneado guarda a foto (e a camada de texto) de ponta-cabeca e
        # endireita a pagina com /Rotate 180: o texto vinha de tras para a frente.
        doc = fitz.open()
        pagina = doc.new_page(width=400, height=600)
        frases = ["Primeira frase da pagina, que abre o assunto todo.",
                  "Segunda frase da pagina, que continua a explicacao.",
                  "Terceira frase da pagina, que fecha o paragrafo."]
        for k, frase in enumerate(frases):
            # Na pagina vista: x=40, y=100+40k. Sem a rotacao: (360, 500-40k).
            pagina.insert_text((360, 500 - k * 40), frase, fontsize=11, rotate=180)
        pagina.set_rotation(180)
        motor = MotorReflow(doc)
        texto = " ".join(b.texto for b in motor.pagina(0).blocos if b.texto)
        posicoes = [texto.find(f.split(",")[0]) for f in frases]
        self.assertTrue(all(p >= 0 for p in posicoes), texto)
        self.assertEqual(posicoes, sorted(posicoes), texto)


class TestCabecalhoDoEscaneado(unittest.TestCase):

    def test_sujeira_na_borda_nao_esconde_o_cabecalho(self):
        sujeira = _linha("...", 321, -2, 326, altura=14)
        titulo = _linha("Capitulo 7 ■ Trabalhando com strings", 39, 16, 174)
        numero = _linha("141", 400, 17, 414)
        corpo = [_linha(PROSA, 39, 42 + 15 * k, 416) for k in range(6)]
        faixa = R._faixa_de_folha(_blocos(sujeira, titulo, numero, *corpo), True, 0.4)
        self.assertIsNotNone(faixa)
        self.assertEqual(faixa[0], ("arabico", 141))


class TestPapelDoRecorte(unittest.TestCase):

    def test_papel_e_verso_viram_branco(self):
        # Papel 245, o verso da folha aparecendo por transparencia em 228 e a
        # tinta em 60: no tema escuro o verso aparecia como um veu.
        pix = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 100, 100), False)
        pix.clear_with(245)
        pix.set_rect(fitz.IRect(0, 0, 100, 20), (228,))
        pix.set_rect(fitz.IRect(0, 40, 100, 50), (60,))
        import io
        from PIL import Image
        limpo = Image.open(io.BytesIO(R._limpar_papel(pix))).convert("L")
        self.assertEqual(limpo.getpixel((50, 80)), 255)
        self.assertEqual(limpo.getpixel((50, 10)), 255)
        self.assertLess(limpo.getpixel((50, 45)), 40)


if __name__ == "__main__":
    unittest.main()
