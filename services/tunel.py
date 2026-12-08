# services/tunel.py
"""Endereco publico para o leitor de celular (ler fora de casa).

O servidor do celular (services/servidor_celular.py) so e alcancado de dentro
da rede de casa. Para chegar nele de qualquer lugar sem mexer no roteador,
este modulo roda o `cloudflared`, o programa de tunel da Cloudflare: ele abre
uma conexao DE DENTRO PARA FORA e recebe um endereco https temporario
(https://<palavras>.trycloudflare.com) que entrega os pedidos ao servidor
local. Nao precisa de conta.

O que isto significa, sem enfeite:
  - enquanto estiver ligado, o endereco e alcancavel por qualquer pessoa na
    internet; quem barra a entrada e a portaria do servidor (aparelhos
    pareados pelo QR code, services/aparelhos.py);
  - o trafego passa pelos servidores da Cloudflare, que termina o https;
  - o endereco MUDA a cada vez que o tunel e ligado. Aparelho pareado por um
    endereco nao vale no seguinte: e preciso ler o QR code de novo.

O `cloudflared` nao vem dentro do Lumina (sao 55 MB). E baixado na primeira
vez, da pagina oficial de versoes no GitHub, e so e aceito se o SHA-256 do
arquivo bater com o publicado ali. Fica em %APPDATA%\\Lumina\\ferramentas.

ENDERECO FIXO (opcional): quem tem uma conta na Cloudflare e um dominio la
pode criar um tunel com nome ("Zero Trust > Networks > Tunnels"), apontar um
endereco dele para http://localhost:8765 e colar aqui a chave do tunel. O
endereco passa a ser sempre o mesmo: os aparelhos pareados continuam valendo
e o atalho da tela inicial nunca quebra.

    tunel = Tunel(ao_mudar=...)
    tunel.ligar(porta)        # nao bloqueia; acompanha por tunel.estado
    tunel.ligar(porta, {"endereco": "https://ler.exemplo.com", "token": "eyJ..."})
    tunel.desligar()
"""
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

from core.paths import user_path

PARADO, BAIXANDO, LIGANDO, ATIVO, ERRO = "parado", "baixando", "ligando", "ativo", "erro"

URL_VERSOES = "https://api.github.com/repos/cloudflare/cloudflared/releases/latest"
_AGENTE = "Lumina"
_RE_ENDERECO = re.compile(r"https://[a-z0-9]+(?:-[a-z0-9]+)+\.trycloudflare\.com")
_RE_DOMINIO = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?[.])+[a-z]{2,24}$")
_RE_TOKEN = re.compile(r"^[A-Za-z0-9_=-]{80,600}$")
_ESPERA_ENDERECO = 45            # segundos ate o cloudflared dizer o endereco
_ESPERA_NO_AR = 40               # segundos ate o endereco responder de fato
_TAMANHO_MINIMO = 5 * 1024 * 1024
_TAMANHO_MAXIMO = 200 * 1024 * 1024


def normalizar_endereco(texto):
    """"ler.exemplo.com/" -> "https://ler.exemplo.com". "" se nao for um
    endereco de site (so o nome: sem caminho, porta ou usuario)."""
    texto = (texto or "").strip().lower()
    if texto.startswith("http://"):
        texto = texto[len("http://"):]
    elif texto.startswith("https://"):
        texto = texto[len("https://"):]
    texto = texto.rstrip("/")
    if not _RE_DOMINIO.match(texto):
        return ""
    return "https://" + texto


def extrair_token(texto):
    """A chave do tunel, mesmo quando a pessoa cola o comando inteiro que o
    painel da Cloudflare mostra ("cloudflared.exe service install eyJ...")."""
    for pedaco in reversed((texto or "").replace('"', " ").split()):
        if _RE_TOKEN.match(pedaco):
            return pedaco
    return ""


class ErroDoTunel(Exception):
    """Falha com mensagem pronta para a pessoa."""


class _Cancelado(Exception):
    pass


def _nome_do_programa():
    """Arquivo do cloudflared para esta maquina, ou None se nao ha."""
    if sys.platform != "win32":
        return None
    maquina = platform.machine().lower()
    # ARM64 roda o de 64 bits pela emulacao do Windows 11.
    return ("cloudflared-windows-386.exe" if maquina in ("x86", "i386", "i686")
            else "cloudflared-windows-amd64.exe")


def caminho_do_programa():
    return os.path.join(user_path("ferramentas"), "cloudflared.exe")


def instalado():
    try:
        return os.path.getsize(caminho_do_programa()) >= _TAMANHO_MINIMO
    except OSError:
        return False


def _matar_junto(processo):
    """Amarra o processo a este: se o Lumina morrer (ate travado), o Windows
    encerra o tunel junto. Sem isto um tunel orfao ficaria ligado. Devolve a
    alca do "job" (tem de ficar viva) ou None."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class _Basico(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                        ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD),
                        ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t),
                        ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t),
                        ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class _Contadores(ctypes.Structure):
            _fields_ = [(nome, ctypes.c_uint64) for nome in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class _Estendido(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", _Basico),
                        ("IoInfo", _Contadores),
                        ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                ctypes.c_void_p, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = _Estendido()
        info.BasicLimitInformation.LimitFlags = 0x2000      # KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            return None
        if not k32.AssignProcessToJobObject(job, int(processo._handle)):
            return None
        return job
    except Exception:
        return None


class Tunel:

    def __init__(self, ao_mudar=None):
        self.estado = PARADO
        self.url = None
        self.progresso = 0.0             # do download, 0..1
        self.fixo = False                # usando o endereco fixo da pessoa?
        self.mensagem = ""               # o que deu errado (estado ERRO)
        # Chamado sem argumentos, numa thread de trabalho, a cada mudanca.
        self.ao_mudar = ao_mudar
        self._trava = threading.Lock()
        self._geracao = 0                # cada ligar/desligar invalida o anterior
        self._processo = None
        self._job = None

    # ------------------------------------------------------------------ estado
    def _mudar(self, geracao, estado, **campos):
        with self._trava:
            if geracao != self._geracao:
                return False
            self.estado = estado
            for nome, valor in campos.items():
                setattr(self, nome, valor)
        self._avisar()
        return True

    def _avisar(self):
        if self.ao_mudar is not None:
            try:
                self.ao_mudar()
            except Exception as erro:
                print(f"[Tunel] Aviso de mudanca falhou: {erro}")

    def _conferir(self, geracao):
        if geracao != self._geracao:
            raise _Cancelado()

    # ----------------------------------------------------------- ligar/desligar
    def ligar(self, porta, fixo=None):
        """Comeca a abrir o endereco publico para o servidor em `porta`.

        `fixo` = {"endereco": "https://...", "token": "..."} usa o tunel com
        nome da propria pessoa (endereco que nao muda); sem ele, um endereco
        temporario.
        """
        if fixo and not (fixo.get("endereco") and fixo.get("token")):
            fixo = None
        with self._trava:
            if self.estado in (BAIXANDO, LIGANDO, ATIVO):
                return
            self._geracao += 1
            geracao = self._geracao
            self.estado = LIGANDO if instalado() else BAIXANDO
            self.url, self.mensagem, self.progresso = None, "", 0.0
            self.fixo = bool(fixo)
        self._avisar()
        threading.Thread(target=self._trabalhar, args=(int(porta), geracao, fixo),
                         daemon=True, name="lumina-tunel").start()

    def desligar(self):
        with self._trava:
            self._geracao += 1
            processo, self._processo = self._processo, None
            mudou = self.estado != PARADO
            self.estado, self.url, self.mensagem = PARADO, None, ""
        self._encerrar(processo)
        if mudou:
            self._avisar()

    @staticmethod
    def _encerrar(processo):
        if processo is None:
            return
        try:
            processo.terminate()
            processo.wait(timeout=4)
        except Exception:
            try:
                processo.kill()
            except Exception:
                pass

    def _trabalhar(self, porta, geracao, fixo=None):
        try:
            if not instalado():
                self._mudar(geracao, BAIXANDO)
                self._baixar(geracao)
            self._conferir(geracao)
            self._mudar(geracao, LIGANDO)
            self._abrir(porta, geracao, fixo)
        except _Cancelado:
            pass
        except ErroDoTunel as erro:
            self._falhar(geracao, str(erro))
        except Exception as erro:
            self._falhar(geracao, f"O endereço público não pôde ser aberto ({erro}).")

    def _falhar(self, geracao, mensagem):
        with self._trava:
            if geracao != self._geracao:
                return
            processo, self._processo = self._processo, None
        self._encerrar(processo)
        self._mudar(geracao, ERRO, url=None, mensagem=mensagem)

    # ---------------------------------------------------------------- download
    def _baixar(self, geracao):
        nome = _nome_do_programa()
        if not nome:
            raise ErroDoTunel("O acesso pela internet só está disponível no Windows.")
        pedido = urllib.request.Request(URL_VERSOES, headers={
            "User-Agent": _AGENTE, "Accept": "application/vnd.github+json"})
        try:
            with urllib.request.urlopen(pedido, timeout=20) as resposta:
                versao = json.loads(resposta.read().decode("utf-8"))
        except (OSError, ValueError):
            raise ErroDoTunel("Não foi possível baixar o programa auxiliar: o computador "
                              "está sem internet ou o GitHub não respondeu.") from None
        arquivo = next((a for a in versao.get("assets") or [] if a.get("name") == nome), None)
        resumo = str((arquivo or {}).get("digest") or "")
        endereco = str((arquivo or {}).get("browser_download_url") or "")
        # Sem a impressao digital publicada nao ha como conferir o arquivo:
        # melhor nao ligar do que rodar um programa que nao se sabe qual e.
        if (not resumo.startswith("sha256:") or
                not endereco.startswith("https://github.com/cloudflare/cloudflared/")):
            raise ErroDoTunel("O programa auxiliar não pôde ser conferido na página "
                              "oficial. Tente de novo mais tarde.")
        destino = caminho_do_programa()
        parcial = destino + ".baixando"
        conta = hashlib.sha256()
        total = int(arquivo.get("size") or 0)
        recebido = 0
        try:
            pedido = urllib.request.Request(endereco, headers={"User-Agent": _AGENTE})
            with urllib.request.urlopen(pedido, timeout=30) as resposta, \
                    open(parcial, "wb") as saida:
                while True:
                    self._conferir(geracao)
                    pedaco = resposta.read(256 * 1024)
                    if not pedaco:
                        break
                    recebido += len(pedaco)
                    if recebido > _TAMANHO_MAXIMO:
                        raise ErroDoTunel("O programa auxiliar veio maior do que o esperado.")
                    conta.update(pedaco)
                    saida.write(pedaco)
                    if total:
                        self._mudar(geracao, BAIXANDO, progresso=min(1.0, recebido / total))
            if conta.hexdigest() != resumo[len("sha256:"):].lower():
                raise ErroDoTunel("O programa auxiliar baixado não confere com o publicado "
                                  "na página oficial e foi descartado.")
            if recebido < _TAMANHO_MINIMO:
                raise ErroDoTunel("O programa auxiliar veio incompleto. Tente de novo.")
            os.replace(parcial, destino)
        except OSError:
            raise ErroDoTunel("O download do programa auxiliar foi interrompido. "
                              "Confira a internet e tente de novo.") from None
        finally:
            try:
                os.remove(parcial)
            except OSError:
                pass

    # ------------------------------------------------------------------- tunel
    @staticmethod
    def _comando(porta, fixo=None):
        """(comando, variaveis de ambiente extras) do cloudflared."""
        if fixo:
            # A chave vai pelo ambiente: na linha de comando qualquer programa
            # da maquina a leria na lista de processos.
            return ([caminho_do_programa(), "tunnel", "--no-autoupdate", "run"],
                    {"TUNNEL_TOKEN": fixo["token"]})
        return ([caminho_do_programa(), "tunnel", "--no-autoupdate",
                 "--url", f"http://127.0.0.1:{porta}"], {})

    def _abrir(self, porta, geracao, fixo=None):
        comando, extras = self._comando(porta, fixo)
        opcoes = {}
        if extras:
            opcoes["env"] = dict(os.environ, **extras)
        if sys.platform == "win32":
            opcoes["creationflags"] = 0x08000000             # CREATE_NO_WINDOW
        try:
            processo = subprocess.Popen(
                comando, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                **opcoes)
        except OSError as erro:
            raise ErroDoTunel(f"O programa auxiliar não pôde ser iniciado ({erro}). O "
                              "antivírus pode tê-lo bloqueado.") from None
        job = _matar_junto(processo)
        with self._trava:
            if geracao != self._geracao:
                self._encerrar(processo)
                raise _Cancelado()
            self._processo, self._job = processo, job

        achado = {"url": fixo["endereco"] if fixo else None, "registrado": False,
                  "recusado": False}
        chegou = threading.Event()

        def ler():
            try:
                for linha in processo.stdout:
                    if achado["url"] is None:
                        endereco = _RE_ENDERECO.search(linha)
                        if endereco:
                            achado["url"] = endereco.group(0)
                    if "Registered tunnel connection" in linha:
                        achado["registrado"] = True
                    if "token is not valid" in linha or "Unauthorized" in linha:
                        achado["recusado"] = True
                    if achado["url"] and achado["registrado"]:
                        chegou.set()
            except Exception:
                pass
            chegou.set()
            # O programa saiu. Se era o tunel em uso, o endereco morreu.
            if self._processo is processo:
                self._falhar(geracao, "O endereço público caiu (a internet do computador "
                                      "oscilou ou o programa auxiliar foi fechado). Ligue de "
                                      "novo para gerar outro endereço.")

        threading.Thread(target=ler, daemon=True, name="lumina-tunel-saida").start()

        limite = time.monotonic() + _ESPERA_ENDERECO
        while not chegou.wait(0.25):
            self._conferir(geracao)
            if time.monotonic() > limite:
                break
        self._conferir(geracao)
        if fixo and (achado["recusado"] or not achado["registrado"]
                     or processo.poll() is not None):
            if achado["recusado"]:
                raise ErroDoTunel("A Cloudflare não aceitou a chave do túnel. Copie a "
                                  "chave de novo no painel dela e salve em “Endereço fixo”.")
            raise ErroDoTunel("O túnel do endereço fixo não conectou. Confira a internet "
                              "deste computador e a chave do túnel.")
        if not achado["url"] or processo.poll() is not None:
            raise ErroDoTunel("A Cloudflare não entregou um endereço. A rede deste "
                              "computador (firewall da empresa, por exemplo) pode estar "
                              "bloqueando o túnel.")
        # O endereco demora alguns segundos para existir na internet. Mostrar
        # o QR antes disso faz o celular guardar "endereco inexistente".
        no_ar = self._esperar_no_ar(achado["url"], geracao)
        if fixo and not no_ar:
            # O tunel conectou, mas o endereco nao chega neste Lumina: no
            # painel, ele aponta para outro lugar (ou para outra porta).
            raise ErroDoTunel(f"O túnel conectou, mas {achado['url']} não chega a este "
                              "Lumina. No painel da Cloudflare, o endereço do túnel deve "
                              f"apontar para http://localhost:{porta}.")
        self._mudar(geracao, ATIVO, url=achado["url"])

    def _esperar_no_ar(self, url, geracao):
        """Espera o endereco responder com um icone do Lumina (arquivo que o
        servidor entrega sem chave): prova que o caminho vai ate aqui."""
        limite = time.monotonic() + _ESPERA_NO_AR
        while time.monotonic() < limite:
            self._conferir(geracao)
            try:
                pedido = urllib.request.Request(url + "/favicon.ico",
                                                headers={"User-Agent": _AGENTE})
                with urllib.request.urlopen(pedido, timeout=8) as resposta:
                    if resposta.read(8) == b"\x89PNG\r\n\x1a\n":
                        return True
            except (OSError, ValueError):
                pass
            time.sleep(1.5)
        return False
