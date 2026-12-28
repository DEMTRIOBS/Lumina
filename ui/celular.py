# ui/celular.py
"""Janela "Ler no celular": liga o servidor local e mostra o QR code.

O leitor de celular e uma pagina web servida por este computador
(services/servidor_celular.py). Esta janela liga/desliga o servidor e o
endereco publico (services/tunel.py), mostra o QR code de pareamento e a
lista de aparelhos que podem entrar (services/aparelhos.py).

    abrir_ler_no_celular(pai)   abre (ou traz para a frente) a janela
    servidor()                  o servidor unico do aplicativo
    parar_servidor()            chamar ao sair do aplicativo

Fechar a janela NAO desliga o servidor: a pessoa liga, fecha e vai ler no
sofa. Ele so para pelo interruptor ou quando o Lumina fecha.

O acesso pela internet fica ligado enquanto o Lumina estiver aberto e volta
ligado na abertura seguinte, se a pessoa o deixou ligado. Com endereco
TEMPORARIO o endereco muda a cada vez que ele liga: os aparelhos pareados
pelo anterior precisam ler o QR code de novo, e a janela principal avisa
("O endereco da internet mudou" [Mostrar QR code]). Com ENDERECO FIXO (tunel
proprio da pessoa na Cloudflare) o endereco nao muda e ninguem precisa
parear de novo: e para isso que o endereco fixo existe.

(Ate a 2.9.1 o temporario desligava sozinho depois de 8 horas sem uso e nao
voltava na abertura -- o celular ficava sem alcancar o computador sem que a
pessoa entendesse por que. Ela escolheu deixa-lo sempre ligado.)
"""
import json
import re
import time
import tkinter as tk

import customtkinter as ctk

import ui.componentes as C
from configuracoes import ESP, FONTE_UI, RAIO, T
from core.texto import plural

# A lista de aparelhos pareados e o segredo das chaves ficam sob este nome,
# gravados por `BancoConfig.definir_chave` de proposito: e o cofre das chaves
# de API -- cifrado com a conta do Windows (DPAPI) e fora dos backups.
_NOME_DO_REGISTRO = "celular_aparelhos"
# Token fixo das versoes ate a 2.5: deixou de valer e e apagado do cofre.
_NOME_DO_TOKEN_ANTIGO = "celular"
_CHAVE_LIGADO = "celular_ligado"
_CHAVE_INTERNET_ACEITA = "celular_internet_aceita"
_CHAVE_INTERNET_LIGADA = "celular_internet_ligada"
# Ultimo endereco publico que ficou no ar: se o seguinte for outro, os
# aparelhos pareados por ele nao tem mais para onde ir.
_CHAVE_ULTIMO_ENDERECO = "celular_endereco_internet"
# Endereco fixo: o nome fica nas preferencias; a chave do tunel, no cofre.
_CHAVE_ENDERECO_FIXO = "celular_endereco_fixo"
_NOME_DA_CHAVE_DO_TUNEL = "celular_tunel"
_LADO_QR = 200
_MAX_NA_LISTA = 5
_RE_IP = re.compile(r"//([\d.]+):")

_estado = {"servidor": None, "modal": None, "tunel": None, "internet_desde": None,
           "faixa": None}


# ------------------------------------------------------------------ SERVIDOR
def _config():
    from database.config import BancoConfig
    return BancoConfig()


def _registro_guardado():
    """A lista de aparelhos pareados, lida do cofre (vazia se nao houver).

    Sem isto, todo aparelho teria de ler o QR code de novo a cada abertura
    do Lumina.
    """
    from services.aparelhos import RegistroDeAparelhos
    dados = None
    try:
        config = _config()
        if config.obter_chave(_NOME_DO_TOKEN_ANTIGO):
            config.definir_chave(_NOME_DO_TOKEN_ANTIGO, "")
        guardado = config.obter_chave(_NOME_DO_REGISTRO)
        if guardado:
            dados = json.loads(guardado)
    except Exception as erro:
        print(f"[Celular] Lista de aparelhos nao pode ser lida: {erro}")

    def gravar(conteudo):
        _config().definir_chave(_NOME_DO_REGISTRO,
                                json.dumps(conteudo, separators=(",", ":")))

    registro = RegistroDeAparelhos(dados, ao_gravar=gravar)
    if dados is None:
        registro._gravar()                 # guarda o segredo recem-criado
    return registro


def servidor():
    """O servidor do leitor de celular -- um so por aplicativo, criado parado."""
    if _estado["servidor"] is None:
        from services.servidor_celular import ServidorCelular
        registro = _registro_guardado()
        registro.ao_evento = _aparelho_mudou
        _estado["servidor"] = ServidorCelular(aparelhos=registro)
        _estado["servidor"].ao_mudar_marcacoes = _marcacoes_mudaram
        _estado["servidor"].ao_mudar_posicao = _posicao_mudou
    return _estado["servidor"]


def tunel():
    """O endereco publico (services/tunel.py) -- um so, criado desligado."""
    if _estado["tunel"] is None:
        from services.tunel import Tunel
        _estado["tunel"] = Tunel(ao_mudar=_tunel_mudou)
    return _estado["tunel"]


def endereco_fixo():
    """{"endereco", "token"} do tunel proprio da pessoa, ou None."""
    try:
        config = _config()
        endereco = (config.obter(_CHAVE_ENDERECO_FIXO, "") or "").strip()
        token = config.obter_chave(_NOME_DA_CHAVE_DO_TUNEL)
    except Exception as erro:
        print(f"[Celular] Endereco fixo nao pode ser lido: {erro}")
        return None
    if endereco and token:
        return {"endereco": endereco, "token": token}
    return None


def guardar_endereco_fixo(endereco, token):
    """Guarda (ou, com vazios, apaga) o endereco fixo."""
    config = _config()
    config.definir(_CHAVE_ENDERECO_FIXO, endereco or "")
    config.definir_chave(_NOME_DA_CHAVE_DO_TUNEL, token or "")


def ligar_internet():
    """Abre o endereco publico (fixo, se houver). O servidor ja esta ligado."""
    srv = servidor()
    if not srv.ativo:
        return False
    tunel().ligar(srv.porta, endereco_fixo())
    _fechar_faixa()
    try:
        _config().definir_bool(_CHAVE_INTERNET_LIGADA, True)
    except Exception as erro:
        print(f"[Celular] Escolha nao pode ser guardada: {erro}")
    return True


def internet_no_ar():
    atual = _estado["tunel"]
    return atual is not None and atual.estado == "ativo" and bool(atual.url)


def _refletir_na_estante():
    """O icone de celular da estante fica aceso enquanto a biblioteca esta
    alcancavel pela internet: ninguem esquece a porta aberta sem ver."""
    try:
        estante = getattr(C._RAIZ_UI["raiz"], "telas", {}).get("estante")
        if estante is not None:
            estante.refletir_celular(internet_no_ar())
    except Exception as erro:
        print(f"[Celular] Indicador da estante: {erro}")


def _janela_aberta():
    modal = _estado["modal"]
    if modal is not None and C._existe(modal):
        return getattr(modal, "_lumina_celular", None)
    return None


def _avisar_na_tela(mensagem, tipo="info", duracao=5000):
    """Aviso na janela "Ler no celular" se estiver aberta, senao na principal."""
    try:
        janela = _janela_aberta()
        C.Toast.mostrar(janela.modal if janela else C._RAIZ_UI["raiz"], mensagem, tipo,
                        duracao)
    except Exception as erro:
        print(f"[Celular] {mensagem} ({erro})")


def texto_do_evento(tipo, aparelho):
    """(mensagem, tipo do aviso) para um acontecimento com um aparelho."""
    nome = aparelho.get("nome") or "Aparelho"
    via = "pela internet" if aparelho.get("origem") == "internet" else "pelo Wi-Fi"
    if tipo == "pareado":
        return f"{nome} foi conectado ao leitor de celular, {via}.", "ok"
    if tipo == "atalho":
        return f"Atalho da tela inicial conectado ({nome}, {via}).", "ok"
    if tipo == "bloqueado":
        return (f"Segurança: {nome} foi bloqueado. A chave dele apareceu em dois lugares. "
                "Se era você, leia o QR code de novo."), "erro"
    return f"{nome}: {tipo}.", "info"


def _aparelho_mudou(tipo, aparelho):
    """Aparelho pareado ou bloqueado: avisa na tela. Chamado na thread do
    servidor -- a tela so e tocada na thread da interface."""
    def refletir():
        mensagem, cor = texto_do_evento(tipo, aparelho)
        janela = _janela_aberta()
        if janela is not None:
            janela.aparelho_mudou()
        _avisar_na_tela(mensagem, cor, 9000 if tipo == "bloqueado" else 5000)
    C.na_ui(refletir)


def _tunel_mudou():
    """O endereco publico mudou de situacao (thread de trabalho do tunel)."""
    def refletir():
        from services import tunel as modulo
        from services.aparelhos import INTERNET
        atual, srv = tunel(), servidor()
        srv.endereco_internet = atual.url if atual.estado == modulo.ATIVO else None
        if srv.endereco_internet:
            # Endereco DIFERENTE do ultimo: os aparelhos pareados pelo anterior
            # ficaram com uma chave que nao abre mais nada. Com endereco fixo
            # ele e sempre o mesmo, e os aparelhos continuam valendo.
            try:
                config = _config()
                if config.obter(_CHAVE_ULTIMO_ENDERECO, "") != srv.endereco_internet:
                    removidos = srv.aparelhos.remover_todos(INTERNET)
                    config.definir(_CHAVE_ULTIMO_ENDERECO, srv.endereco_internet)
                    # Havia celular pareado pelo endereco antigo e a janela do
                    # QR code nao esta aberta (o Lumina acabou de abrir): ele
                    # precisa ler o QR code novo, e a pessoa precisa saber.
                    if removidos and _janela_aberta() is None:
                        faixa_endereco_novo(C._RAIZ_UI["raiz"], removidos)
            except Exception as erro:
                print(f"[Celular] Endereco publico nao pode ser guardado: {erro}")
            if _estado["internet_desde"] is None:
                _estado["internet_desde"] = time.time()
        else:
            _estado["internet_desde"] = None
        if atual.estado == modulo.ATIVO:
            _estado["tentativas"] = 0
        if atual.estado == modulo.ERRO and not _tentar_de_novo():
            _avisar_na_tela(atual.mensagem, "erro", 9000)
        _refletir_na_estante()
        janela = _janela_aberta()
        if janela is not None:
            janela.tunel_mudou()
    C.na_ui(refletir)


def _posicao_mudou(id_livro, pagina):
    """A leitura andou no celular: com o mesmo livro aberto aqui, oferece ir."""
    def refletir():
        try:
            leitor = getattr(C._RAIZ_UI["raiz"], "telas", {}).get("leitor")
            if leitor is not None:
                leitor.posicao_mudou_fora(id_livro, pagina)
        except Exception as erro:
            print(f"[Celular] Falha ao avisar a posicao: {erro}")
    C.na_ui(refletir)


# Internet fora do ar na abertura, ou tunel que caiu: o endereco volta sozinho
# enquanto a opcao estiver ligada (segundos entre uma tentativa e outra).
_ESPERAS_DO_TUNEL = (30, 120, 300)


def _tentar_de_novo():
    """Agenda a volta do endereco da internet. True se ja vinha tentando."""
    vez = _estado.get("tentativas", 0)
    if not _config().obter_bool(_CHAVE_INTERNET_LIGADA, False):
        return False
    _estado["tentativas"] = vez + 1

    def tentar():
        from services import tunel as modulo
        try:
            if (tunel().estado == modulo.ERRO and servidor().ativo
                    and _config().obter_bool(_CHAVE_INTERNET_LIGADA, False)):
                ligar_internet()
        except Exception as erro:
            print(f"[Celular] Nova tentativa do endereco: {erro}")
    raiz = C._RAIZ_UI["raiz"]
    if raiz is not None:
        espera = _ESPERAS_DO_TUNEL[min(vez, len(_ESPERAS_DO_TUNEL) - 1)]
        raiz.after(espera * 1000, tentar)
    return vez > 0


def _marcacoes_mudaram(id_livro, pagina):
    """Marcador ou grifo gravado pelo celular: o livro aberto no computador
    mostra na hora. Chamado na thread do servidor -- a tela so e tocada na
    thread da interface."""
    def refletir():
        try:
            raiz = C._RAIZ_UI["raiz"]
            leitor = getattr(raiz, "telas", {}).get("leitor")
            if leitor is not None:
                leitor.marcacoes_mudaram_fora(id_livro, pagina)
        except Exception as erro:
            print(f"[Celular] Falha ao avisar o leitor: {erro}")
    C.na_ui(refletir)


def ligar_se_estava_ligado():
    """Na abertura do Lumina: religa o leitor de celular se a pessoa o deixou
    ligado da ultima vez. Devolve True se ligou."""
    try:
        if not _config().obter_bool(_CHAVE_LIGADO, False):
            return False
        servidor().iniciar()
    except Exception as erro:
        print(f"[Celular] Nao foi possivel religar o leitor de celular: {erro}")
        return False
    try:
        # Deixado ligado, volta ligado -- fixo ou temporario. (No temporario o
        # endereco e novo: `_tunel_mudou` avisa que e preciso ler o QR code.)
        if _config().obter_bool(_CHAVE_INTERNET_LIGADA, False):
            ligar_internet()
    except Exception as erro:
        print(f"[Celular] Nao foi possivel religar o acesso pela internet: {erro}")
    return True


def internet_ficou_para_tras():
    """Na abertura do Lumina: o acesso pela internet estava ligado quando o
    programa fechou e nao conseguiu voltar (nem esta voltando). O celular
    esta sem alcancar o computador -- a estante avisa."""
    try:
        if not _config().obter_bool(_CHAVE_INTERNET_LIGADA, False):
            return False
        srv = _estado["servidor"]
        if srv is None or not srv.ativo or internet_no_ar():
            return False
        from services import tunel as modulo
        atual = _estado["tunel"]
        return atual is None or atual.estado not in (modulo.BAIXANDO, modulo.LIGANDO)
    except Exception as erro:
        print(f"[Celular] Aviso da internet: {erro}")
        return False


def _fechar_faixa():
    faixa, _estado["faixa"] = _estado.get("faixa"), None
    if faixa is not None and C._existe(faixa):
        try:
            faixa.destroy()
        except Exception:
            pass


def faixa_da_internet(raiz):
    """Aviso discreto no topo da janela, na abertura: "o celular nao alcanca
    o Lumina fora de casa [Ligar agora] [Agora nao]". Nao e modal.

    "Ligar agora" abre a janela Ler no celular ja preparando o endereco: como
    ele e novo, o celular precisa ler o QR code que aparece ali. "Agora nao"
    vale como desligar: o aviso nao volta na abertura seguinte."""
    _fechar_faixa()
    faixa = C.quadro(raiz, "superficie_alt", raio=RAIO["pill"],
                     border_width=1, border_color=T.borda)
    C.rotulo(faixa, "O acesso pela internet está desligado: o celular não "
                    "alcança o Lumina fora de casa.", 12, "bold").pack(
        side="left", padx=(ESP["lg"], ESP["md"]), pady=ESP["sm"])

    def ligar():
        _fechar_faixa()
        janela = abrir_ler_no_celular(raiz)
        try:
            janela._lumina_celular._ligar_internet()
        except Exception as erro:
            print(f"[Celular] Nao foi possivel ligar pela faixa: {erro}")

    def agora_nao():
        _fechar_faixa()
        try:
            _config().definir_bool(_CHAVE_INTERNET_LIGADA, False)
        except Exception as erro:
            print(f"[Celular] Escolha nao pode ser guardada: {erro}")

    C.botao(faixa, "Ligar agora", ligar, largura=110, altura=28).pack(
        side="left", pady=ESP["xs"])
    C.botao(faixa, "Agora não", agora_nao, largura=90, altura=28,
            variante="fantasma").pack(side="left", padx=(ESP["xs"], ESP["sm"]),
                                      pady=ESP["xs"])
    faixa.place(relx=0.5, y=ESP["md"], anchor="n")
    faixa.lift()
    _estado["faixa"] = faixa
    return faixa


def faixa_endereco_novo(raiz, quantos=1):
    """Aviso no topo da janela: o endereco temporario mudou (o Lumina abriu de
    novo) e o celular pareado pelo anterior precisa ler o QR code novo."""
    _fechar_faixa()
    faixa = C.quadro(raiz, "superficie_alt", raio=RAIO["pill"],
                     border_width=1, border_color=T.borda)
    quem = "o celular precisa" if quantos == 1 else "os celulares precisam"
    C.rotulo(faixa, f"O endereço da internet mudou: {quem} ler o QR code de novo.",
             12, "bold").pack(side="left", padx=(ESP["lg"], ESP["md"]), pady=ESP["sm"])

    def mostrar():
        _fechar_faixa()
        abrir_ler_no_celular(raiz)

    C.botao(faixa, "Mostrar QR code", mostrar, largura=130, altura=28).pack(
        side="left", pady=ESP["xs"])
    C.botao(faixa, "Depois", _fechar_faixa, largura=80, altura=28,
            variante="fantasma").pack(side="left", padx=(ESP["xs"], ESP["sm"]),
                                      pady=ESP["xs"])
    faixa.place(relx=0.5, y=ESP["md"], anchor="n")
    faixa.lift()
    _estado["faixa"] = faixa
    return faixa


def desligar_internet():
    """Fecha o endereco publico, se estiver aberto."""
    atual = _estado["tunel"]
    if atual is not None:
        try:
            atual.desligar()
        except Exception as erro:
            print(f"[Celular] Falha ao fechar o endereco publico: {erro}")
    srv = _estado["servidor"]
    if srv is not None:
        srv.endereco_internet = None
    _estado["internet_desde"] = None
    _refletir_na_estante()


def parar_servidor():
    """Desliga o servidor e o endereco publico. Chamar ao fechar o aplicativo."""
    desligar_internet()
    atual = _estado["servidor"]
    if atual is not None:
        try:
            atual.parar()
        except Exception as erro:
            print(f"[Celular] Falha ao parar o servidor: {erro}")


# ------------------------------------------------------------------- QR CODE
def desenhar_qr(tela, texto, lado):
    """Desenha o QR de `texto` no Canvas `tela` (quadrado de `lado` px).

    Sempre preto sobre branco, com a margem clara de 4 modulos: e o que as
    cameras esperam, qualquer que seja o tema do aplicativo. Devolve False se
    nao deu para gerar (a janela segue funcionando so com o endereco).
    """
    tela.delete("all")
    try:
        from services import qr
        modulos = qr.gerar(texto)
    except Exception as erro:
        print(f"[Celular] QR code indisponivel: {erro}")
        return False
    total = len(modulos) + 8                      # 4 modulos de margem de cada lado
    # Modulo com numero INTEIRO de pixels: borda borrada atrapalha a leitura.
    passo = max(1, int(lado // total))
    origem = (lado - passo * total) // 2 + 4 * passo
    tela.create_rectangle(0, 0, lado, lado, fill="#FFFFFF", outline="")
    for y, linha in enumerate(modulos):
        x = 0
        while x < len(linha):
            if not linha[x]:
                x += 1
                continue
            inicio = x
            while x < len(linha) and linha[x]:
                x += 1
            # Um retangulo por sequencia de modulos escuros (menos itens no Canvas).
            tela.create_rectangle(origem + inicio * passo, origem + y * passo,
                                  origem + x * passo, origem + (y + 1) * passo,
                                  fill="#000000", outline="")
    return True


def _ha_quanto_tempo(instante):
    segundos = max(0, int(time.time() - instante))
    if segundos < 5:
        return "agora mesmo"
    if segundos < 60:
        return f"há {segundos} s"
    if segundos < 3600:
        return f"há {segundos // 60} min"
    if segundos < 86400:
        return f"há {segundos // 3600} h"
    return f"há {plural(segundos // 86400, 'dia', 'dias')}"


def texto_do_estado(estado):
    """Frase de situacao mostrada na janela."""
    if not estado.get("ativo"):
        return "Desligado. Nenhum aparelho consegue acessar a biblioteca."
    quantos = estado.get("dispositivos") or 0
    if not quantos:
        return "Ligado. Nenhum aparelho pareado ainda: leia o QR code com o celular."
    frase = "Ligado · " + plural(quantos, "aparelho pareado", "aparelhos pareados")
    ultimo = estado.get("ultimo_acesso")
    if ultimo:
        frase += f" · último acesso {_ha_quanto_tempo(ultimo)}"
    return frase


def texto_do_tunel(estado, progresso=0.0, mensagem="", fixo=False):
    """Situacao do acesso pela internet, em uma frase."""
    if estado == "baixando":
        return f"Baixando o programa auxiliar da Cloudflare… {int(progresso * 100)}%"
    if estado == "ligando":
        return "Abrindo o endereço público… (leva até meio minuto)"
    if estado == "ativo" and fixo:
        return ("No ar, no seu endereço fixo. Só entra aparelho pareado pelo QR code, e "
                "quem já pareou continua valendo. Volta ligado quando o Lumina abrir.")
    if estado == "ativo":
        return ("No ar. O endereço abre de qualquer lugar, mas só entra aparelho pareado "
                "pelo QR code. Vale até você desligar ou fechar o Lumina.")
    if estado == "erro":
        return mensagem or "O endereço público não pôde ser aberto."
    if fixo:
        return ("Desligado. Ligue para ler fora de casa pelo seu endereço fixo. O "
                "computador precisa ficar ligado, com o Lumina aberto.")
    return ("Desligado. Ligue para ler fora de casa, pelos dados móveis ou por outro "
            "Wi-Fi. O computador precisa ficar ligado, com o Lumina aberto.")


def texto_do_aparelho(aparelho):
    """Linha de detalhe de um aparelho na lista."""
    via = "internet" if aparelho.get("origem") == "internet" else "Wi-Fi"
    if aparelho.get("tipo") == "atalho":
        via += " · atalho da tela inicial"
    partes = [via, f"usado {_ha_quanto_tempo(aparelho.get('ultimo') or 0)}"]
    trocas = int(aparelho.get("serie") or 0)
    if trocas:
        partes.append(plural(trocas, "troca de chave", "trocas de chave"))
    return " · ".join(partes)


_AVISO_DA_INTERNET = (
    "Com isto ligado, o Lumina cria um endereço na internet para a sua biblioteca.\n\n"
    "•  Só entra aparelho pareado pelo QR code desta janela. Cada código vale para um "
    "aparelho e por 10 minutos; a chave de cada aparelho troca sozinha.\n"
    "•  O tráfego passa pelos servidores da Cloudflare, que fornece o endereço.\n"
    "•  O endereço muda toda vez que você liga: será preciso ler o QR code de novo.\n"
    "•  Na primeira vez, o Lumina baixa o programa de túnel da Cloudflare (55 MB) "
    "da página oficial e confere se o arquivo é o publicado.\n\n"
    "Desligue quando não for ler fora de casa.")

_VIA_REDE, _VIA_INTERNET = "QR do Wi-Fi de casa", "QR da internet"


def _altura_da_tela(modal):
    """Altura da tela em pixels logicos (a 100% de escala)."""
    try:
        return modal.winfo_screenheight() / max(0.5, C.escala_de(modal))
    except Exception:
        return 1080


# -------------------------------------------------------------------- JANELA
class _JanelaCelular:

    def __init__(self, modal):
        self.modal = modal
        self.servidor = servidor()
        self.tunel = tunel()
        self.rede = None                     # endereco local escolhido (maquina com varias redes)
        self.via = "rede"                    # qual QR esta na tela: "rede" ou "internet"
        self.convite = None                  # (base, via, codigo, endereco completo)
        self._assinatura_lista = None
        self._detalhes = []
        self._area_visivel = False
        self._carregando = False             # endereco da internet sendo preparado
        self._angulo = 0
        self._montar()
        self._refletir()
        C.ajustar_ao_conteudo(modal, self.corpo)
        self._acompanhar()

    # ---------------------------------------------------------------- montagem
    @staticmethod
    def _chave(pai, texto, variavel, comando):
        chave = ctk.CTkSwitch(
            pai, text=texto, variable=variavel, onvalue="1", offvalue="0", command=comando,
            font=ctk.CTkFont(FONTE_UI, 13, "bold"), text_color=T.texto,
            progress_color=T.destaque, button_color=T.texto,
            button_hover_color=T.texto, fg_color=T.superficie_alt)
        # Botao na cor do texto: na cor da superficie ele sumia com a chave
        # desligada, e a pessoa nao via onde clicar.
        C.registrar_estilo(chave, text_color="texto", progress_color="destaque",
                           button_color="texto", button_hover_color="texto",
                           fg_color="superficie_alt")
        return chave

    def _montar(self):
        modal = self.modal
        corpo = self.corpo = C.quadro(modal, "transparent")
        corpo.pack(fill="both", expand=True, padx=ESP["xl"], pady=ESP["lg"])
        # Tela de notebook (768 de altura): QR, internet e lista de aparelhos
        # nao cabem empilhados. O miolo ganha rolagem e o QR encolhe -- o
        # rodape e os interruptores ficam sempre a vista.
        altura_tela = _altura_da_tela(modal)
        tela_baixa = altura_tela < 900
        largura_texto = 420 if tela_baixa else 440

        # Rodape primeiro: empacotado por ultimo, ficaria com zero pixels numa
        # tela baixa (ver Modais.confirmar).
        rodape = C.quadro(corpo, "transparent")
        rodape.pack(side="bottom", fill="x", pady=(ESP["md"], 0))
        C.botao(rodape, "Fechar", lambda: C.fechar_modal(modal), largura=100).pack(side="right")
        self.botao_todos = C.botao(rodape, "Desconectar todos", self._desconectar_todos,
                                   largura=170, variante="secundario")
        self.botao_todos.pack(side="left")
        C.Tooltip(self.botao_todos, "Tira o acesso de todos os aparelhos pareados. "
                                    "Cada um terá de ler o QR code de novo.")

        C.rotulo(corpo, "Ler no celular", 18, "bold").pack(fill="x")

        self.var_ligado = ctk.StringVar(value="1" if self.servidor.ativo else "0")
        self.chave = self._chave(corpo, "Ligar o leitor de celular", self.var_ligado,
                                 self._alternar)
        self.chave.pack(fill="x", pady=(ESP["sm"], 0))
        self.rotulo_estado = C.rotulo(corpo, "", 11, "normal", "texto_suave",
                                      wraplength=largura_texto, justify="left")
        self.rotulo_estado.pack(fill="x", pady=(ESP["xs"], ESP["sm"]))

        # ---- tudo o que so existe com o servidor ligado
        if tela_baixa:
            self.area = C.rolavel(corpo, "fundo",
                                  height=int(max(240, min(540, altura_tela - 370))))
        else:
            self.area = C.quadro(corpo, "transparent")

        self.var_internet = ctk.StringVar(value="0")
        self.chave_internet = self._chave(self.area, "Acesso pela internet (ler fora de casa)",
                                          self.var_internet, self._alternar_internet)
        self.chave_internet.pack(fill="x")
        self.rotulo_internet = C.rotulo(self.area, "", 11, "normal", "texto_suave",
                                        wraplength=largura_texto, justify="left")
        self.rotulo_internet.pack(fill="x", pady=(ESP["xs"], 0))
        self.botao_fixo = C.botao(self.area, "", self._abrir_endereco_fixo, largura=250,
                                  altura=26, variante="secundario")
        self.botao_fixo.pack(anchor="w", pady=(0, ESP["sm"]))
        C.Tooltip(self.botao_fixo, "Com um endereço fixo, você pareia o celular uma vez "
                                   "e o atalho da tela inicial funciona sempre.")

        # Aparece so com a internet no ar: escolhe para qual endereco e o QR.
        self.seletor_via = ctk.CTkSegmentedButton(
            self.area, values=[_VIA_REDE, _VIA_INTERNET],
            command=self._trocar_via, font=ctk.CTkFont(FONTE_UI, 12), height=30,
            fg_color=T.superficie_alt, selected_color=T.destaque,
            selected_hover_color=T.destaque_hover, unselected_color=T.superficie_alt,
            unselected_hover_color=T.borda, text_color=T.texto)
        C.registrar_estilo(self.seletor_via, fg_color="superficie_alt",
                           selected_color="destaque", selected_hover_color="destaque_hover",
                           unselected_color="superficie_alt", unselected_hover_color="borda",
                           text_color="texto")

        cartao = self.cartao = C.quadro(self.area, "superficie", RAIO["lg"])
        cartao.pack(fill="x")
        escala = C.escala_de(self.modal)
        self.lado_qr = int((160 if tela_baixa else _LADO_QR) * escala)
        # Moldura branca fixa: o QR precisa de fundo claro em qualquer tema.
        self.tela_qr = tk.Canvas(cartao, width=self.lado_qr, height=self.lado_qr,
                                 background="#FFFFFF", highlightthickness=0, bd=0)
        self.tela_qr.pack(pady=(ESP["md"], ESP["xs"]))
        self.rotulo_qr = C.rotulo(cartao, "", 11, "normal", "texto_suave", ancora="center",
                                  wraplength=largura_texto - 30)
        self.rotulo_qr.pack(fill="x", pady=(0, ESP["sm"]))

        linha = self.linha_endereco = C.quadro(self.area, "transparent")
        linha.pack(fill="x", pady=(ESP["sm"], 0))
        C.botao(linha, "Copiar", self._copiar, largura=84,
                variante="secundario").pack(side="right", padx=(ESP["sm"], 0))
        self.campo = C.campo(linha, largura=300, altura=34)
        self.campo.pack(side="left", fill="x", expand=True)

        # Aparece so em maquina com mais de uma rede (cabo + Wi-Fi, VPN).
        self.linha_redes = C.quadro(self.area, "transparent")
        C.rotulo(self.linha_redes, "O celular não abre? Tente outra rede deste computador:",
                 11, "normal", "texto_suave").pack(side="left")
        self.seletor = None

        C.rotulo(self.area, "Aparelhos que podem entrar", 12, "bold").pack(
            fill="x", pady=(ESP["md"], ESP["xs"]))
        self.lista = C.quadro(self.area, "superficie", RAIO["md"])
        self.lista.pack(fill="x")

        self.rotulo_dica = C.rotulo(self.area, "", 11, "normal", "texto_suave",
                                    wraplength=largura_texto, justify="left")
        self.rotulo_dica.pack(fill="x", pady=(ESP["sm"], 0))

    # ------------------------------------------------------------------ acoes
    def _alternar(self):
        if self.var_ligado.get() == "1":
            try:
                self.servidor.iniciar()
            except Exception as erro:
                self.var_ligado.set("0")
                C.Toast.mostrar(self.modal, f"Não foi possível ligar: {C.mensagem_erro(erro)}",
                                "erro")
        else:
            desligar_internet()
            self.servidor.parar()
        # A escolha vale para as proximas aberturas: o atalho salvo na tela
        # inicial do celular so funciona se o leitor estiver ligado, e ter de
        # religar a cada vez fazia o atalho parecer quebrado.
        try:
            _config().definir_bool(_CHAVE_LIGADO, self.servidor.ativo)
        except Exception as erro:
            print(f"[Celular] Escolha nao pode ser guardada: {erro}")
        self.convite = None
        self._refletir()
        C.ajustar_ao_conteudo(self.modal, self.corpo)

    def _alternar_internet(self):
        if self.var_internet.get() != "1":
            desligar_internet()
            try:
                _config().definir_bool(_CHAVE_INTERNET_LIGADA, False)
            except Exception as erro:
                print(f"[Celular] Escolha nao pode ser guardada: {erro}")
            self.via = "rede"
            self._refletir()
            return
        if _config().obter_bool(_CHAVE_INTERNET_ACEITA, False):
            self._ligar_internet()
            return
        # Primeira vez: a pessoa le o que significa antes de abrir a porta.
        self.var_internet.set("0")
        from ui.modais import Modais

        def aceitar():
            _config().definir_bool(_CHAVE_INTERNET_ACEITA, True)
            if C._existe(self.modal):
                self._ligar_internet()

        Modais.confirmar(self.modal, "Abrir a biblioteca para a internet?",
                         _AVISO_DA_INTERNET, texto_ok="Ligar", ao_confirmar=aceitar)

    def _ligar_internet(self):
        if not self.servidor.ativo:
            return
        self.var_internet.set("1")
        ligar_internet()
        self._refletir()

    def _abrir_endereco_fixo(self):
        abrir_endereco_fixo(self.modal, self._endereco_fixo_mudou)

    def _endereco_fixo_mudou(self):
        """Endereco fixo salvo ou removido: se a internet estava ligada,
        religa ja do jeito novo."""
        from services import tunel as modulo
        if self.tunel.estado in (modulo.BAIXANDO, modulo.LIGANDO, modulo.ATIVO):
            desligar_internet()
            ligar_internet()
        if C._existe(self.modal):
            self._refletir()

    def _trocar_via(self, valor):
        self.via = "internet" if valor == _VIA_INTERNET else "rede"
        self._refletir()

    def _desconectar_todos(self):
        from ui.modais import Modais

        def confirmar():
            quantos = self.servidor.desconectar_todos()
            self.convite = None
            if C._existe(self.modal):
                self._refletir()
                C.Toast.mostrar(self.modal, plural(quantos, "aparelho desconectado",
                                                   "aparelhos desconectados") + ".", "ok")

        Modais.confirmar(self.modal, "Desconectar todos os aparelhos?",
                         "Todos os aparelhos pareados perdem o acesso na hora. Para voltar "
                         "a ler, cada um terá de ler o QR code de novo.",
                         texto_ok="Desconectar", perigo=True, ao_confirmar=confirmar)

    def _remover(self, aparelho):
        self.servidor.aparelhos.remover(aparelho["id"])
        self._montar_lista()
        C.Toast.mostrar(self.modal, f"{aparelho['nome']} foi desconectado.", "ok")

    def _copiar(self):
        if not self.convite:
            return
        try:
            self.modal.clipboard_clear()
            self.modal.clipboard_append(self.convite[3])
            C.Toast.mostrar(self.modal, "Endereço copiado. Ele vale para um aparelho só, "
                                        "por 10 minutos.", "ok", 2600)
        except Exception as erro:
            C.Toast.mostrar(self.modal, f"Não foi possível copiar: {C.mensagem_erro(erro)}",
                            "erro")

    def _trocar_rede(self, ip):
        for endereco in self.servidor.enderecos():
            if f"//{ip}:" in endereco:
                self.rede = endereco
                break
        self._refletir()

    # ------------------------------------------------- avisos vindos de fora
    def aparelho_mudou(self):
        """Um aparelho acabou de parear (o convite da tela foi gasto) ou foi
        bloqueado: a lista e o QR acompanham."""
        self._refletir()

    def tunel_mudou(self):
        from services import tunel as modulo
        if self.tunel.estado == modulo.ATIVO:
            self.via = "internet"            # ligou para isto: o QR ja e o de fora
        elif self.via == "internet":
            self.via = "rede"
        self._refletir()
        C.ajustar_ao_conteudo(self.modal, self.corpo)

    # ---------------------------------------------------------------- reflexo
    def _refletir(self):
        """Poe a janela de acordo com o servidor e o endereco publico."""
        from services import tunel as modulo
        ativo = self.servidor.ativo
        self.var_ligado.set("1" if ativo else "0")
        self.rotulo_estado.configure(text=texto_do_estado(self.servidor.estado()))
        self.botao_todos.configure(
            state="normal" if self.servidor.aparelhos.listar() else "disabled")
        if not ativo:
            self.area.pack_forget()
            self._area_visivel = False
            return
        if not self._area_visivel:
            self.area.pack(fill="x")
            self._area_visivel = True

        estado = self.tunel.estado
        self.var_internet.set("1" if estado in (modulo.BAIXANDO, modulo.LIGANDO,
                                                modulo.ATIVO) else "0")
        fixo = endereco_fixo()
        self.botao_fixo.configure(
            text=("Endereço fixo: " + fixo["endereco"].replace("https://", "")) if fixo
            else "Usar um endereço fixo…")
        self.rotulo_internet.configure(
            text=texto_do_tunel(estado, self.tunel.progresso, self.tunel.mensagem,
                                fixo=bool(fixo)),
            text_color=T.perigo if estado == modulo.ERRO else T.texto_suave)
        no_ar = estado == modulo.ATIVO and bool(self.tunel.url)
        if no_ar:
            self.seletor_via.set(_VIA_INTERNET if self.via == "internet" else _VIA_REDE)
            if not self.seletor_via.winfo_manager():
                self.seletor_via.pack(fill="x", pady=(0, ESP["sm"]), before=self.cartao)
        else:
            self.via = "rede"
            self.seletor_via.pack_forget()

        enderecos = self.servidor.enderecos()
        if self.rede not in enderecos:
            # `servidor.url` e o endereco de quando ele ligou: antes do Wi-Fi
            # conectar, ou de outra rede, o QR code nao abria no celular.
            self.rede = enderecos[0] if enderecos else self.servidor.url
        self._enderecos_vistos = enderecos
        carregando = estado in (modulo.BAIXANDO, modulo.LIGANDO)
        self._montar_redes(enderecos if self.via == "rede" and not carregando else [])
        if carregando:
            # A pessoa pediu o endereco da internet: o QR do Wi-Fi sai da tela
            # ate o novo ficar pronto. Deixa-lo ali faz parecer que e para
            # ler aquele mesmo -- e ele nao abre fora de casa.
            self._mostrar_carregando()
        else:
            self._carregando = False
            self._mostrar_convite()
        self._montar_lista()
        if carregando:
            dica = ("Aguarde o código novo aparecer antes de apontar a câmera: o do Wi-Fi "
                    "de casa não funciona fora dela.")
        elif self.via == "internet":
            dica = ("Aponte a câmera do celular para o código, de qualquer rede. No "
                    "navegador do celular, “Adicionar à tela inicial” abre o Lumina como "
                    "um aplicativo.")
        else:
            dica = ("Conecte o celular no mesmo Wi-Fi deste computador e aponte a câmera "
                    "para o código. Pode fechar esta janela: o leitor fica ligado sempre "
                    "que o Lumina estiver aberto.")
        self.rotulo_dica.configure(text=dica)

    def _base(self):
        """Endereco (sem convite) para o qual o QR da tela aponta."""
        if self.via == "internet" and self.tunel.url:
            return self.tunel.url
        return self.rede or self.servidor.url

    def _mostrar_carregando(self):
        """Troca o QR por um aviso de espera enquanto o endereco da internet
        e preparado."""
        self.convite = None
        self.campo.configure(state="normal")
        self.campo.delete(0, "end")
        self.campo.insert(0, "Preparando o endereço da internet…")
        self.campo.configure(state="readonly")
        self.rotulo_qr.configure(text="O QR code da internet aparece aqui quando o "
                                      "endereço estiver pronto.")
        if not self._carregando:
            self._carregando = True
            self._girar()
        else:
            self._desenhar_espera()

    def _desenhar_espera(self):
        from services import tunel as modulo
        tela, lado = self.tela_qr, self.lado_qr
        tela.delete("all")
        tela.create_rectangle(0, 0, lado, lado, fill=T.superficie_alt, outline="")
        raio = lado * 0.16
        cx, cy = lado / 2, lado * 0.40
        espessura = max(3, int(lado * 0.03))
        tela.create_oval(cx - raio, cy - raio, cx + raio, cy + raio,
                         outline=T.borda, width=espessura)
        tela.create_arc(cx - raio, cy - raio, cx + raio, cy + raio, start=self._angulo,
                        extent=100, style="arc", outline=T.destaque, width=espessura)
        if self.tunel.estado == modulo.BAIXANDO:
            texto = f"Baixando o programa auxiliar… {int(self.tunel.progresso * 100)}%"
        else:
            texto = "Gerando o QR code da internet…"
        tela.create_text(cx, lado * 0.70, text=texto, fill=T.texto, width=lado - 24,
                         justify="center", font=(FONTE_UI, 11, "bold"))
        tela.create_text(cx, lado * 0.86, text="leva até meio minuto", fill=T.texto_suave,
                         width=lado - 24, justify="center", font=(FONTE_UI, 10))

    def _girar(self):
        """Anima a espera enquanto o endereco nao fica pronto."""
        if not self._carregando or not C._existe(self.modal):
            return
        self._angulo = (self._angulo - 24) % 360
        try:
            self._desenhar_espera()
        except Exception:
            pass
        self.modal.after(80, self._girar)

    def _mostrar_convite(self):
        """Garante na tela um convite que ainda vale, para o endereco escolhido."""
        base = self._base()
        if not base:
            return
        atual = self.convite
        if (atual and atual[0] == base and atual[1] == self.via
                and self.servidor.aparelhos.convite_vale(atual[2])):
            return
        endereco, codigo = self.servidor.endereco_com_convite(base, self.via)
        self.convite = (base, self.via, codigo, endereco)
        self.campo.configure(state="normal")
        self.campo.delete(0, "end")
        self.campo.insert(0, endereco)
        # Somente leitura, mas ainda selecionavel com o mouse.
        self.campo.configure(state="readonly")
        if desenhar_qr(self.tela_qr, endereco, self.lado_qr):
            self.rotulo_qr.configure(text="Este código vale para um aparelho só, por 10 "
                                          "minutos. Depois de usado, aparece outro.")
        else:
            # Sem QR a janela continua util: o endereco esta logo abaixo.
            self.tela_qr.create_text(self.lado_qr // 2, self.lado_qr // 2, width=self.lado_qr - 24,
                                     text="QR code indisponível", fill="#444444",
                                     font=(FONTE_UI, 11))
            self.rotulo_qr.configure(text="Digite o endereço abaixo no navegador do celular")

    def _montar_redes(self, enderecos):
        if self.seletor is not None:
            self.seletor.destroy()
            self.seletor = None
        ips = [achado.group(1) for achado in
               (_RE_IP.search(endereco) for endereco in enderecos) if achado]
        if len(ips) < 2:
            self.linha_redes.pack_forget()
            return
        atual = _RE_IP.search(self.rede or "")
        self.seletor = C.seletor(self.linha_redes, ips, comando=self._trocar_rede,
                                 largura=140, valor=atual.group(1) if atual else ips[0])
        self.seletor.pack(side="right")
        if not self.linha_redes.winfo_manager():
            # Logo abaixo do endereco, que e o que o seletor troca.
            self.linha_redes.pack(fill="x", pady=(ESP["sm"], 0), after=self.linha_endereco)

    def _montar_lista(self):
        aparelhos = self.servidor.aparelhos.listar()
        assinatura = tuple(aparelho["id"] for aparelho in aparelhos)
        if assinatura == self._assinatura_lista:
            # Mesmos aparelhos: so os textos ("usado ha 2 min") mudam.
            for aparelho, detalhe in zip(aparelhos, self._detalhes):
                detalhe.configure(text=texto_do_aparelho(aparelho))
            return
        self._assinatura_lista = assinatura
        self._detalhes = []
        for filho in self.lista.winfo_children():
            filho.destroy()
        if not aparelhos:
            C.rotulo(self.lista, "Nenhum aparelho pareado. Quem não leu o QR code não entra.",
                     11, "normal", "texto_suave").pack(fill="x", padx=ESP["md"], pady=ESP["sm"])
        for posicao, aparelho in enumerate(aparelhos[:_MAX_NA_LISTA]):
            linha = C.quadro(self.lista, "transparent")
            linha.pack(fill="x", padx=ESP["md"],
                       pady=(ESP["sm"] if posicao == 0 else 0, ESP["sm"]))
            C.botao(linha, "Remover", lambda a=aparelho: self._remover(a), largura=84,
                    altura=28, variante="secundario").pack(side="right")
            C.rotulo(linha, aparelho["nome"], 12, "bold").pack(fill="x")
            detalhe = C.rotulo(linha, texto_do_aparelho(aparelho), 10, "normal", "texto_suave")
            detalhe.pack(fill="x")
            self._detalhes.append(detalhe)
        sobra = len(aparelhos) - len(self._detalhes)
        if sobra > 0:
            C.rotulo(self.lista, f"e mais {sobra} (“Desconectar todos” tira todos de uma vez)",
                     10, "normal", "texto_suave").pack(fill="x", padx=ESP["md"],
                                                       pady=(0, ESP["sm"]))
        self.botao_todos.configure(state="normal" if aparelhos else "disabled")
        C.ajustar_ao_conteudo(self.modal, self.corpo)

    def _acompanhar(self):
        """Atualiza a situacao enquanto a janela existir."""
        if not C._existe(self.modal):
            return
        try:
            # O servidor pode ter sido parado por fora (aplicativo fechando).
            if (self.var_ligado.get() == "1") != self.servidor.ativo:
                self._refletir()
                # A area do QR apareceu ou sumiu: a janela acompanha (sem
                # isto o QR ficava cortado no pe da janela).
                C.ajustar_ao_conteudo(self.modal, self.corpo)
            else:
                self.rotulo_estado.configure(text=texto_do_estado(self.servidor.estado()))
                self._batidas = getattr(self, "_batidas", 0) + 1
                if (self.servidor.ativo and not self._batidas % 5
                        and self.servidor.enderecos() != self._enderecos_vistos):
                    self._refletir()                     # a rede do computador mudou
                    C.ajustar_ao_conteudo(self.modal, self.corpo)
                if self.servidor.ativo and not self._carregando:
                    self._mostrar_convite()          # convite vencido ou usado: QR novo
                    self._montar_lista()
        except Exception:
            pass
        self.modal.after(1000, self._acompanhar)


_PASSOS_DO_ENDERECO_FIXO = (
    "Com um endereço fixo o celular é pareado uma vez só, e o atalho da tela inicial "
    "passa a funcionar sempre. É preciso ter uma conta gratuita na Cloudflare e um "
    "domínio (site) cadastrado nela.\n\n"
    "1.  No painel da Cloudflare, abra Zero Trust › Networks › Tunnels e crie um túnel.\n"
    "2.  Em “Public hostname”, escolha o endereço (por exemplo ler.seudominio.com) e "
    "aponte para o serviço HTTP  localhost:8765.\n"
    "3.  Copie a chave do túnel (o texto comprido que começa com eyJ) e cole abaixo, "
    "junto com o endereço escolhido.")


def abrir_endereco_fixo(pai, ao_mudar=None):
    """Janela para informar (ou remover) o endereco fixo do tunel proprio."""
    from services import tunel as modulo
    modal = C.Janela(pai)
    C.preparar_modal(modal, "Endereço fixo", 500, 420, pai.winfo_toplevel())
    corpo = C.quadro(modal, "transparent")
    corpo.pack(fill="both", expand=True, padx=ESP["xl"], pady=ESP["lg"])
    atual = endereco_fixo()

    rodape = C.quadro(corpo, "transparent")
    rodape.pack(side="bottom", fill="x", pady=(ESP["md"], 0))
    aviso = C.rotulo(corpo, "", 11, "normal", "perigo", wraplength=440, justify="left")
    aviso.pack(side="bottom", fill="x")

    C.rotulo(corpo, "Endereço fixo para ler fora de casa", 16, "bold").pack(fill="x")
    C.rotulo(corpo, _PASSOS_DO_ENDERECO_FIXO, 11, "normal", "texto_suave", wraplength=440,
             justify="left").pack(fill="x", pady=(ESP["xs"], ESP["md"]))
    C.rotulo(corpo, "Endereço", 11, "bold").pack(fill="x")
    campo_endereco = C.campo(corpo, placeholder="ler.seudominio.com", largura=440, altura=34)
    campo_endereco.pack(fill="x", pady=(2, ESP["sm"]))
    C.rotulo(corpo, "Chave do túnel", 11, "bold").pack(fill="x")
    campo_token = C.campo(corpo, placeholder="eyJ… (fica guardada cifrada neste computador)",
                          largura=440, altura=34, show="•")
    campo_token.pack(fill="x", pady=(2, 0))
    if atual:
        campo_endereco.insert(0, atual["endereco"].replace("https://", ""))
        campo_token.insert(0, atual["token"])

    def concluir(mensagem):
        C.fechar_modal(modal)
        if ao_mudar:
            ao_mudar()
        C.Toast.mostrar(pai, mensagem, "ok", 4000)

    def salvar(_=None):
        endereco = modulo.normalizar_endereco(campo_endereco.get())
        token = modulo.extrair_token(campo_token.get())
        if not endereco:
            aviso.configure(text="Digite só o nome do endereço, como ler.seudominio.com.")
            campo_endereco.focus_set()
            return
        if not token:
            aviso.configure(text="Cole a chave do túnel inteira (o texto que começa com eyJ).")
            campo_token.focus_set()
            return
        try:
            guardar_endereco_fixo(endereco, token)
        except Exception as erro:
            aviso.configure(text=f"Não foi possível guardar: {C.mensagem_erro(erro)}")
            return
        concluir("Endereço fixo guardado. Ligue o acesso pela internet para usar.")

    def remover():
        try:
            guardar_endereco_fixo("", "")
        except Exception as erro:
            aviso.configure(text=f"Não foi possível remover: {C.mensagem_erro(erro)}")
            return
        concluir("Endereço fixo removido. A internet volta a usar endereço temporário.")

    C.botao(rodape, "Salvar", salvar, largura=110).pack(side="right")
    C.botao(rodape, "Cancelar", lambda: C.fechar_modal(modal), largura=100,
            variante="secundario").pack(side="right", padx=ESP["sm"])
    if atual:
        C.botao(rodape, "Remover", remover, largura=100, variante="perigo").pack(side="left")
    campo_token.bind("<Return>", salvar)
    C.ajustar_ao_conteudo(modal, corpo)
    return modal


def abrir_ler_no_celular(pai):
    """Abre a janela "Ler no celular" (ou traz para a frente a que ja existe).

    Nao bloqueia: devolve o Toplevel na hora. O servidor so e ligado quando a
    pessoa aciona o interruptor.
    """
    existente = _estado["modal"]
    if existente is not None and C._existe(existente):
        try:
            existente.deiconify()
            existente.lift()
            existente.focus_force()
        except Exception:
            pass
        return existente
    modal = C.Janela(pai)
    C.preparar_modal(modal, "Ler no celular", 500, 300, pai.winfo_toplevel())
    _estado["modal"] = modal
    modal._lumina_celular = _JanelaCelular(modal)      # mantem a referencia viva
    return modal
