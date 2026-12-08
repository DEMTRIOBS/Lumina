/* Guarda no celular a pagina "conectar" e a mostra quando o Lumina do
   computador nao responde -- em vez do erro do navegador ou da Cloudflare.

   So isso: nenhum livro, nenhuma pagina da biblioteca fica guardada aqui.
   Funciona onde o navegador permite (https, ou seja, pelo endereco da
   internet); pelo Wi-Fi de casa (http) o navegador nao aceita este arquivo. */
var VERSAO = "__VERSAO__";
var CACHE = "lumina-conectar-" + VERSAO;
var ARQUIVOS = ["/conectar.html", "/conectar.js?v=" + VERSAO, "/icone-192.png"];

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

self.addEventListener("fetch", function (evento) {
  var pedido = evento.request;
  if (pedido.method !== "GET") return;
  var endereco = new URL(pedido.url);
  if (endereco.origin !== self.location.origin) return;

  if (pedido.mode === "navigate") {
    evento.respondWith(fetch(pedido).then(function (resposta) {
      if (!computadorFora(resposta.status)) return resposta;
      return guardada("/conectar.html").then(function (pagina) { return pagina || resposta; });
    }, function () {
      return guardada("/conectar.html").then(function (pagina) {
        return pagina || Response.error();
      });
    }));
    return;
  }
  // O que a pagina "conectar" precisa para aparecer sem o computador.
  if (endereco.pathname === "/conectar.js" || endereco.pathname === "/icone-192.png") {
    evento.respondWith(fetch(pedido).then(function (resposta) {
      if (resposta.ok) return resposta;
      return guardada(pedido.url).then(function (copia) { return copia || resposta; });
    }, function () {
      return guardada(pedido.url).then(function (copia) { return copia || Response.error(); });
    }));
  }
});
