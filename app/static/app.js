function toast(msg){const t=document.getElementById('toast');t.textContent=msg;t.classList.add('on');setTimeout(()=>t.classList.remove('on'),2200)}
async function api(method,url,body){
  const r=await fetch(url,{method,headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
  if(!r.ok){let m=r.statusText;try{m=(await r.json()).detail||m}catch(e){}toast('Error: '+m);throw new Error(m)}
  return r.json()}
async function addItem(kind,id,btn){
  const cond=(btn.closest('.card,.detail')?.querySelector('select.cond')?.value)||'new';
  const r=await api('POST','/api/collection',{kind,item_id:id,quantity:1,condition:cond});
  toast('Added — you own '+r.quantity+' ('+cond+')');
  const b=btn.closest('.card')?.querySelector('.badge');if(b){b.hidden=false;b.textContent='Owned'}}
async function patchItem(id,body){await api('PATCH','/api/collection/'+id,body);location.reload()}
async function delItem(id){if(confirm('Remove from collection?')){await api('DELETE','/api/collection/'+id);location.reload()}}
async function setPrice(id,cur){const v=prompt('Manual price ('+cur+'):');if(v===null||isNaN(parseFloat(v)))return;patchItem(id,{manual_price:parseFloat(v)})}
async function refreshPrices(){try{const r=await api('POST','/api/prices/refresh');toast('Price refresh started');setTimeout(()=>location.reload(),5000)}catch(e){}}
async function setCurrency(c){try{await api('POST','/api/settings/currency',{currency:c});location.reload()}catch(e){location.reload()}}
async function checkCheapest(n){n=(n||'').trim();if(!n)return;try{const r=await api('POST','/api/cheapest/check?set_num='+encodeURIComponent(n));toast('Cheapest: '+r.value.toFixed(2)+' '+r.currency);setTimeout(()=>location.reload(),900)}catch(e){}}
async function fetchPL(btn){const sets=JSON.parse(btn.dataset.sets);const r=await api('POST','/api/cheapest/batch',{set_nums:sets});
  toast('Fetching '+r.count+' prices, about '+r.count+' s…');setTimeout(()=>location.reload(),Math.min(r.count*1200+1500,60000))}
async function addSetFigs(sn,btn){const cond=btn.closest('p').querySelector('select.cond').value;
  const r=await api('POST','/api/collection/set-minifigs',{set_num:sn,condition:cond});
  toast('Added '+r.added+' minifigure(s)'+(r.already_owned?', '+r.already_owned+' already owned':''));setTimeout(()=>location.reload(),1200)}
async function addSeries(id,btn){const c=await api('POST','/api/collection/series-minifigs',{theme_id:id,dry_run:true});
  if(!c.to_add){toast('Nothing to add: you already own all '+c.total+' minifigures');return}
  if(!confirm('Add '+c.to_add+' minifigure(s) from “'+btn.dataset.name+'” as new? ('+c.already_owned+' already owned, skipped)'))return;
  const r=await api('POST','/api/collection/series-minifigs',{theme_id:id});toast('Added '+r.added+' minifigure(s)');setTimeout(()=>location.reload(),1200)}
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
