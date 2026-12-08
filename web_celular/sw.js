/* O que o celular guarda do Lumina para quando o computador nao responde:

   1. A pagina "conectar" -- aparece no lugar do erro do navegador ou da
      Cloudflare. Sempre guardada.
   2. Os livros que a pessoa BAIXOU para ler sem o computador (app.js, "SEM O
      COMPUTADOR"): o leitor em si ("casca") e as paginas e figuras de cada
      livro. Havendo livro baixado, quem abre o aplicativo sem o computador
      cai no leitor, e nao na pagina "conectar".

   Regras:
   - Este arquivo nunca guarda nada sozinho: so entrega o que o app.js baixou
     a pedido da pessoa, com a chave do aparelho valendo. Resposta nenhuma de
     /api/ e guardada de passagem.
   - Aparelho que perde o acesso (removido no computador, ou bloqueado por
     chave repetida) perde tudo o que estava guardado, na mesma hora.
   - Funciona onde o navegador permite (https, ou seja, pelo endereco da
     internet); pelo Wi-Fi de casa (http) o navegador nao aceita este arquivo. */
var VERSAO = "__VERSAO__";
var CACHE = "lumina-conectar-" + VERSAO;
var ARQUIVOS = ["/conectar.html", "/conectar.js?v=" + VERSAO, "/icone-192.png"];
// Os mesmos nomes do app.js.
var CACHE_CASCA = "lumina-casca-v1";
var CACHE_LIVROS = "lumina-livros-v1";
// Com livro baixado, a rede ruim nao pode segurar a abertura para sempre.
var PRAZO_DA_PAGINA = 9000;
var RE_FIGURA = /^\/api\/(?:livro\/[^\/]+\/img\/\d+\/\d+|capa\/[^\/]+)$/;

self.addEventListener("install", function (evento) {
  evento.waitUntil(caches.open(CACHE).then(function (cache) {
    return cache.addAll(ARQUIVOS);
  }).then(function () { return self.skipWaiting(); }));
});

self.addEventListener("activate", function (evento) {
  evento.waitUntil(caches.keys().then(function (nomes) {
    return Promise.all(nomes.filter(function (nome) {
      return nome.indexOf("lumina-conectar-") === 0 && nome !== CACHE;
    }).map(function (nome) { return caches.delete(nome); }));
  }).then(function () { return self.clients.claim(); }));
});

/* Respostas que nao vem do Lumina: o tunel caiu e quem responde e a
   Cloudflare (530 e 52x), ou um intermediario sem destino (502, 504). */
function computadorFora(status) {
  return status === 530 || (status >= 520 && status <= 527) || status === 502 || status === 504;
}

function guardada(endereco) {
  return caches.open(CACHE).then(function (cache) {
    return cache.match(endereco, { ignoreSearch: endereco === "/conectar.html" });
  });
}

/* Procura em um dos guardados SEM cria-lo (caches.open criaria um vazio). */
function doGuardado(nome, endereco, opcoes) {
  return caches.has(nome).then(function (tem) {
    if (!tem) return undefined;
    return caches.open(nome).then(function (cache) { return cache.match(endereco, opcoes); });
  });
}

function apagarBaixados() {
  return caches.keys().then(function (nomes) {
    return Promise.all(nomes.filter(function (nome) {
      return nome.indexOf("lumina-livros") === 0 || nome.indexOf("lumina-casca") === 0;
    }).map(function (nome) { return caches.delete(nome); }));
  });
}

/* O computador disse que este aparelho nao entra mais: o que estava baixado
   sai junto. (So nesses dois casos; "sem chave" tambem e a resposta a um
   pedido que o sistema do celular faz sem os cookies.) */
function conferirRecusa(resposta) {
  if (resposta.status !== 403) return resposta;
  var motivo = resposta.headers.get("X-Lumina-Motivo");
  if (motivo !== "removido" && motivo !== "reuso") return resposta;
  return apagarBaixados().then(function () { return resposta; }, function () { return resposta; });
}

function buscarComPrazo(pedido, prazo) {
  if (!prazo) return fetch(pedido);
  return new Promise(function (resolver, falhar) {
    var relogio = setTimeout(function () { falhar(new Error("prazo")); }, prazo);
    fetch(pedido).then(function (resposta) { clearTimeout(relogio); resolver(resposta); },
                       function (erro) { clearTimeout(relogio); falhar(erro); });
  });
}

/* O que mostrar no lugar da pagina que o computador nao entregou: o leitor,
   se ha livro baixado; senao a pagina "conectar". */
function semComputador(caminho, resposta) {
  var entrada = caminho === "/" || caminho === "/index.html";
  var casca = entrada ? doGuardado(CACHE_CASCA, "/") : Promise.resolve(undefined);
  return casca.then(function (pagina) {
    return pagina || guardada("/conectar.html");
  }).then(function (pagina) { return pagina || resposta || Response.error(); });
}

/* Arquivo do leitor (app.js, app.css, icones): da pagina "conectar" ou da
   casca guardada com os livros. */
function arquivoGuardado(endereco) {
  return guardada(endereco).then(function (copia) {
    return copia || doGuardado(CACHE_CASCA, endereco);
  }).then(function (copia) {
    return copia || doGuardado(CACHE_CASCA, endereco, { ignoreSearch: true });
  });
}

self.addEventListener("fetch", function (evento) {
  var pedido = evento.request;
  var endereco = new URL(pedido.url);
  if (endereco.origin !== self.location.origin) return;
  var caminho = endereco.pathname;
  var daApi = caminho.indexOf("/api/") === 0;

  if (pedido.method !== "GET") {
    // Passa direto; so observa se o computador recusou o aparelho.
    if (daApi) evento.respondWith(fetch(pedido).then(conferirRecusa));
    return;
  }

  if (pedido.mode === "navigate") {
    evento.respondWith(caches.has(CACHE_CASCA).then(function (temLivros) {
      return buscarComPrazo(pedido, temLivros ? PRAZO_DA_PAGINA : 0);
    }).then(function (resposta) {
      if (!computadorFora(resposta.status)) return conferirRecusa(resposta);
      return semComputador(caminho, resposta);
    }, function () {
      return semComputador(caminho, null);
    }));
    return;
  }

  if (!daApi) {
    // O que a pagina "conectar" e o leitor precisam para aparecer sem o computador.
    evento.respondWith(fetch(pedido).then(function (resposta) {
      if (resposta.ok) return resposta;
      var daConectar = caminho === "/conectar.js" || caminho === "/icone-192.png";
      if (!daConectar && !computadorFora(resposta.status)) return conferirRecusa(resposta);
      return arquivoGuardado(pedido.url).then(function (copia) { return copia || resposta; });
    }, function () {
      return arquivoGuardado(pedido.url).then(function (copia) { return copia || Response.error(); });
    }));
    return;
  }

  // Figuras e capas dos livros baixados: do computador enquanto ele responde
  // (a copia daqui pode estar velha), do celular quando nao. O resto da API
  // so passa -- o texto das paginas e lido direto pelo app.js.
  var figura = RE_FIGURA.test(caminho);
  evento.respondWith(fetch(pedido).then(function (resposta) {
    if (figura && computadorFora(resposta.status)) {
      return doGuardado(CACHE_LIVROS, caminho).then(function (copia) { return copia || resposta; });
    }
    return conferirRecusa(resposta);
  }, function (erro) {
    if (!figura) throw erro;
    return doGuardado(CACHE_LIVROS, caminho).then(function (copia) {
      if (copia) return copia;
      throw erro;
    });
  }));
});
