/* Lumina no celular -- leitor web servido pelo aplicativo do computador
   (services/servidor_celular.py). Sem bibliotecas e sem etapa de build: o
   celular pode estar sem internet, e tudo o que ele precisa vem do servidor.

   Regra de seguranca deste arquivo: texto de livro entra na tela SEMPRE por
   textContent / createTextNode, nunca por innerHTML. */
(function () {
  "use strict";

  // =================================================================== BASE
  var CHAVE_PREFS = "lumina.prefs";
  var CHAVE_POSICOES = "lumina.posicoes";
  var PADROES = { tema: "auto", tam: 17, linha: 1.6, fonte: "serifa", justificar: false,
                  hifenizar: null, margem: "media", paragrafo: "medio", modo: "rolagem",
                  brilho: 0, ritmo: 1, ordem: "recentes", pasta: "todas", telaAcesa: false };
  var TAM_MIN = 13, TAM_MAX = 32, LINHA_MIN = 1.2, LINHA_MAX = 2.2;
  var FONTES = { serifa: "var(--serifa)", sem: "var(--sem-serifa)",
                 estreita: "var(--estreita)", mono: "var(--maquina)" };
  var MARGENS = { estreita: "14px", media: "22px", larga: "34px" };
  var PARAGRAFOS = { pequeno: ".45em", medio: ".85em", grande: "1.3em" };
  var RITMOS = [0.8, 1, 1.2, 1.4, 1.6, 1.8, 2];
  var CORES_GRIFO = { padrao: "cor do tema", verde: "verde", azul: "azul", laranja: "laranja" };
  var RECUO_DE_PASTA = String.fromCharCode(160, 160, 160);   // espacos que o seletor nao engole
  var MAX_BRILHO = 70;
  var MAX_ACHADOS = 300;
  var SEM_CONEXAO = "Sem conexão com o Lumina. Confira se o computador está ligado, " +
                    "na mesma rede Wi-Fi e com “Ler no celular” ativado.";

  function lerGuardado(chave) {
    try {
      var valor = JSON.parse(localStorage.getItem(chave));
      return valor && typeof valor === "object" ? valor : {};
    } catch (erro) {
      return {};          // navegacao privada ou dado corrompido: segue com o padrao
    }
  }
  function guardar(chave, valor) {
    try { localStorage.setItem(chave, JSON.stringify(valor)); } catch (erro) { /* cheio/bloqueado */ }
  }

  var prefs = Object.assign({}, PADROES, lerGuardado(CHAVE_PREFS));
  prefs.tam = limitar(Number(prefs.tam) || PADROES.tam, TAM_MIN, TAM_MAX);
  prefs.linha = limitar(Number(prefs.linha) || PADROES.linha, LINHA_MIN, LINHA_MAX);
  prefs.brilho = limitar(Number(prefs.brilho) || 0, 0, MAX_BRILHO);
  if (!FONTES[prefs.fonte]) prefs.fonte = PADROES.fonte;
  if (!MARGENS[prefs.margem]) prefs.margem = PADROES.margem;
  if (!PARAGRAFOS[prefs.paragrafo]) prefs.paragrafo = PADROES.paragrafo;
  if (prefs.modo !== "folhas") prefs.modo = "rolagem";
  if (RITMOS.indexOf(Number(prefs.ritmo)) < 0) prefs.ritmo = 1;
  // Quem ja lia justificado (antes de a divisao de palavras ter chave
  // propria) continua com as palavras divididas, como estava.
  if (typeof prefs.hifenizar !== "boolean") prefs.hifenizar = !!prefs.justificar;
  var sistemaEscuro = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function limitar(valor, minimo, maximo) { return Math.min(maximo, Math.max(minimo, valor)); }
  function $(id) { return document.getElementById(id); }
  function criar(tag, classe, texto) {
    var no = document.createElement(tag);
    if (classe) no.className = classe;
    if (texto != null) no.textContent = texto;
    return no;
  }
  function numero(n) { return Number(n).toLocaleString("pt-BR"); }

  function temaEfetivo() {
    if (prefs.tema !== "auto") return prefs.tema;
    return sistemaEscuro && sistemaEscuro.matches ? "escuro" : "claro";
  }

  /* Aplica tema e tipografia. Roda ja no <head>, antes do primeiro quadro:
     quem le no escuro nao leva um clarao branco ao abrir. */
  function aplicarAparencia() {
    var raiz = document.documentElement;
    raiz.setAttribute("data-tema", temaEfetivo());
    raiz.style.setProperty("--tam", prefs.tam + "px");
    raiz.style.setProperty("--entrelinha", String(prefs.linha));
    raiz.style.setProperty("--fonte", FONTES[prefs.fonte] || FONTES.serifa);
    raiz.style.setProperty("--alinhamento", prefs.justificar ? "justify" : "left");
    raiz.style.setProperty("--hifens", prefs.hifenizar ? "auto" : "manual");
    raiz.style.setProperty("--margem", MARGENS[prefs.margem] || MARGENS.media);
    raiz.style.setProperty("--entre-paragrafos", PARAGRAFOS[prefs.paragrafo] || PARAGRAFOS.medio);
    var veu = document.getElementById("veu-brilho");      // ainda nao existe no <head>
    if (veu) veu.style.opacity = String(prefs.brilho / 100);
    pintarBarraDoSistema();
  }

  /* Leitura em paginas so vale com um livro aberto. */
  function aplicarModo() {
    if (!document.body) return;
    document.body.classList.toggle("folhas", prefs.modo === "folhas" && !!(L && L.ativo));
  }

  /* A barra de status do celular acompanha a superficie que esta no topo. */
  function pintarBarraDoSistema() {
    var meta = document.querySelector('meta[name="theme-color"]');
    if (!meta) return;
    var variavel = "--fundo";
    if (document.body && document.body.classList.contains("leitura")) {
      variavel = document.body.classList.contains("imerso") ? "--papel" : "--superficie";
    }
    var cor = getComputedStyle(document.documentElement).getPropertyValue(variavel).trim();
    if (cor) meta.setAttribute("content", cor);
  }

  aplicarAparencia();
  if (sistemaEscuro) {
    var aoMudarSistema = function () { if (prefs.tema === "auto") comAncora(aplicarAparencia); };
    if (sistemaEscuro.addEventListener) sistemaEscuro.addEventListener("change", aoMudarSistema);
    else if (sistemaEscuro.addListener) sistemaEscuro.addListener(aoMudarSistema);
  }

  function ErroApi(mensagem, status) { this.message = mensagem; this.status = status || 0; }
  function nada() { /* de proposito */ }

  /* Respostas que nao vem do Lumina: o tunel caiu e quem responde e a
     Cloudflare (530 e 52x), ou um intermediario sem destino (502, 504).
     Para o leitor e o mesmo que nao ter resposta (status 0). */
  function computadorFora(status) {
    return status === 530 || (status >= 520 && status <= 527) || status === 502 || status === 504;
  }

  /* Computador que dormiu no meio do pedido nao responde nem recusa: sem um
     prazo, "Abrindo o livro..." girava ate o navegador desistir. Abrir um
     livro grande ou reconhecer uma pagina escaneada pode demorar. */
  var PRAZO_CURTO = 45000, PRAZO_DO_LIVRO = 150000;

  function api(caminho, opcoes) {
    var pedido = Object.assign({ credentials: "same-origin", cache: "no-store" }, opcoes || {});
    var prazo = 0;
    if (window.AbortController && !pedido.signal) {
      var corte = new AbortController();
      pedido.signal = corte.signal;
      prazo = setTimeout(function () { corte.abort(); },
                         caminho.indexOf("/api/livro/") === 0 ? PRAZO_DO_LIVRO : PRAZO_CURTO);
    }
    function semPrazo() { clearTimeout(prazo); }
    var ida = fetch(caminho, pedido).then(function (resposta) {
      if (computadorFora(resposta.status)) throw new ErroApi(SEM_CONEXAO, 0);
      return resposta.json().catch(function () { return null; }).then(function (dados) {
        if (resposta.status === 403 && dados && dados.motivo && dados.motivo !== "barrado") {
          perdeuOAcesso(dados.motivo);
        }
        // Resposta cortada no meio (a rede caiu): e o mesmo que nao ter
        // resposta. Aceita como vazia, a estante "sem livros" apagava do
        // celular tudo o que estava baixado.
        if (resposta.ok && (dados === null || typeof dados !== "object")) throw new ErroApi(SEM_CONEXAO, 0);
        computadorRespondeu();
        if (!resposta.ok) {
          throw new ErroApi((dados && dados.erro) || ("O Lumina respondeu com o erro " +
                            resposta.status + "."), resposta.status);
        }
        return dados;
      });
    }, function () {
      throw new ErroApi(SEM_CONEXAO, 0);
    });
    ida.then(semPrazo, semPrazo);
    return ida.catch(function (erro) {
      if (!erro.status) computadorCalou();
      throw erro;
    });
  }

  /* Este aparelho perdeu o acesso (removido no computador ou bloqueado): a
     pagina "conectar" explica e le o QR code de novo. Removido ou bloqueado,
     o que estava baixado no celular sai junto, antes de mais nada. */
  function perdeuOAcesso(motivo) {
    function recarregar() { location.reload(); }
    if (motivo === "removido" || motivo === "reuso") apagarGuardados().then(recarregar, recarregar);
    else recarregar();
  }

  // =============================================================== APARELHO
  /* O convite do QR code (?c=) e o bilhete do atalho (?i=) valem uma vez so:
     depois de usados, saem da barra de endereco -- nao ficam no historico
     nem vao junto se a pessoa compartilhar a pagina. */
  function limparEndereco() {
    if (!location.search) return;
    try { history.replaceState(history.state, "", location.pathname + location.hash); }
    catch (erro) { /* historico indisponivel */ }
  }

  function haQuanto(segundos) {
    if (segundos < 90) return "agora há pouco";
    if (segundos < 3600) return "há " + Math.round(segundos / 60) + " min";
    if (segundos < 86400) return "há " + Math.round(segundos / 3600) + " h";
    var dias = Math.round(segundos / 86400);
    return "há " + dias + (dias === 1 ? " dia" : " dias");
  }

  function carregarAparelho() {
    var caixa = $("este-aparelho");
    if (!caixa) return;
    api("/api/aparelho").then(function (a) {
      var texto = "Este aparelho está conectado como “" + a.nome + "”" +
                  (a.internet ? ", pela internet" : ", pelo Wi-Fi") + ". ";
      texto += a.trocas
        ? "A chave dele foi trocada " + haQuanto(a.chave_ha) + " (troca sozinha, a cada hora de uso)."
        : "A chave dele troca sozinha, a cada hora de uso.";
      $("este-aparelho-texto").textContent = texto;
      caixa.hidden = false;
    }, function () {
      // Sem o computador, com livros baixados: o botao de desconectar tem de
      // continuar a mao (e ele que apaga o que esta guardado no celular).
      caixa.hidden = !(F.fora && temBaixados());
      if (!caixa.hidden) {
        $("este-aparelho-texto").textContent = "O computador não está respondendo. Os livros " +
          "baixados continuam neste celular até você removê-los ou desconectar o aparelho.";
      }
    });
  }

  function sairDoAparelho() {
    var guardado = temBaixados() || F.fila.length > 0;
    if (!window.confirm("Desconectar este aparelho do Lumina? Para voltar a ler aqui " +
                        "será preciso ler de novo o QR code no computador." +
                        (guardado ? " Os livros baixados neste celular serão apagados" +
                                    (F.fila.length ? ", e o que ainda não foi enviado ao computador se perde." : ".")
                                  : ""))) return;
    api("/api/aparelho/sair", { method: "POST" }).then(function () {
      function recarregar() { location.reload(); }
      apagarGuardados().then(recarregar, recarregar);
    }, function (erro) {
      if (erro.status || !guardado) { avisar(erro.message); return; }
      // O computador nao respondeu: da para limpar o celular, mas o aparelho
      // continua na lista de la ate alguem tira-lo.
      if (!window.confirm("O computador não respondeu. Apagar mesmo assim tudo o que está " +
                          "guardado neste celular? O aparelho continuará na lista do Lumina " +
                          "do computador até ser removido lá, em “Ler no celular”.")) return;
      function conectar() { location.href = "/conectar.html"; }
      apagarGuardados().then(conectar, conectar);
    });
  }

  // ================================================================== AVISO
  var timerAviso = 0;
  function avisar(mensagem, opcoes) {
    opcoes = opcoes || {};
    var caixa = $("aviso");
    clearTimeout(timerAviso);
    caixa.textContent = "";
    caixa.appendChild(criar("span", null, mensagem));
    if (opcoes.rotulo) {
      var botao = criar("button", null, opcoes.rotulo);
      botao.type = "button";
      botao.addEventListener("click", function () { esconderAviso(); opcoes.acao(); });
      caixa.appendChild(botao);
    }
    caixa.hidden = false;
    if (!opcoes.fixo) timerAviso = setTimeout(esconderAviso, opcoes.duracao || 3200);
  }
  function esconderAviso() { clearTimeout(timerAviso); $("aviso").hidden = true; }

  // ====================================================== SEM O COMPUTADOR
  /* Livros baixados para ler com o computador desligado ou fora de alcance.
     So onde o navegador deixa (https, ou o atalho instalado por https): pelo
     Wi-Fi de casa, em http, nao ha onde guardar.

     Tudo fica no armazenamento do proprio navegador (Cache Storage), em dois
     guardados que o sw.js tambem conhece:
       lumina-casca-v1   o leitor em si (esta pagina, o app.js, o app.css)
       lumina-livros-v1  as paginas e figuras de cada livro baixado, a lista
                         dos baixados (URL_INDICE) e o que foi feito sem o
                         computador e espera para ser enviado (URL_FILA)
     Nada entra ali de passagem: so o que a pessoa mandou baixar. E tudo sai
     de uma vez quando o aparelho perde o acesso ou e desconectado. */
  var CACHE_CASCA = "lumina-casca-v1", CACHE_LIVROS = "lumina-livros-v1";
  var URL_INDICE = "/_lumina/baixados", URL_FILA = "/_lumina/fila";
  var PAGINAS_POR_PACOTE = 6;                       // o teto do servidor por pedido
  var LIMITE_BAIXADOS = 1024 * 1024 * 1024;         // 1 GB, somando todos os livros
  var MAX_SEGUNDOS_POR_AVISO = 300;                 // o teto do servidor por aviso de leitura
  var SONDA_A_CADA = 20000;
  var podeBaixar = !!(window.isSecureContext && window.caches && "serviceWorker" in navigator);
  var F = { fora: false,          // o computador nao responde e ha livros baixados
            indice: {},           // id -> { id, titulo, autor, paginas, pagina, formato, capa, bytes, quando }
            fila: [],             // [{ t: posicao|marcador|grifo|nota, id, d: corpo do pedido, q: quando }]
            baixando: null, sincronizando: false, apagado: false, sonda: 0,
            guardiao: null, cascaFeita: false };
  var escrita = Promise.resolve();                  // gravacoes em fila: uma de cada vez
  var contadorFora = 0;

  function lerJsonGuardado(endereco) {
    if (!podeBaixar) return Promise.resolve(null);
    // caches.has antes: caches.open criaria um guardado vazio so por olhar.
    return caches.has(CACHE_LIVROS).then(function (tem) {
      if (!tem) return null;
      return caches.open(CACHE_LIVROS).then(function (cache) { return cache.match(endereco); })
        .then(function (resposta) { return resposta ? resposta.json() : null; });
    }).catch(function () { return null; });
  }

  /* Guarda `dados` em JSON sob `endereco`; devolve o tamanho em bytes. */
  function gravarJsonGuardado(endereco, dados) {
    if (F.apagado) return Promise.reject(new ErroApi("Os livros baixados foram apagados.", -2));
    var corpo = new Blob([JSON.stringify(dados)], { type: "application/json" });
    return caches.open(CACHE_LIVROS).then(function (cache) {
      return cache.put(endereco, new Response(corpo, {
        headers: { "Content-Type": "application/json; charset=utf-8" } }));
    }).then(function () { return corpo.size; });
  }

  function guardarEstado(endereco, dados) {
    if (!podeBaixar) return Promise.resolve();
    escrita = escrita.then(function () {
      return F.apagado ? null : gravarJsonGuardado(endereco, dados);
    }).catch(nada);                                 // sem espaco ou armazenamento bloqueado
    return escrita;
  }
  function gravarIndice() { return guardarEstado(URL_INDICE, F.indice); }
  function gravarFila() { return guardarEstado(URL_FILA, F.fila); }

  function carregarGuardados() {
    return Promise.all([lerJsonGuardado(URL_INDICE), lerJsonGuardado(URL_FILA)]).then(function (lidos) {
      if (lidos[0] && typeof lidos[0] === "object" && !Array.isArray(lidos[0])) F.indice = lidos[0];
      if (Array.isArray(lidos[1])) F.fila = lidos[1];
    }).catch(nada);
  }

  function baixado(id) { return Object.prototype.hasOwnProperty.call(F.indice, id); }
  function listaDeBaixados() { return Object.keys(F.indice).map(function (id) { return F.indice[id]; }); }
  function temBaixados() { return Object.keys(F.indice).length > 0; }
  function totalBaixado() {
    return listaDeBaixados().reduce(function (soma, item) { return soma + (Number(item.bytes) || 0); }, 0);
  }
  function temNaFila(id) { return F.fila.some(function (op) { return op.id === id; }); }
  function posicaoNaFila(id) {
    for (var i = 0; i < F.fila.length; i++) if (F.fila[i].t === "posicao" && F.fila[i].id === id) return F.fila[i];
    return null;
  }
  function caminhoDoLivro(id) { return "/api/livro/" + encodeURIComponent(id); }
  function caminhoDaCapa(id) { return "/api/capa/" + encodeURIComponent(id); }

  function tamanhoLegivel(bytes) {
    if (bytes >= 1073741824) return (bytes / 1073741824).toFixed(1).replace(".", ",") + " GB";
    if (bytes >= 1048576) return Math.round(bytes / 1048576) + " MB";
    return Math.max(1, Math.round(bytes / 1024)) + " KB";
  }

  function ehGuardado(nome) { return nome.indexOf("lumina-livros") === 0 || nome.indexOf("lumina-casca") === 0; }

  /* Apaga TUDO o que este aparelho guardou: os livros baixados, o leitor e
     o que esperava para ser enviado. E o que acontece quando o aparelho sai
     da lista do computador, e bloqueado ou a pessoa o desconecta. */
  function apagarGuardados() {
    F.indice = {};
    F.fila = [];
    F.apagado = true;
    if (F.baixando) F.baixando.cancelado = true;
    try { localStorage.removeItem(CHAVE_POSICOES); } catch (erro) { /* sem armazenamento */ }
    if (!window.caches) return Promise.resolve();
    escrita = escrita.then(function () { return caches.keys(); }).then(function (nomes) {
      return Promise.all(nomes.filter(ehGuardado).map(function (nome) { return caches.delete(nome); }));
    }).catch(nada);
    return escrita;
  }

  // ------------------------------------------- o computador sumiu / voltou
  /* Chamado pelo api() a cada pedido sem resposta. So muda alguma coisa se
     ha livro baixado: sem nenhum, vale o comportamento de sempre (mensagem
     de erro, pagina "conectar"). */
  function computadorCalou() {
    if (F.fora || !temBaixados()) return;
    F.fora = true;
    refletirFora();
    if (!$("tela-estante").hidden) { mostrarBaixadosNaEstante(); carregarAparelho(); }
    agendarSonda();
  }

  /* Chamado pelo api() a cada resposta do Lumina. */
  function computadorRespondeu() {
    if (F.fora) {
      F.fora = false;
      clearTimeout(F.sonda);
      refletirFora();
      avisar("O computador voltou a responder.", { duracao: 2600 });
      setTimeout(function () {
        if (!$("tela-estante").hidden) { carregarEstante(); carregarAparelho(); }
        else if (L.ativo) { pedirVisiveis(); if (!F.fila.length) carregarMarcacoes(); }
      }, 0);
    }
    if (F.fila.length && !F.sincronizando) setTimeout(sincronizar, 0);
  }

  function refletirFora() {
    if (!document.body) return;
    document.body.classList.toggle("fora", F.fora);
    $("faixa-fora").hidden = !F.fora;
    refletirRevisao();
    refletirBaixados();
  }

  function agendarSonda() {
    clearTimeout(F.sonda);
    if (!F.fora) return;
    F.sonda = setTimeout(function () {
      if (document.hidden) agendarSonda(); else sondar();
    }, SONDA_A_CADA);
  }
  /* Pergunta ao computador se ele voltou (a resposta passa pelo api()). */
  function sondar() {
    if (!F.fora) return Promise.resolve();
    clearTimeout(F.sonda);
    return api("/api/aparelho").then(nada, nada).then(agendarSonda);
  }

  /* A estante de quem esta sem o computador: so os livros baixados, com a
     pagina em que a leitura parou NESTE aparelho. */
  function mostrarBaixadosNaEstante() {
    E.assinatura = "";
    E.soBaixados = true;
    E.pastas = [];
    E.revisao = 0;
    E.livros = listaDeBaixados().map(function (item) {
      var total = item.paginas | 0, pagina = limitar(item.pagina | 0, 0, Math.max(0, total - 1));
      return { id: item.id, titulo: item.titulo, autor: item.autor || "", paginas: total, pagina: pagina,
               progresso: total > 1 ? Math.min(1, (pagina + 1) / total) : 0,
               capa: item.capa || null, formato: item.formato || "pdf", fixado: false,
               acesso: String(item.visto || item.quando || 0), minutos: 0, pasta: null,
               _busca: semAcento(item.titulo + " " + (item.autor || "")) };
    });
    E.livros.sort(function (a, b) { return Number(b.acesso) - Number(a.acesso); });
    montarSeletorDePastas();
    refletirRevisao();
    if (!$("tela-estante").hidden) desenharEstante();
  }

  /* Com a estante do computador na mao: livro baixado que saiu da biblioteca
     de la sai daqui tambem; os demais acompanham titulo e pagina. */
  function conferirBaixados(livros) {
    if (!temBaixados()) return;
    var naEstante = {}, mudou = false;
    livros.forEach(function (livro) { naEstante[livro.id] = livro; });
    listaDeBaixados().forEach(function (item) {
      var livro = naEstante[item.id];
      if (!livro) { removerBaixado(item.id, true); return; }
      var pagina = posicaoNaFila(item.id) ? item.pagina : livro.pagina;
      if (item.titulo !== livro.titulo || item.autor !== livro.autor || item.pagina !== pagina) {
        item.titulo = livro.titulo; item.autor = livro.autor; item.pagina = pagina;
        mudou = true;
      }
    });
    if (mudou) gravarIndice();
    // O leitor guardado acompanha a versao do Lumina (uma vez por abertura).
    if (!F.cascaFeita && temBaixados()) { F.cascaFeita = true; guardarCasca().catch(nada); }
  }

  // ------------------------------------------------------- baixar um livro
  function emLotes(itens, tamanho, fazer) {
    var proximo = 0;
    function lote() {
      if (proximo >= itens.length) return Promise.resolve();
      var parte = itens.slice(proximo, proximo + tamanho);
      proximo += tamanho;
      return Promise.all(parte.map(function (item) { return fazer(item); })).then(lote);
    }
    return lote();
  }

  /* O pacote (pedido de ate 6 paginas) em que a pagina `n` foi guardada. */
  function enderecoDoPacote(id, n, total) {
    var de = n - n % PAGINAS_POR_PACOTE;
    return caminhoDoLivro(id) + "/paginas?de=" + de + "&ate=" + (Math.min(de + PAGINAS_POR_PACOTE, total) - 1);
  }

  /* As paginas `de`..`ate` de um livro baixado, no formato do servidor. */
  function paginasGuardadas(id, de, ate, total) {
    var enderecos = [];
    for (var n = de; n <= ate; n++) {
      var endereco = enderecoDoPacote(id, n, total);
      if (enderecos.indexOf(endereco) < 0) enderecos.push(endereco);
    }
    return Promise.all(enderecos.map(function (endereco) { return lerJsonGuardado(endereco); }))
      .then(function (pacotes) {
        var paginas = [];
        pacotes.forEach(function (pacote) {
          if (!pacote) throw new ErroApi("Esta parte do livro não está guardada no celular. " + SEM_CONEXAO, 0);
          (pacote.paginas || []).forEach(function (pagina) {
            if (pagina.n >= de && pagina.n <= ate) paginas.push(pagina);
          });
        });
        return { paginas: paginas };
      });
  }

  /* As paginas para o leitor: do computador enquanto ele responde; de um
     livro baixado, do celular quando nao. */
  function obterPaginas(id, de, ate, total) {
    if (F.fora && baixado(id)) return paginasGuardadas(id, de, ate, total);
    return api(caminhoDoLivro(id) + "/paginas?de=" + de + "&ate=" + ate).catch(function (erro) {
      if (erro.status || !baixado(id)) throw erro;
      return paginasGuardadas(id, de, ate, total);
    });
  }

  /* Os dados do livro (titulo, total de paginas, sumario): idem. */
  function obterLivro(id) {
    function guardado(erro) {
      return lerJsonGuardado(caminhoDoLivro(id)).then(function (meta) {
        if (!meta) throw erro;
        meta.pagina = F.indice[id].pagina | 0;       // onde a leitura parou NESTE aparelho
        meta.guardado = true;
        return meta;
      });
    }
    if (F.fora && baixado(id)) return guardado(new ErroApi(SEM_CONEXAO, 0));
    return api(caminhoDoLivro(id)).catch(function (erro) {
      if (erro.status || !baixado(id)) throw erro;
      return guardado(erro);
    });
  }

  /* Guarda o leitor em si, para o aplicativo abrir sem o computador. O
     bilhete do atalho (que vale uma chave nova) sai da copia. */
  function guardarCasca() {
    if (!podeBaixar || F.apagado) return Promise.resolve();
    return fetch("/", { credentials: "same-origin", cache: "no-store" }).then(function (resposta) {
      if (!resposta.ok) throw new ErroApi(SEM_CONEXAO, 0);
      return resposta.text().then(function (html) {
        html = html.replace(/(\/manifest\.webmanifest)\?i=[^"]*/, "$1");
        var cabecalhos = { "Content-Type": "text/html; charset=utf-8" };
        var regras = resposta.headers.get("Content-Security-Policy");
        if (regras) cabecalhos["Content-Security-Policy"] = regras;
        var arquivos = [], achado, padrao = /(?:src|href)="(\/[^"\/][^"]*)"/g;
        while ((achado = padrao.exec(html))) {
          if (achado[1].indexOf("/manifest.webmanifest") !== 0 && arquivos.indexOf(achado[1]) < 0) arquivos.push(achado[1]);
        }
        return caches.open(CACHE_CASCA).then(function (cache) {
          return Promise.all(arquivos.map(function (arquivo) {
            return fetch(arquivo, { credentials: "same-origin" }).then(function (copia) {
              if (!copia.ok) throw new ErroApi(SEM_CONEXAO, 0);
              return cache.put(arquivo, copia);
            });
          })).then(function () {
            return cache.put("/", new Response(html, { headers: cabecalhos }));
          }).then(function () {
            // Arquivos de uma versao anterior do Lumina nao servem mais.
            return cache.keys().then(function (pedidos) {
              return Promise.all(pedidos.filter(function (pedido) {
                var local = new URL(pedido.url);
                return local.pathname !== "/" && arquivos.indexOf(local.pathname + local.search) < 0;
              }).map(function (pedido) { return cache.delete(pedido); }));
            });
          });
        });
      });
    });
  }

  function apagarArquivosDoLivro(id) {
    var prefixo = caminhoDoLivro(id), capa = caminhoDaCapa(id);
    return caches.has(CACHE_LIVROS).then(function (tem) {
      if (!tem) return null;
      return caches.open(CACHE_LIVROS).then(function (cache) {
        return cache.keys().then(function (pedidos) {
          return Promise.all(pedidos.filter(function (pedido) {
            var local = new URL(pedido.url).pathname;
            return local === prefixo || local.indexOf(prefixo + "/") === 0 || local === capa;
          }).map(function (pedido) { return cache.delete(pedido); }));
        });
      });
    }).catch(nada);
  }

  /* Baixa o livro inteiro: dados, paginas (em pacotes), figuras, marcacoes e
     capa -- e o leitor, se ainda nao estava guardado. `livro`: { id, titulo }. */
  function baixarLivro(livro) {
    if (!podeBaixar || F.baixando || F.fora || baixado(livro.id)) return;
    var id = livro.id, base = caminhoDoLivro(id);
    var b = F.baixando = { id: id, titulo: livro.titulo, feitas: 0, total: 0, bytes: 0, cancelado: false };
    var jaUsado = totalBaixado(), livre = Infinity, meta = null, temCapa = false;
    var formato = "pdf";
    (E.livros || []).forEach(function (outro) { if (outro.id === id) formato = outro.formato; });
    refletirBaixados();
    acertarTelaAcesa();

    function conferir() {
      if (b.cancelado) throw new ErroApi("cancelado", -1);
      if (jaUsado + b.bytes > LIMITE_BAIXADOS) {
        throw new ErroApi("Os livros baixados passariam de " + tamanhoLegivel(LIMITE_BAIXADOS) +
                          ". Remova algum livro baixado e tente de novo.", -2);
      }
      if (b.bytes > livre) throw new ErroApi("Não há espaço livre neste celular para baixar o livro.", -2);
    }
    function guardarJson(endereco, dados) {
      return gravarJsonGuardado(endereco, dados).then(function (tamanho) { b.bytes += tamanho; });
    }
    /* Uma falha de rede no meio nao joga fora o que ja veio. */
    function insistir(fazer) {
      var vez = 0;
      function tentar() {
        return fazer().catch(function (erro) {
          if (b.cancelado || ++vez >= 4 || (erro.status && erro.status < 500)) throw erro;
          return new Promise(function (ir) { setTimeout(ir, 1500 * vez * vez); }).then(tentar);
        });
      }
      return tentar();
    }
    function guardarFigura(endereco, chave) {
      return insistir(function () { return trazerFigura(endereco, chave); });
    }
    function trazerFigura(endereco, chave) {
      return fetch(endereco, { credentials: "same-origin" }).then(function (resposta) {
        if (computadorFora(resposta.status)) throw new ErroApi(SEM_CONEXAO, 0);
        if (!resposta.ok) throw new ErroApi("O computador não entregou uma figura do livro.", resposta.status);
        return resposta.blob();
      }, function () { throw new ErroApi(SEM_CONEXAO, 0); }).then(function (figura) {
        if (F.apagado || b.cancelado) return null;
        b.bytes += figura.size;
        return caches.open(CACHE_LIVROS).then(function (cache) {
          return cache.put(chave || endereco, new Response(figura, {
            headers: { "Content-Type": figura.type || "image/png" } }));
        });
      });
    }
    function pacote(de) {
      if (de >= b.total) return Promise.resolve();
      conferir();
      var ate = Math.min(de + PAGINAS_POR_PACOTE, b.total) - 1;
      var endereco = enderecoDoPacote(id, de, b.total);
      return insistir(function () { return api(endereco); }).then(function (dados) {
        var figuras = [];
        if ((dados.paginas || []).length < ate - de + 1) {
          throw new ErroApi("O computador entregou menos páginas do que o pedido.", 500);
        }
        dados.paginas.forEach(function (pagina) {
          (pagina.blocos || []).forEach(function (bloco) {
            if (bloco.t === "imagem" && bloco.u) figuras.push(bloco.u);
          });
        });
        return guardarJson(endereco, dados).then(function () {
          return emLotes(figuras, 3, function (figura) { return guardarFigura(figura); });
        });
      }).then(function () {
        b.feitas = ate + 1;
        refletirBaixados();
        return pacote(ate + 1);
      });
    }

    Promise.resolve(F.guardiao).then(function (registro) {
      if (!registro) throw new ErroApi("Este navegador não deixou guardar o leitor no celular.", -2);
      // Pede ao sistema para nao apagar os livros sozinho quando faltar espaco.
      if (navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(nada);
      return navigator.storage && navigator.storage.estimate
        ? navigator.storage.estimate().catch(function () { return null; }) : null;
    }).then(function (espaco) {
      if (espaco && espaco.quota) livre = Math.max(0, espaco.quota - (espaco.usage || 0)) * 0.9;
      return api(base);
    }).then(function (dados) {
      meta = dados;
      b.total = Math.max(1, dados.paginas | 0);
      return guardarJson(base, dados);
    }).then(function () {
      return pacote(0);
    }).then(function () {
      return api(base + "/marcacoes");
    }).then(function (marcacoes) {
      return guardarJson(base + "/marcacoes", marcacoes);
    }).then(function () {
      return guardarFigura(caminhoDaCapa(id), caminhoDaCapa(id))
        .then(function () { temCapa = true; }, nada);            // livro sem capa: segue sem
    }).then(function () {
      conferir();
      return guardarCasca();
    }).then(function () {
      conferir();
      F.cascaFeita = true;
      F.indice[id] = { id: id, titulo: meta.titulo, autor: meta.autor || "", paginas: b.total,
                       pagina: L.ativo && L.id === id ? L.pagina : (meta.pagina | 0),
                       formato: formato, capa: temCapa ? caminhoDaCapa(id) : null,
                       bytes: b.bytes, quando: Date.now() };
      return gravarIndice();
    }).then(function () {
      F.baixando = null;
      avisar("“" + b.titulo + "” baixado: abre mesmo sem o computador.", { duracao: 4200 });
    }, function (erro) {
      F.baixando = null;
      delete F.indice[id];
      var mensagem = erro && erro.name === "QuotaExceededError"
        ? "Não há espaço livre neste celular para baixar o livro."
        : (erro && erro.message) || "Não foi possível baixar o livro.";
      if (!erro || erro.status !== -1) avisar(mensagem, { duracao: 6000 });
      return apagarArquivosDoLivro(id);
    }).then(function () {
      refletirBaixados();
      acertarTelaAcesa();
      if (!$("tela-estante").hidden) desenharEstante();
    });
  }

  function cancelarDownload() {
    if (F.baixando) F.baixando.cancelado = true;
    refletirBaixados();
  }

  /* Tira o livro do celular. O que foi feito nele sem o computador e ainda
     nao foi enviado continua na fila. */
  function removerBaixado(id, calado) {
    var item = F.indice[id];
    if (!item) return Promise.resolve();
    delete F.indice[id];
    gravarIndice();
    refletirBaixados();
    if (!$("tela-estante").hidden) { if (F.fora) mostrarBaixadosNaEstante(); else desenharEstante(); }
    return apagarArquivosDoLivro(id).then(function () {
      // Sem livro baixado, volta a valer a pagina "conectar" quando o
      // computador nao responde.
      if (!temBaixados() && !F.baixando) return caches.delete(CACHE_CASCA);
      return null;
    }).catch(nada).then(function () {
      if (!calado) avisar("“" + item.titulo + "” removido do celular.", { duracao: 2600 });
    });
  }

  function textoDoDownload() {
    var b = F.baixando;
    if (!b) return "";
    if (b.cancelado) return "Cancelando…";
    if (!b.total) return "Preparando…";
    return numero(b.feitas) + " de " + numero(b.total) + " páginas · " + tamanhoLegivel(b.bytes);
  }

  /* Tudo o que mostra os livros baixados: a linha da estante, o grupo do
     painel "Aa" e a lista de "Livros baixados". */
  function refletirBaixados() {
    if (!document.body || !podeBaixar) return;
    var b = F.baixando, quantos = Object.keys(F.indice).length;
    var linha = $("resumo-baixados");
    linha.hidden = false;
    $("resumo-baixados-texto").textContent =
      b ? "Baixando “" + b.titulo + "”… " + (b.total ? Math.round(b.feitas / b.total * 100) + "%" : "")
        : quantos ? (quantos === 1 ? "1 livro baixado" : numero(quantos) + " livros baixados") + " · " +
                    tamanhoLegivel(totalBaixado())
                  : "Nenhum livro baixado neste celular";

    var grupo = $("grupo-baixar");
    grupo.hidden = !L.ativo;
    if (L.ativo) {
      var botao = $("btn-baixar"), texto = $("baixar-texto"), barra = $("baixar-barra");
      var este = b && b.id === L.id, item = F.indice[L.id];
      barra.hidden = !este;
      botao.hidden = false;
      botao.disabled = false;
      if (este) {
        barra.firstElementChild.style.width = (b.total ? b.feitas / b.total * 100 : 0).toFixed(1) + "%";
        texto.textContent = "Baixando: " + textoDoDownload() + ". Deixe o Lumina aberto até terminar.";
        botao.textContent = "Cancelar";
        botao.disabled = b.cancelado;
      } else if (item) {
        texto.textContent = "Este livro está guardado neste celular (" + tamanhoLegivel(item.bytes) +
                            ") e abre mesmo com o computador desligado ou fora de alcance.";
        botao.textContent = "Remover do celular";
      } else if (F.fora) {
        texto.textContent = "Para baixar um livro o computador precisa estar respondendo.";
        botao.hidden = true;
      } else {
        texto.textContent = "Guarda o livro inteiro neste celular, para ler com o computador " +
                            "desligado ou fora de alcance. O que você marcar, grifar ou anotar " +
                            "nesse tempo é enviado quando ele voltar.";
        if (/\.trycloudflare\.com$/.test(location.hostname)) {
          texto.textContent += " Atenção: este endereço é temporário. Quando o Lumina for reaberto " +
                               "ele muda, e o que estiver guardado aqui não vai junto. Para baixar " +
                               "livros, prefira o Wi-Fi de casa ou um endereço fixo.";
        }
        botao.textContent = b ? "Aguarde: outro livro está sendo baixado" : "Baixar este livro";
        botao.disabled = !!b;
      }
    }
    if (painelAberto === "painel-baixados") desenharBaixados();
  }

  function desenharBaixados() {
    var lista = $("lista-baixados"), b = F.baixando, itens = listaDeBaixados();
    lista.textContent = "";
    $("baixados-resumo").textContent =
      "Um livro baixado abre mesmo com o computador desligado ou fora de alcance. Para baixar, " +
      "abra o livro, toque em “Aa” e escolha “Baixar este livro”." +
      (itens.length ? " Em uso: " + tamanhoLegivel(totalBaixado()) + " de " +
                      tamanhoLegivel(LIMITE_BAIXADOS) + "." : "") +
      (F.fila.length ? " Há " + (F.fila.length === 1 ? "1 alteração esperando o computador para ser enviada."
                       : numero(F.fila.length) + " alterações esperando o computador para serem enviadas.") : "");
    $("baixados-apagar").hidden = itens.length < 2;
    if (b) {
      var linha = criar("div", "item"), dados = criar("div", "dados");
      dados.appendChild(criar("strong", null, b.titulo));
      dados.appendChild(criar("span", null, "Baixando: " + textoDoDownload()));
      var barra = criar("div", "progresso"), feito = criar("i");
      feito.style.width = (b.total ? b.feitas / b.total * 100 : 0).toFixed(1) + "%";
      barra.appendChild(feito);
      dados.appendChild(barra);
      linha.appendChild(dados);
      var cancelar = criar("button", "cancelar", "Cancelar");
      cancelar.type = "button";
      cancelar.disabled = b.cancelado;
      cancelar.addEventListener("click", cancelarDownload);
      linha.appendChild(cancelar);
      lista.appendChild(linha);
    }
    itens.sort(function (x, y) { return (y.quando || 0) - (x.quando || 0); });
    itens.forEach(function (item) {
      var linha = criar("div", "item"), dados = criar("div", "dados");
      dados.appendChild(criar("strong", null, item.titulo));
      var quando = "";
      try { quando = " · baixado em " + new Date(item.quando).toLocaleDateString("pt-BR"); }
      catch (erro) { quando = ""; }
      dados.appendChild(criar("span", null, numero(item.paginas) + (item.paginas === 1 ? " página · " : " páginas · ") +
                                            tamanhoLegivel(item.bytes) + quando));
      linha.appendChild(dados);
      var tirar = criar("button", "icone");
      tirar.type = "button";
      tirar.setAttribute("aria-label", "Remover “" + item.titulo + "” do celular");
      tirar.appendChild(icone(DESENHO_LIXEIRA));
      tirar.addEventListener("click", function () { removerBaixado(item.id); });
      linha.appendChild(tirar);
      lista.appendChild(linha);
    });
  }

  // ---------------------------------------- o que foi feito sem o computador
  /* A pagina em que a leitura esta, guardada para enviar depois. `q` e
     quando a pagina mudou: decide entre ela e a do computador na volta. */
  function guardarPosicaoFora(id, pagina, segundos) {
    var op = posicaoNaFila(id);
    if (!op) {
      // `base`: a pagina de onde a leitura saiu. O computador so ganha se a
      // dele mudou desde entao (deixar o livro aberto la nao e ler).
      op = { t: "posicao", id: id, d: { pagina: pagina, segundos: 0 }, q: Date.now(),
             base: L.ativo && L.id === id ? L.remoto : null };
      F.fila.push(op);
    } else if (op.d.pagina !== pagina) {
      op.q = Date.now();
    }
    op.d.pagina = pagina;
    op.d.segundos = (op.d.segundos | 0) + (segundos | 0);
    gravarFila();
    var item = F.indice[id];
    if (item) { item.pagina = pagina; item.visto = Date.now(); gravarIndice(); }
  }

  /* Tira os espacos das pontas de um trecho, como o servidor faz ao grifar. */
  function apararFaixa(pagina, a, b) {
    var texto = textoDaFaixa(pagina, a, b);
    var antes = /^\s*/.exec(texto)[0].length, depois = /\s*$/.exec(texto)[0].length;
    if (antes >= texto.length) return null;
    return { a: a + antes, b: b - depois, x: texto.slice(antes, texto.length - depois) };
  }

  function porNumero(a, b) { return a - b; }

  /* Aplica no celular uma marcacao que o computador nao pode receber agora,
     e a poe na fila. Devolve o que o servidor devolveria. So para o livro
     que esta aberto (e baixado). */
  function gravarFora(id, tipo, pedido) {
    var pagina = pedido.pagina, resposta = {};
    var op = { t: tipo, id: id, d: pedido, q: Date.now() };
    function tirarDaFila(criterio) { F.fila = F.fila.filter(function (outra) { return !criterio(outra); }); }

    if (tipo === "marcador") {
      // O pedido diz o estado desejado: so o ultimo de cada pagina interessa.
      tirarDaFila(function (outra) { return outra.t === "marcador" && outra.id === id && outra.d.pagina === pagina; });
      F.fila.push(op);
      var marcadas = Object.assign({}, L.marcadores);
      if (pedido.marcado) marcadas[pagina] = true; else delete marcadas[pagina];
      resposta.marcadores = Object.keys(marcadas).map(Number).sort(porNumero)
        .map(function (p) { return { p: p, r: "" }; });
    } else if (tipo === "nota") {
      // `base`: a nota que o computador tinha quando esta foi escrita. Se la
      // ela mudou nesse meio tempo, o servidor guarda as duas.
      var base = notaDa(pagina);
      F.fila.forEach(function (outra) {
        if (outra.t === "nota" && outra.id === id && outra.d.pagina === pagina) base = outra.d.base || "";
      });
      tirarDaFila(function (outra) { return outra.t === "nota" && outra.id === id && outra.d.pagina === pagina; });
      op.d = { pagina: pagina, texto: pedido.texto, base: base };
      F.fila.push(op);
      resposta.notas = (L.notas || []).filter(function (nota) { return nota.p !== pagina; });
      if (pedido.texto) resposta.notas.push({ p: pagina, x: pedido.texto });
      resposta.notas.sort(function (x, y) { return x.p - y.p; });
      resposta.texto = pedido.texto;
    } else {
      var lista = (L.grifos[pagina] || []).slice();
      if ("id" in pedido) {
        var alvo = String(pedido.id);
        // Grifo feito aqui mesmo, que o computador ainda nem conhece: o
        // pedido da fila e que muda (ou sai).
        var provisorio = alvo.charAt(0) === "f";
        var doMesmo = function (outra) { return outra.t === "grifo" && outra.id === id && String(outra.d.id) === alvo; };
        if (pedido.apagar) {
          lista = lista.filter(function (grifo) { return String(grifo.id) !== alvo; });
          if (provisorio) tirarDaFila(function (outra) { return outra.tmp === alvo; });
          else { tirarDaFila(doMesmo); F.fila.push(op); }
        } else {
          lista = lista.map(function (grifo) {
            return String(grifo.id) === alvo ? Object.assign({}, grifo, { cor: pedido.cor }) : grifo;
          });
          if (provisorio) F.fila.forEach(function (outra) { if (outra.tmp === alvo) outra.d.cor = pedido.cor; });
          else { tirarDaFila(doMesmo); F.fila.push(op); }
        }
      } else {
        var faixa = apararFaixa(pagina, pedido.inicio, pedido.fim);
        if (!faixa) throw new ErroApi("Selecione um trecho de texto para grifar.", 400);
        op.tmp = "f" + Date.now().toString(36) + (++contadorFora);
        // `trecho`: se o Lumina montar a pagina de outro jeito ate la, o
        // computador acha o grifo pelas palavras, nao pela posicao.
        op.d = { pagina: pagina, inicio: faixa.a, fim: faixa.b, cor: pedido.cor || "padrao",
                 trecho: faixa.x.slice(0, 2000) };
        F.fila.push(op);
        lista.push({ id: op.tmp, p: pagina, a: faixa.a, b: faixa.b, cor: op.d.cor, x: faixa.x.slice(0, 400) });
        lista.sort(function (x, y) { return x.a - y.a; });
      }
      resposta.grifos = lista;
    }
    gravarFila();

    // O retrato das marcacoes do livro, para a proxima abertura sem o computador.
    var porPagina = Object.assign({}, L.grifos), grifos = [];
    if (resposta.grifos) { if (resposta.grifos.length) porPagina[pagina] = resposta.grifos; else delete porPagina[pagina]; }
    Object.keys(porPagina).map(Number).sort(porNumero).forEach(function (p) { grifos = grifos.concat(porPagina[p]); });
    guardarEstado(caminhoDoLivro(id) + "/marcacoes", {
      marcadores: resposta.marcadores || Object.keys(L.marcadores).map(Number).sort(porNumero)
        .map(function (p) { return { p: p, r: "" }; }),
      grifos: grifos,
      notas: resposta.notas || L.notas || []
    });
    return resposta;
  }

  /* Marcador, grifo ou nota do livro aberto: para o computador; com ele fora
     de alcance e o livro baixado, fica no celular e vai depois. */
  function gravarMarcacao(tipo, pedido) {
    var id = L.id;
    if (F.fora && baixado(id)) {
      return Promise.resolve().then(function () { return gravarFora(id, tipo, pedido); });
    }
    return enviar(enderecoDoLivro("/" + tipo), pedido).catch(function (erro) {
      if (erro.status || !baixado(id) || !L.ativo || L.id !== id) throw erro;
      return gravarFora(id, tipo, pedido);
    });
  }

  /* "2026-12-08 10:11:12" (relogio do computador) -> milissegundos. */
  function quandoFoi(texto) {
    var p = /^(\d{4})-(\d\d)-(\d\d)[ T](\d\d):(\d\d):(\d\d)/.exec(String(texto || ""));
    return p ? new Date(+p[1], +p[2] - 1, +p[3], +p[4], +p[5], +p[6]).getTime() : 0;
  }

  function enviarPosicaoDaFila(op) {
    var endereco = caminhoDoLivro(op.id) + "/posicao";
    return api(endereco).then(function (remota) {
      var pagina = op.d.pagina, voltas = 0;
      // O livro andou no computador DEPOIS do que foi lido aqui: vale a
      // pagina de la; o tempo de leitura daqui entra do mesmo jeito.
      if (remota.pagina !== op.base && quandoFoi(remota.acesso) > op.q) pagina = remota.pagina;
      if (pagina === remota.pagina && !(op.d.segundos > 0)) return null;
      function parte() {
        var segundos = Math.min(op.d.segundos | 0, MAX_SEGUNDOS_POR_AVISO);
        return enviar(endereco, { pagina: pagina, segundos: segundos }).then(function (dados) {
          op.d.segundos = (op.d.segundos | 0) - segundos;
          if (L.ativo && L.id === op.id) L.remoto = dados.pagina;
          // O servidor aceita poucos minutos por aviso: uma leitura longa vai em partes.
          return op.d.segundos > 0 && ++voltas < 36 ? parte() : null;
        });
      }
      return parte();
    });
  }

  /* Envia ao computador, na ordem, o que foi feito sem ele. Pedido que o
     computador recusa (o livro saiu da biblioteca, o grifo nao existe mais)
     e descartado; sem conexao, tudo fica para a proxima. */
  function sincronizar() {
    if (F.sincronizando || !F.fila.length || F.apagado) return Promise.resolve();
    F.sincronizando = true;
    var enviados = 0, recusados = 0, mexidos = {};
    function proximo() {
      var op = F.fila[0];
      if (!op || F.apagado) return Promise.resolve();
      if (op.t !== "posicao") mexidos[op.id] = true;
      var envio = op.t === "posicao" ? enviarPosicaoDaFila(op)
                                     : enviar(caminhoDoLivro(op.id) + "/" + op.t, op.d);
      return envio.then(function () { enviados++; }, function (erro) {
        if (!erro.status) throw erro;
        // Problema passageiro do computador (banco ocupado, livro num disco
        // desconectado): fica na fila. So depois de muitas tentativas o
        // pedido sai -- e a pessoa fica sabendo.
        if (erro.status === 403 || erro.status === 423 || erro.status === 429 || erro.status >= 500) {
          op.falhas = (op.falhas | 0) + 1;
          if (erro.status === 403 || op.falhas < 30) { gravarFila(); throw erro; }
        }
        if (op.t !== "posicao") recusados++;
      }).then(function () {
        var onde = F.fila.indexOf(op);
        if (onde >= 0) F.fila.splice(onde, 1);
        return gravarFila();
      }).then(proximo);
    }
    return proximo().catch(nada).then(function () {
      F.sincronizando = false;
      if (F.fila.length || F.apagado) return;
      if (recusados) {
        avisar("O computador não aceitou " + (recusados === 1 ? "uma marcação feita"
               : recusados + " marcações feitas") + " sem ele: o livro ou o trecho mudou.", { duracao: 7000 });
      } else if (enviados) avisar("O que você fez sem o computador foi enviado a ele.", { duracao: 3200 });
      // O retrato guardado dos livros baixados passa a ser o do computador
      // (os grifos feitos aqui ganharam o numero definitivo).
      Object.keys(mexidos).forEach(function (id) {
        if (!baixado(id) || (L.ativo && L.id === id)) return;
        var endereco = caminhoDoLivro(id) + "/marcacoes";
        api(endereco).then(function (dados) { if (baixado(id)) guardarEstado(endereco, dados); }, nada);
      });
      if (L.ativo) carregarMarcacoes();
      else if (!$("tela-estante").hidden) carregarEstante();
      refletirBaixados();
    });
  }

  // ============================================================ TELA ACESA
  /* Enquanto se le (e durante um download), o celular nao apaga a tela
     sozinho. So existe em https; o sistema solta a trava quando o aplicativo
     sai da frente, por isso ela e pedida de novo a cada volta. */
  var podeTelaAcesa = !!(window.isSecureContext && navigator.wakeLock && navigator.wakeLock.request);
  var trava = null, pedindoTrava = false, avisarTrava = false;

  function querTelaAcesa() {
    return !document.hidden && ((!!prefs.telaAcesa && !!(L && L.ativo)) || !!F.baixando);
  }

  function acertarTelaAcesa() {
    if (!podeTelaAcesa) return;
    if (!querTelaAcesa()) {
      if (trava) { var antiga = trava; trava = null; antiga.release().catch(nada); }
      return;
    }
    if (trava || pedindoTrava) return;
    pedindoTrava = true;
    navigator.wakeLock.request("screen").then(function (nova) {
      pedindoTrava = false;
      avisarTrava = false;
      trava = nova;
      nova.addEventListener("release", function () { if (trava === nova) trava = null; });
      if (!querTelaAcesa()) acertarTelaAcesa();
    }, function () {
      pedindoTrava = false;
      // Bateria fraca ou economia de energia: o sistema e quem decide.
      if (avisarTrava) avisar("O celular não deixou manter a tela acesa agora (economia de bateria?).");
      avisarTrava = false;
    });
  }

  // ================================================================ ESTANTE
  var E = { livros: null, filtro: "todos", termo: "", rolagem: 0, carregando: false, revisao: 0 };

  function semAcento(texto) {
    var base = String(texto || "").toLowerCase();
    return base.normalize ? base.normalize("NFD").replace(/[̀-ͯ]/g, "") : base;
  }
  function situacao(livro) {
    if (livro.paginas > 1 && livro.pagina >= livro.paginas - 1) return "lidos";
    return livro.pagina > 0 ? "lendo" : "novos";
  }
  function matizDe(texto) {
    var soma = 0;
    for (var i = 0; i < texto.length; i++) soma = (soma * 31 + texto.charCodeAt(i)) % 360;
    return soma;
  }

  function capaDe(livro) {
    var capa = criar("span", "capa");
    function semCapa() {
      var placa = criar("span", "sem-capa");
      placa.style.setProperty("--matiz", matizDe(livro.titulo));
      placa.appendChild(criar("span", null, livro.titulo));
      capa.insertBefore(placa, capa.firstChild);
    }
    if (livro.capa) {
      var imagem = new Image();
      imagem.alt = "";
      imagem.decoding = "async";
      imagem.loading = "lazy";
      imagem.addEventListener("load", function () { imagem.classList.add("carregada"); });
      imagem.addEventListener("error", function () { imagem.remove(); semCapa(); });
      imagem.src = livro.capa;
      capa.appendChild(imagem);
    } else {
      semCapa();
    }
    if (livro.formato === "epub") capa.appendChild(criar("span", "selo", "EPUB"));
    if (baixado(livro.id)) {
      var selo = criar("span", "baixado");
      selo.setAttribute("title", "Baixado neste celular");
      selo.appendChild(icone(DESENHO_BAIXAR));
      capa.appendChild(selo);
    }
    if (livro.pagina > 0 && livro.paginas > 1) {
      var faixa = criar("span", "faixa");
      var feito = criar("i");
      feito.style.width = Math.round(livro.progresso * 100) + "%";
      faixa.appendChild(feito);
      capa.appendChild(faixa);
    }
    return capa;
  }

  function cartaoDe(livro) {
    var cartao = criar("button", "cartao");
    cartao.type = "button";
    cartao.setAttribute("aria-label", livro.titulo + (livro.autor ? ", " + livro.autor : ""));
    cartao.appendChild(capaDe(livro));
    cartao.appendChild(criar("span", "titulo", livro.titulo));
    if (livro.autor) cartao.appendChild(criar("span", "autor", livro.autor));
    cartao.addEventListener("click", function () { irParaLivro(livro.id); });
    return cartao;
  }

  function cartaoContinuar(livro) {
    var cartao = criar("button", "continuar");
    cartao.type = "button";
    cartao.appendChild(capaDe(Object.assign({}, livro, { pagina: 0 })));   // sem a faixa: ja ha barra ao lado
    var dados = criar("span", "dados");
    dados.appendChild(criar("span", "etiqueta", "Continuar lendo"));
    dados.appendChild(criar("span", "titulo", livro.titulo));
    if (livro.autor) dados.appendChild(criar("span", "autor", livro.autor));
    var pe = criar("span", "pe");
    var barra = criar("span", "progresso");
    var feito = criar("i");
    feito.style.width = Math.round(livro.progresso * 100) + "%";
    barra.appendChild(feito);
    pe.appendChild(barra);
    pe.appendChild(criar("span", "legenda-progresso",
      "Página " + numero(livro.pagina + 1) + " de " + numero(livro.paginas) + " · " +
      Math.round(livro.progresso * 100) + "%"));
    dados.appendChild(pe);
    cartao.appendChild(dados);
    cartao.addEventListener("click", function () { irParaLivro(livro.id); });
    return cartao;
  }

  function estadoEstante(titulo, texto, rotulo, acao) {
    var caixa = $("estante-estado");
    caixa.textContent = "";
    if (!titulo) { caixa.hidden = true; return; }
    caixa.appendChild(criar("strong", null, titulo));
    if (texto) caixa.appendChild(criar("p", null, texto));
    if (rotulo) {
      var botao = criar("button", "botao", rotulo);
      botao.type = "button";
      botao.addEventListener("click", acao);
      caixa.appendChild(botao);
    }
    caixa.hidden = false;
  }

  function desenharEstante() {
    var grade = $("grade"), topo = $("continuar");
    grade.textContent = "";
    topo.textContent = "";
    if (!E.livros) return;
    $("contagem").textContent = (E.livros.length === 1 ? "1 livro" : numero(E.livros.length) + " livros") +
                                (F.fora ? (E.livros.length === 1 ? " baixado" : " baixados") : "");

    if (!E.livros.length) {
      if (F.fora) estadoEstante("Nenhum livro baixado", "Quando o computador voltar a responder, a biblioteca aparece aqui.");
      else estadoEstante("Sua estante está vazia",
        "Adicione livros no Lumina do computador e eles aparecem aqui.");
      return;
    }
    var termo = semAcento(E.termo.trim());
    var naPasta = pastasEscolhidas();
    var visiveis = E.livros.filter(function (livro) {
      if (E.filtro !== "todos" && situacao(livro) !== E.filtro) return false;
      if (naPasta && !naPasta(livro)) return false;
      return !termo || livro._busca.indexOf(termo) >= 0;
    });
    ordenarLivros(visiveis);

    // "Continuar lendo" so na visao geral: no meio de uma busca seria ruido.
    if (E.filtro === "todos" && !termo && !naPasta) {
      var emLeitura = E.livros.filter(function (livro) { return situacao(livro) === "lendo"; });
      emLeitura.sort(function (a, b) { return a.acesso < b.acesso ? 1 : a.acesso > b.acesso ? -1 : 0; });
      if (emLeitura.length) {
        topo.appendChild(cartaoContinuar(emLeitura[0]));
        topo.appendChild(criar("h2", "titulo-secao", "Biblioteca"));
      }
    }
    if (!visiveis.length) {
      estadoEstante("Nenhum livro encontrado",
        termo ? "Nada combina com “" + E.termo.trim() + "”."
              : naPasta && E.filtro === "todos" ? "Não há livros nesta pasta."
              : "Não há livros neste filtro.");
      return;
    }
    estadoEstante(null);
    var lote = document.createDocumentFragment();
    visiveis.forEach(function (livro) { lote.appendChild(cartaoDe(livro)); });
    grade.appendChild(lote);
  }

  /* A ordem "recentes" e a que o servidor manda (fixados primeiro, depois o
     ultimo acesso) -- a mesma da estante do computador. */
  function ordenarLivros(livros) {
    function texto(a, b) { return a.localeCompare(b, "pt-BR", { numeric: true, sensitivity: "base" }); }
    function porTitulo(a, b) { return texto(a.titulo, b.titulo); }
    if (prefs.ordem === "titulo") livros.sort(porTitulo);
    else if (prefs.ordem === "autor") {
      livros.sort(function (a, b) {
        // Sem autor vai para o fim, e nao para o comeco da lista.
        if (!a.autor !== !b.autor) return a.autor ? -1 : 1;
        return texto(a.autor, b.autor) || porTitulo(a, b);
      });
    } else if (prefs.ordem === "progresso") {
      livros.sort(function (a, b) { return (b.progresso - a.progresso) || porTitulo(a, b); });
    }
    return livros;
  }

  /* Filtro da pasta escolhida (subpastas incluidas), ou null para "todas". */
  function pastasEscolhidas() {
    var escolha = String(prefs.pasta);
    if (escolha === "todas" || !E.pastas || !E.pastas.length) return null;
    if (escolha === "soltos") return function (livro) { return livro.pasta == null; };
    var dentro = {}, achou = false;
    E.pastas.forEach(function (pasta) {
      // A lista vem em ordem de arvore: a pasta-mae sempre antes das filhas.
      if (String(pasta.id) === escolha || (pasta.pai != null && dentro[pasta.pai])) {
        dentro[pasta.id] = true;
        achou = true;
      }
    });
    if (!achou) return null;                 // a pasta foi apagada no computador
    return function (livro) { return livro.pasta != null && !!dentro[livro.pasta]; };
  }

  function montarSeletorDePastas() {
    var caixa = $("caixa-pasta"), seletor = $("pasta");
    var pastas = E.pastas || [];
    caixa.hidden = !pastas.length;
    seletor.textContent = "";
    if (!pastas.length) return;
    function opcao(valor, rotulo) {
      var no = criar("option", null, rotulo);
      no.value = valor;
      seletor.appendChild(no);
    }
    opcao("todas", "Todas as pastas");
    pastas.forEach(function (pasta) {
      var recuo = "";
      for (var i = 0; i < Math.min(4, pasta.nivel); i++) recuo += RECUO_DE_PASTA;
      opcao(String(pasta.id), recuo + pasta.nome);
    });
    if ((E.livros || []).some(function (livro) { return livro.pasta == null; })) {
      opcao("soltos", "Fora de pastas");
    }
    seletor.value = String(prefs.pasta);
    if (seletor.value !== String(prefs.pasta)) seletor.value = "todas";   // pasta que nao existe mais
  }

  function esqueletoEstante() {
    var grade = $("grade");
    grade.textContent = "";
    for (var i = 0; i < 9; i++) {
      var cartao = criar("div", "cartao esqueleto");
      cartao.appendChild(criar("span", "capa"));
      cartao.appendChild(criar("div", "tira"));
      cartao.appendChild(criar("div", "tira curta"));
      grade.appendChild(cartao);
    }
  }

  function carregarEstante() {
    if (E.carregando) return;
    E.carregando = true;
    if (!E.livros) { estadoEstante(null); esqueletoEstante(); }
    api("/api/estante").then(function (dados) {
      // Nada mudou desde a ultima vez: redesenhar faria as capas piscarem.
      var assinatura = JSON.stringify([dados.livros || [], dados.pastas || []]);
      var igual = assinatura === E.assinatura && $("grade").firstChild;
      E.assinatura = assinatura;
      E.livros = (dados.livros || []).map(function (livro) {
        livro._busca = semAcento(livro.titulo + " " + livro.autor);
        return livro;
      });
      E.pastas = dados.pastas || [];
      E.revisao = dados.revisao | 0;
      E.soBaixados = false;
      refletirRevisao();
      if (Array.isArray(dados.livros)) conferirBaixados(E.livros);
      if (!igual) montarSeletorDePastas();
      if (!$("tela-estante").hidden && !igual) desenharEstante();
    }).catch(function (erro) {
      if (F.fora) {                                          // so os livros baixados (computadorCalou)
        if (!E.soBaixados) mostrarBaixadosNaEstante();
        return;
      }
      if (E.livros) { avisar(erro.message); return; }       // mantem o que ja estava na tela
      $("grade").textContent = "";
      estadoEstante("Não foi possível carregar a biblioteca", erro.message,
                    "Tentar de novo", carregarEstante);
    }).then(function () { E.carregando = false; });
  }

  function mostrarEstante() {
    fecharLivro();
    R.vez++;
    $("tela-leitor").hidden = true;
    $("tela-revisao").hidden = true;
    $("tela-estante").hidden = false;
    document.body.classList.remove("leitura", "imerso", "ocupado", "folhas", "narrando");
    document.title = "Lumina";
    pintarBarraDoSistema();
    if (F.fora) mostrarBaixadosNaEstante(); else desenharEstante();
    refletirRevisao();
    refletirBaixados();
    window.scrollTo(0, E.rolagem);
    carregarEstante();          // o progresso pode ter mudado (aqui ou no computador)
  }

  // ================================================================ REVISAO
  /* Os cartoes de revisao sao os do computador (grifos que voltam na hora
     certa). A fila e o agendamento sao dele: aqui so se mostra o cartao e se
     envia a resposta. Precisa do computador ao alcance. */
  var R = { cartoes: [], atual: null, virado: false, vez: 0, enviando: false, pendentes: 0, respondeu: false };

  function refletirRevisao() {
    var botao = $("btn-revisao");
    if (!botao) return;
    var quantos = F.fora ? 0 : (E.revisao | 0);
    botao.hidden = quantos < 1;
    $("revisao-conta").textContent = quantos > 99 ? "99+" : String(quantos);
    botao.setAttribute("aria-label", quantos === 1 ? "Revisar 1 cartão" : "Revisar " + quantos + " cartões");
  }

  function estadoRevisao(tipo, titulo, texto, acoes) {
    var caixa = $("rev-estado");
    caixa.textContent = "";
    if (!tipo) { caixa.hidden = true; return; }
    $("rev-cartao").hidden = true;
    $("rev-acoes").hidden = true;
    if (tipo === "carregando") caixa.appendChild(criar("div", "girando"));
    if (titulo) caixa.appendChild(criar("strong", null, titulo));
    if (texto) caixa.appendChild(criar("p", null, texto));
    (acoes || []).forEach(function (acao, indice) {
      var botao = criar("button", indice ? "botao secundario" : "botao", acao[0]);
      botao.type = "button";
      botao.addEventListener("click", acao[1]);
      caixa.appendChild(botao);
    });
    caixa.hidden = false;
  }

  function mostrarRevisao() {
    fecharLivro();
    if (painelAberto) ocultarPainel();
    $("tela-estante").hidden = true;
    $("tela-leitor").hidden = true;
    $("tela-revisao").hidden = false;
    document.body.classList.remove("leitura", "imerso", "ocupado", "folhas", "narrando");
    document.title = "Revisão · Lumina";
    pintarBarraDoSistema();
    window.scrollTo(0, 0);
    carregarRevisao();
  }

  function carregarRevisao() {
    var vez = ++R.vez;
    R.cartoes = [];
    R.atual = null;
    R.enviando = false;
    $("rev-fila").textContent = "";
    estadoRevisao("carregando", "Buscando os cartões…");
    api("/api/revisao").then(function (dados) {
      if (vez !== R.vez) return;
      R.cartoes = dados.cartoes || [];
      R.pendentes = dados.pendentes | 0;
      R.respondeu = false;
      proximoCartao();
    }).catch(function (erro) {
      if (vez !== R.vez) return;
      estadoRevisao("erro", "Não foi possível abrir a revisão",
        erro.status ? erro.message : "A revisão precisa do Lumina do computador ligado e ao alcance deste celular.",
        [["Tentar de novo", carregarRevisao], ["Voltar à biblioteca", voltarParaEstante]]);
    });
  }

  function proximoCartao() {
    R.virado = false;
    if (!R.cartoes.length) {
      R.atual = null;
      // A fila vem em lotes: so acabou quando o computador tambem nao tem
      // mais nenhum para hoje.
      if (R.respondeu) { carregarRevisao(); return; }
      E.revisao = 0;
      $("rev-fila").textContent = "";
      estadoRevisao("fim", "Tudo revisado por hoje",
        "Novos grifos viram cartões sozinhos e voltam no dia certo.",
        [["Voltar à biblioteca", voltarParaEstante]]);
      return;
    }
    var cartao = R.atual = R.cartoes.shift();
    var restantes = Math.max(R.cartoes.length + 1, R.pendentes);
    estadoRevisao(null);
    $("rev-fila").textContent = (restantes === 1 ? "1 cartão" : numero(restantes) + " cartões") + " para hoje" +
                                (cartao.novo ? " · novo" : "");
    var origem = cartao.titulo || "";
    if (origem && cartao.pagina != null) origem += " · página " + numero(cartao.pagina + 1);
    $("rev-origem").textContent = origem;
    $("rev-frente").textContent = cartao.frente || "(sem texto)";
    $("rev-verso-caixa").hidden = true;
    $("rev-mostrar").hidden = false;
    $("rev-notas").hidden = true;
    $("rev-abrir").hidden = !cartao.livro;
    $("rev-cartao").hidden = false;
    $("rev-acoes").hidden = false;
    window.scrollTo(0, 0);
  }

  function mostrarVerso() {
    if (!R.atual || R.virado) return;
    R.virado = true;
    var verso = $("rev-verso");
    verso.textContent = R.atual.verso || "Sem nota nesta página. Lembrou do contexto?";
    verso.classList.toggle("vazio", !R.atual.verso);
    // Cartao de grifo: o verso e a nota da pagina. Cartao avulso: a resposta escrita.
    $("rev-rotulo").textContent = R.atual.pagina != null ? "Sua nota desta página" : "Resposta";
    $("rev-verso-caixa").hidden = false;
    $("rev-mostrar").hidden = true;
    $("rev-notas").hidden = false;
    Array.prototype.forEach.call($("rev-notas").children, function (botao) { botao.disabled = false; });
  }

  /* `nota`: a mesma escala do computador (Errei 1, Dificil 3, Bom 4, Facil 5). */
  function responderCartao(nota) {
    var cartao = R.atual, vez = R.vez;
    if (!cartao || !R.virado || R.enviando) return;
    R.enviando = true;
    Array.prototype.forEach.call($("rev-notas").children, function (botao) { botao.disabled = true; });
    enviar("/api/revisao/responder", { cartao: cartao.id, nota: nota }).then(function (dados) {
      if (vez !== R.vez) return;
      R.enviando = false;
      R.respondeu = true;
      R.pendentes = dados.pendentes | 0;
      E.revisao = R.pendentes;
      // Errou: volta ainda nesta sessao, no fim da fila (como no computador).
      if (nota < 3) R.cartoes.push(cartao);
      proximoCartao();
    }).catch(function (erro) {
      if (vez !== R.vez) return;
      R.enviando = false;
      avisar(erro.message);
      if (erro.status === 404) { proximoCartao(); return; }      // o cartao foi apagado no computador
      Array.prototype.forEach.call($("rev-notas").children, function (botao) { botao.disabled = false; });
    });
  }

  function abrirOrigemDoCartao() {
    var cartao = R.atual;
    if (!cartao || !cartao.livro) return;
    destinoAoAbrir = { id: cartao.livro, p: cartao.pagina | 0 };
    location.hash = "#/livro/" + encodeURIComponent(cartao.livro);
  }

  // ================================================================= ROTAS
  function rotaAtual() {
    var achado = /^#\/livro\/([^/?#]+)/.exec(location.hash || "");
    return achado ? decodeURIComponent(achado[1]) : null;
  }
  function irParaLivro(id) {
    E.rolagem = window.scrollY;
    location.hash = "#/livro/" + encodeURIComponent(id);
  }
  function aoMudarHistorico() {
    // "Voltar" do Android com um painel aberto fecha o painel, nao o livro.
    if (painelAberto) { ocultarPainel(); }
    var id = rotaAtual();
    // popstate e hashchange chegam os dois na mesma navegacao: a segunda
    // chamada nao pode reabrir o livro que a primeira ja esta abrindo.
    if (id) { if (L.id !== id && L.abrindo !== id) abrirLivro(id); }
    else if (naRevisao()) { if ($("tela-revisao").hidden) mostrarRevisao(); }
    else if ($("tela-estante").hidden) mostrarEstante();
  }
  function naRevisao() { return /^#\/revisao\b/.test(location.hash || ""); }

  // ================================================================ LEITOR
  var L = { ativo: false, sessao: 0 };
  // Pagina para onde ir ao abrir um livro (vindo de um cartao de revisao).
  var destinoAoAbrir = null;

  function estadoLeitor(tipo, titulo, texto, acoes) {
    var caixa = $("leitor-estado");
    caixa.textContent = "";
    // Sem livro na tela, os controles de pagina nao tem o que controlar (e
    // mostrariam os numeros do livro anterior).
    document.body.classList.toggle("ocupado", !!tipo);
    if (!tipo) { caixa.hidden = true; return; }
    if (tipo === "carregando") caixa.appendChild(criar("div", "girando"));
    if (titulo) caixa.appendChild(criar("strong", null, titulo));
    if (texto) caixa.appendChild(criar("p", null, texto));
    (acoes || []).forEach(function (acao, indice) {
      var botao = criar("button", indice ? "botao secundario" : "botao", acao[0]);
      botao.type = "button";
      botao.addEventListener("click", acao[1]);
      caixa.appendChild(botao);
    });
    caixa.hidden = false;
  }

  function voltarParaEstante() {
    if (history.length > 1 && E.livros) history.back();
    else location.hash = "#/";
  }

  function abrirLivro(id) {
    fecharLivro();
    var sessao = ++L.sessao;
    L.abrindo = id;
    E.rolagem = $("tela-estante").hidden ? E.rolagem : window.scrollY;
    R.vez++;
    $("tela-estante").hidden = true;
    $("tela-revisao").hidden = true;
    $("tela-leitor").hidden = false;
    document.body.classList.add("leitura");
    document.body.classList.remove("imerso");
    $("livro").textContent = "";
    $("leitor-titulo").textContent = "";
    $("leitor-capitulo").textContent = "";
    pintarBarraDoSistema();
    // Livro grande: o motor mede o livro inteiro antes da primeira pagina.
    estadoLeitor("carregando", "Abrindo o livro…");
    window.scrollTo(0, 0);

    obterLivro(id).then(function (meta) {
      if (sessao !== L.sessao) return;
      montarLivro(meta, sessao);
      if (meta.guardado) avisar("Sem o computador: este é o livro baixado no celular.", { duracao: 3200 });
    }).catch(function (erro) {
      if (sessao !== L.sessao) return;
      estadoLeitor("erro", "Não foi possível abrir", erro.message, [
        ["Tentar de novo", function () { abrirLivro(id); }],
        ["Voltar à biblioteca", voltarParaEstante]
      ]);
    });
  }

  function fecharLivro() {
    if (!L.ativo) { L.sessao++; L.abrindo = null; return; }
    pararNarracao();
    esconderBarraDeGrifo();
    salvarPosicao(false);
    if (L.observador) L.observador.disconnect();
    clearTimeout(L.timerBusca);
    clearTimeout(L.timerSalvar);
    clearInterval(L.relogio);
    L = { ativo: false, sessao: L.sessao + 1 };
    B = { termo: "", resultados: [], proxima: null, vez: B.vez + 1, buscando: false,
          marcada: null, teto: MAX_ACHADOS, erro: "" };
    aplicarModo();
    acertarTelaAcesa();
  }

  function montarLivro(meta, sessao) {
    var total = Math.max(1, meta.paginas | 0);
    var guardadas = lerGuardado(CHAVE_POSICOES);
    var local = guardadas[meta.id];
    var doComputador = limitar(meta.pagina | 0, 0, total - 1), pagina = doComputador;
    // Lido aqui sem o computador e ainda nao enviado: vale o que esta na fila.
    var naFila = posicaoNaFila(meta.id);
    if (naFila) pagina = limitar(naFila.d.pagina | 0, 0, total - 1);
    if (destinoAoAbrir && destinoAoAbrir.id === meta.id) {
      pagina = limitar(destinoAoAbrir.p | 0, 0, total - 1);
      local = null;
    }
    destinoAoAbrir = null;
    L = {
      ativo: true, sessao: sessao, id: meta.id, meta: meta, total: total,
      imagem: meta.modo === "imagem",
      secoes: new Array(total),
      estado: new Uint8Array(total),          // 0 = falta, 1 = pedida, 2 = na tela
      fila: {}, visiveis: {}, emCurso: 0, timerBusca: 0,
      pagina: pagina, fracao: 0,
      // A fracao dentro da pagina e so deste aparelho; vale se o computador
      // nao mudou de pagina desde entao.
      alvo: { p: pagina, f: local && local.p === pagina ? limitar(Number(local.f) || 0, 0, 1) : 0 },
      posicionando: true,
      remoto: doComputador, parada: null, segundos: 0, ultimaAtividade: Date.now(),
      yBarras: 0, arrastando: false, estimou: false, idioma: false,
      larguraJanela: window.innerWidth, alturaJanela: window.innerHeight,
      // Marcadores, grifos e notas: os mesmos do computador (carregarMarcacoes).
      marcadores: {}, grifos: {}, notas: [], assinaturaMarcacoes: "",
      pilha: [],                  // onde comecavam as folhas ja viradas (modo paginas)
      pendente: null              // trecho para onde ir quando a pagina chegar
    };
    aplicarModo();
    acertarTelaAcesa();
    refletirBaixados();
    carregarMarcacoes();
    $("campo-busca").value = "";
    desenharResultadosDaBusca();

    document.title = meta.titulo + " · Lumina";
    $("leitor-titulo").textContent = meta.titulo;
    var deslizador = $("deslizador");
    deslizador.max = String(total);
    deslizador.disabled = total < 2;

    var livro = $("livro");
    livro.textContent = "";
    livro.classList.toggle("paginas-imagem", L.imagem);
    livro.lang = "pt-BR";
    livro.style.setProperty("--alt-estimada", Math.round(window.innerHeight * 2.2) + "px");
    var lote = document.createDocumentFragment();
    var temProporcao = !!(window.CSS && CSS.supports && CSS.supports("aspect-ratio", "1"));
    for (var n = 0; n < total; n++) {
      var secao = criar("section", "pagina");
      secao.setAttribute("data-n", n);
      if (L.imagem) {
        // Pagina-imagem: o espaco exato fica reservado antes de ela chegar.
        // (Sem altura nenhuma, todas as paginas "apareceriam" de uma vez e
        // o livro inteiro seria pedido ao servidor.)
        var proporcao = meta.proporcao || 1.414;
        if (temProporcao) secao.style.aspectRatio = "1 / " + proporcao;
        else secao.style.minHeight = Math.round(Math.min(window.innerWidth, 896) * proporcao) + "px";
      }
      L.secoes[n] = secao;
      lote.appendChild(secao);
    }
    livro.appendChild(lote);
    montarSumario(meta.sumario || []);
    atualizarIndicadores();

    // Rola ate o marcador de lugar ANTES de observar: senao o observador
    // veria o topo do livro e pediria as paginas erradas.
    window.scrollTo(0, topoAbsoluto(L.secoes[pagina]) - topoDeLeitura());
    L.yBarras = window.scrollY;
    for (var d = 0; d <= 2; d++) { querer(pagina + d); querer(pagina - d); }
    observarPaginas();

    L.relogio = setInterval(function () {
      if (!L.ativo || document.hidden) return;
      // So conta como leitura com alguem mexendo: celular esquecido aberto
      // nao soma horas nas estatisticas.
      if (Date.now() - L.ultimaAtividade < 90000) L.segundos++;
      if (L.segundos >= 60) salvarPosicao(false);
    }, 1000);
  }

  function topoAbsoluto(no) { return no.getBoundingClientRect().top + window.scrollY; }
  /* Linha onde a leitura "comeca" na tela: logo abaixo da barra superior.
     Na leitura em paginas a folha ocupa a tela toda (as barras aparecem POR
     CIMA do texto) e comeca no fim da mascara de cima. */
  function topoDeLeitura() {
    if (emFolhas()) return $("mascara-topo").offsetHeight || 26;
    var barra = $("barra-topo");
    return (barra ? barra.offsetHeight : 56) + 10;
  }

  // ------------------------------------------------- carregamento sob demanda
  function observarPaginas() {
    if (!("IntersectionObserver" in window)) {
      // Navegador muito antigo: carrega em volta da pagina atual ao rolar.
      L.semObservador = true;
      return;
    }
    L.observador = new IntersectionObserver(function (entradas) {
      entradas.forEach(function (entrada) {
        var n = Number(entrada.target.getAttribute("data-n"));
        if (entrada.isIntersecting) { L.visiveis[n] = true; querer(n); }
        else delete L.visiveis[n];
      });
    }, { rootMargin: "150% 0px 150% 0px" });
    L.secoes.forEach(function (secao) { L.observador.observe(secao); });
  }

  function querer(n) {
    if (!L.ativo || n < 0 || n >= L.total || L.estado[n]) return;
    L.fila[n] = true;
    if (!L.timerBusca) L.timerBusca = setTimeout(buscarPaginas, 70);
  }

  function buscarPaginas() {
    L.timerBusca = 0;
    if (!L.ativo || L.emCurso >= 2) return;
    var centro = L.posicionando ? L.alvo.p : L.pagina;
    // Quem arrasta o controle pelo livro inteiro passa por centenas de
    // paginas: so interessam as que continuam perto da tela.
    var candidatas = Object.keys(L.fila).map(Number).filter(function (n) {
      return !L.estado[n] && (L.visiveis[n] || Math.abs(n - centro) <= 2);
    });
    L.fila = {};
    candidatas.forEach(function (n) { L.fila[n] = true; });
    if (!candidatas.length) return;
    candidatas.sort(function (a, b) { return Math.abs(a - centro) - Math.abs(b - centro); });

    var de = candidatas[0], ate = candidatas[0];
    while (ate - de + 1 < 4) {
      if (L.fila[ate + 1] && !L.estado[ate + 1]) ate++;
      else if (L.fila[de - 1] && !L.estado[de - 1]) de--;
      else break;
    }
    for (var n = de; n <= ate; n++) { L.estado[n] = 1; delete L.fila[n]; }
    L.emCurso++;
    var sessao = L.sessao;
    obterPaginas(L.id, de, ate, L.total)
      .then(function (dados) {
        if (sessao !== L.sessao) return;
        receberPaginas(dados.paginas || []);
        // O servidor pode devolver menos que o pedido (teto por resposta).
        for (var n = de; n <= ate; n++) if (L.estado[n] === 1) { L.estado[n] = 0; querer(n); }
      })
      .catch(function (erro) {
        if (sessao !== L.sessao) return;
        for (var n = de; n <= ate; n++) if (L.estado[n] === 1) L.estado[n] = 0;
        falhaAoCarregar(erro);
      })
      .then(function () {
        if (sessao !== L.sessao) return;
        L.emCurso--;
        if (Object.keys(L.fila).length && !L.timerBusca) L.timerBusca = setTimeout(buscarPaginas, 0);
      });
    if (L.emCurso < 2 && Object.keys(L.fila).length) L.timerBusca = setTimeout(buscarPaginas, 0);
  }

  function pedirVisiveis() {
    if (!L.ativo) return;
    Object.keys(L.visiveis).forEach(function (n) { querer(Number(n)); });
    var centro = L.posicionando ? L.alvo.p : L.pagina;
    for (var d = 0; d <= 2; d++) { querer(centro + d); querer(centro - d); }
  }

  function falhaAoCarregar(erro) {
    if (L.posicionando) {
      estadoLeitor("erro", "Não foi possível abrir", erro.message, [
        ["Tentar de novo", function () {
          estadoLeitor("carregando", "Abrindo o livro…");
          pedirVisiveis();
        }],
        ["Voltar à biblioteca", voltarParaEstante]
      ]);
      return;
    }
    avisar(erro.message, { fixo: true, rotulo: "Tentar de novo", acao: pedirVisiveis });
  }

  // ------------------------------------------------------------ ancoragem
  /* Mantem na tela o que o leitor esta lendo enquanto o conteudo ACIMA muda
     de altura (pagina anterior que chega, letra que cresce). O Safari nao
     faz isso sozinho; sem isto o texto pularia a cada pagina carregada. */
  function comAncora(mudanca) {
    if (!L.ativo) { mudanca(); return; }
    var secao = L.secoes[L.posicionando ? L.alvo.p : L.pagina];
    var bloco = null;
    if (secao && !L.posicionando && L.estado[L.pagina] === 2) {
      var linha = topoDeLeitura();
      for (var filho = secao.firstElementChild; filho; filho = filho.nextElementSibling) {
        if (filho.getBoundingClientRect().bottom > linha) { bloco = filho; break; }
      }
    }
    var topoSecao = secao ? secao.getBoundingClientRect().top : 0;
    var topoBloco = bloco ? bloco.getBoundingClientRect().top : 0;
    mudanca();
    if (!secao) return;
    // O bloco pode ter sido emendado ao paragrafo da pagina anterior.
    var desvio = bloco && bloco.isConnected
      ? bloco.getBoundingClientRect().top - topoBloco
      : secao.getBoundingClientRect().top - topoSecao;
    if (Math.abs(desvio) >= 1) {
      window.scrollBy(0, desvio);
      L.yBarras += desvio;          // correcao nao e gesto: nao recolhe as barras
      // As folhas ja viradas desceram junto com o texto.
      for (var i = 0; i < L.pilha.length; i++) L.pilha[i] += desvio;
    }
  }

  // ------------------------------------------------------------- desenho
  function receberPaginas(paginas) {
    comAncora(function () {
      paginas.forEach(desenharPagina);
      if (!L.estimou && !L.imagem) {
        // A media das primeiras paginas vira a altura dos marcadores de lugar.
        var soma = 0, quantas = 0;
        paginas.forEach(function (pagina) {
          var altura = L.secoes[pagina.n] ? L.secoes[pagina.n].offsetHeight : 0;
          if (altura > 80) { soma += altura; quantas++; }
        });
        if (quantas) {
          $("livro").style.setProperty("--alt-estimada",
            Math.round(limitar(soma / quantas, 400, 6000)) + "px");
          L.estimou = true;
        }
      }
    });
    if (L.posicionando && L.estado[L.alvo.p] === 2) concluirPosicionamento();
    else acertarFolha();
    atualizarPosicao(false);
    resolverPendente();
  }

  function concluirPosicionamento() {
    var secao = L.secoes[L.alvo.p];
    window.scrollTo(0, topoAbsoluto(secao) + L.alvo.f * secao.offsetHeight - topoDeLeitura());
    L.posicionando = false;
    L.yBarras = window.scrollY;
    estadoLeitor(null);
    esconderAviso();
    alinharFolha();
  }

  function desenharPagina(pagina) {
    var n = pagina.n, secao = L.secoes[n];
    if (!secao || L.estado[n] === 2) return;
    var lote = document.createDocumentFragment();
    var amostra = "";
    (pagina.blocos || []).forEach(function (bloco) {
      var no = montarBloco(bloco, n);
      if (no) lote.appendChild(no);
      if (!L.idioma && bloco.t === "paragrafo") amostra += " " + bloco.x;
    });
    secao.textContent = "";
    secao.style.aspectRatio = "";
    secao.style.minHeight = "";
    secao.appendChild(lote);
    secao.classList.add("pronta");
    if (!secao.firstChild) secao.classList.add("vazia");
    L.estado[n] = 2;
    emendar(n);
    emendar(n + 1);
    pintarGrifos(n);
    if (!L.idioma && amostra.length > 400) detectarIdioma(amostra);
  }

  /* O PDF corta o paragrafo onde a folha acaba. Com as duas paginas na tela,
     a continuacao e levada para dentro do paragrafo anterior -- a frase
     volta a ser uma so, sem recuo nem palavra partida no meio. */
  function emendar(n) {
    if (n < 1 || n >= L.total || L.estado[n] !== 2 || L.estado[n - 1] !== 2) return;
    var primeiro = L.secoes[n].firstElementChild;
    if (!primeiro || !primeiro.classList.contains("cont")) return;
    var ultimo = L.secoes[n - 1].lastElementChild;
    if (!ultimo || ultimo.tagName !== primeiro.tagName || ultimo.classList.contains("destaque")) return;
    if (ultimo.hasAttribute("data-hifen")) {
      var fim = ultimo.lastChild;
      // O fim do paragrafo pode estar dentro de um grifo ou de outra marca.
      while (fim && fim.nodeType !== 3) fim = fim.lastChild;
      if (fim) fim.nodeValue = fim.nodeValue.replace(/[-‐‑­]\s*$/, "");
    } else {
      ultimo.appendChild(document.createTextNode(" "));
    }
    while (primeiro.firstChild) ultimo.appendChild(primeiro.firstChild);
    if (primeiro.hasAttribute("data-hifen")) ultimo.setAttribute("data-hifen", "1");
    else ultimo.removeAttribute("data-hifen");
    primeiro.remove();
  }

  /* Os deslocamentos vem do Python, contados em caracteres Unicode; o
     JavaScript conta em UTF-16. Com simbolo matematico ou emoji no texto, as
     duas contas divergem -- ai o texto e fatiado por caractere de verdade. */
  function fatiador(texto) {
    if (!/[\uD800-\uDFFF]/.test(texto)) {
      return function (inicio, fim) { return texto.slice(inicio, fim); };
    }
    var pontos = Array.from(texto);
    return function (inicio, fim) { return pontos.slice(inicio, fim).join(""); };
  }

  /* Comprimento em caracteres Unicode (como o Python conta). */
  var RE_PAR = /[\uD800-\uDBFF][\uDC00-\uDFFF]/g;
  function tamanhoCp(texto) {
    if (!/[\uD800-\uDFFF]/.test(texto)) return texto.length;
    var pares = texto.match(RE_PAR);
    return texto.length - (pares ? pares.length : 0);
  }
  /* Indice (UTF-16) do caractere Unicode de numero `cp` dentro de `texto`. */
  function cpParaIndice(texto, cp) {
    if (!/[\uD800-\uDFFF]/.test(texto)) return Math.min(cp, texto.length);
    var indice = 0;
    while (cp > 0 && indice < texto.length) {
      var codigo = texto.charCodeAt(indice);
      indice += (codigo >= 0xD800 && codigo <= 0xDBFF && indice + 1 < texto.length) ? 2 : 1;
      cp--;
    }
    return indice;
  }

  /* Escreve `texto` em `destino` com trechos marcados: [inicio, fim, criarNo].

     `base` = { p: pagina, o: onde o texto deste bloco comeca no texto da
     pagina }. Cada pedaco de texto criado guarda em `_lum` a pagina e o
     deslocamento em que comeca: e o que permite pintar um grifo vindo do
     computador e saber onde, no livro, fica o que foi selecionado aqui. */
  function escrever(destino, texto, marcas, base) {
    function anotar(no, inicio) {
      if (base && no) no._lum = { p: base.p, o: base.o + inicio };
      return no;
    }
    if (!marcas || !marcas.length) { destino.appendChild(anotar(document.createTextNode(texto), 0)); return; }
    var fatia = fatiador(texto), posicao = 0;
    marcas.sort(function (a, b) { return a[0] - b[0]; });
    marcas.forEach(function (marca) {
      var inicio = marca[0], fim = marca[1];
      if (inicio < posicao || fim <= inicio) return;          // sobreposta: ignora
      if (inicio > posicao) destino.appendChild(anotar(document.createTextNode(fatia(posicao, inicio)), posicao));
      var trecho = fatia(inicio, fim);
      if (trecho) {
        var no = marca[2](trecho);
        anotar(no.firstChild, inicio);
        destino.appendChild(no);
      }
      posicao = fim;
    });
    var resto = fatia(posicao);
    if (resto) destino.appendChild(anotar(document.createTextNode(resto), posicao));
  }

  function marcasDeTexto(bloco) {
    var marcas = [];
    (bloco.mono || []).forEach(function (faixa) {
      marcas.push([faixa[0], faixa[1], function (trecho) { return criar("code", "mono", trecho); }]);
    });
    (bloco.notas || []).forEach(function (faixa) {
      marcas.push([faixa[0], faixa[1], function (trecho) {
        var chamada = criar("sup", "nota-ref", trecho);
        chamada.setAttribute("role", "button");
        chamada.setAttribute("tabindex", "0");
        chamada.setAttribute("aria-label", "Nota " + trecho);
        chamada.setAttribute("data-nota", faixa[2]);
        return chamada;
      }]);
    });
    return marcas;
  }

  var RE_MARCADOR = /^\s*((?:[•‣◦⁃∙·▪●○■□\-*–—])|(?:\(?\d{1,3}[.)])|(?:\(?[a-zA-Z][.)]))\s+([\s\S]*)$/;

  function montarLista(bloco, base) {
    var lista = criar("div", "lista");
    var inicioDaLinha = 0;                 // em caracteres Unicode, dentro do bloco
    String(bloco.x).split("\n").forEach(function (linha) {
      var comeco = inicioDaLinha;
      inicioDaLinha += tamanhoCp(linha) + 1;
      if (!linha.trim()) return;
      var achado = RE_MARCADOR.exec(linha);
      var item = criar("div", "item");
      var marcador = achado ? achado[1] : "";
      if (marcador === "-" || marcador === "*" || marcador === "–" || marcador === "—") marcador = "•";
      item.appendChild(criar("span", "marcador", marcador));
      var texto = achado ? achado[2] : linha.trim();
      var corpo = criar("span", "corpo", texto);
      if (base && corpo.firstChild) {
        // O marcador e redesenhado; o corpo guarda onde comeca no livro.
        var antes = achado ? linha.length - texto.length : linha.indexOf(texto);
        corpo.firstChild._lum = { p: base.p, o: base.o + comeco + tamanhoCp(linha.slice(0, antes)) };
      }
      item.appendChild(corpo);
      lista.appendChild(item);
    });
    return lista;
  }

  function montarCodigo(bloco, base) {
    var caixa = criar("figure", "codigo");
    if (bloco.lingua) caixa.appendChild(criar("div", "lingua", bloco.lingua));
    var pre = criar("pre");
    var marcas = (bloco.cores || []).map(function (cor) {
      return [cor[0], cor[1], function (trecho) { return criar("span", "c-" + cor[2], trecho); }];
    });
    escrever(pre, bloco.x, marcas, base);
    caixa.appendChild(pre);
    return caixa;
  }

  function montarImagem(bloco) {
    var figura = criar("figure", "figura");
    var imagem = new Image();
    imagem.alt = "";
    imagem.decoding = "async";
    imagem.loading = "lazy";
    imagem.draggable = false;
    // Largura e altura declaradas: o navegador reserva o espaco antes de a
    // imagem chegar e o texto abaixo nao pula.
    if (bloco.w && bloco.h) { imagem.width = bloco.w; imagem.height = bloco.h; }
    if (bloco.rec) {
      figura.classList.add("recorte");
      if (bloco.corpos > 0) {
        // Acompanha o tamanho da letra escolhido, como o texto que substitui.
        imagem.style.height = "calc(var(--tam) * " + (bloco.corpos * 1.05).toFixed(2) + ")";
        imagem.style.width = "auto";
      }
    } else if (!L.imagem && bloco.w && bloco.h) {
      // Nunca mais alta que a tela: figura de pagina inteira nao pode exigir
      // tres telas de rolagem as cegas (toque para ver em tamanho real).
      imagem.style.width = "min(100%, " + bloco.w + "px, calc(82vh * " +
                           (bloco.w / bloco.h).toFixed(4) + "))";
    }
    var tentou = false;
    imagem.addEventListener("error", function () {
      if (tentou) return;
      tentou = true;                       // uma nova tentativa: Wi-Fi oscila
      setTimeout(function () { imagem.src = bloco.u + (bloco.u.indexOf("?") < 0 ? "?" : "&") + "r=1"; }, 1200);
    });
    imagem.src = bloco.u;
    figura.appendChild(imagem);
    return figura;
  }

  function montarBloco(bloco, n) {
    var no;
    var base = typeof bloco.o === "number" ? { p: n, o: bloco.o } : null;
    switch (bloco.t) {
      case "imagem": return montarImagem(bloco);
      case "codigo": return montarCodigo(bloco, base);
      case "lista": return montarLista(bloco, base);
      case "titulo": no = criar(bloco.n === 1 ? "h2" : bloco.n === 2 ? "h3" : "h4"); break;
      case "citacao": no = criar("blockquote"); break;
      case "nota": no = criar("p", "nota"); break;
      case "legenda": no = criar("p", "legenda"); break;
      case "aviso": no = criar("p", "aviso"); break;
      case "destaque": no = criar("p", "destaque"); break;
      default: no = criar("p");
    }
    if (!bloco.x) return null;
    escrever(no, bloco.x, marcasDeTexto(bloco), base);
    if (bloco.cont) no.classList.add("cont");
    if (bloco.hifen) no.setAttribute("data-hifen", "1");
    return no;
  }

  /* A hifenizacao do navegador depende do idioma declarado. */
  function detectarIdioma(amostra) {
    L.idioma = true;
    var texto = " " + amostra.toLowerCase() + " ";
    function contar(palavras) {
      return palavras.reduce(function (soma, palavra) { return soma + texto.split(" " + palavra + " ").length - 1; }, 0);
    }
    var pt = contar(["de", "que", "não", "uma", "para", "com", "os", "em", "é"]);
    var en = contar(["the", "and", "of", "to", "is", "in", "that", "with", "for"]);
    var es = contar(["el", "los", "las", "una", "por", "con", "del", "y", "es"]);
    var idioma = "pt-BR";
    if (en > pt && en >= es) idioma = "en";
    else if (es > pt && es > en) idioma = "es";
    $("livro").lang = idioma;
  }

  // ------------------------------------------------------- posicao e barras
  function paginaNaLinha(linha) {
    var inicio = 0, fim = L.total - 1;
    while (inicio < fim) {
      var meio = (inicio + fim + 1) >> 1;
      if (L.secoes[meio].getBoundingClientRect().top <= linha) inicio = meio;
      else fim = meio - 1;
    }
    return inicio;
  }

  function atualizarPosicao(rolou) {
    if (!L.ativo || L.posicionando) return;
    var linha = topoDeLeitura() + 18;
    var pagina = paginaNaLinha(linha);
    // No fim do livro a ultima pagina pode nunca chegar ao topo da tela.
    var raiz = document.documentElement;
    if (window.scrollY + window.innerHeight >= raiz.scrollHeight - 4 && window.scrollY > 0) {
      pagina = L.total - 1;
    }
    var caixa = L.secoes[pagina].getBoundingClientRect();
    L.fracao = caixa.height > 0 ? limitar((topoDeLeitura() - caixa.top) / caixa.height, 0, 1) : 0;
    if (pagina !== L.pagina) {
      L.pagina = pagina;
      atualizarIndicadores();
      clearTimeout(L.timerSalvar);
      L.timerSalvar = setTimeout(function () { salvarPosicao(false); }, 1500);
    }
    if (L.semObservador) { for (var d = 0; d <= 2; d++) { querer(pagina + d); querer(pagina - d); } }
    lembrarLocal();
    if (rolou && !document.body.classList.contains("imerso") && !painelAberto && !L.arrastando &&
        Math.abs(window.scrollY - L.yBarras) > 48) {
      definirImerso(true);
    }
  }

  /* O livro baixado abre, sem o computador, na ultima pagina que ELE soube. */
  function lembrarNoBaixado(id, pagina) {
    var item = F.indice[id];
    if (item && item.pagina !== pagina) { item.pagina = pagina; gravarIndice(); }
  }

  var timerLocal = 0;
  function lembrarLocal() {
    if (timerLocal) return;
    timerLocal = setTimeout(function () {
      timerLocal = 0;
      if (!L.ativo || L.posicionando) return;
      var guardadas = lerGuardado(CHAVE_POSICOES);
      guardadas[L.id] = { p: L.pagina, f: Math.round(L.fracao * 10000) / 10000, t: Date.now() };
      // Teto: livros abertos ha muito tempo saem primeiro.
      var ids = Object.keys(guardadas);
      if (ids.length > 200) {
        ids.sort(function (a, b) { return (guardadas[a].t || 0) - (guardadas[b].t || 0); });
        ids.slice(0, ids.length - 200).forEach(function (id) { delete guardadas[id]; });
      }
      guardar(CHAVE_POSICOES, guardadas);
      // Sem o computador: a pagina fica na fila para ele saber depois.
      if (F.fora && baixado(L.id)) {
        var naFila = posicaoNaFila(L.id);
        if (naFila ? naFila.d.pagina !== L.pagina
                   : L.pagina !== L.remoto && L.pagina !== L.parada) guardarPosicaoFora(L.id, L.pagina, 0);
      }
    }, 600);
  }

  function capituloDa(pagina) {
    var sumario = (L.meta && L.meta.sumario) || [], atual = -1;
    for (var i = 0; i < sumario.length; i++) {
      if (sumario[i].p <= pagina) atual = i; else break;
    }
    return atual;
  }

  function atualizarIndicadores() {
    if (!L.ativo) return;
    var pagina = L.pagina, total = L.total;
    var fracao = total > 1 ? (pagina + 1) / total : 1;
    var porcento = Math.round(fracao * 100);
    var rotulo = "página " + numero(pagina + 1) + " de " + numero(total);
    $("btn-ir").textContent = rotulo.charAt(0).toUpperCase() + rotulo.slice(1);
    $("restante").textContent = porcento + "%";
    var indicador = $("indicador");
    indicador.textContent = "";
    indicador.appendChild(criar("span", null, rotulo + " · " + porcento + "%"));
    $("fio").style.width = (fracao * 100).toFixed(2) + "%";
    var deslizador = $("deslizador");
    if (!L.arrastando) {
      deslizador.value = String(pagina + 1);
      pintarDeslizador();
    }
    var indice = capituloDa(pagina);
    $("leitor-capitulo").textContent = indice >= 0 ? L.meta.sumario[indice].t : "";
    refletirMarcador();
    refletirNota();
    // Os achados da busca somem quando a leitura segue adiante.
    if (B.marcada != null && Math.abs(pagina - B.marcada) > 1) limparAchados();
  }

  function pintarDeslizador() {
    var deslizador = $("deslizador");
    var maximo = Number(deslizador.max) || 1;
    var feito = maximo > 1 ? (Number(deslizador.value) - 1) / (maximo - 1) : 1;
    deslizador.style.setProperty("--feito", (feito * 100).toFixed(2) + "%");
    return feito;
  }

  function definirImerso(imerso) {
    document.body.classList.toggle("imerso", imerso);
    L.yBarras = window.scrollY;
    pintarBarraDoSistema();
  }

  function irParaPagina(pagina) {
    if (!L.ativo) return;
    pagina = limitar(pagina | 0, 0, L.total - 1);
    L.posicionando = false;
    L.pagina = pagina;
    L.fracao = 0;
    L.pilha = [];
    window.scrollTo(0, topoAbsoluto(L.secoes[pagina]) - topoDeLeitura());
    L.yBarras = window.scrollY;
    for (var d = 0; d <= 2; d++) { querer(pagina + d); querer(pagina - d); }
    acertarFolha();
    atualizarIndicadores();
    lembrarLocal();
    clearTimeout(L.timerSalvar);
    L.timerSalvar = setTimeout(function () { salvarPosicao(false); }, 1500);
  }

  /* Grava no computador a pagina em que a leitura esta -- e o que o Lumina
     do computador abre da proxima vez. `final`: a pagina esta sendo fechada,
     entao vai por sendBeacon, que sobrevive ao fechamento da aba. */
  function salvarPosicao(final) {
    if (!L.ativo || L.posicionando) return;
    // Quem so olhou o celular nao leu: enquanto a pagina e a mesma em que ele
    // estava parado, a do computador continua valendo.
    if (L.parada !== L.pagina) L.parada = null;
    var pagina = L.parada === null ? L.pagina : L.remoto, segundos = L.segundos, id = L.id;
    if (pagina === L.remoto && segundos < (final ? 5 : 60)) return;
    var endereco = "/api/livro/" + encodeURIComponent(L.id) + "/posicao";
    var corpo = JSON.stringify({ pagina: pagina, segundos: segundos, base: L.remoto });
    L.segundos = 0;
    if (F.fora && baixado(id)) {
      // Sem o computador: fica na fila e vai quando ele voltar.
      guardarPosicaoFora(id, pagina, segundos);
      L.remoto = pagina;
      return;
    }
    if (final && navigator.sendBeacon) {
      try { if (navigator.sendBeacon(endereco, corpo)) { L.remoto = pagina; lembrarNoBaixado(id, pagina); return; } } catch (erro) { /* cai no fetch */ }
    }
    var sessao = L.sessao;
    api(endereco, { method: "POST", body: corpo, keepalive: true,
                    headers: { "Content-Type": "application/json" } })
      .then(function (dados) {
        lembrarNoBaixado(id, dados.pagina);
        if (sessao !== L.sessao) return;
        if (dados.pagina !== pagina) L.parada = L.pagina;    // andou no computador; aqui nao
        L.remoto = dados.pagina;
      })
      .catch(function (erro) {
        if (!erro.status && baixado(id)) {
          guardarPosicaoFora(id, pagina, segundos);          // livro baixado: vai depois
          if (sessao === L.sessao) L.remoto = pagina;
        } else if (sessao === L.sessao) {
          L.segundos += segundos;                            // tenta na proxima virada
        }
      });
  }

  /* De volta ao aplicativo: se a leitura andou no computador, oferece ir. */
  function conferirPosicaoRemota() {
    if (!L.ativo || L.posicionando) return;
    var sessao = L.sessao;
    api("/api/livro/" + encodeURIComponent(L.id) + "/posicao").then(function (dados) {
      if (sessao !== L.sessao || dados.pagina === L.remoto || dados.pagina === L.pagina) return;
      if (L.pagina === L.remoto || L.pagina === L.parada) L.parada = L.pagina;
      L.remoto = dados.pagina;
      avisar("No computador a leitura está na página " + numero(dados.pagina + 1) + ".",
             { rotulo: "Ir para lá", acao: function () { irParaPagina(dados.pagina); }, duracao: 9000 });
    }).catch(function () { /* sem rede agora: nada a oferecer */ });
  }

  // ====================================================== PEDACOS DE TEXTO
  /* Os pedacos de texto (nos de texto com `_lum`) da pagina `n`, na ordem do
     livro. O comeco da pagina pode ter sido emendado ao ultimo paragrafo da
     pagina anterior (emendar): por isso a busca olha la tambem. */
  function pecasDaPagina(n) {
    var pecas = [];
    function colher(raiz) {
      if (!raiz) return;
      var andador = document.createTreeWalker(raiz, NodeFilter.SHOW_TEXT, null, false), no;
      while ((no = andador.nextNode())) if (no._lum && no._lum.p === n) pecas.push(no);
    }
    if (n > 0 && L.secoes[n - 1]) colher(L.secoes[n - 1].lastElementChild);
    colher(L.secoes[n]);
    return pecas;
  }

  /* Envolve o trecho [a, b) do texto da pagina `n` com o no devolvido por
     `fabricar` (um por pedaco de texto atingido). Devolve os envoltorios. */
  function embrulhar(n, a, b, fabricar) {
    var feitos = [];
    pecasDaPagina(n).forEach(function (no) {
      var texto = no.nodeValue, comeco = no._lum.o, tamanho = tamanhoCp(texto);
      var inicio = Math.max(a, comeco) - comeco, fim = Math.min(b, comeco + tamanho) - comeco;
      if (fim <= inicio) return;
      var corteInicio = cpParaIndice(texto, inicio), corteFim = cpParaIndice(texto, fim);
      var meio = no;
      if (corteFim < texto.length) no.splitText(corteFim)._lum = { p: n, o: comeco + fim };
      if (corteInicio > 0) {
        meio = no.splitText(corteInicio);
        meio._lum = { p: n, o: comeco + inicio };
      }
      var envoltorio = fabricar();
      meio.parentNode.insertBefore(envoltorio, meio);
      envoltorio.appendChild(meio);
      feitos.push(envoltorio);
    });
    return feitos;
  }

  /* Junta um pedaco de texto aos vizinhos que eram o mesmo pedaco antes de
     um `embrulhar` (mesma pagina, deslocamentos seguidos). */
  function fundir(no) {
    if (!no || no.nodeType !== 3 || !no._lum || !no.parentNode) return no;
    function segue(primeiro, segundo) {
      return primeiro && segundo && primeiro.nodeType === 3 && segundo.nodeType === 3 &&
             primeiro._lum && segundo._lum && primeiro._lum.p === segundo._lum.p &&
             primeiro._lum.o + tamanhoCp(primeiro.nodeValue) === segundo._lum.o;
    }
    var antes = no.previousSibling;
    if (segue(antes, no)) {
      antes.nodeValue += no.nodeValue;
      no.parentNode.removeChild(no);
      no = antes;
    }
    var depois = no.nextSibling;
    if (segue(no, depois)) {
      no.nodeValue += depois.nodeValue;
      depois.parentNode.removeChild(depois);
    }
    return no;
  }

  function desembrulhar(envoltorio) {
    var pai = envoltorio.parentNode;
    if (!pai) return;
    var primeiro = envoltorio.firstChild, ultimo = envoltorio.lastChild;
    while (envoltorio.firstChild) pai.insertBefore(envoltorio.firstChild, envoltorio);
    pai.removeChild(envoltorio);
    fundir(primeiro);
    if (ultimo !== primeiro) fundir(ultimo);
  }

  /* O texto da pagina entre dois deslocamentos (so o que esta na tela). */
  function textoDaFaixa(n, a, b) {
    var saida = "";
    pecasDaPagina(n).forEach(function (no) {
      var texto = no.nodeValue, comeco = no._lum.o, tamanho = tamanhoCp(texto);
      var inicio = Math.max(a, comeco) - comeco, fim = Math.min(b, comeco + tamanho) - comeco;
      if (fim > inicio) saida += texto.slice(cpParaIndice(texto, inicio), cpParaIndice(texto, fim));
    });
    return saida;
  }

  var dobras = {};
  function dobrarLetra(letra) {
    if (letra < "\u0080") return letra.toLowerCase();
    var dobrada = dobras[letra];
    if (dobrada === undefined) {
      dobrada = semAcento(letra);
      if (dobrada.length !== 1) dobrada = letra;      // sempre uma letra por letra
      dobras[letra] = dobrada;
    }
    return dobrada;
  }

  /* O texto da pagina numa linha so, com a posicao de cada letra no livro.
     `paraBusca`: sem acento, em minusculas e com um espaco entre as palavras
     (como o servidor busca). Sem isso: so as letras, sem espaco nenhum. */
  function textoMapeado(n, paraBusca) {
    var letras = [], posicoes = [], fimAnterior = -1, espaco = true;
    pecasDaPagina(n).forEach(function (no) {
      var texto = no.nodeValue, cp = no._lum.o;
      if (paraBusca && fimAnterior >= 0 && cp !== fimAnterior && !espaco) {
        letras.push(" "); posicoes.push(-1); espaco = true;     // outro bloco: outra palavra
      }
      for (var i = 0; i < texto.length; i++) {
        var letra = texto.charAt(i), codigo = texto.charCodeAt(i);
        var segundaMetade = codigo >= 0xDC00 && codigo <= 0xDFFF;   // par UTF-16: um caractere so
        var posicao = segundaMetade ? cp - 1 : cp;
        if (/\s/.test(letra)) {
          if (paraBusca && !espaco) { letras.push(" "); posicoes.push(posicao); espaco = true; }
        } else {
          letras.push(paraBusca ? dobrarLetra(letra) : letra);
          posicoes.push(posicao);
          espaco = false;
        }
        if (!segundaMetade) cp++;
      }
      fimAnterior = cp;
    });
    return { texto: letras.join(""), posicoes: posicoes };
  }

  /* Filho direto da pagina (o paragrafo, a lista, a figura) que contem `no`. */
  function blocoDe(no) {
    while (no && no.parentNode && !(no.parentNode.classList && no.parentNode.classList.contains("pagina"))) {
      no = no.parentNode;
    }
    return no && no.parentNode ? no : null;
  }

  // ============================================ MARCADORES, GRIFOS E NOTAS
  /* Sao os MESMOS do computador: vem do banco do Lumina e voltam para ele. */
  function enderecoDoLivro(resto) { return "/api/livro/" + encodeURIComponent(L.id) + resto; }
  function enviar(caminho, dados) {
    return api(caminho, { method: "POST", body: JSON.stringify(dados),
                          headers: { "Content-Type": "application/json" } });
  }

  function carregarMarcacoes() {
    if (!L.ativo) return;
    var sessao = L.sessao, id = L.id, endereco = enderecoDoLivro("/marcacoes");
    function doCelular(erro) {
      return lerJsonGuardado(endereco).then(function (dados) {
        if (!dados) throw erro;
        return dados;
      });
    }
    // Livro baixado com o computador fora de alcance -- ou com marcacoes
    // feitas aqui que ele ainda nao recebeu: vale o retrato do celular.
    var pedido = baixado(id) && (F.fora || temNaFila(id))
      ? doCelular(new ErroApi(SEM_CONEXAO, 0))
      : api(endereco).then(function (dados) {
          if (baixado(id)) guardarEstado(endereco, dados);
          return dados;
        }, function (erro) {
          if (erro.status || !baixado(id)) throw erro;
          return doCelular(erro);
        });
    pedido.then(function (dados) {
      if (sessao !== L.sessao) return;
      var assinatura = JSON.stringify(dados);
      if (assinatura === L.assinaturaMarcacoes) return;
      L.assinaturaMarcacoes = assinatura;
      L.marcadores = {};
      (dados.marcadores || []).forEach(function (marcador) { L.marcadores[marcador.p] = true; });
      var antigos = L.grifos, novos = {}, mexidas = {};
      (dados.grifos || []).forEach(function (grifo) { (novos[grifo.p] = novos[grifo.p] || []).push(grifo); });
      L.grifos = novos;
      L.notas = dados.notas || [];
      Object.keys(antigos).concat(Object.keys(novos)).forEach(function (p) { mexidas[p] = true; });
      // So repinta a pagina cujos grifos mudaram (no computador, por exemplo).
      Object.keys(mexidas).forEach(function (p) {
        if (JSON.stringify(antigos[p] || []) !== JSON.stringify(novos[p] || [])) pintarGrifos(Number(p));
      });
      refletirMarcador();
      refletirNota();
      if (painelAberto === "painel-sumario") desenharAba();
    }).catch(function () { /* sem rede agora: fica com o que ja tinha */ });
  }

  // ---------------------------------------------------------- marcadores
  function refletirMarcador() {
    var botao = $("btn-marcador");
    var marcada = !!(L.ativo && L.marcadores && L.marcadores[L.pagina]);
    botao.classList.toggle("ativo", marcada);
    botao.setAttribute("aria-pressed", marcada ? "true" : "false");
    botao.setAttribute("aria-label", marcada ? "Desmarcar esta página" : "Marcar esta página");
  }

  function definirMarcador(pagina, marcar, calado) {
    if (!L.ativo) return;
    var sessao = L.sessao, antes = !!L.marcadores[pagina];
    function aplicar(valor) {
      if (valor) L.marcadores[pagina] = true; else delete L.marcadores[pagina];
      refletirMarcador();
      if (painelAberto === "painel-sumario") desenharAba();
    }
    aplicar(marcar);                       // na hora; se o envio falhar, volta
    gravarMarcacao("marcador", { pagina: pagina, marcado: marcar }).then(function (dados) {
      if (sessao !== L.sessao) return;
      L.marcadores = {};
      (dados.marcadores || []).forEach(function (marcador) { L.marcadores[marcador.p] = true; });
      L.assinaturaMarcacoes = "";
      aplicar(marcar);
      if (calado) return;
      if (marcar) avisar("Página " + numero(pagina + 1) + " marcada.", { duracao: 1800 });
      else {
        avisar("Marcador da página " + numero(pagina + 1) + " removido.",
               { rotulo: "Desfazer", acao: function () { definirMarcador(pagina, true, true); }, duracao: 5000 });
      }
    }).catch(function (erro) {
      if (sessao !== L.sessao) return;
      aplicar(antes);
      avisar(erro.message);
    });
  }

  // -------------------------------------------------------------- grifos
  function marcasDeGrifo(n) {
    var achadas = [];
    [n > 0 && L.secoes[n - 1] ? L.secoes[n - 1].lastElementChild : null, L.secoes[n]].forEach(function (raiz) {
      if (!raiz) return;
      Array.prototype.forEach.call(raiz.querySelectorAll("mark.grifo"), function (marca) {
        if (marca._p === n) achadas.push(marca);
      });
    });
    return achadas;
  }

  /* Onde o grifo esta no texto desta pagina: [inicio, fim), ou null.

     O banco guarda a posicao e tambem o texto grifado. Se o texto que esta
     naquela posicao nao e o que foi grifado (o livro foi reprocessado de outro
     jeito desde entao), procura o trecho na pagina; nao achando, o grifo fica
     so na lista -- melhor do que pintar a frase errada. */
  function localizarGrifo(n, grifo) {
    var naPosicao = textoDaFaixa(n, grifo.a, grifo.b).replace(/\s+/g, "");
    var gravado = String(grifo.x || "").replace(/\s+/g, "");
    if (!gravado) return naPosicao ? [grifo.a, grifo.b] : null;
    if (naPosicao) {
      var onde = gravado.indexOf(naPosicao.slice(0, 12));
      if (onde >= 0 && onde <= 8) return [grifo.a, grifo.b];
    }
    var mapa = textoMapeado(n, false), chave = gravado.slice(0, 24);
    var melhor = -1, de = 0, achado;
    while ((achado = mapa.texto.indexOf(chave, de)) >= 0) {
      if (melhor < 0 || Math.abs(mapa.posicoes[achado] - grifo.a) < Math.abs(mapa.posicoes[melhor] - grifo.a)) {
        melhor = achado;
      }
      de = achado + 1;
    }
    if (melhor < 0) return null;
    return [mapa.posicoes[melhor], mapa.posicoes[melhor] + (grifo.b - grifo.a)];
  }

  function pintarGrifos(n) {
    if (!L.ativo || L.estado[n] !== 2) return;
    marcasDeGrifo(n).forEach(desembrulhar);
    (L.grifos[n] || []).forEach(function (grifo) {
      var faixa = localizarGrifo(n, grifo);
      if (!faixa) return;
      embrulhar(n, faixa[0], faixa[1], function () {
        var marca = criar("mark", "grifo g-" + grifo.cor);
        marca._p = n;
        marca.setAttribute("data-g", grifo.id);
        return marca;
      });
    });
  }

  /* Cria, recolore ou apaga um grifo; o servidor devolve os da pagina. */
  function mudarGrifo(pagina, pedido, depois) {
    if (!L.ativo) return;
    var sessao = L.sessao;
    pedido.pagina = pagina;
    gravarMarcacao("grifo", pedido).then(function (dados) {
      if (sessao !== L.sessao) return;
      if (dados.grifos && dados.grifos.length) L.grifos[pagina] = dados.grifos;
      else delete L.grifos[pagina];
      L.assinaturaMarcacoes = "";
      pintarGrifos(pagina);
      if (painelAberto === "painel-sumario") desenharAba();
      if (depois) depois();
    }).catch(function (erro) {
      if (sessao === L.sessao) avisar(erro.message);
    });
  }

  function apagarGrifo(grifo) {
    mudarGrifo(grifo.p, { id: grifo.id, apagar: true }, function () {
      avisar("Grifo apagado.", { rotulo: "Desfazer", duracao: 5000, acao: function () {
        mudarGrifo(grifo.p, { inicio: grifo.a, fim: grifo.b, cor: grifo.cor });
      } });
    });
  }

  function grifoPorId(id) {
    var achado = null;
    Object.keys(L.grifos || {}).forEach(function (p) {
      L.grifos[p].forEach(function (grifo) { if (String(grifo.id) === String(id)) achado = grifo; });
    });
    return achado;
  }

  // ---------------------------------------------------------------- notas
  /* A nota da pagina e a mesma do computador: uma por pagina. */
  function notaDa(pagina) {
    var achada = "";
    (L.notas || []).forEach(function (nota) { if (nota.p === pagina) achada = nota.x || ""; });
    return achada;
  }

  function refletirNota() {
    var botao = $("btn-nota");
    var anotada = !!(L.ativo && notaDa(L.pagina));
    botao.classList.toggle("ativo", anotada);
    botao.setAttribute("aria-pressed", anotada ? "true" : "false");
    botao.setAttribute("aria-label", anotada ? "Ver ou mudar a nota desta página"
                                             : "Escrever uma nota nesta página");
  }

  function escreverNota(pagina) {
    if (!L.ativo || L.posicionando) return;
    var atual = notaDa(pagina), campo = $("campo-nota");
    L.notaEm = pagina;
    $("rotulo-nota").textContent = "Nota da página " + numero(pagina + 1);
    // O que foi digitado e nao salvo (o painel fechou sem querer) volta.
    campo.value = L.rascunho && L.rascunho.p === pagina ? L.rascunho.x : atual;
    $("nota-apagar").hidden = !atual;
    $("nota-salvar").disabled = false;
    mostrarPainel("painel-escrever");
    if (!atual) setTimeout(function () { campo.focus(); }, 60);
  }

  /* Grava (ou apaga, com o texto vazio) a nota da pagina. `depois(ok)`. */
  function salvarNota(pagina, texto, calado, depois) {
    if (!L.ativo) return;
    var sessao = L.sessao, antes = notaDa(pagina);
    texto = String(texto || "").trim();
    if (texto === antes) { if (depois) depois(true); return; }
    gravarMarcacao("nota", { pagina: pagina, texto: texto, base: antes }).then(function (dados) {
      if (sessao !== L.sessao) return;
      L.notas = dados.notas || [];
      L.assinaturaMarcacoes = "";
      if (L.rascunho && L.rascunho.p === pagina) L.rascunho = null;
      refletirNota();
      if (painelAberto === "painel-sumario") desenharAba();
      if (depois) depois(true);
      if (calado) return;
      if (texto) avisar("Nota da página " + numero(pagina + 1) + " salva.", { duracao: 1800 });
      else {
        avisar("Nota da página " + numero(pagina + 1) + " apagada.",
               { rotulo: "Desfazer", acao: function () { salvarNota(pagina, antes, true); }, duracao: 5000 });
      }
    }).catch(function (erro) {
      if (sessao !== L.sessao) return;
      avisar(erro.message);
      if (depois) depois(false);
    });
  }

  // ------------------------------------------ selecao de texto e barra de cores
  var G = { faixas: null, grifo: null, timer: 0, timerSome: 0, segura: 0 };

  /* [{p, a, b}] -- o que esta selecionado, em posicoes do livro (uma faixa
     por pagina), ou null. */
  function faixasDaSelecao() {
    var selecao = window.getSelection ? window.getSelection() : null;
    if (!selecao || !selecao.rangeCount || selecao.isCollapsed) return null;
    var faixa = selecao.getRangeAt(0), raiz = faixa.commonAncestorContainer;
    if (raiz.nodeType === 3) raiz = raiz.parentNode;
    if (!raiz || !$("livro").contains(raiz)) return null;
    var porPagina = {}, andador = document.createTreeWalker(raiz, NodeFilter.SHOW_TEXT, null, false), no;
    while ((no = andador.nextNode())) {
      if (!no._lum || !faixa.intersectsNode(no)) continue;
      var texto = no.nodeValue;
      var inicio = no === faixa.startContainer ? faixa.startOffset : 0;
      var fim = no === faixa.endContainer ? faixa.endOffset : texto.length;
      if (fim <= inicio) continue;
      var a = no._lum.o + tamanhoCp(texto.slice(0, inicio)), b = no._lum.o + tamanhoCp(texto.slice(0, fim));
      var atual = porPagina[no._lum.p];
      if (!atual) porPagina[no._lum.p] = { p: no._lum.p, a: a, b: b };
      else { atual.a = Math.min(atual.a, a); atual.b = Math.max(atual.b, b); }
    }
    var faixas = Object.keys(porPagina).map(function (p) { return porPagina[p]; });
    return faixas.length ? faixas : null;
  }

  function mostrarBarraDeGrifo(grifo) {
    var barra = $("barra-grifo");
    clearTimeout(G.timerSome);
    $("grifo-rotulo").textContent = grifo ? "Cor" : "Grifar";
    $("grifo-apagar").hidden = !grifo;
    Array.prototype.forEach.call(barra.querySelectorAll(".cor"), function (botao) {
      var cor = botao.getAttribute("data-cor");
      botao.classList.toggle("atual", !!grifo && grifo.cor === cor);
      botao.setAttribute("aria-label", (grifo ? "Trocar a cor do grifo: " : "Grifar: ") + CORES_GRIFO[cor]);
    });
    barra.hidden = false;
  }

  function esconderBarraDeGrifo() {
    clearTimeout(G.timerSome);
    $("barra-grifo").hidden = true;
    Array.prototype.forEach.call(document.querySelectorAll("#livro mark.grifo.tocado"), function (marca) {
      marca.classList.remove("tocado");
    });
    G.faixas = null;
    G.grifo = null;
  }

  function conferirSelecao() {
    if (!L.ativo || L.imagem || painelAberto) return;
    var faixas = faixasDaSelecao();
    if (faixas) {
      if (G.grifo) esconderBarraDeGrifo();
      G.faixas = faixas;
      mostrarBarraDeGrifo(null);
    } else if (G.faixas && !G.grifo) {
      // A selecao some no instante em que o dedo toca a barra de cores: um
      // respiro antes de escondê-la deixa o toque chegar ao botao.
      clearTimeout(G.timerSome);
      G.timerSome = setTimeout(function () {
        if (Date.now() < G.segura) return;
        if (!faixasDaSelecao() && !G.grifo) esconderBarraDeGrifo();
      }, 450);
    }
  }

  function tocarNoGrifo(marca) {
    var grifo = grifoPorId(marca.getAttribute("data-g"));
    if (!grifo) return;
    esconderBarraDeGrifo();
    G.grifo = grifo;
    Array.prototype.forEach.call(document.querySelectorAll('#livro mark.grifo[data-g="' + grifo.id + '"]'),
      function (parte) { parte.classList.add("tocado"); });
    mostrarBarraDeGrifo(grifo);
  }

  function escolherCorDoGrifo(cor) {
    var grifo = G.grifo, faixas = G.faixas;
    esconderBarraDeGrifo();
    if (grifo) {
      if (grifo.cor !== cor) mudarGrifo(grifo.p, { id: grifo.id, cor: cor });
      return;
    }
    if (!faixas) return;
    try { window.getSelection().removeAllRanges(); } catch (erro) { /* sem selecao para limpar */ }
    faixas.forEach(function (faixa) {
      mudarGrifo(faixa.p, { inicio: faixa.a, fim: faixa.b, cor: cor });
    });
  }

  // ---------------------------------------------------- ir ate um trecho
  /* Vai para a pagina e, quando o texto dela chegar, ate o no devolvido por
     `localizar` (um grifo, um achado da busca). */
  function irParaAlvo(pagina, localizar) {
    irParaPagina(pagina);
    L.pendente = { p: pagina, localizar: localizar, ate: Date.now() + 20000 };
    resolverPendente();
  }

  function resolverPendente() {
    var pendente = L.pendente;
    if (!pendente || L.posicionando) return;
    if (Date.now() > pendente.ate) { L.pendente = null; return; }
    if (L.estado[pendente.p] !== 2) return;
    L.pendente = null;
    var no = pendente.localizar();
    if (no) mostrarTrecho(no);
  }

  function mostrarTrecho(no) {
    if (emFolhas()) {
      mostrarNaFolha(no);
    } else {
      var caixa = no.getBoundingClientRect();
      window.scrollTo(0, Math.max(0, window.scrollY + caixa.top - Math.round(window.innerHeight * 0.3)));
      L.yBarras = window.scrollY;
    }
    var bloco = blocoDe(no);
    if (bloco) {
      bloco.classList.remove("destino");
      void bloco.offsetWidth;                // recomeca a animacao
      bloco.classList.add("destino");
    }
    atualizarPosicao(false);
  }

  // ============================================================== BUSCA
  var B = { termo: "", resultados: [], proxima: null, vez: 0, buscando: false, marcada: null,
            teto: MAX_ACHADOS, erro: "" };

  function buscarNoLivro(termo) {
    if (!L.ativo) return;
    termo = String(termo || "").replace(/\s+/g, " ").trim();
    if (termo === B.termo && (B.resultados.length || B.buscando)) return;
    B.vez++;
    B.termo = termo; B.resultados = []; B.proxima = null; B.erro = ""; B.teto = MAX_ACHADOS;
    B.buscando = termo.length >= 2;
    limparAchados();
    desenharResultadosDaBusca();
    if (B.buscando) pedirLoteDaBusca(B.vez, 0);
  }

  /* O servidor responde em lotes (para nao ficar preso num livro enorme):
     cada resposta diz de que pagina continuar. */
  function pedirLoteDaBusca(vez, de) {
    var sessao = L.sessao;
    B.buscando = true;
    B.erro = "";
    api(enderecoDoLivro("/busca?q=" + encodeURIComponent(B.termo) + "&de=" + de)).then(function (dados) {
      if (vez !== B.vez || sessao !== L.sessao) return;
      var novos = dados.resultados || [];
      var primeiro = B.resultados.length;
      B.resultados = B.resultados.concat(novos);
      B.proxima = dados.proxima == null ? null : dados.proxima;
      B.paginas = dados.paginas;
      acrescentarResultados(novos, primeiro);
      if (B.proxima != null && B.resultados.length < B.teto) pedirLoteDaBusca(vez, B.proxima);
      else B.buscando = false;
      estadoDaBusca();
    }).catch(function (erro) {
      if (vez !== B.vez || sessao !== L.sessao) return;
      B.buscando = false;
      B.erro = erro.message;
      estadoDaBusca();
    });
    estadoDaBusca();
  }

  function acrescentarResultados(resultados, primeiro) {
    var lote = document.createDocumentFragment();
    resultados.forEach(function (resultado, indice) {
      var botao = criar("button");
      botao.type = "button";
      botao.setAttribute("data-r", primeiro + indice);
      var capitulo = capituloDa(resultado.p);
      botao.appendChild(criar("span", "onde", "Página " + numero(resultado.p + 1) +
                              (capitulo >= 0 ? " · " + L.meta.sumario[capitulo].t : "")));
      var trecho = criar("span", "trecho");
      trecho.appendChild(document.createTextNode(resultado.a));
      trecho.appendChild(criar("b", null, resultado.x));
      trecho.appendChild(document.createTextNode(resultado.d));
      botao.appendChild(trecho);
      lote.appendChild(botao);
    });
    $("lista-busca").insertBefore(lote, $("busca-mais"));
  }

  function desenharResultadosDaBusca() {
    var lista = $("lista-busca");
    lista.textContent = "";
    var mais = criar("button", "mais");
    mais.type = "button";
    mais.id = "busca-mais";
    mais.hidden = true;
    lista.appendChild(mais);
    acrescentarResultados(B.resultados, 0);
    estadoDaBusca();
  }

  function estadoDaBusca() {
    var quantos = B.resultados.length, texto = "";
    var contagem = quantos === 1 ? "1 resultado" : numero(quantos) + " resultados";
    var lista = $("lista-busca"), mais = $("busca-mais");
    var dica = lista.querySelector(".vazio");
    if (dica) dica.remove();
    if (B.termo.length < 2) {
      lista.insertBefore(criar("p", "vazio", "Digite uma palavra ou uma frase. A busca percorre o livro " +
                               "inteiro e não diferencia acentos nem maiúsculas."), mais);
    } else if (B.buscando) {
      texto = "Buscando…" + (B.proxima != null && B.paginas ? " página " + numero(B.proxima + 1) + " de " +
              numero(B.paginas) : "") + (quantos ? " · " + contagem : "");
    } else if (B.erro) {
      texto = B.erro;
    } else if (!quantos) {
      lista.insertBefore(criar("p", "vazio", "Nada encontrado para “" + B.termo + "”."), mais);
    } else {
      texto = contagem + (B.proxima != null ? " até a página " + numero(B.proxima) : "");
    }
    $("busca-estado").textContent = texto;
    var falta = !B.buscando && B.termo.length >= 2 && (B.erro || B.proxima != null);
    mais.hidden = !falta;
    if (falta) mais.textContent = B.erro ? "Tentar de novo" : "Buscar no resto do livro";
  }

  function continuarBusca() {
    if (B.buscando || B.termo.length < 2) return;
    if (!B.erro) B.teto = B.resultados.length + MAX_ACHADOS;
    pedirLoteDaBusca(B.vez, B.proxima == null ? 0 : B.proxima);
  }

  function limparAchados() {
    B.marcada = null;
    Array.prototype.forEach.call(document.querySelectorAll("#livro mark.achado"), desembrulhar);
  }

  /* Pinta as ocorrencias do termo na pagina; devolve uma lista de marcas
     por ocorrencia (ela pode atravessar mais de um pedaco de texto). */
  function marcarAchados(n, termo) {
    limparAchados();
    var alvo = semAcento(termo).replace(/\s+/g, " ").trim();
    if (!alvo || L.estado[n] !== 2) return [];
    var mapa = textoMapeado(n, true), faixas = [], de = 0, onde;
    while ((onde = mapa.texto.indexOf(alvo, de)) >= 0 && faixas.length < 60) {
      var a = mapa.posicoes[onde], ultimo = mapa.posicoes[onde + alvo.length - 1];
      if (a >= 0 && ultimo >= a) faixas.push([a, ultimo + 1]);
      de = onde + alvo.length;
    }
    var grupos = [];
    faixas.forEach(function (faixa) {
      var marcas = embrulhar(n, faixa[0], faixa[1], function () { return criar("mark", "achado"); });
      if (marcas.length) grupos.push(marcas);
    });
    B.marcada = n;
    return grupos;
  }

  function irParaAchado(resultado) {
    var termo = B.termo;
    irParaAlvo(resultado.p, function () {
      var grupos = marcarAchados(resultado.p, termo);
      if (!grupos.length) return null;       // o trecho nao esta no texto recomposto: fica no alto da pagina
      var grupo = grupos[Math.min(resultado.i, grupos.length - 1)];
      grupo.forEach(function (marca) { marca.classList.add("atual"); });
      return grupo[0];
    });
  }

  // ================================================== LEITURA EM PAGINAS
  /* O texto continua sendo uma coluna unica (o carregamento sob demanda, a
     posicao e os saltos funcionam igual). O que muda: o dedo nao rola; cada
     toque ou deslize leva a tela para a "folha" seguinte, que comeca
     exatamente na primeira linha que nao coube na anterior. Duas mascaras da
     cor do papel cobrem o que sobraria cortado no alto e no pe. */
  function emFolhas() { return !!(L && L.ativo) && prefs.modo === "folhas"; }

  /* Onde (na janela) a folha tem de acabar: acima do indicador de pagina. */
  function limiteDaFolha() {
    if (!L.peDaFolha) {
      var mascara = $("mascara-base");
      mascara.style.height = "";             // volta a altura do CSS (com a area segura)
      L.peDaFolha = mascara.offsetHeight || 40;
    }
    return window.innerHeight - L.peDaFolha;
  }

  /* As linhas (e figuras) que a horizontal `y` da janela atravessa.

     Cada linha entra com a caixa DA LINHA (a altura da entrelinha), e nao a
     da letra: e nas divisas entre essas caixas que se pode cortar sem tirar
     pedaco de letra nenhuma, com qualquer fonte e entrelinha. */
  function linhasCortadasEm(y) {
    var cortadas = [], faixa = document.createRange();
    function testar(caixa, entrelinha) {
      if (!(caixa.height > 0)) return;
      var alto = caixa.top, baixo = caixa.bottom;
      if (entrelinha > 0) {
        alto = caixa.top - (entrelinha - caixa.height) / 2;
        baixo = alto + entrelinha;
      }
      if (alto < y - 1 && baixo > y + 1) cortadas.push({ top: alto, bottom: baixo });
    }
    var centro = paginaNaLinha(y);
    for (var n = Math.max(0, centro - 1); n <= Math.min(L.total - 1, centro + 1); n++) {
      if (L.estado[n] !== 2) continue;
      for (var bloco = L.secoes[n].firstElementChild; bloco; bloco = bloco.nextElementSibling) {
        var caixa = bloco.getBoundingClientRect();
        if (caixa.bottom <= y - 2) continue;
        if (caixa.top >= y + 2) break;
        var figuras = bloco.querySelectorAll("img");
        for (var f = 0; f < figuras.length; f++) testar(figuras[f].getBoundingClientRect(), 0);
        var andador = document.createTreeWalker(bloco, NodeFilter.SHOW_TEXT, null, false), no;
        var ultimoPai = null, entrelinha = 0;
        while ((no = andador.nextNode())) {
          if (!/\S/.test(no.nodeValue)) continue;
          if (no.parentNode !== ultimoPai) {
            ultimoPai = no.parentNode;
            entrelinha = parseFloat(getComputedStyle(ultimoPai).lineHeight) || 0;
          }
          faixa.selectNodeContents(no);
          var caixas = faixa.getClientRects();
          for (var i = 0; i < caixas.length; i++) testar(caixas[i], entrelinha);
        }
      }
    }
    return cortadas;
  }

  /* Onde (na janela) a folha atual acaba sem cortar linha nem figura. */
  function fimDaFolha() {
    var topo = topoDeLeitura(), limite = limiteDaFolha(), y = limite;
    for (var volta = 0; volta < 8; volta++) {
      var cortadas = linhasCortadasEm(y);
      if (!cortadas.length) break;
      var menor = y;
      cortadas.forEach(function (caixa) { if (caixa.top < menor) menor = caixa.top; });
      y = Math.floor(menor);
    }
    // Uma coisa so, mais alta que a folha inteira (figura enorme): corta assim mesmo.
    return y > topo + 60 ? y : limite;
  }

  /* Ajusta a mascara de baixo ao fim da folha que esta na tela. */
  function acertarFolha() {
    if (!emFolhas() || L.posicionando) return;
    var fim = fimDaFolha();
    $("mascara-base").style.height = Math.max(L.peDaFolha, window.innerHeight - fim) + "px";
  }

  /* Depois de um salto (sumario, busca, letra maior): se o alto da tela caiu
     no meio de uma linha, sobe ate o comeco dela. */
  function alinharFolha() {
    if (!emFolhas() || L.posicionando) return;
    var topo = topoDeLeitura();
    for (var volta = 0; volta < 4; volta++) {
      var cortadas = linhasCortadasEm(topo);
      if (!cortadas.length) break;
      var menor = topo;
      cortadas.forEach(function (caixa) { if (caixa.top < menor) menor = caixa.top; });
      if (topo - menor < 1) break;
      window.scrollBy(0, Math.floor(menor - topo));
    }
    L.yBarras = window.scrollY;
    acertarFolha();
  }

  function virarFolha(sentido) {
    if (!emFolhas() || L.posicionando) return;
    var topo = topoDeLeitura(), antes = window.scrollY, destino;
    if (sentido > 0) {
      var fim = fimDaFolha();
      if (L.secoes[L.total - 1].getBoundingClientRect().bottom <= fim + 1) {
        avisar("Você chegou ao fim do livro.", { duracao: 2000 });
        return;
      }
      L.pilha.push(antes);
      if (L.pilha.length > 80) L.pilha.shift();
      destino = antes + (fim - topo);
    } else {
      if (antes <= 0) return;
      destino = L.pilha.length ? L.pilha.pop() : null;
      if (destino == null || destino >= antes) {
        // Sem a folha anterior na memoria (chegou aqui por um salto): uma
        // folha para tras, comecando em linha inteira.
        L.pilha = [];
        var y = topo - (limiteDaFolha() - topo);
        for (var volta = 0; volta < 8; volta++) {
          var cortadas = linhasCortadasEm(y);
          if (!cortadas.length) break;
          var maior = y;
          cortadas.forEach(function (caixa) { if (caixa.bottom > maior) maior = caixa.bottom; });
          y = Math.ceil(maior);
        }
        destino = antes + Math.min(-1, y - topo);
      }
    }
    window.scrollTo(0, Math.max(0, destino));
    L.yBarras = window.scrollY;
    acertarFolha();
    var livro = $("livro");
    livro.classList.remove("virando");
    void livro.offsetWidth;                  // recomeca a animacao
    livro.classList.add("virando");
    if (!document.body.classList.contains("imerso")) definirImerso(true);
    atualizarPosicao(false);
  }

  /* Leva para a tela a folha em que `no` aparece. */
  function mostrarNaFolha(no) {
    var topo = topoDeLeitura(), caixa = no.getBoundingClientRect();
    if (caixa.top >= topo - 2 && caixa.top < fimDaFolha() - 8) { acertarFolha(); return; }
    L.pilha = [];
    var bloco = blocoDe(no) || no;
    window.scrollTo(0, Math.max(0, window.scrollY + bloco.getBoundingClientRect().top - topo));
    for (var volta = 0; volta < 60; volta++) {
      var fim = fimDaFolha();
      if (no.getBoundingClientRect().top < fim - 8) break;
      window.scrollTo(0, window.scrollY + (fim - topo));
    }
    alinharFolha();
  }

  /* Toque nas laterais da tela vira a folha. Devolve true se o toque foi usado. */
  function tocarNaFolha(evento) {
    if (!emFolhas()) return false;
    var x = evento.clientX, largura = window.innerWidth;
    if (x < largura * 0.28) { virarFolha(-1); return true; }
    if (x > largura * 0.72) { virarFolha(1); return true; }
    return false;
  }

  // ============================================================== OUVIR
  /* Leitura em voz alta com a voz do proprio celular (speechSynthesis):
     funciona sem internet e sem instalar nada. Le paragrafo por paragrafo,
     destacando o que esta sendo lido, e segue pelas paginas seguintes. */
  var temVoz = "speechSynthesis" in window && typeof window.SpeechSynthesisUtterance === "function";
  var N = { ativa: false, pausada: false, bloco: null, partes: [], indice: 0, vez: 0, fala: null, espera: 0 };

  function legivel(no) {
    if (!no || no.nodeType !== 1 || no.tagName === "FIGURE") return false;     // figura e codigo nao se leem
    if (no.classList.contains("aviso") || no.classList.contains("nota")) return false;
    return /\S/.test(no.textContent);
  }

  function textoFalado(bloco) {
    var partes = [];
    if (bloco.classList.contains("lista")) {
      Array.prototype.forEach.call(bloco.querySelectorAll(".corpo"), function (corpo) {
        partes.push(corpo.textContent.replace(/[.;,]?\s*$/, ". "));
      });
    } else {
      var andador = document.createTreeWalker(bloco, NodeFilter.SHOW_TEXT, null, false), no;
      while ((no = andador.nextNode())) {
        // O numero da chamada de nota no meio da frase nao e para ser lido.
        if (no.parentNode.closest && no.parentNode.closest(".nota-ref")) continue;
        partes.push(no.nodeValue);
      }
    }
    return partes.join("").replace(/\s+/g, " ").trim();
  }

  /* Pedacos curtos (ate ~220 letras, em fim de frase): ha celular que corta
     a fala longa no meio, e a pausa/continuacao recomeca do pedaco atual. */
  function dividirFala(texto) {
    var frases = texto.match(/[^.!?…]+[.!?…]+["”»’')\]]*\s*|[^.!?…]+$/g) || [texto];
    var partes = [], atual = "";
    frases.forEach(function (frase) {
      if (atual && atual.length + frase.length > 220) { partes.push(atual.trim()); atual = ""; }
      atual += frase;
      while (atual.length > 320) {             // frase sem fim: corta num espaco
        var corte = atual.lastIndexOf(" ", 300);
        if (corte < 100) corte = 300;
        partes.push(atual.slice(0, corte).trim());
        atual = atual.slice(corte);
      }
    });
    if (atual.trim()) partes.push(atual.trim());
    return partes;
  }

  function vozPara(idioma) {
    var vozes = [];
    try { vozes = window.speechSynthesis.getVoices() || []; } catch (erro) { vozes = []; }
    var alvo = idioma.toLowerCase(), prefixo = alvo.split("-")[0], melhor = null, nota = 0;
    for (var i = 0; i < vozes.length; i++) {
      var lingua = String(vozes[i].lang || "").replace("_", "-").toLowerCase();
      if (lingua.split("-")[0] !== prefixo) continue;
      var pontos = 1 + (lingua === alvo ? 4 : 0) + (vozes[i].localService ? 2 : 0) + (vozes[i].default ? 1 : 0);
      if (pontos > nota) { nota = pontos; melhor = vozes[i]; }
    }
    return melhor;
  }

  /* O primeiro paragrafo que esta na tela (ou logo abaixo do alto dela). */
  function blocoNaLeitura() {
    var topo = topoDeLeitura();
    for (var n = Math.max(0, L.pagina - 1); n < Math.min(L.total, L.pagina + 3); n++) {
      if (L.estado[n] !== 2) continue;
      for (var bloco = L.secoes[n].firstElementChild; bloco; bloco = bloco.nextElementSibling) {
        if (bloco.getBoundingClientRect().bottom > topo + 8 && legivel(bloco)) return bloco;
      }
    }
    return null;
  }

  /* O paragrafo seguinte (ou o anterior). Devolve o elemento, null no fim do
     livro, ou o NUMERO da pagina que ainda precisa chegar do computador. */
  function vizinhoLegivel(bloco, sentido) {
    var no = bloco, secao = bloco.parentNode;
    for (;;) {
      no = sentido > 0 ? no.nextElementSibling : no.previousElementSibling;
      while (!no) {
        var n = Number(secao.getAttribute("data-n")) + sentido;
        if (n < 0 || n >= L.total) return null;
        if (L.estado[n] !== 2) return n;
        secao = L.secoes[n];
        no = sentido > 0 ? secao.firstElementChild : secao.lastElementChild;
      }
      if (legivel(no)) return no;
    }
  }

  function marcarLendo(bloco) {
    Array.prototype.forEach.call(document.querySelectorAll("#livro .lendo"), function (no) {
      no.classList.remove("lendo");
    });
    if (bloco) bloco.classList.add("lendo");
  }

  function refletirNarrador() {
    var barra = $("narrador"), tocar = $("voz-tocar");
    barra.hidden = !N.ativa;
    barra.classList.toggle("pausado", N.pausada);
    tocar.setAttribute("aria-label", N.pausada ? "Continuar a leitura" : "Pausar");
    $("voz-ritmo").textContent = String(prefs.ritmo).replace(".", ",") + "×";
    $("voz-ritmo").setAttribute("aria-label", "Velocidade da voz: " + String(prefs.ritmo).replace(".", ",") +
                                " vez" + (prefs.ritmo === 1 ? "" : "es") + ". Toque para mudar");
    document.body.classList.toggle("narrando", N.ativa);
    var botao = $("btn-ouvir");
    botao.classList.toggle("ativo", N.ativa);
    botao.setAttribute("aria-label", N.ativa ? "Parar de ouvir" : "Ouvir o livro");
  }

  function calarVoz() {
    N.vez++;
    clearInterval(N.espera);
    try { window.speechSynthesis.cancel(); } catch (erro) { /* nada falando */ }
  }

  function iniciarNarracao() {
    if (!temVoz || !L.ativo || L.posicionando) return;
    var bloco = L.imagem ? null : blocoNaLeitura();
    if (!bloco) {
      avisar(L.imagem ? "Este livro é mostrado como imagem: não há texto para ler em voz alta."
                      : "Não há texto para ler em voz alta nesta página.");
      return;
    }
    calarVoz();                              // fila esquecida de outra leitura
    N.ativa = true;
    N.pausada = false;
    refletirNarrador();
    falarBloco(bloco);
  }

  function pararNarracao() {
    if (!N.ativa) return;
    calarVoz();
    N.ativa = false;
    N.pausada = false;
    N.bloco = null;
    marcarLendo(null);
    refletirNarrador();
  }

  function pausarNarracao() {
    if (!N.ativa || N.pausada) return;
    // Em varios celulares o "pausar" da voz nao funciona: a fala e cortada e,
    // ao continuar, o pedaco atual recomeca.
    calarVoz();
    N.pausada = true;
    refletirNarrador();
  }

  function continuarNarracao() {
    if (!N.ativa || !N.pausada) return;
    N.pausada = false;
    refletirNarrador();
    // O paragrafo pode ter saido da tela (emendado a pagina anterior).
    if (!N.bloco || !N.bloco.parentNode) { seguirNarracao(1); return; }
    falarParte();
  }

  function falarBloco(bloco) {
    N.bloco = bloco;
    N.partes = dividirFala(textoFalado(bloco));
    N.indice = 0;
    marcarLendo(bloco);
    // Acompanha a leitura: traz o paragrafo para a tela.
    if (emFolhas()) {
      mostrarNaFolha(bloco);
      atualizarPosicao(false);
    } else {
      var caixa = bloco.getBoundingClientRect(), topo = topoDeLeitura();
      if (caixa.top < topo || caixa.bottom > window.innerHeight - 150) {
        window.scrollTo(0, Math.max(0, window.scrollY + caixa.top - topo - 8));
      }
    }
    if (!N.pausada) falarParte();
  }

  function falarParte() {
    if (!N.ativa || N.pausada) return;
    if (N.indice >= N.partes.length) { seguirNarracao(1); return; }
    var vez = ++N.vez;
    var fala = new window.SpeechSynthesisUtterance(N.partes[N.indice]);
    var idioma = $("livro").lang || "pt-BR", voz = vozPara(idioma);
    if (voz) { fala.voice = voz; fala.lang = voz.lang; }
    else fala.lang = idioma;
    fala.rate = prefs.ritmo;
    fala.onend = function () {
      if (vez !== N.vez) return;
      N.indice++;
      falarParte();
    };
    fala.onerror = function (evento) {
      if (vez !== N.vez) return;
      var motivo = evento && evento.error;
      if (motivo === "interrupted" || motivo === "canceled") return;
      pausarNarracao();
      avisar(motivo === "language-unavailable" || motivo === "voice-unavailable"
        ? "O celular não tem uma voz instalada para o idioma deste livro."
        : "A leitura em voz alta parou. Toque em continuar para seguir.", { duracao: 5000 });
    };
    N.fala = fala;                           // referencia viva: sem ela ha navegador que perde o "onend"
    L.ultimaAtividade = Date.now();          // ouvir tambem e ler
    function soltar() {
      if (vez !== N.vez) return;
      try { window.speechSynthesis.speak(fala); }
      catch (erro) { pausarNarracao(); avisar("Não foi possível iniciar a leitura em voz alta."); }
    }
    // Logo depois de cortar uma fala, ha navegador que engole a seguinte:
    // um instante de espera resolve. (Na primeira fala nao ha o que esperar
    // -- e ela precisa sair dentro do toque do usuario.)
    var fila = window.speechSynthesis;
    if (fila.speaking || fila.pending) setTimeout(soltar, 90);
    else soltar();
  }

  function seguirNarracao(sentido) {
    if (!N.ativa) return;
    calarVoz();
    var atual = N.bloco && N.bloco.parentNode ? N.bloco : null;
    var proximo = atual ? vizinhoLegivel(atual, sentido) : blocoNaLeitura();
    if (typeof proximo === "number") {
      // A pagina seguinte ainda nao chegou do computador: pede e espera.
      var vez = N.vez, tentativas = 0;
      querer(proximo);
      N.espera = setInterval(function () {
        if (vez !== N.vez || !N.ativa) { clearInterval(N.espera); return; }
        if (L.estado[proximo] === 2) {
          clearInterval(N.espera);
          seguirNarracao(sentido);
        } else if (++tentativas > 80) {
          pausarNarracao();
          avisar("A página seguinte não chegou. Confira a conexão e toque em continuar.", { duracao: 5000 });
        } else {
          querer(proximo);
        }
      }, 250);
      return;
    }
    if (!proximo) {
      if (sentido > 0) { pararNarracao(); avisar("Fim do livro.", { duracao: 2500 }); }
      else if (atual) falarBloco(atual);       // ja e o primeiro: recomeca
      return;
    }
    // Pausado: so muda o paragrafo destacado; a voz volta no "continuar".
    falarBloco(proximo);
  }

  function mudarRitmo() {
    var indice = RITMOS.indexOf(Number(prefs.ritmo));
    prefs.ritmo = RITMOS[(indice + 1) % RITMOS.length];
    guardar(CHAVE_PREFS, prefs);
    refletirNarrador();
    if (N.ativa && !N.pausada) {
      calarVoz();
      setTimeout(falarParte, 80);            // recomeca o pedaco atual na velocidade nova
    }
  }

  // ========================================================== TELA CHEIA
  var naTelaInicial = navigator.standalone === true || !!(window.matchMedia &&
    (window.matchMedia("(display-mode: standalone)").matches ||
     window.matchMedia("(display-mode: fullscreen)").matches));

  function emTelaCheia() { return !!(document.fullscreenElement || document.webkitFullscreenElement); }
  function podeTelaCheia() {
    var raiz = document.documentElement;
    if (!(raiz.requestFullscreen || raiz.webkitRequestFullscreen)) return false;
    return document.fullscreenEnabled !== false && document.webkitFullscreenEnabled !== false;
  }

  function refletirTelaCheia() {
    var botao = $("btn-tela"), cheia = emTelaCheia();
    botao.classList.toggle("ativo", cheia);
    botao.setAttribute("aria-pressed", cheia ? "true" : "false");
    botao.setAttribute("aria-label", cheia ? "Sair da tela cheia" : "Tela cheia");
  }

  function alternarTelaCheia() {
    if (!podeTelaCheia()) {
      // O Safari do iPhone nao deixa uma pagina ocupar a tela inteira; o
      // caminho la e o atalho da Tela de Inicio, que abre sem as barras.
      var ios = /iPhone|iPad|iPod/.test(navigator.userAgent);
      avisar(ios ? "No iPhone: Compartilhar › Adicionar à Tela de Início abre o Lumina em tela cheia."
                 : "Este navegador não tem tela cheia. No menu dele, escolha “Adicionar à tela inicial”: " +
                   "por esse atalho o Lumina abre sem as barras.", { duracao: 9000 });
      return;
    }
    var raiz = document.documentElement, pedido;
    try {
      if (emTelaCheia()) {
        pedido = document.exitFullscreen ? document.exitFullscreen() : document.webkitExitFullscreen();
      } else {
        pedido = raiz.requestFullscreen ? raiz.requestFullscreen({ navigationUI: "hide" })
                                        : raiz.webkitRequestFullscreen();
      }
    } catch (erro) { pedido = null; avisar("Não foi possível mudar para tela cheia."); }
    if (pedido && pedido.catch) {
      pedido.catch(function () { avisar("Não foi possível mudar para tela cheia."); });
    }
  }

  function aoMudarTelaCheia() {
    refletirTelaCheia();
    // Tela cheia e para ler: os controles saem junto com as barras do celular.
    if (emTelaCheia() && L.ativo && !painelAberto) definirImerso(true);
  }

  // =============================================================== PAINEIS
  var painelAberto = null;

  function mostrarPainel(id) {
    if (painelAberto) ocultarPainel();
    painelAberto = id;
    $(id).hidden = false;
    if (id !== "visor") $("veu").hidden = false;
    document.body.classList.add("travado");
    // Entrada no historico: o "voltar" do celular fecha o painel.
    try { history.pushState({ painel: id }, ""); } catch (erro) { /* historico indisponivel */ }
  }
  function ocultarPainel() {
    if (!painelAberto) return;
    if (painelAberto === "painel-escrever" && L.ativo && L.notaEm != null) {
      // Fechou sem salvar: o texto digitado fica de rascunho ate o livro fechar.
      var digitado = $("campo-nota").value;
      L.rascunho = digitado.trim() !== notaDa(L.notaEm) ? { p: L.notaEm, x: digitado } : null;
      $("campo-nota").blur();
    }
    $(painelAberto).hidden = true;
    $("veu").hidden = true;
    document.body.classList.remove("travado");
    painelAberto = null;
    if (L.ativo) L.yBarras = window.scrollY;
  }
  function fecharPainel() {
    if (!painelAberto) return;
    if (history.state && history.state.painel) history.back();    // o popstate oculta
    else ocultarPainel();
  }

  function montarSumario(sumario) {
    var lista = $("lista-sumario");
    lista.textContent = "";
    if (!sumario.length) {
      lista.appendChild(criar("p", "vazio", "Este livro não tem sumário. Use o controle de páginas para navegar."));
      return;
    }
    var lote = document.createDocumentFragment();
    sumario.forEach(function (item, indice) {
      var botao = criar("button", "n" + Math.min(4, item.n));
      botao.type = "button";
      botao.style.setProperty("--nivel", Math.min(5, item.n));
      botao.setAttribute("data-i", indice);
      botao.appendChild(criar("span", "t", item.t));
      botao.appendChild(criar("span", "p", numero(item.p + 1)));
      lote.appendChild(botao);
    });
    lista.appendChild(lote);
  }

  function abrirSumario() {
    mostrarPainel("painel-sumario");
    mostrarAba(L.aba || "sumario");
  }

  // ------------------------------------ abas: sumario, marcadores, grifos
  var NS_SVG = "http://www.w3.org/2000/svg";
  var DESENHO_FITA = "M7 4h10a1 1 0 0 1 1 1v15l-6-4-6 4V5a1 1 0 0 1 1-1z";
  var DESENHO_X = "M6 6l12 12M18 6L6 18";
  var DESENHO_LIXEIRA = "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6";
  var DESENHO_LAPIS = "M4 20h4L19 9l-4-4L4 16zM13 7l4 4";
  var DESENHO_BAIXAR = "M12 4v11M7 11l5 5 5-5M5 20h14";
  function icone(desenho) {
    var svg = document.createElementNS(NS_SVG, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    var traco = document.createElementNS(NS_SVG, "path");
    traco.setAttribute("d", desenho);
    svg.appendChild(traco);
    return svg;
  }

  function mostrarAba(nome) {
    L.aba = nome;
    ["sumario", "marcadores", "grifos"].forEach(function (aba) {
      $("aba-" + aba).setAttribute("aria-selected", aba === nome ? "true" : "false");
      $("lista-" + aba).hidden = aba !== nome;
    });
    desenharAba();
  }

  function desenharAba() {
    if (!L.ativo) return;
    if (L.aba === "marcadores") desenharMarcadores();
    else if (L.aba === "grifos") desenharGrifos();
    else realcarSumario();
  }

  function itemDeMarca(aoIr, rotuloTirar, desenhoTirar, aoTirar) {
    var item = criar("div", "item-marca");
    var ir = criar("button", "ir");
    ir.type = "button";
    ir.addEventListener("click", aoIr);
    item.appendChild(ir);
    if (aoTirar) {
      var tirar = criar("button", "tirar");
      tirar.type = "button";
      tirar.setAttribute("aria-label", rotuloTirar);
      tirar.appendChild(icone(desenhoTirar));
      tirar.addEventListener("click", aoTirar);
      item.appendChild(tirar);
    }
    return { item: item, ir: ir };
  }

  function desenharMarcadores() {
    var lista = $("lista-marcadores");
    lista.textContent = "";
    var marcada = !!L.marcadores[L.pagina], atual = L.pagina;
    var topo = criar("button", "acao-topo" + (marcada ? " ativo" : ""));
    topo.type = "button";
    topo.appendChild(icone(DESENHO_FITA));
    topo.appendChild(criar("span", null, (marcada ? "Desmarcar a página " : "Marcar a página ") + numero(atual + 1)));
    topo.addEventListener("click", function () { definirMarcador(atual, !marcada, true); });
    lista.appendChild(topo);

    var paginas = Object.keys(L.marcadores).map(Number).sort(function (a, b) { return a - b; });
    if (!paginas.length) {
      lista.appendChild(criar("p", "vazio", "Nenhuma página marcada ainda. As páginas que você marcar " +
                              "aqui aparecem no Lumina do computador, e as de lá aparecem aqui."));
      return;
    }
    paginas.forEach(function (pagina) {
      var partes = itemDeMarca(function () {
        ocultarPainelEVoltar(function () { irParaPagina(pagina); });
      }, "Remover o marcador da página " + numero(pagina + 1), DESENHO_X, function () {
        definirMarcador(pagina, false);
      });
      partes.ir.appendChild(criar("span", "t", "Página " + numero(pagina + 1)));
      var capitulo = capituloDa(pagina);
      if (capitulo >= 0) partes.ir.appendChild(criar("span", "p", L.meta.sumario[capitulo].t));
      if (pagina === atual) partes.ir.setAttribute("aria-current", "true");
      lista.appendChild(partes.item);
    });
  }

  function desenharGrifos() {
    var lista = $("lista-grifos");
    lista.textContent = "";
    var atual = L.pagina, anotada = !!notaDa(atual);
    var topo = criar("button", "acao-topo");
    topo.type = "button";
    topo.appendChild(icone(DESENHO_LAPIS));
    topo.appendChild(criar("span", null, (anotada ? "Ver a nota da página " : "Escrever nota na página ") + numero(atual + 1)));
    topo.addEventListener("click", function () {
      ocultarPainelEVoltar(function () { escreverNota(atual); });
    });
    lista.appendChild(topo);
    var itens = [];
    Object.keys(L.grifos).forEach(function (p) {
      L.grifos[p].forEach(function (grifo) { itens.push({ p: Number(p), a: grifo.a, grifo: grifo }); });
    });
    (L.notas || []).forEach(function (nota) { itens.push({ p: nota.p, a: -1, nota: nota.x }); });
    itens.sort(function (x, y) { return (x.p - y.p) || (x.a - y.a); });
    if (!itens.length) {
      lista.appendChild(criar("p", "vazio",
        L.imagem ? "Nenhuma nota ainda. As notas e os grifos deste livro, feitos aqui ou no computador, " +
                   "aparecem nesta lista."
                 : "Nenhum grifo ou nota ainda. Para grifar, segure o dedo sobre uma palavra, ajuste a seleção e " +
                   "escolha uma cor. Os grifos e as notas do computador também aparecem aqui."));
      return;
    }
    itens.forEach(function (entrada) {
      var partes, rotulo = "Página " + numero(entrada.p + 1);
      if (entrada.grifo) {
        var grifo = entrada.grifo;
        partes = itemDeMarca(function () {
          ocultarPainelEVoltar(function () {
            irParaAlvo(grifo.p, function () {
              return document.querySelector('#livro mark.grifo[data-g="' + grifo.id + '"]');
            });
          });
        }, "Apagar este grifo da página " + numero(entrada.p + 1), DESENHO_LIXEIRA, function () {
          apagarGrifo(grifo);
        });
        partes.ir.appendChild(criar("span", "trecho g-" + grifo.cor, grifo.x || "(trecho grifado)"));
      } else {
        partes = itemDeMarca(function () {
          ocultarPainelEVoltar(function () {
            irParaPagina(entrada.p);
            escreverNota(entrada.p);
          });
        }, "Apagar a nota da página " + numero(entrada.p + 1), DESENHO_LIXEIRA, function () {
          salvarNota(entrada.p, "");
        });
        partes.ir.appendChild(criar("span", "trecho nota", entrada.nota));
        rotulo = "Nota · página " + numero(entrada.p + 1);
      }
      partes.ir.appendChild(criar("span", "p", rotulo));
      lista.appendChild(partes.item);
    });
  }

  function mostrarNota(titulo, texto) {
    $("nota-titulo").textContent = titulo;
    $("nota-texto").textContent = texto || "";
    mostrarPainel("painel-nota");
  }

  function realcarSumario() {
    var lista = $("lista-sumario"), indice = capituloDa(L.pagina);
    Array.prototype.forEach.call(lista.querySelectorAll("button.atual"), function (botao) {
      botao.classList.remove("atual");
      botao.removeAttribute("aria-current");
    });
    var atual = indice >= 0 ? lista.querySelector('button[data-i="' + indice + '"]') : null;
    if (atual) {
      atual.classList.add("atual");
      atual.setAttribute("aria-current", "true");
      lista.scrollTop = Math.max(0, atual.offsetTop - lista.clientHeight / 2);
    }
  }

  function refletirAjustes() {
    Array.prototype.forEach.call($("temas").children, function (botao) {
      botao.classList.toggle("ativo", botao.getAttribute("data-tema") === prefs.tema);
    });
    function marcar(id, atributo, valor) {
      Array.prototype.forEach.call($(id).children, function (botao) {
        var ativo = botao.getAttribute(atributo) === String(valor);
        botao.classList.toggle("ativo", ativo);
        botao.setAttribute("aria-pressed", ativo ? "true" : "false");
      });
    }
    marcar("fontes", "data-fonte", prefs.fonte);
    marcar("margens", "data-margem", prefs.margem);
    marcar("paragrafos", "data-paragrafo", prefs.paragrafo);
    marcar("alinhamentos", "data-justificar", prefs.justificar ? "1" : "0");
    marcar("modos", "data-modo", prefs.modo);
    $("letra-valor").textContent = prefs.tam + " px";
    $("linha-valor").textContent = prefs.linha.toFixed(1).replace(".", ",");
    $("letra-menos").disabled = prefs.tam <= TAM_MIN;
    $("letra-mais").disabled = prefs.tam >= TAM_MAX;
    $("linha-menos").disabled = prefs.linha <= LINHA_MIN + 0.001;
    $("linha-mais").disabled = prefs.linha >= LINHA_MAX - 0.001;
    $("hifenizar").checked = !!prefs.hifenizar;
    $("grupo-tela-acesa").hidden = !podeTelaAcesa;
    $("tela-acesa").checked = !!prefs.telaAcesa;
    refletirBaixados();
    var brilho = $("brilho");
    brilho.value = String(prefs.brilho);
    brilho.style.setProperty("--feito", (prefs.brilho / MAX_BRILHO * 100).toFixed(1) + "%");
    brilho.setAttribute("aria-valuetext", prefs.brilho ? "Brilho reduzido em " + prefs.brilho + "%" : "Brilho normal");
  }

  function mudarPreferencia(chave, valor) {
    prefs[chave] = valor;
    guardar(CHAVE_PREFS, prefs);
    // A letra muda a altura de tudo o que esta acima: sem a ancora o leitor
    // perderia a linha em que estava.
    comAncora(function () { aplicarAparencia(); aplicarModo(); });
    refletirAjustes();
    if (L.ativo) {
      // O texto mudou de forma: as folhas ja viradas nao valem mais.
      L.pilha = [];
      alinharFolha();
    }
  }

  // ----------------------------------------------------------------- visor
  var V = { escala: 1, x: 0, y: 0, toques: {}, base: null, ultimoToque: 0 };

  function abrirVisor(origem) {
    var imagem = $("visor-imagem");
    imagem.style.transform = "";
    imagem.src = origem.currentSrc || origem.src;
    V.escala = 1; V.x = 0; V.y = 0; V.toques = {}; V.base = null;
    mostrarPainel("visor");
  }
  function caixaBase() {
    // Posicao da imagem SEM transformacao (ela e centralizada pelo flex).
    var imagem = $("visor-imagem"), visor = $("visor");
    var largura = imagem.offsetWidth, altura = imagem.offsetHeight;
    return { x: (visor.clientWidth - largura) / 2, y: (visor.clientHeight - altura) / 2,
             w: largura, h: altura, vw: visor.clientWidth, vh: visor.clientHeight };
  }
  function aplicarVisor() {
    var base = caixaBase();
    function prender(deslocamento, origem, tamanho, janela) {
      var escalado = tamanho * V.escala;
      if (escalado <= janela) return (janela - escalado) / 2 - origem;      // menor que a tela: centro
      return limitar(deslocamento, janela - escalado - origem, -origem);    // maior: sem borda vazia
    }
    V.escala = limitar(V.escala, 1, 8);
    V.x = prender(V.x, base.x, base.w, base.vw);
    V.y = prender(V.y, base.y, base.h, base.vh);
    $("visor-imagem").style.transform = "translate(" + V.x + "px," + V.y + "px) scale(" + V.escala + ")";
  }
  function ampliarEm(px, py, novaEscala) {
    var base = caixaBase();
    novaEscala = limitar(novaEscala, 1, 8);
    // O ponto sob o dedo continua sob o dedo depois da ampliacao.
    V.x = px - base.x - (px - base.x - V.x) * novaEscala / V.escala;
    V.y = py - base.y - (py - base.y - V.y) * novaEscala / V.escala;
    V.escala = novaEscala;
    aplicarVisor();
  }
  function ligarVisor() {
    var visor = $("visor");
    function pontos() { return Object.keys(V.toques).map(function (id) { return V.toques[id]; }); }
    function referencia() {
      var lista = pontos();
      if (lista.length >= 2) {
        V.base = { d: Math.hypot(lista[0].x - lista[1].x, lista[0].y - lista[1].y) || 1,
                   cx: (lista[0].x + lista[1].x) / 2, cy: (lista[0].y + lista[1].y) / 2,
                   escala: V.escala };
      } else if (lista.length === 1) {
        V.base = { cx: lista[0].x, cy: lista[0].y };
      } else {
        V.base = null;
      }
    }
    visor.addEventListener("pointerdown", function (evento) {
      if (evento.target.closest("button")) return;
      V.toques[evento.pointerId] = { x: evento.clientX, y: evento.clientY, x0: evento.clientX,
                                     y0: evento.clientY, t: Date.now() };
      try { visor.setPointerCapture(evento.pointerId); } catch (erro) { /* ponteiro ja solto */ }
      referencia();
    });
    visor.addEventListener("pointermove", function (evento) {
      var toque = V.toques[evento.pointerId];
      if (!toque || !V.base) return;
      toque.x = evento.clientX; toque.y = evento.clientY;
      var lista = pontos();
      if (lista.length >= 2) {
        var distancia = Math.hypot(lista[0].x - lista[1].x, lista[0].y - lista[1].y) || 1;
        var cx = (lista[0].x + lista[1].x) / 2, cy = (lista[0].y + lista[1].y) / 2;
        V.x += cx - V.base.cx; V.y += cy - V.base.cy;
        V.base.cx = cx; V.base.cy = cy;
        ampliarEm(cx, cy, V.base.escala * distancia / V.base.d);
      } else if (V.escala > 1) {
        V.x += toque.x - V.base.cx; V.y += toque.y - V.base.cy;
        V.base.cx = toque.x; V.base.cy = toque.y;
        aplicarVisor();
      }
    });
    function soltar(evento) {
      var toque = V.toques[evento.pointerId];
      if (!toque) return;
      delete V.toques[evento.pointerId];
      referencia();
      var parado = Math.hypot(toque.x - toque.x0, toque.y - toque.y0) < 10 && Date.now() - toque.t < 300;
      if (evento.type !== "pointerup" || !parado || pontos().length) return;
      var agora = Date.now();
      if (agora - V.ultimoToque < 320) {              // toque duplo: amplia / volta
        V.ultimoToque = 0;
        ampliarEm(toque.x, toque.y, V.escala > 1.05 ? 1 : 2.5);
      } else {
        V.ultimoToque = agora;
        // Toque fora da imagem (na area escura) fecha. Pela posicao, e nao
        // pelo alvo do evento: com o ponteiro capturado o alvo e sempre o visor.
        var caixa = $("visor-imagem").getBoundingClientRect();
        var fora = toque.x < caixa.left || toque.x > caixa.right ||
                   toque.y < caixa.top || toque.y > caixa.bottom;
        if (fora && V.escala <= 1.05) fecharPainel();
      }
    }
    visor.addEventListener("pointerup", soltar);
    visor.addEventListener("pointercancel", soltar);
    visor.addEventListener("wheel", function (evento) {
      evento.preventDefault();
      ampliarEm(evento.clientX, evento.clientY, V.escala * (evento.deltaY < 0 ? 1.15 : 1 / 1.15));
    }, { passive: false });
    $("visor-fechar").addEventListener("click", fecharPainel);
  }

  // ================================================================ EVENTOS
  function iniciar() {
    if ("scrollRestoration" in history) history.scrollRestoration = "manual";
    pintarBarraDoSistema();
    refletirAjustes();
    limparEndereco();
    // Guarda no celular a pagina "conectar", para aparecer no lugar do erro
    // do navegador quando o computador nao responder, e entrega os livros
    // baixados (so por https).
    if ("serviceWorker" in navigator && window.isSecureContext) {
      F.guardiao = navigator.serviceWorker.register("/sw.js").catch(function () { return null; /* sem guarda */ });
    }
    $("btn-sair-aparelho").addEventListener("click", sairDoAparelho);

    // ---- sem o computador
    $("fora-tentar").addEventListener("click", function () {
      avisar("Procurando o computador…", { duracao: 1800 });
      sondar();
    });
    $("fora-conectar").addEventListener("click", function () { location.href = "/conectar.html"; });
    $("resumo-baixados").addEventListener("click", function () {
      mostrarPainel("painel-baixados");
      desenharBaixados();
    });
    $("baixados-apagar").addEventListener("click", function () {
      if (!window.confirm("Remover do celular todos os livros baixados? Eles continuam na " +
                          "biblioteca do computador.")) return;
      listaDeBaixados().forEach(function (item) { removerBaixado(item.id, true); });
    });
    $("btn-baixar").addEventListener("click", function () {
      if (!L.ativo) return;
      if (F.baixando && F.baixando.id === L.id) cancelarDownload();
      else if (baixado(L.id)) removerBaixado(L.id);
      else baixarLivro({ id: L.id, titulo: L.meta.titulo });
    });
    $("tela-acesa").addEventListener("change", function () {
      prefs.telaAcesa = this.checked;
      guardar(CHAVE_PREFS, prefs);
      avisarTrava = this.checked;
      acertarTelaAcesa();
    });

    // ---- revisao
    $("btn-revisao").addEventListener("click", function () {
      E.rolagem = window.scrollY;
      location.hash = "#/revisao";
    });
    $("rev-voltar").addEventListener("click", voltarParaEstante);
    $("rev-mostrar").addEventListener("click", mostrarVerso);
    $("rev-abrir").addEventListener("click", abrirOrigemDoCartao);
    $("rev-notas").addEventListener("click", function (evento) {
      var botao = evento.target.closest("button[data-nota]");
      if (botao) responderCartao(Number(botao.getAttribute("data-nota")));
    });

    // ---- notas
    $("btn-nota").addEventListener("click", function () {
      if (L.ativo && !L.posicionando) escreverNota(L.pagina);
    });
    $("form-nota").addEventListener("submit", function (evento) {
      evento.preventDefault();
      if (!L.ativo || L.notaEm == null) { fecharPainel(); return; }
      var botao = $("nota-salvar"), pagina = L.notaEm;
      botao.disabled = true;
      salvarNota(pagina, $("campo-nota").value, false, function (ok) {
        botao.disabled = false;
        if (!ok) return;                    // nao gravou: o texto continua na tela
        $("campo-nota").value = notaDa(pagina);
        if (painelAberto === "painel-escrever") fecharPainel();
      });
    });
    $("nota-apagar").addEventListener("click", function () {
      if (!L.ativo || L.notaEm == null) return;
      var pagina = L.notaEm;
      salvarNota(pagina, "", false, function (ok) {
        if (!ok) return;
        $("campo-nota").value = "";
        if (painelAberto === "painel-escrever") fecharPainel();
      });
    });

    // ---- estante
    var timerBusca = 0;
    $("busca").addEventListener("input", function () {
      clearTimeout(timerBusca);
      var campo = this;
      timerBusca = setTimeout(function () { E.termo = campo.value; desenharEstante(); }, 120);
    });
    $("busca").addEventListener("keydown", function (evento) { if (evento.key === "Enter") this.blur(); });
    $("filtros").addEventListener("click", function (evento) {
      var botao = evento.target.closest("button[data-filtro]");
      if (!botao) return;
      E.filtro = botao.getAttribute("data-filtro");
      Array.prototype.forEach.call(this.children, function (outro) {
        outro.classList.toggle("ativo", outro === botao);
        outro.setAttribute("aria-pressed", outro === botao ? "true" : "false");
      });
      desenharEstante();
    });
    $("ordem").value = prefs.ordem;
    if ($("ordem").value !== prefs.ordem) { prefs.ordem = "recentes"; $("ordem").value = "recentes"; }
    $("ordem").addEventListener("change", function () {
      prefs.ordem = this.value;
      guardar(CHAVE_PREFS, prefs);
      desenharEstante();
    });
    $("pasta").addEventListener("change", function () {
      prefs.pasta = this.value;
      guardar(CHAVE_PREFS, prefs);
      desenharEstante();
    });

    // ---- leitor
    $("btn-voltar").addEventListener("click", voltarParaEstante);
    $("btn-sumario").addEventListener("click", abrirSumario);
    $("btn-ajustes").addEventListener("click", function () { refletirAjustes(); mostrarPainel("painel-ajustes"); });
    $("btn-marcador").addEventListener("click", function () {
      if (L.ativo && !L.posicionando) definirMarcador(L.pagina, !L.marcadores[L.pagina]);
    });
    $("abas").addEventListener("click", function (evento) {
      var aba = evento.target.closest("button[data-aba]");
      if (aba && L.ativo) mostrarAba(aba.getAttribute("data-aba"));
    });

    // ---- busca no livro
    var timerBuscaLivro = 0;
    $("btn-busca").addEventListener("click", function () {
      if (!L.ativo) return;
      mostrarPainel("painel-busca");
      // Com resultados na tela, quem volta quer a lista, nao o teclado.
      if (!B.resultados.length) setTimeout(function () { $("campo-busca").focus(); }, 60);
    });
    $("form-busca").addEventListener("submit", function (evento) {
      evento.preventDefault();
      clearTimeout(timerBuscaLivro);
      $("campo-busca").blur();
      buscarNoLivro($("campo-busca").value);
    });
    $("campo-busca").addEventListener("input", function () {
      var campo = this;
      clearTimeout(timerBuscaLivro);
      // Busca sozinha depois de uma pausa na digitacao (e limpa ao apagar).
      timerBuscaLivro = setTimeout(function () {
        var termo = campo.value.replace(/\s+/g, " ").trim();
        if (termo.length >= 3 || !termo) buscarNoLivro(termo);
      }, 600);
    });
    $("lista-busca").addEventListener("click", function (evento) {
      var botao = evento.target.closest("button");
      if (!botao || !L.ativo) return;
      if (botao.id === "busca-mais") { continuarBusca(); return; }
      var resultado = B.resultados[Number(botao.getAttribute("data-r"))];
      if (resultado) ocultarPainelEVoltar(function () { irParaAchado(resultado); });
    });

    // ---- grifar
    document.addEventListener("selectionchange", function () {
      if (!L.ativo) return;
      clearTimeout(G.timer);
      G.timer = setTimeout(conferirSelecao, 200);
    });
    var barraGrifo = $("barra-grifo");
    // O toque na barra nao pode desfazer a selecao antes de o botao agir.
    barraGrifo.addEventListener("pointerdown", function (evento) {
      G.segura = Date.now() + 1500;
      evento.preventDefault();
    });
    barraGrifo.addEventListener("click", function (evento) {
      var cor = evento.target.closest("button[data-cor]");
      if (cor) { escolherCorDoGrifo(cor.getAttribute("data-cor")); return; }
      if (evento.target.closest("#grifo-apagar") && G.grifo) {
        var grifo = G.grifo;
        esconderBarraDeGrifo();
        apagarGrifo(grifo);
      }
    });

    // ---- ouvir
    if (temVoz) {
      $("btn-ouvir").hidden = false;
      // Ha navegador que so entrega a lista de vozes depois deste aviso.
      try { window.speechSynthesis.getVoices(); } catch (erro) { /* sem vozes por enquanto */ }
      $("btn-ouvir").addEventListener("click", function () {
        if (N.ativa) pararNarracao(); else iniciarNarracao();
      });
      $("voz-tocar").addEventListener("click", function () {
        if (N.pausada) continuarNarracao(); else pausarNarracao();
      });
      $("voz-anterior").addEventListener("click", function () { seguirNarracao(-1); });
      $("voz-proximo").addEventListener("click", function () { seguirNarracao(1); });
      $("voz-ritmo").addEventListener("click", mudarRitmo);
      $("voz-fechar").addEventListener("click", pararNarracao);
    }

    // ---- tela cheia
    // Aberto pelo atalho da tela inicial ja ocupa a tela toda: sem botao.
    if (!naTelaInicial) {
      $("btn-tela").hidden = false;
      $("btn-tela").addEventListener("click", alternarTelaCheia);
      document.addEventListener("fullscreenchange", aoMudarTelaCheia);
      document.addEventListener("webkitfullscreenchange", aoMudarTelaCheia);
    }
    $("veu").addEventListener("click", fecharPainel);
    Array.prototype.forEach.call(document.querySelectorAll("[data-fechar]"), function (botao) {
      botao.addEventListener("click", fecharPainel);
    });

    $("lista-sumario").addEventListener("click", function (evento) {
      var botao = evento.target.closest("button[data-i]");
      if (!botao || !L.ativo) return;
      var item = L.meta.sumario[Number(botao.getAttribute("data-i"))];
      ocultarPainelEVoltar(function () { irParaPagina(item.p); });
    });

    $("livro").addEventListener("click", function (evento) {
      if (!L.ativo) return;
      var alvo = evento.target;
      var chamada = alvo.closest ? alvo.closest(".nota-ref") : null;
      if (chamada) {
        mostrarNota("Nota", chamada.getAttribute("data-nota") || "");
        return;
      }
      if (alvo.tagName === "IMG" && !alvo.closest(".recorte")) { abrirVisor(alvo); return; }
      if (alvo.closest && alvo.closest("a, button")) return;
      // Quem esta selecionando texto nao quer as barras piscando.
      var selecao = window.getSelection ? String(window.getSelection()) : "";
      if (selecao) return;
      var grifo = alvo.closest ? alvo.closest("mark.grifo") : null;
      if (grifo) { tocarNoGrifo(grifo); return; }
      // Toque fora com as cores de um grifo abertas: so fecha as cores.
      if (!$("barra-grifo").hidden) { esconderBarraDeGrifo(); return; }
      if (tocarNaFolha(evento)) return;
      definirImerso(!document.body.classList.contains("imerso"));
    });
    // Leitura em paginas: as mascaras cobrem parte da tela e tambem viram a folha.
    ["mascara-topo", "mascara-base"].forEach(function (id) {
      $(id).addEventListener("click", function (evento) {
        if (!L.ativo) return;
        if (!$("barra-grifo").hidden) { esconderBarraDeGrifo(); return; }
        if (tocarNaFolha(evento)) return;
        definirImerso(!document.body.classList.contains("imerso"));
      });
    });
    // Deslizar o dedo para o lado vira a folha.
    var deslize = null;
    $("tela-leitor").addEventListener("touchstart", function (evento) {
      deslize = null;
      if (!emFolhas() || painelAberto || evento.touches.length !== 1) return;
      var alvo = evento.target;
      if (alvo.closest && alvo.closest(".barra, .narrador, .barra-grifo, pre, input")) return;
      deslize = { x: evento.touches[0].clientX, y: evento.touches[0].clientY, t: Date.now() };
    }, { passive: true });
    $("tela-leitor").addEventListener("touchend", function (evento) {
      var inicio = deslize;
      deslize = null;
      if (!inicio || !emFolhas() || painelAberto || !evento.changedTouches.length) return;
      if (window.getSelection && String(window.getSelection())) return;      // ajustando uma selecao
      var dx = evento.changedTouches[0].clientX - inicio.x, dy = evento.changedTouches[0].clientY - inicio.y;
      if (Date.now() - inicio.t > 700 || Math.abs(dx) < 45 || Math.abs(dx) < Math.abs(dy) * 1.4) return;
      virarFolha(dx < 0 ? 1 : -1);
    }, { passive: true });
    // Na leitura em paginas o dedo nao rola o texto (so vira a folha).
    document.addEventListener("touchmove", function (evento) {
      if (!emFolhas() || painelAberto) return;
      var alvo = evento.target;
      if (alvo.closest && alvo.closest("pre, input, .painel")) return;
      if (evento.touches.length === 1 && window.getSelection && String(window.getSelection())) return;
      if (evento.cancelable) evento.preventDefault();
    }, { passive: false });
    $("livro").addEventListener("keydown", function (evento) {
      if ((evento.key === "Enter" || evento.key === " ") && evento.target.classList.contains("nota-ref")) {
        evento.preventDefault();
        evento.target.click();
      }
    });

    var deslizador = $("deslizador"), balao = $("balao");
    deslizador.addEventListener("input", function () {
      if (!L.ativo) return;
      L.arrastando = true;
      var feito = pintarDeslizador(), pagina = Number(deslizador.value) - 1;
      var indice = capituloDa(pagina);
      balao.textContent = "Página " + numero(pagina + 1) + (indice >= 0 ? " · " + L.meta.sumario[indice].t : "");
      balao.hidden = false;
      // Acompanha o polegar do controle sem sair da tela.
      var largura = deslizador.offsetWidth, metade = balao.offsetWidth / 2;
      balao.style.left = limitar(12 + feito * (largura - 24), metade - 8, largura - metade + 8) + "px";
    });
    deslizador.addEventListener("change", function () {
      if (!L.ativo) return;
      L.arrastando = false;
      balao.hidden = true;
      irParaPagina(Number(deslizador.value) - 1);
    });
    // Soltar no mesmo valor nao dispara "change": sem isto o balao ficaria
    // na tela e o controle pararia de acompanhar a leitura.
    ["pointerup", "touchend", "blur"].forEach(function (nome) {
      deslizador.addEventListener(nome, function () {
        setTimeout(function () {
          if (!L.ativo || !L.arrastando) return;
          L.arrastando = false;
          balao.hidden = true;
          atualizarIndicadores();
        }, 80);
      });
    });

    $("btn-ir").addEventListener("click", function () {
      if (!L.ativo) return;
      var campo = $("campo-ir");
      campo.max = String(L.total);
      campo.value = "";
      campo.placeholder = String(L.pagina + 1);
      $("rotulo-ir").textContent = "Ir para a página (1 a " + numero(L.total) + ")";
      mostrarPainel("painel-ir");
      setTimeout(function () { campo.focus(); }, 60);
    });
    $("form-ir").addEventListener("submit", function (evento) {
      evento.preventDefault();
      var pedido = parseInt($("campo-ir").value, 10);
      if (!L.ativo || !(pedido >= 1)) { fecharPainel(); return; }
      $("campo-ir").blur();
      ocultarPainelEVoltar(function () { irParaPagina(pedido - 1); });
    });

    // ---- aparencia
    $("temas").addEventListener("click", function (evento) {
      var botao = evento.target.closest("button[data-tema]");
      if (botao) mudarPreferencia("tema", botao.getAttribute("data-tema"));
    });
    $("fontes").addEventListener("click", function (evento) {
      var botao = evento.target.closest("button[data-fonte]");
      if (botao) mudarPreferencia("fonte", botao.getAttribute("data-fonte"));
    });
    $("letra-menos").addEventListener("click", function () { mudarPreferencia("tam", limitar(prefs.tam - 1, TAM_MIN, TAM_MAX)); });
    $("letra-mais").addEventListener("click", function () { mudarPreferencia("tam", limitar(prefs.tam + 1, TAM_MIN, TAM_MAX)); });
    $("linha-menos").addEventListener("click", function () {
      mudarPreferencia("linha", limitar(Math.round((prefs.linha - 0.1) * 10) / 10, LINHA_MIN, LINHA_MAX));
    });
    $("linha-mais").addEventListener("click", function () {
      mudarPreferencia("linha", limitar(Math.round((prefs.linha + 0.1) * 10) / 10, LINHA_MIN, LINHA_MAX));
    });
    function aoEscolher(id, atributo, aplicar) {
      $(id).addEventListener("click", function (evento) {
        var botao = evento.target.closest("button[" + atributo + "]");
        if (botao) aplicar(botao.getAttribute(atributo));
      });
    }
    aoEscolher("margens", "data-margem", function (valor) { mudarPreferencia("margem", valor); });
    aoEscolher("paragrafos", "data-paragrafo", function (valor) { mudarPreferencia("paragrafo", valor); });
    aoEscolher("alinhamentos", "data-justificar", function (valor) {
      var justificar = valor === "1";
      // Justificado sem dividir palavras abre buracos numa coluna estreita de
      // celular: ao justificar, a divisao liga junto (da para desligar depois).
      if (justificar && !prefs.justificar) prefs.hifenizar = true;
      mudarPreferencia("justificar", justificar);
    });
    aoEscolher("modos", "data-modo", function (valor) {
      if (valor === prefs.modo) return;
      mudarPreferencia("modo", valor);
      if (L.ativo) {
        // A mudanca aparece na hora: fecha o painel e mostra o texto.
        fecharPainel();
        avisar(valor === "folhas" ? "Leitura em páginas: toque nas laterais ou deslize para virar."
                                  : "Leitura em rolagem contínua.", { duracao: 3200 });
      }
    });
    $("hifenizar").addEventListener("change", function () { mudarPreferencia("hifenizar", this.checked); });
    $("brilho").addEventListener("input", function () {
      // Sem ancora nem realinhamento: o brilho nao mexe no texto.
      prefs.brilho = limitar(Number(this.value) || 0, 0, MAX_BRILHO);
      guardar(CHAVE_PREFS, prefs);
      aplicarAparencia();
      refletirAjustes();
    });

    ligarVisor();

    // ---- janela
    var quadro = 0;
    window.addEventListener("scroll", function () {
      if (!L.ativo) return;
      L.ultimaAtividade = Date.now();
      if (quadro) return;
      quadro = requestAnimationFrame(function () { quadro = 0; atualizarPosicao(true); });
    }, { passive: true });
    window.addEventListener("touchstart", function () { if (L.ativo) L.ultimaAtividade = Date.now(); }, { passive: true });

    var timerLargura = 0;
    window.addEventListener("resize", function () {
      // So a LARGURA muda a altura do texto; a barra de endereco do Safari
      // encolhendo dispara resize a toda hora e nao interessa.
      if (!L.ativo) return;
      if (window.innerWidth === L.larguraJanela) {
        // ...a nao ser na leitura em paginas, onde a ALTURA decide quantas
        // linhas cabem na folha (tela cheia, barra do navegador).
        if (emFolhas() && window.innerHeight !== L.alturaJanela) {
          L.alturaJanela = window.innerHeight;
          clearTimeout(timerLargura);
          timerLargura = setTimeout(function () { L.peDaFolha = 0; L.pilha = []; alinharFolha(); }, 150);
        }
        return;
      }
      L.larguraJanela = window.innerWidth;
      L.alturaJanela = window.innerHeight;
      var pagina = L.pagina, fracao = L.fracao;
      clearTimeout(timerLargura);
      timerLargura = setTimeout(function () {
        if (!L.ativo || L.posicionando) return;
        var secao = L.secoes[pagina];
        window.scrollTo(0, topoAbsoluto(secao) + fracao * secao.offsetHeight - topoDeLeitura());
        L.peDaFolha = 0;                 // a area segura muda com o celular deitado
        L.pilha = [];
        alinharFolha();
      }, 150);
    });

    window.addEventListener("popstate", aoMudarHistorico);
    window.addEventListener("hashchange", aoMudarHistorico);
    document.addEventListener("visibilitychange", function () {
      acertarTelaAcesa();                    // o sistema solta a trava quando o aplicativo sai da frente
      if (document.hidden) { salvarPosicao(true); return; }
      if (F.fora) sondar();
      if (L.ativo) {
        L.ultimaAtividade = Date.now();
        pedirVisiveis();
        conferirPosicaoRemota();
        carregarMarcacoes();             // grifou ou marcou no computador enquanto isso?
        // A voz pode ter sido cortada com a tela apagada: retoma de onde parou.
        if (N.ativa && !N.pausada && !window.speechSynthesis.speaking && !window.speechSynthesis.pending) {
          if (N.bloco && N.bloco.parentNode) falarParte(); else seguirNarracao(1);
        }
      }
      else if (!$("tela-estante").hidden) carregarEstante();
    });
    window.addEventListener("pagehide", function () {
      salvarPosicao(true);
      // Sem isto a voz continuaria falando depois de a pagina ser fechada.
      if (N.ativa) { try { window.speechSynthesis.cancel(); } catch (erro) { /* nada falando */ } }
    });
    window.addEventListener("online", function () {
      if (F.fora) sondar();
      if (L.ativo) pedirVisiveis();
      else if (!$("tela-estante").hidden) carregarEstante();
    });
    document.addEventListener("keydown", function (evento) {
      if (evento.key === "Escape") { fecharPainel(); return; }
      // Teclado ligado ao celular ou tablet: setas e espaco viram a folha.
      if (!emFolhas() || painelAberto || evento.ctrlKey || evento.altKey || evento.metaKey) return;
      var alvo = evento.target;
      if (alvo && alvo.closest && alvo.closest("input, select, textarea, button")) return;
      if (evento.key === "ArrowRight" || evento.key === "PageDown" || evento.key === " ") {
        evento.preventDefault();
        virarFolha(1);
      } else if (evento.key === "ArrowLeft" || evento.key === "PageUp") {
        evento.preventDefault();
        virarFolha(-1);
      }
    });

    // O que este aparelho tem guardado (livros baixados, fila de envio) e
    // lido antes da primeira tela: e o que decide o que fazer sem o computador.
    carregarGuardados().then(function () {
      refletirBaixados();
      carregarAparelho();
      var id = rotaAtual();
      if (id) abrirLivro(id);
      else if (naRevisao()) mostrarRevisao();
      else mostrarEstante();
    });
  }

  /* Fecha o painel e SO ENTAO navega: o history.back() do fechamento e
     assincrono, e rolar antes dele faria o navegador desfazer a rolagem. */
  function ocultarPainelEVoltar(depois) {
    if (history.state && history.state.painel) {
      var feito = false;
      var aoVoltar = function () {
        if (feito) return;
        feito = true;
        window.removeEventListener("popstate", aoVoltar);
        setTimeout(depois, 0);
      };
      window.addEventListener("popstate", aoVoltar);
      setTimeout(aoVoltar, 400);              // garantia, se o popstate nao vier
      history.back();
    } else {
      ocultarPainel();
      depois();
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", iniciar);
  else iniciar();
})();
