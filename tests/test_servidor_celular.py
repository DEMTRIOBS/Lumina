"""Testes do leitor de celular (services/servidor_celular.py).

O servidor sobe numa porta livre, contra um banco e uma pasta de dados
temporarios, com livros sinteticos criados pelo PyMuPDF e cadastrados do mesmo
jeito que a estante cadastra. Nunca toca a biblioteca real.

Rodar:  python -m unittest tests.test_servidor_celular -v
"""
import http.client
import io
import json
import os
import socket
import sys
import tempfile
import time
import unittest
import unittest.mock

# Isola a pasta de dados: os testes nunca tocam a biblioteca real.
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fitz  # noqa: E402
from PIL import Image  # noqa: E402

from database import sqlite_db  # noqa: E402
from database.biblioteca import BancoBiblioteca  # noqa: E402
from services import aparelhos as registro_de_aparelhos  # noqa: E402
from services import servidor_celular  # noqa: E402
from services.aparelhos import INTERNET, REDE, RegistroDeAparelhos  # noqa: E402
from services.pdf_service import PDFService  # noqa: E402
from services.reflow import MotorReflow  # noqa: E402
from services.servidor_celular import ServidorCelular  # noqa: E402

_PROSA = ("A leitura no celular precisa ser tão confortável quanto no computador, "
          "e por isso o servidor entrega o texto já refluído pelo mesmo motor que "
          "alimenta a tela principal do aplicativo. Cada parágrafo chega inteiro, "
          "sem as quebras de linha rígidas que o arquivo original impõe à página.")


def _figura_png(largura=320, altura=200):
    imagem = Image.new("RGB", (largura, altura))
    for x in range(largura):
        for y in range(0, altura, 4):
            cor = (40 + x * 200 // largura, 90, 220 - y * 150 // altura)
            for dy in range(4):
                imagem.putpixel((x, min(altura - 1, y + dy)), cor)
    saida = io.BytesIO()
    imagem.save(saida, "PNG")
    return saida.getvalue()


def criar_livro_de_texto(caminho, titulo="Livro de Teste do Celular", autor="Autora Exemplo",
                         capitulos=2):
    """PDF com titulo, paragrafos, lista, codigo, figura e sumario embutido.

    O ultimo paragrafo da primeira pagina de cada capitulo termina no meio da
    frase e continua na pagina seguinte -- o caso da costura entre paginas.
    """
    doc = fitz.open()
    sumario = []
    caixa = fitz.Rect(72, 0, 523, 0)

    def escrever(pagina, y, texto, tamanho=11, fonte="helv", altura=None):
        altura = altura or tamanho * 1.45 * (1 + len(texto) // 78)
        alvo = fitz.Rect(caixa.x0, y, caixa.x1, y + altura + 6)
        sobra = pagina.insert_textbox(alvo, texto, fontsize=tamanho, fontname=fonte)
        assert sobra >= 0, f"texto nao coube: {texto[:30]!r}"
        return alvo.y1 + 8

    for numero in range(1, capitulos + 1):
        pagina = doc.new_page(width=595, height=842)
        sumario.append([1, f"Capítulo {numero}", len(doc)])
        y = escrever(pagina, 90, f"Capítulo {numero}", tamanho=22, fonte="hebo", altura=44)
        y += 10
        for _ in range(4):
            y = escrever(pagina, y, _PROSA)
        y = escrever(pagina, y, "1. primeiro item da lista de exemplo")
        y = escrever(pagina, y, "2. segundo item da lista de exemplo")
        y = escrever(pagina, y, _PROSA)
        y = escrever(pagina, y, "Este parágrafo começa no fim da página e a frase só termina "
                                "depois da quebra, porque o texto continua na")

        pagina = doc.new_page(width=595, height=842)
        y = escrever(pagina, 90, "página seguinte sem que o leitor perceba a emenda entre as "
                                 "duas folhas do arquivo original.")
        y = escrever(pagina, y, _PROSA)
        y = escrever(pagina, y, "def soma(a, b):\n    total = a + b\n    return total",
                     tamanho=10, fonte="cour", altura=48)
        y += 6
        pagina.insert_image(fitz.Rect(150, y, 450, y + 187), stream=_figura_png())
        y += 200
        for _ in range(3):
            y = escrever(pagina, y, _PROSA)

    doc.set_toc(sumario)
    doc.set_metadata({"title": titulo, "author": autor})
    doc.save(caminho)
    doc.close()
    return caminho


def criar_livro_so_imagem(caminho, paginas=3):
    """PDF "escaneado": cada pagina e uma imagem, sem texto nenhum."""
    doc = fitz.open()
    for _ in range(paginas):
        pagina = doc.new_page(width=420, height=595)
        pagina.insert_image(pagina.rect, stream=_figura_png(420, 595))
    doc.set_metadata({"title": "Álbum Digitalizado", "author": ""})
    doc.save(caminho)
    doc.close()
    return caminho


def criar_livro_com_senha(caminho, senha="segredo"):
    doc = fitz.open()
    pagina = doc.new_page()
    pagina.insert_text((72, 100), "Conteúdo protegido por senha.")
    doc.save(caminho, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=senha, owner_pw=senha)
    doc.close()
    return caminho


def cadastrar(caminho, titulo=None):
    """Poe o livro na estante como ui/estante.py faz ao importar."""
    id_livro = PDFService.gerar_id_unico(caminho)
    meta = PDFService.extrair_metadados(caminho)
    capa = PDFService.extrair_capa(caminho, id_livro)
    BancoBiblioteca().adicionar_livro(id_livro, caminho, capa, titulo or meta["titulo"],
                                      meta["autor"], meta["total_paginas"])
    return id_livro


def novo_banco(pasta):
    """Aponta a conexao para um banco novo dentro de `pasta`."""
    sqlite_db.fechar_conexao()
    sqlite_db.ARQUIVO_BANCO = os.path.join(pasta, "teste.db")
    # A migracao do JSON da v1 procura arquivos relativos ao diretorio atual.
    sqlite_db.ARQUIVO_BIBLIOTECA = os.path.join(pasta, "nao_existe.json")
    sqlite_db.ARQUIVO_CONFIG = os.path.join(pasta, "nao_existe_cfg.json")
    sqlite_db.inicializar_banco()


class Cliente:
    """Cliente HTTP cru: o teste controla o caminho e a chave apresentada.

    Ao ser criado, pareia como um celular faria: abre o endereco do convite
    (o do QR code) e guarda o cookie. `token=None` pede sem chave nenhuma.
    """

    ANDROID = "Mozilla/5.0 (Linux; Android 14; K) AppleWebKit/537.36 Chrome/131 Mobile"
    IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15"

    def __init__(self, servidor, parear=True, agente=ANDROID, via=REDE, de=None):
        self.porta = servidor.porta
        self.agente = agente
        # `de`: finge o tunel do endereco publico, que entrega os pedidos por
        # 127.0.0.1 com o endereco de quem pediu neste cabecalho.
        self.de = de
        self.cookie = None
        if parear:
            _endereco, codigo = servidor.endereco_com_convite(servidor.url, via)
            status, cabecalhos, _corpo = self.pedir("/?c=" + codigo, token=None)
            assert status == 200, status
            self.guardar(cabecalhos)

    def guardar(self, cabecalhos):
        """Passa a usar a chave que veio no Set-Cookie (se veio)."""
        if "Set-Cookie" in cabecalhos:
            self.cookie = cabecalhos["Set-Cookie"].split(";")[0]

    def pedir(self, caminho, metodo="GET", token="cookie", corpo=None, cabecalhos=None):
        cabecalhos = dict(cabecalhos or {})
        cabecalhos.setdefault("User-Agent", self.agente)
        if self.de:
            cabecalhos.setdefault("Cf-Connecting-Ip", self.de)
        if token and self.cookie:
            cabecalhos.setdefault("Cookie", self.cookie)
        conexao = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            dados = None if corpo is None else (
                corpo if isinstance(corpo, bytes) else json.dumps(corpo).encode("utf-8"))
            conexao.request(metodo, caminho, body=dados, headers=cabecalhos)
            resposta = conexao.getresponse()
            return resposta.status, dict(resposta.getheaders()), resposta.read()
        finally:
            conexao.close()

    def json(self, caminho, **opcoes):
        status, _cabecalhos, corpo = self.pedir(caminho, **opcoes)
        return status, json.loads(corpo.decode("utf-8"))


class ServidorCelularTestes(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.pasta = tempfile.mkdtemp(prefix="lumina_cel_")
        novo_banco(cls.pasta)
        # Sem OCR: o teste da pagina digitalizada tem de dar o mesmo
        # resultado em maquina com e sem o reconhecedor do Windows.
        cls._ocr_antes = MotorReflow.ocr_ativo
        MotorReflow.ocr_ativo = False

        cls.id_texto = cadastrar(criar_livro_de_texto(os.path.join(cls.pasta, "texto.pdf")))
        cls.id_imagem = cadastrar(criar_livro_so_imagem(os.path.join(cls.pasta, "album.pdf")))
        cls.id_senha = cadastrar(criar_livro_com_senha(os.path.join(cls.pasta, "senha.pdf")),
                                 titulo="Livro Trancado")
        sumido = criar_livro_de_texto(os.path.join(cls.pasta, "sumido.pdf"),
                                      titulo="Livro Sumido", capitulos=1)
        cls.id_sumido = cadastrar(sumido)
        os.remove(sumido)

        cls.servidor = ServidorCelular(porta=0)
        cls.endereco = cls.servidor.iniciar()
        cls.cliente = Cliente(cls.servidor)

    @classmethod
    def tearDownClass(cls):
        cls.servidor.parar()
        MotorReflow.ocr_ativo = cls._ocr_antes
        sqlite_db.fechar_conexao()

    def setUp(self):
        # Todos os testes desta classe batem do mesmo endereco (127.0.0.1): as
        # recusas de um nao podem deixar o seguinte barrado.
        with self.servidor._trava_estado:
            self.servidor._recusas.clear()
            self.servidor._barrados.clear()

    # ------------------------------------------------------------ seguranca
    def test_endereco_traz_ip_e_porta_e_o_convite_vai_a_parte(self):
        self.assertTrue(self.servidor.ativo)
        self.assertRegex(self.endereco, r"^http://\d+\.\d+\.\d+\.\d+:\d+/$")
        self.assertIn(f":{self.servidor.porta}/", self.endereco)
        self.assertEqual(self.endereco, self.servidor.url)
        com_convite, codigo = self.servidor.endereco_com_convite(self.endereco)
        self.assertRegex(com_convite, r"^http://\d+\.\d+\.\d+\.\d+:\d+/\?c=[\w-]{20,}$")
        self.assertTrue(com_convite.endswith(codigo))
        # Cada QR leva um convite diferente.
        self.assertNotEqual(codigo, self.servidor.endereco_com_convite(self.endereco)[1])

    def test_sem_chave_e_403(self):
        for caminho in ("/", "/app.js", "/app.css", "/api/estante",
                        f"/api/livro/{self.id_texto}", "/manifest.webmanifest",
                        "/api/aparelho"):
            status, _cab, corpo = self.cliente.pedir(caminho, token=None)
            self.assertEqual(status, 403, caminho)
            self.assertNotIn(b"Livro de Teste", corpo)
        status, dados = self.cliente.json("/api/estante", token=None)
        self.assertEqual(status, 403)
        self.assertIn("erro", dados)
        self.assertEqual(dados["motivo"], "sem_chave")

    def test_so_os_icones_saem_sem_chave(self):
        # O sistema do celular busca o icone do atalho sem cookies.
        for caminho in ("/icone-180.png", "/icone-192.png", "/icone-512.png", "/favicon.ico"):
            status, cabecalhos, corpo = self.cliente.pedir(caminho, token=None)
            self.assertEqual(status, 200, caminho)
            self.assertEqual(cabecalhos["Content-Type"], "image/png")
            self.assertTrue(corpo.startswith(b"\x89PNG"))
        status, _cab, _corpo = self.cliente.pedir("/icone-192.png", metodo="POST",
                                                  corpo={}, token=None)
        self.assertEqual(status, 403)

    def test_quem_nao_entra_ve_a_pagina_de_conectar(self):
        """Sem chave, a resposta e uma pagina com o leitor de QR code -- e os
        arquivos dela saem sem chave (senao ela nao funcionaria)."""
        from configuracoes import APP_VERSAO
        status, cabecalhos, corpo = self.cliente.pedir("/", token=None)
        html = corpo.decode("utf-8")
        self.assertEqual(status, 403)
        self.assertIn('data-modo="recusado"', html)
        self.assertIn('data-motivo="sem_chave"', html)
        self.assertEqual(cabecalhos["X-Lumina-Motivo"], "sem_chave")
        self.assertIn('id="ler"', html)
        self.assertIn(f'src="/conectar.js?v={APP_VERSAO}"', html)
        self.assertIn("Acesso não autorizado", html)
        self.assertNotIn("__", html)
        self.assertIn("script-src 'self'", cabecalhos["Content-Security-Policy"])
        self.assertNotRegex(html, r"(src|href)=\"https?://")

        status, cabecalhos, corpo = self.cliente.pedir("/conectar.js", token=None)
        self.assertEqual(status, 200)
        self.assertIn("javascript", cabecalhos["Content-Type"])
        self.assertIn(b"BarcodeDetector", corpo)

        # A copia que o celular guarda para quando o computador nao responder.
        status, cabecalhos, corpo = self.cliente.pedir("/conectar.html", token=None)
        html = corpo.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn('data-modo="fora"', html)
        self.assertIn('data-motivo="fora"', html)
        self.assertNotIn("X-Lumina-Motivo", cabecalhos)
        self.assertIn("não respondeu", html)
        self.assertNotIn("Livro de Teste", html)
        # So ela pode testar, com uma imagem, o endereco novo do Lumina.
        self.assertIn("img-src 'self' data: blob: https:;",
                      cabecalhos["Content-Security-Policy"])
        _status, cabecalhos, _corpo = self.cliente.pedir("/")
        self.assertIn("img-src 'self' data: blob:;", cabecalhos["Content-Security-Policy"])

        status, cabecalhos, corpo = self.cliente.pedir("/sw.js", token=None)
        self.assertEqual(status, 200)
        self.assertIn("javascript", cabecalhos["Content-Type"])
        self.assertIn(f'var VERSAO = "{APP_VERSAO}";'.encode(), corpo)
        self.assertNotIn(b"__VERSAO__", corpo)
        # O guardiao so guarda sozinho a pagina de conectar. Da biblioteca,
        # ele ENTREGA o que a pessoa mandou baixar (app.js), sem nunca gravar
        # nada de passagem -- e apaga tudo quando o aparelho perde o acesso.
        self.assertEqual(corpo.count(b"addAll("), 1)
        self.assertNotIn(b".put(", corpo)
        self.assertIn(b'var ARQUIVOS = ["/conectar.html", "/conectar.js?v=" + VERSAO, '
                      b'"/icone-192.png"];', corpo)
        self.assertIn(b"X-Lumina-Motivo", corpo)
        self.assertIn(b"apagarBaixados", corpo)
        for caminho in ("/conectar.html", "/conectar.js", "/sw.js"):
            self.assertIn(self.cliente.pedir(caminho, metodo="POST", corpo={}, token=None)[0],
                          (403, 405), caminho)

    def test_chave_errada_e_403(self):
        for caminho in ("/api/estante?t=" + "x" * 22, "/?c=" + "x" * 24, "/?i=a.0.b",
                        "/?c=", "/?c=" + "x" * 500):
            status, _cab, _corpo = self.cliente.pedir(caminho, token=None)
            self.assertEqual(status, 403, caminho)
        for valor in ("errado", "a.b.c", "abc.0.xyz", "abc.99999999999.xyz", ""):
            status, _cab, _corpo = self.cliente.pedir(
                "/api/estante", token=None,
                cabecalhos={"Cookie": f"{servidor_celular.NOME_COOKIE}={valor}"})
            self.assertEqual(status, 403, valor)

    def test_convite_vira_cookie_httponly_e_vale_uma_vez(self):
        novo = Cliente(self.servidor, parear=False)
        _endereco, codigo = self.servidor.endereco_com_convite(self.servidor.url)
        status, cabecalhos, corpo = novo.pedir("/?c=" + codigo)
        self.assertEqual(status, 200)
        self.assertIn(b"<title>Lumina</title>", corpo)
        biscoito = cabecalhos.get("Set-Cookie", "")
        self.assertRegex(biscoito, rf"^{servidor_celular.NOME_COOKIE}=[0-9a-f]+\.0\.[\w-]{{43}};")
        self.assertIn("HttpOnly", biscoito)
        self.assertIn("SameSite=Lax", biscoito)
        self.assertNotIn("Secure", biscoito)              # http, na rede de casa
        # A chave nunca aparece no corpo de resposta nenhuma.
        self.assertNotIn(biscoito.split(";")[0].split("=", 1)[1].encode(), corpo)
        # O mesmo convite nao serve a um segundo aparelho.
        status, _cab, _corpo = Cliente(self.servidor, parear=False).pedir("/?c=" + codigo)
        self.assertEqual(status, 403)
        self.assertFalse(self.servidor.aparelhos.convite_vale(codigo))
        # Dali em diante o cookie basta -- e nao e reenviado a cada resposta.
        novo.guardar(cabecalhos)
        status, cabecalhos, _corpo = novo.pedir("/api/estante")
        self.assertEqual(status, 200)
        self.assertNotIn("Set-Cookie", cabecalhos)
        # Reabrir o endereco do QR ja usado, com a chave no bolso, nao e erro.
        self.assertEqual(novo.pedir("/?c=" + codigo)[0], 200)

    def test_convite_so_pareia_na_pagina_de_entrada(self):
        _endereco, codigo = self.servidor.endereco_com_convite(self.servidor.url)
        novo = Cliente(self.servidor, parear=False)
        for caminho in ("/api/estante", "/app.js", "/manifest.webmanifest"):
            self.assertEqual(novo.pedir(f"{caminho}?c={codigo}")[0], 403, caminho)
        status, _cab, _corpo = novo.pedir("/?c=" + codigo, metodo="POST", corpo={})
        self.assertEqual(status, 403)
        self.assertTrue(self.servidor.aparelhos.convite_vale(codigo))     # nao foi gasto

    def test_o_celular_sabe_quem_e_e_pode_sair(self):
        novo = Cliente(self.servidor, agente=Cliente.IPHONE)
        status, dados = novo.json("/api/aparelho")
        self.assertEqual(status, 200)
        self.assertTrue(dados["nome"].startswith("iPhone"))
        self.assertFalse(dados["internet"])
        self.assertEqual(dados["trocas"], 0)
        self.assertNotIn("id", dados)
        self.assertEqual(novo.pedir("/api/aparelho/sair")[0], 405)
        self.assertEqual(novo.json("/api/aparelho/sair", metodo="POST", corpo={})[0], 200)
        status, dados = novo.json("/api/estante")
        self.assertEqual((status, dados["motivo"]), (403, "removido"))
        # Os outros aparelhos nao sentem nada.
        self.assertEqual(self.cliente.pedir("/api/estante")[0], 200)

    def test_aparelho_removido_e_avisado_para_apagar_o_que_baixou(self):
        """Removido no computador, o celular recebe o motivo em TODA resposta
        recusada (JSON, pagina ou figura): e o sinal para apagar os livros que
        tinha baixado (web_celular/sw.js e app.js)."""
        for caminho in ("/api/estante", "/", f"/api/capa/{self.id_texto}"):
            antes = {aparelho["id"] for aparelho in self.servidor.aparelhos.listar()}
            novo = Cliente(self.servidor)
            self.assertEqual(novo.pedir(caminho)[0], 200, caminho)
            (id_aparelho,) = {a["id"] for a in self.servidor.aparelhos.listar()} - antes
            self.servidor.aparelhos.remover(id_aparelho)
            status, cabecalhos, corpo = novo.pedir(caminho)
            self.assertEqual(status, 403, caminho)
            self.assertEqual(cabecalhos["X-Lumina-Motivo"], "removido", caminho)
            if caminho == "/":
                self.assertIn('data-motivo="removido"', corpo.decode("utf-8"))
        # Resposta aceita nao leva o cabecalho.
        self.assertNotIn("X-Lumina-Motivo", self.cliente.pedir("/api/estante")[1])

    def test_o_leitor_guardado_no_celular_nao_guarda_nada_sozinho(self):
        """Os livros baixados ficam em dois guardados com nome combinado entre
        o app.js (que baixa) e o sw.js/conectar.js (que entregam e apagam)."""
        arquivos = {}
        for nome in ("/app.js", "/sw.js", "/conectar.js"):
            arquivos[nome] = self.cliente.pedir(nome)[2].decode("utf-8")
        for nome, texto in arquivos.items():
            self.assertIn("lumina-casca-v1", texto, nome)
            self.assertIn("lumina-livros", texto, nome)
        # Baixar so existe onde o navegador garante o https.
        self.assertIn("window.isSecureContext && window.caches", arquivos["/app.js"])
        self.assertIn('motivo === "removido" || motivo === "reuso"', arquivos["/app.js"])
        self.assertIn('motivo === "removido" || motivo === "reuso"', arquivos["/conectar.js"])

    def test_travessia_de_caminho_e_recusada(self):
        tentativas = [
            "/../configuracoes.py", "/app.js/../../main.py", "/%2e%2e/%2e%2e/main.py",
            "/web_celular/../main.py", "/..%5cmain.py", "/app.css%00.py",
            "/api/capa/..%2F..%2Fmeu_leitor.db", "/api/livro/..%2F..%2Fmain.py",
            "/main.py", "/configuracoes.py", "//etc/passwd", "/C:/Windows/win.ini",
        ]
        for caminho in tentativas:
            status, _cab, corpo = self.cliente.pedir(caminho)
            self.assertIn(status, (400, 404), caminho)
            self.assertNotIn(b"import ", corpo, caminho)
            self.assertNotIn(b"SQLite format", corpo, caminho)

    def test_metodo_de_escrita_so_onde_se_grava(self):
        # So a posicao, o marcador, o grifo, a nota e a resposta de um cartao
        # de revisao aceitam POST.
        for caminho in ("/api/estante", "/api/revisao", f"/api/livro/{self.id_texto}",
                        f"/api/livro/{self.id_texto}/paginas?de=0",
                        f"/api/livro/{self.id_texto}/busca?q=leitura",
                        f"/api/livro/{self.id_texto}/marcacoes"):
            status, dados = self.cliente.json(caminho, metodo="POST", corpo={})
            self.assertEqual(status, 405, caminho)
            self.assertIn("erro", dados)

    # ------------------------------------------------------------- estaticos
    def test_pagina_e_arquivos_do_leitor(self):
        status, cabecalhos, corpo = self.cliente.pedir("/")
        html = corpo.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("text/html", cabecalhos["Content-Type"])
        self.assertIn("viewport-fit=cover", html)
        self.assertIn("script-src 'self'", cabecalhos["Content-Security-Policy"])
        self.assertNotIn("__ATALHO__", html)
        self.assertNotIn("__VERSAO__", html)
        self.assertRegex(html, r'href="/manifest\.webmanifest\?i=[0-9a-f]+\.\d+\.[\w-]{43}"')
        # Nada vem de fora: o celular pode estar sem internet.
        self.assertNotRegex(html, r"(src|href)=\"https?://")

        for caminho, tipo in (("/app.js", "javascript"), ("/app.css", "text/css"),
                              ("/icone-192.png", "image/png"), ("/icone-512.png", "image/png"),
                              ("/icone-180.png", "image/png")):
            status, cabecalhos, corpo = self.cliente.pedir(caminho, token="cookie")
            self.assertEqual(status, 200, caminho)
            self.assertIn(tipo, cabecalhos["Content-Type"])
            self.assertGreater(len(corpo), 500)
            self.assertEqual(int(cabecalhos["Content-Length"]), len(corpo))

    def test_estatico_responde_304_quando_nao_mudou(self):
        _status, cabecalhos, _corpo = self.cliente.pedir("/app.css")
        status, _cab, corpo = self.cliente.pedir(
            "/app.css", cabecalhos={"If-None-Match": cabecalhos["ETag"]})
        self.assertEqual(status, 304)
        self.assertEqual(corpo, b"")

    def test_manifesto_abre_em_tela_cheia_com_bilhete(self):
        status, manifesto = self.cliente.json("/manifest.webmanifest")
        self.assertEqual(status, 200)
        self.assertEqual(manifesto["display"], "standalone")
        self.assertRegex(manifesto["start_url"], r"^/\?i=[0-9a-f]+\.\d+\.[\w-]{43}$")
        self.assertEqual({icone["sizes"] for icone in manifesto["icons"]},
                         {"192x192", "512x512"})

    def test_atalho_da_tela_inicial_ganha_chave_propria(self):
        """O aplicativo aberto pela tela inicial do iPhone nao divide cookies
        com o Safari: entra com o bilhete do manifesto, uma vez."""
        safari = Cliente(self.servidor, agente=Cliente.IPHONE)
        _status, manifesto = safari.json("/manifest.webmanifest")
        entrada = manifesto["start_url"]
        bilhete = entrada.split("=", 1)[1]
        atalho = Cliente(self.servidor, parear=False, agente=Cliente.IPHONE)
        # Sem cookie, o bilhete so abre o manifesto e a pagina de entrada.
        self.assertEqual(atalho.pedir("/manifest.webmanifest?i=" + bilhete)[0], 200)
        self.assertEqual(atalho.pedir("/api/estante?i=" + bilhete)[0], 403)
        self.assertEqual(atalho.pedir("/app.js?i=" + bilhete)[0], 403)
        status, cabecalhos, _corpo = atalho.pedir(entrada)
        self.assertEqual(status, 200)
        atalho.guardar(cabecalhos)
        self.assertNotEqual(atalho.cookie, safari.cookie)
        self.assertEqual(atalho.pedir("/api/estante")[0], 200)
        self.assertTrue(atalho.json("/api/aparelho")[1]["atalho"])
        # Usado: nao cria um terceiro aparelho.
        self.assertEqual(Cliente(self.servidor, parear=False).pedir(entrada)[0], 403)
        # O atalho reaberto (mesmo endereco, ja com a sua chave) segue valendo,
        # e o Safari tambem.
        self.assertEqual(atalho.pedir(entrada)[0], 200)
        self.assertEqual(safari.pedir("/api/estante")[0], 200)

    def test_iphone_que_copiou_os_cookies_para_o_atalho_e_separado(self):
        safari = Cliente(self.servidor, agente=Cliente.IPHONE)
        entrada = safari.json("/manifest.webmanifest")[1]["start_url"]
        antes = len(self.servidor.aparelhos.listar())
        # O atalho nasce com a MESMA chave do Safari e abre com o bilhete.
        status, cabecalhos, _corpo = safari.pedir(entrada)
        self.assertEqual(status, 200)
        self.assertIn("Set-Cookie", cabecalhos)
        self.assertNotEqual(cabecalhos["Set-Cookie"].split(";")[0], safari.cookie)
        self.assertEqual(len(self.servidor.aparelhos.listar()), antes + 1)
        # No Android o atalho usa os mesmos cookies do navegador: nada muda.
        android = Cliente(self.servidor)
        entrada = android.json("/manifest.webmanifest")[1]["start_url"]
        antes = len(self.servidor.aparelhos.listar())
        status, cabecalhos, _corpo = android.pedir(entrada)
        self.assertEqual(status, 200)
        self.assertNotIn("Set-Cookie", cabecalhos)
        self.assertEqual(len(self.servidor.aparelhos.listar()), antes)

    # --------------------------------------------------------------- estante
    def test_estante_lista_os_livros(self):
        status, dados = self.cliente.json("/api/estante")
        self.assertEqual(status, 200)
        livros = {livro["id"]: livro for livro in dados["livros"]}
        self.assertEqual(set(livros), {self.id_texto, self.id_imagem, self.id_senha,
                                       self.id_sumido})
        livro = livros[self.id_texto]
        self.assertEqual(livro["titulo"], "Livro de Teste do Celular")
        self.assertEqual(livro["autor"], "Autora Exemplo")
        self.assertEqual(livro["paginas"], 4)
        self.assertEqual(livro["formato"], "pdf")
        self.assertIn("progresso", livro)
        self.assertTrue(livro["capa"].startswith(f"/api/capa/{self.id_texto}"))
        self.assertEqual(dados["revisao"], 0)        # nenhum cartao de revisao vencido

    def test_capa_e_uma_imagem(self):
        status, cabecalhos, corpo = self.cliente.pedir(f"/api/capa/{self.id_texto}")
        self.assertEqual(status, 200)
        self.assertTrue(cabecalhos["Content-Type"].startswith("image/"))
        self.assertIsNotNone(servidor_celular._tipo_da_imagem(corpo))
        status, dados = self.cliente.json("/api/capa/naoexiste")
        self.assertEqual(status, 404)
        self.assertIn("erro", dados)

    # ----------------------------------------------------------------- livro
    def test_livro_traz_metadados_e_sumario(self):
        status, meta = self.cliente.json(f"/api/livro/{self.id_texto}")
        self.assertEqual(status, 200)
        self.assertEqual(meta["paginas"], 4)
        self.assertEqual(meta["modo"], "texto")
        self.assertEqual(meta["titulo"], "Livro de Teste do Celular")
        # O sumario do PDF conta de 1; o leitor web recebe paginas de 0.
        self.assertEqual([(item["t"], item["p"]) for item in meta["sumario"]],
                         [("Capítulo 1", 0), ("Capítulo 2", 2)])

    def test_paginas_em_blocos(self):
        status, dados = self.cliente.json(f"/api/livro/{self.id_texto}/paginas?de=0&ate=1")
        self.assertEqual(status, 200)
        primeira, segunda = dados["paginas"]
        self.assertEqual((primeira["n"], segunda["n"]), (0, 1))

        tipos = [bloco["t"] for bloco in primeira["blocos"]]
        self.assertEqual(tipos[0], "titulo")
        self.assertEqual(primeira["blocos"][0]["x"], "Capítulo 1")
        self.assertIn("paragrafo", tipos)
        self.assertIn("lista", tipos)
        texto = " ".join(bloco.get("x", "") for bloco in primeira["blocos"])
        self.assertIn("tão confortável quanto no computador", texto)

        # A frase cortada pela quebra de pagina e marcada para a costura.
        self.assertEqual(segunda["blocos"][0]["t"], "paragrafo")
        self.assertTrue(segunda["blocos"][0]["x"].startswith("página seguinte"))
        self.assertEqual(segunda["blocos"][0].get("cont"), 1)
        self.assertNotIn("cont", primeira["blocos"][0])

        tipos = [bloco["t"] for bloco in segunda["blocos"]]
        self.assertIn("codigo", tipos)
        codigo = next(bloco for bloco in segunda["blocos"] if bloco["t"] == "codigo")
        self.assertIn("def soma(a, b):", codigo["x"])
        self.assertIn("\n", codigo["x"])
        self.assertIn("imagem", tipos)

    def test_figura_da_pagina(self):
        _status, dados = self.cliente.json(f"/api/livro/{self.id_texto}/paginas?de=1&ate=1")
        figura = next(bloco for bloco in dados["paginas"][0]["blocos"] if bloco["t"] == "imagem")
        # Largura e altura vao junto: a tela reserva o espaco e nao pula.
        self.assertGreater(figura["w"], 100)
        self.assertGreater(figura["h"], 50)
        status, cabecalhos, corpo = self.cliente.pedir(figura["u"])
        self.assertEqual(status, 200)
        self.assertEqual(cabecalhos["Content-Type"], servidor_celular._tipo_da_imagem(corpo))
        imagem = Image.open(io.BytesIO(corpo))
        self.assertEqual(imagem.size, (figura["w"], figura["h"]))

        status, dados = self.cliente.json(f"/api/livro/{self.id_texto}/img/1/99")
        self.assertEqual(status, 404)
        self.assertIn("erro", dados)
        status, _dados = self.cliente.json(f"/api/livro/{self.id_texto}/img/999/0")
        self.assertEqual(status, 404)

    def test_intervalo_de_paginas(self):
        status, dados = self.cliente.json(f"/api/livro/{self.id_texto}/paginas?de=2&ate=50")
        self.assertEqual(status, 200)
        self.assertEqual([pagina["n"] for pagina in dados["paginas"]], [2, 3])
        for consulta in ("de=-1", "de=4", "de=2&ate=1", "de=abc"):
            status, dados = self.cliente.json(f"/api/livro/{self.id_texto}/paginas?{consulta}")
            self.assertEqual(status, 400, consulta)
            self.assertIn("erro", dados)

    def test_pagina_sem_texto_vira_imagem(self):
        status, meta = self.cliente.json(f"/api/livro/{self.id_imagem}")
        self.assertEqual(status, 200)
        self.assertEqual(meta["paginas"], 3)
        status, dados = self.cliente.json(f"/api/livro/{self.id_imagem}/paginas?de=0&ate=2")
        self.assertEqual(status, 200)
        for pagina in dados["paginas"]:
            figuras = [bloco for bloco in pagina["blocos"] if bloco["t"] == "imagem"]
            self.assertEqual(len(figuras), 1, pagina["n"])
            status, _cab, corpo = self.cliente.pedir(figuras[0]["u"])
            self.assertEqual(status, 200)
            self.assertIsNotNone(servidor_celular._tipo_da_imagem(corpo))

    def test_livro_com_senha_avisa_em_portugues(self):
        status, dados = self.cliente.json(f"/api/livro/{self.id_senha}")
        self.assertEqual(status, 423)
        self.assertIn("senha", dados["erro"])
        status, dados = self.cliente.json(f"/api/livro/{self.id_senha}/paginas?de=0")
        self.assertEqual(status, 423)

    def test_arquivo_que_sumiu(self):
        status, dados = self.cliente.json(f"/api/livro/{self.id_sumido}")
        # 503: o disco pode voltar, e o celular guarda na fila o que grifou.
        self.assertEqual(status, 503)
        self.assertIn("não foi encontrado", dados["erro"])
        status, dados = self.cliente.json("/api/livro/naoexiste")
        self.assertEqual(status, 404)
        self.assertIn("erro", dados)

    # --------------------------------------------------------------- posicao
    def test_posicao_vai_e_volta_pelo_banco(self):
        banco = BancoBiblioteca()
        self.assertEqual(banco.obter_livro(self.id_texto)["pagina_atual"], 0)

        status, dados = self.cliente.json(f"/api/livro/{self.id_texto}/posicao",
                                          metodo="POST", corpo={"pagina": 2, "segundos": 30})
        self.assertEqual((status, dados["pagina"]), (200, 2))
        # E o que o leitor do computador vai ler ao abrir o livro.
        livro = banco.obter_livro(self.id_texto)
        self.assertEqual(livro["pagina_atual"], 2)
        self.assertEqual(livro["rolagem"], 0)
        self.assertEqual(livro["segundos_lidos"], 30)

        status, dados = self.cliente.json(f"/api/livro/{self.id_texto}/posicao")
        self.assertEqual((status, dados["pagina"]), (200, 2))
        _status, estante = self.cliente.json("/api/estante")
        livro = next(l for l in estante["livros"] if l["id"] == self.id_texto)
        self.assertEqual(livro["pagina"], 2)
        self.assertAlmostEqual(livro["progresso"], 0.75)

        # O caminho inverso: o computador muda, o celular enxerga.
        banco.definir_pagina(self.id_texto, 1)
        _status, dados = self.cliente.json(f"/api/livro/{self.id_texto}/posicao")
        self.assertEqual(dados["pagina"], 1)
        _status, meta = self.cliente.json(f"/api/livro/{self.id_texto}")
        self.assertEqual(meta["pagina"], 1)

    def test_olhar_o_celular_nao_volta_a_pagina_do_computador(self):
        banco = BancoBiblioteca()
        endereco = f"/api/livro/{self.id_texto}/posicao"
        self.addCleanup(banco.definir_pagina, self.id_texto, 0)
        banco.definir_pagina(self.id_texto, 3)
        # O celular parou na 1 (a do computador que ele conhece) e nao virou.
        status, dados = self.cliente.json(endereco, metodo="POST",
                                          corpo={"pagina": 1, "base": 1})
        self.assertEqual((status, dados["pagina"]), (200, 3))
        # Virou: vale a do celular.
        status, dados = self.cliente.json(endereco, metodo="POST",
                                          corpo={"pagina": 2, "base": 1})
        self.assertEqual((status, dados["pagina"]), (200, 2))
        self.assertEqual(banco.obter_livro(self.id_texto)["pagina_atual"], 2)

    def test_grifo_sem_o_computador_e_achado_pelas_palavras(self):
        from services.servidor_celular import ErroServidor, _reencontrar
        texto = "Uma linha nova.\nO sol nasceu cedo.\nO sol nasceu tarde."
        certo = texto.index("sol nasceu cedo")
        fim = certo + len("sol nasceu cedo")
        self.assertEqual(_reencontrar(texto, certo, fim, "sol nasceu cedo"), (certo, fim))
        self.assertEqual(_reencontrar(texto, 2, 17, "sol nasceu\ncedo"), (certo, fim))
        self.assertEqual(_reencontrar(texto, 2, 17, None), (2, 17))
        with self.assertRaises(ErroServidor):
            _reencontrar(texto, 2, 17, "a lua subiu")

    def test_posicao_invalida(self):
        endereco = f"/api/livro/{self.id_imagem}/posicao"
        status, dados = self.cliente.json(endereco, metodo="POST", corpo={"pagina": 999})
        self.assertEqual((status, dados["pagina"]), (200, 2))      # preso na ultima pagina
        self.assertEqual(BancoBiblioteca().obter_livro(self.id_imagem)["pagina_atual"], 2)
        for corpo in (b"nao e json", {"pagina": "x"}, {}, [1, 2]):
            status, dados = self.cliente.json(endereco, metodo="POST", corpo=corpo)
            self.assertEqual(status, 400, corpo)
            self.assertIn("erro", dados)
        status, _dados = self.cliente.json(endereco, metodo="POST", corpo={"pagina": 0},
                                           token=None)
        self.assertEqual(status, 403)
        self.assertEqual(BancoBiblioteca().obter_livro(self.id_imagem)["pagina_atual"], 2)
        status, dados = self.cliente.json("/api/livro/naoexiste/posicao", metodo="POST",
                                          corpo={"pagina": 1})
        self.assertEqual(status, 404)

    def test_aviso_quando_o_celular_muda_a_pagina(self):
        avisos = []
        self.servidor.ao_mudar_posicao = lambda id_livro, pagina: avisos.append((id_livro, pagina))
        try:
            endereco = f"/api/livro/{self.id_imagem}/posicao"
            self.cliente.json(endereco, metodo="POST", corpo={"pagina": 1})
            self.cliente.json(endereco, metodo="POST", corpo={"pagina": 1})   # nao mudou
        finally:
            self.servidor.ao_mudar_posicao = None
        self.assertEqual(avisos, [(self.id_imagem, 1)])

    # ---------------------------------------------------------------- estado
    def test_estado_conta_os_aparelhos(self):
        self.cliente.pedir("/api/estante")
        estado = self.servidor.estado()
        self.assertTrue(estado["ativo"])
        self.assertGreaterEqual(estado["dispositivos"], 1)
        self.assertEqual(estado["dispositivos"], len(estado["aparelhos"]))
        self.assertIsNotNone(estado["ultimo_acesso"])
        self.assertIsNone(estado["internet"])
        # Pedido recusado nao conta como aparelho conectado.
        outro = ServidorCelular(porta=0)
        outro.iniciar()
        try:
            Cliente(outro, parear=False).pedir("/", token=None)
            self.assertEqual(outro.estado()["dispositivos"], 0)
            self.assertEqual(outro.estado()["recusas"], 1)
        finally:
            outro.parar()


class MarcacoesTestes(unittest.TestCase):
    """Busca, marcadores, grifos e pastas: o que o celular le e grava alem da
    posicao, sempre nas mesmas tabelas do computador."""

    @classmethod
    def setUpClass(cls):
        cls.pasta = tempfile.mkdtemp(prefix="lumina_cel_")
        novo_banco(cls.pasta)
        cls._ocr_antes = MotorReflow.ocr_ativo
        MotorReflow.ocr_ativo = False
        cls.id_texto = cadastrar(criar_livro_de_texto(os.path.join(cls.pasta, "texto.pdf")))
        cls.id_outro = cadastrar(criar_livro_de_texto(os.path.join(cls.pasta, "outro.pdf"),
                                                      titulo="Outro Livro", capitulos=1))
        cls.id_imagem = cadastrar(criar_livro_so_imagem(os.path.join(cls.pasta, "album.pdf")))
        cls.servidor = ServidorCelular(porta=0)
        cls.servidor.iniciar()
        cls.cliente = Cliente(cls.servidor)

    @classmethod
    def tearDownClass(cls):
        cls.servidor.parar()
        MotorReflow.ocr_ativo = cls._ocr_antes
        sqlite_db.fechar_conexao()

    def _blocos(self, pagina):
        _status, dados = self.cliente.json(
            f"/api/livro/{self.id_texto}/paginas?de={pagina}&ate={pagina}")
        return dados["paginas"][0]["blocos"]

    def _grifar(self, corpo, id_livro=None):
        return self.cliente.json(f"/api/livro/{id_livro or self.id_texto}/grifo",
                                 metodo="POST", corpo=corpo)

    # ----------------------------------------------------------------- busca
    def test_busca_ignora_acento_e_maiuscula(self):
        status, dados = self.cliente.json(
            f"/api/livro/{self.id_texto}/busca?q=TAO%20CONFORTAVEL")
        self.assertEqual(status, 200)
        self.assertEqual(dados["paginas"], 4)
        self.assertIsNone(dados["proxima"])
        self.assertGreaterEqual(len(dados["resultados"]), 8)
        self.assertEqual({achado["p"] for achado in dados["resultados"]}, {0, 1, 2, 3})
        for achado in dados["resultados"]:
            self.assertEqual(achado["x"], "tão confortável")
            self.assertTrue(achado["a"].endswith("precisa ser "))
            self.assertTrue(achado["d"].startswith(" quanto no computador"))
        # `i` e a ordem da ocorrencia dentro da pagina: o celular a usa para
        # destacar a ocorrencia certa.
        da_primeira = [achado["i"] for achado in dados["resultados"] if achado["p"] == 0]
        self.assertEqual(da_primeira, list(range(len(da_primeira))))

    def test_busca_em_lotes(self):
        antes = servidor_celular._MAX_ACHADOS_POR_PEDIDO
        servidor_celular._MAX_ACHADOS_POR_PEDIDO = 1
        try:
            vistos, de, pedidos = [], 0, 0
            while de is not None:
                status, dados = self.cliente.json(
                    f"/api/livro/{self.id_texto}/busca?q=emenda&de={de}")
                self.assertEqual(status, 200)
                vistos.extend(achado["p"] for achado in dados["resultados"])
                de = dados["proxima"]
                pedidos += 1
                self.assertLess(pedidos, 10)
        finally:
            servidor_celular._MAX_ACHADOS_POR_PEDIDO = antes
        self.assertEqual(vistos, [1, 3])
        self.assertGreater(pedidos, 1)

    def test_busca_sem_resultado_e_pedido_invalido(self):
        status, dados = self.cliente.json(f"/api/livro/{self.id_texto}/busca?q=xilofone")
        self.assertEqual((status, dados["resultados"], dados["proxima"]), (200, [], None))
        for consulta in ("q=a", "q=", "q=%20%20", "q=emenda&de=-1", "q=emenda&de=x",
                         "q=emenda&de=99"):
            status, dados = self.cliente.json(f"/api/livro/{self.id_texto}/busca?{consulta}")
            self.assertEqual(status, 400, consulta)
            self.assertIn("erro", dados)
        status, _dados = self.cliente.json("/api/livro/naoexiste/busca?q=emenda")
        self.assertEqual(status, 404)
        status, _dados = self.cliente.json(f"/api/livro/{self.id_texto}/busca?q=emenda",
                                           token=None)
        self.assertEqual(status, 403)

    def test_dobrar_mantem_o_tamanho(self):
        self.assertEqual(servidor_celular._dobrar("Ação, CORAÇÃO e Ênfase"),
                         "acao, coracao e enfase")
        for texto in ("Straße ﬁm Ǆ İstanbul", "ÀÉÎÕÜÇ ñ", "sem acento"):
            self.assertEqual(len(servidor_celular._dobrar(texto)), len(texto), texto)

    def test_trecho_da_busca_nao_corta_palavra(self):
        plano = "palavra " * 30 + "achado" + " palavra" * 30
        antes, achado, depois = servidor_celular._trecho_de_busca(plano, plano.index("achado"), 6)
        self.assertEqual(achado, "achado")
        self.assertTrue(antes.startswith("…palavra "))
        self.assertTrue(depois.endswith(" palavra…"))

    # ------------------------------------------------------------ marcadores
    def test_marcador_e_o_mesmo_do_computador(self):
        banco = BancoBiblioteca()
        endereco = f"/api/livro/{self.id_texto}/marcador"
        avisos = []
        self.servidor.ao_mudar_marcacoes = lambda id_livro, pagina: avisos.append((id_livro, pagina))
        try:
            for _ in range(2):                   # repetir o pedido da no mesmo
                status, dados = self.cliente.json(endereco, metodo="POST",
                                                  corpo={"pagina": 2, "marcado": True})
                self.assertEqual((status, dados["marcado"]), (200, True))
                self.assertEqual([m["p"] for m in dados["marcadores"]], [2])
            self.assertTrue(banco.eh_favorito(self.id_texto, 2))

            # O caminho inverso: marcado no computador, aparece no celular.
            banco.alternar_favorito(self.id_texto, 0)
            status, dados = self.cliente.json(f"/api/livro/{self.id_texto}/marcacoes")
            self.assertEqual(status, 200)
            self.assertEqual([m["p"] for m in dados["marcadores"]], [0, 2])

            for _ in range(2):
                status, dados = self.cliente.json(endereco, metodo="POST",
                                                  corpo={"pagina": 2, "marcado": False})
                self.assertEqual((status, dados["marcado"]), (200, False))
            self.assertFalse(banco.eh_favorito(self.id_texto, 2))
            self.assertEqual([p for p, _rotulo in banco.listar_favoritos(self.id_texto)], [0])
        finally:
            self.servidor.ao_mudar_marcacoes = None
            banco.remover_favorito(self.id_texto, 0)
        # Avisa so quando muda de verdade.
        self.assertEqual(avisos, [(self.id_texto, 2), (self.id_texto, 2)])

    def test_marcador_invalido(self):
        endereco = f"/api/livro/{self.id_texto}/marcador"
        for corpo in (b"nao e json", {}, {"pagina": "x"}, {"pagina": -1}, {"pagina": 4}, [1]):
            status, dados = self.cliente.json(endereco, metodo="POST", corpo=corpo)
            self.assertEqual(status, 400, corpo)
            self.assertIn("erro", dados)
        status, _dados = self.cliente.json(endereco)
        self.assertEqual(status, 405)
        status, _dados = self.cliente.json(endereco, metodo="POST", corpo={"pagina": 1},
                                           token=None)
        self.assertEqual(status, 403)
        status, _dados = self.cliente.json("/api/livro/naoexiste/marcador", metodo="POST",
                                           corpo={"pagina": 0})
        self.assertEqual(status, 404)
        self.assertEqual(BancoBiblioteca().listar_favoritos(self.id_texto), [])

    def test_marcacoes_trazem_grifos_e_notas_do_computador(self):
        banco = BancoBiblioteca()
        id_grifo = banco.adicionar_grifo(self.id_outro, 1, 3, 9, "trecho", "verde")
        banco.salvar_nota(self.id_outro, 0, "Rever este capítulo.")
        status, dados = self.cliente.json(f"/api/livro/{self.id_outro}/marcacoes")
        self.assertEqual(status, 200)
        self.assertEqual(dados["marcadores"], [])
        self.assertEqual(dados["notas"], [{"p": 0, "x": "Rever este capítulo."}])
        self.assertEqual(len(dados["grifos"]), 1)
        grifo = dados["grifos"][0]
        self.assertEqual((grifo["p"], grifo["a"], grifo["b"], grifo["cor"], grifo["x"]),
                         (1, 3, 9, "verde", "trecho"))
        if id_grifo is not None:
            self.assertEqual(grifo["id"], id_grifo)
        status, _dados = self.cliente.json("/api/livro/naoexiste/marcacoes")
        self.assertEqual(status, 404)
        status, _dados = self.cliente.json(f"/api/livro/{self.id_outro}/marcacoes",
                                           metodo="POST", corpo={})
        self.assertEqual(status, 405)

    # ---------------------------------------------------------------- grifos
    def test_posicoes_dos_blocos_no_texto_do_computador(self):
        """`o` de cada bloco + a posicao dentro dele = posicao no texto em que
        o computador guarda os grifos; o servidor devolve o trecho de la."""
        primeira = self._blocos(0)
        self.assertEqual(primeira[0]["o"], 0)
        self.assertEqual(primeira[1]["o"], len(primeira[0]["x"]) + 1)

        # Na segunda pagina ha codigo (com a linha do nome da linguagem) e
        # figura (4 caracteres) no caminho: e onde a conta poderia desandar.
        blocos = self._blocos(1)
        tipos = [bloco["t"] for bloco in blocos]
        depois_da_figura = next(bloco for bloco in blocos[tipos.index("imagem"):]
                                if bloco["t"] == "paragrafo")
        codigo = blocos[tipos.index("codigo")]
        casos = [(blocos[0], "sem que o leitor perceba"), (codigo, "total = a + b"),
                 (depois_da_figura, "tão confortável quanto")]
        try:
            for bloco, trecho in casos:
                inicio = bloco["o"] + bloco["x"].index(trecho)
                status, dados = self._grifar({"pagina": 1, "inicio": inicio,
                                              "fim": inicio + len(trecho), "cor": "azul"})
                self.assertEqual(status, 200, trecho)
                criado = [g for g in dados["grifos"] if g["a"] == inicio]
                self.assertEqual(len(criado), 1, trecho)
                self.assertEqual((criado[0]["x"], criado[0]["b"], criado[0]["cor"]),
                                 (trecho, inicio + len(trecho), "azul"))
            gravados = BancoBiblioteca().listar_grifos(self.id_texto, 1)
            self.assertEqual(sorted(g["trecho"] for g in gravados),
                             sorted(trecho for _bloco, trecho in casos))
        finally:
            for grifo in BancoBiblioteca().listar_grifos(self.id_texto, 1):
                BancoBiblioteca().remover_grifo_por_id(grifo["id_grifo"])

    def test_grifo_cria_troca_a_cor_e_apaga(self):
        banco = BancoBiblioteca()
        bloco = self._blocos(2)[1]
        frase = "o servidor entrega o texto"
        inicio = bloco["o"] + bloco["x"].index(frase)
        fim = inicio + len(frase)
        avisos = []
        self.servidor.ao_mudar_marcacoes = lambda id_livro, pagina: avisos.append(pagina)
        try:
            # Espacos nas pontas da selecao nao entram no grifo.
            status, dados = self._grifar({"pagina": 2, "inicio": inicio - 1, "fim": fim + 1})
            self.assertEqual(status, 200)
            self.assertEqual([(g["a"], g["b"], g["cor"], g["x"]) for g in dados["grifos"]],
                             [(inicio, fim, "padrao", frase)])
            id_grifo = dados["grifos"][0]["id"]

            # Selecao maior por cima, noutra cor: o grifo antigo continua o
            # mesmo (so muda de cor) e o novo entra apenas nos vaos.
            status, dados = self._grifar({"pagina": 2, "inicio": inicio - 4, "fim": fim + 9,
                                          "cor": "verde"})
            self.assertEqual(status, 200)
            grifos = sorted(dados["grifos"], key=lambda g: g["a"])
            self.assertEqual(len(grifos), 3)
            self.assertEqual({g["cor"] for g in grifos}, {"verde"})
            self.assertEqual(grifos[1]["id"], id_grifo)
            self.assertEqual((grifos[0]["b"], grifos[2]["a"]), (inicio, fim))
            self.assertEqual("".join(g["x"] for g in grifos).replace(" ", ""),
                             bloco["x"][inicio - 4 - bloco["o"]:fim + 9 - bloco["o"]]
                             .replace(" ", ""))

            status, dados = self._grifar({"pagina": 2, "id": id_grifo, "cor": "laranja"})
            self.assertEqual(status, 200)
            self.assertEqual(next(g for g in dados["grifos"] if g["id"] == id_grifo)["cor"],
                             "laranja")
            # Cor desconhecida cai na padrao, como no computador.
            status, dados = self._grifar({"pagina": 2, "id": id_grifo, "cor": "roxo-neon"})
            self.assertEqual(next(g for g in dados["grifos"] if g["id"] == id_grifo)["cor"],
                             "padrao")

            status, dados = self._grifar({"pagina": 2, "id": id_grifo, "apagar": True})
            self.assertEqual(status, 200)
            self.assertNotIn(id_grifo, [g["id"] for g in dados["grifos"]])
            self.assertEqual(len(banco.listar_grifos(self.id_texto, 2)), 2)
            status, _dados = self._grifar({"pagina": 2, "id": id_grifo, "apagar": True})
            self.assertEqual(status, 404)
            self.assertEqual(avisos, [2] * 5)
        finally:
            self.servidor.ao_mudar_marcacoes = None
            for grifo in banco.listar_grifos(self.id_texto, 2):
                banco.remover_grifo_por_id(grifo["id_grifo"])

    def test_grifo_de_outro_livro_ou_pagina_nao_e_tocado(self):
        banco = BancoBiblioteca()
        banco.adicionar_grifo(self.id_outro, 0, 0, 8, "Capítulo", "azul")
        id_alheio = banco.listar_grifos(self.id_outro, 0)[0]["id_grifo"]
        try:
            for corpo, id_livro in (({"pagina": 0, "id": id_alheio, "apagar": True}, self.id_texto),
                                    ({"pagina": 1, "id": id_alheio, "apagar": True}, self.id_outro),
                                    ({"pagina": 0, "id": id_alheio, "cor": "verde"}, self.id_texto)):
                status, dados = self._grifar(corpo, id_livro)
                self.assertEqual(status, 404, corpo)
                self.assertIn("erro", dados)
            grifo = banco.listar_grifos(self.id_outro, 0)[0]
            self.assertEqual((grifo["id_grifo"], grifo["cor"]), (id_alheio, "azul"))
        finally:
            banco.remover_grifo_por_id(id_alheio)

    def test_grifo_invalido(self):
        for corpo in (b"nao e json", {}, {"pagina": 0}, {"pagina": 0, "inicio": "a", "fim": 3},
                      {"pagina": 0, "inicio": 5, "fim": 5}, {"pagina": 0, "inicio": 9, "fim": 2},
                      {"pagina": 99, "inicio": 0, "fim": 5}, {"pagina": 0, "id": "x"},
                      {"pagina": 0, "inicio": 10 ** 7, "fim": 10 ** 7 + 5}):
            status, dados = self._grifar(corpo)
            self.assertEqual(status, 400, corpo)
            self.assertIn("erro", dados)
        status, dados = self._grifar({"pagina": 0, "inicio": 0, "fim": 5}, self.id_imagem)
        self.assertEqual(status, 400)
        self.assertIn("imagem", dados["erro"])
        status, _dados = self.cliente.json(f"/api/livro/{self.id_texto}/grifo")
        self.assertEqual(status, 405)
        status, _dados = self.cliente.json(f"/api/livro/{self.id_texto}/grifo", metodo="POST",
                                           corpo={"pagina": 0, "inicio": 0, "fim": 5}, token=None)
        self.assertEqual(status, 403)
        self.assertEqual(BancoBiblioteca().paginas_com_grifo(self.id_texto) or [], [])

    # ----------------------------------------------------------------- notas
    def _anotar(self, corpo, id_livro=None, **opcoes):
        return self.cliente.json(f"/api/livro/{id_livro or self.id_texto}/nota",
                                 metodo="POST", corpo=corpo, **opcoes)

    def test_nota_escrita_no_celular_e_a_mesma_do_computador(self):
        banco = BancoBiblioteca()
        avisos = []
        self.servidor.ao_mudar_marcacoes = lambda id_livro, pagina: avisos.append((id_livro, pagina))
        try:
            for _ in range(2):                   # repetir o pedido da no mesmo
                status, dados = self._anotar({"pagina": 1, "texto": "  Reler a definição.\n"})
                self.assertEqual(status, 200)
                self.assertEqual((dados["pagina"], dados["texto"]), (1, "Reler a definição."))
                self.assertEqual(dados["notas"], [{"p": 1, "x": "Reler a definição."}])
            self.assertEqual(banco.obter_nota(self.id_texto, 1), "Reler a definição.")
            self.assertEqual(banco.estado_da_pagina(self.id_texto, 1), (False, True))

            # Trocar o texto, com acento e quebra de linha.
            status, dados = self._anotar({"pagina": 1, "texto": "Linha um.\nLinha dois: ação."})
            self.assertEqual(status, 200)
            self.assertEqual(banco.obter_nota(self.id_texto, 1), "Linha um.\nLinha dois: ação.")

            # O caminho inverso: escrita no computador, aparece no celular.
            banco.salvar_nota(self.id_texto, 3, "Do computador.")
            _status, dados = self.cliente.json(f"/api/livro/{self.id_texto}/marcacoes")
            self.assertEqual(dados["notas"], [{"p": 1, "x": "Linha um.\nLinha dois: ação."},
                                              {"p": 3, "x": "Do computador."}])

            # Texto vazio apaga (e apagar o que ja nao existe nao avisa ninguem).
            for _ in range(2):
                status, dados = self._anotar({"pagina": 1, "texto": "   "})
                self.assertEqual((status, dados["texto"]), (200, ""))
            self.assertEqual(banco.obter_nota(self.id_texto, 1), "")
            self.assertEqual([p for p, _nota in banco.listar_notas(self.id_texto)], [3])
        finally:
            self.servidor.ao_mudar_marcacoes = None
            banco.salvar_nota(self.id_texto, 1, "")
            banco.salvar_nota(self.id_texto, 3, "")
        # Avisa o computador so quando a nota muda de verdade.
        self.assertEqual(avisos, [(self.id_texto, 1)] * 3)

    def test_nota_escrita_sem_o_computador_nao_apaga_a_que_mudou_la(self):
        """`base` e a nota que o celular conhecia quando escreveu sem o
        computador por perto. Se ela mudou la nesse meio tempo, ficam as duas."""
        banco = BancoBiblioteca()
        try:
            # Ninguem mexeu no computador: a nota do celular entra no lugar.
            banco.salvar_nota(self.id_texto, 2, "Antiga.")
            status, dados = self._anotar({"pagina": 2, "texto": "Nova.", "base": "Antiga."})
            self.assertEqual((status, dados["texto"]), (200, "Nova."))
            # Mudou no computador: nada se perde.
            banco.salvar_nota(self.id_texto, 2, "Mudada no computador.")
            status, dados = self._anotar({"pagina": 2, "texto": "Do celular.", "base": "Nova."})
            self.assertEqual(status, 200)
            self.assertEqual(banco.obter_nota(self.id_texto, 2),
                             "Mudada no computador.\n\nDo celular.")
            # Apagada no celular, mas mudada no computador: a do computador fica.
            banco.salvar_nota(self.id_texto, 2, "Outra do computador.")
            status, dados = self._anotar({"pagina": 2, "texto": "", "base": "Nova."})
            self.assertEqual((status, dados["texto"]), (200, "Outra do computador."))
            self.assertEqual(banco.obter_nota(self.id_texto, 2), "Outra do computador.")
            # Sem nota no computador, `base` nao atrapalha.
            banco.salvar_nota(self.id_texto, 2, "")
            status, dados = self._anotar({"pagina": 2, "texto": "Primeira.", "base": ""})
            self.assertEqual(banco.obter_nota(self.id_texto, 2), "Primeira.")
            # Repetir o mesmo pedido (Wi-Fi ruim) nao duplica o texto.
            status, dados = self._anotar({"pagina": 2, "texto": "Primeira.", "base": ""})
            self.assertEqual(banco.obter_nota(self.id_texto, 2), "Primeira.")
        finally:
            banco.salvar_nota(self.id_texto, 2, "")

    def test_nota_invalida(self):
        grande = "x" * (servidor_celular._MAX_NOTA + 1)
        for corpo in (b"nao e json", {}, {"texto": "sem pagina"}, {"pagina": "x", "texto": "a"},
                      {"pagina": -1, "texto": "a"}, {"pagina": 4, "texto": "a"},
                      {"pagina": 0, "texto": 5}, {"pagina": 0, "texto": ["a"]},
                      {"pagina": 0, "texto": "a", "base": 3}, {"pagina": 0, "texto": grande}, [1]):
            status, dados = self._anotar(corpo)
            self.assertEqual(status, 400, str(corpo)[:60])
            self.assertIn("erro", dados)
        status, _dados = self.cliente.json(f"/api/livro/{self.id_texto}/nota")
        self.assertEqual(status, 405)
        status, _dados = self._anotar({"pagina": 0, "texto": "sem chave"}, token=None)
        self.assertEqual(status, 403)
        status, _dados = self._anotar({"pagina": 0, "texto": "a"}, id_livro="naoexiste")
        self.assertEqual(status, 404)
        self.assertEqual(BancoBiblioteca().listar_notas(self.id_texto), [])

    # ---------------------------------------------------------------- pastas
    def test_estante_traz_as_pastas(self):
        from database.pastas import BancoPastas
        pastas = BancoPastas()
        estudos = pastas.criar("Estudos")
        provas = pastas.criar("Provas", estudos)
        pastas.definir_pasta_do_livro(self.id_outro, provas)
        try:
            status, dados = self.cliente.json("/api/estante")
            self.assertEqual(status, 200)
            self.assertEqual([(p["id"], p["nome"], p["pai"], p["nivel"]) for p in dados["pastas"]],
                             [(estudos, "Estudos", None, 0), (provas, "Provas", estudos, 1)])
            livros = {livro["id"]: livro for livro in dados["livros"]}
            self.assertEqual(livros[self.id_outro]["pasta"], provas)
            self.assertIsNone(livros[self.id_texto]["pasta"])
        finally:
            pastas.definir_pasta_do_livro(self.id_outro, None)
            pastas.excluir(provas)
            pastas.excluir(estudos)


class RevisaoTestes(unittest.TestCase):
    """Cartoes de revisao no celular: a fila e o agendamento sao os de
    services/revisao.py, os mesmos da janela "Revisao" do computador."""

    @classmethod
    def setUpClass(cls):
        cls.pasta = tempfile.mkdtemp(prefix="lumina_cel_")
        novo_banco(cls.pasta)
        cls._ocr_antes = MotorReflow.ocr_ativo
        MotorReflow.ocr_ativo = False
        cls.id_texto = cadastrar(criar_livro_de_texto(os.path.join(cls.pasta, "texto.pdf")))
        cls.servidor = ServidorCelular(porta=0)
        cls.servidor.iniciar()
        cls.cliente = Cliente(cls.servidor)

    @classmethod
    def tearDownClass(cls):
        cls.servidor.parar()
        MotorReflow.ocr_ativo = cls._ocr_antes
        sqlite_db.fechar_conexao()

    def setUp(self):
        with sqlite_db.conexao() as conn:
            conn.execute("DELETE FROM cartoes_revisao")
            conn.execute("DELETE FROM grifos")
            conn.execute("DELETE FROM anotacoes")

    def _responder(self, corpo, **opcoes):
        return self.cliente.json("/api/revisao/responder", metodo="POST", corpo=corpo, **opcoes)

    def test_grifo_vira_cartao_e_aparece_no_celular(self):
        from services import revisao
        banco = BancoBiblioteca()
        status, dados = self.cliente.json("/api/revisao")
        self.assertEqual((status, dados), (200, {"pendentes": 0, "cartoes": []}))

        # Grifo feito no computador, com nota na pagina: frente e verso.
        id_grifo = banco.adicionar_grifo(self.id_texto, 2, 0, 12, "Trecho grifado", "verde")
        banco.salvar_nota(self.id_texto, 2, "Por que isto importa.")
        id_livre = revisao.criar_cartao_livre("Pergunta solta?", "Resposta solta.")
        futuro = revisao.criar_cartao_livre("So amanha", "")
        revisao.registrar_resposta(futuro, 4)        # ja respondido hoje: sai da fila

        # A estante ja traz a contagem (o grifo novo vira cartao ali mesmo).
        _status, estante = self.cliente.json("/api/estante")
        self.assertEqual(estante["revisao"], 2)

        status, dados = self.cliente.json("/api/revisao")
        self.assertEqual((status, dados["pendentes"]), (200, 2))
        cartoes = {cartao["frente"]: cartao for cartao in dados["cartoes"]}
        self.assertEqual(set(cartoes), {"Trecho grifado", "Pergunta solta?"})
        do_grifo = cartoes["Trecho grifado"]
        self.assertEqual((do_grifo["verso"], do_grifo["livro"], do_grifo["pagina"], do_grifo["novo"]),
                         ("Por que isto importa.", self.id_texto, 2, True))
        self.assertEqual(do_grifo["titulo"], "Livro de Teste do Celular")
        self.assertEqual(do_grifo["id"], revisao.criar_cartao_de_grifo(id_grifo))
        livre = cartoes["Pergunta solta?"]
        self.assertEqual((livre["id"], livre["verso"], livre["livro"], livre["pagina"]),
                         (id_livre, "Resposta solta.", None, None))
        # A mesma fila, na mesma ordem, que a janela do computador monta.
        self.assertEqual([cartao["id"] for cartao in dados["cartoes"]],
                         [cartao.id_cartao for cartao in revisao.cartoes_para_hoje(limite=50)])

    def test_resposta_usa_o_agendamento_do_computador(self):
        import datetime
        from services import revisao
        ids = [revisao.criar_cartao_livre(f"Cartão {n}", "verso") for n in range(4)]
        gemeo = revisao.criar_cartao_livre("Gêmeo", "verso")
        avisos = []
        self.servidor.ao_mudar_revisao = avisos.append
        hoje = datetime.date.today()
        try:
            for id_cartao, nota in zip(ids, (1, 3, 4, 5)):
                status, dados = self._responder({"cartao": id_cartao, "nota": nota})
                self.assertEqual(status, 200, nota)
                cartao = revisao.obter_cartao(id_cartao)
                # O que o SM-2 do computador daria para a mesma nota.
                esperado = revisao.calcular_sm2(revisao.FACILIDADE_INICIAL, 0, 0, nota)
                self.assertEqual((cartao.facilidade, cartao.intervalo_dias, cartao.repeticoes),
                                 esperado, nota)
                self.assertEqual(cartao.ultima_revisao, hoje.isoformat())
                self.assertEqual(dados["proxima"],
                                 (hoje + datetime.timedelta(days=esperado[1])).isoformat())
                self.assertEqual((dados["cartao"], dados["intervalo"]), (id_cartao, esperado[1]))
            # Igual a responder no computador.
            revisao.registrar_resposta(gemeo, 5)
            do_celular, do_computador = revisao.obter_cartao(ids[3]), revisao.obter_cartao(gemeo)
            self.assertEqual((do_celular.facilidade, do_celular.proxima_revisao),
                             (do_computador.facilidade, do_computador.proxima_revisao))
        finally:
            self.servidor.ao_mudar_revisao = None
        # O computador e avisado a cada resposta, com quantos ainda faltam hoje.
        self.assertEqual(avisos, [4, 3, 2, 1])
        self.assertEqual(dados["pendentes"], 1)
        self.assertEqual(self.cliente.json("/api/revisao")[1]["pendentes"], 0)

    def test_resposta_invalida(self):
        from services import revisao
        id_cartao = revisao.criar_cartao_livre("Frente", "Verso")
        avisos = []
        self.servidor.ao_mudar_revisao = avisos.append
        try:
            for corpo in (b"nao e json", {}, {"cartao": id_cartao}, {"nota": 4},
                          {"cartao": id_cartao, "nota": 6}, {"cartao": id_cartao, "nota": -1},
                          {"cartao": id_cartao, "nota": "4"}, {"cartao": str(id_cartao), "nota": 4},
                          {"cartao": id_cartao, "nota": True}, {"cartao": id_cartao, "nota": 4.5},
                          [id_cartao, 4]):
                status, dados = self._responder(corpo)
                self.assertEqual(status, 400, str(corpo))
                self.assertIn("erro", dados)
            status, _dados = self._responder({"cartao": 987654, "nota": 4})
            self.assertEqual(status, 404)
            self.assertEqual(self.cliente.json("/api/revisao/responder")[0], 405)
            self.assertEqual(self.cliente.json("/api/revisao", metodo="POST", corpo={})[0], 405)
            # Sem chave nao le nem responde.
            self.assertEqual(self.cliente.json("/api/revisao", token=None)[0], 403)
            self.assertEqual(self._responder({"cartao": id_cartao, "nota": 4}, token=None)[0], 403)
        finally:
            self.servidor.ao_mudar_revisao = None
        cartao = revisao.obter_cartao(id_cartao)
        self.assertTrue(cartao.novo)
        self.assertEqual(avisos, [])
        # Resposta recusada nao entra no historico de respostas.
        with sqlite_db.conexao() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM historico_revisao "
                                          "WHERE id_cartao = ?", (id_cartao,)).fetchone()[0], 0)

    def test_resposta_do_celular_entra_no_historico(self):
        """O historico que treina o agendamento pessoal recebe as respostas
        do celular pelo mesmo caminho das do computador, com o estado do
        cartao ANTES da resposta."""
        import datetime
        from services import revisao
        id_cartao = revisao.criar_cartao_livre("Pergunta do celular?", "Resposta.")
        ontem = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
        with sqlite_db.conexao() as conn:
            # Revisado ontem (acerto na 1a vez): hoje e a 2a revisao.
            conn.execute("UPDATE cartoes_revisao SET facilidade = 2.6, intervalo_dias = 1, "
                         "repeticoes = 1, ultima_revisao = ?, proxima_revisao = ? "
                         "WHERE id_cartao = ?", (ontem, datetime.date.today().isoformat(),
                                                 id_cartao))
        status, dados = self._responder({"cartao": id_cartao, "nota": 4})
        self.assertEqual(status, 200)
        self.assertEqual(dados["intervalo"], 6)                # SM-2: 1 -> 6 dias
        with sqlite_db.conexao() as conn:
            linhas = conn.execute("SELECT * FROM historico_revisao WHERE id_cartao = ?",
                                  (id_cartao,)).fetchall()
        self.assertEqual(len(linhas), 1)
        linha = linhas[0]
        self.assertEqual((linha["data"], linha["nota"], linha["dias_desde_anterior"],
                          linha["intervalo_agendado"], linha["intervalo_sm2"],
                          linha["repeticoes_antes"], linha["erros_antes"],
                          linha["intervalo_novo"], linha["agendamento"]),
                         (datetime.date.today().isoformat(), 4, 1, 1, 1, 1, 0, 6, "sm2"))
        self.assertAlmostEqual(linha["facilidade_antes"], 2.6)


class EncerramentoTestes(unittest.TestCase):

    def setUp(self):
        self.pasta = tempfile.mkdtemp(prefix="lumina_cel_")
        novo_banco(self.pasta)

    def tearDown(self):
        sqlite_db.fechar_conexao()

    def test_desligado_ate_iniciar_e_para_de_verdade(self):
        servidor = ServidorCelular(porta=0)
        self.assertFalse(servidor.ativo)
        self.assertIsNone(servidor.url)
        self.assertIsNone(servidor.estado()["url"])

        servidor.iniciar()
        porta = servidor.porta
        cliente = Cliente(servidor)
        self.assertEqual(cliente.pedir("/api/estante")[0], 200)
        self.assertEqual(servidor.iniciar(), servidor.url)       # ligar duas vezes nao duplica

        # Conexao keep-alive aberta: parar tem de derruba-la tambem.
        aberta = socket.create_connection(("127.0.0.1", porta), timeout=5)
        servidor.parar()
        self.assertFalse(servidor.ativo)
        self.assertIsNone(servidor.url)
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", porta), timeout=2).close()
        try:
            aberta.sendall(b"GET /api/estante HTTP/1.1\r\nHost: x\r\nCookie: " +
                           cliente.cookie.encode() + b"\r\n\r\n")
            resposta = aberta.recv(200)
            # Fechada sem resposta ou, no maximo, um 503: dado nenhum sai.
            self.assertTrue(resposta == b"" or resposta.startswith(b"HTTP/1.1 503"), resposta)
        except OSError:
            pass                                    # derrubada: e o esperado
        finally:
            aberta.close()
        servidor.parar()                            # parar de novo nao e erro

    def test_desconectar_todos_e_religar(self):
        servidor = ServidorCelular(porta=0)
        servidor.iniciar()
        try:
            antigo = Cliente(servidor)
            _endereco, pendente = servidor.endereco_com_convite(servidor.url)
            self.assertEqual(antigo.pedir("/api/estante")[0], 200)
            self.assertEqual(servidor.desconectar_todos(), 1)
            self.assertEqual(antigo.pedir("/api/estante")[0], 403)
            # O convite que estava na tela morre junto.
            self.assertEqual(Cliente(servidor, parear=False).pedir("/?c=" + pendente)[0], 403)
            novo = Cliente(servidor)
            self.assertEqual(novo.pedir("/api/estante")[0], 200)
        finally:
            servidor.parar()
        # Desligar e ligar de novo nao desfaz o pareamento.
        servidor.iniciar()
        try:
            novo.porta = servidor.porta
            self.assertEqual(novo.pedir("/api/estante")[0], 200)
        finally:
            servidor.parar()

    def test_porta_ocupada_cai_em_outra(self):
        ocupante = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        ocupante.bind(("0.0.0.0", 0))
        ocupante.listen(1)
        try:
            servidor = ServidorCelular(porta=ocupante.getsockname()[1])
            servidor.iniciar()
            try:
                self.assertNotEqual(servidor.porta, ocupante.getsockname()[1])
                self.assertEqual(Cliente(servidor).pedir("/api/estante")[0], 200)
            finally:
                servidor.parar()
        finally:
            ocupante.close()

    def test_aparelhos_valem_de_uma_sessao_para_a_outra(self):
        """A lista de aparelhos e guardada por quem cria o servidor
        (ui/celular.py, no cofre): reabrir o Lumina nao desfaz o pareamento."""
        guardado = []
        primeiro = ServidorCelular(aparelhos=RegistroDeAparelhos(ao_gravar=guardado.append),
                                   porta=0)
        primeiro.iniciar()
        try:
            celular = Cliente(primeiro)
        finally:
            primeiro.parar()
        self.assertTrue(guardado)
        segundo = ServidorCelular(aparelhos=RegistroDeAparelhos(guardado[-1]), porta=0)
        segundo.iniciar()
        try:
            celular.porta = segundo.porta
            self.assertEqual(celular.pedir("/api/estante")[0], 200)
        finally:
            segundo.parar()
        # Outro Lumina (outro segredo) nao aceita a chave deste.
        terceiro = ServidorCelular(porta=0)
        terceiro.iniciar()
        try:
            celular.porta = terceiro.porta
            self.assertEqual(celular.pedir("/api/estante")[0], 403)
        finally:
            terceiro.parar()


class _Relogio:
    """Relogio de mentira: o teste adianta as horas."""

    def __init__(self):
        self.agora = 1_800_000_000.0

    def __call__(self):
        return self.agora

    def passar(self, segundos):
        self.agora += segundos


class AparelhosTestes(unittest.TestCase):
    """As regras de quem entra (services/aparelhos.py), sem rede."""

    def setUp(self):
        self.relogio = _Relogio()
        self.gravacoes = []
        self.eventos = []
        self.registro = RegistroDeAparelhos(ao_gravar=self.gravacoes.append,
                                            relogio=self.relogio)
        self.registro.ao_evento = lambda tipo, aparelho: self.eventos.append(
            (tipo, aparelho["nome"]))

    def parear(self, agente=Cliente.ANDROID, origem=REDE):
        aparelho, chave = self.registro.parear(self.registro.novo_convite(origem), agente,
                                               "10.0.0.5", origem)
        return aparelho, chave

    def test_convite_vale_uma_vez_e_por_dez_minutos(self):
        codigo = self.registro.novo_convite()
        self.assertTrue(self.registro.convite_vale(codigo))
        self.assertIsNone(self.registro.parear("outro-codigo-qualquer"))
        self.assertIsNotNone(self.registro.parear(codigo, Cliente.IPHONE))
        self.assertIsNone(self.registro.parear(codigo, Cliente.IPHONE))
        self.assertEqual(self.eventos, [("pareado", "iPhone")])

        vencido = self.registro.novo_convite()
        self.relogio.passar(registro_de_aparelhos.VALIDADE_CONVITE + 1)
        self.assertFalse(self.registro.convite_vale(vencido))
        self.assertIsNone(self.registro.parear(vencido))
        self.assertEqual(len(self.registro.listar()), 1)

    def test_convite_de_uma_via_nao_pareia_pela_outra(self):
        do_wifi = self.registro.novo_convite(REDE)
        self.assertIsNone(self.registro.parear(do_wifi, origem=INTERNET))
        self.assertTrue(self.registro.convite_vale(do_wifi))          # nao foi gasto
        de_fora = self.registro.novo_convite(INTERNET)
        self.assertIsNone(self.registro.parear(de_fora, origem=REDE))
        aparelho, chave = self.registro.parear(de_fora, origem=INTERNET)
        self.assertEqual(aparelho["origem"], INTERNET)
        # A chave tambem nao atravessa de uma via para a outra.
        self.assertEqual(self.registro.conferir(chave, REDE)[0], "invalido")
        self.assertEqual(self.registro.conferir(chave, INTERNET)[0], "ok")

    def test_nomes_repetidos_ganham_numero(self):
        nomes = [self.parear(Cliente.IPHONE)[0]["nome"] for _ in range(3)]
        self.assertEqual(nomes, ["iPhone", "iPhone 2", "iPhone 3"])

    def test_a_chave_troca_sozinha(self):
        _aparelho, chave = self.parear()
        self.assertEqual(self.registro.conferir(chave), ("ok", unittest.mock.ANY, None))
        self.relogio.passar(registro_de_aparelhos.PERIODO_DE_TROCA + 1)
        # Hora de trocar: a resposta leva a chave seguinte.
        estado, _ap, nova = self.registro.conferir(chave)
        self.assertEqual(estado, "ok")
        self.assertNotEqual(nova, chave)
        # A oferta pode se perder no caminho: a atual segue valendo, e a
        # oferta se repete -- sempre a mesma.
        self.assertEqual(self.registro.conferir(chave)[2], nova)
        # O aparelho usou a nova: troca confirmada.
        estado, aparelho, outra = self.registro.conferir(nova)
        self.assertEqual((estado, outra, aparelho["serie"]), ("ok", None, 1))
        # Pedidos que ja estavam a caminho com a anterior ainda passam.
        self.relogio.passar(30)
        estado, _ap, lembrete = self.registro.conferir(chave)
        self.assertEqual((estado, lembrete), ("ok", nova))
        self.assertEqual(self.eventos, [("pareado", "Android")])

    def test_chave_velha_reaparecendo_bloqueia_o_aparelho(self):
        _aparelho, chave = self.parear()
        self.relogio.passar(registro_de_aparelhos.PERIODO_DE_TROCA + 1)
        nova = self.registro.conferir(chave)[2]
        self.registro.conferir(nova)
        self.relogio.passar(registro_de_aparelhos.TOLERANCIA_DA_ANTERIOR + 1)
        # Alguem (o dono ou uma copia) apresenta a chave ja trocada.
        estado, aparelho, _nova = self.registro.conferir(chave)
        self.assertEqual(estado, "reuso")
        self.assertEqual(aparelho["nome"], "Android")
        self.assertEqual(self.eventos[-1], ("bloqueado", "Android"))
        # Bloqueado para os dois lados: nem a chave nova entra mais.
        self.assertEqual(self.registro.conferir(nova)[0], "removido")
        self.assertEqual(self.registro.listar(), [])

    def test_quem_copiou_a_chave_e_usou_primeiro_tambem_cai(self):
        _aparelho, chave = self.parear()
        self.relogio.passar(registro_de_aparelhos.PERIODO_DE_TROCA + 1)
        # A copia chega primeiro, recebe a chave nova e passa a usa-la.
        da_copia = self.registro.conferir(chave)[2]
        self.assertEqual(self.registro.conferir(da_copia)[0], "ok")
        self.relogio.passar(600)
        # O dono volta com a chave que tinha: os dois saem e o computador avisa.
        self.assertEqual(self.registro.conferir(chave)[0], "reuso")
        self.assertEqual(self.registro.conferir(da_copia)[0], "removido")

    def test_chave_forjada_nao_vale(self):
        aparelho, chave = self.parear()
        id_aparelho, _serie, assinatura = chave.split(".")
        for falsa in (f"{id_aparelho}.1.{assinatura}", f"{id_aparelho}.5.{assinatura}",
                      f"outro.0.{assinatura}", f"{id_aparelho}.0.{assinatura[:-1]}x",
                      f"{id_aparelho}.-1.{assinatura}", "", None, "a.b", "....",
                      f"{id_aparelho}.0.{assinatura}.mais"):
            self.assertEqual(self.registro.conferir(falsa)[0], "invalido", falsa)
        # Chave boa de outro Lumina (outro segredo).
        _outro, de_fora = RegistroDeAparelhos().parear(
            *(lambda r: (r.novo_convite(),))(RegistroDeAparelhos())) or (None, "x.0.y")
        self.assertEqual(self.registro.conferir(de_fora)[0], "invalido")
        self.assertEqual(self.registro.conferir(chave)[0], "ok")
        self.assertEqual(len(self.registro.listar()), 1)

    def test_aparelho_parado_ha_um_mes_sai_da_lista(self):
        _aparelho, chave = self.parear()
        self.relogio.passar(29 * 86400)
        self.assertEqual(self.registro.conferir(chave)[0], "ok")
        self.relogio.passar(31 * 86400)
        self.assertEqual(self.registro.conferir(chave)[0], "removido")
        self.assertEqual(self.registro.listar(), [])

    def test_remover_um_nao_mexe_nos_outros(self):
        um, chave_um = self.parear(Cliente.IPHONE)
        _dois, chave_dois = self.parear(Cliente.ANDROID, INTERNET)
        self.assertTrue(self.registro.remover(um["id"]))
        self.assertFalse(self.registro.remover(um["id"]))
        self.assertEqual(self.registro.conferir(chave_um)[0], "removido")
        self.assertEqual(self.registro.conferir(chave_dois, INTERNET)[0], "ok")
        # Endereco publico novo: so os aparelhos da internet saem.
        _tres, chave_tres = self.parear(Cliente.IPHONE)
        self.assertEqual(self.registro.remover_todos(INTERNET), 1)
        self.assertEqual(self.registro.conferir(chave_dois, INTERNET)[0], "removido")
        self.assertEqual(self.registro.conferir(chave_tres)[0], "ok")

    def test_lista_tem_limite(self):
        chaves = []
        for _ in range(registro_de_aparelhos.MAX_APARELHOS + 2):
            chaves.append(self.parear()[1])
            self.relogio.passar(60)
        self.assertEqual(len(self.registro.listar()), registro_de_aparelhos.MAX_APARELHOS)
        # Saiu quem estava parado ha mais tempo.
        self.assertEqual(self.registro.conferir(chaves[0])[0], "removido")
        self.assertEqual(self.registro.conferir(chaves[-1])[0], "ok")

    def test_bilhete_do_atalho_vale_uma_vez(self):
        aparelho, _chave = self.parear(Cliente.IPHONE)
        bilhete = self.registro.bilhete_de_atalho(aparelho["id"])
        self.assertEqual(bilhete, self.registro.bilhete_de_atalho(aparelho["id"]))
        self.assertTrue(self.registro.bilhete_vale(bilhete))
        self.assertFalse(self.registro.bilhete_vale(bilhete, INTERNET))
        # Bilhete nao e chave, e chave nao e bilhete.
        self.assertEqual(self.registro.conferir(bilhete)[0], "invalido")
        atalho, chave = self.registro.usar_bilhete(bilhete, Cliente.IPHONE)
        self.assertEqual((atalho["tipo"], atalho["nome"]), ("atalho", "iPhone 2"))
        self.assertEqual(self.registro.conferir(chave)[0], "ok")
        self.assertIsNone(self.registro.usar_bilhete(bilhete))
        self.assertFalse(self.registro.bilhete_vale(bilhete))
        self.assertNotEqual(bilhete, self.registro.bilhete_de_atalho(aparelho["id"]))
        self.assertEqual(self.eventos[-1], ("atalho", "iPhone 2"))
        # Aparelho removido: o bilhete dele morre junto.
        novo = self.registro.bilhete_de_atalho(aparelho["id"])
        self.registro.remover(aparelho["id"])
        self.assertIsNone(self.registro.usar_bilhete(novo))

    def test_o_que_vai_para_o_cofre_nao_tem_chave_nenhuma(self):
        _aparelho, chave = self.parear()
        guardado = json.dumps(self.gravacoes[-1])
        self.assertNotIn(chave.split(".")[2], guardado)
        self.assertEqual(sorted(self.gravacoes[-1]), ["aparelhos", "segredo"])
        # Lido de volta, o aparelho continua valendo -- e a troca tambem.
        outro = RegistroDeAparelhos(json.loads(guardado), relogio=self.relogio)
        self.assertEqual(outro.conferir(chave)[0], "ok")
        self.relogio.passar(registro_de_aparelhos.PERIODO_DE_TROCA + 1)
        self.assertIsNotNone(outro.conferir(chave)[2])

    def test_cofre_estragado_comeca_do_zero(self):
        for lixo in (None, "texto", {"segredo": "zz", "aparelhos": [{"sem": "id"}, 7]},
                     {"segredo": "ab", "aparelhos": "x"}):
            registro = RegistroDeAparelhos(lixo if not isinstance(lixo, dict) or
                                           isinstance(lixo.get("aparelhos"), list) else
                                           {"segredo": "ab"})
            self.assertEqual(registro.listar(), [])
            self.assertIsNotNone(registro.parear(registro.novo_convite()))

    def test_ultimo_acesso_nao_grava_a_cada_pedido(self):
        _aparelho, chave = self.parear()
        gravado = len(self.gravacoes)
        for _ in range(50):
            self.relogio.passar(1)
            self.registro.conferir(chave)
        self.assertEqual(len(self.gravacoes), gravado)
        self.registro.gravar_pendencias()
        self.assertEqual(len(self.gravacoes), gravado + 1)
        self.assertAlmostEqual(self.gravacoes[-1]["aparelhos"][0]["ultimo"], self.relogio())


class PortariaTestes(unittest.TestCase):
    """As travas, vistas pelo lado de quem bate na porta (HTTP)."""

    @classmethod
    def setUpClass(cls):
        cls.pasta = tempfile.mkdtemp(prefix="lumina_porta_")
        novo_banco(cls.pasta)

    @classmethod
    def tearDownClass(cls):
        sqlite_db.fechar_conexao()

    def setUp(self):
        self.relogio = _Relogio()
        self.eventos = []
        registro = RegistroDeAparelhos(relogio=self.relogio)
        registro.ao_evento = lambda tipo, aparelho: self.eventos.append(tipo)
        self.servidor = ServidorCelular(aparelhos=registro, porta=0)
        self.servidor.iniciar()
        self.addCleanup(self.servidor.parar)

    def test_troca_de_chave_pelo_cookie(self):
        celular = Cliente(self.servidor)
        primeira = celular.cookie
        self.relogio.passar(registro_de_aparelhos.PERIODO_DE_TROCA + 1)
        status, cabecalhos, _corpo = celular.pedir("/api/estante")
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly", cabecalhos["Set-Cookie"])
        celular.guardar(cabecalhos)
        self.assertNotEqual(celular.cookie, primeira)
        status, cabecalhos, _corpo = celular.pedir("/api/estante")
        self.assertEqual(status, 200)
        self.assertNotIn("Set-Cookie", cabecalhos)
        dados = celular.json("/api/aparelho")[1]
        self.assertEqual(dados["trocas"], 1)

        # A chave antiga reaparece depois da tolerancia: bloqueio, o cookie e
        # apagado e o motivo vai escrito.
        self.relogio.passar(registro_de_aparelhos.TOLERANCIA_DA_ANTERIOR + 1)
        status, cabecalhos, corpo = celular.pedir(
            "/api/estante", cabecalhos={"Cookie": primeira})
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(corpo)["motivo"], "reuso")
        self.assertIn("Max-Age=0", cabecalhos["Set-Cookie"])
        self.assertEqual(self.eventos, ["pareado", "bloqueado"])
        status, dados = celular.json("/api/estante")
        self.assertEqual((status, dados["motivo"]), (403, "removido"))
        status, _cab, corpo = celular.pedir("/")
        self.assertEqual(status, 403)
        self.assertIn("desconectado", corpo.decode("utf-8"))

    def test_pela_internet_so_entra_quem_pareou_pela_internet(self):
        de_casa = Cliente(self.servidor)
        de_fora = Cliente(self.servidor, parear=False, de="203.0.113.7")
        # A chave do Wi-Fi nao abre a porta de fora.
        status, _cab, _corpo = de_fora.pedir("/api/estante",
                                             cabecalhos={"Cookie": de_casa.cookie})
        self.assertEqual(status, 403)
        # Nem o convite do Wi-Fi.
        _endereco, do_wifi = self.servidor.endereco_com_convite(self.servidor.url, REDE)
        self.assertEqual(de_fora.pedir("/?c=" + do_wifi)[0], 403)
        # O convite da internet pareia, e o cookie so anda por https.
        _endereco, publico = self.servidor.endereco_com_convite("https://x.example", INTERNET)
        status, cabecalhos, _corpo = de_fora.pedir("/?c=" + publico)
        self.assertEqual(status, 200)
        self.assertIn("; Secure", cabecalhos["Set-Cookie"])
        self.assertIn("noindex", cabecalhos["X-Robots-Tag"])
        de_fora.guardar(cabecalhos)
        status, dados = de_fora.json("/api/aparelho")
        self.assertEqual((status, dados["internet"]), (200, True))
        aparelho = [a for a in self.servidor.aparelhos.listar() if a["origem"] == INTERNET][0]
        self.assertEqual(aparelho["ip"], "203.0.113.7")
        # E a chave de fora nao vale dentro de casa.
        status, _cab, _corpo = de_casa.pedir("/api/estante",
                                             cabecalhos={"Cookie": de_fora.cookie})
        self.assertEqual(status, 403)
        self.assertEqual(de_casa.pedir("/api/estante")[0], 200)

    def test_quem_insiste_sem_chave_e_barrado(self):
        vizinho = Cliente(self.servidor, via=INTERNET, de="203.0.113.99")
        intruso = Cliente(self.servidor, parear=False, de="203.0.113.99")
        for _ in range(servidor_celular._MAX_RECUSAS):
            self.assertEqual(intruso.pedir("/?c=" + "x" * 24)[0], 403)
        status, dados = intruso.json("/api/estante")
        self.assertEqual((status, dados["motivo"]), (429, "barrado"))
        # Barrado ate com um convite bom na mao.
        _endereco, codigo = self.servidor.endereco_com_convite("https://x.example", INTERNET)
        self.assertEqual(intruso.pedir("/?c=" + codigo)[0], 429)
        self.assertTrue(self.servidor.aparelhos.convite_vale(codigo))
        # Os icones (publicos) e os outros enderecos nao sentem nada.
        self.assertEqual(intruso.pedir("/icone-192.png")[0], 200)
        outro = Cliente(self.servidor, parear=False, de="203.0.113.5")
        status, cabecalhos, _corpo = outro.pedir("/?c=" + codigo)
        self.assertEqual(status, 200)
        # Quem ja estava pareado no MESMO endereco do insistente continua lendo.
        self.assertEqual(vizinho.pedir("/api/estante")[0], 200)
        self.assertGreaterEqual(self.servidor.estado()["recusas"],
                                servidor_celular._MAX_RECUSAS)

    def test_cabecalho_de_origem_so_vale_vindo_deste_computador(self):
        origem = ServidorCelular._origem_do_pedido
        self.assertEqual(origem("127.0.0.1", {"Cf-Connecting-Ip": "203.0.113.7"}),
                         ("203.0.113.7", True))
        self.assertEqual(origem("127.0.0.1", {"X-Forwarded-For": "203.0.113.8, 10.0.0.1"}),
                         ("203.0.113.8", True))
        self.assertEqual(origem("127.0.0.1", {}), ("127.0.0.1", False))
        # De outra maquina da rede o cabecalho e so uma frase: nao muda nada.
        self.assertEqual(origem("192.168.0.9", {"Cf-Connecting-Ip": "203.0.113.7"}),
                         ("192.168.0.9", False))


class TunelTestes(unittest.TestCase):
    """O endereco publico (services/tunel.py), sem abrir tunel nenhum."""

    def test_endereco_e_lido_da_saida_do_programa(self):
        from services import tunel
        linha = ("2026-12-08T18:10:02Z INF |  https://revealed-antarctica-victorian-"
                 "stars.trycloudflare.com                |")
        self.assertEqual(tunel._RE_ENDERECO.search(linha).group(0),
                         "https://revealed-antarctica-victorian-stars.trycloudflare.com")
        for outra in ("INF Requesting new quick Tunnel on trycloudflare.com...",
                      "https://api.trycloudflare.com/tunnel", "http://a-b.trycloudflare.com"):
            self.assertIsNone(tunel._RE_ENDERECO.search(outra), outra)

    def test_comeca_parado_e_desligar_parado_nao_e_erro(self):
        from services import tunel
        avisos = []
        atual = tunel.Tunel(ao_mudar=lambda: avisos.append(1))
        self.assertEqual((atual.estado, atual.url), (tunel.PARADO, None))
        atual.desligar()
        self.assertEqual(avisos, [])
        self.assertTrue(tunel.caminho_do_programa().endswith("cloudflared.exe"))
        self.assertIn(os.environ["APPDATA"], tunel.caminho_do_programa())

    def test_download_so_e_aceito_se_conferir_com_o_publicado(self):
        """Arquivo que nao bate com o SHA-256 publicado e descartado."""
        from services import tunel
        if tunel._nome_do_programa() is None:
            self.skipTest("so no Windows")
        conteudo = b"MZ" + b"\0" * (tunel._TAMANHO_MINIMO + 10)
        import hashlib

        class Resposta(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        def servir(resumo):
            versao = {"assets": [{
                "name": tunel._nome_do_programa(), "size": len(conteudo), "digest": resumo,
                "browser_download_url": "https://github.com/cloudflare/cloudflared/releases/"
                                        "download/x/" + tunel._nome_do_programa()}]}

            def abrir(pedido, timeout=0):
                if pedido.full_url == tunel.URL_VERSOES:
                    return Resposta(json.dumps(versao).encode())
                return Resposta(conteudo)
            return abrir

        atual = tunel.Tunel()
        original = tunel.urllib.request.urlopen
        destino = tunel.caminho_do_programa()
        self.addCleanup(lambda: os.path.exists(destino) and os.remove(destino))
        try:
            tunel.urllib.request.urlopen = servir("sha256:" + "0" * 64)
            with self.assertRaises(tunel.ErroDoTunel):
                atual._baixar(atual._geracao)
            self.assertFalse(tunel.instalado())
            self.assertFalse(os.path.exists(destino + ".baixando"))
            tunel.urllib.request.urlopen = servir("")              # sem impressao digital
            with self.assertRaises(tunel.ErroDoTunel):
                atual._baixar(atual._geracao)
            self.assertFalse(tunel.instalado())
            tunel.urllib.request.urlopen = servir(
                "sha256:" + hashlib.sha256(conteudo).hexdigest())
            atual._baixar(atual._geracao)
            self.assertTrue(tunel.instalado())
        finally:
            tunel.urllib.request.urlopen = original


class AuxiliaresTestes(unittest.TestCase):

    def test_enderecos_locais(self):
        enderecos = servidor_celular.enderecos_locais()
        self.assertTrue(enderecos)
        for ip in enderecos:
            self.assertRegex(ip, r"^\d+\.\d+\.\d+\.\d+$")

    def test_rede_de_casa_vem_antes(self):
        self.assertTrue(servidor_celular._eh_rede_local("192.168.0.7"))
        self.assertTrue(servidor_celular._eh_rede_local("10.0.0.3"))
        self.assertTrue(servidor_celular._eh_rede_local("172.20.1.1"))
        self.assertFalse(servidor_celular._eh_rede_local("100.84.3.2"))    # VPN
        self.assertFalse(servidor_celular._eh_rede_local("172.32.0.1"))

    def test_costura_entre_paginas(self):
        continua = servidor_celular._continua_paragrafo
        self.assertTrue(continua(("paragrafo", "o texto continua na", False),
                                 "paragrafo", "página seguinte"))
        self.assertTrue(continua(("paragrafo", "personalidade ou in", True),
                                 "paragrafo", "teligência"))
        self.assertFalse(continua(("paragrafo", "A frase acabou.", False),
                                  "paragrafo", "outra começa"))
        self.assertFalse(continua(("paragrafo", "o texto continua na", False),
                                  "paragrafo", "Maiúscula inicia parágrafo"))
        self.assertFalse(continua(("paragrafo", "o texto continua na", False),
                                  "citacao", "tipo diferente"))
        self.assertFalse(continua(None, "paragrafo", "sem anterior"))

    def test_aparelho_pelo_navegador(self):
        nome = servidor_celular._nome_do_aparelho
        self.assertEqual(nome("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0)"), "iPhone")
        self.assertEqual(nome("Mozilla/5.0 (Linux; Android 14; Pixel 8)"), "Android")
        self.assertEqual(nome(""), "Outro aparelho")


class LembrarLigadoTestes(unittest.TestCase):
    """O leitor de celular volta ligado na abertura seguinte do Lumina."""

    def setUp(self):
        import ui.celular as celular
        self.celular = celular
        self.addCleanup(self._limpar)

    def _limpar(self):
        self.celular.parar_servidor()
        self.celular._estado["servidor"] = None
        self.celular._config().definir_bool(self.celular._CHAVE_LIGADO, False)

    def test_desligado_por_padrao_nao_liga(self):
        self.celular._config().definir_bool(self.celular._CHAVE_LIGADO, False)
        self.assertFalse(self.celular.ligar_se_estava_ligado())
        self.assertIsNone(self.celular._estado["servidor"])

    def test_religa_quando_ficou_ligado(self):
        self.celular._config().definir_bool(self.celular._CHAVE_LIGADO, True)
        self.assertTrue(self.celular.ligar_se_estava_ligado())
        self.assertTrue(self.celular.servidor().ativo)

    def test_aparelhos_pareados_ficam_no_cofre(self):
        servidor = self.celular.servidor()
        servidor.iniciar()
        aparelho = Cliente(servidor, agente=Cliente.IPHONE)
        self.celular.parar_servidor()
        guardado = self.celular._config().obter("api_key_" + self.celular._NOME_DO_REGISTRO)
        self.assertTrue(guardado)
        self.assertNotIn(aparelho.cookie.split(".")[-1], guardado)
        # "Fechou e abriu o Lumina": servidor novo, mesma lista.
        self.celular._estado["servidor"] = None
        novo = self.celular.servidor()
        self.assertIsNot(novo, servidor)
        self.assertEqual([a["nome"] for a in novo.aparelhos.listar()], ["iPhone"])
        novo.iniciar()
        aparelho.porta = novo.porta
        self.assertEqual(aparelho.pedir("/api/estante")[0], 200)
        novo.desconectar_todos()

    def test_token_fixo_das_versoes_antigas_e_apagado(self):
        config = self.celular._config()
        config.definir_chave(self.celular._NOME_DO_TOKEN_ANTIGO, "token-da-versao-2-5-xxxxxx")
        self.celular.servidor()
        self.assertEqual(self.celular._config().obter_chave(
            self.celular._NOME_DO_TOKEN_ANTIGO), "")

    def test_internet_nao_religa_sozinha(self):
        self.celular._config().definir_bool(self.celular._CHAVE_LIGADO, True)
        self.celular.ligar_se_estava_ligado()
        from services import tunel
        self.assertEqual(self.celular.tunel().estado, tunel.PARADO)
        self.assertIsNone(self.celular.servidor().estado()["internet"])

    def test_frases_da_janela(self):
        celular = self.celular
        self.assertIn("pela internet", celular.texto_do_evento(
            "pareado", {"nome": "iPhone", "origem": "internet"})[0])
        mensagem, cor = celular.texto_do_evento("bloqueado", {"nome": "Android"})
        self.assertEqual(cor, "erro")
        self.assertIn("Android foi bloqueado", mensagem)
        self.assertIn("37%", celular.texto_do_tunel("baixando", 0.371))
        self.assertEqual(celular.texto_do_tunel("erro", mensagem="Sem internet."),
                         "Sem internet.")
        self.assertIn("Desligado", celular.texto_do_tunel("parado"))
        detalhe = celular.texto_do_aparelho({"origem": "internet", "tipo": "atalho",
                                             "ultimo": time.time() - 130, "serie": 2})
        self.assertEqual(detalhe, "internet · atalho da tela inicial · usado há 2 min · "
                                  "2 trocas de chave")
        self.assertIn("Nenhum aparelho pareado",
                      celular.texto_do_estado({"ativo": True, "dispositivos": 0}))


if __name__ == "__main__":
    unittest.main()
