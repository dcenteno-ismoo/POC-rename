const showAdvanced=ref(false)
const home=location.pathname==='/processing', extraction=location.pathname==='/extraction'
const title=home?'Processing':extraction?'Data Extraction':'Classification'
const intro=home?'Manage automatic and manual work across your library.':extraction?'Extract reusable values from saved text and related files.':'Turn text and saved fields into searchable labels.'
const tabs=extraction?['Variables','Related files','Queue','File coverage']:['Definitions','Queue','File coverage']
const tab=ref(location.hash==='#related'?'Related files':location.hash==='#queue'?'Queue':tabs[0])
const links=ref(tab.value==='Related files')
const group=computed(()=>!extraction?'classify':links.value?'link':'extract')
const noun=computed(()=>({classify:'classification',link:'relationship',extract:'field'})[group.value])
const scope=computed(()=>!extraction?[2,4]:links.value?[3]:[1,5])
const defs=computed(()=>tab.value===tabs[0]||tab.value==='Related files'),coverage=computed(()=>tab.value==='File coverage')
const info=ref(null),rows=ref([]),types=ref([]),selected=ref([]),status=ref(''),query=ref(''),offset=ref(0),more=ref(false)
const visible=computed(()=>info.value.rules.filter(r=>r.kind===group.value))
const allPaused=computed(()=>info.value?.lanes.every(l=>l.paused))
const urls=['/sources','/extraction#queue','/classification#queue','/extraction#related','/classification#queue','/extraction#queue']
const statuses=['Queued','Matched','Verified','Waiting','Review','Failed','No match','Not applicable']
const total=l=>Object.values(l.counts).reduce((a,b)=>a+b,0)
const metrics=l=>Object.entries(l.counts).map(([k,v])=>v+' '+k.toLowerCase()).join(' · ')||'No work yet'
const sourceName=id=>id?info.value.sources.find(s=>s.id===id)?.name||'Removed source':'All sources'
const describe=r=>summarize(r)
let seq=0
async function load(){
 const n=++seq
 try{
  const data=await api('/api/flow')
  if(seq!==n)return
  info.value=data
  if(!home&&!defs.value){
   const result=await api('/api/flow/jobs?'+new URLSearchParams({group:group.value,state:coverage.value?'':status.value,q:query.value,offset:offset.value,coverage:coverage.value}))
   if(n!==seq)return
   more.value=result.length>50;rows.value=result.slice(0,50)
  }
 }catch(e){if(n===seq)error.value=e.message}
}
function page(n){offset.value+=n;load()}
function reloadJobs(){offset.value=0;load()}
function switchTab(t){
 if(t==='Variables'||t==='Related files')links.value=t==='Related files'
 const hash=t==='Related files'?'#related':t==='Queue'?'#queue':''
 if(location.hash!==hash)history.replaceState(null,'',location.pathname+location.search+hash)
 tab.value=t;status.value='';query.value='';reloadJobs()
}
const send=(l,action,changes={})=>api('/api/flow/control','POST',{lane:l.lane,action,auto:!!l.auto,paused:!!l.paused,workers:l.workers||1,name:l.name||'',...changes})
function configure(l,key,v){run(async()=>{await send(l,'settings',{[key]:v});await load()})}
function control(l,action){
 if(action==='reprocess'&&!confirm('Reprocess '+l.name+' and refresh dependent fields? Verified results are kept.'))return
 run(async()=>{await send(l,action);notice.value='Queue updated.';await load()})
}
function pauseAll(){run(async()=>{const paused=!allPaused.value;for(const l of info.value.lanes)await send(l,'settings',{paused});await load()})}
function scanAction(s){run(async()=>{await api('/api/source-scans/'+s.id+'/'+(s.status==='Paused'?'resume':'pause'),'POST',{});await load()})}
const extra=ref([]),drawer=ref(),editing=ref(false),draft=ref({checks:[],rows:[],when:[],location:'any'}),job=ref(null),candidates=ref([]),sample=ref(''),tests=ref(null),applyTo=ref('all'),sheets=ref(null)
const places={'@folder':'Folder name','@parent':'Parent folder name',Filename:'File name'}
const neighbors={'@same':'Another file in this folder','@sibling':'File in a sibling folder'}
const fieldLabel=k=>places[k]||neighbors[k]||(k==='Raw text'?'Document text':k)
const operatorLabel={'equals':'is','contains':'contains','starts with':'starts with','ends with':'ends with','greater than':'is greater than','less than':'is less than','exists':'is present','regex':'matches a pattern'}
const operators=Object.keys(operatorLabel)
const placeLabel={any:'Anywhere in the chosen source',same:'In the same folder',sibling:'In another folder under the same parent'}
const methodLabel={'After label':'Read after a label','Between':'Read between two labels','Regex':'Use a pattern (advanced)','Excel':'Use an Excel rule sheet','Document type':'Use the document type rules','Conditions':'Assign a value when conditions match','Year':'Get the year from a date','Copy':'Use the whole value'}
const example=computed(()=>({link:'PO.ClientCode',extract:'PO Number',classify:'Department'})[group.value])
const methods=computed(()=>group.value==='extract'?['After label','Between','Copy','Regex','Excel']:['Conditions','Copy','Excel','Year',...(draft.value.name==='Document Type'?['Document type']:[])])
const savedFields=computed(()=>{
 const rules=info.value?.rules||[],blocked=new Set([draft.value.name])
 for(const r of rules)if(!r.enabled||((group.value==='link'||draft.value.name==='Document Type')&&r.kind==='link'))blocked.add(r.name)
 // Exclude fields that would make a circular rule or require a second lookup.
 let changed=true
 while(changed){
  changed=false
  for(const r of rules)if(!blocked.has(r.name)&&r.needs.some(n=>blocked.has(n))){blocked.add(r.name);changed=true}
 }
 return rules.filter(r=>!blocked.has(r.name)).map(r=>r.name)
})
const dateFields=computed(()=>savedFields.value.filter(n=>info.value.rules.some(r=>r.name===n&&r.dtype==='Date')))
const pickable=computed(()=>[...Object.keys(places),...savedFields.value])
const available=computed(()=>group.value==='link'?pickable.value:['Raw text',...Object.keys(places),...Object.keys(neighbors),...savedFields.value])
const valueSources=computed(()=>draft.value.method==='Copy'?pickable.value:['Raw text',...pickable.value])
const needsFile=computed(()=>group.value==='link'||draft.value.method==='Year'||draft.value.method==='Copy'||
 (usesInput.value&&draft.value.readFrom!=='Raw text')||[...draft.value.when,...(draft.value.method==='Conditions'?draft.value.checks:[])].some(c=>c.field!=='Raw text'))
const usesInput=computed(()=>!['Year','Conditions','Document type'].includes(draft.value.method)&&group.value!=='link')
const mode=ref('all')
const simpleCheck=()=>({field:'Document Type',op:'equals',value:''})
function setMode(next){
 mode.value=next
 if(next==='custom'&&draft.value.when.length)return
 draft.value.when=next==='all'?[]:[next==='type'?simpleCheck():{field:'@folder',op:'contains',value:''}]
}
function addCheck(){
 defaultMatch=null
 const key=group.value==='link'?(available.value.find(n=>/po number/i.test(n))||'Filename'):'Raw text'
 draft.value.checks.push({field:key,op:'contains',value:group.value==='link'?key:''})
}
function changeMethod(){
 const r=draft.value
 if(r.method==='Copy'&&r.readFrom==='Raw text')r.readFrom='@folder'
 if(r.method==='Year')r.checks=[{field:dateFields.value[0]||'',op:'exists',value:''}]
 if(r.method==='Conditions'&&!r.checks.length)addCheck()
}
let defaultMatch=null
function changePlace(){
 const r=draft.value
 if(r.location==='any'&&!r.checks.length)addCheck()
 if(r.location!=='any'&&r.checks.length===1&&r.checks[0]===defaultMatch)r.checks=[]
 defaultMatch=null
 if(r.location!=='sibling')r.folderName=''
}
function showCheck(c){
 return fieldLabel(c.field)+' '+operatorLabel[c.op]+(c.op==='exists'?'':' “'+(c.value||'…')+'”')
}
function applies(r){
 if(r.kind==='link'&&r.currentType)return 'Document type is “'+r.currentType+'”'
 if(!r.when?.length)return 'All files'
 return r.when.map(showCheck).join(r.whenJoin==='OR'?' or ':' and ')
}
function summarize(r){
 const field=fieldLabel(r.readFrom)
 if(r.kind==='link'){
  const match=r.checks.map(c=>fieldLabel(c.field)+' matches '+fieldLabel(c.value)).join(r.join==='OR'?' or ':' and ')
  return 'Use '+fieldLabel(r.take)+' from a '+(r.targetType||'matching document')+' '+placeLabel[r.location].toLowerCase()+(r.folderName?' called “'+r.folderName+'”':'')+(match?' where '+match:'')
 }
 if(r.method==='Conditions')return 'If '+r.checks.map(showCheck).join(r.join==='OR'?' or ':' and ')+', assign “'+(r.result||'…')+'”'+(r.fallback?' or “'+r.fallback+'” otherwise':'')
 if(r.method==='Year')return 'Take the year from '+fieldLabel(r.checks[0]?.field)
 if(r.method==='Copy')return 'Use '+field
 if(r.method==='Document type')return methodLabel[r.method]
 if(r.method==='Excel')return 'Check '+field+' against '+r.rows.length+' Excel rules'
 if(r.method==='Regex')return 'Find a pattern in '+field
 return 'Read '+field+' '+(r.method==='After label'?'after':'between')+' “'+(r.pattern||'…')+'”'+(r.method==='Between'?' and “'+(r.end||'…')+'”':'')
}
const starterRules={
 date:{name:'Document date',dtype:'Date',pattern:'Date:'},
 total:{name:'Quotation total',dtype:'Number',pattern:'Total:',when:[{...simpleCheck(),value:'Quotation'}]},
 folder:{name:'Project',method:'Copy',readFrom:'@parent'},
 label:{name:'Department',checks:[{field:'@folder',op:'contains',value:'Invoices'}],result:'Accounting'},
 adjacent:{name:'Has purchase order',checks:[{field:'@same',op:'starts with',value:'PO-'}],result:'Yes',fallback:'No'},
 sibling:{name:'Order filename',location:'sibling',take:'Filename',currentType:'Invoice',targetType:'Purchase order',checks:[]}
}
function starter(key){
 edit()
 const preset=JSON.parse(JSON.stringify(starterRules[key]))
 Object.assign(draft.value,preset)
 if(preset.when)mode.value='type'
 let suffix=2
 while(info.value.rules.some(r=>r.name.toLowerCase()===draft.value.name.toLowerCase()))draft.value.name=preset.name+' '+suffix++
}
function resetInput(c){if(group.value==='link'){defaultMatch=null;return}c.op=['Document Type','@folder','@parent'].includes(c.field)?'equals':'contains';c.value=''}
const textOnly=computed(()=>!needsFile.value&&draft.value.method!=='Document type')
function open(){editing.value=true;error.value='';notice.value='';nextTick(()=>{drawer.value.showModal();drawer.value.scrollTop=0})}
function edit(r,conditional=false){
 extra.value=[];job.value=null;tests.value=null;sample.value='';sheets.value=null;applyTo.value=selected.value.length?'selected':'all'
 draft.value=r?JSON.parse(JSON.stringify(r)):{name:'',kind:group.value,source:'',dtype:'Text',method:group.value==='classify'?'Conditions':'After label',pattern:'',end:'',checks:[],join:'AND',result:'',fallback:'',rows:[],target:'',currentType:'',targetType:'Purchase order',take:'Document Type',enabled:true,version:0,readFrom:'Raw text',location:'any',folderName:'',when:[],whenJoin:'AND'}
 const w=draft.value.when
 mode.value=!w.length?'all':w.length===1&&w[0].field==='Document Type'&&w[0].op==='equals'?'type':'custom'
 if(conditional)setMode('type')
 if(!draft.value.checks.length&&(draft.value.method==='Conditions'||(group.value==='link'&&draft.value.location==='any')))addCheck()
 defaultMatch=!r&&group.value==='link'?draft.value.checks[0]:null
 open()
}
function choose(k){draft.value.rows=sheets.value[k];if(!draft.value.version)draft.value.name=k}
function upload(e){const f=e.target.files[0];if(!f)return;run(async()=>{const form=new FormData();form.set('file',f);sheets.value=await api('/api/flow/excel','POST',form);choose(Object.keys(sheets.value)[0])})}
watch([draft,sample,extra],()=>{tests.value=null},{deep:true})
function payload(){return {rule:draft.value,additional:extra.value.map(x=>({...draft.value,...x,version:0})), files:selected.value,text:textOnly.value?sample.value:'',scope:applyTo.value}}
function test(){run(async()=>{
 const body=payload(),all=[]
 for(const rule of [body.rule,...body.additional]){
  const result=await api('/api/flow/test','POST',{...body,rule,additional:[]})
  all.push(...result.map(x=>({...x,filename:rule.name+' · '+x.filename})))
 }
 tests.value=all
})}
function save(){run(async()=>{
 await api('/api/flow/save','POST',payload())
 drawer.value.close();selected.value=[];notice.value='Field saved. Check the queue for progress.'
 switchTab('Queue')
})}
function review(j){run(async()=>{
 job.value={...j};candidates.value=[]
 if(j.lane===3)candidates.value=await api('/api/flow/candidates?'+new URLSearchParams({file:j.file,name:j.name}))
 open()
})}
function verify(reset){run(async()=>{await api('/api/flow/review','POST',{...job.value,reset});drawer.value.close();await load()})}
onMounted(async()=>{
 if(!home)window.addEventListener('hashchange',()=>switchTab(location.hash==='#related'&&extraction?'Related files':location.hash==='#queue'?'Queue':tabs[0]))
 await load()
 types.value=(await api('/api/search')).types
 setInterval(()=>{if(!document.hidden&&!editing.value&&!busy.value&&(home||!defs.value))load()},5000)
})
const ordered=computed(()=>info.value?[0,1,2,5,3,4].map(i=>info.value.lanes[i]).filter(Boolean):[])
const groups=computed(()=>group.value!=='extract'?[{label:'',fields:visible.value}]:[
 {label:'General fields',fields:visible.value.filter(r=>r.lane===1)},
 {label:'Conditional fields',fields:visible.value.filter(r=>r.lane!==1)}
])
return {...common,groups,ordered,places,neighbors,fieldLabel,operatorLabel,placeLabel,methodLabel,pickable,savedFields,dateFields,valueSources,usesInput,mode,setMode,simpleCheck,changeMethod,changePlace,applies,summarize,starter,resetInput,textOnly,showAdvanced,extra,home,info,scope,title,intro,urls,tab,tabs,group,noun,visible,defs,coverage,selected,query,status,statuses,offset,more,rows,load,reloadJobs,page,switchTab,allPaused,pauseAll,scanAction,metrics,total,control,configure,describe,sourceName,drawer,editing,draft,job,candidates,types,tests,sample,methods,operators,available,sheets,applyTo,example,edit,addCheck,choose,upload,test,save,review,verify}
