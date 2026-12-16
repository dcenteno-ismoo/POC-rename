const current=ref(localStorage.getItem('rich-chat')||''),chats=ref([]),turns=ref([]),question=ref(''),asking=ref(''),messages=ref(),input=ref()
const prompts=['Show my five latest purchase orders.','Which documents mention stainless steel?','Which documents require review?']
const pending=computed(()=>turns.value.some(t=>t.status==='pending'))
const references=computed(()=>{
 const groups=new Map()
 for(const turn of turns.value)for(const claim of turn.response?.claims||[])for(const ref of claim.references||[]){
  const list=groups.get(ref.document_id)||[]
  if(!list.some(r=>r.source_id===ref.source_id&&r.excerpt===ref.excerpt))list.push(ref)
  groups.set(ref.document_id,list)
 }
 return [...groups]
})
function reveal(id){
 const el=document.getElementById('source-'+id)
 if(el){el.querySelector('details').open=true;el.scrollIntoView({behavior:'smooth',block:'nearest'})}
}
function reset(){current.value='';turns.value=[];question.value='';localStorage.removeItem('rich-chat');error.value=''}
async function list(){chats.value=await api('/api/chats')}
async function scroll(){await nextTick();messages.value.scrollTop=messages.value.scrollHeight}
async function openChat(){
 if(!current.value)return reset()
 const id=current.value
 turns.value=[]
 const chat=await api('/api/chats/'+id)
 if(current.value!==id)return
 localStorage.setItem('rich-chat',id)
 turns.value=chat.turns;await scroll()
}
function remove(){if(confirm('Delete this conversation and its messages?'))run(async()=>{
 await api('/api/chats/'+current.value,'DELETE');reset();await list()
})}
function enter(event){if(!event.isComposing){event.preventDefault();send(question.value)}}
async function send(text,retry){
 if(!text.trim()||pending.value||busy.value)return
 await run(async()=>{
  asking.value=text;await scroll()
  try{
   if(!current.value)current.value=(await api('/api/chats','POST')).id
   localStorage.setItem('rich-chat',current.value)
   const data=await api('/api/chats/'+current.value+'/messages','POST',{question:text.trim(),request_id:retry||crypto.randomUUID()})
   turns.value=data.turns;question.value='';await list()
  }catch(e){if(current.value)await openChat();throw e}
  finally{asking.value='';await scroll()}
 })
 await nextTick();input.value.focus()
}
onMounted(()=>run(async()=>{await list();if(chats.value.some(c=>c.id===current.value))await openChat();else reset()}))
setInterval(()=>{if(pending.value&&!busy.value)run(async()=>{
 const chat=await api('/api/chats/'+current.value)
 turns.value=chat.turns
 if(!pending.value){await list();await scroll()}
})},2500)
return {...common,current,chats,turns,question,asking,messages,input,prompts,pending,references,reveal,reset,remove,openChat,send,enter}
