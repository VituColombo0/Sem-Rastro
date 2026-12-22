"""Página de demonstração servida em GET / pela API."""

HTML = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sem-Rastro</title>
<style>
:root{--bg:#0f1115;--card:#181b22;--txt:#e8eaed;--sub:#9aa0a6;--ok:#34a853;--alerta:#fbbc04;--erro:#ea4335;--acento:#8ab4f8}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,sans-serif;background:var(--bg);color:var(--txt)}
main{max-width:1100px;margin:0 auto;padding:32px 20px}
h1{margin:0 0 4px;font-size:28px}p.sub{margin:0 0 24px;color:var(--sub)}
.card{background:var(--card);border-radius:12px;padding:20px;margin-bottom:20px}
form{display:flex;flex-wrap:wrap;gap:12px;align-items:center}
select,input,button{font:inherit;color:var(--txt);background:#232733;border:1px solid #333a48;border-radius:8px;padding:8px 12px}
button{background:var(--acento);color:#0f1115;border:0;font-weight:600;cursor:pointer}button:disabled{opacity:.5;cursor:wait}
.lado{display:grid;grid-template-columns:1fr 1fr;gap:16px}@media(max-width:700px){.lado{grid-template-columns:1fr}}
figure{margin:0}figure img{width:100%;border-radius:8px;background:#000}figcaption{color:var(--sub);margin-top:6px}
.metricas{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px}
.m{background:#232733;border-radius:8px;padding:12px}.m b{display:block;font-size:20px}.m span{color:var(--sub);font-size:13px}
.ok{color:var(--ok)}.alerta{color:var(--alerta)}.erro{color:var(--erro)}
details pre{white-space:pre-wrap;word-break:break-all;font-size:12px;max-height:400px;overflow:auto}
a.baixar{color:var(--acento)}
</style>
</head>
<body><main>
<h1>Sem-Rastro</h1>
<p class="sub">Remove metadados, manifesto C2PA e marcas d'água invisíveis de imagens. Use apenas imagens que você pode modificar.</p>
<div class="card">
<form id="f">
<input type="file" id="arquivo" accept="image/*" required>
<select id="etapas">
<option value="garantido">Completo (geometria + regeneração + metadados)</option>
<option value="ruido_camera,metadados">Rápido (ruído + metadados)</option>
<option value="metadados">Só metadados</option>
</select>
<input type="password" id="token" placeholder="Token (se configurado)">
<button id="ir">Limpar</button>
<span id="status" class="sub"></span>
</form>
</div>
<div id="res" hidden>
<div class="card lado">
<figure><img id="antes" alt="Original"><figcaption>Original</figcaption></figure>
<figure><img id="depois" alt="Limpa"><figcaption>Limpa · <a id="baixar" class="baixar" download="sem-rastro.png">baixar PNG</a></figcaption></figure>
</div>
<div class="card"><div class="metricas" id="metricas"></div></div>
<div class="card"><details><summary>Relatório completo (JSON)</summary><pre id="json"></pre></details></div>
</div>
<script>
const $=id=>document.getElementById(id);
function m(t,v,cls){return `<div class="m"><b class="${cls||''}">${v}</b><span>${t}</span></div>`}
function n(x,d=3){return x==null?'—':Number(x).toFixed(d)}
$('f').onsubmit=async e=>{
  e.preventDefault();const arq=$('arquivo').files[0];if(!arq)return;
  $('ir').disabled=true;$('status').textContent='Processando… (o modo completo leva alguns segundos)';
  $('antes').src=URL.createObjectURL(arq);
  const fd=new FormData();fd.append('arquivo',arq);fd.append('etapas',$('etapas').value);
  const h={};if($('token').value)h['Authorization']='Bearer '+$('token').value;
  try{
    const r=await fetch('limpar',{method:'POST',body:fd,headers:h});const d=await r.json();
    if(!r.ok&&!d.relatorio)throw new Error(d.detail||('HTTP '+r.status));
    const rel=d.relatorio,q=rel.qualidade||{},a=rel.antes||{},dep=rel.depois||{};
    if(d.imagem_png_base64){const u='data:image/png;base64,'+d.imagem_png_base64;$('depois').src=u;$('baixar').href=u}
    const chaves=o=>Object.entries(o).filter(([k,v])=>v&&v!==0&&!(Array.isArray(v)&&!v.length)).map(([k])=>k);
    const ant=chaves(a),dp=chaves(dep);
    const est={processado_sem_confirmacao:['Processada','ok'],ok:['Processada','ok'],sinal_detectado:['Sinal ainda detectado','alerta'],qualidade_abaixo_meta:['Qualidade abaixo da meta','alerta'],inconclusivo:['Inconclusivo','erro'],sem_alteracao:['Sem alteração','alerta']}[rel.estado]||[rel.estado,''];
    $('metricas').innerHTML=
      m('Resultado',est[0],est[1])+
      m('Metadados antes',ant.length?ant.join(', '):'nenhum')+
      m('Metadados depois',dp.length?dp.join(', '):'nenhum',dp.length?'erro':'ok')+
      m('Arquivo final limpo',rel.arquivo_final&&rel.arquivo_final.limpo?'sim':'não',rel.arquivo_final&&rel.arquivo_final.limpo?'ok':'erro')+
      m('SSIM (1 = idêntica)',n(q.ssim))+m('LPIPS (0 = idêntica)',n(q.lpips))+
      m('TrustMark na saída',(rel.trustmark_final||{}).estado||'—')+m('DWT na saída',(rel.dwt_final||{}).estado||'—');
    $('json').textContent=JSON.stringify(rel,null,2);$('res').hidden=false;$('status').textContent='';
  }catch(err){$('status').innerHTML='<span class="erro">Erro: '+err.message+'</span>'}
  finally{$('ir').disabled=false}
};
</script>
</main></body></html>
"""
