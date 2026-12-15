// ---- notifications: a clearly visible banner on every page (above dialogs), kept across reloads
function notify(msg,type,ms){
  type=type||'ok';const box=document.getElementById('notices');if(!box)return;
  const n=document.createElement('div');n.className='notice '+type;n.setAttribute('role',type==='err'?'alert':'status');
  const ic=document.createElement('span');ic.className='ic';ic.textContent=type==='err'?'✕':type==='warn'?'!':'✓';
  const t=document.createElement('span');t.className='tx';t.textContent=msg;
  const x=document.createElement('button');x.className='x';x.textContent='×';x.title='Dismiss';x.onclick=()=>{n.remove();hideBox()};
  n.append(ic,t,x);box.appendChild(n);
  if(box.showPopover&&!box.matches(':popover-open'))try{box.showPopover()}catch(e){}
  setTimeout(()=>{n.remove();hideBox()},ms||(type==='err'?9000:5000))}
function hideBox(){const b=document.getElementById('notices');if(b&&!b.children.length&&b.hidePopover)try{b.hidePopover()}catch(e){}}
function toast(msg){notify(msg,'ok')}
function flash(msg,type){try{sessionStorage.setItem('flash',JSON.stringify({msg,type:type||'ok'}))}catch(e){}}
function reloadWith(msg,type){flash(msg,type);location.reload()}
document.addEventListener('DOMContentLoaded',()=>{try{const f=sessionStorage.getItem('flash');if(f){sessionStorage.removeItem('flash');const o=JSON.parse(f);notify(o.msg,o.type)}}catch(e){}});
function popup(title,lines,autoclose){
  const d=document.getElementById('popup');document.getElementById('popup-title').textContent=title;
  const ul=document.getElementById('popup-lines');ul.innerHTML='';
  for(const l of lines){const li=document.createElement('li');li.textContent=l;ul.appendChild(li)}
  if(!d.open)d.showModal();clearTimeout(popup.t);if(autoclose)popup.t=setTimeout(()=>d.open&&d.close(),autoclose)}
async function api(method,url,body){
  const r=await fetch(url,{method,headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
  if(!r.ok){let m=r.statusText;try{m=(await r.json()).detail||m}catch(e){}notify(m,'err');throw new Error(m)}
  return r.json()}
async function addItem(kind,id,btn){
  const cond=(btn.closest('.card,.detail')?.querySelector('select.cond')?.value)||'new';
  const r=await api('POST','/api/collection',{kind,item_id:id,quantity:1,condition:cond});
  popup('Added to your collection',[(r.name||id)+' · '+cond+' · you now own ×'+r.quantity],2500);
  const card=btn.closest('.card');const b=card?.querySelector('.badge');if(b){b.hidden=false;b.textContent='Owned'}
  if(card&&card.classList.contains('tile')){card.remove()}
  if(card&&card.classList.contains('missingcard')){card.classList.remove('missingcard');const p=card.querySelector('.pill');if(p){p.className='badge';p.textContent='Collected'}card.querySelector('.foot')?.remove()}}
async function patchItem(id,body,msg){await api('PATCH','/api/collection/'+id,body);reloadWith(msg||(body.quantity!==undefined?'Quantity set to '+body.quantity:'Saved'))}
async function delItem(id){if(confirm('Remove from collection?')){await api('DELETE','/api/collection/'+id);reloadWith('Removed from your collection')}}
async function setPrice(id,cur){const v=prompt('Manual price ('+cur+'):');if(v===null||isNaN(parseFloat(v)))return;patchItem(id,{manual_price:parseFloat(v)},'Manual price saved')}
async function refreshPrices(){try{await api('POST','/api/prices/refresh');notify('Price refresh started in the background. Reload in a minute to see the new prices.')}catch(e){}}
async function setCurrency(c){
  const r=await fetch('/api/settings/currency',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({currency:c})});
  if(r.ok){reloadWith('Display currency set to '+c);return}
  let m=r.statusText;try{m=(await r.json()).detail||m}catch(e){}
  reloadWith('Currency not changed: '+m,'err')}
async function checkCheapest(n){n=(n||'').trim();if(!n)return;notify('Checking '+n+'…','warn',2500);
  try{const r=await api('POST','/api/cheapest/check?set_num='+encodeURIComponent(n));reloadWith('Cheapest for '+r.set_num.replace(/-1$/,'')+': '+r.value.toFixed(2)+' '+r.currency)}catch(e){}}
async function removeCheapest(sn){await api('DELETE','/api/cheapest/'+encodeURIComponent(sn));reloadWith('Removed '+sn.replace(/-1$/,'')+' from the list')}
async function clearCheapest(){if(!confirm('Remove ALL entries (and their price history) from the cheapest list?'))return;
  const r=await api('DELETE','/api/cheapest');reloadWith('Cleared the list: '+r.deleted+' entries removed')}
function watchRefresh(){const box=document.getElementById('progress');if(box)box.hidden=false;
  const t=setInterval(async()=>{try{const s=await (await fetch('/api/cheapest/status')).json();
    const pct=s.total?Math.round(100*s.done/s.total):0;const bar=document.getElementById('progbar');if(bar)bar.style.width=pct+'%';
    const tx=document.getElementById('progtext');if(tx)tx.textContent='Refreshing '+s.done+' of '+s.total+' · '+s.ok+' updated'+(s.failed.length?' · '+s.failed.length+' failed':'');
    if(!s.running){clearInterval(t);const l=s.last||{ok:s.ok,total:s.total,failed:s.failed};
      if(l.failed&&l.failed.length)reloadWith('Refresh finished: '+l.ok+' of '+l.total+' updated, '+l.failed.length+' failed (details on the Deals page)','warn');
      else reloadWith('Refresh finished: all '+l.ok+' prices updated')}}catch(e){}},1200)}
async function refreshCheapest(){const r=await api('POST','/api/cheapest/refresh');notify('Refreshing '+r.count+' sets, about '+r.count+' seconds…','warn',4000);watchRefresh()}
async function fetchPL(btn){const sets=JSON.parse(btn.dataset.sets);const r=await api('POST','/api/cheapest/batch',{set_nums:sets});
  notify('Fetching shop prices for '+r.count+' sets…','warn',4000);watchPage(r.count)}
function watchPage(){const t=setInterval(async()=>{try{const s=await (await fetch('/api/cheapest/status')).json();
  if(!s.running){clearInterval(t);const l=s.last||{ok:s.ok,total:s.total,failed:s.failed};
    reloadWith(l.failed&&l.failed.length?'Done: '+l.ok+' of '+l.total+' prices found, '+l.failed.length+' without a price':'Done: all '+l.ok+' prices updated',l.failed&&l.failed.length?'warn':'ok')}}catch(e){}},1200)}
if(window.CHEAPEST_RUNNING)document.addEventListener('DOMContentLoaded',watchRefresh);
async function addSetFigs(sn,btn){const cond=btn.closest('p,.foot,.addall').querySelector('select.cond').value;
  const r=await api('POST','/api/collection/set-minifigs',{set_num:sn,condition:cond});
  showBulk(r)}
function showBulk(r){const lines=r.names.length?r.names.map(n=>'+ '+n):['Nothing new: all minifigures were already in your collection'];
  if(r.already_owned)lines.push(r.already_owned+' already owned (skipped)');
  popup('Added '+r.added+' minifigure'+(r.added==1?'':'s'),lines);
  document.getElementById('popup').addEventListener('close',()=>location.reload(),{once:true})}
async function addSeries(id,btn){const c=await api('POST','/api/collection/series-minifigs',{theme_id:id,dry_run:true});
  if(!c.to_add){notify('Nothing to add: you already own all '+c.total+' minifigures','warn');return}
  if(!confirm('Add '+c.to_add+' minifigure(s) from “'+btn.dataset.name+'” as new? ('+c.already_owned+' already owned, skipped)'))return;
  const r=await api('POST','/api/collection/series-minifigs',{theme_id:id});showBulk(r)}
async function loadMocs(sn){
  const box=document.getElementById('mocs');box.textContent='Loading…';
  const r=await fetch('/api/sets/'+encodeURIComponent(sn)+'/mocs');
  if(!r.ok){let m=r.statusText;try{m=(await r.json()).detail||m}catch(e){}box.textContent=m;notify(m,'err');return}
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
async function saveSecret(n){const el=document.getElementById('sec-'+n);const v=el.value.trim();if(!v){notify('Paste a value first','warn');return}
  await api('PUT','/api/secrets/'+n,{value:v});el.value='';reloadWith('Saved '+n+' (stored encrypted, not shown again)')}
async function removeSecret(n){if(confirm('Remove the saved value of '+n+'?')){await api('DELETE','/api/secrets/'+n);reloadWith('Removed '+n)}}
function filterCollection(q){q=q.trim().toLowerCase();let n=0;
  document.querySelectorAll('.citem').forEach(e=>{const ok=!q||e.dataset.search.includes(q);e.hidden=!ok;if(ok)n++});
  const nm=document.getElementById('nomatch');if(nm)nm.hidden=n>0}
function setTheme(v){try{if(v==='light'||v==='dark'){localStorage.setItem('theme',v);document.documentElement.dataset.theme=v}
  else{localStorage.removeItem('theme');delete document.documentElement.dataset.theme}}catch(e){}
  notify(v==='auto'?'Theme follows your device':'Theme: '+v+' mode','ok',2500)}
document.addEventListener('DOMContentLoaded',()=>{const el=document.getElementById('themepick');if(el){let t='auto';try{t=localStorage.getItem('theme')||'auto'}catch(e){}el.value=t}});
async function startSync(){await api('POST','/api/sync');reloadWith('Catalog sync started in the background')}
// Image fallback chain: try each alternative source in data-alt, then show a "no image" placeholder.
function imgFail(el){
  const alts=(el.dataset.alt||'').split('|').filter(Boolean);
  if(alts.length){el.dataset.alt=alts.slice(1).join('|');el.src=alts[0];return}
  el.onerror=null;
  const ph=document.createElement('span');ph.className='ph';ph.textContent='no image';el.replaceWith(ph)}

async function backupNow(){try{const r=await api('POST','/api/backup/now');reloadWith('Backup saved: '+r.saved)}catch(e){}}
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
  await api('PATCH','/api/collection/'+editingId,body);reloadWith('Changes saved')}

// ---- diagnostics, update badge, retirement
async function runDiagnostics(btn){btn.disabled=true;btn.textContent='Checking…';
  try{const rows=await api('POST','/api/diagnostics');const tb=document.querySelector('#diag tbody');tb.innerHTML='';
    rows.forEach(r=>{const tr=document.createElement('tr');
      const st=r.ok===true?'<span class="pill ok">ok</span>':r.ok===false?'<span class="pill warn">failed</span>':'<span class="pill">skipped</span>';
      tr.innerHTML='<td></td><td>'+st+'</td><td>'+r.ms+' ms</td><td style="word-break:break-all"><small></small></td>';
      tr.children[0].textContent=r.name;tr.querySelector('small').textContent=r.detail;tb.appendChild(tr)});
    document.getElementById('diag').hidden=false;checkUpdate(true);
    const bad=rows.filter(r=>r.ok===false).length;notify(bad?bad+' check(s) failed':'All checks passed',bad?'warn':'ok')}
  catch(e){}finally{btn.disabled=false;btn.textContent='Run checks'}}
async function checkUpdate(force){
  const b=document.getElementById('updbadge'),i=document.getElementById('updinfo');if(!b&&!i)return;
  try{const r=await fetch('/api/update-check'+(force?'?refresh=1':''));if(!r.ok)return;const d=await r.json();
    if(b){b.hidden=!d.available;if(d.available){b.textContent='⬆ '+d.latest;b.title='Update available'}}
    if(i)i.textContent=d.error?'Update check failed: '+d.error:d.available?'New release '+d.latest+' is available.':'You are up to date.'}catch(e){}}
document.addEventListener('DOMContentLoaded',()=>checkUpdate(false));
async function saveRetirement(n){const d=document.getElementById('ret-date').value,note=document.getElementById('ret-note').value;
  try{await api('PUT','/api/sets/'+encodeURIComponent(n)+'/retirement',{retiring_on:d||null,note:note||null});reloadWith('Retirement saved')}catch(e){}}
async function clearRetirement(n){try{await api('DELETE','/api/sets/'+encodeURIComponent(n)+'/retirement');reloadWith('Retirement cleared')}catch(e){}}

async function refreshFeeds(btn){btn.disabled=true;try{const r=await api('POST','/api/feeds/refresh');const bad=Object.keys(r.errors||{});
  if(bad.length)notify('Feed errors: '+bad.map(k=>k+' ('+r.errors[k]+')').join('; '),'warn',9000);
  reloadWith(r.new+' new post'+(r.new===1?'':'s')+' from the feeds')}catch(e){btn.disabled=false}}
async function refreshExtra(n,btn){btn.disabled=true;try{const r=await api('POST','/api/sets/'+encodeURIComponent(n)+'/extra');
  if(r.errors.length)notify(r.errors.join('; '),'warn',9000);
  if(r.done.length)reloadWith('Updated from '+r.done.join(' and '));else btn.disabled=false}catch(e){btn.disabled=false}}
async function refreshOwnedExtra(btn){btn.disabled=true;try{const r=await api('POST','/api/extra/refresh-owned');reloadWith('Brickset data updated for '+r.updated+' of '+r.sets+' sets')}catch(e){btn.disabled=false}}
