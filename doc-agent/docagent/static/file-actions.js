const fileDialog=ref(null)
const viewer=reactive({data:null,tab:'text',locked:false,password:'',error:'',message:'',busy:false})
let detailRequest=0
watch([()=>viewer.tab,()=>viewer.data],async ([tab,data],previous,onCleanup)=>{
 viewer.details=null
 viewer.detailError=''
 if(tab!=='details'||!data?.document)return
 let active=true
 onCleanup(()=>{active=false})
 viewer.loadingDetails=true
 try{
  const row=await api('/api/documents/'+encodeURIComponent(data.document))
  if(active)viewer.details=row
 }catch(e){if(active)viewer.detailError=e.message}
 finally{if(active)viewer.loadingDetails=false}
})
async function viewFile(id,kind='file',tab='text'){
 const seq=++detailRequest
 Object.assign(viewer,{id,kind,tab,data:null,busy:true,locked:false,password:'',message:'',error:''})
 if(!fileDialog.value.open)fileDialog.value.showModal()
 try{
  const response=await fetch('/api/file-details/'+kind+'/'+encodeURIComponent(id))
  if(seq!==detailRequest||!fileDialog.value.open)return
  if(response.status===403){viewer.locked=true;return}
  const result=await response.json()
  if(!response.ok)throw Error(result.detail||'File details unavailable.')
  if(seq===detailRequest&&fileDialog.value.open)viewer.data=result
 }catch(e){viewer.error=e.message}
 finally{if(seq===detailRequest)viewer.busy=false}
}
async function unlockFile(){
 viewer.busy=true;viewer.error=''
 try{
  const response=await fetch('/unlock',{method:'POST',body:new URLSearchParams({password:viewer.password,next:'/search'})})
  if(!response.redirected||!response.ok)throw Error('Incorrect password. Try again.')
  const lock=document.getElementById('lock'),unlock=document.getElementById('unlock')
  if(lock)lock.hidden=false
  if(unlock)unlock.hidden=true
  if(fileDialog.value.open)await viewFile(viewer.id,viewer.kind,viewer.tab)
 }catch(e){viewer.error=e.message}
 finally{viewer.password='';viewer.busy=false}
}
async function copyValue(value,label){
 viewer.message='';viewer.error=''
 try{await navigator.clipboard.writeText(value);viewer.message=label+' copied.'}
 catch{viewer.error='Clipboard unavailable. Select the text and copy it manually.'}
}
async function revealFile(loc){
 viewer.busy=true;viewer.message='';viewer.error=''
 try{
  await api('/api/files/'+encodeURIComponent(loc.id)+'/reveal/'+loc.target,'POST',{})
  viewer.message='Sent to Windows File Explorer.'
 }catch(e){viewer.error=e.message}
 finally{viewer.busy=false}
}
