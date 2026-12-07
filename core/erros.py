"""Erros em portugues de gente.

"[WinError 32] O arquivo ja esta sendo usado por outro processo" ou
"<urlopen error [Errno 11001] getaddrinfo failed>" nao dizem o que fazer. A
mensagem de erro boa diz o que aconteceu e, quando da, o que tentar -- e
nunca deixa o texto tecnico ser a unica coisa que a pessoa ve.
"""


def mensagem_amigavel(erro, limite=140):
    """Traduz uma excecao para uma frase curta e acionavel."""
    nome = type(erro).__name__
    texto = str(erro) or nome
    baixo = texto.lower()

    if isinstance(erro, PermissionError) or "winerror 32" in baixo or "winerror 5" in baixo:
        return ("sem permissão para usar o arquivo — ele pode estar aberto "
                "em outro programa")
    if isinstance(erro, FileNotFoundError) or "no such file" in baixo:
        return "arquivo não encontrado (foi movido ou apagado?)"
    if isinstance(erro, IsADirectoryError):
        return "o caminho aponta para uma pasta, não para um arquivo"
    if nome in ("FileDataError", "EmptyFileError") or "cannot open broken document" in baixo \
            or "failed to open" in baixo or "no objects found" in baixo:
        return "arquivo danificado ou não é um PDF/EPUB válido"
    if "password" in baixo or "encrypted" in baixo:
        return "o arquivo é protegido por senha"
    if isinstance(erro, MemoryError):
        return "memória insuficiente para esta operação"
    if "401" in texto or "403" in texto or "unauthorized" in baixo:
        return "acesso negado pelo serviço (chave inválida ou sem permissão)"
    if "429" in texto or "rate limit" in baixo or "quota" in baixo:
        return "limite de uso do serviço atingido; tente mais tarde"
    if "timeout" in baixo or "timed out" in baixo or nome in ("Timeout", "ReadTimeout",
                                                             "ConnectTimeout"):
        return "o serviço demorou demais para responder"
    if (nome in ("ConnectionError", "URLError", "gaierror", "NewConnectionError")
            or "getaddrinfo" in baixo or "11001" in texto
            or "connection" in baixo and ("refused" in baixo or "reset" in baixo
                                          or "aborted" in baixo or "error" in baixo)):
        return "sem conexão com a internet (ou o serviço está fora do ar)"
    if isinstance(erro, OSError) and getattr(erro, "errno", None) == 28 or "no space" in baixo:
        return "disco cheio"
    if len(texto) > limite:
        texto = texto[:limite - 1].rstrip() + "…"
    return texto
