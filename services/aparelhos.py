# services/aparelhos.py
"""Quem pode abrir o leitor de celular: aparelhos pareados pelo QR code.

Ate a 2.5 havia UM token fixo no endereco: quem tivesse o endereco, tinha a
biblioteca. Para abrir o leitor pela internet isso nao basta. Aqui:

  - CONVITE: o QR code leva um codigo que vale 10 minutos e UMA leitura. O
    aparelho que o usa vira um aparelho pareado; o codigo morre na hora.
  - CHAVE POR APARELHO: cada aparelho recebe a sua, num cookie que script
    nenhum le. Remover um aparelho nao mexe nos outros.
  - A CHAVE TROCA SOZINHA: a cada hora de uso o servidor entrega a chave
    seguinte e, assim que o aparelho a usa, a anterior deixa de valer.
  - CHAVE VELHA REAPARECEU = COPIA: se alguem copiou a chave de um aparelho,
    um dos dois (o dono ou a copia) vai apresentar uma chave ja trocada. O
    aparelho e bloqueado na hora e o computador avisa. O dono le o QR de novo;
    a copia fica de fora.
  - Aparelho parado ha 30 dias sai da lista.

As chaves nao ficam guardadas em lugar nenhum: a chave numero N do aparelho X
e HMAC(segredo, X, N). O segredo e a lista de aparelhos vivem no cofre do
Lumina (cifrado com a conta do Windows, fora dos backups) -- quem grava e
`ao_gravar`, entregue por ui/celular.py.

Este modulo nao conhece HTTP nem Tk: so decide. E usado por
services/servidor_celular.py, sempre de varias threads (ha uma trava).
"""
import base64
import hashlib
import hmac
import secrets
import threading
import time

VALIDADE_CONVITE = 10 * 60
PERIODO_DE_TROCA = 60 * 60
# Pedidos que ja estavam a caminho com a chave anterior quando a nova entrou.
TOLERANCIA_DA_ANTERIOR = 2 * 60
DIAS_SEM_USO = 30
MAX_APARELHOS = 12
_MAX_CONVITES = 6
# O "ultimo acesso" muda a cada pedido; gravar no cofre a cada um seria um
# disparate. Vai junto quando outra coisa grava, ou de 10 em 10 minutos.
_GRAVAR_ACESSO_A_CADA = 10 * 60

REDE = "rede"                # Wi-Fi de casa
INTERNET = "internet"        # pelo endereco publico


def nome_do_aparelho(agente):
    agente = agente or ""
    for marca, nome in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                        ("Windows", "Windows"), ("Macintosh", "Mac"), ("Linux", "Linux")):
        if marca in agente:
            return nome
    return "Outro aparelho"


def _resumo(texto):
    return hashlib.sha256(texto.encode("utf-8", "ignore")).hexdigest()


class RegistroDeAparelhos:

    def __init__(self, dados=None, ao_gravar=None, relogio=time.time):
        dados = dados if isinstance(dados, dict) else {}
        try:
            self._segredo = bytes.fromhex(dados.get("segredo") or "")
        except ValueError:
            self._segredo = b""
        if len(self._segredo) < 32:
            self._segredo = secrets.token_bytes(32)
        self._aparelhos = {}
        for item in dados.get("aparelhos") or []:
            aparelho = self._normalizar(item)
            if aparelho:
                self._aparelhos[aparelho["id"]] = aparelho
        self._convites = {}                  # resumo do codigo -> {expira, origem}
        self._ao_gravar = ao_gravar
        self._relogio = relogio
        self._trava = threading.RLock()
        self._gravado_em = relogio()
        self._acesso_por_gravar = False
        # Chamado com (tipo, aparelho) -- "pareado", "atalho" ou "bloqueado" --
        # na thread de quem provocou (a do servidor).
        self.ao_evento = None

    # ------------------------------------------------------------- persistencia
    @staticmethod
    def _normalizar(item):
        try:
            return {
                "id": str(item["id"]),
                "nome": str(item.get("nome") or "Aparelho")[:40],
                "origem": INTERNET if item.get("origem") == INTERNET else REDE,
                "tipo": "atalho" if item.get("tipo") == "atalho" else "navegador",
                "criado": float(item.get("criado") or 0),
                "ultimo": float(item.get("ultimo") or 0),
                "ip": str(item.get("ip") or "")[:64],
                "serie": max(0, int(item.get("serie") or 0)),
                "troca_em": float(item.get("troca_em") or 0),
                "confirmada_em": float(item.get("confirmada_em") or 0),
                "atalho": max(0, int(item.get("atalho") or 0)),
            }
        except (KeyError, TypeError, ValueError, AttributeError):
            return None

    def exportar(self):
        with self._trava:
            return {"segredo": self._segredo.hex(),
                    "aparelhos": [dict(aparelho) for aparelho in self._aparelhos.values()]}

    def _gravar(self):
        self._gravado_em = self._relogio()
        self._acesso_por_gravar = False
        if self._ao_gravar is None:
            return
        try:
            self._ao_gravar(self.exportar())
        except Exception as erro:
            print(f"[Celular] Lista de aparelhos nao pode ser guardada: {erro}")

    def gravar_pendencias(self):
        """Chamar ao desligar: guarda o ultimo acesso de cada aparelho."""
        with self._trava:
            if self._acesso_por_gravar:
                self._gravar()

    def _avisar(self, tipo, aparelho):
        if self.ao_evento is None:
            return
        try:
            self.ao_evento(tipo, dict(aparelho))
        except Exception as erro:
            print(f"[Celular] Aviso de aparelho falhou: {erro}")

    # ------------------------------------------------------------------- chaves
    def _assinar(self, uso, id_aparelho, numero):
        mensagem = f"{uso}|{id_aparelho}|{numero}".encode("utf-8")
        assinatura = hmac.new(self._segredo, mensagem, hashlib.sha256).digest()
        return base64.urlsafe_b64encode(assinatura).decode("ascii").rstrip("=")

    def _valor(self, uso, id_aparelho, numero):
        return f"{id_aparelho}.{numero}.{self._assinar(uso, id_aparelho, numero)}"

    def _ler_valor(self, uso, valor):
        """(id, numero) de um valor com assinatura boa, ou None."""
        partes = (valor or "").split(".")
        if len(partes) != 3 or not partes[1].isdigit() or len(partes[1]) > 9:
            return None
        id_aparelho, numero = partes[0], int(partes[1])
        esperado = self._assinar(uso, id_aparelho, numero)
        if not hmac.compare_digest(partes[2].encode("utf-8", "ignore"),
                                   esperado.encode("ascii")):
            return None
        return id_aparelho, numero

    # ----------------------------------------------------------------- convites
    def novo_convite(self, origem=REDE):
        """Codigo de uso unico para parear UM aparelho (vai no QR code)."""
        codigo = secrets.token_urlsafe(18)
        agora = self._relogio()
        with self._trava:
            self._limpar_convites(agora)
            while len(self._convites) >= _MAX_CONVITES:
                mais_velho = min(self._convites, key=lambda c: self._convites[c]["expira"])
                del self._convites[mais_velho]
            self._convites[_resumo(codigo)] = {
                "expira": agora + VALIDADE_CONVITE,
                "origem": INTERNET if origem == INTERNET else REDE}
        return codigo

    def _limpar_convites(self, agora):
        for resumo in [r for r, c in self._convites.items() if c["expira"] <= agora]:
            del self._convites[resumo]

    def convite_vale(self, codigo):
        """O codigo ainda espera um aparelho? (A janela troca o QR quando nao.)"""
        if not codigo:
            return False
        with self._trava:
            self._limpar_convites(self._relogio())
            return _resumo(codigo) in self._convites

    def cancelar_convites(self):
        with self._trava:
            self._convites.clear()

    def parear(self, codigo, agente="", ip="", origem=REDE):
        """Troca o convite por um aparelho novo: (aparelho, valor do cookie),
        ou None se o codigo nao vale (errado, vencido, ja usado, outra via)."""
        if not codigo or len(codigo) > 64:
            return None
        agora = self._relogio()
        with self._trava:
            self._limpar_convites(agora)
            convite = self._convites.get(_resumo(codigo))
            # Convite feito para o Wi-Fi nao pareia pela internet (nem o
            # contrario): quem viu o QR de casa nao ganha a porta de fora.
            if convite is None or convite["origem"] != origem:
                return None
            del self._convites[_resumo(codigo)]
            aparelho = self._criar(agente, ip, origem, "navegador", agora)
            valor = self._valor("chave", aparelho["id"], 0)
            self._gravar()
            copia = dict(aparelho)
        self._avisar("pareado", copia)
        return copia, valor

    def _criar(self, agente, ip, origem, tipo, agora):
        base = nome_do_aparelho(agente)
        usados = {aparelho["nome"] for aparelho in self._aparelhos.values()}
        nome, numero = base, 1
        while nome in usados:
            numero += 1
            nome = f"{base} {numero}"
        aparelho = {
            "id": secrets.token_hex(6), "nome": nome,
            "origem": INTERNET if origem == INTERNET else REDE, "tipo": tipo,
            "criado": agora, "ultimo": agora, "ip": str(ip or "")[:64],
            "serie": 0, "troca_em": agora + PERIODO_DE_TROCA, "confirmada_em": agora,
            "atalho": 0,
        }
        self._aparelhos[aparelho["id"]] = aparelho
        while len(self._aparelhos) > MAX_APARELHOS:
            parado = min((a for a in self._aparelhos.values() if a is not aparelho),
                         key=lambda a: a["ultimo"])
            del self._aparelhos[parado["id"]]
        return aparelho

    # ---------------------------------------------------------------- conferir
    def conferir(self, valor, origem=REDE, ip=""):
        """Confere a chave que o aparelho apresentou.

        Devolve (estado, aparelho, valor_novo):
          "ok"        vale; `valor_novo`, se houver, e a chave que o aparelho
                      deve passar a usar (vai num Set-Cookie)
          "invalido"  nao e uma chave do Lumina (ou e de outra via)
          "removido"  o aparelho nao esta mais na lista
          "reuso"     chave ja trocada reapareceu: o aparelho foi bloqueado
        """
        lido = self._ler_valor("chave", valor)
        if lido is None:
            return "invalido", None, None
        id_aparelho, serie = lido
        agora = self._relogio()
        with self._trava:
            aparelho = self._aparelhos.get(id_aparelho)
            if aparelho is None:
                return "removido", None, None
            if agora - aparelho["ultimo"] > DIAS_SEM_USO * 86400:
                del self._aparelhos[id_aparelho]
                self._gravar()
                return "removido", None, None
            if aparelho["origem"] != origem:
                # Chave do Wi-Fi apresentada pela internet: o navegador nunca
                # faria isso (o cookie e de outro endereco). Nao vale.
                return "invalido", None, None

            atual = aparelho["serie"]
            novo = None
            gravar = False
            if serie == atual:
                if agora >= aparelho["troca_em"]:
                    # Hora de trocar: oferece a proxima. A atual continua
                    # valendo ate o aparelho USAR a nova -- se esta resposta
                    # se perder no caminho, ninguem fica trancado para fora.
                    novo = self._valor("chave", id_aparelho, atual + 1)
            elif serie == atual + 1:
                # So o servidor sabe gerar a proxima: se ela chegou, a oferta
                # foi recebida. A partir daqui a anterior tem os minutos contados.
                aparelho["serie"] = serie
                aparelho["confirmada_em"] = agora
                aparelho["troca_em"] = agora + PERIODO_DE_TROCA
                gravar = True
            elif serie == atual - 1 and agora - aparelho["confirmada_em"] <= TOLERANCIA_DA_ANTERIOR:
                novo = self._valor("chave", id_aparelho, atual)
            elif serie < atual:
                del self._aparelhos[id_aparelho]
                self._gravar()
                copia = dict(aparelho)
                bloqueado = True
            else:
                return "invalido", None, None

            if serie >= atual - 1 and id_aparelho in self._aparelhos:
                bloqueado = False
                aparelho["ultimo"] = agora
                if ip:
                    aparelho["ip"] = str(ip)[:64]
                self._acesso_por_gravar = True
                if gravar or agora - self._gravado_em > _GRAVAR_ACESSO_A_CADA:
                    self._gravar()
                copia = dict(aparelho)
        if bloqueado:
            self._avisar("bloqueado", copia)
            return "reuso", copia, None
        return "ok", copia, novo

    # ------------------------------------------------- atalho da tela inicial
    # O aplicativo aberto pela tela inicial do iPhone tem cookies SEPARADOS
    # dos do Safari: chegaria sem chave nenhuma. O manifesto leva um bilhete,
    # tambem de uso unico, que vira um aparelho proprio na primeira abertura.
    def bilhete_de_atalho(self, id_aparelho):
        with self._trava:
            aparelho = self._aparelhos.get(id_aparelho)
            if aparelho is None:
                return ""
            return self._valor("atalho", id_aparelho, aparelho["atalho"])

    def _dono_do_bilhete(self, bilhete):
        lido = self._ler_valor("atalho", bilhete)
        if lido is None:
            return None
        aparelho = self._aparelhos.get(lido[0])
        if aparelho is None or aparelho["atalho"] != lido[1]:
            return None
        return aparelho

    def bilhete_vale(self, bilhete, origem=REDE):
        with self._trava:
            dono = self._dono_do_bilhete(bilhete)
            return dono is not None and dono["origem"] == origem

    def usar_bilhete(self, bilhete, agente="", ip="", origem=REDE):
        """(aparelho novo, valor do cookie) ou None. O bilhete morre aqui."""
        agora = self._relogio()
        with self._trava:
            dono = self._dono_do_bilhete(bilhete)
            if dono is None or dono["origem"] != origem:
                return None
            dono["atalho"] += 1
            aparelho = self._criar(agente, ip, origem, "atalho", agora)
            valor = self._valor("chave", aparelho["id"], 0)
            self._gravar()
            copia = dict(aparelho)
        self._avisar("atalho", copia)
        return copia, valor

    # -------------------------------------------------------------------- lista
    def listar(self):
        """Aparelhos pareados, o usado por ultimo primeiro."""
        agora = self._relogio()
        with self._trava:
            vencidos = [a["id"] for a in self._aparelhos.values()
                        if agora - a["ultimo"] > DIAS_SEM_USO * 86400]
            for id_aparelho in vencidos:
                del self._aparelhos[id_aparelho]
            if vencidos:
                self._gravar()
            return sorted((dict(a) for a in self._aparelhos.values()),
                          key=lambda a: a["ultimo"], reverse=True)

    def remover(self, id_aparelho):
        with self._trava:
            if self._aparelhos.pop(id_aparelho, None) is None:
                return False
            self._gravar()
            return True

    def remover_todos(self, origem=None):
        """Tira todos (ou so os de uma via). Devolve quantos sairam."""
        with self._trava:
            alvos = [a["id"] for a in self._aparelhos.values()
                     if origem is None or a["origem"] == origem]
            for id_aparelho in alvos:
                del self._aparelhos[id_aparelho]
            if origem is None:
                self._convites.clear()
            if alvos:
                self._gravar()
            return len(alvos)
