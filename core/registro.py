# core/registro.py
"""Registro local de erros: %APPDATA%\\Lumina\\registro.txt.

O executavel nao tem console: todo `print("[PDFService] Erro...")` e toda
excecao de botao ou de thread sumiam sem deixar rastro, e uma falha na
maquina da pessoa era impossivel de investigar. Aqui a saida do programa vai
para um arquivo de texto pequeno, que NUNCA sai do computador sozinho.
"""
import os
import sys
import threading
import time
import traceback

LIMITE = 512 * 1024          # ao passar disso, vira registro.anterior.txt
_REPETICAO_S = 60.0          # o mesmo erro em rajada e anotado uma vez por minuto

_trava = threading.RLock()
_caminho = None
_ultimos = {}


def caminho():
    """Arquivo em uso, ou None se o registro nao foi ligado."""
    return _caminho


def anotar(texto):
    """Acrescenta uma linha com a hora. Nunca levanta excecao."""
    texto = str(texto).rstrip()
    if not _caminho or not texto:
        return
    try:
        with _trava:
            agora = time.monotonic()
            if agora - _ultimos.get(texto, -_REPETICAO_S) < _REPETICAO_S:
                return
            if len(_ultimos) > 200:
                _ultimos.clear()
            _ultimos[texto] = agora
            if os.path.exists(_caminho) and os.path.getsize(_caminho) > LIMITE:
                os.replace(_caminho, _anterior())
            with open(_caminho, "a", encoding="utf-8", errors="replace") as arquivo:
                arquivo.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + texto + "\n")
    except Exception:
        pass


def anotar_excecao(tipo, valor, rastro, origem=""):
    anotar(f"ERRO {origem}\n".replace(" \n", "\n")
           + "".join(traceback.format_exception(tipo, valor, rastro)))


def _anterior():
    raiz, extensao = os.path.splitext(_caminho)
    return raiz + ".anterior" + extensao


class _Saida:
    """Substitui sys.stdout/stderr: linha inteira vai para o registro (e para
    o console, quando ha um)."""
    encoding = "utf-8"
    errors = "replace"

    def __init__(self, original):
        self._original = original
        self._resto = ""

    def write(self, texto):
        texto = str(texto)
        if self._original is not None:
            try:
                self._original.write(texto)
            except Exception:
                pass
        with _trava:
            *linhas, self._resto = (self._resto + texto).split("\n")
        if linhas:
            anotar("\n".join(linhas))
        return len(texto)

    def flush(self):
        if self._original is not None:
            try:
                self._original.flush()
            except Exception:
                pass

    def isatty(self):
        return False

    def fileno(self):
        if self._original is None:
            raise OSError("sem console")
        return self._original.fileno()


def ligar(janela=None, arquivo=None):
    """Passa a registrar a saida do programa e as excecoes nao tratadas."""
    global _caminho
    if _caminho is None:
        try:
            if arquivo is None:
                from core.paths import user_path
                arquivo = user_path("registro.txt")
            os.makedirs(os.path.dirname(arquivo), exist_ok=True)
        except Exception:
            return
        _caminho = arquivo
        sys.stdout = _Saida(sys.stdout)
        sys.stderr = _Saida(sys.stderr)
        sys.excepthook = lambda t, v, r: anotar_excecao(t, v, r, "no programa")
        threading.excepthook = lambda a: (
            None if a.exc_type is SystemExit else anotar_excecao(
                a.exc_type, a.exc_value, a.exc_traceback,
                "na tarefa " + (a.thread.name if a.thread else "?")))
    if janela is not None:
        janela.report_callback_exception = (
            lambda t, v, r: anotar_excecao(t, v, r, "na janela"))
