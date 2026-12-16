const blank={q:'',source:'',kind:'',tag:'',lifecycle:''}
const filters=reactive({...blank}),items=ref([]),states=ref([]),sources=ref([]),tags=ref([]),types=ref([])
const searched=ref(false),total=ref(0),offset=ref(0)
const setup=ref(false)
function later(){setup.value=false;sessionStorage.setItem('rich-skip-setup','1')}
let version=0
function reset(){version++;items.value=[];busy.value=false;searched.value=false;error.value=''}
function clear(){Object.assign(filters,blank);reset()}
watch(filters,reset,{flush:'sync'})
async function search(start){
 reset()
 if(!Object.values(filters).some(v=>v.trim()))return
 const id=version
 busy.value=true
 try{
  const result=await api('/api/search?'+new URLSearchParams({...filters,offset:start}))
  if(id!==version)return
  items.value=result.items;total.value=result.total;offset.value=start;searched.value=true
 }catch(e){if(id===version)error.value=e.message}
 finally{if(id===version)busy.value=false}
}
onMounted(async()=>{
 try{
  const options=await api('/api/search')
  setup.value=options.setup_required&&!sessionStorage.getItem('rich-skip-setup')
  states.value=options.states;sources.value=options.sources;tags.value=options.tags;types.value=options.types
 }catch(e){error.value=e.message}
})
return {...common,setup,later,filters,items,states,sources,tags,types,searched,total,offset,search,clear}
