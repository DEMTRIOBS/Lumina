# services/servidor_celular.py
"""Leitor de celular: um servidor web local que entrega a biblioteca ao telefone.

O Tk nao roda em celular. Em vez de um segundo aplicativo, o Lumina do
computador sobe um servidor HTTP pequeno na rede local; o celular, no mesmo
Wi-Fi, abre o endereco (mostrado como QR code em ui/celular.py) e recebe um
leitor web (pasta web_celular/) alimentado pelo MESMO motor de reflow e pelo
MESMO banco -- a pagina onde a leitura parou vale para os dois lados.

Decisoes:
  - `http.server` da biblioteca padrao. Flask traria dependencia e hook de
    PyInstaller para servir meia duzia de rotas.
  - DESLIGADO por padrao: so existe enquanto o usuario ligar.
  - So entra aparelho PAREADO pelo QR code (services/aparelhos.py): o codigo
    do QR vale uma leitura, cada aparelho ganha a sua chave num cookie
    HttpOnly e ela troca sozinha. Sem chave boa, 403 -- e quem insiste e
    barrado por um tempo.
  - O mesmo servidor atende o Wi-Fi de casa e, se a pessoa ligar, o endereco
    publico (services/tunel.py). Aparelho pareado por uma via nao vale na outra.
  - Nenhum arquivo e servido por caminho vindo do pedido: os estaticos saem de
    uma lista fechada e os livros sao abertos pelo caminho gravado no BANCO.
  - Documentos do PyMuPDF e o MotorReflow nao sao seguros entre threads: todo
    trabalho com eles passa por uma unica trava, em documentos PROPRIOS (nunca
    os do leitor do computador).
  - A pagina nao busca nada fora deste servidor: nem fonte, nem script.
  - Marcadores e grifos passam pelas MESMAS funcoes do banco que o leitor do
    computador usa (database/biblioteca.py): o que e marcado num lado aparece
    no outro. A posicao de um grifo e o deslocamento em caracteres dentro do
    texto da pagina, montado aqui (_mapa_canonico) com a mesma regra de
    ui/leitor.py. Idem para a nota de cada pagina (salvar_nota) e para os
    cartoes de revisao (services/revisao.py): o celular so mostra e responde,
    a fila e o agendamento sao os do computador.
  - Livro baixado para ler sem o computador: quem guarda e o navegador do
    celular (web_celular/app.js e sw.js), so por https e so a pedido da
    pessoa. Este servidor nao muda por causa disso -- apenas diz, em toda
    resposta recusada, o motivo (X-Lumina-Motivo): aparelho removido ou
    bloqueado apaga o que tinha baixado.
"""
import json
import os
import re
import socket
import threading
import time
import unicodedata
from collections import OrderedDict
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from core.paths import resource_path
from services import aparelhos as registro_de_aparelhos
from services.aparelhos import INTERNET, REDE, RegistroDeAparelhos

PORTA_PREFERIDA = 8765
NOME_COOKIE = "lumina_a"
# O cookie e renovado a cada troca de chave; 90 dias cobrem ferias longas.
_VIDA_DO_COOKIE = 90 * 86400
# Quem bate na porta sem chave boa: depois de tantas recusas em poucos
# minutos, o endereco de origem fica barrado por um tempo. As chaves tem 256
# bits (adivinhar nao e um risco real); isto corta a insistencia.
_MAX_RECUSAS = 20
_JANELA_DE_RECUSAS = 5 * 60
_CASTIGO = 10 * 60

# Quantos livros ficam abertos ao mesmo tempo. Cada um segura o arquivo e as
# estatisticas do motor; tres cobrem "troquei de livro e voltei" sem crescer.
_MAX_LIVROS_ABERTOS = 3
# Cache das paginas ja montadas (texto + figuras): virar a pagina no celular
# nao pode esperar o motor de novo. Limites por quantidade e por bytes -- um
# livro escaneado sao megabytes por pagina.
_MAX_PAGINAS_CACHE = 400
_MAX_BYTES_CACHE = 96 * 1024 * 1024
# Paginas por pedido: limita o tempo que uma requisicao segura a trava.
_MAX_PAGINAS_POR_PEDIDO = 6
_MAX_CORPO_POST = 64 * 1024
# Tempo de leitura aceito por aviso do celular: um aparelho esquecido aberto
# nao pode somar horas nas estatisticas.
_MAX_SEGUNDOS_POR_AVISO = 300
# Figura grande em PNG (foto, pagina escaneada) vira JPEG: 3 MB por pagina
# pelo Wi-Fi e a diferenca entre fluido e travado num celular mediano.
_PNG_GRANDE = 220 * 1024
_LARGURA_MAX_IMAGEM = 1600
# Busca no livro: cada pedido devolve um lote e diz de que pagina continuar.
# Assim nenhum pedido segura o servidor por muito tempo num livro de mil
# paginas, e o celular vai mostrando os resultados conforme chegam.
_MAX_ACHADOS_POR_PEDIDO = 60
_MAX_ACHADOS_POR_PAGINA = 12
_SEGUNDOS_POR_BUSCA = 1.2
_CONTEXTO_BUSCA = 64
_MAX_TERMO_BUSCA = 80
# Texto do grifo enviado ao celular (a lista mostra so o comeco; o texto
# inteiro continua no banco).
_MAX_TRECHO_LISTA = 400
# Nota de pagina escrita no celular: folga para um resumo comprido, sem deixar
# um pedido torto gravar um livro inteiro no banco.
_MAX_NOTA = 10000
# Cartoes de revisao por pedido (o mesmo lote da janela do computador).
_MAX_CARTOES_POR_PEDIDO = 50
# Caractere que guarda o lugar de uma figura no texto da pagina (o mesmo de
# ui/leitor.py, MARCA_IMAGEM): faz parte da conta dos deslocamentos.
_MARCA_IMAGEM = "￼"

_RE_ID = r"([0-9A-Za-z_-]{1,64})"
_ROTAS = [
    ("estante", re.compile(r"^/api/estante$")),
    ("capa", re.compile(rf"^/api/capa/{_RE_ID}$")),
    ("livro", re.compile(rf"^/api/livro/{_RE_ID}$")),
    ("paginas", re.compile(rf"^/api/livro/{_RE_ID}/paginas$")),
    ("imagem", re.compile(rf"^/api/livro/{_RE_ID}/img/(\d{{1,6}})/(\d{{1,4}})$")),
    ("posicao", re.compile(rf"^/api/livro/{_RE_ID}/posicao$")),
    ("busca", re.compile(rf"^/api/livro/{_RE_ID}/busca$")),
    ("marcacoes", re.compile(rf"^/api/livro/{_RE_ID}/marcacoes$")),
    ("marcador", re.compile(rf"^/api/livro/{_RE_ID}/marcador$")),
    ("grifo", re.compile(rf"^/api/livro/{_RE_ID}/grifo$")),
    ("nota", re.compile(rf"^/api/livro/{_RE_ID}/nota$")),
    ("revisao", re.compile(r"^/api/revisao$")),
    ("responder", re.compile(r"^/api/revisao/responder$")),
]
# Rotas que so aceitam POST (gravam no banco).
_ROTAS_DE_ESCRITA = ("marcador", "grifo", "nota", "responder")
# Icones: o sistema do celular os busca SEM cookies ao criar o atalho da tela
# inicial. Sao a marca do aplicativo, nada da biblioteca -- saem sem chave.
# A pagina "conectar" (com o leitor de QR code) e o arquivo que a guarda no
# celular tambem: sao o que aparece para quem AINDA nao tem chave.
_PUBLICOS = ("/icone-180.png", "/icone-192.png", "/icone-512.png", "/favicon.ico",
             "/conectar.html", "/conectar.js", "/sw.js")

_RE_ESPACOS = re.compile(r"\s+")
# Palavra partida no fim da linha do PDF ("exem-" / "plo"): sem juntar, a
# busca por "exemplo" nao acharia a ocorrencia.
_RE_HIFEN_DE_LINHA = re.compile(r"(?<=\w)[-‐­]\n(?=[a-zà-ÿ])")

# Unicos arquivos que o servidor entrega. O pedido escolhe uma CHAVE desta
# tabela, nunca um caminho no disco -- "../" nao tem para onde subir.
_ESTATICOS = {
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/conectar.js": ("conectar.js", "text/javascript; charset=utf-8"),
    "/icone-180.png": ("icone-180.png", "image/png"),
    "/icone-192.png": ("icone-192.png", "image/png"),
    "/icone-512.png": ("icone-512.png", "image/png"),
    "/favicon.ico": ("icone-192.png", "image/png"),
}

_PAGINA_NEGADA = """<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Lumina</title>
<style>body{margin:0;min-height:100vh;display:flex;align-items:center;
justify-content:center;background:#0B1024;color:#EEF0FA;
font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:22rem;padding:2rem;text-align:center}
h1{font-size:1.25rem;margin:0 0 .75rem}p{color:#9AA4CC;margin:0}</style></head>
<body><main><h1>__TITULO__</h1>
<p>__TEXTO__</p></main></body></html>"""

_RECUSAS = {
    "sem_chave": ("Acesso não autorizado",
                  "Abra o leitor pelo QR code mostrado no Lumina do computador, em "
                  "“Ler no celular”. Cada código vale para um aparelho e por 10 minutos."),
    "removido": ("Este aparelho foi desconectado",
                 "Ele saiu da lista de aparelhos do Lumina (foi removido no computador "
                 "ou ficou muito tempo sem uso). Leia de novo o QR code em “Ler no celular”."),
    "reuso": ("Aparelho bloqueado por segurança",
              "A chave deste aparelho apareceu em dois lugares, e o Lumina desconectou os "
              "dois. Se foi você, leia de novo o QR code no computador."),
    # Guardada no celular e mostrada quando o computador nao responde.
    "fora": ("O Lumina do computador não respondeu",
             "O Lumina foi fechado ou o endereço mudou. Abra “Ler no celular” no "
             "computador e leia o QR code de novo."),
    "barrado": ("Muitas tentativas",
                "Este endereço fez tentativas demais sem autorização. Aguarde alguns "
                "minutos e leia o QR code no Lumina do computador."),
}


def _reencontrar(texto, inicio, fim, trecho):
    """Lugar de um grifo feito SEM o computador, conferido pelas palavras.

    Entre baixar o livro e enviar o grifo, o Lumina pode ter passado a montar
    a pagina de outro jeito: a posicao cairia em outra frase.
    """
    if not isinstance(trecho, str):
        return inicio, fim
    palavras = trecho.replace(_MARCA_IMAGEM, " ").split()
    if not palavras or " ".join(texto[inicio:fim].replace(_MARCA_IMAGEM, " ").split())\
            .startswith(" ".join(palavras)):
        return inicio, fim
    vao = r"[\s" + re.escape(_MARCA_IMAGEM) + "]+"
    achados = list(re.finditer(vao.join(map(re.escape, palavras)), texto))
    if not achados:
        raise ErroServidor(409, "O trecho grifado não foi encontrado nesta página.")
    perto = min(achados, key=lambda a: abs(a.start() - inicio))
    return perto.start(), perto.end()


class ErroServidor(Exception):
    """Falha com mensagem pronta para o usuario (vai no JSON `erro`)."""

    def __init__(self, status, mensagem):
        super().__init__(mensagem)
        self.status = status
        self.mensagem = mensagem


class _Resposta:
    def __init__(self, corpo=b"", tipo="application/json; charset=utf-8", status=200,
                 cache="no-store", etag=None, imagens_de_fora=False):
        # Por que o pedido foi recusado (cabecalho X-Lumina-Motivo). O celular
        # apaga os livros que tinha baixado quando o aparelho perde o acesso,
        # venha a recusa numa pagina, numa imagem ou num JSON.
        self.motivo = None
        # A pagina "conectar" testa, com uma imagem, se o endereco novo do
        # Lumina esta no ar: so ela pode buscar imagem em outro endereco.
        self.imagens_de_fora = imagens_de_fora
        self.corpo = corpo
        self.tipo = tipo
        self.status = status
        self.cache = cache
        self.etag = etag


def _json(dados, status=200):
    corpo = json.dumps(dados, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return _Resposta(corpo, status=status)


# ------------------------------------------------------------------- REDE
def _eh_rede_local(ip):
    """Faixas privadas (RFC 1918): as unicas que um roteador de casa entrega."""
    partes = ip.split(".")
    try:
        a, b = int(partes[0]), int(partes[1])
    except (ValueError, IndexError):
        return False
    return a == 10 or (a == 192 and b == 168) or (a == 172 and 16 <= b <= 31)


def enderecos_locais():
    """IPv4 desta maquina na rede, o mais provavel primeiro.

    O truque do UDP: "conectar" um soquete UDP nao envia pacote nenhum, mas
    obriga o sistema a escolher a interface de saida -- e essa e a do Wi-Fi ou
    do cabo, nao a de uma maquina virtual. O nome da maquina entra como
    alternativa (VPN ligada, duas placas): a interface mostra as demais para
    o usuario trocar se a primeira nao for a da rede do celular.
    """
    achados = []

    def anotar(ip):
        if ip and not ip.startswith("127.") and ":" not in ip and ip not in achados:
            achados.append(ip)

    for alvo in ("192.168.1.1", "10.255.255.255", "8.8.8.8"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sonda:
                sonda.connect((alvo, 9))
                anotar(sonda.getsockname()[0])
        except OSError:
            pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            anotar(info[4][0])
    except OSError:
        pass
    try:
        anotar(socket.gethostbyname(socket.gethostname()))
    except OSError:
        pass
    # Rede de casa antes de VPN (100.x) e de enderecos automaticos (169.254).
    achados.sort(key=lambda ip: (not _eh_rede_local(ip), ip.startswith("169.254.")))
    return achados or ["127.0.0.1"]


_nome_do_aparelho = registro_de_aparelhos.nome_do_aparelho


class _Acesso:
    """O que a portaria decidiu sobre um pedido."""

    def __init__(self, liberado=False, motivo="sem_chave", aparelho=None, biscoito=None,
                 internet=False, so_manifesto=False):
        self.liberado = liberado
        self.motivo = motivo
        self.aparelho = aparelho
        self.biscoito = biscoito            # cabecalho Set-Cookie, ou None
        self.internet = internet
        # Liberado pelo bilhete do atalho, sem chave: so o manifesto sai.
        self.so_manifesto = so_manifesto


# ------------------------------------------------------------ HTTP (baixo nivel)
class _ServidorHTTP(ThreadingHTTPServer):
    daemon_threads = True
    # Fechar nao espera as conexoes abertas (keep-alive de um celular com a
    # tela apagada seguraria o encerramento do aplicativo).
    block_on_close = False
    # No Windows, SO_REUSEADDR deixa DOIS processos ouvirem a mesma porta: o
    # Lumina "abriria" a 8765 por cima de outro programa e os pedidos cairiam
    # em um ou outro ao acaso. Sem ele, a porta ocupada falha e cai na livre.
    allow_reuse_address = os.name != "nt"

    def __init__(self, endereco, dono):
        self.dono = dono
        super().__init__(endereco, _Manipulador)

    def handle_error(self, request, client_address):
        # O padrao despeja o traceback no stderr -- que nao existe no
        # executavel sem console. Conexao que cai no meio e rotina no Wi-Fi.
        pass


class _Manipulador(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"          # keep-alive: virar pagina sem novo handshake
    server_version = "Lumina"
    sys_version = ""
    timeout = 45                           # conexao ociosa nao segura thread para sempre

    def log_message(self, formato, *args):
        # Silencio de proposito: sem console no executavel, escrever no
        # stderr levanta excecao a cada pedido.
        pass

    def setup(self):
        super().setup()
        self.server.dono._conexao_aberta(self.connection)

    def finish(self):
        try:
            super().finish()
        finally:
            self.server.dono._conexao_fechada(self.connection)
            # A conexao SQLite e por thread e esta thread acaba aqui.
            try:
                from database import sqlite_db
                sqlite_db.fechar_conexao()
            except Exception:
                pass

    def do_GET(self):
        self._atender("GET")

    def do_HEAD(self):
        self._atender("HEAD")

    def do_POST(self):
        self._atender("POST")

    def _atender(self, metodo):
        dono = self.server.dono
        biscoito = None
        try:
            partes = urlsplit(self.path)
            caminho = unquote(partes.path)
            consulta = parse_qs(partes.query)
            corpo = self._ler_corpo() if metodo == "POST" else b""
            acesso = dono._autorizar(metodo, caminho, consulta, self.headers,
                                     self.client_address[0])
            biscoito = acesso.biscoito
            if not acesso.liberado:
                self.close_connection = True
                titulo, texto = _RECUSAS.get(acesso.motivo, _RECUSAS["sem_chave"])
                status = 429 if acesso.motivo == "barrado" else 403
                if caminho.startswith("/api/"):
                    resposta = _json({"erro": f"{titulo}. {texto}",
                                      "motivo": acesso.motivo}, status)
                else:
                    resposta = dono._pagina_conectar(acesso.motivo, status)
                resposta.motivo = acesso.motivo
            else:
                resposta = dono._rotear(metodo, caminho, consulta, corpo, acesso)
        except ErroServidor as erro:
            resposta = _json({"erro": erro.mensagem}, erro.status)
        except (ConnectionError, TimeoutError):
            self.close_connection = True
            return
        except Exception as erro:
            resposta = _json({"erro": f"O Lumina encontrou um erro ao atender o "
                                      f"celular: {erro}"}, 500)
        try:
            self._enviar(metodo, resposta, biscoito)
        except (ConnectionError, TimeoutError, OSError):
            self.close_connection = True

    def _ler_corpo(self):
        try:
            tamanho = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            tamanho = 0
        if tamanho < 0 or tamanho > _MAX_CORPO_POST:
            # Corpo nao lido deixaria lixo na conexao para o proximo pedido.
            self.close_connection = True
            raise ErroServidor(413, "Pedido grande demais.")
        return self.rfile.read(tamanho) if tamanho else b""

    def _enviar(self, metodo, resposta, biscoito):
        status, corpo = resposta.status, resposta.corpo
        if (resposta.etag and status == 200
                and self.headers.get("If-None-Match") == resposta.etag):
            status, corpo = 304, b""
        self.send_response(status)
        if status != 304:
            self.send_header("Content-Type", resposta.tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", resposta.cache)
        if resposta.etag:
            self.send_header("ETag", resposta.etag)
        self.send_header("X-Content-Type-Options", "nosniff")
        # O convite esta na URL da primeira visita: nao pode vazar em Referer.
        self.send_header("Referrer-Policy", "no-referrer")
        # Pela internet o endereco e publico: buscador nenhum deve guarda-lo.
        self.send_header("X-Robots-Tag", "noindex, nofollow, noarchive")
        if resposta.motivo:
            self.send_header("X-Lumina-Motivo", resposta.motivo)
        if resposta.tipo.startswith("text/html"):
            # Texto de livro nunca vira codigo: sem script embutido nem de fora.
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; img-src 'self' data: blob:"
                             + (" https:; " if resposta.imagens_de_fora else "; ") +
                             "style-src 'self' 'unsafe-inline'; script-src 'self'; "
                             "object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        if biscoito:
            self.send_header("Set-Cookie", biscoito)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if metodo != "HEAD" and corpo:
            self.wfile.write(corpo)


# ------------------------------------------------------------ LIVROS ABERTOS
class _LivroAberto:
    def __init__(self, id_livro, doc, motor, preset):
        self.id_livro = id_livro
        self.doc = doc
        self.motor = motor
        self.total = len(doc)
        self.realce_codigo = bool(preset.get("realce_codigo"))
        self.mono_inline = bool(preset.get("mono_inline"))
        self.destacar_avisos = bool(preset.get("destacar_avisos"))
        # HQ e revista: a diagramacao E o conteudo (mesma regra do leitor).
        self.como_imagem = bool(preset.get("pagina_como_imagem"))


class _PaginaPronta:
    """Uma pagina ja convertida: o JSON pronto para enviar e as figuras."""

    def __init__(self, texto_json, imagens, ultimo):
        self.json = texto_json
        self.imagens = imagens           # [(bytes, tipo MIME)]
        # (tipo, texto, hifen_final) do ultimo bloco de texto -- e o que a
        # pagina SEGUINTE consulta para saber se continua o paragrafo.
        self.ultimo = ultimo
        self.bytes = len(texto_json) + sum(len(dados) for dados, _tipo in imagens)


def _compactar_imagem(dados, largura, altura, manter_png=False):
    """(bytes, MIME, largura, altura) -- JPEG quando o PNG e grande demais."""
    if manter_png or len(dados) < _PNG_GRANDE:
        return dados, "image/png", largura, altura
    try:
        import io
        from PIL import Image
        imagem = Image.open(io.BytesIO(dados))
        if imagem.mode in ("RGBA", "LA", "P"):
            return dados, "image/png", largura, altura      # transparencia: fica
        if imagem.mode not in ("RGB", "L"):
            imagem = imagem.convert("RGB")
        if imagem.width > _LARGURA_MAX_IMAGEM:
            proporcao = _LARGURA_MAX_IMAGEM / imagem.width
            imagem = imagem.resize((_LARGURA_MAX_IMAGEM,
                                    max(1, round(imagem.height * proporcao))),
                                   Image.LANCZOS)
        saida = io.BytesIO()
        imagem.save(saida, "JPEG", quality=82, optimize=True)
        compacto = saida.getvalue()
        # Desenho de traco comprime melhor em PNG; so troca se valer a pena.
        if len(compacto) < len(dados) * 0.75:
            return compacto, "image/jpeg", imagem.width, imagem.height
    except Exception:
        pass
    return dados, "image/png", largura, altura


def _tipo_da_imagem(dados):
    if dados[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if dados[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return "image/webp"
    if dados[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None


def _ultimo_texto(blocos):
    """(tipo, texto, hifen_final) do paragrafo que FECHA a pagina, ou None.

    Figura ou codigo no fim da pagina interrompem o paragrafo: depois deles
    nao ha o que costurar.
    """
    ultimo = None
    for bloco in blocos:
        if bloco.tipo == "imagem":
            if bloco.imagem:
                ultimo = None
        elif bloco.texto:
            if bloco.tipo in ("paragrafo", "citacao"):
                ultimo = (bloco.tipo, bloco.texto, bool(bloco.hifen_final))
            elif bloco.tipo != "aviso":
                ultimo = None
    return ultimo


def _continua_paragrafo(anterior, tipo, texto):
    """O primeiro bloco da pagina continua o ultimo da anterior?

    Mesma regra do leitor do computador (ui/leitor.py, _continua_paragrafo):
    o PDF corta o paragrafo onde a folha acaba, e sem costura a continuacao
    viraria paragrafo novo no meio da frase.
    """
    if not anterior:
        return False
    from services.reflow import continua_na_pagina_seguinte
    tipo_anterior, texto_anterior, hifen_final = anterior
    return continua_na_pagina_seguinte(tipo_anterior, texto_anterior, hifen_final, tipo, texto)


def _mapa_canonico(motor, blocos):
    """([(bloco, inicio, lingua)], texto) -- o texto da pagina como o leitor
    do computador o monta, e onde o texto de cada bloco comeca dentro dele.

    E o referencial dos grifos: o banco guarda `inicio_char`/`fim_char` neste
    texto. A regra tem de ser IGUAL a de ui/leitor.py (_renderizar): figura
    ocupa 4 caracteres (mesmo sem imagem aproveitavel), bloco de codigo leva
    uma linha de cabecalho com o nome da linguagem, e todo bloco termina com
    uma quebra de linha. `inicio` e None para o que nao tem texto.
    """
    partes = []
    itens = []
    deslocamento = 0
    for bloco in blocos:
        if bloco.tipo == "imagem":
            partes.append("\n" + _MARCA_IMAGEM + "\n\n")
            deslocamento += 4
            itens.append((bloco, None, None))
            continue
        texto = bloco.texto
        if not texto:
            itens.append((bloco, None, None))
            continue
        lingua = None
        if bloco.tipo == "codigo":
            from services import realce
            lingua = realce.detectar(texto, motor.linguagem_dominante)
            cabecalho = f"  {realce.nome_exibicao(lingua).upper()}\n"
            partes.append(cabecalho)
            deslocamento += len(cabecalho)
        itens.append((bloco, deslocamento, lingua))
        partes.append(texto + "\n")
        deslocamento += len(texto) + 1
    return itens, "".join(partes)


class _TabelaDeDobras(dict):
    """Tabela do str.translate montada sob demanda: minuscula e sem acento,
    SEMPRE um caractere por caractere -- as posicoes achadas no texto dobrado
    valem no texto original."""

    def __missing__(self, codigo):
        letra = chr(codigo)
        base = "".join(parte for parte in unicodedata.normalize("NFD", letra)
                       if not unicodedata.combining(parte)).lower()
        if len(base) != 1:
            base = letra.lower() if len(letra.lower()) == 1 else letra
        self[codigo] = base
        return base


_DOBRAS = _TabelaDeDobras()


def _dobrar(texto):
    """"Ação" -> "acao": a busca ignora acentos e maiusculas."""
    if texto.isascii():
        return texto.lower()
    return texto.translate(_DOBRAS)


def _trecho_de_busca(plano, posicao, tamanho):
    """(antes, achado, depois) para mostrar o resultado no contexto."""
    inicio = max(0, posicao - _CONTEXTO_BUSCA)
    fim = min(len(plano), posicao + tamanho + _CONTEXTO_BUSCA)
    antes = plano[inicio:posicao]
    depois = plano[posicao + tamanho:fim]
    # Sem palavra cortada nas pontas: comeca e termina em palavra inteira.
    if inicio > 0:
        corte = antes.find(" ")
        antes = "…" + (antes[corte + 1:] if 0 <= corte < len(antes) - 1 else antes)
    if fim < len(plano):
        corte = depois.rfind(" ")
        depois = (depois[:corte] if corte > 0 else depois) + "…"
    return antes, plano[posicao:posicao + tamanho], depois


# ------------------------------------------------------------------ SERVIDOR
class ServidorCelular:
    """Servidor do leitor de celular. `iniciar()` devolve o endereco."""

    def __init__(self, aparelhos=None, porta=PORTA_PREFERIDA, pasta_web=None):
        # Quem pode entrar. Sem um registro vindo de fora (testes), os
        # aparelhos valem so enquanto este objeto existir.
        self.aparelhos = aparelhos or RegistroDeAparelhos()
        # Endereco publico (https://...), quando o acesso pela internet esta
        # ligado. Quem liga e desliga e ui/celular.py, por services/tunel.py.
        self.endereco_internet = None
        self.porta_preferida = porta
        self.pasta_web = pasta_web or resource_path("web_celular")
        # Chamado (numa thread do servidor) quando o celular muda a posicao de
        # um livro: quem liga o servidor pode atualizar a estante.
        self.ao_mudar_posicao = None
        # Idem, quando o celular marca/desmarca uma pagina, mexe num grifo ou
        # escreve a nota de uma pagina: recebe (id_livro, pagina).
        self.ao_mudar_marcacoes = None
        # Idem, quando um cartao de revisao e respondido no celular: recebe
        # quantos cartoes ainda vencem hoje.
        self.ao_mudar_revisao = None

        self._http = None
        self._thread = None
        self._porta = None
        self._ip = None
        self._ativo = False
        self._trava_estado = threading.Lock()

        # Uma trava para TODO o trabalho com PyMuPDF/motor (nao sao seguros
        # entre threads). Reentrante: montar a pagina N consulta a N-1.
        self._trava_fitz = threading.RLock()
        self._abertos = OrderedDict()            # id_livro -> _LivroAberto
        self._trava_cache = threading.Lock()
        self._paginas = OrderedDict()            # (id_livro, n) -> _PaginaPronta
        self._bytes_cache = 0
        self._capas = OrderedDict()              # id_livro -> (mtime, bytes, tipo)
        # Texto das paginas ja preparado para a busca, de UM livro (o ultimo
        # em que se buscou): a segunda busca no mesmo livro e instantanea.
        self._livro_da_busca = None
        self._textos_da_busca = {}               # pagina -> (texto, texto dobrado)

        self._recusas = {}                       # origem -> [instantes das recusas]
        self._barrados = {}                      # origem -> ate quando
        self._total_recusas = 0
        self._conexoes = set()

    # ---------------------------------------------------------------- estado
    @property
    def ativo(self):
        return self._ativo

    @property
    def porta(self):
        return self._porta

    @property
    def url(self):
        """Endereco para abrir no celular, ou None com o servidor parado."""
        if not self._ativo:
            return None
        return self.url_para(self._ip)

    def url_para(self, ip):
        return f"http://{ip}:{self._porta}/"

    def endereco_com_convite(self, endereco, origem=REDE):
        """`endereco` com um convite novo: e o que vai no QR code. Cada
        chamada gasta um convite -- quem desenha o QR guarda o resultado."""
        codigo = self.aparelhos.novo_convite(origem)
        return f"{endereco.rstrip('/')}/?c={codigo}", codigo

    def enderecos(self):
        """Todos os enderecos possiveis (maquina com mais de uma rede)."""
        if not self._ativo:
            return []
        return [self.url_para(ip) for ip in enderecos_locais()]

    def estado(self):
        """Resumo para a interface: quantos aparelhos e o ultimo acesso."""
        lista = self.aparelhos.listar()
        with self._trava_estado:
            recusas = self._total_recusas
        return {
            "ativo": self._ativo,
            "url": self.url,
            "internet": self.endereco_internet if self._ativo else None,
            "dispositivos": len(lista),
            "aparelhos": [aparelho["nome"] for aparelho in lista],
            "ultimo_acesso": max((a["ultimo"] for a in lista), default=None),
            "recusas": recusas,
        }

    # -------------------------------------------------------------- ligar/parar
    def iniciar(self):
        """Sobe o servidor (se ainda nao estiver no ar) e devolve o endereco."""
        with self._trava_estado:
            if self._ativo:
                return self.url
            http = None
            # Porta fixa primeiro: o atalho salvo na tela inicial do celular
            # continua valendo na proxima vez. Ocupada? Qualquer porta livre.
            for porta in (self.porta_preferida, 0):
                try:
                    http = _ServidorHTTP(("0.0.0.0", porta or 0), self)
                    break
                except OSError:
                    continue
            if http is None:
                raise OSError("Não foi possível abrir uma porta de rede para o celular.")
            self._http = http
            self._porta = http.server_address[1]
            self._ip = enderecos_locais()[0]
            self._ativo = True
            self._thread = threading.Thread(
                target=http.serve_forever, kwargs={"poll_interval": 0.25},
                daemon=True, name="servidor-celular")
            self._thread.start()
            return self.url

    def parar(self):
        """Derruba o servidor e fecha os livros. Pode ser chamado a qualquer hora."""
        with self._trava_estado:
            if not self._ativo:
                return
            self._ativo = False
            http, thread = self._http, self._thread
            self._http = self._thread = None
            conexoes = list(self._conexoes)
            self._conexoes.clear()
        try:
            http.shutdown()
            http.server_close()
        except Exception:
            pass
        # Conexoes keep-alive ainda abertas continuariam sendo atendidas por
        # suas threads mesmo com o servidor "parado".
        for conexao in conexoes:
            try:
                conexao.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                conexao.close()
            except OSError:
                pass
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3)
        self.aparelhos.gravar_pendencias()
        with self._trava_fitz:
            for aberto in self._abertos.values():
                try:
                    aberto.doc.close()
                except Exception:
                    pass
            self._abertos.clear()
        with self._trava_cache:
            self._paginas.clear()
            self._capas.clear()
            self._bytes_cache = 0
            self._livro_da_busca = None
            self._textos_da_busca = {}

    def desconectar_todos(self):
        """Todo aparelho pareado perde o acesso (e os convites em aberto
        morrem). Devolve quantos sairam."""
        return self.aparelhos.remover_todos()

    # --------------------------------------------------- chamadas do manipulador
    def _conexao_aberta(self, conexao):
        with self._trava_estado:
            if self._ativo:
                self._conexoes.add(conexao)
                return
        # Aceita no instante em que o servidor parava: nao chega a ser atendida.
        try:
            conexao.close()
        except OSError:
            pass

    def _conexao_fechada(self, conexao):
        with self._trava_estado:
            self._conexoes.discard(conexao)

    @staticmethod
    def _origem_do_pedido(ip_da_conexao, cabecalhos):
        """(quem pede, veio pela internet?).

        O tunel do endereco publico roda NESTE computador e entrega os pedidos
        por 127.0.0.1, com o endereco real de quem pediu num cabecalho. So
        acreditamos no cabecalho quando a conexao vem daqui mesmo: de outra
        maquina da rede ele seria so uma frase que qualquer um escreve.
        """
        if ip_da_conexao in ("127.0.0.1", "::1"):
            real = (cabecalhos.get("Cf-Connecting-Ip")
                    or (cabecalhos.get("X-Forwarded-For") or "").split(",")[0]).strip()
            if real:
                return real[:64], True
        return ip_da_conexao, False

    def _barrado(self, origem):
        agora = time.time()
        with self._trava_estado:
            ate = self._barrados.get(origem)
            if ate is None:
                return False
            if agora >= ate:
                del self._barrados[origem]
                return False
            return True

    def _anotar_recusa(self, origem):
        agora = time.time()
        with self._trava_estado:
            self._total_recusas += 1
            if len(self._recusas) > 2000:           # varredura: nao cresce sem fim
                self._recusas.clear()
            instantes = [i for i in self._recusas.get(origem, ())
                         if agora - i < _JANELA_DE_RECUSAS]
            instantes.append(agora)
            self._recusas[origem] = instantes
            if len(instantes) >= _MAX_RECUSAS:
                self._barrados[origem] = agora + _CASTIGO
                del self._recusas[origem]

    @staticmethod
    def _biscoito(valor, internet):
        # HttpOnly: script nenhum le a chave. SameSite=Lax: outro site aberto
        # no celular nao consegue GRAVAR nada em nome do leitor (tudo o que
        # grava e POST), mas abrir o endereco por um atalho ou pelo proprio
        # QR continua levando a chave. Secure pela internet: so por https.
        if not valor:
            return f"{NOME_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"
        return (f"{NOME_COOKIE}={valor}; Path=/; Max-Age={_VIDA_DO_COOKIE}; HttpOnly; "
                "SameSite=Lax" + ("; Secure" if internet else ""))

    def _autorizar(self, metodo, caminho, consulta, cabecalhos, ip_da_conexao):
        """A portaria: devolve um _Acesso para o pedido."""
        origem, internet = self._origem_do_pedido(ip_da_conexao, cabecalhos)
        via = INTERNET if internet else REDE
        if caminho in _PUBLICOS and metodo in ("GET", "HEAD"):
            return _Acesso(True, internet=internet)

        do_cookie = None
        try:
            biscoitos = SimpleCookie(cabecalhos.get("Cookie") or "")
            if NOME_COOKIE in biscoitos:
                do_cookie = biscoitos[NOME_COOKIE].value
        except Exception:
            do_cookie = None                     # cookie malformado de outro site
        agente = cabecalhos.get("User-Agent", "")
        bilhete = (consulta.get("i") or [None])[0]
        na_entrada = caminho in ("/", "/index.html") and metodo == "GET"

        motivo = "sem_chave"
        limpar = None
        if do_cookie:
            estado, aparelho, novo = self.aparelhos.conferir(do_cookie, via, origem)
            if estado == "ok":
                # iPhone: o atalho da tela inicial pode nascer com uma COPIA
                # dos cookies do Safari. Dois lugares com a mesma chave
                # pareceriam um roubo na primeira troca -- o atalho ganha a sua.
                if (na_entrada and bilhete and ("iPhone" in agente or "iPad" in agente)):
                    proprio = self.aparelhos.usar_bilhete(bilhete, agente, origem, via)
                    if proprio:
                        return _Acesso(True, aparelho=proprio[0], internet=internet,
                                       biscoito=self._biscoito(proprio[1], internet))
                return _Acesso(True, aparelho=aparelho, internet=internet,
                               biscoito=self._biscoito(novo, internet) if novo else None)
            if estado in ("removido", "reuso"):
                motivo = estado
                limpar = self._biscoito("", internet)

        # Daqui para baixo e quem chegou SEM chave boa. Aparelho pareado nunca
        # e barrado pela insistencia de outro no mesmo endereco (a rede de uma
        # empresa inteira sai para a internet por um endereco so).
        if self._barrado(origem):
            return _Acesso(False, "barrado", internet=internet, biscoito=limpar)

        if na_entrada:
            convite = (consulta.get("c") or [None])[0]
            novo = None
            if convite:
                novo = self.aparelhos.parear(convite, agente, origem, via)
            elif bilhete:
                novo = self.aparelhos.usar_bilhete(bilhete, agente, origem, via)
            if novo:
                return _Acesso(True, aparelho=novo[0], internet=internet,
                               biscoito=self._biscoito(novo[1], internet))
        elif (caminho == "/manifest.webmanifest" and metodo in ("GET", "HEAD") and bilhete
                and self.aparelhos.bilhete_vale(bilhete, via)):
            return _Acesso(True, internet=internet, so_manifesto=True)

        self._anotar_recusa(origem)
        return _Acesso(False, motivo, internet=internet, biscoito=limpar)

    # ----------------------------------------------------------------- rotas
    def _rotear(self, metodo, caminho, consulta, corpo, acesso=None):
        acesso = acesso or _Acesso(True)
        if not self._ativo:
            raise ErroServidor(503, "O leitor de celular foi desligado no computador.")
        if "\\" in caminho or "\x00" in caminho or ".." in caminho.split("/"):
            raise ErroServidor(400, "Endereço inválido.")

        if caminho == "/manifest.webmanifest":
            self._so_leitura(metodo)
            return self._manifesto(acesso, consulta)
        if acesso.so_manifesto:
            raise ErroServidor(403, "Acesso não autorizado.")
        if caminho in ("/", "/index.html"):
            self._so_leitura(metodo)
            return self._pagina_inicial(acesso)
        if caminho == "/api/aparelho":
            self._so_leitura(metodo)
            return self._este_aparelho(acesso)
        if caminho == "/api/aparelho/sair":
            if metodo != "POST":
                raise ErroServidor(405, "Operação não permitida neste endereço.")
            return self._sair(acesso)
        if caminho == "/conectar.html":
            self._so_leitura(metodo)
            return self._pagina_conectar("fora", 200)
        if caminho == "/sw.js":
            self._so_leitura(metodo)
            return self._guardiao()
        if caminho in _ESTATICOS:
            self._so_leitura(metodo)
            return self._estatico(*_ESTATICOS[caminho])

        for nome, padrao in _ROTAS:
            achado = padrao.match(caminho)
            if not achado:
                continue
            if nome == "posicao":
                if metodo == "POST":
                    return self._gravar_posicao(achado.group(1), corpo)
                return self._ler_posicao(achado.group(1))
            if nome in _ROTAS_DE_ESCRITA:
                if metodo != "POST":
                    raise ErroServidor(405, "Operação não permitida neste endereço.")
                if nome == "marcador":
                    return self._gravar_marcador(achado.group(1), corpo)
                if nome == "nota":
                    return self._gravar_nota(achado.group(1), corpo)
                if nome == "responder":
                    return self._responder_cartao(corpo)
                return self._gravar_grifo(achado.group(1), corpo)
            self._so_leitura(metodo)
            if nome == "revisao":
                return self._revisao()
            if nome == "busca":
                return self._buscar(achado.group(1), consulta)
            if nome == "marcacoes":
                return self._marcacoes(achado.group(1))
            if nome == "estante":
                return self._estante()
            if nome == "capa":
                return self._capa(achado.group(1))
            if nome == "livro":
                return self._livro(achado.group(1))
            if nome == "paginas":
                return self._paginas_do_livro(achado.group(1), consulta)
            return self._imagem(achado.group(1), int(achado.group(2)), int(achado.group(3)))
        raise ErroServidor(404, "Endereço não encontrado.")

    @staticmethod
    def _so_leitura(metodo):
        if metodo not in ("GET", "HEAD"):
            raise ErroServidor(405, "Operação não permitida neste endereço.")

    # -------------------------------------------------------------- estaticos
    def _ler_estatico(self, nome):
        caminho = os.path.join(self.pasta_web, nome)
        try:
            with open(caminho, "rb") as arquivo:
                dados = arquivo.read()
            info = os.stat(caminho)
        except OSError:
            raise ErroServidor(500, "Os arquivos do leitor de celular não foram "
                                    "encontrados nesta instalação do Lumina.") from None
        return dados, f'"{int(info.st_mtime)}-{info.st_size}"'

    def _estatico(self, nome, tipo):
        dados, etag = self._ler_estatico(nome)
        # no-cache = "pode guardar, mas confirme": atualizar o Lumina no
        # computador atualiza o leitor no celular sem limpar o navegador.
        return _Resposta(dados, tipo, cache="no-cache", etag=etag)

    def _pagina_conectar(self, motivo, status):
        """Pagina mostrada a quem nao entra: diz o motivo e traz o leitor de
        QR code para parear de novo."""
        titulo, texto = _RECUSAS.get(motivo, _RECUSAS["sem_chave"])
        try:
            from configuracoes import APP_VERSAO
            dados, _etag = self._ler_estatico("conectar.html")
            pagina = (dados.decode("utf-8").replace("__VERSAO__", APP_VERSAO)
                      .replace("__MODO__", "fora" if motivo == "fora" else "recusado")
                      .replace("__MOTIVO__", motivo if motivo in _RECUSAS else "sem_chave"))
        except Exception:
            pagina = _PAGINA_NEGADA               # instalacao sem o arquivo: o basico
        pagina = pagina.replace("__TITULO__", titulo).replace("__TEXTO__", texto)
        return _Resposta(pagina.encode("utf-8"), "text/html; charset=utf-8", status,
                         imagens_de_fora=True)

    def _guardiao(self):
        """O arquivo que guarda no celular a pagina "conectar" e entrega os
        livros baixados quando o computador nao responde (sw.js). A versao
        vai dentro dele: Lumina atualizado, pagina guardada de novo."""
        from configuracoes import APP_VERSAO
        dados, _etag = self._ler_estatico("sw.js")
        corpo = dados.decode("utf-8").replace("__VERSAO__", APP_VERSAO).encode("utf-8")
        return _Resposta(corpo, "text/javascript; charset=utf-8", cache="no-cache")

    def _pagina_inicial(self, acesso):
        dados, _etag = self._ler_estatico("index.html")
        from configuracoes import APP_VERSAO
        # O bilhete entra so no endereco do manifesto: o sistema do celular o
        # busca SEM os cookies do navegador ao criar o atalho da tela inicial.
        bilhete = ""
        if acesso.aparelho:
            bilhete = self.aparelhos.bilhete_de_atalho(acesso.aparelho["id"])
        html = (dados.decode("utf-8")
                .replace("__ATALHO__", bilhete)
                .replace("__VERSAO__", APP_VERSAO))
        return _Resposta(html.encode("utf-8"), "text/html; charset=utf-8")

    def _manifesto(self, acesso, consulta):
        bilhete = (consulta.get("i") or [""])[0]
        via = INTERNET if acesso.internet else REDE
        if not (bilhete and self.aparelhos.bilhete_vale(bilhete, via)):
            bilhete = ""
            if acesso.aparelho:
                bilhete = self.aparelhos.bilhete_de_atalho(acesso.aparelho["id"])
        icones = [{"src": f"/icone-{lado}.png", "sizes": f"{lado}x{lado}",
                   "type": "image/png", "purpose": "any maskable"} for lado in (192, 512)]
        manifesto = {
            "name": "Lumina", "short_name": "Lumina", "lang": "pt-BR",
            "description": "Sua biblioteca do Lumina no celular.",
            # Com o bilhete: o aplicativo aberto pela tela inicial nao divide
            # cookies com o navegador (iOS) e precisa se apresentar. O bilhete
            # vale uma vez -- vira a chave propria do atalho.
            "start_url": f"/?i={bilhete}" if bilhete else "/", "scope": "/",
            "display": "standalone", "orientation": "any",
            "background_color": "#0B1024", "theme_color": "#0B1024",
            "icons": icones,
        }
        corpo = json.dumps(manifesto, ensure_ascii=False).encode("utf-8")
        return _Resposta(corpo, "application/manifest+json; charset=utf-8")

    # --------------------------------------------------------------- aparelho
    @staticmethod
    def _este_aparelho(acesso):
        """O que o celular mostra sobre si mesmo: nome, via e a ultima troca
        de chave (a chave em si nunca aparece)."""
        aparelho = acesso.aparelho
        if not aparelho:
            raise ErroServidor(404, "Aparelho não identificado.")
        agora = time.time()
        return _json({
            "nome": aparelho["nome"],
            "internet": aparelho["origem"] == INTERNET,
            "atalho": aparelho["tipo"] == "atalho",
            "pareado_ha": max(0, int(agora - aparelho["criado"])),
            "trocas": aparelho["serie"],
            "chave_ha": max(0, int(agora - aparelho["confirmada_em"])),
            "troca_a_cada": registro_de_aparelhos.PERIODO_DE_TROCA,
        })

    def _sair(self, acesso):
        """O proprio celular pede para sair da lista de aparelhos."""
        if not acesso.aparelho:
            raise ErroServidor(404, "Aparelho não identificado.")
        self.aparelhos.remover(acesso.aparelho["id"])
        return _json({"ok": True})

    # ---------------------------------------------------------------- estante
    @staticmethod
    def _banco():
        from database.biblioteca import BancoBiblioteca
        return BancoBiblioteca()

    @staticmethod
    def _caminho_da_capa(livro):
        """Arquivo da capa, ou None. So aceita o que esta gravado no banco ou
        na pasta de capas -- nunca um caminho vindo do pedido."""
        candidato = livro.get("caminho_capa") or ""
        if candidato and os.path.isfile(candidato):
            return candidato
        try:
            from configuracoes import PASTA_CAPAS
        except Exception:
            return None
        # Backup restaurado de outra maquina: o caminho gravado aponta para o
        # usuario antigo, mas o arquivo veio junto para a pasta de capas.
        nomes = [f"{livro.get('id_livro')}.png"]
        if candidato:
            nomes.insert(0, os.path.basename(candidato.replace("\\", "/")))
        for nome in nomes:
            local = os.path.join(PASTA_CAPAS, nome)
            if os.path.isfile(local):
                return local
        return None

    def _estante(self):
        livros = []
        for livro in self._banco().obter_estante():
            total = int(livro.get("total_paginas") or 0)
            pagina = int(livro.get("pagina_atual") or 0)
            capa = self._caminho_da_capa(livro)
            versao_capa = 0
            if capa:
                try:
                    versao_capa = int(os.path.getmtime(capa))
                except OSError:
                    capa = None
            caminho = str(livro.get("caminho_pdf") or "")
            livros.append({
                "id": livro["id_livro"],
                "titulo": livro.get("titulo") or "Sem título",
                "autor": livro.get("autor") or "",
                "paginas": total,
                "pagina": pagina,
                # Mesma conta da estante do computador (ui/estante.py).
                "progresso": round(min(1.0, (pagina + 1) / total), 4) if total > 1 else 0.0,
                "capa": f"/api/capa/{livro['id_livro']}?v={versao_capa}" if capa else None,
                "formato": "epub" if caminho.lower().endswith(".epub") else "pdf",
                "fixado": bool(livro.get("fixado")),
                "acesso": str(livro.get("data_ultimo_acesso") or ""),
                "minutos": int((livro.get("segundos_lidos") or 0) // 60),
                "pasta": livro.get("id_pasta"),
            })
        return _json({"livros": livros, "pastas": self._pastas(),
                      "revisao": self._cartoes_pendentes()})

    @staticmethod
    def _pastas():
        """Pastas da estante, na ordem e no aninhamento em que o computador
        as mostra. `pai` deixa o celular incluir as subpastas no filtro."""
        try:
            from database.pastas import BancoPastas
            arvore = BancoPastas().arvore()
        except Exception:
            return []                            # banco antigo, sem pastas
        return [{"id": pasta["id_pasta"], "nome": str(pasta.get("nome") or "Pasta"),
                 "pai": pasta.get("id_pai"), "nivel": int(profundidade)}
                for pasta, profundidade in arvore]

    def _capa(self, id_livro):
        livro = self._banco().obter_livro(id_livro)
        caminho = self._caminho_da_capa(livro) if livro else None
        if not caminho:
            raise ErroServidor(404, "Este livro não tem capa.")
        try:
            mtime = os.path.getmtime(caminho)
        except OSError:
            raise ErroServidor(404, "Este livro não tem capa.") from None
        with self._trava_cache:
            pronta = self._capas.get(id_livro)
            if pronta and pronta[0] == mtime:
                self._capas.move_to_end(id_livro)
                return _Resposta(pronta[1], pronta[2], cache="private, max-age=86400")
        dados, tipo = self._miniatura(caminho)
        with self._trava_cache:
            self._capas[id_livro] = (mtime, dados, tipo)
            while len(self._capas) > 600:
                self._capas.popitem(last=False)
        # O endereco leva ?v=<data do arquivo>: capa trocada = endereco novo.
        return _Resposta(dados, tipo, cache="private, max-age=86400")

    @staticmethod
    def _miniatura(caminho):
        """Capa reduzida em JPEG: a grade do celular mostra dezenas de uma vez,
        e o PNG original de cada uma pesa dez vezes mais."""
        try:
            import io
            from PIL import Image
            with Image.open(caminho) as imagem:
                imagem = imagem.convert("RGB")
                imagem.thumbnail((400, 600), Image.LANCZOS)
                saida = io.BytesIO()
                imagem.save(saida, "JPEG", quality=84, optimize=True)
            return saida.getvalue(), "image/jpeg"
        except Exception:
            pass
        try:
            with open(caminho, "rb") as arquivo:
                dados = arquivo.read(8 * 1024 * 1024)
        except OSError:
            raise ErroServidor(404, "Este livro não tem capa.") from None
        tipo = _tipo_da_imagem(dados)
        if not tipo:
            raise ErroServidor(404, "Este livro não tem capa.")
        return dados, tipo

    # ------------------------------------------------------------------ livro
    def _abrir(self, id_livro):
        """Documento + motor do livro (chamar COM a trava do fitz)."""
        if not self._ativo:
            raise ErroServidor(503, "O leitor de celular foi desligado no computador.")
        aberto = self._abertos.get(id_livro)
        if aberto is not None:
            self._abertos.move_to_end(id_livro)
            return aberto

        banco = self._banco()
        livro = banco.obter_livro(id_livro)
        if not livro:
            raise ErroServidor(404, "Este livro não está mais na biblioteca.")
        caminho = livro.get("caminho_pdf") or ""
        if not caminho or not os.path.isfile(caminho):
            # 503 e nao 404: o disco pode voltar, e o celular guarda na fila o
            # que foi grifado ate la (404 = "nao existe mais", descarta).
            raise ErroServidor(503, "O arquivo deste livro não foi encontrado no computador "
                                    "(foi movido, renomeado ou está num disco desconectado).")

        from configuracoes import RENDERIZACOES, preset_render
        from services import pdf_service
        from services.reflow import MotorReflow
        try:
            doc = pdf_service.abrir(caminho)
        except Exception:
            raise ErroServidor(500, "Não foi possível abrir o arquivo deste livro.") from None
        try:
            if pdf_service.bloqueado(doc):
                raise ErroServidor(
                    423, "Este PDF é protegido por senha. Abra-o uma vez no Lumina do "
                         "computador para a senha ficar lembrada; depois ele abre aqui também.")
            if len(doc) == 0:
                raise ErroServidor(500, "Este arquivo não tem páginas.")
            motor = MotorReflow(doc)
            # Mesmo criterio do leitor: escolha do usuario para o livro, senao
            # o que o motor detectou.
            escolhido = (banco.obter_preferencias(id_livro).get("render") or "auto").lower()
            render = escolhido if escolhido in RENDERIZACOES else motor.render_detectado
            aberto = _LivroAberto(id_livro, doc, motor, preset_render(render))
        except ErroServidor:
            doc.close()
            raise
        except Exception:
            doc.close()
            raise ErroServidor(500, "Não foi possível preparar este livro para leitura.") from None

        self._abertos[id_livro] = aberto
        while len(self._abertos) > _MAX_LIVROS_ABERTOS:
            _id, antigo = self._abertos.popitem(last=False)
            try:
                antigo.doc.close()
            except Exception:
                pass
        return aberto

    def _livro(self, id_livro):
        banco = self._banco()
        livro = banco.obter_livro(id_livro)
        if not livro:
            raise ErroServidor(404, "Este livro não está mais na biblioteca.")
        with self._trava_fitz:
            aberto = self._abrir(id_livro)
            sumario = self._sumario(aberto)
            proporcao = None
            if aberto.como_imagem:
                try:
                    retangulo = aberto.doc.load_page(0).rect
                    proporcao = round(retangulo.height / max(1.0, retangulo.width), 4)
                except Exception:
                    proporcao = None
        pagina = max(0, min(int(livro.get("pagina_atual") or 0), aberto.total - 1))
        return _json({
            "id": id_livro,
            "titulo": livro.get("titulo") or "Sem título",
            "autor": livro.get("autor") or "",
            "paginas": aberto.total,
            "pagina": pagina,
            "modo": "imagem" if aberto.como_imagem else "texto",
            # Altura/largura da pagina: o celular reserva o espaco da imagem
            # antes de ela chegar e a tela nao pula.
            "proporcao": proporcao,
            "sumario": sumario,
        })

    @staticmethod
    def _sumario(aberto):
        try:
            from services import sumario
            itens = sumario.obter(aberto.doc)
        except Exception:
            itens = []
        saida = []
        for item in itens or []:
            try:
                nivel, titulo, pagina = int(item[0]), str(item[1]).strip(), int(item[2])
            except (TypeError, ValueError, IndexError):
                continue
            if not titulo:
                continue
            # O sumario conta a partir de 1 (e usa -1 para destino quebrado).
            saida.append({"n": max(1, min(nivel, 6)), "t": titulo[:200],
                          "p": max(0, min(pagina - 1, aberto.total - 1))})
        return saida

    # ---------------------------------------------------------------- paginas
    def _paginas_do_livro(self, id_livro, consulta):
        def inteiro(chave, padrao):
            try:
                return int((consulta.get(chave) or [padrao])[0])
            except (TypeError, ValueError):
                raise ErroServidor(400, "Intervalo de páginas inválido.") from None

        de = inteiro("de", 0)
        ate = inteiro("ate", de)
        with self._trava_fitz:
            total = self._abrir(id_livro).total
        if de < 0 or de >= total or ate < de:
            raise ErroServidor(400, "Intervalo de páginas inválido.")
        ate = min(ate, total - 1, de + _MAX_PAGINAS_POR_PEDIDO - 1)
        partes = [self._pagina_pronta(id_livro, numero).json for numero in range(de, ate + 1)]
        corpo = ('{"paginas":[' + ",".join(partes) + "]}").encode("utf-8")
        return _Resposta(corpo)

    def _imagem(self, id_livro, numero, indice):
        with self._trava_fitz:
            total = self._abrir(id_livro).total
        if numero >= total:
            raise ErroServidor(404, "Imagem não encontrada.")
        pronta = self._pagina_pronta(id_livro, numero)
        if indice >= len(pronta.imagens):
            raise ErroServidor(404, "Imagem não encontrada.")
        dados, tipo = pronta.imagens[indice]
        return _Resposta(dados, tipo, cache="private, max-age=3600")

    def _do_cache(self, chave):
        with self._trava_cache:
            pronta = self._paginas.get(chave)
            if pronta is not None:
                self._paginas.move_to_end(chave)
            return pronta

    def _pagina_pronta(self, id_livro, numero):
        chave = (id_livro, numero)
        pronta = self._do_cache(chave)
        if pronta is not None:
            return pronta
        with self._trava_fitz:
            # Outro pedido pode ter montado a mesma pagina enquanto este
            # esperava a trava (o celular pede vizinhas em paralelo).
            pronta = self._do_cache(chave)
            if pronta is not None:
                return pronta
            aberto = self._abrir(id_livro)
            pronta = self._montar_pagina(aberto, numero)
        with self._trava_cache:
            self._paginas[chave] = pronta
            self._bytes_cache += pronta.bytes
            while self._paginas and (len(self._paginas) > _MAX_PAGINAS_CACHE
                                     or self._bytes_cache > _MAX_BYTES_CACHE):
                if len(self._paginas) == 1:
                    break                       # a pagina pedida nunca sai
                _chave, antiga = self._paginas.popitem(last=False)
                self._bytes_cache -= antiga.bytes
        return pronta

    def _montar_pagina(self, aberto, numero):
        """Converte a pagina do motor no formato do leitor web."""
        imagens = []
        blocos = []
        blocos_motor = []

        def anexar_imagem(bloco):
            dados, tipo, largura, altura = _compactar_imagem(
                bloco.imagem, bloco.largura_img, bloco.altura_img,
                manter_png=bool(getattr(bloco, "recolorir", False)))
            imagens.append((dados, tipo))
            item = {"t": "imagem",
                    "u": f"/api/livro/{aberto.id_livro}/img/{numero}/{len(imagens) - 1}",
                    "w": int(largura or 0), "h": int(altura or 0)}
            if getattr(bloco, "recolorir", False):
                # Recorte de texto em tons de cinza: o celular o pinta com a
                # cor do tema, na altura de `corpos` linhas de texto.
                item["rec"] = 1
                item["corpos"] = round(float(getattr(bloco, "altura_em_corpos", 0) or 0), 2)
            blocos.append(item)

        if aberto.como_imagem:
            bloco = aberto.motor.pagina_inteira(numero, escala=2.0)
            if bloco is not None and bloco.imagem:
                anexar_imagem(bloco)
        else:
            anterior = None
            if numero > 0:
                vizinha = self._do_cache((aberto.id_livro, numero - 1))
                if vizinha is not None:
                    anterior = vizinha.ultimo
                else:
                    # So os blocos da anterior, direto do motor (que guarda as
                    # ultimas paginas). Montar a vizinha inteira por aqui
                    # puxaria a anterior dela, e assim ate a pagina zero.
                    try:
                        anterior = _ultimo_texto(aberto.motor.pagina(numero - 1).blocos)
                    except Exception:
                        anterior = None
            primeiro = True
            blocos_motor = aberto.motor.pagina(numero).blocos
            itens, _texto = _mapa_canonico(aberto.motor, blocos_motor)
            for bloco, inicio, lingua in itens:
                if bloco.tipo == "imagem":
                    if bloco.imagem:
                        anexar_imagem(bloco)
                        primeiro = False
                    continue
                texto = bloco.texto
                if not texto:
                    continue
                item = self._bloco_de_texto(aberto, bloco, lingua)
                # Onde o texto deste bloco comeca no texto da pagina: e com
                # isto que o celular pinta os grifos e diz onde criou um.
                item["o"] = inicio
                if primeiro and _continua_paragrafo(anterior, bloco.tipo, texto):
                    item["cont"] = 1
                primeiro = False
                blocos.append(item)
            if not blocos:
                # Nada aproveitavel, mas a pagina tem desenho: mostra como e.
                try:
                    pagina = aberto.doc.load_page(numero)
                    tem_conteudo = bool(pagina.get_images()) or bool(pagina.get_drawings())
                except Exception:
                    tem_conteudo = False
                if tem_conteudo:
                    bloco = aberto.motor.pagina_inteira(numero, escala=2.0)
                    if bloco is not None and bloco.imagem:
                        anexar_imagem(bloco)

        texto_json = json.dumps({"n": numero, "blocos": blocos}, ensure_ascii=False,
                                separators=(",", ":"))
        return _PaginaPronta(texto_json, imagens, _ultimo_texto(blocos_motor))

    @staticmethod
    def _bloco_de_texto(aberto, bloco, lingua=None):
        texto = bloco.texto
        tipo = bloco.tipo
        item = {"t": tipo, "x": texto}
        if tipo == "titulo":
            item["n"] = max(1, min(3, int(bloco.nivel or 1)))
        elif tipo == "codigo":
            if aberto.realce_codigo:
                try:
                    from services import realce
                    dominante = aberto.motor.linguagem_dominante
                    lingua = lingua or realce.detectar(texto, dominante)
                    item["lingua"] = realce.nome_exibicao(lingua)
                    item["cores"] = [[ini, fim, classe] for ini, fim, classe
                                     in realce.tokenizar(texto, lingua=lingua,
                                                         dominante=dominante)]
                except Exception:
                    pass
        elif tipo == "paragrafo" and aberto.destacar_avisos:
            try:
                from services import reflow
                padrao = getattr(reflow, "_RE_AVISO", None)
                if padrao is not None and padrao.match(texto):
                    item["t"] = "destaque"
            except Exception:
                pass
        if bloco.hifen_final:
            item["hifen"] = 1
        if aberto.mono_inline and bloco.mono:
            item["mono"] = [[int(ini), int(fim)] for ini, fim in bloco.mono]
        notas = getattr(bloco, "notas", None)
        if notas:
            item["notas"] = [[int(ini), int(fim), str(nota)] for ini, fim, nota in notas]
        return item

    # ---------------------------------------------------------------- posicao
    def _ler_posicao(self, id_livro):
        livro = self._banco().obter_livro(id_livro)
        if not livro:
            raise ErroServidor(404, "Este livro não está mais na biblioteca.")
        return _json({"pagina": int(livro.get("pagina_atual") or 0),
                      "paginas": int(livro.get("total_paginas") or 0),
                      "acesso": str(livro.get("data_ultimo_acesso") or "")})

    def _gravar_posicao(self, id_livro, corpo):
        try:
            dados = json.loads(corpo.decode("utf-8") or "{}")
            pagina = int(dados["pagina"])
            segundos = int(dados.get("segundos") or 0)
            base = dados.get("base")
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            raise ErroServidor(400, "Posição de leitura inválida.") from None
        banco = self._banco()
        livro = banco.obter_livro(id_livro)
        if not livro:
            raise ErroServidor(404, "Este livro não está mais na biblioteca.")
        total = int(livro.get("total_paginas") or 0)
        with self._trava_fitz:
            aberto = self._abertos.get(id_livro)
            if aberto is not None:
                total = aberto.total
        pagina = max(0, pagina)
        if total > 0:
            pagina = min(pagina, total - 1)
        # `base`: a pagina do computador que o celular conhecia. Igual a dele,
        # ninguem virou pagina no celular: entra so o tempo -- antes, olhar o
        # telefone devolvia o livro do computador para a pagina antiga.
        if base is not None and base == pagina:
            pagina = int(livro.get("pagina_atual") or 0)
        mudou = pagina != int(livro.get("pagina_atual") or 0)
        if mudou:
            # definir_pagina e o mesmo caminho do leitor do computador: zera a
            # rolagem (era da pagina antiga), sobe o livro em "continuar
            # lendo" e conta as paginas no diario de leitura.
            banco.definir_pagina(id_livro, pagina)
        if segundos > 0:
            banco.somar_tempo_leitura(id_livro, min(segundos, _MAX_SEGUNDOS_POR_AVISO))
        if mudou and self.ao_mudar_posicao is not None:
            try:
                self.ao_mudar_posicao(id_livro, pagina)
            except Exception:
                pass
        return _json({"ok": True, "pagina": pagina})

    # ------------------------------------------------------------------ busca
    def _texto_para_busca(self, id_livro, numero):
        """(texto corrido, texto dobrado) da pagina, do cache ou do arquivo."""
        with self._trava_cache:
            if self._livro_da_busca == id_livro:
                pronto = self._textos_da_busca.get(numero)
                if pronto is not None:
                    return pronto
        from services import pdf_service
        # A trava e pega POR PAGINA: entre uma e outra, quem esta lendo
        # consegue virar a pagina.
        with self._trava_fitz:
            aberto = self._abrir(id_livro)
            try:
                texto = pdf_service.texto_da_pagina(aberto.doc, numero) or ""
            except Exception:
                texto = ""
        plano = _RE_ESPACOS.sub(" ", _RE_HIFEN_DE_LINHA.sub("", texto)).strip()
        pronto = (plano, _dobrar(plano))
        with self._trava_cache:
            if self._livro_da_busca != id_livro:
                self._livro_da_busca = id_livro
                self._textos_da_busca = {}
            self._textos_da_busca[numero] = pronto
        return pronto

    def _buscar(self, id_livro, consulta):
        """Ocorrencias do termo a partir da pagina `de`, sem acento nem caixa.

        Devolve um lote e, em `proxima`, a pagina de onde continuar (None
        quando o livro acabou). Mesma fonte de texto da busca do computador
        (pdf_service.texto_da_pagina), que inclui o OCR dos escaneados.
        """
        termo = _RE_ESPACOS.sub(" ", (consulta.get("q") or [""])[0]).strip()[:_MAX_TERMO_BUSCA]
        if len(termo) < 2:
            raise ErroServidor(400, "Digite ao menos 2 letras para buscar.")
        try:
            de = int((consulta.get("de") or [0])[0])
        except (TypeError, ValueError):
            raise ErroServidor(400, "Página de início da busca inválida.") from None
        with self._trava_fitz:
            total = self._abrir(id_livro).total
        if de < 0 or de > total:
            raise ErroServidor(400, "Página de início da busca inválida.")

        alvo = _dobrar(termo)
        resultados = []
        comeco = time.monotonic()
        numero = de
        while numero < total:
            plano, dobrado = self._texto_para_busca(id_livro, numero)
            posicao, ordem = dobrado.find(alvo), 0
            while posicao >= 0 and ordem < _MAX_ACHADOS_POR_PAGINA:
                antes, achado, depois = _trecho_de_busca(plano, posicao, len(alvo))
                resultados.append({"p": numero, "i": ordem, "a": antes, "x": achado,
                                   "d": depois})
                ordem += 1
                posicao = dobrado.find(alvo, posicao + len(alvo))
            numero += 1
            if (len(resultados) >= _MAX_ACHADOS_POR_PEDIDO
                    or time.monotonic() - comeco > _SEGUNDOS_POR_BUSCA):
                break
        return _json({"q": termo, "resultados": resultados, "paginas": total,
                      "proxima": numero if numero < total else None})

    # ------------------------------------------------- marcadores, grifos, notas
    @staticmethod
    def _corpo_json(corpo):
        try:
            dados = json.loads(corpo.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            dados = None
        if not isinstance(dados, dict):
            raise ErroServidor(400, "Pedido inválido.")
        return dados

    def _livro_do_banco(self, id_livro):
        banco = self._banco()
        livro = banco.obter_livro(id_livro)
        if not livro:
            raise ErroServidor(404, "Este livro não está mais na biblioteca.")
        return banco, livro

    def _avisar_marcacoes(self, id_livro, pagina):
        if self.ao_mudar_marcacoes is not None:
            try:
                self.ao_mudar_marcacoes(id_livro, pagina)
            except Exception:
                pass

    @staticmethod
    def _grifos_da_pagina(banco, id_livro, pagina):
        from configuracoes import normalizar_cor_grifo
        return [{"id": grifo["id_grifo"], "p": int(pagina),
                 "a": int(grifo["inicio_char"]), "b": int(grifo["fim_char"]),
                 "cor": normalizar_cor_grifo(grifo.get("cor")),
                 "x": (grifo.get("trecho") or "")[:_MAX_TRECHO_LISTA]}
                for grifo in banco.listar_grifos(id_livro, pagina)]

    @staticmethod
    def _notas_do_livro(banco, id_livro):
        return [{"p": int(pagina), "x": nota}
                for pagina, nota in banco.listar_notas(id_livro)
                if (nota or "").strip()]

    def _marcacoes(self, id_livro):
        """Marcadores, grifos e notas do livro -- os mesmos do computador."""
        banco, _livro = self._livro_do_banco(id_livro)
        grifos = []
        for pagina in sorted(banco.paginas_com_grifo(id_livro)):
            grifos.extend(self._grifos_da_pagina(banco, id_livro, pagina))
        return _json({
            "marcadores": [{"p": int(pagina), "r": rotulo}
                           for pagina, rotulo in banco.listar_favoritos(id_livro)],
            "grifos": grifos,
            "notas": self._notas_do_livro(banco, id_livro),
        })

    def _pagina_do_pedido(self, dados, livro, id_livro):
        try:
            pagina = int(dados["pagina"])
        except (KeyError, TypeError, ValueError):
            raise ErroServidor(400, "Página inválida.") from None
        total = int(livro.get("total_paginas") or 0)
        with self._trava_fitz:
            aberto = self._abertos.get(id_livro)
            if aberto is not None:
                total = aberto.total
        if pagina < 0 or (total > 0 and pagina >= total):
            raise ErroServidor(400, "Página inválida.")
        return pagina

    def _gravar_marcador(self, id_livro, corpo):
        """Marca ou desmarca uma pagina. O pedido diz o estado DESEJADO (e nao
        "inverta"): repetido por causa de um Wi-Fi ruim, da no mesmo."""
        dados = self._corpo_json(corpo)
        banco, livro = self._livro_do_banco(id_livro)
        pagina = self._pagina_do_pedido(dados, livro, id_livro)
        marcar = bool(dados.get("marcado", True))
        if marcar != banco.eh_favorito(id_livro, pagina):
            if marcar:
                banco.alternar_favorito(id_livro, pagina)
            else:
                banco.remover_favorito(id_livro, pagina)
            self._avisar_marcacoes(id_livro, pagina)
        return _json({"ok": True, "pagina": pagina, "marcado": marcar,
                      "marcadores": [{"p": int(p), "r": rotulo}
                                     for p, rotulo in banco.listar_favoritos(id_livro)]})

    def _gravar_grifo(self, id_livro, corpo):
        """Cria um grifo ({pagina, inicio, fim, cor}), troca a cor
        ({pagina, id, cor}) ou apaga ({pagina, id, apagar}). Responde com os
        grifos da pagina como ficaram."""
        from configuracoes import normalizar_cor_grifo
        dados = self._corpo_json(corpo)
        banco, livro = self._livro_do_banco(id_livro)
        pagina = self._pagina_do_pedido(dados, livro, id_livro)
        cor = normalizar_cor_grifo(dados.get("cor"))

        if "id" in dados:
            try:
                id_grifo = int(dados["id"])
            except (TypeError, ValueError):
                raise ErroServidor(400, "Grifo inválido.") from None
            # So mexe em grifo DESTE livro e desta pagina: o id sozinho
            # deixaria um pedido torto apagar o grifo de outro livro.
            if id_grifo not in {g["id_grifo"] for g in banco.listar_grifos(id_livro, pagina)}:
                raise ErroServidor(404, "Este grifo não existe mais.")
            if dados.get("apagar"):
                banco.remover_grifo_por_id(id_grifo)
            else:
                banco.definir_cor_grifo(id_grifo, cor)
        else:
            try:
                inicio, fim = int(dados["inicio"]), int(dados["fim"])
            except (KeyError, TypeError, ValueError):
                raise ErroServidor(400, "Trecho inválido.") from None
            with self._trava_fitz:
                aberto = self._abrir(id_livro)
                if pagina >= aberto.total:
                    raise ErroServidor(400, "Página inválida.")
                if aberto.como_imagem:
                    raise ErroServidor(400, "Este livro é mostrado como imagem: "
                                            "não há texto para grifar.")
                _itens, texto = _mapa_canonico(aberto.motor, aberto.motor.pagina(pagina).blocos)
            inicio, fim = max(0, inicio), min(fim, len(texto))
            inicio, fim = _reencontrar(texto, inicio, fim, dados.get("trecho"))
            # Espaco e quebra de linha nas pontas da selecao nao sao grifo.
            while inicio < fim and (texto[inicio].isspace() or texto[inicio] == _MARCA_IMAGEM):
                inicio += 1
            while fim > inicio and (texto[fim - 1].isspace() or texto[fim - 1] == _MARCA_IMAGEM):
                fim -= 1
            if fim <= inicio:
                raise ErroServidor(400, "Selecione um trecho de texto para grifar.")

            def gravar(a, b):
                trecho = texto[a:b].replace(_MARCA_IMAGEM, "").strip()
                if trecho:
                    banco.adicionar_grifo(id_livro, pagina, a, b, trecho, cor)

            # Mesma regra do computador (ui/leitor.py, grifar_selecao): grifo
            # que ja existe no trecho so troca de cor -- o cartao de revisao
            # dele continua -- e o grifo novo entra apenas nos vaos.
            cursor = inicio
            for grifo in banco.listar_grifos(id_livro, pagina):
                if not (grifo["inicio_char"] < fim and grifo["fim_char"] > inicio):
                    continue
                if normalizar_cor_grifo(grifo.get("cor")) != cor:
                    banco.definir_cor_grifo(grifo["id_grifo"], cor)
                if grifo["inicio_char"] > cursor:
                    gravar(cursor, grifo["inicio_char"])
                cursor = max(cursor, grifo["fim_char"])
            if cursor < fim:
                gravar(cursor, fim)
        self._avisar_marcacoes(id_livro, pagina)
        return _json({"ok": True, "pagina": pagina,
                      "grifos": self._grifos_da_pagina(banco, id_livro, pagina)})

    def _gravar_nota(self, id_livro, corpo):
        """Escreve, troca ou apaga (texto vazio) a nota de uma pagina:
        {pagina, texto}. E a mesma nota -- uma por pagina -- do leitor do
        computador, gravada pela mesma funcao do banco.

        `base` (opcional) e o texto que o celular tinha quando a nota foi
        escrita SEM o computador por perto. Se nesse meio tempo a nota mudou
        no computador, nada se perde: as duas ficam, uma abaixo da outra.
        """
        dados = self._corpo_json(corpo)
        banco, livro = self._livro_do_banco(id_livro)
        pagina = self._pagina_do_pedido(dados, livro, id_livro)
        texto = dados.get("texto", "")
        base = dados.get("base")
        if not isinstance(texto, str) or not (base is None or isinstance(base, str)):
            raise ErroServidor(400, "Nota inválida.")
        texto = texto.strip()
        if len(texto) > _MAX_NOTA:
            raise ErroServidor(400, f"A nota passou de {_MAX_NOTA} letras. Encurte o texto.")
        atual = (banco.obter_nota(id_livro, pagina) or "").strip()
        if base is not None and atual and atual != base.strip() and atual != texto:
            texto = f"{atual}\n\n{texto}"[:_MAX_NOTA] if texto else atual
        if texto != atual:
            banco.salvar_nota(id_livro, pagina, texto)
            self._avisar_marcacoes(id_livro, pagina)
        return _json({"ok": True, "pagina": pagina, "texto": texto,
                      "notas": self._notas_do_livro(banco, id_livro)})

    # ---------------------------------------------------------------- revisao
    # Os cartoes sao os do computador (services/revisao.py): a fila, a ordem e
    # o agendamento (SM-2, ou o ajustado ao historico da pessoa) saem das
    # mesmas funcoes que a janela "Revisao" usa -- inclusive o historico de
    # respostas, gravado por registrar_resposta.
    @staticmethod
    def _cartoes_pendentes():
        """Quantos cartoes vencem hoje, ja contando os grifos novos (que viram
        cartao aqui como viram ao abrir a revisao no computador)."""
        try:
            from services import revisao
            revisao.sincronizar_grifos()
            return int(revisao.contar_pendentes())
        except Exception:
            return 0                             # banco antigo, sem a tabela

    def _revisao(self):
        from services import revisao
        try:
            revisao.sincronizar_grifos()
            cartoes = revisao.cartoes_para_hoje(limite=_MAX_CARTOES_POR_PEDIDO)
            pendentes = int(revisao.contar_pendentes())
        except Exception:
            raise ErroServidor(500, "Não foi possível carregar os cartões de revisão.") from None
        return _json({
            "pendentes": pendentes,
            "cartoes": [{"id": cartao.id_cartao, "frente": cartao.frente,
                         "verso": cartao.verso,
                         # So aponta para o livro que ainda esta na estante.
                         "livro": cartao.id_livro if cartao.titulo_livro is not None else None,
                         "titulo": cartao.titulo_livro or "",
                         "pagina": cartao.pagina, "novo": cartao.novo}
                        for cartao in cartoes],
        })

    def _responder_cartao(self, corpo):
        """Resposta a um cartao: {cartao, nota}, nota de 0 a 5 como no
        computador (Errei 1, Dificil 3, Bom 4, Facil 5). O agendamento e o de
        services/revisao.py -- nada e calculado aqui."""
        from services import revisao
        dados = self._corpo_json(corpo)
        id_cartao, nota = dados.get("cartao"), dados.get("nota")
        if (not isinstance(id_cartao, int) or not isinstance(nota, int)
                or isinstance(id_cartao, bool) or isinstance(nota, bool)
                or not 0 <= nota <= 5):
            raise ErroServidor(400, "Resposta inválida.")
        if revisao.obter_cartao(id_cartao) is None:
            raise ErroServidor(404, "Este cartão não existe mais.")
        cartao = revisao.registrar_resposta(id_cartao, nota)
        pendentes = int(revisao.contar_pendentes())
        if self.ao_mudar_revisao is not None:
            try:
                self.ao_mudar_revisao(pendentes)
            except Exception:
                pass
        # dias_agendados, nao intervalo_dias: com os intervalos ajustados ao
        # historico da pessoa, o que vale e a data marcada (intervalo_dias
        # segue o SM-2 puro, que serve de referencia ao ajuste).
        return _json({"ok": True, "cartao": id_cartao, "proxima": cartao.proxima_revisao,
                      "intervalo": cartao.dias_agendados, "pendentes": pendentes})
