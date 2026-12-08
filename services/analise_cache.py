# services/analise_cache.py
"""Guarda em disco a analise que o MotorReflow faz ao abrir um livro.

Abrir um livro custa de 0,4 a 2,6 s so de analise (amostra de paginas, OCR de
sondagem em livro escaneado, vocabulario). O resultado so depende do arquivo
e do codigo do motor -- entao a segunda abertura pode ser imediata.

A analise guardada vale enquanto:
  * o arquivo for o mesmo (caminho, tamanho e data de modificacao);
  * o motor for o mesmo (versao do programa e, rodando do codigo-fonte, a
    data dos arquivos de services/ -- mexer no motor invalida tudo sozinho);
  * o OCR estiver ligado/desligado como estava.
Qualquer duvida (arquivo ilegivel, tipo que nao se sabe guardar) e o motor
analisa de novo, como se o cache nao existisse.
"""
import glob
import hashlib
import json
import os
from collections import Counter

_VERSAO = 1
_assinatura_do_motor = None


def _motor():
    """Identifica o codigo do motor: muda quando o motor muda."""
    global _assinatura_do_motor
    if _assinatura_do_motor is None:
        from configuracoes import APP_VERSAO
        import sys
        mais_novo = 0
        fontes = glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "*.py"))
        if getattr(sys, "frozen", False):
            # No executavel nao ha .py: a data do proprio .exe faz o papel
            # (dois builds da mesma versao podem ter motores diferentes).
            fontes = [sys.executable]
        for arquivo in fontes:
            try:
                mais_novo = max(mais_novo, os.stat(arquivo).st_mtime_ns)
            except OSError:
                pass
        _assinatura_do_motor = f"{APP_VERSAO}|{mais_novo}"
    return _assinatura_do_motor


def _arquivo(documento, ocr_ativo):
    """Caminho do cache deste documento, ou None se ele nao veio de um arquivo."""
    caminho = getattr(documento, "name", "") or ""
    if not caminho:
        return None
    try:
        info = os.stat(caminho)
    except OSError:
        return None
    base = "|".join((os.path.abspath(caminho), str(info.st_size), str(info.st_mtime_ns),
                     _motor(), "ocr" if ocr_ativo else "sem-ocr"))
    from core.paths import user_path
    nome = hashlib.md5(base.encode("utf-8", "replace")).hexdigest() + ".json"
    return os.path.join(user_path("analises"), nome)


# ------------------------------------------------------------ ida e volta
# JSON nao tem conjunto, tupla, Counter nem dicionario com chave que nao seja
# texto: cada um vira um objeto {"__tipo__": ..., "v": ...}.
def codificar(valor):
    if valor is None or isinstance(valor, (bool, int, float, str)):
        return valor
    if isinstance(valor, Counter):
        return {"__tipo__": "contagem", "v": [[codificar(k), n] for k, n in valor.items()]}
    if isinstance(valor, dict):
        return {"__tipo__": "dicionario",
                "v": [[codificar(k), codificar(v)] for k, v in valor.items()]}
    if isinstance(valor, (set, frozenset)):
        return {"__tipo__": "conjunto", "v": [codificar(v) for v in valor]}
    if isinstance(valor, tuple):
        return {"__tipo__": "tupla", "v": [codificar(v) for v in valor]}
    if isinstance(valor, list):
        return [codificar(v) for v in valor]
    raise TypeError(f"nao sei guardar {type(valor).__name__}")


def _chave(valor):
    """Chave de dicionario/conjunto: lista (do JSON) volta a ser tupla."""
    valor = decodificar(valor)
    return tuple(valor) if isinstance(valor, list) else valor


def decodificar(valor):
    if isinstance(valor, list):
        return [decodificar(v) for v in valor]
    if not isinstance(valor, dict):
        return valor
    tipo, conteudo = valor.get("__tipo__"), valor.get("v")
    if tipo == "contagem":
        return Counter({_chave(k): n for k, n in conteudo})
    if tipo == "dicionario":
        return {_chave(k): decodificar(v) for k, v in conteudo}
    if tipo == "conjunto":
        return {_chave(v) for v in conteudo}
    if tipo == "tupla":
        return tuple(decodificar(v) for v in conteudo)
    raise ValueError("analise guardada em formato desconhecido")


# ----------------------------------------------------------------- uso
_LIMITE_DE_ARQUIVOS = 400


def _podar(pasta):
    """Livro removido ou motor atualizado deixam analises sem dono: passando
    do limite, saem as mais antigas."""
    try:
        arquivos = glob.glob(os.path.join(pasta, "*.json"))
        if len(arquivos) <= _LIMITE_DE_ARQUIVOS:
            return
        arquivos.sort(key=os.path.getmtime)
        for arquivo in arquivos[:len(arquivos) - _LIMITE_DE_ARQUIVOS // 2]:
            os.remove(arquivo)
    except OSError:
        pass


def ler(documento, ocr_ativo):
    """O estado guardado ({atributo: valor}) ou None."""
    try:
        destino = _arquivo(documento, ocr_ativo)
        if not destino:
            return None
        with open(destino, encoding="utf-8") as arquivo:
            dados = json.load(arquivo)
        if dados.get("versao") != _VERSAO or not isinstance(dados.get("estado"), dict):
            return None
        return {nome: decodificar(valor) for nome, valor in dados["estado"].items()}
    except (OSError, ValueError, TypeError, KeyError):
        return None


def gravar(documento, ocr_ativo, estado):
    """Guarda `estado`; em qualquer falha so nao guarda."""
    try:
        destino = _arquivo(documento, ocr_ativo)
        if not destino:
            return False
        dados = {"versao": _VERSAO,
                 "estado": {nome: codificar(valor) for nome, valor in estado.items()}}
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        temporario = f"{destino}.{os.getpid()}.tmp"
        with open(temporario, "w", encoding="utf-8") as arquivo:
            json.dump(dados, arquivo, ensure_ascii=False)
        os.replace(temporario, destino)
        _podar(os.path.dirname(destino))
        return True
    except (OSError, TypeError, ValueError) as erro:
        print(f"[Analise] Nao foi possivel guardar a analise do livro: {erro}")
        return False
