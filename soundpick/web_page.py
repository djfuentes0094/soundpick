PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>soundpick</title>
<style>
:root{--bg:#14161a;--panel:#1d2025;--line:#2b3037;--text:#e8eaed;--dim:#9aa0a8;--accent:#6ea8fe;--ok:#5fd18a;--warn:#f0b35a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.45 system-ui,sans-serif}
header{display:flex;align-items:center;gap:18px;padding:14px 20px;border-bottom:1px solid var(--line);flex-wrap:wrap}
h1{font-size:18px;margin:0;letter-spacing:.3px}nav button{background:none;border:0;color:var(--dim);padding:6px 10px;font:inherit;cursor:pointer;border-bottom:2px solid transparent}
nav button.on{color:var(--text);border-color:var(--accent)}
main{max-width:860px;margin:0 auto;padding:18px}
form{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
input[type=text]{flex:1 1 320px;background:var(--panel);border:1px solid var(--line);color:var(--text);padding:11px 12px;border-radius:8px;font:inherit}
select,button{font:inherit}select{background:var(--panel);color:var(--text);border:1px solid var(--line);padding:10px;border-radius:8px}
.btn{background:var(--accent);color:#08121f;border:0;border-radius:8px;padding:10px 16px;font-weight:600;cursor:pointer}
.btn.ghost{background:var(--panel);color:var(--text);border:1px solid var(--line);font-weight:500}
.btn:disabled{opacity:.5;cursor:default}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px;margin-top:16px}
.card h2{margin:0 0 4px;font-size:18px}.sub{color:var(--dim);font-size:13px}
.badge{display:inline-block;font-size:12px;padding:2px 8px;border-radius:99px;background:#262b32;color:var(--dim);margin-right:6px}
.pickTag{color:var(--ok);font-weight:700;font-size:12px;letter-spacing:.8px}
ul{margin:8px 0;padding-left:18px}li.why{color:var(--text)}li.warn{color:var(--warn)}
audio{width:100%;margin:10px 0}.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:6px}
.chips button{background:#242830;border:1px solid var(--line);color:var(--dim);border-radius:99px;padding:5px 11px;cursor:pointer}
.chips button:hover{color:var(--text);border-color:var(--accent)}
.bk{display:grid;grid-template-columns:1fr auto;gap:6px 12px;align-items:center;padding:12px 0;border-top:1px solid var(--line)}
.bk audio{grid-column:1/-1;margin:2px 0;height:34px}
#toast{position:fixed;bottom:18px;left:50%;transform:translateX(-50%);background:#233a2c;border:1px solid var(--ok);padding:10px 16px;border-radius:10px;display:none;max-width:90vw}
.empty{color:var(--dim);text-align:center;padding:40px 10px}
input.name{flex:0 1 220px;padding:9px 10px}
</style></head><body>
<header><h1>🔊 soundpick</h1>
<nav><button id="tFind" class="on">Find a sound</button><button id="tGame">Picked</button></nav></header>
<main>
<div id="vFind">
 <form id="q">
  <input type="text" id="text" placeholder="Describe it: heavy wooden door creak · tense dark ambient loop · punchy shotgun blast" autofocus>
  <select id="kind"><option value="auto">auto</option><option value="sfx">sound effect</option><option value="music">music</option><option value="ambience">ambience</option></select>
  <label class="sub"><input type="checkbox" id="loop"> loop</label>
  <button class="btn" id="go">Find</button>
 </form>
 <div id="status" class="sub" style="margin-top:10px"></div>
 <div id="result"></div>
</div>
<div id="vGame" hidden></div>
</main><div id="toast"></div>
<script>
const HOSTED=false;
const $=s=>document.querySelector(s);let view=null;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function api(path,body){const r=await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
 const j=await r.json();if(!r.ok||j.error)throw new Error(j.error||r.statusText);return j}
function toast(m){const t=$('#toast');t.textContent=m;t.style.display='block';clearTimeout(t._t);t._t=setTimeout(()=>t.style.display='none',4500)}
const slug=s=>(s||'sound').toLowerCase().replace(/[^a-z0-9]+/g,'_').replace(/^_|_$/g,'').slice(0,40)||'sound';
const aud=(sid,id)=>`/audio/s/${sid}/${encodeURIComponent(id)}`;
function badges(v){return `<span class="badge">${esc(v.source)}</span><span class="badge">${v.duration}s</span><span class="badge">${esc(v.license)}</span>`}
function notes(v){return (v.reasons||[]).map(r=>`<li class="why">${esc(r)}</li>`).join('')+(v.warnings||[]).map(r=>`<li class="warn">${esc(r)}</li>`).join('')}
const CHIPS=['darker','brighter','less bass','more bass','punchier','softer','shorter','longer','smoother','grittier','quieter','louder'];
function render(){
 const el=$('#result');if(!view){el.innerHTML='';return}
 const n=(view.notes||[]).map(x=>`<div class="sub">${esc(x)}</div>`).join('');
 if(!view.pick){el.innerHTML=`<div class="empty">No more options.<br>Try different words or refine.</div>${n}`;return}
 const p=view.pick,sid=view.session;
 el.innerHTML=`<div class="card"><span class="pickTag">★ BEST PICK</span><h2>${esc(p.title)}</h2>
  <div>${badges(p)}</div><ul>${notes(p)}</ul>
  <audio controls preload="auto" src="${aud(sid,p.id)}"></audio>
  <div class="row"><input type="text" class="name" id="nm" value="${esc(slug(view.query))}" title="name used in your game">
   <button class="btn" id="use">${HOSTED?"Download":"Use this"}</button><button class="btn ghost" id="nx">Not this one →</button></div>
  <div class="row chips" style="margin-top:12px"><span class="sub">Tweak:</span>${CHIPS.map(c=>`<button data-c="${c}">${c}</button>`).join('')}</div>
  <div class="row"><input type="text" id="rf" class="name" style="flex:1 1 220px" placeholder="or type: more menacing, less echo…"><button class="btn ghost" id="rfb">Refine</button></div></div>
  ${view.backups.length?`<div class="card"><div class="sub">Backups, ready if you don't like the pick</div>${view.backups.map((b,i)=>`
   <div class="bk"><div><b>${esc(b.title)}</b><div>${badges(b)}</div><ul>${notes(b)}</ul></div>
    <button class="btn ghost" data-use="${i+1}">Use instead</button><audio controls preload="none" src="${aud(sid,b.id)}"></audio></div>`).join('')}</div>`:''}${n}`;
 $('#use').onclick=()=>accept(0);$('#nx').onclick=()=>act('/api/next');
 document.querySelectorAll('[data-use]').forEach(b=>b.onclick=()=>accept(+b.dataset.use));
 document.querySelectorAll('[data-c]').forEach(b=>b.onclick=()=>act('/api/refine',{text:b.dataset.c}));
 $('#rfb').onclick=()=>{const t=$('#rf').value.trim();if(t)act('/api/refine',{text:t})};
}
async function act(path,extra){try{$('#status').textContent='Working…';view=await api(path,{session:view.session,...(extra||{})});$('#status').textContent='';render()}catch(e){$('#status').textContent=e.message}}
async function accept(choice){const name=($('#nm')||{}).value||slug(view.query);
 try{const r=await api('/api/accept',{session:view.session,name:slug(name),choice});
  if(HOSTED){const a=document.createElement('a');a.href='/download/'+encodeURIComponent(r.name);a.download='';document.body.appendChild(a);a.click();a.remove();toast(`Downloading ${r.relative_file.split('/').pop()} (loudness-matched)`)}
  else toast(`Saved ${r.relative_file} · ${r.backups.length} backups kept`)}catch(e){toast(e.message)}}
$('#q').onsubmit=async e=>{e.preventDefault();const text=$('#text').value.trim();if(!text)return;$('#go').disabled=true;$('#status').textContent='Searching and listening… (the first run on a big library takes longer)';
 try{view=await api('/api/find',{text,kind:$('#kind').value,loop:$('#loop').checked||null});$('#status').textContent='';render()}catch(er){$('#status').textContent=er.message}$('#go').disabled=false};
function tab(w){$('#vFind').hidden=w!=='f';$('#vGame').hidden=w==='f';$('#tFind').className=w==='f'?'on':'';$('#tGame').className=w==='f'?'':'on';if(w!=='f')loadGame()}
$('#tFind').onclick=()=>tab('f');$('#tGame').onclick=()=>tab('g');
async function loadGame(){const m=await api('/api/manifest'),el=$('#vGame'),names=Object.keys(m);
 if(!names.length){el.innerHTML='<div class="empty">Nothing saved yet. Find a sound and press “Use this”.</div>';return}
 const t=Date.now();
 el.innerHTML=names.map(n=>{const e=m[n];return `<div class="card"><h2>${esc(n)}</h2><div class="sub">${esc(e.kind)} · “${esc(e.query)}” · ${esc(e.file)}</div>
  <div class="sub" style="margin-top:8px">In use: <b>${esc(e.chosen.title)}</b> ${badges(e.chosen)}</div>
  <audio controls preload="none" src="/audio/m/${encodeURIComponent(n)}/-1?t=${t}"></audio>
  <a class="btn ghost" style="text-decoration:none;display:inline-block" href="/download/${encodeURIComponent(n)}" download>Download</a>
  ${e.backups.map((b,i)=>`<div class="bk"><div><b>${esc(b.title)}</b><div>${badges(b)}</div></div>
   <button class="btn ghost" data-n="${esc(n)}" data-i="${i}">Use this one</button>
   <audio controls preload="none" src="/audio/m/${encodeURIComponent(n)}/${i}"></audio></div>`).join('')}</div>`}).join('');
 el.querySelectorAll('[data-n]').forEach(b=>b.onclick=async()=>{try{await api('/api/swap',{name:b.dataset.n,to:+b.dataset.i});toast('Swapped. Your game now uses the new sound.');loadGame()}catch(e){toast(e.message)}})}
</script></body></html>"""
