"""App web servido em GET / pela API: enviar várias imagens e baixar as versões limpas.

Página única, sem CDN nem recurso externo (HTML, CSS e JS inline), funciona offline.
Conversa com a API por POST /limpar (multipart: arquivo, etapas) e GET /saude.
"""

HTML = r"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark light">
<meta name="referrer" content="no-referrer">
<title>Sem-Rastro · limpar imagens</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns=%27http://www.w3.org/2000/svg%27 viewBox=%270 0 32 32%27%3E%3Crect width=%2732%27 height=%2732%27 rx=%277%27 fill=%27%238ab4f8%27/%3E%3Cpath d=%27M9 17l5 5 9-11%27 stroke=%27%230b1020%27 stroke-width=%273.5%27 fill=%27none%27 stroke-linecap=%27round%27 stroke-linejoin=%27round%27/%3E%3C/svg%3E">
<style>
:root{--bg:#0f1115;--card:#171a21;--card2:#20242e;--borda:#2e3442;--txt:#e8eaed;--sub:#a0a6b0;--ok:#4cc38a;--alerta:#f2c94c;--erro:#ff7b6e;--acento:#8ab4f8;--acento-txt:#0b1020;--foco:#ffd54a}
@media (prefers-color-scheme: light){:root{--bg:#f4f5f7;--card:#fff;--card2:#eff1f4;--borda:#d5d9e0;--txt:#1b1e24;--sub:#5a616d;--ok:#18794e;--alerta:#8a5a00;--erro:#b42318;--acento:#1a5fd0;--acento-txt:#fff;--foco:#1a5fd0}}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:var(--bg);color:var(--txt)}
main{max-width:1100px;margin:0 auto;padding:28px 16px 32px}
.topo{display:flex;flex-wrap:wrap;gap:12px;align-items:flex-end;justify-content:space-between;margin-bottom:18px}
h1{margin:0;font-size:28px;letter-spacing:-.01em}
.sub{color:var(--sub);margin:2px 0 0}
.pilula{display:inline-flex;align-items:center;font-size:13px;padding:4px 12px;border-radius:999px;background:var(--card2);border:1px solid var(--borda);color:var(--sub)}
.pilula.alerta{color:var(--alerta);border-color:currentColor}
.card{background:var(--card);border:1px solid var(--borda);border-radius:14px;padding:18px;margin-bottom:16px}
.soltar{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:4px;min-height:150px;border:2px dashed var(--borda);border-radius:12px;padding:20px;text-align:center;cursor:pointer;transition:border-color .15s,background-color .15s}
.soltar:hover,.soltar.sobre{border-color:var(--acento);background:var(--card2)}
.soltar:focus-within{outline:3px solid var(--foco);outline-offset:2px}
.soltar strong{font-size:17px}
.soltar svg{width:34px;height:34px;color:var(--acento)}
.oculto{position:absolute!important;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
fieldset{border:0;padding:0;margin:16px 0 0;min-width:0}
legend{font-weight:600;margin-bottom:8px;padding:0}
.modos{display:grid;gap:10px;grid-template-columns:1fr 1fr}
@media(max-width:700px){.modos{grid-template-columns:1fr}}
.modo{display:flex;gap:10px;align-items:flex-start;padding:12px;border:1px solid var(--borda);border-radius:10px;background:var(--card2);cursor:pointer}
.modo:has(input:checked){border-color:var(--acento);box-shadow:inset 0 0 0 1px var(--acento)}
.modo input{margin-top:5px;accent-color:var(--acento)}
.modo b{display:block}
.modo small{display:block;color:var(--sub);font-size:13px;margin-top:2px}
.modo.indisponivel{opacity:.55;cursor:not-allowed}
.linha{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-top:14px}
.linha label{color:var(--sub)}
input[type=password]{font:inherit;color:var(--txt);background:var(--card2);border:1px solid var(--borda);border-radius:8px;padding:8px 12px;min-width:0;flex:1 1 220px;max-width:360px}
button,a.botao{font:inherit;font-weight:600;font-size:14px;border-radius:8px;padding:8px 14px;border:1px solid var(--borda);background:var(--card2);color:var(--txt);cursor:pointer;text-decoration:none;display:inline-flex;align-items:center;gap:6px;line-height:1.3}
button.primario,a.botao.primario{background:var(--acento);color:var(--acento-txt);border-color:transparent}
button:disabled{opacity:.5;cursor:not-allowed}
button:hover:not(:disabled),a.botao:hover{filter:brightness(1.08)}
:focus-visible{outline:3px solid var(--foco);outline-offset:2px}
.progresso{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-top:16px}
progress{flex:1 1 200px;height:10px;accent-color:var(--acento)}
.msg{margin:10px 0 0;font-size:14px}
.msg:empty{display:none}
.item-topo{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:12px;align-items:center}
@media(max-width:520px){.item-topo{grid-template-columns:auto minmax(0,1fr)}.item-topo .estado{grid-column:1/-1;justify-self:start}}
.miniaturas{display:flex;gap:6px}
.miniaturas img{width:56px;height:56px;object-fit:cover;border-radius:8px;background:var(--card2);border:1px solid var(--borda)}
.nome{font-weight:600;overflow-wrap:anywhere}
.detalhe{color:var(--sub);font-size:13px;overflow-wrap:anywhere}
.estado{font-size:13px;padding:3px 10px;border-radius:999px;border:1px solid currentColor;white-space:nowrap}
.estado.aguardando{color:var(--sub)}.estado.processando{color:var(--acento)}.estado.pronto{color:var(--ok)}.estado.atencao{color:var(--alerta)}.estado.erro{color:var(--erro)}
.barra{height:4px;border-radius:4px;background:var(--card2);overflow:hidden;margin-top:12px}
.barra i{display:block;height:100%;width:0;background:var(--acento);transition:width .2s}
.barra.indeterminada i{width:35%;animation:vai 1.2s ease-in-out infinite}
.barra.cheia i{width:100%}
.barra.ok i{background:var(--ok)}.barra.atencao i{background:var(--alerta)}.barra.erro i{background:var(--erro)}
@keyframes vai{0%{transform:translateX(-100%)}100%{transform:translateX(300%)}}
@media (prefers-reduced-motion: reduce){.barra.indeterminada i{animation:none;width:100%;opacity:.5}}
.comparar{margin-top:14px}
.comparador{position:relative;width:fit-content;max-width:100%;margin:10px auto 0;border-radius:10px;overflow:hidden;background:#000;touch-action:pan-y;user-select:none;-webkit-user-select:none;cursor:ew-resize}
.comparador img{display:block;width:auto;height:auto;max-width:100%;max-height:70vh;pointer-events:none}
.comparador img.depois{position:absolute;inset:0;width:100%;height:100%;max-height:none;object-fit:fill;clip-path:inset(0 0 0 var(--pos,50%))}
.comparador .divisoria{position:absolute;top:0;bottom:0;left:var(--pos,50%);width:2px;margin-left:-1px;background:#fff;box-shadow:0 0 0 1px rgba(0,0,0,.35);pointer-events:none}
.comparador .divisoria::after{content:"";position:absolute;top:50%;left:50%;width:30px;height:30px;margin:-15px 0 0 -15px;border-radius:50%;background:#fff;box-shadow:0 1px 4px rgba(0,0,0,.5)}
.comparador input[type=range]{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;pointer-events:none}
.comparador:focus-within{outline:3px solid var(--foco);outline-offset:2px}
.rotulo{position:absolute;top:8px;font-size:12px;padding:2px 8px;border-radius:6px;background:rgba(0,0,0,.65);color:#fff;pointer-events:none}
.rotulo.esq{left:8px}.rotulo.dir{right:8px}
.metricas{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px;margin-top:14px}
.m{background:var(--card2);border-radius:10px;padding:10px 12px;min-width:0}
.m b{display:block;font-size:15.5px;overflow-wrap:anywhere}
.m span{color:var(--sub);font-size:12.5px;overflow-wrap:anywhere}
.ok{color:var(--ok)}.alerta{color:var(--alerta)}.erro{color:var(--erro)}
.acoes{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}
.acoes:empty{display:none}
details>summary{cursor:pointer;color:var(--sub);margin-top:12px}
pre{white-space:pre-wrap;word-break:break-all;font-size:12px;max-height:360px;overflow:auto;background:var(--card2);padding:10px;border-radius:8px}
footer{color:var(--sub);font-size:12.5px;text-align:center;margin-top:28px;line-height:1.6}
</style>
</head>
<body>
<main>
<header class="topo">
<div>
<h1>Sem-Rastro</h1>
<p class="sub">Remove metadados, manifesto C2PA e marcas d’água invisíveis. As imagens são processadas neste servidor e não ficam guardadas.</p>
</div>
<span id="servidor" class="pilula" role="status">verificando servidor…</span>
</header>

<section class="card" aria-labelledby="t-enviar">
<h2 id="t-enviar" class="oculto">Enviar imagens</h2>
<label class="soltar" id="zona" for="arquivos">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 16V4m0 0-4 4m4-4 4 4"/><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/></svg>
<strong>Arraste imagens aqui ou clique para escolher</strong>
<span class="sub" id="limites">Várias de uma vez · PNG, JPEG, WebP, HEIC, TIFF, BMP ou GIF · até 12 MiB e 8 megapixels cada · também dá para colar (Ctrl+V)</span>
<input type="file" id="arquivos" class="oculto" accept="image/*,.heic,.heif" multiple>
</label>
<p id="aviso-entrada" class="msg alerta" role="alert"></p>

<fieldset>
<legend>Modo</legend>
<div class="modos">
<label class="modo"><input type="radio" name="modo" value="completo" id="modo-completo" checked><span><b>Completo (recomendado): metadados + C2PA + marcas d’água</b><small>Desalinha a geometria, regenera os pixels para apagar marcas invisíveis (TrustMark e afins) e confere o resultado. Leva alguns segundos por imagem.</small></span></label>
<label class="modo"><input type="radio" name="modo" value="rapido" id="modo-rapido"><span><b>Rápido: só metadados e C2PA</b><small>Regrava os pixels num PNG novo, sem EXIF, XMP nem manifesto C2PA. Não mexe em marcas d’água invisíveis.</small></span></label>
</div>
</fieldset>
<p id="aviso-modo" class="msg alerta"></p>

<form class="linha" id="form-token" autocomplete="off">
<label for="token">Token (opcional)</label>
<input type="password" id="token" autocomplete="off" spellcheck="false" placeholder="Só se o servidor exigir">
</form>

<div id="bloco-progresso" class="progresso" hidden>
<progress id="progresso" max="1" value="0" aria-label="Progresso da fila"></progress>
<span id="resumo" class="sub"></span>
</div>
<div class="linha">
<button type="button" id="zip" class="primario" disabled>Baixar todas (.zip)</button>
<button type="button" id="zip-relatorios" disabled title="Contêm a proveniência original: não compartilhe junto com as imagens">Baixar relatórios (.zip)</button>
<button type="button" id="limpar-lista" disabled>Limpar lista</button>
</div>
<p class="msg sub" id="aviso-relatorios">O ZIP das imagens leva só os PNGs, com nomes neutros (imagem-001.png…), porque o nome original também pode denunciar o gerador. Os relatórios ficam num ZIP à parte: eles contêm a proveniência original (assinante, gerador, se a imagem foi gerada por IA). Não os compartilhe junto com as imagens.</p>
</section>

<div id="anuncio" class="oculto" aria-live="polite" aria-atomic="true"></div>
<section id="lista" aria-label="Imagens na fila"></section>

<footer>
<p>Uso responsável: use só em imagens que você tem o direito de modificar. Remover sinais de proveniência não muda quem criou a imagem nem autoriza enganar alguém sobre a origem dela.</p>
<p>Sem-Rastro <span id="versao"></span> · funciona sem internet · trocar de modo vale para as próximas imagens da fila</p>
</footer>
</main>
<script>
'use strict';
(()=>{
const $=s=>document.querySelector(s);
function el(tag,props,...filhos){
  const e=document.createElement(tag);
  for(const[k,v]of Object.entries(props||{})){
    if(v===undefined||v===null||v===false)continue;
    if(k==='class')e.className=v;else if(k==='text')e.textContent=v;
    else if(k.startsWith('on'))e.addEventListener(k.slice(2),v);
    else e.setAttribute(k,v===true?'':String(v));
  }
  for(const f of filhos)if(f!=null)e.append(f);
  return e;
}
const MODOS={completo:'dessincronizar,cego,metadados',rapido:'metadados'};
const ESTADOS={ok:['Pronta','pronto'],processado_sem_confirmacao:['Pronta','pronto'],sinal_detectado:['Pronta, mas um sinal ainda foi detectado','atencao'],qualidade_abaixo_meta:['Pronta, qualidade abaixo da meta','atencao'],sem_alteracao:['Pronta, sem alteração nos pixels','atencao'],inconclusivo:['Inconclusiva','erro']};
const MARCAS={nao_executado:'não verificada',nao_detectado:'não detectada',detectado:'detectada',erro:'erro na leitura',indisponivel:'indisponível',invalido:'inválida'};
const ACEITOS=/\.(png|jpe?g|webp|heic|heif|tiff?|bmp|gif)$/i;
let limiteBytes=12*1024*1024;
const itens=[];let rodando=false;let seq=0;
const anunciar=t=>{$('#anuncio').textContent=t};
const tamanho=b=>b<1024?b+' B':b<1048576?Math.round(b/1024)+' KB':(b/1048576).toFixed(1)+' MB';
const num=(x,d=3)=>x==null||isNaN(x)?'—':Number(x).toFixed(d);
const texto=v=>v==null?'':typeof v==='object'?String(v.nome||v.name||v.titulo||JSON.stringify(v)):String(v);
/* início: nomes e conteúdo dos ZIPs */
/* Defesa extra para nomes de entrada do ZIP: sem barras, controles nem ponto inicial,
   para não haver entradas que saem da pasta ao ser extraído (zip slip). */
const base=n=>{n=String(n).replace(/[\\/:*?"<>|\x00-\x1f\x7f]/g,'_').replace(/^[.\s]+/,'');const i=n.lastIndexOf('.');return(i>0?n.slice(0,i):n)||'imagem'};
/* O nome original também é rastro ("ChatGPT Image…", "Gemini_Generated_Image…"):
   a saída recebe um nome neutro, sem o original nem sufixo que anuncie a limpeza. */
const nomeSaida=n=>'imagem-'+String(n).padStart(3,'0')+'.png';
const nomeRelatorio=it=>base(it.saida)+'-relatorio.json';
/* Imagens e relatórios nunca vão no mesmo ZIP: o relatório traz a proveniência original. */
function arquivosZip(lista,relatorios){
  const usados=new Set(),arqs=[],enc=new TextEncoder();
  const unico=n=>{let k=n,i=2;while(usados.has(k))k=n.replace(/(\.[^./]+)?$/,'-'+(i++)+'$1');usados.add(k);return k};
  for(const it of lista){
    if(relatorios&&it.rel)arqs.push({nome:unico(nomeRelatorio(it)),dados:enc.encode(JSON.stringify(it.rel,null,2))});
    else if(!relatorios&&it.png)arqs.push({nome:unico(base(it.saida)+'.png'),dados:it.png});
  }
  return arqs;
}
/* fim: nomes e conteúdo dos ZIPs */
const espera=ms=>new Promise(r=>setTimeout(r,ms));
const carimbo=()=>new Date().toISOString().slice(0,19).replace(/[:T]/g,'-');

/* Token opcional, lembrado só nesta aba (sessionStorage). */
const tok=$('#token');
$('#form-token').addEventListener('submit',e=>e.preventDefault());
try{tok.value=sessionStorage.getItem('semrastro.token')||''}catch(e){}
tok.addEventListener('input',()=>{try{if(tok.value)sessionStorage.setItem('semrastro.token',tok.value);else sessionStorage.removeItem('semrastro.token')}catch(e){}});

/* Estado do servidor: versão, GPU e etapas disponíveis. */
fetch('saude',{cache:'no-store'}).then(r=>r.ok?r.json():Promise.reject(r.status)).then(d=>{
  const p=$('#servidor'),avisos=[];
  if(d.limites&&d.limites.arquivo_bytes)limiteBytes=d.limites.arquivo_bytes;
  if(d.modos&&Array.isArray(d.modos.completo))MODOS.completo=d.modos.completo.join(',');
  if(d.modos&&Array.isArray(d.modos.rapido))MODOS.rapido=d.modos.rapido.join(',');
  const disp=new Set(d.etapas_disponiveis||[]);
  const faltam=MODOS.completo.split(',').filter(e=>!disp.has(e));
  if(faltam.length){
    const r=$('#modo-completo');r.disabled=true;r.closest('.modo').classList.add('indisponivel');$('#modo-rapido').checked=true;
    avisos.push('Modo completo indisponível neste servidor (faltam: '+faltam.join(', ')+').');
  }else if(!d.gpu)avisos.push('Sem GPU: o modo completo fica lento e pode passar do tempo limite.');
  $('#aviso-modo').textContent=avisos.join(' ');
  p.textContent='v'+d.versao+(d.gpu?' · GPU disponível':' · sem GPU: modo completo fica lento');
  p.classList.toggle('alerta',!d.gpu);
  $('#versao').textContent='v'+d.versao;
}).catch(()=>{const p=$('#servidor');p.textContent='servidor sem resposta';p.classList.add('alerta')});

/* Entrada: seletor, arrastar e soltar e colar. */
const zona=$('#zona'),inp=$('#arquivos');
inp.addEventListener('change',()=>{adicionar([...inp.files]);inp.value=''});
['dragenter','dragover'].forEach(t=>zona.addEventListener(t,()=>zona.classList.add('sobre')));
['dragleave','drop'].forEach(t=>zona.addEventListener(t,()=>zona.classList.remove('sobre')));
window.addEventListener('dragover',e=>e.preventDefault());
window.addEventListener('drop',e=>{e.preventDefault();zona.classList.remove('sobre');if(e.dataTransfer)adicionar([...e.dataTransfer.files])});
document.addEventListener('paste',e=>{const fs=[...((e.clipboardData&&e.clipboardData.files)||[])];if(fs.length){e.preventDefault();adicionar(fs)}});
window.addEventListener('beforeunload',e=>{if(itens.some(i=>i.estado==='aguardando'||i.estado==='processando')){e.preventDefault();e.returnValue=''}});

function adicionar(lista){
  const novos=lista.filter(f=>f&&((f.type||'').startsWith('image/')||ACEITOS.test(f.name||'')));
  const ignorados=lista.length-novos.length;
  const aviso=ignorados?ignorados+' arquivo(s) ignorado(s): não parecem imagens.':'';
  $('#aviso-entrada').textContent=aviso;
  for(const f of novos){const it=criar(f);itens.push(it);$('#lista').append(it.card)}
  if(novos.length)anunciar(novos.length+' imagem(ns) na fila. '+aviso);
  resumo();processar();
}

function criar(f){
  const id='i'+(++seq);
  const it={id,arquivo:f,nome:f.name||('imagem-'+seq+'.png'),estado:'aguardando',tentativas:0,r:{}};
  it.saida=nomeSaida(seq);
  it.urlOriginal=URL.createObjectURL(f);
  const r=it.r;
  r.miniA=el('img',{alt:'Original',src:it.urlOriginal,decoding:'async'});
  r.miniD=el('img',{alt:'Limpa',hidden:true,decoding:'async'});
  r.estado=el('span',{class:'estado aguardando',text:'Aguardando'});
  r.barra=el('div',{class:'barra','aria-hidden':'true'},el('i'));
  r.msg=el('p',{class:'msg'});
  r.resultado=el('div',{class:'resultado',hidden:true});
  r.acoes=el('div',{class:'acoes'});
  it.card=el('article',{class:'card item','aria-labelledby':'n-'+id},
    el('div',{class:'item-topo'},
      el('div',{class:'miniaturas'},r.miniA,r.miniD),
      el('div',{},el('div',{class:'nome',id:'n-'+id,text:it.nome}),el('div',{class:'detalhe',text:tamanho(f.size)+' → '+it.saida})),
      r.estado),
    r.barra,r.msg,r.resultado,r.acoes);
  if(f.size>limiteBytes)definir(it,'erro','erro','Erro','Arquivo acima do limite de '+tamanho(limiteBytes)+'.');
  else acoes(it);
  return it;
}

function definir(it,estado,classe,rotulo,msg){
  it.estado=estado;it.classe=classe;
  it.r.estado.className='estado '+classe;it.r.estado.textContent=rotulo;
  it.r.msg.className='msg '+(classe==='erro'?'erro':classe==='atencao'?'alerta':'');
  it.r.msg.textContent=msg||'';
  const b=it.r.barra;
  if(estado==='pronto'||estado==='erro'){b.className='barra cheia '+(classe==='pronto'?'ok':classe);b.firstChild.style.width=''}
  else if(estado==='aguardando'){b.className='barra';b.firstChild.style.width='0'}
  acoes(it);resumo();
}
function barra(it,pct){
  const b=it.r.barra;
  if(pct==null){b.className='barra indeterminada';b.firstChild.style.width=''}
  else{b.className='barra';b.firstChild.style.width=pct+'%'}
}

function acoes(it){
  const A=it.r.acoes;A.replaceChildren();
  if(it.urlLimpa)A.append(el('a',{class:'botao primario',href:it.urlLimpa,download:it.saida,text:'Baixar PNG'}));
  if(it.rel)A.append(el('button',{type:'button',text:'Baixar relatório',title:'Contém a proveniência original da imagem',onclick:()=>baixar(new Blob([JSON.stringify(it.rel,null,2)],{type:'application/json'}),nomeRelatorio(it))}));
  if(it.estado==='pronto'||(it.estado==='erro'&&it.arquivo.size<=limiteBytes))
    A.append(el('button',{type:'button',text:it.estado==='erro'?'Tentar de novo':'Processar de novo',title:'Usa o modo selecionado agora',onclick:()=>{it.tentativas=0;definir(it,'aguardando','aguardando','Aguardando');processar()}}));
  if(it.estado!=='processando')A.append(el('button',{type:'button',text:'Remover',onclick:()=>remover(it)}));
}

function remover(it){
  if(it.estado==='processando')return;
  const i=itens.indexOf(it);if(i>=0)itens.splice(i,1);
  URL.revokeObjectURL(it.urlOriginal);if(it.urlLimpa)URL.revokeObjectURL(it.urlLimpa);
  it.card.remove();resumo();
}
$('#limpar-lista').addEventListener('click',()=>{for(const it of [...itens])remover(it);if(!itens.length)seq=0;$('#aviso-entrada').textContent=''});

function resumo(){
  const total=itens.length,prontos=itens.filter(i=>i.estado==='pronto').length,erros=itens.filter(i=>i.estado==='erro').length,feitos=prontos+erros;
  const pg=$('#progresso');pg.max=Math.max(total,1);pg.value=feitos;
  $('#bloco-progresso').hidden=!total;
  $('#resumo').textContent=total?feitos+' de '+total+' concluída(s) · '+prontos+' pronta(s)'+(erros?' · '+erros+' com erro':''):'';
  $('#zip').disabled=!itens.some(i=>i.png);
  $('#zip-relatorios').disabled=!itens.some(i=>i.rel);
  $('#limpar-lista').disabled=!total;
}

/* Fila: uma imagem por vez (a API tem fila limitada). */
async function processar(){
  if(rodando)return;rodando=true;
  try{let it;while((it=itens.find(i=>i.estado==='aguardando')))await enviar(it)}
  finally{rodando=false}
  const p=itens.filter(i=>i.estado==='pronto').length,e=itens.filter(i=>i.estado==='erro').length;
  if(itens.length)anunciar('Fila concluída: '+p+' pronta(s)'+(e?', '+e+' com erro':'')+'.');
}

function enviar(it){
  return new Promise(res=>{
    const sel=document.querySelector('input[name=modo]:checked');
    const modo=sel?sel.value:'rapido';it.modo=modo;
    const fd=new FormData();fd.append('arquivo',it.arquivo,it.nome);fd.append('etapas',MODOS[modo]);
    const x=new XMLHttpRequest();x.open('POST','limpar');x.timeout=180000;
    try{if(tok.value)x.setRequestHeader('Authorization','Bearer '+tok.value)}
    catch(e){definir(it,'erro','erro','Erro','Token com caracteres inválidos.');res();return}
    const inicio=performance.now();let timer=null;
    definir(it,'processando','processando','Enviando…');barra(it,0);
    anunciar('Processando '+it.nome+'.');
    x.upload.onprogress=e=>{if(e.lengthComputable){const p=Math.round(e.loaded/e.total*100);barra(it,p);it.r.estado.textContent='Enviando '+p+'%'}};
    x.upload.onload=()=>{barra(it,null);const t=()=>{it.r.estado.textContent='Processando… '+Math.round((performance.now()-inicio)/1000)+' s'};t();timer=setInterval(t,1000)};
    const fim=()=>{clearInterval(timer);it.segundos=(performance.now()-inicio)/1000};
    x.onload=()=>{fim();res(tratar(it,x.status,x.responseText))};
    x.onerror=()=>{fim();definir(it,'erro','erro','Erro','Falha de conexão com o servidor.');anunciar(it.nome+': erro.');res()};
    x.ontimeout=()=>{fim();definir(it,'erro','erro','Erro','O servidor não respondeu a tempo.');anunciar(it.nome+': erro.');res()};
    x.send(fd);
  });
}

async function tratar(it,status,corpo){
  let d=null;try{d=JSON.parse(corpo)}catch(e){}
  if(status===200&&d&&d.imagem_png_base64){
    const bin=atob(d.imagem_png_base64),u=new Uint8Array(bin.length);
    for(let i=0;i<bin.length;i++)u[i]=bin.charCodeAt(i);
    it.png=u;it.rel=d.relatorio||{};
    if(it.urlLimpa)URL.revokeObjectURL(it.urlLimpa);
    it.urlLimpa=URL.createObjectURL(new Blob([u],{type:'image/png'}));
    const[rot,cls]=ESTADOS[it.rel.estado]||['Pronta','pronto'];
    mostrar(it);
    definir(it,'pronto',cls,rot,cls==='atencao'?explicar(it.rel):'');
    anunciar(it.nome+': '+rot.toLowerCase()+'.');
    return;
  }
  if(status===429&&it.tentativas<5){
    it.tentativas++;
    definir(it,'aguardando','aguardando','Aguardando vaga…',((d&&typeof d.detail==='string')?d.detail:'Servidor ocupado')+' Nova tentativa em instantes.');
    await espera(6000*it.tentativas);
    return;
  }
  const det=d&&d.detail;
  let msg=typeof det==='string'?det:Array.isArray(det)?det.map(x=>x&&x.msg?x.msg:JSON.stringify(x)).join('; '):'Resposta inesperada do servidor';
  if(status===401||status===403)msg+=' Preencha o token acima, se o servidor exigir.';
  let rotulo='Erro';
  it.png=null;if(it.urlLimpa){URL.revokeObjectURL(it.urlLimpa);it.urlLimpa=null}
  it.r.miniD.hidden=true;
  if(d&&d.relatorio){
    it.rel=d.relatorio;mostrar(it);
    if(it.rel.estado==='inconclusivo'){rotulo='Inconclusiva';msg='A verificação final não chegou a uma conclusão, então nenhuma imagem foi devolvida. Veja o relatório.'}
  }
  definir(it,'erro','erro',rotulo,msg+' (HTTP '+status+')');
  anunciar(it.nome+': '+rotulo.toLowerCase()+'.');
}

function explicar(rel){
  if(rel.estado==='sinal_detectado')return'Uma marca d’água ainda foi lida na saída. Tente processar de novo no modo completo.';
  if(rel.estado==='qualidade_abaixo_meta')return'A limpeza alterou a imagem mais do que a meta de qualidade.';
  if(rel.estado==='sem_alteracao')return'Os pixels saíram idênticos; só a estrutura do arquivo foi regravada.';
  return'';
}

function mostrar(it){
  const R=it.r.resultado;R.replaceChildren();R.hidden=false;
  if(it.urlLimpa){
    it.r.miniD.src=it.urlLimpa;it.r.miniD.hidden=false;
    const det=el('details',{class:'comparar'},el('summary',{text:'Comparar original × limpa'}),comparador(it));
    if(itens.length<=3)det.open=true;
    R.append(det);
  }
  R.append(metricas(it));
  R.append(el('details',{},el('summary',{text:'Relatório completo (JSON)'}),el('pre',{text:JSON.stringify(it.rel,null,2)})));
}

function comparador(it){
  const c=el('div',{class:'comparador'});
  const rng=el('input',{type:'range',min:0,max:100,step:1,value:50,'aria-label':'Divisória: à esquerda a original, à direita a limpa'});
  const pos=v=>{c.style.setProperty('--pos',v+'%');rng.value=Math.round(v);rng.setAttribute('aria-valuetext',Math.round(v)+'% original')};
  rng.addEventListener('input',()=>pos(Number(rng.value)));
  let arrastando=false;
  const mover=e=>{const q=c.getBoundingClientRect();if(q.width)pos(Math.max(0,Math.min(100,(e.clientX-q.left)/q.width*100)))};
  c.addEventListener('pointerdown',e=>{arrastando=true;try{c.setPointerCapture(e.pointerId)}catch(_){}mover(e);rng.focus({preventScroll:true})});
  c.addEventListener('pointermove',e=>{if(arrastando)mover(e)});
  const parar=()=>{arrastando=false};
  c.addEventListener('pointerup',parar);c.addEventListener('pointercancel',parar);
  c.append(el('img',{src:it.urlOriginal,alt:'Original'}),el('img',{src:it.urlLimpa,alt:'Limpa',class:'depois'}),
    el('div',{class:'divisoria','aria-hidden':'true'}),el('span',{class:'rotulo esq',text:'Original','aria-hidden':'true'}),
    el('span',{class:'rotulo dir',text:'Limpa','aria-hidden':'true'}),rng);
  pos(50);
  return c;
}

function cartao(rotulo,valor,cls,extra){
  return el('div',{class:'m'},el('b',{class:cls||'',text:valor}),el('span',{text:rotulo+(extra?' · '+extra:'')}));
}
const FONTES=[[/composite.*trainedAlgorithmic/i,'editado com IA'],[/trainedAlgorithmicMedia/i,'gerado por IA'],[/algorithmicallyEnhanced/i,'aprimorado por algoritmo'],[/algorithmicMedia/i,'gerado por algoritmo'],[/compositeSynthetic/i,'composição com elementos sintéticos'],[/compositeCapture/i,'composição de fotos'],[/computationalCapture/i,'foto computacional'],[/digitalCapture/i,'foto de câmera'],[/screenCapture/i,'captura de tela'],[/digitalArt/i,'arte digital'],[/virtualRecording/i,'gravação virtual'],[/dataDrivenMedia/i,'gerado a partir de dados'],[/minorHumanEdits/i,'pequenas edições humanas'],[/humanEdits/i,'editado por pessoa'],[/negativeFilm|positiveFilm|\/print$/i,'digitalização']];
function tipoFonte(t){
  if(!t)return'';const s=texto(t);
  for(const[re,nome]of FONTES)if(re.test(s))return nome;
  return s.split('/').pop();
}
const LEITURA_C2PA={detectado:['presente na entrada','alerta'],nao_detectado:['não encontrado',''],invalido:['manifesto inválido','alerta'],remoto:['manifesto remoto (não buscado)','alerta'],erro:['não foi possível ler',''],indisponivel:['leitor C2PA indisponível','']};
function cartaoC2paOriginal(rel){
  const p=rel.proveniencia_original;
  if(p&&typeof p==='object'){
    const tfp=tipoFonte(p.tipo_fonte||p.digital_source_type);
    if(p.presente===false||p.c2pa===false||p.estado==='nao_detectado')return cartao('C2PA original','não encontrado','',tfp?'metadados dizem: '+tfp:'');
    if(p.estado&&p.estado!=='detectado'&&LEITURA_C2PA[p.estado])return cartao('C2PA original',LEITURA_C2PA[p.estado][0],LEITURA_C2PA[p.estado][1],tfp?'metadados dizem: '+tfp:'');
    const ass=texto(p.assinante||p.emissor||p.signer||p.issuer),ger=texto(p.gerador||p.claim_generator||p.software);
    const tf=tipoFonte(p.tipo_fonte||p.digital_source_type);
    let v=ass?'Assinado por '+ass:'Manifesto presente';if(tf)v+=' — '+tf;
    return cartao('C2PA original',v,'alerta',ger?'gerador: '+ger:'');
  }
  const c=rel.c2pa_entrada;
  if(c&&c.estado){
    const[v,cls]=LEITURA_C2PA[c.estado]||[c.estado,''];
    return cartao('C2PA original',v,cls);
  }
  return cartao('C2PA original','não informado','','veja os metadados da entrada');
}
function cartaoMarcas(rel){
  const t=(rel.trustmark_final||{}).estado,w=(rel.dwt_final||{}).estado;
  const nome=e=>MARCAS[e]||e||'—';
  let v,cls='',extra='TrustMark: '+nome(t)+' · DWT: '+nome(w);
  if(t==='detectado'||w==='detectado'){v=[t==='detectado'?'TrustMark':'',w==='detectado'?'DWT':''].filter(Boolean).join(' e ')+' detectada';cls='erro'}
  else if(t==='nao_detectado'&&w==='nao_detectado'){v='nenhuma detectada';cls='ok'}
  else if((!t||t==='nao_executado')&&(!w||w==='nao_executado')){v='não verificadas';extra='só no modo completo'}
  else{v='leitura incompleta';cls='alerta'}
  return cartao('Marcas d’água na saída',v,cls,extra);
}
function metadadosEntrada(rel){
  const p=rel.proveniencia_original,lista=[...((rel.antes||{}).chaves||[])];
  const mesmo={icc:'icc_profile'};
  if(p&&typeof p==='object'&&Array.isArray(p.metadados))for(const m of p.metadados){const k=mesmo[m]||m;if(!lista.includes(k))lista.push(k)}
  return lista;
}
function metricas(it){
  const rel=it.rel||{},q=rel.qualidade||{},depois=rel.depois||{},fin=rel.arquivo_final;
  const g=el('div',{class:'metricas'});
  g.append(cartaoC2paOriginal(rel));
  const chA=metadadosEntrada(rel);
  g.append(cartao('Metadados na entrada',chA.length?chA.join(', '):'nenhum',chA.length?'alerta':''));
  if(fin){
    const restos=[...new Set([...(fin.achados||[]),...(depois.chaves||[])])];
    g.append(cartao('C2PA e metadados na saída',restos.length?restos.join(', '):'nenhum',restos.length||!fin.limpo?'erro':'ok'));
  }
  g.append(cartao('SSIM (1 = idêntica)',num(q.ssim),q.atingiu_meta===false?'alerta':'',q.meta_ssim!=null?'meta > '+num(q.meta_ssim,2):''));
  g.append(cartao('LPIPS (0 = idêntica)',num(q.lpips),'',q.lpips==null?'só no modo completo':(q.meta_lpips!=null?'meta ≤ '+num(q.meta_lpips,2):'')));
  g.append(cartaoMarcas(rel));
  const[rot,cls]=ESTADOS[rel.estado]||[rel.estado||'—',''];
  g.append(cartao('Estado',rot,{pronto:'ok',atencao:'alerta',erro:'erro'}[cls]||'',(it.modo==='completo'?'modo completo':'modo rápido')+(it.segundos?' · '+it.segundos.toFixed(1)+' s':'')));
  return g;
}

/* ZIP mínimo (método STORE, sem compressão) com CRC32 próprio. */
const TABELA=(()=>{const t=new Uint32Array(256);for(let n=0;n<256;n++){let c=n;for(let k=0;k<8;k++)c=c&1?0xEDB88320^(c>>>1):c>>>1;t[n]=c>>>0}return t})();
function crc32(b){let c=0xFFFFFFFF;for(let i=0;i<b.length;i++)c=TABELA[(c^b[i])&255]^(c>>>8);return(c^0xFFFFFFFF)>>>0}
function zip(arqs){
  const enc=new TextEncoder(),partes=[],central=[];let off=0;
  const d=new Date();
  const hora=(d.getHours()<<11)|(d.getMinutes()<<5)|(d.getSeconds()>>1);
  const data=((d.getFullYear()-1980)<<9)|((d.getMonth()+1)<<5)|d.getDate();
  for(const a of arqs){
    const nome=enc.encode(a.nome),crc=crc32(a.dados),n=a.dados.length;
    const l=new DataView(new ArrayBuffer(30));
    l.setUint32(0,0x04034b50,true);l.setUint16(4,20,true);l.setUint16(6,0x0800,true);l.setUint16(8,0,true);
    l.setUint16(10,hora,true);l.setUint16(12,data,true);l.setUint32(14,crc,true);l.setUint32(18,n,true);l.setUint32(22,n,true);
    l.setUint16(26,nome.length,true);l.setUint16(28,0,true);
    partes.push(l,nome,a.dados);
    const c=new DataView(new ArrayBuffer(46));
    c.setUint32(0,0x02014b50,true);c.setUint16(4,20,true);c.setUint16(6,20,true);c.setUint16(8,0x0800,true);c.setUint16(10,0,true);
    c.setUint16(12,hora,true);c.setUint16(14,data,true);c.setUint32(16,crc,true);c.setUint32(20,n,true);c.setUint32(24,n,true);
    c.setUint16(28,nome.length,true);c.setUint16(30,0,true);c.setUint16(32,0,true);c.setUint16(34,0,true);c.setUint16(36,0,true);
    c.setUint32(38,0,true);c.setUint32(42,off,true);
    central.push(c,nome);
    off+=30+nome.length+n;
    if(off>0xFFFFFFFF||arqs.length>0xFFFF)throw new Error('ZIP grande demais');
  }
  const tam=central.reduce((s,p)=>s+p.byteLength,0);
  const f=new DataView(new ArrayBuffer(22));
  f.setUint32(0,0x06054b50,true);f.setUint16(4,0,true);f.setUint16(6,0,true);f.setUint16(8,arqs.length,true);f.setUint16(10,arqs.length,true);
  f.setUint32(12,tam,true);f.setUint32(16,off,true);f.setUint16(20,0,true);
  return new Blob([...partes,...central,f],{type:'application/zip'});
}
function baixar(blob,nome){
  const u=URL.createObjectURL(blob),a=el('a',{href:u,download:nome,hidden:true});
  document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),60000);
}
function baixarZip(relatorios){
  const arqs=arquivosZip(itens,relatorios);
  if(!arqs.length)return;
  const tipo=relatorios?'relatorios':'imagens';
  try{baixar(zip(arqs),tipo+'-'+carimbo()+'.zip');anunciar('ZIP gerado com '+arqs.length+(relatorios?' relatório(s).':' imagem(ns).'))}
  catch(err){$('#aviso-entrada').textContent='Não foi possível gerar o ZIP: '+err.message}
}
$('#zip').addEventListener('click',()=>baixarZip(false));
$('#zip-relatorios').addEventListener('click',()=>baixarZip(true));
})();
</script>
</body>
</html>
"""
