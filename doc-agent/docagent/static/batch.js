'use strict'
async function request(path,options){
 const response=await fetch('/api/files/'+path,options)
 if(response.status===403){location.reload();throw Error('Unlock the workspace')}
 const result=await response.json()
 if(!response.ok)throw Error(result.detail||'Request failed')
 return result
}
export function start(data,viewFile,refresh,batch=null,openTester=null){
 const $=id=>document.getElementById(id)
 const relatedFiles=data.files
 const examples=relatedFiles.filter(file=>file.state!==data.done&&(!batch||batch.ids.has(file.id)))
 const settings=data.settings||{}
 const sheets={}
 const mapping=settings.mapping||{}
 let typeCodes=data.types
 const types=Object.keys(typeCodes)
 function updateTypes(next){
  if(typeCodes===next.types)return
  typeCodes=next.types
  for(const key of next.extraFields||[])names['batch.'+key]='Excel · '+key
  types.splice(0,types.length,...Object.keys(typeCodes))
  const updated=new Map(next.files.map(f=>[f.id,f.type]))
  for(const file of relatedFiles)if(updated.has(file.id))file.type=updated.get(file.id)
 }
 const defaults=types.map(type=>({type,keyword:'',tag:'',dateSource:'date',format:'YYYY-MM-DD',
  filename:'{date}_{original}',folder:'{year}/{type}'}))
 const patterns=(settings.patterns?.length?settings.patterns:defaults).map(rule=>({...rule,name:rule.name||rule.type}))
 const anyType='Any document'
 let candidatesForMatch=relatedFiles
 function validateNames(){
  const used=new Set()
  for(const rule of patterns){
   const key=rule.name.trim().toLowerCase()
   if(!key||used.has(key))throw Error('Give every rule a unique, nonempty name.')
   used.add(key)
  }
 }
 const variables=new Map(settings.variables||[])
 const omitted=new Set()
const escapeText = value => String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
function show(title,html) {
 $('title').textContent=title
 $('body').innerHTML=html
 document.querySelector('dialog').showModal()
}
function table(headers,rows){
 return '<div class="table"><table><thead><tr>'+headers.map(h=>'<th>'+h+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
}
const dateFields={date:'Document date',due:'Due date',created:'File creation date',creationDate:'Creation date (Excel rules)'}
const formats=['YYYY-MM-DD','YYYYMMDD','MMDDYYYY','DD-MM-YYYY']
const names={po:'PO number',so:'SO number',rfq:'RFQ number',client:'Client name',clientCode:'Client code',supplier:'Supplier name',supplierCode:'Supplier code',date:'Selected date',year:'Year',month:'Month',tag:'Tag',keyword:'Keyword',type:'Document type',original:'Original name'}
Object.assign(names,{typeCode:'Document type code',currentFolder:'Current folder',projectId:'Project ID',material:'Material',materialCode:'Material code'})
names.creationDate='Creation date (Excel rules)'
for(const key of data.fields||[])names['field.'+key]='Saved · '+key
for(const key of data.extraFields||[])names['batch.'+key]='Excel · '+key
for(const key of Object.keys(mapping)){
 names[key]=key+' name'
 names[key+'Code']=key+' code'
}
const builtins={...names}
for(const key of variables.keys()) names[key]=key
const decisions=new Map()
function normalizeId(value){
 return value.toUpperCase().replace(/[\s_-]/g,'')
}
const selectors={field:'Field or variable',after:'Words after a label',regex:'Regular expression',format:'Format mask'}
const selectorExamples={
 find:{after:'PO number: {}',regex:'PO number: (PO[ -]\\d+)',format:'PO ####'},
 take:{after:'SO number: {}',regex:'SO number: (SO-\\d+)',format:'SO-####'}
}
const labels={po:'PO number',so:'SO number',projectId:'Project ID',rfq:'RFQ number',reference:'Quotation reference',site:'Site',keyword:'Keyword',tag:'Tag',client:'Client',supplier:'Supplier'}
function fileText(item){return item?.testText??item?.text??''}
function literalRegex(value){
 return value.replace(/[.*+?^{}$()|[\]\\]/g,'\\$&')
}
function makeSelector(kind,pattern){
 if(kind==='field')return
 if(!pattern.trim())throw Error('Enter a pattern.')
 if(kind==='after'){
  const parts=pattern.split('{}')
  if(parts.length!==2||!parts[0].trim())throw Error('Enter a label followed by one {} placeholder.')
  const end=parts[1]?literalRegex(parts[1]):'$'
  return new RegExp(literalRegex(parts[0].trimEnd())+'[ \\t]*(.+?)'+end,'gim')
 }
 if(kind==='format'){
  const mask=Array.from(pattern,c=>c==='#'?'[0-9]':c==='@'?'[A-Za-z]':literalRegex(c)).join('')
  return new RegExp('(?<![A-Za-z0-9])'+mask+'(?![A-Za-z0-9])','gi')
 }
 return new RegExp(pattern,'gim')
}
function readValues(file,spec,step){
 const kind=spec[step]||'field'
 const key=step==='find'?spec.key:spec.field
 if(kind==='field'&&variables.get(key)?.source==='Excel workbook'){
  const result=excelValue(file,variables.get(key))
  return result.value?[result.value]:[]
 }
 if(kind==='field'&&key==='text')return [fileText(file)]
 if(kind==='field'&&extractionRules.has(key)){
  const result=extractedValue(file,key)
  return result.value?[result.value]:[]
 }
 if(kind==='field'&&key==='tag')return tagsFor(file)
 if(kind==='field')return file[key]?[file[key]]:[]
 const pattern=makeSelector(kind,spec[step+'Pattern'])
 const values=[]
 for(const match of fileText(file).matchAll(pattern)){
  const value=(match[1]??match[0]).trim()
  if(value)values.push(value)
 }
 return [...new Set(values)]
}
const operators=['Equals','Does not equal','Contains','Does not contain','Starts with','Ends with','Matches regex','Matches format','Similar to','Is empty','Is populated','Before','After','Within date range']
const resolutions=['Require exactly one','Latest document date','Earliest document date','Highest similarity','Manual review']
const condition=(left='current:po',op='Equals',right='related:po',text='')=>({left,op,right,text,leftText:'',threshold:80,start:'',end:''})
const group=(join='AND',...items)=>({join,items})
const defaultLink=group('OR',
 group('AND',condition(),condition('current:clientCode','Equals','related:clientCode')),
 group('AND',condition('current:originalPO','Is empty'),condition('current:projectId','Equals','related:projectId'),condition('current:tag','Equals','related:tag')))
const conditionalTags=Object.assign(Object.create(null),settings.conditionalTags)
function extraTags(file){
 return Object.keys(conditionalTags).filter(tag=>passes(conditionalTags[tag],file,true))
}
function tagsFor(file){return [...new Set([...file.tags,...extraTags(file)])]}
function editTags(){
 show('Conditional tags','<div class="stack"><p>Match indexed fields with AND / OR. Save rules to apply these tags to indexed documents for search and export. Save again after scanning new files. Duplicate copies share search tags.</p>'+
  table(['Tag','Matches',''],Object.keys(conditionalTags).map((tag,i)=>[escapeText(tag),relatedFiles.filter(f=>passes(conditionalTags[tag],f,true)).length,
   '<button data-condition="'+i+'">Edit</button> <button data-remove="'+i+'">Remove</button>']))+
  '<label>New tag<input id="newTag" maxlength="60"></label><button id="addTag">Set conditions</button><small id="tagError"></small></div>')
 function change(tag){
  editConditions('Tag when · '+tag,conditionalTags[tag],tree=>{
   if(tree)conditionalTags[tag]=tree
   else delete conditionalTags[tag]
   decisions.clear()
   updatePreview()
   editTags()
  },null,true,relatedFiles)
 }
 document.querySelectorAll('[data-condition]').forEach(el=>el.onclick=()=>change(Object.keys(conditionalTags)[el.dataset.condition]))
 document.querySelectorAll('[data-remove]').forEach(el=>el.onclick=()=>{
  delete conditionalTags[Object.keys(conditionalTags)[el.dataset.remove]]
  decisions.clear()
  updatePreview()
  editTags()
 })
 $('addTag').onclick=()=>{
  const tag=$('newTag').value.trim()
  if(!/^[\p{L}\p{N}_ .-]{1,60}$/u.test(tag)){$('tagError').textContent='Use letters, digits, spaces, dots, underscores or hyphens.';return}
  change(tag)
 }
}
function similarity(a,b){
 let previous=Array.from({length:b.length+1},(_,i)=>i)
 for(let i=1;i<=a.length;i++){
  const row=[i]
  for(let j=1;j<=b.length;j++){
   row.push(Math.min(previous[j]+1,row[j-1]+1,previous[j-1]+Number(a[i-1]!==b[j-1])))
  }
  previous=row
 }
 return 100*(1-previous[b.length]/Math.max(a.length,b.length,1))
}
function contextFor(file,raw=false){
 const mapped=mappedValues(file)
 const values={...file,...mapped,originalPO:file.po,client:mapped.client||file.client,supplier:mapped.supplier||file.supplier,text:fileText(file),original:file.file.slice(0,file.file.lastIndexOf('.')),
  typeCode:typeCodes[file.type]||'',year:file.date?.slice(0,4),month:file.date?.slice(5,7)}
 for(const [k,v] of Object.entries(file.processed||{}))values['field.'+k]=v
 if(!raw){
  const tags=tagsFor(file)
  values.tag=tags[0]||''
  values.tags=tags.join(', ')
 }
 for(const [key,rule] of extractionRules){
  values[key]=(raw?extractText(rule,values.text):extractedValue(file,key)).value
 }
 for(const [key,spec] of variables){
  if(spec.source==='Excel workbook')values[key]=excelValue(file,spec).value
  if(spec.source==='Custom text')values[key]=spec.value
  if(spec.source==='This file')values[key]=values[spec.field]
 }
 return values
}
function matchesRule(tree,current,related={}){
 if(tree.items){
  const children=tree.items.map(item=>matchesRule(item,current,related))
  const passing=children.filter(item=>item.pass)
  const pass=tree.join==='AND'?passing.length===children.length:passing.length>0
  const scores=passing.map(item=>item.score).filter(v=>v!=null)
  return {pass,score:scores.length?Math.max(...scores):null,
   reason:'('+children.map(item=>item.reason).join(' '+tree.join+' ')+')'}
 }
 function read(source,text){
  if(source==='fixed')return text
  const [side,key]=source.split(':')
  return String((side==='current'?current:related)[key]??'')
 }
 const {left,right,op}=tree
 const value=read(left,tree.leftText).trim()
 const expected=read(right,tree.text).trim()
 const id=Object.hasOwn(idFields,left.split(':')[1])||Object.hasOwn(idFields,right.split(':')[1])
 const normalize=id?normalizeId:s=>s.toLowerCase()
 const a=normalize(value),b=normalize(expected)
 let pass=false,score=null
 if(op==='Is empty')pass=!value
 else if(op==='Is populated')pass=!!value
 else if(op==='Within date range')pass=!!value&&value>=tree.start&&value<=tree.end
 else if(op==='Matches regex')pass=new RegExp(expected,'i').test(value)&&!!value
 else if(op==='Matches format')pass=!!value&&makeSelector('format',expected).exec(value)?.[0]===value
 else if(a&&b){
  switch(op){
   case 'Equals':pass=a===b;break
   case 'Does not equal':pass=a!==b;break
   case 'Contains':pass=a.includes(b);break
   case 'Does not contain':pass=!a.includes(b);break
   case 'Starts with':pass=a.startsWith(b);break
   case 'Ends with':pass=a.endsWith(b);break
   case 'Before':pass=Number.isFinite(Date.parse(value))&&Date.parse(value)<Date.parse(expected);break
   case 'After':pass=Number.isFinite(Date.parse(value))&&Date.parse(value)>Date.parse(expected);break
   case 'Similar to':
    if(a.length>500||b.length>500)break
    score=similarity(a,b)
    pass=score>=tree.threshold
    break
  }
 }
 const target=op==='Within date range'?tree.start+' to '+tree.end:op.startsWith('Is ')?'':expected.slice(0,55)
 return {pass,score,reason:(pass?'✓ ':'× ')+(value.slice(0,55)||'empty')+' '+op+' '+target+(score==null?'':' · '+score.toFixed(1)+'%')}
}
function passes(tree,file,raw=false){
 return !tree||matchesRule(tree,contextFor(file,raw)).pass
}
function matchCandidates(spec,sample){
 const current=contextFor(sample)
 const candidates=candidatesForMatch.filter(file=>file.id!==sample.id&&file.type===spec.type&&
  (spec.extension==='Any'||file.file.toLowerCase().endsWith('.'+spec.extension)))
 return candidates.map(file=>{
  const check=matchesRule(spec.conditions||defaultLink,current,contextFor(file))
  return {...file,...check,matched:check.reason}
 })
}
function resolveMatches(result,spec){
 const rows=result.choices
 const mode=spec.resolution||resolutions[0]
 if(!rows.length)return result
 if(mode==='Manual review')return {...result,exact:false,summary:'Manual review required'}
 if(!result.exact)return result
 if(rows.length===1)return result
 if(mode===resolutions[0])return {...result,summary:'Multiple files · select one for review'}
 const scores=rows.map(row=>mode==='Highest similarity'?row.score:Date.parse(row.date))
 if(!scores.every(Number.isFinite))return {...result,summary:'Missing score or date · review required'}
 const best=mode==='Earliest document date'?Math.min(...scores):Math.max(...scores)
 const top=rows.filter((row,i)=>scores[i]===best)
 if(top.length!==1)return {...result,summary:'Tied candidates · review required'}
 return {...result,choices:top,summary:mode+' · '+top[0].file}
}
function findRelated(spec,sample){
 if(spec.compare!=='conditions')return resolveMatches(simpleMatch(spec,sample),spec)
 const tests=matchCandidates(spec,sample)
 const choices=tests.filter(file=>file.pass)
 return resolveMatches({choices,tests,id:'Variable conditions',exact:true,error:choices.length?'':'No matching file'},spec)
}
function editConditions(title,tree,save,link=null,raw=false,samples=examples){
 const fresh=()=>link?condition():condition('current:keyword','Contains','fixed','Caltex')
 const draft=structuredClone(tree||group('AND',fresh()))
 const box=document.createElement('dialog')
 box.className='conditions'
 box.innerHTML='<div class="bar"><h2></h2><button class="cancel">Cancel</button></div><small>AND requires every condition. OR requires at least one. Group conditions to set the order.</small><section></section><h3>Sample matches</h3><div class="checks" aria-live="polite"></div><div class="row"><button class="solid apply">Apply conditions</button></div>'
 const get=q=>box.querySelector(q)
 get('h2').textContent=title
 document.body.append(box)
 box.onclose=()=>box.remove()
 get('.cancel').onclick=()=>box.close()
 function finish(value){box.close();save(value)}
 get('.apply').onclick=()=>finish(draft)
 function add(parent,tag,label=''){
  const el=document.createElement(tag)
  parent.append(el)
  el.textContent=label
  return el
 }
 function button(parent,label,fn){
  add(parent,'button',label).onclick=()=>{fn();draw()}
 }
 if(!link)add(get('.row'),'button','Clear conditions').onclick=()=>finish(null)
 const fields={originalPO:'Original PO number',...names,...labels,...dateFields,file:'Filename',text:'Document text',currentFolder:'Current folder',materialCode:'Material code'}
 if(!raw)fields.tags='All tags'
 const sources={fixed:'Fixed value'}
 for(const side of link?['current','related']:['current']){
  for(const [key,label] of Object.entries(fields)){
   if(variables.get(key)?.source!=='Related file')sources[side+':'+key]=(side==='current'?'Current · ':'Related · ')+label
  }
 }
 function control(parent,item,key,label,options,type='text'){
  const wrap=add(parent,'label',label)
  const el=add(wrap,options?'select':'input')
  if(options)for(const [value,name] of Object.entries(options))el.add(new Option(name,value))
  else el.type=type
  el.value=item[key]
  el.oninput=()=>{
   item[key]=el.value
   if(key==='op'&&el.value.startsWith('Matches '))item.right='fixed'
   if(key==='op'&&['Before','After'].includes(el.value)&&item.right==='fixed')item.text=''
   if(options)draw()
   else previewChecks()
  }
 }
 function renderGroup(parent,node,remove){
  const panel=add(parent,'div')
  panel.className='logic'
  const head=add(panel,'div')
  head.className='row'
  control(head,node,'join','Match',{AND:'All · AND',OR:'Any · OR'})
  button(head,'+ Condition',()=>node.items.push(fresh()))
  button(head,'+ Group',()=>node.items.push(group(node.join==='AND'?'OR':'AND',fresh())))
  if(remove)button(head,'Remove group',remove)
  node.items.forEach((item,i)=>{
   const drop=()=>node.items.splice(i,1)
   if(item.items)return renderGroup(panel,item,drop)
   const line=add(panel,'div')
   line.className='row clause'
   control(line,item,'left','Value',sources)
   if(item.left==='fixed')control(line,item,'leftText','Text')
   control(line,item,'op','Operator',choicesOf(...operators))
   if(item.op==='Within date range'){
    control(line,item,'start','From',null,'date')
    control(line,item,'end','Through',null,'date')
   }else if(!item.op.startsWith('Is ')){
    if(!item.op.startsWith('Matches '))control(line,item,'right','Compare with',sources)
    if(item.right==='fixed')control(line,item,'text',item.op==='Matches format'?'Mask (# digit, @ letter)':item.op==='Matches regex'?'Regex':'Value',null,['Before','After'].includes(item.op)?'date':'text')
    if(item.op==='Similar to')control(line,item,'threshold','Minimum %',null,'number')
   }
   button(line,'Remove',drop)
  })
 }
 function validate(item){
  if(item.items){
   if(!item.items.length)throw Error('Add a condition to each group.')
   return item.items.forEach(validate)
  }
  if(item.left==='fixed'&&!item.leftText.trim())throw Error('Enter a value.')
  if(item.op.startsWith('Is '))return
  if(item.op==='Within date range'){
   if(!item.start||!item.end||item.start>item.end)throw Error('Choose a valid date range.')
   return
  }
  if(item.right==='fixed'&&['Before','After'].includes(item.op)&&!/^\d{4}-\d{2}-\d{2}$/.test(item.text))throw Error('Choose a date.')
  if(item.right==='fixed'&&!item.text.trim())throw Error('Enter a comparison value.')
  if(item.op==='Matches regex')new RegExp(item.text,'i')
  if(item.op==='Similar to'&&!(item.threshold>0&&item.threshold<=100))throw Error('Set similarity above 0 and up to 100%.')
 }
 function previewChecks(){
  const list=get('.checks')
  list.replaceChildren()
  get('.apply').disabled=true
  try{
   validate(draft)
   const rows=link&&!relatedFiles.length?[]:link?matchCandidates({...link,conditions:draft},examples[link.testFile||0]||relatedFiles[0]):
    samples.map(file=>({file:file.file,...matchesRule(draft,contextFor(file,raw))}))
   if(!rows.length)add(list,'small','No candidates for this type and extension.')
   for(const row of rows){
    add(list,'b',(row.pass?'Match · ':'Skipped · ')+row.file)
    add(list,'small',row.reason)
   }
   get('.apply').disabled=false
  }catch(error){list.textContent=error.message}
 }
 function draw(){get('section').replaceChildren();renderGroup(get('section'),draft);previewChecks()}
 draw()
 box.showModal()
}

function simpleMatch(spec,sample){
 const compare=spec.compare||'id'
 const from=spec.from||spec.key
 const id=compare==='literal'?spec.literal.trim():extractionRules.has(from)?extractedValue(sample,from).value:sample[from]
 if(!id)return {error:'Missing search value',choices:[]}
 const clean=value=>compare==='id'?normalizeId(value):value.trim().toLowerCase()
 const input=clean(id)
 if(!input)return {error:'Enter an identifier',choices:[]}
 const exact=[], similar=[]
 for(const file of candidatesForMatch){
  if(file.id===sample.id||file.type!==spec.type)continue
  if(spec.extension!=='Any'&&!file.file.toLowerCase().endsWith('.'+spec.extension))continue
  const values=readValues(file,spec,'find')
  const hit=values.find(value=>compare==='literal'?clean(value).includes(input):clean(value)===input)
  if(hit)exact.push({...file,matched:hit})
  else if(compare==='id'&&spec.match==='Suggest similar IDs'){
   const near=values.find(value=>{
    const other=clean(value)
    return input.length===other.length&&input.replace(/\d/g,'#')===other.replace(/\d/g,'#')&&
     [...input].filter((c,index)=>c!==other[index]).length===1
   })
   if(near)similar.push({...file,matched:near})
  }
 }
 const choices=exact.length?exact:similar
 return {id,choices,exact:exact.length>0,error:choices.length?'':'No '+spec.type+' for '+id}
}
function lookupVariable(key,sample,values){
 const spec=variables.get(key)
 if(spec.source==='Excel workbook')return excelValue(sample,spec)
 if(spec.source==='Custom text')return {value:spec.value}
 if(spec.source==='This file')return {value:values[spec.field]}
 const {error,choices,id,exact,summary}=findRelated(spec,sample)
 if(error)return {error}
 const decision=key+'|'+sample.id
 const selected=exact&&choices.length===1?choices[0]:choices.find(item=>item.id===decisions.get(decision))
 const review={choices:exact&&choices.length===1?null:choices,decision,id}
 if(!selected)return {...review,error:summary|| (exact?'Multiple matches':'Similar ID · check match')}
 const results=readValues(selected,spec,'take')
 if(results.length!==1)return {...review,error:(results.length?'Multiple values in ':'Missing value in ')+selected.file}
 const value=results[0]
 if(/[{}<>:"|?*\\/]/.test(value))return {...review,error:'Invalid filename characters in '+selected.file}
 return {...review,value,evidence:key+' = '+value+' · '+selected.file+' via '+selected.matched}
}
const idFields={po:'PO number',so:'SO number',rfq:'RFQ number',projectId:'Project ID'}
const returnFields={...idFields,reference:'Quotation reference',keyword:'Keyword',tag:'Tag',site:'Custom variable · Site',client:'Client name',supplier:'Supplier name'}
function choice(label,id,options,current){
 return '<label>'+label+'<select id="'+id+'">'+Object.entries(options).map(([key,text])=>'<option value="'+escapeText(key)+'" '+(key===current?'selected':'')+'>'+escapeText(text)+'</option>').join('')+'</select></label>'
}
function choicesOf(...items){return Object.fromEntries(items.map(item=>[item,item]))}
function relatedEditor(spec){
 const draft={compare:'conditions',from:spec.key||'po',key:'po',field:'so',find:'field',take:'field',
  type:'Sales order',extension:'Any',match:'Exact ID',literal:'Caltex',...spec,conditions:structuredClone(spec.conditions||defaultLink),resolution:spec.resolution||resolutions[0]}
 draft.testFile='0'
 const help={after:'Use {} for the value. Capture ends at the following text or line end.',
  regex:'Returns the first capture group, or the whole match without a group.',
  format:'Use # for one digit and @ for one letter. Other characters match literally.'}
 const current={...idFields,keyword:'Keyword',tag:'Tag',client:'Client',supplier:'Supplier',currentFolder:'Current Folder'}
 const excelFields=Object.fromEntries([...variables].filter(([,v])=>v.source==='Excel workbook').map(([key])=>[key,'Excel · '+key]))
 const options={...returnFields,...excelFields,text:'Full document text',file:'Filename'}
 function selector(step){
  const kind=draft[step]
  const field=step==='find'?'key':'field'
  const control=kind==='field'?choice(step==='find'?'Look in':'Return field',field,options,draft[field]):
   '<label>Pattern<input id="'+step+'Pattern" value="'+escapeText(draft[step+'Pattern'])+'"></label><small>'+help[kind]+'</small>'
  return choice(step==='find'?'Read from candidate':'Extract using',step,selectors,kind)+control
 }
 function draw(){
  $('varFields').innerHTML='<div class="selectorLayout"><div class="stack"><fieldset class="stack"><legend>1 · Find the related file</legend>'+
   '<div class="split">'+choice('Document type','type',choicesOf(...types),draft.type)+
   choice('File format','extension',choicesOf('Any','pdf','xlsx'),draft.extension)+'</div>'+
   choice('Match by','compare',{conditions:'Variables · AND / OR',id:'Shared ID',value:'Matching field or keyword',literal:'Contains specific text'},draft.compare)+
   (draft.compare==='conditions'?'<button id="editConditions">Edit AND / OR conditions</button>':
   (draft.compare==='literal'?'<label>Search text<input id="literalSearch" value="'+escapeText(draft.literal)+'"></label>':
    choice('From current document','from',draft.compare==='id'?idFields:current,draft.from))+
   selector('find')+(draft.compare==='id'?choice('ID comparison','match',choicesOf('Exact ID','Suggest similar IDs'),draft.match)+
   '<small>Ignore spaces, hyphens and underscores. A one-digit difference requires review.</small>':''))+
   choice('Resolve matches','resolution',choicesOf(...resolutions),draft.resolution)+
   '</fieldset><fieldset class="stack"><legend>2 · Get the value</legend>'+selector('take')+'</fieldset></div>'+
   '<div class="testSide stack">'+choice('Test with current file','testFile',Object.fromEntries(examples.map((item,i)=>[String(i),item.path])),String(draft.testFile||0))+
   '<div id="capture" aria-live="polite"></div></div></div>'
  if($('editConditions'))$('editConditions').onclick=()=>editConditions('Match by · '+draft.type,draft.conditions,tree=>{draft.conditions=tree;test()},draft)
  for(const el of $('varFields').querySelectorAll('select,input')){
   el.oninput=()=>{
    const key=el.id==='literalSearch'?'literal':el.id
    draft[key]=el.value
    if(key==='compare'){
     draft.from=({id:'po',value:'keyword',literal:'keyword'})[el.value]
     draft.key=({id:'po',value:'keyword',literal:'text'})[el.value]
     draft.find='field'
    }
    if(key==='find'||key==='take')draft[key+'Pattern']=selectorExamples[key][el.value]||''
    if(['compare','find','take'].includes(key))draw()
    else test()
   }
  }
  test()
 }
 function test(){
  $('varError').textContent=''
  $('varSave').disabled=false
  try{
   for(const step of ['find','take'])makeSelector(draft[step],draft[step+'Pattern'])
   if(!relatedFiles.length){$('capture').textContent='Scan files to preview matches.';return}
   const result=findRelated(draft,examples[draft.testFile||0]||relatedFiles[0])
   const rows=result.choices.map(item=>{
    const values=readValues(item,draft,'take')
    const output=values.length===1?values[0]:values.length?'Multiple values · '+values.join(', '):'No value found'
    return '<div class="preview"><b>'+escapeText(item.file)+'</b><small>Matched '+escapeText(item.matched)+'</small>'+
     '<pre>'+escapeText(fileText(item))+'</pre><small>Captured value</small><strong>'+escapeText(output)+'</strong></div>'
   })
   const summary=result.summary||result.error||(!result.exact?'Similar ID · review required':rows.length>1?'Multiple files · review required':'One matching file')
   $('capture').innerHTML='<b>'+escapeText(summary)+'</b><small>Looking for '+escapeText(result.id||'—')+'</small>'+rows.join('')+(result.tests||[]).filter(item=>!result.choices.includes(item)).map(item=>'<small>'+escapeText(item.file+' · '+(item.pass?'Also matched':'Skipped')+' · '+item.reason)+'</small>').join('')
  }catch(error){
   $('varError').textContent=error.message
   $('varSave').disabled=true
   $('capture').textContent=error.message
  }
 }
 draw()
 return draft
}
const extractionRules=new Map()
for(const [key,label] of Object.entries(idFields)){
 const prefix=key.toUpperCase()
 const patterns=[label+': {}']
 if(key!=='projectId')patterns.push(prefix+' No.: {}',prefix+' #: {}')
 if(key==='po')patterns.push('Purchase Order No: {}')
 extractionRules.set(key,{source:'Extract from this file',required:true,mask:'',
  steps:[{kind:'regex',pattern:'\\b'+(key==='projectId'?'Project\\s*ID':prefix)+'\\s*(?:number|no\\.?|#|ID)?\\s*[:|#]\\s*([\\w./-]+)'},...patterns.map(pattern=>({kind:'after',pattern}))]})
}
for(const [key,spec] of settings.extractionRules||[]){
 extractionRules.set(key,spec)
 names[key]??=key
 idFields[key]=returnFields[key]=names[key]
}
for(const file of relatedFiles){
 for(const key of extractionRules.keys())file[key]=extractText(extractionRules.get(key),file.text).value||''
}
const extractionMethods={after:'After a label',between:'Between labels',regex:'Regex',format:'Format mask'}
const hints={after:'PO number: {}',between:'PO number: {} Date:',regex:'PO-\\d+',format:'PO-####'}
function validateStep(step){
 if(step.kind==='between'&&!step.pattern.split('{}')[1]?.trim())throw Error('Enter an ending label after {}.')
 return makeSelector(step.kind==='between'?'after':step.kind,step.pattern)
}
function extractText(rule,text){
 const mask=rule.mask?makeSelector('format',rule.mask):null
 let invalid=false
 for(const [index,step] of rule.steps.entries()){
  const candidates=new Set()
  for(const match of text.matchAll(validateStep(step))){
   const value=(match[1]??match[0]).trim()
   if(!value)continue
   if(mask){
    mask.lastIndex=0
    if(mask.exec(value)?.[0]!==value){invalid=true;continue}
   }
   candidates.add(value)
  }
  if(candidates.size>1)return {error:'Multiple values in pattern '+(index+1)+' · '+[...candidates].join(', ')}
  if(candidates.size)return {value:[...candidates][0],pattern:index+1}
 }
 if(invalid)return {error:'Value does not match '+rule.mask}
 return rule.required?{error:'No matching value'}:{value:''}
}
function extractedValue(file,key){
 if(!passes(extractionRules.get(key).conditions,file,true))return {error:'Extraction conditions not met',value:''}
 return extractText(extractionRules.get(key),fileText(file))
}
function extractionEditor(spec,active){
 const draft=structuredClone(spec.steps?spec:{required:true,mask:'',steps:[{kind:'after',pattern:'Project ID: {}'}]})
 const tests=[...new Map([...examples,...relatedFiles].map(item=>[item.id,item])).values()]
 if(!tests.length)tests.push({file:'Test text',path:'Test text',text:'',tags:[],id:'test'})
 const start=Math.max(0,tests.findIndex(item=>item[active]))
 const edits=new Map()
 $('varFields').innerHTML='<div class="selectorLayout"><div class="stack"><button id="extractWhen">Extract when · AND / OR</button><b>Patterns in priority order</b>'+
  '<small>Use {} for the value to capture. The first pattern with a valid match wins. Conditions use the original fields before filtering.</small>'+
  '<div class="stack" id="steps"></div><button id="fallback">+ Add fallback pattern</button>'+
  '<label>Expected format (optional)<input id="mask" placeholder="PO-####"></label>'+
  '<small># matches a digit and @ matches a letter. Regex returns the first capture group or the full match.</small>'+
  '<div><input type="checkbox" id="required"> <label style="display:inline" for="required">Require a value when used in a rule</label></div></div>'+
  '<div class="testSide stack">'+choice('Sample file','sampleFile',Object.fromEntries(tests.map((item,i)=>[i,item.path])),String(start))+
  '<label>Test document text<textarea id="testText" rows="9"></textarea></label>'+
  '<div class="preview" id="testResult" role="status"></div><small>Text edits are for testing only. The batch always uses indexed text.</small></div></div>'
 $('extractWhen').onclick=()=>editConditions('Extract when',draft.conditions,tree=>{draft.conditions=tree;test()},null,true,tests.map(file=>({...file,testText:edits.get(file.id)})))
 $('mask').value=draft.mask
 $('required').checked=draft.required
 function test(){
  draft.mask=$('mask').value.trim()
  draft.required=$('required').checked
  $('varError').textContent=''
  $('varSave').disabled=false
  try{
   draft.steps.forEach((step,i)=>{
    try{validateStep(step)}catch(error){throw Error('Pattern '+(i+1)+' · '+error.message)}
   })
   if(!passes(draft.conditions,{...sample(),testText:$('testText').value},true)){$('testResult').textContent='Extraction conditions not met';return}
   const result=extractText(draft,$('testText').value)
   $('testResult').textContent=result.error||(result.value?'Pattern '+result.pattern+' matched · '+result.value:'Optional value omitted')
  }catch(error){
   $('testResult').textContent=error.message
   $('varSave').disabled=true
  }
 }
 function redraw(){
  $('steps').innerHTML=draft.steps.map((step,i)=>
   '<div class="stepBox"><div class="row"><b class="grow">Pattern '+(i+1)+'</b>'+
   '<button aria-label="Move pattern up" '+(!i?'disabled':'')+'>↑</button>'+
   '<button aria-label="Move pattern down" '+(i===draft.steps.length-1?'disabled':'')+'>↓</button>'+
   '<button aria-label="Remove pattern" '+(draft.steps.length===1?'disabled':'')+'>×</button></div>'+
   choice('Method','method'+i,extractionMethods,step.kind)+
   '<label>Pattern<input id="pattern'+i+'" value="'+escapeText(step.pattern)+'"></label></div>').join('')
  document.querySelectorAll('.stepBox').forEach((box,i)=>{
   const step=draft.steps[i]
   const [up,down,remove]=box.querySelectorAll('button')
   function move(to){
    draft.steps.splice(i,1)
    draft.steps.splice(to,0,step)
    redraw()
   }
   up.onclick=()=>move(i-1)
   down.onclick=()=>move(i+1)
   remove.onclick=()=>{draft.steps.splice(i,1);redraw()}
   $('method'+i).onchange=e=>{
    step.kind=e.target.value
    step.pattern=hints[step.kind]
    $('pattern'+i).value=step.pattern
    test()
   }
   $('pattern'+i).oninput=e=>{step.pattern=e.target.value;test()}
  })
  test()
 }
 $('fallback').onclick=()=>{
  draft.steps.push({kind:'after',pattern:''})
  redraw()
  $('pattern'+(draft.steps.length-1)).focus()
 }
 function sample(){return tests[Number($('sampleFile').value)]}
 $('sampleFile').onchange=()=>{
  $('testText').value=edits.get(sample().id)??fileText(sample())
  test()
 }
 $('testText').oninput=()=>{edits.set(sample().id,$('testText').value);test()}
 $('mask').oninput=test
 $('required').onchange=test
 redraw()
 $('sampleFile').onchange()
 return {draft,edits}
}
function letter(n){return (n>=26?letter(Math.floor(n/26)-1):'')+String.fromCharCode(65+n%26)}
const excelDefaults={source:'Excel workbook',sheet:'',method:'cell',cell:'A1',label:'Date',offset:'right',matchColumn:'',matchField:'so',literal:'',output:''}
function excelValue(file,rule){
 if(!file.book)return {error:file.bookError||'Excel workbook required'}
 if(!rule)return {error:'Missing Excel rule'}
 const grid=Object.hasOwn(file.book,rule.sheet)?file.book[rule.sheet]:null
 if(!grid)return {error:'Worksheet missing'}
 const hits=[]
 const norm=value=>String(value??'').trim().toLowerCase()
 if(rule.method==='cell'){
  const match=/^([A-Z]+)([1-9]\d*)$/.exec(rule.cell.trim().toUpperCase())
  if(!match)return {error:'Use a cell address such as B4.'}
  const col=Array.from(match[1]).reduce((n,c)=>26*n+c.charCodeAt(0)-64,0)
  hits.push([Number(match[2])-1,col-1])
 }else if(rule.method==='label'){
  grid.forEach((row,r)=>row.forEach((value,c)=>{
   if(norm(value)===norm(rule.label))hits.push(rule.offset==='right'?[r,c+1]:[r+1,c])
  }))
 }else{
  if(new Set(grid[0]).size!==grid[0].length||grid[0].some(v=>!v))return {error:'Use unique, nonempty column names in row 1'}
  const input=rule.matchField==='fixed'?rule.literal:({...file,...mappedValues(file)})[rule.matchField]
  if(!norm(input))return {error:'Missing row match value'}
  const match=grid[0].indexOf(rule.matchColumn),output=grid[0].indexOf(rule.output)
  if(match<0||output<0)return {error:'Column missing'}
  grid.forEach((row,r)=>{
   if(r&&norm(row[match])===norm(input))hits.push([r,output])
  })
 }
 if(!hits.length)return {error:'No match in '+rule.sheet}
 if(hits.length>1)return {error:hits.length+' matches · refine the rule before renaming'}
 const [r,c]=hits[0],value=grid[r]?.[c]
 if(!norm(value))return {error:'Empty or unavailable cell'}
 return {value,r,c,evidence:file.file+' · '+rule.sheet+'!'+letter(c)+(r+1)+' → '+value}
}
function excelEditor(spec){
 const books=relatedFiles.filter(f=>f.book&&Object.keys(f.book).length)
 if(!books.length){
  $('varFields').textContent=relatedFiles.find(f=>f.bookError)?.bookError||'Scan an Excel workbook (.xlsx or .xlsm) first.'
  $('varSave').disabled=true
  return
 }
 let current=books.find(f=>Object.hasOwn(f.book,spec.sheet))||books[0]
 let excelSample=current.book
 const draft={...excelDefaults,...(spec.source==='Excel workbook'?spec:{})}
 const input=(label,key)=>'<label>'+label+'<input id="'+key+'" value="'+escapeText(draft[key])+'"></label>'
 function draw(){
  if(!Object.hasOwn(excelSample,draft.sheet))draft.sheet=Object.keys(excelSample)[0]
  const headers=excelSample[draft.sheet][0]
  const columns=choicesOf(...headers)
  if(!headers.includes(draft.matchColumn))draft.matchColumn=headers[0]
  if(!headers.includes(draft.output))draft.output=headers.at(-1)
  const controls=draft.method==='cell'?input('Cell address','cell'):draft.method==='label'?
   input('Find this label','label')+choice('Read the cell','offset',{right:'To the right',below:'Below'},draft.offset):
   choice('Match column','matchColumn',columns,draft.matchColumn)+
   choice('Equals','matchField',{so:'Indexed SO number',client:'Client name',clientCode:'Client code',keyword:'Keyword',fixed:'Fixed value'},draft.matchField)+
   (draft.matchField==='fixed'?input('Search value','literal'):'')+choice('Return column','output',columns,draft.output)+
   '<small>Row 1 contains headers. Exactly one data row must match.</small>'
  $('varFields').innerHTML='<div class="selectorLayout"><div class="stack">'+
   choice('Test workbook','bookId',Object.fromEntries(books.map(f=>[f.id,f.path])),current.id)+
   choice('Worksheet','sheet',choicesOf(...Object.keys(excelSample)),draft.sheet)+
   choice('Read from','method',{cell:'Cell address',label:'Cell next to a label',row:'Matching row'},draft.method)+controls+
   '</div><div class="testSide stack"><b>Worksheet preview · up to 30 rows</b><div id="excelGrid" style="overflow:auto"></div><div id="excelResult" class="preview" role="status"></div></div></div>'
  if($('varName').readOnly){
   const create=document.createElement('button')
   create.textContent='+ New Excel variable'
   create.onclick=()=>{advanced('');$('varSource').value='Excel workbook';$('varSource').onchange();$('varName').focus()}
   $('varFields').append(create)
  }
  for(const el of $('varFields').querySelectorAll('input,select'))el.oninput=()=>{
   if(el.id==='bookId'){current=books.find(f=>f.id===el.value);excelSample=current.book;draw();return}
   draft[el.id]=el.value
   if(el.id==='sheet'){

    draft.matchColumn=excelSample[draft.sheet][0][0]
    draft.output=excelSample[draft.sheet][0].at(-1)

   }
   if(['method','sheet','matchField'].includes(el.id))draw()
   else test()
  }
  test()
 }
 function test(){
  const result=excelValue(current,draft)
  const grid=excelSample[draft.sheet]
  $('excelGrid').innerHTML=table(['',...grid[0].map((_,c)=>letter(c))],grid.slice(0,30).map((row,r)=>[r+1,...row.map((v,c)=>result.r===r&&result.c===c?'<mark>'+escapeText(v)+'</mark>':escapeText(v))]))
  $('excelResult').textContent=result.error||result.evidence
  $('varSave').disabled=!!result.error
 }
 draw()
 return draft
}
function openSource(source){
 const key=[...variables].find(([,spec])=>spec.source===source)?.[0]
 advanced(key||'')
 if(!key){$('varSource').value=source;$('varSource').onchange()}
}
function advanced(active='po'){
 let related
 let extractor,excel
 const spec=extractionRules.get(active)||variables.get(active)||{source:'Extract from this file'}
 const options=Object.fromEntries([...extractionRules.keys()].map(key=>[key,(names[key]||key)+' · {'+key+'}']))
 show(spec.source==='Excel workbook'?'Excel rules · Variables':'Advanced · Variables','<div class="stack">'+
  choice('Edit variable','varList',{...options,...choicesOf(...variables.keys()),'':'+ New variable'},active)+
  '<label>Variable name<input id="varName" '+(active?'readonly':'')+' value="'+active+'" placeholder="projectCode"></label>'+
  choice('Get value from','varSource',choicesOf('Extract from this file','Custom text','This file','Excel workbook','Related file'),spec.source)+
  '<div id="varFields" class="stack"></div><small id="varError" role="alert"></small><button class="solid" id="varSave">Apply to preview</button></div>')
 $('varList').onchange=()=>advanced($('varList').value)
 $('varSource').disabled=extractionRules.has(active)
 function draw(){
  const source=$('varSource').value
  $('varSave').disabled=false
  $('varError').textContent=''
  if(source==='Extract from this file')extractor=extractionEditor(spec,active)
  if(source==='Custom text')$('varFields').innerHTML='<label>Value<input id="varText" value="'+escapeText(spec.value||'')+'"></label>'
  if(source==='This file')$('varFields').innerHTML=choice('Use field','varField',builtins,spec.field)
  if(source==='Excel workbook')excel=excelEditor(spec)
  if(source==='Related file')related=relatedEditor(spec)
 }
 draw()
 $('varSource').onchange=draw
 $('varSave').onclick=()=>{
  const key=$('varName').value.trim()
  if(!/^[a-zA-Z][a-zA-Z0-9_]*$/.test(key)||(!active&&(key in names||['book','text','path','id','digest','tags','state','file','dates','due','created','originalPO'].includes(key)))){
   $('varError').textContent='Use a unique name starting with a letter. Use letters, numbers and underscores only.'
   return
  }
  const source=$('varSource').value
  const next={source}
  if(source==='Extract from this file'){
   extractionRules.set(key,{...extractor.draft,source})
   variables.delete(key)
   names[key]=names[key]||key
   idFields[key]=returnFields[key]=names[key]
   for(const file of relatedFiles)file[key]=extractText(extractor.draft,file.text).value||''
   decisions.clear()
   document.querySelector('dialog').close()
   ruleBuilder()
   $('varHint').textContent='Updated {'+key+'} · Check the batch preview below.'
   return
  }
  if(source==='Custom text'){
   next.value=$('varText').value.trim()
   if(!next.value||/[{}<>:"|?*\\/]/.test(next.value)){
    $('varError').textContent='Enter text suitable for a filename.'
    return
   }
  }else if(source==='This file')next.field=$('varField').value
  else if(source==='Excel workbook')Object.assign(next,excel)
  else Object.assign(next,related,{source})
  variables.set(key,next)
  names[key]=key
  decisions.clear()
  document.querySelector('dialog').close()
  ruleBuilder()
  $('varHint').textContent='Use {'+key+'} in a filename or folder pattern.'
 }
}
function reviewChoices(lookup){
 const spec=variables.get(lookup.key)
 const content=lookup.choices.map((file,index)=>'<button data-pick="'+index+'">'+
  escapeText(file.path+' · '+file.matched+' → '+(readValues(file,spec,'take').join(', ')||'Missing value'))+'</button>').join('')
 show('Review related files','<p>'+escapeText(lookup.key+' · '+lookup.id+' · '+spec.type)+'</p><div class="stack">'+content+'<button id="clearPick">Leave unresolved</button></div>')
 function finish(){
  document.querySelector('dialog').close()
  updatePreview()
 }
 document.querySelectorAll('[data-pick]').forEach(btn=>btn.onclick=()=>{
  decisions.set(lookup.decision,lookup.choices[btn.dataset.pick].id)
  finish()
 })
 $('clearPick').onclick=()=>{decisions.delete(lookup.decision);finish()}
}
function pickOption(items,selected){
 return items.map(item=>'<option '+(item===selected?'selected':'')+'>'+escapeText(item)+'</option>').join('')
}
async function readWorkbook(file){
 const form=new FormData()
 form.append('file',file)
 const grids=await request('lookup',{method:'POST',body:form})
 const book=Object.create(null)
 for(const [sheet,[headers,...rows]] of Object.entries(grids)){
  if(headers.length<2||headers.some(v=>!v)||new Set(headers).size!==headers.length)continue
  const records=rows.filter(row=>row.some(Boolean)).map(row=>Object.fromEntries(headers.map((h,i)=>[h,row[i]||''])))
  if(records.length)book[sheet]=records
 }
 if(!Object.keys(book).length)throw Error('Use a header row with unique column names and at least one data row.')
 return book
}
const mapInputs={client:'Client',supplier:'Supplier',material:'Material',keyword:'Keyword',tag:'Tag',projectId:'Project ID',currentFolder:'Current Folder',type:'Document type'}
const mapTitle=key=>key[0].toUpperCase()+key.slice(1)
function mapRows(link){
 return (link.book||sheets)[link.sheet]
}
function mapPage(){
 const rows=Object.entries(mapping).map(([key,link])=>[
  '<b>'+mapTitle(key)+'</b><small>'+mapInputs[link.from]+'</small>',
  escapeText(link.file||'Sample workbook')+'<small>'+escapeText(link.sheet)+'</small>',
  escapeText(link.name)+' → '+escapeText(link.code),
  mapRows(link).length,
  '<code>{'+key+'} · {'+key+'Code}</code>',
  '<button data-map="'+key+'">Edit / replace</button>'
 ])
 $('pane').innerHTML='<div class="bar"><h2>Lookup Maps</h2><button class="solid" id="newMap">+ Upload map</button></div>'+
  '<p>Match a document value to a name or code in Excel. Use either result in filenames and destination folders.</p>'+
  table(['Map','Workbook / sheet','Name → code','Rows','Rule fields',''],rows)+
  '<div class="row"><button id="save" class="solid">Save maps and rules</button><small id="help"></small></div>'
 $('save').onclick=saveSettings
 $('newMap').onclick=()=>mapWorkbook()
 document.querySelectorAll('[data-map]').forEach(btn=>btn.onclick=()=>mapWorkbook(btn.dataset.map))
}
function mapWorkbook(existing=''){
 const original=mapping[existing]
 let book=original?.book||sheets
 let filename=original?.file||'Sample workbook'
 let key=existing||'client'
 show('Excel lookup map','<div class="stack">'+
  choice('Map type','mapType',{client:'Client',supplier:'Supplier',material:'Material',custom:'Custom map'},['client','supplier','material'].includes(key)?key:'custom')+
  '<label id="customLabel">Custom map name<input id="customKey" placeholder="warehouse" value="'+(existing||'')+'"></label>'+
  choice('Match this document field','mapFrom',mapInputs,original?.from||key)+
  '<label>Excel workbook (.xlsx)<input type="file" id="mapUpload" accept=".xlsx"></label>'+
  '<small id="fileHint"></small><div id="columns" class="stack"></div><div id="mapPreview"></div>'+
  '<small id="mapError" role="alert"></small><button class="solid" id="applyMap">Apply map to preview</button></div>')
 const apply=$('applyMap')
 const getKey=()=>$('mapType').value==='custom'?$('customKey').value.trim():$('mapType').value
 function previewRows(){
  if(!$('nameCol'))return
  const name=$('nameCol').value,code=$('codeCol').value
  const rows=book[$('sheetName').value]
  const seen=new Set()
  let invalid=0
  for(const row of rows){
   const keys=new Set([row[name].toLowerCase(),row[code].toLowerCase()])
   if([...keys].some(k=>!k||seen.has(k)))invalid++
   for(const k of keys)seen.add(k)
  }
  const id=getKey()
  let error=''
  if(!/^[a-z][a-zA-Z0-9_]*$/.test(id)||id in Object.prototype||(!Object.hasOwn(mapping,id)&&!['client','supplier','material'].includes(id)&&(id in names||id+'Code' in names)))error='Choose a unique map name starting with a lowercase letter.'
  else if(name===code)error='Select two different columns.'
  else if(invalid)error=invalid+' rows have missing or ambiguous names or codes.'
  else if(!existing&&filename==='Sample workbook')error='Select an Excel workbook to upload.'
  $('mapError').textContent=error
  apply.disabled=!!error
  apply.textContent=Object.hasOwn(mapping,id)?'Replace '+mapTitle(id)+' map':'Add map'
  $('mapPreview').innerHTML='<b>'+rows.length+' rows · First '+Math.min(rows.length,3)+'</b>'+
   table(['Name','Code'],rows.slice(0,3).map(r=>[escapeText(r[name]),escapeText(r[code])]))
 }
 function columns(sheet){
  const titles=Object.keys(book[sheet][0])
  const preferred=original?.sheet===sheet?original:null
  $('fileHint').textContent=filename+' · Use text cells to preserve leading zeros.'
  $('columns').innerHTML='<label>Worksheet<select id="sheetName">'+pickOption(Object.keys(book),sheet)+'</select></label>'+
   '<div class="split"><label>Name column<select id="nameCol">'+pickOption(titles,preferred?.name||titles[0])+'</select></label>'+
   '<label>Code column<select id="codeCol">'+pickOption(titles,preferred&&titles.includes(preferred.code)?preferred.code:titles[1])+'</select></label></div>'
  $('sheetName').onchange=()=>columns($('sheetName').value)
  $('nameCol').onchange=$('codeCol').onchange=previewRows
  previewRows()
 }
 function changeType(){
  const custom=$('mapType').value==='custom'
  $('customLabel').hidden=!custom
  $('customLabel').style.display=custom?'':'none'
  if(!custom)$('mapFrom').value=getKey()
  previewRows()
 }
 $('mapType').disabled=!!existing
 $('customKey').readOnly=!!existing
 $('mapType').onchange=changeType
 $('customKey').oninput=previewRows
 let revision=0
 $('mapUpload').onchange=async()=>{
  const file=$('mapUpload').files[0]
  if(!file)return
  const request=++revision
  apply.disabled=true
  $('columns').innerHTML=''
  $('mapPreview').textContent='Reading workbook…'
  $('mapError').textContent=''
  try{
   const loaded=await readWorkbook(file)
   if(request!==revision)return
   book=loaded
   filename=file.name
   columns(Object.keys(book)[0])
  }catch(error){
   if(request!==revision)return
   $('mapPreview').textContent=''
   $('mapError').textContent=error.message
  }
 }
 apply.onclick=()=>{
  const id=getKey()
  decisions.clear()
  mapping[id]={book,file:filename,sheet:$('sheetName').value,name:$('nameCol').value,code:$('codeCol').value,from:$('mapFrom').value}
  names[id]=builtins[id]=mapTitle(id)+' name'
  names[id+'Code']=builtins[id+'Code']=mapTitle(id)+' code'
  document.querySelector('dialog').close()
  mapPage()
 }
 apply.disabled=true
 if(original)columns(original.sheet)
 changeType()
}
function mappedValues(sample){
 const values={}
 for(const [key,link] of Object.entries(mapping)){
  const input=sample[link.from]?.toLowerCase()
  const matches=mapRows(link).filter(row=>[row[link.name],row[link.code]].some(value=>value.toLowerCase()===input))
  values[key]=matches.length===1?matches[0][link.name]:''
  values[key+'Code']=matches.length===1?matches[0][link.code]:''
 }
 if(sample.batchClient)values.clientCode=sample.batchClient
 return values
}
function dateSources(){
 const sources={...dateFields}
 for(const key of data.dateFields||[])sources['saved:'+key]='Saved · '+key
 for(const [key,v] of variables)if(v.source==='Excel workbook')sources['excel:'+key]='Excel · '+key
 for(const key of extractionRules.keys())sources['field:'+key]='Extracted · '+key
 return sources
}
function chosenDate(file,source){
 const [kind,key]=source.split(':')
 const value=kind==='saved'?file.processed?.[key]:kind==='excel'?excelValue(file,variables.get(key)).value:
  kind==='field'?extractedValue(file,key).value:file[source]
 if(!/^\d{4}-\d{2}-\d{2}$/.test(value)||!Number.isFinite(Date.parse(value)))return ''
 return new Date(value).toISOString().startsWith(value)?value:''
}
function dateOptions(index){
 const rule=patterns[index]
 return '<label>Date source<select data-index="'+index+'" data-key="dateSource">'+
  Object.entries(dateSources()).map(([key,label])=>'<option value="'+key+'" '+(rule.dateSource===key?'selected':'')+'>'+label+'</option>').join('')+
  '</select></label><label>Date format<select data-index="'+index+'" data-key="format">'+pickOption(formats,rule.format)+'</select></label>'
}
let selectedRule=0, targetField='filename'
const baseFolder=escapeText(data.root)
const fields={name:'Rule name',keyword:'Contains keyword',tag:'Has tag',filename:'Filename',folder:'Destination folder'}
function matchRule(sample,tags){
 return patterns.find(rule=>rule.enabled!==false&&(!rule.source||rule.source===sample.sourceId)&&(rule.type===anyType||rule.type===sample.type)&&
  sample.text.toLowerCase().includes(rule.keyword.trim().toLowerCase())&&
  (!rule.tag.trim()||tags.some(tag=>tag.toLowerCase()===rule.tag.trim().toLowerCase()))&&
  passes(rule.renameWhen,sample)&&passes(rule.folderWhen,sample))
}
function testSamples(samples,override){
 validateNames()
 const inputs=samples.map(s=>({...s,type:override||s.type}))
 for(const f of inputs){
  for(const [key,rule] of extractionRules)f[key]=extractText(rule,f.text).value||''
 }
 const digests=new Set(inputs.map(f=>f.digest).filter(Boolean))
 candidatesForMatch=[...inputs,...relatedFiles.filter(f=>!digests.has(f.digest))]
 try{
  return evaluateRules(inputs).map((row,i)=>{
   const chosen=patterns[selectedRule]
   const file=inputs[i]
   let issue=row.error
   if(row.rule&&row.rule!==chosen.name)issue='Matched “'+row.rule+'” instead. Check document type, conditions and priority.'
   if(!row.rule)issue='No rule matched. Check document type, keywords, tags and conditions.'
   return {path:file.path,type:file.type,filename:row.filename,folder:row.folder,rule:row.rule,issue,confirmed:false}
  })
 }finally{candidatesForMatch=relatedFiles}
}
function evaluateRules(inputs=examples){
 const seen=new Map()
 return inputs.map(sample=>{
  const row={id:sample.id,digest:sample.digest,revision:sample.revision,state:sample.state,file:sample.file,filename:'',folder:'',error:''}
  if(sample.ambiguous){row.error='Verify related file in Data Extraction';return row}
  if(omitted.has(sample.id)){row.error='Excluded';return row}
  const tags=tagsFor(sample)
  const rule=matchRule(sample,tags)
  if(!rule){row.error='No matching rule';return row}
  row.rule=rule.name
  const {client,supplier,...documentFields}=sample
  const [year,month,day]=chosenDate(sample,rule.dateSource).split('-')
  const date=year?rule.format.replace('YYYY',year).replace('MM',month).replace('DD',day):''
  const values={...documentFields,client,supplier,tag:tags[0]||'',...mappedValues(sample),typeCode:typeCodes[sample.type]||'',
    date,year,month,original:sample.file.slice(0,sample.file.lastIndexOf('.'))}
  row.details=['Rule · '+rule.name,dateSources()[rule.dateSource]+' · '+(date||'Missing or ambiguous')]
  for(const [key,value] of Object.entries(sample.processed||{})){
   values['field.'+key]=value
   row.details.push(key+' · '+value)
  }
  for(const [key,value] of Object.entries(sample.batchFields||{})){
   row.details.push(key+' · '+value)
   values['batch.'+key]=value
  }
  if(tags.length)row.details.push('Tags · '+tags.join(', '))
  for(const key of ['client','supplier','material'])if(sample[key])row.details.push(sample[key]+(values[key+'Code']?' · '+values[key+'Code']:''))
  row.reviews=[]
  const used=new Set((rule.filename+' '+rule.folder).match(/\{\w+\}/g)||[])
  for(const [key,ruleSpec] of extractionRules){
   const result=extractedValue(sample,key)
   values[key]=result.value
   if(!used.has('{'+key+'}'))continue
   if(result.error&&!row.error)row.error=names[key]+' · '+result.error
   if(result.value)row.details.push(names[key]+' · '+result.value+' (pattern '+result.pattern+')')
  }
  for(const token of used){
   const key=token.slice(1,-1)
   if(!variables.has(key))continue
   const lookup=lookupVariable(key,sample,values)
   values[key]=lookup.value
   if(lookup.evidence)row.details.push(lookup.evidence)
   if(lookup.error&&!row.error)row.error=lookup.error
   if(lookup.choices)row.reviews.push({...lookup,key})
  }
  function expand(pattern){
   return pattern.replace(/\{([^{}]*)\}/g,(_,key)=>{
    if(extractionRules.has(key)&&values[key]==='')return ''
    if(Object.hasOwn(names,key)&&values[key])return values[key]
    if(!row.error)row.error='Missing '+(['date','year','month'].includes(key)?dateSources()[rule.dateSource]:Object.hasOwn(names,key)?names[key]:'field '+key)
    return ''
   })
  }
  const stem=expand(rule.filename)
  const folder=expand(rule.folder)
  if(row.error)return row
  if([stem,...(folder?folder.split('/'):[])].some(part=>!part.trim()||/[{}<>:"|?*\\/]|[. ]$/.test(part))){
   row.error='Check name or folder'
   return row
  }
  row.filename=stem+sample.file.slice(sample.file.lastIndexOf('.'))
  row.folder=folder
  const key=(folder+'/'+row.filename).toLowerCase()
  if(seen.has(key))row.error=seen.get(key).error='Duplicate destination'
  seen.set(key,row)
  return row
 })
}
function ruleInput(index,key){
 return '<input aria-label="'+patterns[index].type+' '+fields[key]+'" data-index="'+index+'" data-key="'+key+'" value="'+escapeText(patterns[index][key])+'" placeholder="'+(key==='keyword'||key==='tag'?'Any':'Required')+'">'
}
function inputLabel(key){
 return '<label>'+fields[key]+ruleInput(selectedRule,key)+'</label>'
}
function ruleTokens(pattern){
 return pattern.match(/\{[^{}]+\}|[^{}]+|[{}]/g)||[]
}
function chip(value,field='',position=-1){
 const key=value.slice(1,-1)
 const label=value.startsWith('{')&&Object.hasOwn(names,key)?names[key]:value
 return '<button class="chip" draggable="true" data-value="'+escapeText(value)+'" data-field="'+field+'" data-pos="'+position+'" title="'+(field?'Click to remove or drag to reorder':'Click or drag to insert')+'">'+escapeText(label)+(field?' ×':'')+'</button>'
}
function lane(key){
 const tokens=ruleTokens(patterns[selectedRule][key])
 return '<div class="lane" data-lane="'+key+'"><button class="laneTitle" aria-pressed="'+(targetField===key)+'">'+fields[key]+'</button><div class="drop">'+tokens.map((v,i)=>chip(v,key,i)).join('')+'<small>'+(key==='filename'?'+ extension':'Drop here')+'</small></div></div>'
}
function placeToken(value,source,position,dest,before){
 const rule=patterns[selectedRule]
 if(source){
  const tokens=ruleTokens(rule[source])
  tokens.splice(position,1)
  rule[source]=tokens.join('')
  if(source===dest&&position<before)before--
 }
 const tokens=ruleTokens(rule[dest])
 tokens.splice(before??tokens.length,0,value)
 rule[dest]=tokens.join('')
 targetField=dest
 ruleBuilder()
}
function bindDrag(){
 let active
 for(const el of document.querySelectorAll('.chip')){
  const {value,field,pos}=el.dataset
  el.ondragstart=e=>{
   active={value,field,position:Number(pos)}
   e.dataTransfer.setData('text/plain',value)
  }
  el.ondragend=()=>{active=null}
  el.onclick=()=>{
   if(!field)return placeToken(value,'',-1,targetField)
   const tokens=ruleTokens(patterns[selectedRule][field])
   tokens.splice(Number(pos),1)
   patterns[selectedRule][field]=tokens.join('')
   targetField=field
   ruleBuilder()
  }
 }
 for(const area of document.querySelectorAll('.lane')){
  const key=area.dataset.lane
  area.querySelector('button').onclick=()=>{targetField=key;ruleBuilder()}
  area.ondragover=e=>{if(active){e.preventDefault();area.classList.add('over')}}
  area.ondragleave=e=>{if(!area.contains(e.relatedTarget))area.classList.remove('over')}
  area.ondrop=e=>{
   e.preventDefault()
   if(!active)return
   const token=e.target.closest('.chip')
   placeToken(active.value,active.field,active.position,key,token?Number(token.dataset.pos):undefined)
  }
 }
 $('literal').onsubmit=e=>{
  e.preventDefault()
  const value=$('literalText').value
  if(value)placeToken(value,'',-1,targetField)
 }
}
function updatePreview(){
 const rows=evaluateRules()
 $('rulePreview').innerHTML=table(['Indexed file · include','Proposed filename','Destination under output root','Checks'],rows.map((row,i)=>[
  '<label><input type="checkbox" data-include="'+i+'" '+(omitted.has(row.id)?'':'checked')+'> '+escapeText(row.file)+'</label><small>'+escapeText(examples[i].path)+'</small><div class="row file-tools"><button data-content="'+i+'">View content</button><button data-locate="'+i+'">File locations</button></div><button data-inspect="'+i+'">'+escapeText(examples[i].type)+' · Check date</button>'+(row.details||[]).map(text=>'<small>'+escapeText(text)+'</small>').join(''),
  escapeText(row.filename||'—'),escapeText(row.folder||'—'),escapeText(row.error||'Ready')+
  (row.reviews||[]).map((lookup,j)=>'<div><button data-row="'+i+'" data-review="'+j+'">'+(lookup.value?'Change':'Review')+' '+lookup.key+'</button></div>').join('')]))
 document.querySelectorAll('[data-include]').forEach(el=>el.onchange=()=>{
  const id=examples[el.dataset.include].id
  if(el.checked)omitted.delete(id)
  else omitted.add(id)
  updatePreview()
 })
 document.querySelectorAll('[data-content]').forEach(el=>el.onclick=()=>viewFile(examples[el.dataset.content].id))
 document.querySelectorAll('[data-locate]').forEach(el=>el.onclick=()=>viewFile(examples[el.dataset.locate].id,'file','locations'))
 document.querySelectorAll('[data-inspect]').forEach(el=>el.onclick=()=>inspect(examples[el.dataset.inspect]))
 document.querySelectorAll('[data-review]').forEach(btn=>btn.onclick=()=>reviewChoices(rows[btn.dataset.row].reviews[btn.dataset.review]))
 const ready=rows.filter(row=>!row.error).length
 if(!rows.length)$('rulePreview').innerHTML='<p class="notice">No files pending. <a class="link" href="/sources">Open Files</a></p>'
 $('ready').textContent=ready+' of '+rows.length+' ready'
 if(batch){
  $('draft').disabled=!ready||ready>batch.limit
  $('draft').textContent='Review and rename ('+ready+')'
  $('help').textContent=ready>batch.limit?'Select up to '+batch.limit+' files or increase batch size in Advanced.':
   'Only ready files will be copied. Check the destination paths before approval.'
 }
}
function preview(){
 $('pane').innerHTML='<div class="bar"><h3>Batch preview</h3><b id="ready"></b></div><small>Output folder · '+baseFolder+'</small><div id="rulePreview"></div><div class="row"><button id="draft" class="solid"></button><small id="help"></small></div>'
 $('draft').onclick=reviewBatch
 updatePreview()
}
function ruleBuilder(){
 const current=patterns[selectedRule]
 const picker=choice('Rule','ruleType',Object.fromEntries(patterns.map((rule,i)=>[String(i),(i+1)+'. '+rule.name])),String(selectedRule))
 const scope=choice('Document type','ruleScope',choicesOf(anyType,...types,current.type),current.type)
 function conditionButton(key,title){
  const tree=current[key]
  const label=tree?(tree.join==='AND'?'All':'Any')+' of '+tree.items.length+' conditions':'Add conditions'
  return '<button type="button" class="condition-editor" id="'+key+'"><strong>'+title+'</strong><span>'+label+' ›</span></button>'
 }
 const toolbar='<div class="rule-tools">'+picker+'<button id="addRule">+ New rule</button>'+
  '<button id="moveUp" aria-label="Move rule up" title="Higher priority" '+(selectedRule===0?'disabled':'')+'>↑</button>'+
  '<button id="moveDown" aria-label="Move rule down" title="Lower priority" '+(selectedRule===patterns.length-1?'disabled':'')+'>↓</button>'+
  '<button id="deleteRule" '+(patterns.length===1?'disabled':'')+'>Remove</button>'+
  '<button class="solid" id="testRule">Test rule</button></div>'+
  '<small>Rules run from top to bottom. The first match sets both the filename and destination.</small>'+
  '<div class="rule-config">'+inputLabel('name')+scope+choice('Source folder','ruleSource',{'':'All sources',...data.sources},current.source||'')+choice('Status','ruleEnabled',{on:'Enabled',off:'Disabled'},current.enabled===false?'off':'on')+inputLabel('keyword')+inputLabel('tag')+'</div>'+
  '<div class="condition-pair">'+conditionButton('renameWhen','Filename conditions')+conditionButton('folderWhen','Folder conditions')+'</div>'
 let editor='<div class="dateSettings">'+dateOptions(selectedRule)+'</div>'
 const palette=[...Object.keys(names).map(key=>'{'+key+'}'),'_','-','/']
 editor+='<div class="visual"><div class="palette"><h3>Fields & separators</h3><div class="row">'+palette.map(value=>chip(value)).join('')+'</div><form id="literal"><input id="literalText" placeholder="Custom text" aria-label="Custom text" required><button>Add</button></form></div><div class="stack">'+lane('filename')+lane('folder')+'<small>Drag fields into either box or click a box title and add fields. Click a placed field to remove it.</small></div></div>'
 $('pane').innerHTML='<h2>Rules Builder</h2>'+
  toolbar+'<details class="rule-extras"><summary>Variables, conditional tags and related files</summary>'+
  '<div class="lookupBar"><div><small id="varHint">Edit PO, SO, RFQ and project ID patterns or link related files.</small></div><div class="row"><button id="addVar">+ Custom variable</button><button id="conditionsTags">Conditional tags</button><button id="excelRules">Excel rules</button><button id="linkedMatch">Match related files</button><button id="advanced">Edit variables & links</button></div></div>'+
  '</details>'+editor+
  '<p class="muted">Dates come from document content by default. Check flagged dates below. Use ISO dates (YYYY-MM-DD) for Excel or extracted date variables. Use / between folder levels. File extensions are preserved.</p><div class="bar"><h2>Rule preview</h2><b id="ready"></b></div><small>Output root · '+baseFolder+'</small><div id="rulePreview"></div><div class="row"><button id="save" class="solid">Save rules and maps</button><small id="help"></small></div>'
 $('conditionsTags').onclick=editTags
 $('excelRules').onclick=()=>openSource('Excel workbook')
 $('linkedMatch').onclick=()=>openSource('Related file')
 for(const key of ['renameWhen','folderWhen']){
  const title=key==='renameWhen'?'Filename conditions':'Folder conditions'
  $(key).onclick=()=>editConditions(title+' · '+current.name,current[key],tree=>{current[key]=tree;ruleBuilder()},null,false,examples.filter(file=>current.type===anyType||file.type===current.type))
 }
 $('testRule').onclick=()=>{
  try{validateNames();openTester(current.name,current.type,types)}
  catch(e){$('help').textContent=e.message;alert(e.message)}
 }
 $('addRule').onclick=()=>{
  let n=1
  while(patterns.some(r=>r.name.toLowerCase()==='new rule '+n))n++
  patterns.unshift({...defaults[0],type:current.type,name:'New rule '+n})
  selectedRule=0
  ruleBuilder()
  $('pane').querySelector('[data-key="name"]').select()
 }
 $('deleteRule').onclick=()=>{
  if(!confirm('Remove “'+current.name+'” from the rules?'))return
  patterns.splice(selectedRule,1);selectedRule=Math.min(selectedRule,patterns.length-1);ruleBuilder()
 }
 for(const [id,step] of [['moveUp',-1],['moveDown',1]]){
  $(id).onclick=()=>{
   patterns.splice(selectedRule,1);selectedRule+=step;patterns.splice(selectedRule,0,current);ruleBuilder()
  }
 }
 $('ruleSource').onchange=e=>{current.source=e.target.value;ruleBuilder()}
 $('ruleEnabled').onchange=e=>{current.enabled=e.target.value==='on';ruleBuilder()}
 $('ruleScope').onchange=e=>{current.type=e.target.value;ruleBuilder()}
 $('advanced').onclick=()=>advanced()
 $('addVar').onclick=()=>advanced('')
 if($('ruleType'))$('ruleType').onchange=e=>{selectedRule=Number(e.target.value);ruleBuilder()}
 document.querySelectorAll('[data-key]').forEach(input=>input.oninput=()=>{
  patterns[input.dataset.index][input.dataset.key]=input.value
  if(input.dataset.key==='name'){
   const label=(selectedRule+1)+'. '+input.value
   $('ruleType').options[selectedRule].textContent=label
  }
  updatePreview()
 })
 bindDrag()

 $('save').onclick=saveSettings
 updatePreview()
}
async function saveSettings(){
 const help=$('help')
 try{
   validateNames()
   const matches=relatedFiles.flatMap(file=>extraTags(file).map(tag=>({tag,id:file.id,digest:file.digest})))
   await post('settings',{patterns,conditionalTags,matches,variables:[...variables],extractionRules:[...extractionRules],mapping})
   await refresh()
   help.textContent='Rules, tags and maps saved in this workspace.'
   return true
  }catch(error){help.textContent=error.message;return false}
}
function inspect(file){
 show('Check document fields','<div class="stack"><b>'+escapeText(file.file)+'</b>'+
  choice('Document type','kind',choicesOf(...types),file.type)+
  '<p>Document dates are read from indexed text. Confirm ambiguous numeric dates against the original. Corrections apply to this preview.</p>'+
  table(['Label','Text','Check'],file.dates.map(d=>[escapeText(d.label),escapeText(d.raw),d.ambiguous?'Ambiguous':d.rank<0?'Other date':d.value]))+
  '<label>Document date<input type="date" id="issue" value="'+file.date+'"></label>'+
  '<label>Due date<input type="date" id="due" value="'+file.due+'"></label>'+
  '<details><summary>Indexed text</summary><pre>'+escapeText(file.text)+'</pre></details>'+
  '<button class="solid" id="correct">Apply to preview</button></div>')
 $('correct').onclick=()=>{
  file.type=$('kind').value
  file.date=$('issue').value
  file.due=$('due').value
  decisions.clear()
  document.querySelector('dialog').close()
  selectedRule=Math.max(0,patterns.indexOf(matchRule(file,tagsFor(file))))
  if(batch)updatePreview()
  else ruleBuilder()
 }
}
function post(path,body){
 return request(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
}
function reviewBatch(){
 const items=evaluateRules().filter(row=>!row.error)
 if(!items.length)return
 show('Approve '+items.length+' copies','<p>Original files stay in place. Existing files will never be overwritten.</p><strong>'+baseFolder+'</strong>'+
  table(['From','To'],items.map(row=>[escapeText(relatedFiles.find(f=>f.id===row.id).path),escapeText([row.folder,row.filename].filter(Boolean).join('/'))]))+
  '<button class="solid" id="approve">Approve batch</button><p role="status" id="progress"></p>')
 const dialog=document.querySelector('dialog')
 $('approve').onclick=async()=>{
  $('approve').disabled=true
  $('progress').textContent='Copying verified snapshots…'
  dialog.oncancel=e=>e.preventDefault()
  $('closeBuilder').disabled=true
  try{
   const results=await post('batch',{draft:batch.id,items:items.map(({id,digest,state,folder,filename,revision})=>({id,digest,state,folder,filename,revision}))})
   const counts=['Succeeded','Failed','Skipped'].map(status=>{
    const count=results.filter(result=>result.status===status).length
    return '<span class="badge outcome-'+status+'">'+count+' '+status.toLowerCase()+'</span>'
   })
   $('title').textContent='Rename results · '+results.length+(results.length===1?' file':' files')
   $('body').innerHTML='<div class="row result-counts" role="status">'+counts.join('')+'</div>'+
    table(['Original file','Status','Destination or reason'],results.map(result=>[
     escapeText(result.original),
     '<span class="badge outcome-'+result.status+'">'+result.status+'</span>',
     (result.status==='Skipped'?'<strong>Already renamed</strong><br>':'')+escapeText(result.error||result.output||'')
    ]))+'<a class="link" href="/api/files/report">Download Excel report</a>'
   try{await refresh()}catch{ $('title').textContent+=' · Reload for updated history' }
  }catch(error){$('progress').textContent=error.message+' Refresh before retrying.'}
  finally{dialog.oncancel=null;$('closeBuilder').disabled=false}
 }
}
return {ruleBuilder,mapPage,preview,testSamples,saveSettings,updateTypes}
}
