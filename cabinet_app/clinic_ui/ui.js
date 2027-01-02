const $ = id => document.getElementById(id)
const escapeText = s => String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const cloud=document.documentElement.dataset.cloud==='true'
let mode=cloud?'live':'simulation', code='', state, journal=false, timer
const sim=()=>mode==='simulation'
const canAuthorize=()=>sim()||state?.role!=='assistant'
const icons=[
  '<circle cx="9" cy="8" r="3.5"/><path d="M2 20v-2a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5v2M16 5a3 3 0 0 1 0 6m2 3q4 1 4 6"/>',
  '<path d="M12 2l8 3v6q0 7-8 11-8-4-8-11V5zM8 11l3 3 5-5"/>',
  '<path d="M5 3h10l4 4v14H5zM14 3v5h5M8 12h8M8 16h5"/>',
  '<path d="M12 2L15.09 8.26H20l-5 4.87L15.09 16H12L9.16 13.13 4 16H2l5-4.87L4 8.26H1zM12 15l-4-4h8l-4 4z"/>'
]
function toast(msg){
  $('toast').textContent=msg;$('toast').hidden=false
  clearTimeout(timer); timer=setTimeout(()=>$('toast').hidden=true,4300)
}
async function api(body={}, target=mode, token=code){
  const res=await fetch('/api/'+target,{method:'POST',headers:{'Content-Type':'application/json','X-Clinic-Code':token},body:JSON.stringify(body)})
  if(!res.ok)throw Error((await res.json().catch(()=>null))?.detail||'Service indisponible')
  return body.action==='download'?res.blob():res.json()
}
function dialog(title,fields,label,save){
  $('dialogtitle').textContent=title;$('fields').innerHTML=fields;$('error').textContent=''
  $('submit').textContent=label
  $('form').onsubmit=async e=>{
    e.preventDefault();$('submit').disabled=true
    try{await save();$('dialog').close()}catch(err){$('error').textContent=err.message}
    finally{$('submit').disabled=false}
  }
  if(!$('dialog').open)$('dialog').showModal()
}
async function fileData(id){
  const file=$(id).files[0]
  if(!file)return null
  if(file.size>2000000)throw Error('PDF limité à 2 Mo.')
  return new Promise((resolve,reject)=>{
    const reader=new FileReader()
    reader.onload=()=>resolve(reader.result.split(',')[1])
    reader.onerror=()=>reject(Error('Lecture impossible'))
    reader.readAsDataURL(file)
  })
}


const esc=escapeText
let busy=0, page='patients', filter=false, seq=0
const titles={patients:'Suivi des ordonnances',inbox:'Bilans reçus',versions:'Ordonnances',sent:'Historique des envois',journal:'Journal des activités'}
const pending=r=>['Non autorisé','À vérifier','Nouvelle autorisation requise'].includes(r.decision)
const review=r=>r.review_required===true
const date=t=>t?new Date(t.replace(' ','T')+'Z').toLocaleString('fr-FR'):'Importé'
const status=s=>({accepted:sim()?'Remise simulée':'Accepté par Meta',pending:'En attente',queued:'En file',sending:'En cours',uncertain:'Incertain',ignored:'Bloqué',delivered:'Livré',sent:'Envoyé',read:'Lu',failed:'Échec'})[s]||'—'
const patient=id=>state.patients.find(p=>p.id===id)
const latest=p=>state.deliveries.find(d=>d.rxid===p.rx)
const badge=(label,cls='')=>`<span class="badge ${cls}">${esc(label)}</span>`
const act=(action,id,text)=>`<button type="button" data-act="${action}" data-key="${esc(id)}">${esc(text)}</button>`
const table=(labels,items)=>`<div class="scroll"><table><thead><tr>${labels.map(x=>'<th>'+x+'</th>').join('')}</tr></thead><tbody>${items.join('')}</tbody></table></div>${items.length?'':'<div class="empty">Aucun élément pour cette sélection.</div>'}`
function rows(){
  const q=$('search').value.trim().toLowerCase()
  const people=state.patients.filter(p=>(p.id+' '+p.name+' '+p.phone).toLowerCase().includes(q))
  $('rows').innerHTML=people.map(p=>`<tr><td><div class="person"><span class="avatar">${esc(p.id.slice(-2))}</span><div><b>${esc(p.id)}</b><small>${esc(p.name||(sim()?'Profil fictif':'•••• '+p.phone.slice(-4)))}</small></div></div></td>
  <td>${badge(p.authorized?'● Autorisée':p.rx?'À autoriser':'Aucune',p.authorized?'good':'bad')}</td>
  <td>${p.rx?'V'+p.version+' · '+status(p.status):'À déposer'}</td><td>${act('manage',p.id,'Gérer')}</td></tr>`).join('')||'<tr><td colspan="4">Aucun patient</td></tr>'
  $('count').textContent=people.length+' patient'+(people.length===1?'':'s')
}
function details(){
  if(!['inbox','versions','sent'].includes(page))return
  const head=`<div class="cardtitle"><h2>${titles[page]}</h2><div>${page==='inbox'?act('filter','',filter?'Tous les bilans':'À examiner'):''}${act('refresh','','Actualiser')}</div></div>`
  if(page==='inbox') $('details').innerHTML=head+table(['Patient','Réception','Décision','Conseil IA','Actions'],state.reports.filter(r=>!filter||review(r)).map(r=>{
    const p=patient(r.pid)
    const can=canAuthorize()&&p?.authorized&&!latest(p)
    const advice=state.ai_advice?.[r.id]
    return `<tr><td><b>${esc(r.pid||'Inconnu')}</b><small>Bilan #${r.id}</small></td><td>${date(r.created)}</td>
    <td>${badge(r.decision,review(r)?'bad':r.decision==='Traité'?'good':'')}</td>
    <td>${advice?`<div class="aiadvice">${esc(advice)}</div>`:'—'}</td>
    <td>${state.ai_enabled&&review(r)&&canAuthorize()?act('ai_decide',r.id,'Demander un conseil'):''}
    ${r.stored?act('report',r.id,'PDF'):''}
    ${pending(r)?can?act('approve',r.id,'Examiner et envoyer'):act('manage',r.pid,'Gérer le dossier'):''}
    ${review(r)?act('reject',r.id,'Classer'):''}</td></tr>`
  }))
  if(page==='versions')$('details').innerHTML=head+table(['Patient','Version','Création','Autorisation','Actions'],state.versions.map(v=>{
    const p=patient(v.pid)
    return `<tr><td>${esc(v.pid)}</td><td>V${v.version}<small>${esc(v.fingerprint)}</small></td><td>${date(v.created)}</td><td>${badge(p.rx!==v.id?'Archivée':p.authorized?'Active':'Suspendue',p.rx===v.id&&p.authorized?'good':'')}</td><td>${act('rx',v.id,'PDF')}${act('manage',p.id,'Gérer')}</td></tr>`
  }))
  if(page==='sent')$('details').innerHTML=head+table(['Patient','Envoi','Type et motif','État','Actions'],state.deliveries.map(d=>{
    const p=patient(d.pid),version=state.versions.find(v=>v.id===d.rxid)
    return `<tr><td>${esc(d.pid)} · V${version.version}</td><td>${date(d.created)}</td><td>${({auto:'Automatique',manual:'Après contrôle',legacy:'Historique',resend:'Renvoi'})[d.kind]}<small>${esc(d.reason||'')}</small></td>
    <td>${deliveryInfo(d)}</td><td>${act('rx',d.rxid,'PDF')}${canResend(p)&&latest(p).id===d.id?act('resend',p.id,retryable(latest(p))?'Réessayer':'Renvoyer'):''}</td></tr>`
  }))
}
function thread(){
  const pid=$('sender').value
  const reports=state.reports.filter(r=>r.pid===pid&&r.decision!=='Historique').map(r=>[r.created,`<div class="bubble mine">Bilan #${r.id}<small>${esc(r.decision)}</small></div>`])
  const deliveries=state.deliveries.filter(d=>d.pid===pid&&d.state==='accepted').map(d=>[d.created||'',`<button class="bubble" type="button" data-act="chat" data-key="${d.id}">↓ Ordonnance ${esc(pid)} · V${state.versions.find(v=>v.id===d.rxid).version}<small>${d.kind==='resend'?'Renvoi · ':''}${date(d.created)}</small></button>`])
  $('thread').innerHTML=[...reports.reverse(),...deliveries.reverse()].sort((a,b)=>a[0].localeCompare(b[0])).map(x=>x[1]).join('')||'<small>Conversation vide</small>'
  $('thread').scrollTop=$('thread').scrollHeight
}
function render(){
  for(const id of Object.keys(titles))$(id).classList.toggle('on',id===page)
  $('simulation').classList.toggle('on',sim());$('live').classList.toggle('on',!sim())
  $('panel').hidden=page!=='patients';$('tester').hidden=!sim();$('panel').classList.toggle('single',!sim())
  $('simulation').hidden=cloud
  $('line').hidden=sim()||cloud||!canAuthorize();$('add').hidden=page==='journal'
  $('label').textContent=sim()?'ESPACE DE SIMULATION':'CABINET · WHATSAPP'
  $('heading').textContent=titles[page]
  $('intro').textContent=sim()?'Données fictives · Les essais restent sur cet ordinateur, sans envoi WhatsApp.':
    'Ligne Meta •••• '+(state.doctor||'').slice(-4)+' · Les envois WhatsApp sont réels.'
  const stats=[['Patients enregistrés',state.patients.length,'patients'],['Bilans à examiner',state.reports.filter(review).length,'inbox'],[sim()?'Tentatives simulées':'Envois engagés',state.count,'sent']]
  $('metrics').innerHTML=stats.map(([name,n,to],i)=>`<button class="metric card" data-act="go" data-key="${to}"><div class="icon"><svg viewBox="0 0 24 24">${icons[i]}</svg></div><div><span>${name}</span><strong>${n}</strong></div></button>`).join('')
  $('details').hidden=['patients','journal'].includes(page)
  rows();details()
  if(sim()){
    for(const id of ['sender','source']){
      let select=$(id),previous=select.value
      const opts=id==='sender'?state.patients.map(p=>p.id):state.samples
      select.replaceChildren(...opts.map(x=>new Option(x,x)))
      select.add(id==='sender'?new Option('Expéditeur inconnu','unknown'):new Option('Importer un autre PDF','file'))
      if(opts.includes(previous)||previous==='unknown'||previous==='file')select.value=previous
      else if(id==='source'&&opts.includes('bilan-P01.pdf')) select.value='bilan-P01.pdf'
    }
    $('custom').hidden=$('source').value!=='file'
    thread()
  }else{$('thread').replaceChildren()}
  $('log').hidden=!['journal','patients'].includes(page)
  $('all').hidden=page==='journal';$('logtitle').textContent=page==='journal'?'100 dernières activités':'Dernières activités'
  $('activity').innerHTML=state.logs.slice(0,page==='journal'?100:5).map(([t,p,a,s])=>`<div class="activity"><b>${esc(p)}</b><span>${esc(a)}</span>${s?badge(status(s)):''}<time>${date(t)}</time></div>`).join('')||'<div class="empty">Aucune activité.</div>'
}
function keepAdvice(previous,next){
  const advice={}
  if(next.ai_enabled){
    for(const report of next.reports.filter(review)){
      const old=previous?.reports.find(r=>r.id===report.id)
      if(old&&old.fingerprint===report.fingerprint&&old.decision===report.decision&&old.created===report.created){
        const summary=previous.ai_advice?.[report.id]
        if(summary)advice[report.id]=summary
      }
    }
  }
  return {...next,ai_advice:{...advice,...next.ai_advice}}
}
async function update(body={},target=mode,key=code){
  const id=++seq
  let next
  busy++
  try{next=await api(body,target,key)}finally{busy--}
  if(id!==seq)return
  if(target!==mode){$('search').value='';$('file').value='';page='patients';filter=false}
  state=keepAdvice(target===mode&&body.action!=='reset'?state:null,next)
  mode=target;code=key
  if(['approve','resend'].includes(body.action))page='sent'
  render()
  $('result').textContent=''
  if(body.action==='simulate'){
    $('result').className=state.message.includes('Aucun')?'bad':'good'
    $('result').textContent=state.message
  }else if(state.message)toast(state.message)
}
function fail(err){toast(err.message)}
function edit(p){
  dialog(p?'Modifier '+p.id:'Ajouter un patient',
    `<p>${sim()?'Aucun numéro réel requis.':'Vérifiez le numéro hors WhatsApp.'} Le bilan sera reçu plus tard. Un nouveau PDF ou numéro suspend l’autorisation.</p>
    <label>Identifiant patient<input id="pid" required pattern="P[0-9]{2,6}" placeholder="P04" value="${esc(p?.id||'')}" ${p?'readonly':''}></label>
    <label>Nom fictif (facultatif)<input id="name" maxlength="80" value="${esc(p?.name||'')}"></label>
    <label ${sim()?'hidden':''}>Numéro WhatsApp<input id="phone" value="${esc(p?.phone||'')}" ${sim()?'':'required'}></label>
    <label>${p?.rx?'Nouvelle version':'Ordonnance'} (facultatif)<input type="file" id="rx" accept="application/pdf"></label><small>PDF · 2 Mo maximum · 10 pages</small>`,
    'Enregistrer le dossier',async()=>update({action:p?'edit':'add',id:$('pid').value,name:$('name').value,previous:p?.phone,phone:$('phone').value,prescription:await fileData('rx')}))
}
const retryable=d=>['failed','uncertain'].includes(d?.state)
function deliveryInfo(d){
  const tone={failed:'bad',uncertain:'warn',sending:'warn',accepted:sim()?'good':'info',sent:'info',read:'good',delivered:'good'}
  let hint=''
  if(d.state==='uncertain')hint='Vérifiez la réception auprès du patient avant de réessayer.'
  if(d.state==='failed')hint=d.code===190?'Contrôlez le jeton Meta.':
    [10,200].includes(d.code)||d.http===403?'Contrôlez les accès WhatsApp.':
    d.code===131047?'Demandez au patient de rouvrir la conversation.':'Contrôlez le destinataire et la connexion avant de réessayer.'
  if(!sim()&&['accepted','sent'].includes(d.state))hint='En attente de confirmation de livraison.'
  const stage={upload:'Dépôt du PDF',send:'Envoi du message',delivery:'Livraison',unknown:'Étape inconnue'}
  const detail=d.stage?[stage[d.stage],d.category==='timeout'?'Délai dépassé':'',d.http&&'HTTP '+d.http,d.code&&'Meta '+d.code,d.subcode&&'Sous-code '+d.subcode].filter(Boolean).join(' · '):'Aucun détail enregistré.'
  return badge(status(d.state),tone[d.state])+ (hint?'<small>'+esc(hint)+'</small>':'')+
    (retryable(d)?'<details><summary>Voir les détails</summary>'+esc(detail)+'</details>':'')
}
function canResend(p){
  const d=latest(p)
  return canAuthorize()&&p.authorized&&d&&d.same_phone&&d.same_line&&['accepted','sent','read','delivered','failed','uncertain'].includes(d.state)
}
function manage(p){
  if(!p.rx)return edit(p)
  if(!canAuthorize()){
    dialog('Dossier '+p.id,
      `<p>Version V${p.version} · Autorisation réservée au médecin.</p>
       ${act('rx',p.rx,'Télécharger le PDF')} ${act('edit',p.id,'Modifier')}`,
      'Fermer',()=>{})
    return
  }
  dialog('Dossier '+p.id,`<p>${sim()?'Simulation':'WhatsApp +'+esc(p.phone)} · V${p.version} · ${status(p.status)}</p>
    <p>Ordonnance · ${esc(p.digest.slice(0,12))}…</p>
    ${act('rx',p.rx,'Télécharger le PDF')} ${act('edit',p.id,'Modifier')}${canResend(p)?act('resend',p.id,retryable(latest(p))?'Réessayer':'Renvoyer'):''}
    <label><input type="checkbox" required> ${p.authorized?'Je confirme la suspension.':'J’ai vérifié l’ordonnance et le destinataire. Les bilans en attente restent à examiner.'}</label>`,
    p.authorized?'Révoquer l’autorisation':'Autoriser la transmission',()=>update({...p,action:p.authorized?'revoke':'allow'}))
}
function transmit(p,r){
  const request=crypto.randomUUID().replaceAll('-','')
  const previous=latest(p), retry=!r&&retryable(previous)?previous.state:null
  const advice=r?state.ai_advice?.[r.id]:null
  dialog(r?'Examiner le bilan #'+r.id:retry?'Nouvelle tentative':'Renvoyer une copie',
    `<p>Destinataire <strong>${esc(p.id)} · ${sim()?'Boîte simulée':'+'+esc(p.phone)}</strong></p>
     <p>Ordonnance V${p.version} · ${sim()?'Aucun envoi réel':'Envoi WhatsApp réel'}</p>
     ${r?act('report',r.id,'Voir le bilan'):''} ${act('rx',p.rx,'Voir l’ordonnance')}
     ${retry?deliveryInfo(previous):''}
     ${advice?`<div class="aiadvice">${esc(advice)}</div>`:''}
     ${retry==='uncertain'?'<label><input type="checkbox" required id="risk"> J’ai vérifié auprès du patient et j’accepte le risque de double envoi.</label>':''}
     <label>Motif de la décision<input required id="reason" minlength="3" maxlength="160"></label>
     <label><input type="checkbox" required> Je confirme l’identité, la version et le destinataire.</label>`,
     sim()?'Confirmer la simulation':'Confirmer l’envoi WhatsApp',()=>update({...p,request,action:r?'approve':'resend',last:previous?.id,retry_state:retry,ack_duplicate:$('risk')?.checked===true,
        record:r?.id,reason:$('reason').value,line:state.doctor,confirm:true}))
}
function go(to,only=false){page=to;filter=only;render();update().catch(fail)}
document.addEventListener('click',async e=>{
  const button=e.target.closest('[data-act]')
  if(!button)return
  const {act:a,key:k}=button.dataset
  try{
    if(a==='go')go(k,k==='inbox')
    if(a==='filter')go('inbox',!filter)
    if(a==='refresh')await update()
    if(a==='manage')manage(patient(k))
    if(a==='edit')edit(patient(k))
    if(a==='resend')transmit(patient(k))
    if(a==='approve'){const r=state.reports.find(r=>r.id===+k);transmit(patient(r.pid),r)}
    if(a==='reject')dialog('Classer le bilan #'+k,'<p>Clôturer sans transmission ?</p>','Classer',()=>update({action:'reject',record:+k}))
    if(a==='ai_decide'){
      button.disabled=true
      try{await update({action:'ai_decide',record:+k})}
      finally{button.disabled=false}
    }
    if(['report','rx','chat'].includes(a)){
      const pid=a==='rx'?state.versions.find(v=>v.id===+k).pid:$('sender').value
      const blob=await api({action:'download',kind:a==='report'?'inbox':a,record:+k,id:pid})
      const link=document.createElement('a');link.href=URL.createObjectURL(blob);link.download=(a==='report'?'bilan-'+k:'ordonnance-'+pid)+' .pdf'.trim();link.click();setTimeout(()=>URL.revokeObjectURL(link.href),3000)
    }
  }catch(err){if($('dialog').open)$('error').textContent=err.message;else fail(err)}
})
$('search').oninput=rows
$('sender').onchange=()=>{thread();$('result').textContent=''}
$('source').onchange=()=>{$('custom').hidden=$('source').value!=='file';$('result').textContent=''}
$('run').onsubmit=async e=>{
  e.preventDefault()
  const body={action:'simulate',sender:$('sender').value,source:$('source').value,outcome:$('outcome').value}
  const button=e.currentTarget.querySelector('button');button.disabled=true
  try{
    if(body.source==='file'){body.file=await fileData('file');if(!body.file)throw Error('Sélectionnez un PDF.')}
    await update(body,'simulation','')
  }catch(err){fail(err)}finally{button.disabled=false}
}
$('reset').onclick=()=>dialog('Nouvelle session','<p>Effacer uniquement les bilans, envois et activités de simulation ? Les dossiers et autorisations seront conservés.</p>','Réinitialiser les essais',()=>update({action:'reset'}))
for(const id of Object.keys(titles))$(id).onclick=()=>go(id)
$('all').onclick=()=>go('journal')
$('refresh').onclick=()=>update().catch(fail)
$('close').onclick=()=>$('dialog').close()
$('dialog').onclose=()=>$('fields').replaceChildren()
$('add').onclick=()=>edit(null)
$('simulation').onclick=()=>update({},'simulation','').catch(fail)
$('live').onclick=async()=>{
  if(!sim())return
  try{
    const response=await fetch('/api/session')
    if(!response.ok)throw Error('Session du cabinet indisponible.')
    const session=await response.json()
    if(session.method==='google'){
      if(!session.role)throw Error('Connexion Google requise.')
      await update({},'live','')
    }else{
      dialog('Accès au cabinet','<p>Ce mode pilote la ligne WhatsApp réelle.</p><label>Code du cabinet<input type="password" autocomplete="off" required id="code"></label>','Accéder au cabinet',()=>update({},'live',$('code').value.trim()))
    }
  }catch(err){fail(err)}
}
$('line').onclick=async()=>{
  try{
    const {lines}=await api({action:'lines'})
    dialog('Connexion Meta vérifiée','<p>Choisissez une ligne du compte professionnel déjà abonnée au webhook.</p><label>Ligne WhatsApp<select required id="num"></select></label>','Enregistrer la ligne',()=>update({action:'line',line:$('num').value}))
    for(const l of lines)$('num').add(new Option(l.number,l.id,false,l.id===state.doctor))
  }catch(e){fail(e)}
}
update().catch(fail)


setInterval(async()=>{
  if(sim()||busy||document.hidden||$('dialog').open)return
  const token=seq
  try{
    const next=await api()
    if(token!==seq||$('dialog').open||sim())return
    if(JSON.stringify(next.deliveries)!==JSON.stringify(state.deliveries)||
       JSON.stringify(next.logs)!==JSON.stringify(state.logs)){
      state=keepAdvice(state,next)
      render()
    }
  }catch{toast('Actualisation impossible. Vérifiez la connexion au cabinet.')}
},8000)
