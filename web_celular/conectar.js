/* Pagina "conectar": aparece quando este aparelho nao tem (mais) acesso ou
   quando o Lumina do computador nao responde. Le o QR code da janela "Ler no
   celular" com a camera e abre o endereco dele.

   Sem biblioteca: usa o leitor de codigos do proprio navegador
   (BarcodeDetector). Onde ele nao existe (iPhone) ou a pagina nao e https, a
   pessoa usa a camera do celular ou cola o endereco. */
(function () {
  "use strict";

  // So enderecos de convite do Lumina: um QR code qualquer nao leva a pagina
  // para outro lugar.
  var RE_CONVITE = /^https?:\/\/[^\/\s?#]+\/\?c=[\w-]{16,64}$/;
  var CHAVE_ENDERECO = "lumina_endereco";
  var modo = document.body.getAttribute("data-modo") || "recusado";
  var motivo = document.body.getAttribute("data-motivo") || "";

  /* Livros baixados para ler sem o computador (app.js). Aparelho que perdeu
     o acesso -- removido no computador ou bloqueado -- perde tambem o que
     tinha guardado: os livros, e o que esperava para ser enviado. */
  function ehGuardado(nome) {
    return nome.indexOf("lumina-livros") === 0 || nome.indexOf("lumina-casca") === 0;
  }
  if (window.caches && (motivo === "removido" || motivo === "reuso")) {
    caches.keys().then(function (nomes) {
      nomes.filter(ehGuardado).forEach(function (nome) { caches.delete(nome); });
    }).catch(function () { /* nada guardado */ });
    try { localStorage.removeItem("lumina.posicoes"); } catch (erro) { /* sem armazenamento */ }
  }

  function $(id) { return document.getElementById(id); }

  function guardado() {
    try { return localStorage.getItem(CHAVE_ENDERECO) || ""; } catch (erro) { return ""; }
  }

  function avisar(mensagem) {
    var caixa = $("aviso");
    caixa.textContent = mensagem;
    caixa.hidden = !mensagem;
  }

  function abrir(endereco) {
    endereco = String(endereco || "").trim();
    if (!RE_CONVITE.test(endereco)) return false;
    // O endereco do Lumina muda quando o acesso pela internet e religado. O
    // atalho da tela inicial continua apontando para o antigo: guardar o novo
    // aqui faz o atalho levar direto para la da proxima vez.
    try { localStorage.setItem(CHAVE_ENDERECO, endereco.replace(/\/\?c=.*$/, "")); }
    catch (erro) { /* armazenamento indisponivel: so nao lembra */ }
    pararCamera();
    location.href = endereco;
    return true;
  }

  /* O computador nao responde NESTE endereco, mas este aparelho ja foi
     levado a um mais novo: se ele estiver no ar, vai direto. O teste e uma
     imagem que o Lumina entrega sem chave. */
  function tentarEnderecoNovo() {
    var novo = guardado();
    if (!novo || novo === location.origin) return;
    var sonda = new Image();
    sonda.onload = function () { location.replace(novo + "/"); };
    sonda.src = novo + "/icone-192.png?" + Date.now();
  }

  // ----------------------------------------------------------------- camera
  var fluxo = null, detector = null, relogio = 0;

  function pararCamera() {
    clearTimeout(relogio);
    if (fluxo) {
      fluxo.getTracks().forEach(function (faixa) { faixa.stop(); });
      fluxo = null;
    }
    $("camera").hidden = true;
    $("ler").hidden = false;
  }

  function procurar() {
    if (!fluxo) return;
    detector.detect($("video")).then(function (codigos) {
      for (var i = 0; i < codigos.length; i++) {
        if (abrir(codigos[i].rawValue)) return;
      }
      if (codigos.length) avisar("Este não é o QR code do Lumina. Aponte para o código da janela “Ler no celular”.");
      relogio = setTimeout(procurar, 250);
    }, function () { relogio = setTimeout(procurar, 500); });
  }

  function lerQr() {
    avisar("");
    var temLeitor = "BarcodeDetector" in window && navigator.mediaDevices &&
                    navigator.mediaDevices.getUserMedia && window.isSecureContext;
    if (!temLeitor) {
      avisar("Este navegador não lê QR code por aqui. Abra a câmera do celular e aponte " +
             "para o código no computador, ou cole o endereço abaixo.");
      $("manual").hidden = false;
      return;
    }
    try { detector = new window.BarcodeDetector({ formats: ["qr_code"] }); }
    catch (erro) { detector = null; }
    if (!detector) {
      avisar("Abra a câmera do celular e aponte para o código no computador.");
      return;
    }
    navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false })
      .then(function (recebido) {
        fluxo = recebido;
        var video = $("video");
        video.srcObject = fluxo;
        $("camera").hidden = false;
        $("ler").hidden = true;
        var tocando = video.play();
        if (tocando && tocando.catch) tocando.catch(function () { /* toca no proximo gesto */ });
        relogio = setTimeout(procurar, 400);
      }, function () {
        avisar("A câmera não pôde ser aberta. Permita o uso da câmera para esta página " +
               "ou use a câmera do celular para ler o código.");
      });
  }

  // ----------------------------------------------------------------- eventos
  $("ler").addEventListener("click", lerQr);
  $("digitar").addEventListener("click", function () {
    $("manual").hidden = !$("manual").hidden;
    if (!$("manual").hidden) $("endereco").focus();
  });
  $("manual").addEventListener("submit", function (evento) {
    evento.preventDefault();
    if (!abrir($("endereco").value)) {
      avisar("Esse não é um endereço do Lumina. Copie o que aparece abaixo do QR code, inteiro.");
    }
  });
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) pararCamera();
  });

  $("baixados").addEventListener("click", function () { location.href = "/"; });
  if (modo === "fora") {
    // Ha livros baixados neste celular: da para ler sem o computador.
    if (window.caches) {
      caches.has("lumina-casca-v1").then(function (tem) { $("baixados").hidden = !tem; })
        .catch(function () { /* sem livros guardados */ });
    }
    tentarEnderecoNovo();
    // O computador pode so ter demorado: quando a rede voltar, tenta de novo.
    window.addEventListener("online", function () { location.reload(); });
  }
})();
