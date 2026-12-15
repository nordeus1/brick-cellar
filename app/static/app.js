function toast(msg){const t=document.getElementById('toast');t.textContent=msg;t.classList.add('on');setTimeout(()=>t.classList.remove('on'),2200)}
function popup(title,lines,autoclose){
  const d=document.getElementById('popup');document.getElementById('popup-title').textContent=title;
  const ul=document.getElementById('popup-lines');ul.innerHTML='';
  for(const l of lines){const li=document.createElement('li');li.textContent=l;ul.appendChild(li)}
  if(!d.open)d.showModal();clearTimeout(popup.t);if(autoclose)popup.t=setTimeout(()=>d.open&&d.close(),autoclose)}
async function api(method,url,body){
  const r=await fetch(url,{method,headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
  if(!r.ok){let m=r.statusText;try{m=(await r.json()).detail||m}catch(e){}toast('Error: '+m);throw new Error(m)}
  return r.json()}
async function addItem(kind,id,btn){
  const cond=(btn.closest('.card,.detail')?.querySelector('select.cond')?.value)||'new';
  const r=await api('POST','/api/collection',{kind,item_id:id,quantity:1,condition:cond});
  popup('Added to your collection',[(r.name||id)+' · '+cond+' · you now own ×'+r.quantity],2500);
  const card=btn.closest('.card');const b=card?.querySelector('.badge');if(b){b.hidden=false;b.textContent='Owned'}
  if(card&&card.classList.contains('tile')){card.remove()}}
async function patchItem(id,body){await api('PATCH','/api/collection/'+id,body);location.reload()}
async function delItem(id){if(confirm('Remove from collection?')){await api('DELETE','/api/collection/'+id);location.reload()}}
async function setPrice(id,cur){const v=prompt('Manual price ('+cur+'):');if(v===null||isNaN(parseFloat(v)))return;patchItem(id,{manual_price:parseFloat(v)})}
async function refreshPrices(){try{const r=await api('POST','/api/prices/refresh');toast('Price refresh started');setTimeout(()=>location.reload(),5000)}catch(e){}}
async function setCurrency(c){
  const r=await fetch('/api/settings/currency',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({currency:c})});
  if(r.ok){location.reload();return}
  let m=r.statusText;try{m=(await r.json()).detail||m}catch(e){}
  popup('Currency not changed',[m]);document.getElementById('popup').addEventListener('close',()=>location.reload(),{once:true})}
async function checkCheapest(n){n=(n||'').trim();if(!n)return;try{const r=await api('POST','/api/cheapest/check?set_num='+encodeURIComponent(n));toast('Cheapest: '+r.value.toFixed(2)+' '+r.currency);setTimeout(()=>location.reload(),900)}catch(e){}}
async function fetchPL(btn){const sets=JSON.parse(btn.dataset.sets);const r=await api('POST','/api/cheapest/batch',{set_nums:sets});
  toast('Fetching '+r.count+' prices, about '+r.count+' s…');setTimeout(()=>location.reload(),Math.min(r.count*1200+1500,60000))}
async function addSetFigs(sn,btn){const cond=btn.closest('p,.foot,.addall').querySelector('select.cond').value;
  const r=await api('POST','/api/collection/set-minifigs',{set_num:sn,condition:cond});
  showBulk(r)}
function showBulk(r){const lines=r.names.length?r.names.map(n=>'+ '+n):['Nothing new: all minifigures were already in your collection'];
  if(r.already_owned)lines.push(r.already_owned+' already owned (skipped)');
  popup('Added '+r.added+' minifigure'+(r.added==1?'':'s'),lines);
  document.getElementById('popup').addEventListener('close',()=>location.reload(),{once:true})}
async function addSeries(id,btn){const c=await api('POST','/api/collection/series-minifigs',{theme_id:id,dry_run:true});
  if(!c.to_add){toast('Nothing to add: you already own all '+c.total+' minifigures');return}
  if(!confirm('Add '+c.to_add+' minifigure(s) from “'+btn.dataset.name+'” as new? ('+c.already_owned+' already owned, skipped)'))return;
  const r=await api('POST','/api/collection/series-minifigs',{theme_id:id});showBulk(r)}
async function loadMocs(sn){
  const box=document.getElementById('mocs');box.textContent='Loading…';
  const r=await fetch('/api/sets/'+encodeURIComponent(sn)+'/mocs');
  if(!r.ok){let m=r.statusText;try{m=(await r.json()).detail||m}catch(e){}box.textContent=m;return}
  const d=await r.json();box.innerHTML='';
  const h=document.createElement('p');h.className='muted';
  h.textContent=d.count?d.count+' alternate build(s) made only from this set\'s parts (Rebrickable). The API doesn\'t say whether instructions are free, so check the MOC page.':'No alternate builds listed on Rebrickable for this set.';box.appendChild(h);
  const g=document.createElement('div');g.className='grid';
  for(const m of d.mocs){const a=document.createElement('a');a.className='card';a.href=m.url;a.target='_blank';a.rel='noopener';
    const im=document.createElement('div');im.className='img';if(m.img){const i=document.createElement('img');i.src=m.img;i.loading='lazy';i.referrerPolicy='no-referrer';im.appendChild(i)}
    const b=document.createElement('div');b.className='body';const n=document.createElement('div');n.className='name';n.textContent=m.name;
    const s=document.createElement('span');s.className='muted';s.textContent=[m.designer&&'by '+m.designer,m.parts&&m.parts+' parts',m.year].filter(Boolean).join(' · ');
    b.append(n,s);a.append(im,b);g.appendChild(a)}
  box.appendChild(g)}
async function saveSecret(n){const el=document.getElementById('sec-'+n);const v=el.value.trim();if(!v){toast('Paste a value first');return}
  await api('PUT','/api/secrets/'+n,{value:v});el.value='';popup('Saved',['Stored encrypted. The value will not be shown again.'],2000);setTimeout(()=>location.reload(),1500)}
async function removeSecret(n){if(confirm('Remove the saved value of '+n+'?')){await api('DELETE','/api/secrets/'+n);location.reload()}}
function filterCollection(q){q=q.trim().toLowerCase();let n=0;
  document.querySelectorAll('.citem').forEach(e=>{const ok=!q||e.dataset.search.includes(q);e.hidden=!ok;if(ok)n++});
  const nm=document.getElementById('nomatch');if(nm)nm.hidden=n>0}
async function startSync(){await api('POST','/api/sync');toast('Catalog sync started');setTimeout(()=>location.reload(),3000)}
// Image fallback chain: try each alternative source in data-alt, then show a "no image" placeholder.
function imgFail(el){
  const alts=(el.dataset.alt||'').split('|').filter(Boolean);
  if(alts.length){el.dataset.alt=alts.slice(1).join('|');el.src=alts[0];return}
  el.onerror=null;
  const ph=document.createElement('span');ph.className='ph';ph.textContent='no image';el.replaceWith(ph)}

async function backupNow(){try{const r=await api('POST','/api/backup/now');toast('Saved '+r.saved);setTimeout(()=>location.reload(),1500)}catch(e){}}
if('serviceWorker' in navigator){navigator.serviceWorker.register('/sw.js').catch(()=>{})}

// ---- edit dialog on the collection page
let editingId=null;
function editItem(id){
  const items=JSON.parse(document.getElementById('items-data').textContent);
  const it=items.find(x=>x.id===id);if(!it)return;
  editingId=id;const f=document.getElementById('editform');
  document.getElementById('edit-title').textContent=it.name;
  for(const k of ['condition','quantity','purchase_price','purchase_date','store','box_condition','status','notes'])f.elements[k].value=it[k]??'';
  f.elements.manual_price.value='';
  document.getElementById('edit').showModal()}
async function saveEdit(){
  const f=document.getElementById('editform');const body={};
  for(const k of ['condition','store','box_condition','status','notes','purchase_date'])body[k]=f.elements[k].value||null;
  body.condition=f.elements.condition.value;
  body.quantity=parseInt(f.elements.quantity.value||'1',10);
  body.purchase_price=f.elements.purchase_price.value===''?null:parseFloat(f.elements.purchase_price.value);
  if(f.elements.manual_price.value!=='')body.manual_price=parseFloat(f.elements.manual_price.value);
  await api('PATCH','/api/collection/'+editingId,body);location.reload()}
