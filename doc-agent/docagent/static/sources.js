const configured=ref(true),paths=ref(['']),register=ref(true),canBrowse=ref(false)
function browse(index){
 const target=draft.value
 run(async()=>{
  notice.value='Select a folder in the Windows dialog.'
  try{
   const result=await api('/api/source-setup/browse','POST',{})
   if(!result.path)return
   if(index!==undefined)paths.value[index]=result.path
   else if(editor.value.open && target===draft.value){
    target.path=result.path
    target.source_type=result.source_type
    if(!target.name || target.name===suggestedName){
     target.name=result.name
     suggestedName=result.name
    }
   }
  }finally{notice.value=''}
 })
}
function saveRoots(){
 run(async()=>{
  await api('/api/source-setup','POST',{paths:paths.value,register:register.value})
  sessionStorage.removeItem('rich-skip-setup')
  await refresh()
  notice.value=register.value?'Folders saved. Choose Scan when ready.':'Folders saved. Add a source folder to start.'
 })
}
const tab=ref(typeof location!=='undefined'&&location.hash==='#activity'?'activity':'sources'),sources=ref([]),jobs=ref([]),job=ref(null),selected=ref(''),full=ref(false)
const editor=ref(),draft=ref({}),files=ref([]),states=ref([]),state=ref(''),term=ref(''),limit=ref(100)
const filtered=computed(()=>files.value.filter(f=>(!state.value||state.value===f.state)&&[f.relative,f.root,f.current_name,f.tags,f.author,f.code,f.id].join(' ').toLowerCase().includes(term.value.toLowerCase())))
const running=computed(()=>['Queued','Running','Pausing'].includes(job.value?.status))
const sections={sources:'Sources',activity:'Scan activity',status:'File status'}
const scanLabels={discovered:'Discovered',processed:'Processed',successful:'Successful',skipped:'Skipped',failed:'Failed',needs_review:'Needs review',directory_errors:'Directory errors'}
const scanFilter=ref(''),scanLimit=ref(100)
const bySize=ref(false)
try{bySize.value=localStorage.getItem('rich-files-metric')==='size'}catch{}
watch(bySize,value=>{try{localStorage.setItem('rich-files-metric',value?'size':'count')}catch{}})
function formatSize(bytes){
 if(!Number.isFinite(bytes))return 'Unknown'
 const units=['B','KB','MB','GB','TB','PB']
 let i=0
 while(bytes>=1000 && i<units.length-1){bytes/=1000;i++}
 return Number(bytes.toFixed(2))+' '+units[i]
}
function totalSize(rows){
 let bytes=0,missing=0
 for(const f of rows){
  if(f.change_kind==='directory')continue
  if(Number.isFinite(f.size))bytes+=f.size
  else missing++
 }
 return {bytes,missing}
}
function sizeLabel(total){
 return total.missing && !total.bytes?'Unknown':formatSize(total.bytes)+(total.missing?'+':'')
}
function matchesScan(f,key){
  if(f.change_kind==='directory')return key==='directory_errors' && !!f.error
  switch(key){
   case 'discovered':return true
   case 'processed':return f.status!=='Pending'
   case 'successful':return f.status==='Indexed'
   case 'skipped':return f.status==='Skipped'
   case 'failed':return f.status==='Failed'
   case 'needs_review':return !!f.needs_review
   default:return false
  }
}
const scanRows=computed(()=>{
 const rows=job.value?.files||[]
 return scanFilter.value?rows.filter(f=>matchesScan(f,scanFilter.value)):rows
})
const scanSizes=computed(()=>Object.fromEntries(Object.keys(scanLabels).map(key=>
 [key,totalSize((job.value?.files||[]).filter(f=>matchesScan(f,key)))])))
const stateSizes=computed(()=>Object.fromEntries(states.value.map(s=>[s,totalSize(files.value.filter(f=>f.state===s))])))
const selectedSize=computed(()=>totalSize(tab.value==='activity'?scanRows.value:filtered.value))
const stateCounts=computed(()=>{
 const counts={}
 for(const file of files.value)counts[file.state]=(counts[file.state]||0)+1
 return counts
})
watch(selected,()=>{scanFilter.value='';scanLimit.value=100;job.value=null})
watch(scanFilter,()=>{scanLimit.value=100})
watch([term,state],()=>{limit.value=100})
let suggestedName=''
function edit(s){
 error.value=''
 suggestedName=''
 draft.value=s?{...s,recursive:s.recursive!==0}:{recursive:true,name:'',path:'',source_type:'local',enabled:true,description:''}
 editor.value.showModal()
 if(!s && canBrowse.value)browse()
}
function save(){run(async()=>{
 const {id,name,path,description,enabled,source_type}=draft.value
 await api('/api/sources'+(id?'/'+id:''),id?'PUT':'POST',{name,path,description:description||'',enabled,source_type,recursive:draft.value.recursive!==false})
 editor.value.close();await refresh();notice.value='Folder saved. Start a scan when ready.'
})}
function remove(){if(confirm('Remove the registration? Original files will stay in place.'))run(async()=>{
 await api('/api/sources/'+draft.value.id,'DELETE');editor.value.close();await refresh()
})}
let scanning=false
async function inventory(){
 const data=await api('/api/files')
 scanning=data.scanning
 files.value=data.files;states.value=data.states
}
let jobRequest=0
async function loadJob(){
 const request=++jobRequest
 const id=selected.value
 const result=id?await api('/api/source-scans/'+id):null
 if(id===selected.value && request===jobRequest){
  job.value=result
  const summary=jobs.value.find(j=>j.id===id)
  if(summary && result)summary.status=result.status
 }
}
async function refresh(){
 if(tab.value==='status'){
  await inventory()
  return
 }
 const setup=await api('/api/source-setup')
 configured.value=!setup.required
 canBrowse.value=setup.browse
 if(!configured.value)return
 sources.value=await api('/api/sources')
 scanSelection.value=scanSelection.value.filter(id=>sources.value.some(s=>s.id===id&&s.enabled))
 jobs.value=await api('/api/source-scans')
 if(!jobs.value.some(j=>j.id===selected.value))selected.value=jobs.value[0]?.id||''
 if(tab.value==='activity')await loadJob()
}
function toggleSource(s){run(async()=>{
 await api('/api/sources/'+s.id+'/enabled','PATCH',{enabled:!s.enabled})
 await refresh()
})}
const scanSelection=ref([])
const setupScan=ref(), plan=ref([]), scanTarget=ref(null), scanSubset=ref(false)
function scan(s,subset=false){run(async()=>{
 scanTarget.value=s||null;scanSubset.value=subset
 plan.value=(await api('/api/flow')).lanes.map(l=>({...l,original:l.auto}))
 setupScan.value.showModal()
})}
function beginScan(){run(async()=>{
 const s=scanTarget.value,subset=scanSubset.value
 for(const l of plan.value)if(l.original!==l.auto)await api('/api/flow/control','POST',{lane:l.lane,action:'settings',auto:!!l.auto,paused:!!l.paused,workers:l.workers})
 setupScan.value.close()
 const result=await api(s?'/api/sources/'+s.id+'/scans':'/api/sources/scan-all','POST',{full:full.value,...(subset?{selected:scanSelection.value}:{})})
 selected.value=s?result.id:result.jobs[0]?.id||''
 tab.value='activity'
 await refresh()
 const scans=s?[result]:result.jobs
 const paused=scans.filter(j=>['Paused','Pausing'].includes(j.status)).length
 notice.value=paused?'Paused scans stay on hold. Select a paused scan to continue it.':s?'Scan queued.':scans.length+' scans queued.'
 error.value=result.errors?.map(e=>e.error).join(' ')||''
})}
function controlScan(action){run(async()=>{
 const id=selected.value
 ++jobRequest
 job.value=await api('/api/source-scans/'+id+'/'+action,'POST',{})
 await refresh()
})}
watch(tab,()=>{if(!busy.value)run(refresh)})
onMounted(()=>run(refresh))
let polling=false
setInterval(async()=>{
 if(polling||busy.value||tab.value==='sources')return
 if(tab.value==='activity'&&!running.value)return
 if(tab.value==='status'&&!scanning)return
 polling=true
 try{
  if(tab.value==='status'){
   await inventory()
   return
  }
  await loadJob()
  if(tab.value==='activity'&&!running.value)await refresh()
 }catch(e){error.value=e.message}finally{polling=false}
},2500)
return {...common,toggleSource,setupScan,plan,scanTarget,scanSubset,beginScan,scanSelection,bySize,formatSize,sizeLabel,scanSizes,stateSizes,selectedSize,sections,scanLabels,scanFilter,scanRows,scanLimit,stateCounts,configured,paths,register,canBrowse,browse,saveRoots,tab,sources,jobs,job,selected,full,editor,draft,files,states,state,term,limit,filtered,running,edit,save,remove,loadJob,refresh,scan,controlScan}
