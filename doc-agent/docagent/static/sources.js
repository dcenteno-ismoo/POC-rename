const configured=ref(true),paths=ref(['']),register=ref(true),canBrowse=ref(false)
function browse(index){
 run(async()=>{
  notice.value='Select a folder in the Windows dialog.'
  try{
   const result=await api('/api/source-setup/browse','POST',{})
   if(result.path)paths.value[index]=result.path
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
const tab=ref('sources'),sources=ref([]),jobs=ref([]),job=ref(null),selected=ref(''),full=ref(false)
const editor=ref(),draft=ref({}),files=ref([]),states=ref([]),state=ref(''),term=ref(''),limit=ref(100)
const filtered=computed(()=>files.value.filter(f=>(!state.value||state.value===f.state)&&[f.relative,f.root,f.current_name,f.tags,f.author,f.code,f.id].join(' ').toLowerCase().includes(term.value.toLowerCase())))
const running=computed(()=>['Queued','Running'].includes(job.value?.status))
function edit(s){error.value='';draft.value=s?{...s}:{name:'',path:'',source_type:'local',enabled:true,description:''};editor.value.showModal()}
function save(){run(async()=>{
 const {id,name,path,description,enabled,source_type}=draft.value
 await api('/api/sources'+(id?'/'+id:''),id?'PUT':'POST',{name,path,description:description||'',enabled,source_type})
 editor.value.close();await refresh();notice.value='Folder saved. Start a scan when ready.'
})}
function remove(){if(confirm('Remove the registration? Original files will stay in place.'))run(async()=>{
 await api('/api/sources/'+draft.value.id,'DELETE');editor.value.close();await refresh()
})}
async function inventory(){
 const data=await api('/api/files')
 files.value=data.files;states.value=data.states
}
async function loadJob(){
 const id=selected.value
 const result=id?await api('/api/source-scans/'+id):null
 if(id===selected.value)job.value=result
}
async function refresh(){
 if(tab.value!=='sources')await inventory()
 const setup=await api('/api/source-setup')
 configured.value=!setup.required
 canBrowse.value=setup.browse
 if(!configured.value)return
 sources.value=await api('/api/sources')
 jobs.value=await api('/api/source-scans')
 if(!selected.value)selected.value=jobs.value[0]?.id||''
 if(tab.value==='activity')await loadJob()
}
function scan(s){run(async()=>{
 const result=await api(s?'/api/sources/'+s.id+'/scans':'/api/sources/scan-all','POST',{full:full.value})
 selected.value=s?result.id:result.jobs[0]?.id||''
 tab.value='activity'
 await refresh()
 notice.value=s?'Scan queued.':result.jobs.length+' scans queued.'
 error.value=result.errors?.map(e=>e.error).join(' ')||''
})}
function cancel(){run(async()=>{await api('/api/source-scans/'+selected.value+'/cancel','POST');await refresh()})}
watch(tab,()=>{if(!busy.value)run(refresh)})
onMounted(()=>run(refresh))
let polling=false
setInterval(async()=>{
 if(polling||busy.value||tab.value!=='activity'||!running.value)return
 polling=true
 try{await loadJob();if(!running.value)await refresh()}catch(e){error.value=e.message}finally{polling=false}
},2500)
return {...common,configured,paths,register,canBrowse,browse,saveRoots,tab,sources,jobs,job,selected,full,editor,draft,files,states,state,term,limit,filtered,running,edit,save,remove,loadJob,refresh,scan,cancel}
