const tools={advanced:'Batch Size',classification:'Classification Rules',maps:'Lookup Maps',rules:'Rules Builder',tags:'Tag Rules',versions:'Rule history'}
const revisions=ref([])
const initial=location.hash.slice(1)
const tab=ref(Object.hasOwn(tools,initial)?initial:'batches')
const advanced=computed(()=>Object.hasOwn(tools,tab.value))
const dialog=ref(),history=ref([]),drafts=ref([]),selected=ref(null),active=ref(null)
const available=ref([]),size=ref(50),limit=ref(50),ruleCount=ref(0)
const ruleBook=ref(null)
const classified=ref([])
const chosen=ref([]),term=ref(''),name=ref(''),shown=ref(100)
const matches=computed(()=>available.value.filter(f=>[f.previous_name,f.previous_folder,f.tags].join(' ').toLowerCase().includes(term.value.trim().toLowerCase())))
const unselected=computed(()=>matches.value.filter(f=>!chosen.value.includes(f.id)))
const outcome=ref('All')
const outcomes=['All','Succeeded','Failed','Skipped']
const resultRows=computed(()=>selected.value?.files.filter(f=>outcome.value==='All'||f.status===outcome.value)||[])
async function showResults(batch){
 selected.value=batch
 outcome.value='All'
 await nextTick()
 document.getElementById('batch-results').scrollIntoView({block:'start'})
}
let builder,loading,version=0
const classification=ref(null),builtins=ref({}),sample=reactive({filename:'',text:'',result:null})
const condition=()=>({source:'text',op:'contains',value:''})
function addType(){
 classification.value.rules.push({name:'',code:'',enabled:true,join:'AND',conditions:[condition()]})
}
function moveType(index,step){
 const rules=classification.value.rules
 rules.splice(index+step,0,rules.splice(index,1)[0])
}
function removeType(index){
 const rules=classification.value.rules
 if(!rules[index].name||confirm('Remove '+rules[index].name+'? Check any rename rules using this type.'))rules.splice(index,1)
}
watch(()=>[classification.value,sample.text,sample.filename],()=>{sample.result=null},{deep:true})
function previewType(){
 run(async()=>{
  sample.result=await api('/api/files/classification/test','POST',{...classification.value,text:sample.text,filename:sample.filename})
 })
}
function readSample(event){
 const file=event.target.files[0]
 if(!file)return
 event.target.value=''
 run(async()=>{
  const body=new FormData()
  body.append('file',file)
  body.append('relative',file.name)
  const result=await api('/api/files/rule-test','POST',body)
  sample.filename=file.name
  sample.text=result.text
 })
}
function saveTypes(){
 run(async()=>{
  classification.value=await api('/api/files/classification','PUT',classification.value)
  loading=null
  notice.value='Classification rules saved. Reopen Search to refresh its type list.'
 })
}
const tester=ref(null)
const test=reactive({name:'',types:[],type:'',mode:'Free text',filename:'sample.pdf',text:'',files:[],rows:[],busy:false,saved:false,message:'',error:''})
function resetResults(){
 test.rows=[];test.saved=false;test.message='';test.error=''
}
function changeMode(mode){
 if(mode===test.mode)return
 resetResults()
 test.files=[];test.mode=mode
 test.type=mode==='Free text'&&test.types.includes(test.scope)?test.scope:''
}
function chooseFiles(event){
 resetResults()
 test.files=Array.from(event.target.files)
 test.message=test.files.length+' files selected'
}
function openTester(name,scope,types){
 resetResults()
 test.name=name;test.scope=scope;test.types=types
 test.type=test.mode==='Free text'&&types.includes(scope)?scope:''
 tester.value.showModal()
}
async function runTest(){
 resetResults()
 test.busy=true
 const files=test.mode==='Free text'?[null]:test.files
 const inputs=[],errors=[]
 try{
  for(const [i,file] of files.entries()){
   const relative=file?(file.webkitRelativePath||file.name):test.filename.trim()
   test.message='Reading '+(i+1)+' of '+files.length+' · '+relative
   const body=new FormData()
   body.append('relative',relative)
   if(file)body.append('file',file)
   else body.append('text',test.text)
   try{inputs.push(await api('/api/files/rule-test','POST',body))}
   catch(e){errors.push({path:relative,issue:e.message,confirmed:false})}
  }
  test.rows=[...builder.testSamples(inputs,test.type),...errors]
  const issues=test.rows.filter(r=>r.issue).length
  test.message=issues?issues+' need attention. Adjust the rule or inputs and test again.':'Check each proposed name and destination below.'
 }catch(e){test.error=e.message}
 finally{test.busy=false}
}
async function confirmTest(){
 if(!test.rows.length||!test.rows.every(r=>r.confirmed&&!r.issue))return
 test.busy=true
 try{
  test.saved=await builder.saveSettings()
  if(test.saved)test.message='Confirmed. Rules and maps saved. No files were renamed.'
  else test.error=document.getElementById('help').textContent
 }finally{test.busy=false}
}
async function refresh(){
 const [inventory,batches]=await Promise.all([api('/api/files'),api('/api/files/history')])
 drafts.value=inventory.drafts
 const reserved=new Set(inventory.drafts.flatMap(b=>b.ids))
 available.value=inventory.files.filter(f=>f.document_id&&!f.output&&!reserved.has(f.id)&&
   [inventory.states[1],inventory.states[4]].includes(f.state))
 size.value=limit.value=inventory.batchSize
 ruleCount.value=inventory.rules
 history.value=batches
}
function begin(){
 run(async()=>{
  await refresh()
  if(!available.value.length){notice.value='No pending files available.';return}
  ruleBook.value=null
  chosen.value=[];term.value='';name.value='';shown.value=100;tab.value='new'
 })
}
function fill(){
 const next=unselected.value.slice(0,size.value-chosen.value.length)
 chosen.value.push(...next.map(f=>f.id))
 shown.value=Math.max(shown.value,chosen.value.length)
}
function review(b){classified.value=[];active.value=b;selected.value=null;tab.value='preview'}
function create(){
 run(async()=>{
  const ids=new Set(chosen.value)
  const files=available.value.filter(f=>ids.has(f.id)).map(({id,digest})=>({id,digest}))
  const selection={name:name.value,files}
  const upload=new FormData()
  if(ruleBook.value){
   upload.append('file',ruleBook.value)
   upload.append('selection',JSON.stringify(selection))
  }
  const result=ruleBook.value?await api('/api/files/drafts/excel','POST',upload):await api('/api/files/drafts','POST',selection)
  if(ruleBook.value)loading=null
  await refresh()
  const draft=drafts.value.find(b=>b.id===result.id)
  if(draft)review(draft)
  else tab.value='batches'
 })
}
function discard(b){
 if(!confirm('Discard this draft and return its files to the queue? No files will be deleted.'))return
 run(async()=>{await api('/api/files/drafts/'+b.id,'DELETE');await refresh()})
}
function saveSize(){
 run(async()=>{
  const result=await api('/api/files/batch-size','PUT',{size:limit.value})
  size.value=result.size
  notice.value='Batch size saved. Up to '+size.value+' files per batch.'
 })
}
function apply(e){
 const form=new FormData(e.target)
 run(async()=>{
  await api('/api/files/rules','POST',form)
  await refresh()
  builder=loading=null
  notice.value='Tag rules applied.'
 })
}
async function display(){
 const seq=++version
 window.history.replaceState(null,'','#'+(advanced.value?tab.value:'batches'))
 error.value=notice.value=''
 if(tab.value==='versions'){
  try{revisions.value=await api('/api/files/versions')}
  catch(e){if(seq===version)error.value=e.message}
  return
 }
 if(tab.value==='classification'&&!classification.value){
  try{
   const result=await api('/api/files/classification')
   if(seq===version){classification.value=result.config;builtins.value=result.defaults}
  }catch(e){if(seq===version)error.value=e.message}
  return
 }
 if(!['rules','maps','preview'].includes(tab.value))return
 const pane=document.getElementById('pane')
 pane.textContent='Loading indexed files…'
 try{
  const load=()=>Promise.all([api('/api/files/batch'+(tab.value==='preview'?'?draft='+encodeURIComponent(active.value.id):'')),import('/assets/batch.js')])
  if(tab.value==='preview'){
   const [data,module]=await load()
   if(seq!==version)return
   const draft=active.value
   classified.value=data.files.filter(f=>f.batchFields)
   const saved=new Set(draft.ids)
   const batch=module.start(data,viewFile,async()=>{
    builder=loading=null
    await refresh()
    tab.value='batches'
   },{id:draft.id,ids:saved,limit:size.value})
   batch.preview()
   return
  }
  loading??=load()
  const [data,module]=await loading
  if(seq!==version)return
  if(!builder)builder=module.start(data,viewFile,refresh,null,openTester)
  else builder.updateTypes(data)
  if(tab.value==='maps')builder.mapPage()
  if(tab.value==='rules')builder.ruleBuilder()
 }catch(e){if(seq===version){error.value=e.message;pane.textContent='';loading=null}}
}
watch(tab,display)
onMounted(()=>{run(refresh);display()})
return {...common,revisions,classified,ruleBook,classification,builtins,sample,condition,addType,moveType,removeType,previewType,readSample,saveTypes,test,tester,changeMode,chooseFiles,resetResults,runTest,confirmTest,outcome,outcomes,resultRows,showResults,tab,dialog,history,selected,advanced,tools,available,drafts,size,limit,ruleCount,active,chosen,term,name,shown,matches,unselected,refresh,begin,fill,create,review,discard,saveSize,apply}
