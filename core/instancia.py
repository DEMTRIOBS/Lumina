# core/instancia.py
"""Uma janela so por biblioteca.

"Abrir com > Lumina" com o programa ja aberto subia um SEGUNDO Lumina sobre o
mesmo banco: dois relogios de leitura, dois indices sendo gravados, e o
progresso de um apagando o do outro. Agora a segunda copia entrega o arquivo
a primeira (que vem para a frente e abre o livro) e sai.

Como: a primeira escuta em 127.0.0.1 numa porta livre e anota porta + senha
em `<dados>/instancia.json`. A segunda le o arquivo, conecta e manda a lista
de livros. Se ninguem responde (arquivo velho de um fechamento brusco), ela
segue e vira a primeira. Tudo fica dentro da pasta de dados, entao uma copia
de teste com outro %APPDATA% nao conversa com a biblioteca de verdade.
"""
import hashlib
import json
import os
import secrets
import socket
import threading
import time

from core.paths import user_path

# Nome fixo, so para o instalador saber que o programa esta aberto (AppMutex).
MUTEX_DO_INSTALADOR = "LuminaLeitorAberto"

_TEMPO_LIMITE = 1.5
_MAXIMO = 256 * 1024

_servidor = None
_mutex = None
_trava = None


def _arquivo():
    return user_path("instancia.json")


def entregar(arquivos) -> bool:
    """True se outra copia aberta recebeu `arquivos` (esta deve sair)."""
    try:
        with open(_arquivo(), "r", encoding="utf-8") as arq:
            dados = json.load(arq)
        porta, senha = int(dados["porta"]), str(dados["senha"])
    except Exception:
        return False
    try:
        with socket.create_connection(("127.0.0.1", porta), timeout=_TEMPO_LIMITE) as con:
            con.settimeout(_TEMPO_LIMITE)
            pedido = {"senha": senha,
                      "arquivos": [os.path.abspath(a) for a in arquivos]}
            con.sendall(json.dumps(pedido).encode("utf-8") + b"\n")
            return con.recv(16).startswith(b"ok")
    except Exception:
        return False


def entregar_ou_assumir(arquivos, espera=15.0) -> bool:
    """Como `entregar`, mas sem corrida entre copias abertas JUNTAS.

    Varios livros selecionados + "Abrir com" (ou dois cliques impacientes)
    sobem varios Luminas ao mesmo tempo, e nenhum ainda escuta: todos viravam
    "o primeiro", sobre o mesmo banco. Quem cria a trava e o primeiro; os
    outros esperam ele comecar a escutar.
    """
    global _trava
    if entregar(arquivos):
        return True
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    pasta = os.path.normcase(os.path.abspath(_arquivo())).encode("utf-8", "replace")
    nome = "Lumina-" + hashlib.md5(pasta).hexdigest()
    limite = time.monotonic() + espera
    while True:
        ctypes.set_last_error(0)
        alca = k32.CreateMutexW(None, False, nome)
        if alca and ctypes.get_last_error() != 183:      # ERROR_ALREADY_EXISTS
            _trava = alca                                # vive ate o programa sair
            return False
        if alca:
            k32.CloseHandle(alca)
        if entregar(arquivos):
            return True
        if not alca or time.monotonic() > limite:
            return False                                 # a outra travou: abre assim mesmo
        time.sleep(0.25)


def escutar(ao_receber) -> bool:
    """Passa a atender as proximas copias. `ao_receber(lista_de_arquivos)` e
    chamado NUMA THREAD de rede -- quem recebe leva para a thread do Tk."""
    global _servidor
    if _servidor is not None:
        return True
    try:
        servidor = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        servidor.bind(("127.0.0.1", 0))
        servidor.listen(4)
        senha = secrets.token_hex(16)
        temporario = _arquivo() + ".tmp"
        with open(temporario, "w", encoding="utf-8") as arq:
            json.dump({"porta": servidor.getsockname()[1], "senha": senha,
                       "pid": os.getpid()}, arq)
        os.replace(temporario, _arquivo())
    except Exception as erro:
        print(f"[Instancia] Sem instancia unica: {erro}")
        return False
    _servidor = servidor
    _segurar_mutex()

    def atender():
        while True:
            try:
                con, _de = servidor.accept()
            except OSError:
                return                      # socket fechado: o programa saiu
            try:
                with con:
                    con.settimeout(_TEMPO_LIMITE)
                    bruto = b""
                    while not bruto.endswith(b"\n") and len(bruto) < _MAXIMO:
                        parte = con.recv(65536)
                        if not parte:
                            break
                        bruto += parte
                    pedido = json.loads(bruto.decode("utf-8"))
                    if not secrets.compare_digest(str(pedido.get("senha", "")), senha):
                        continue
                    con.sendall(b"ok\n")
                    arquivos = [a for a in pedido.get("arquivos", []) if isinstance(a, str)]
                ao_receber(arquivos)
            except Exception as erro:
                print(f"[Instancia] Pedido ignorado: {erro}")

    threading.Thread(target=atender, name="instancia-unica", daemon=True).start()
    return True


def encerrar():
    """Para de atender e apaga o anuncio (so se for o desta copia)."""
    global _servidor
    servidor, _servidor = _servidor, None
    if servidor is None:
        return
    try:
        servidor.close()
    except Exception:
        pass
    try:
        with open(_arquivo(), "r", encoding="utf-8") as arq:
            meu = json.load(arq).get("pid") == os.getpid()
        if meu:
            os.remove(_arquivo())
    except Exception:
        pass


def _segurar_mutex():
    """Mutex nomeado do Windows: o instalador pede para fechar o Lumina antes
    de trocar os arquivos, em vez de falhar no meio da copia."""
    global _mutex
    if os.name != "nt" or _mutex is not None:
        return
    try:
        import ctypes
        _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_DO_INSTALADOR)
    except Exception:
        _mutex = None
