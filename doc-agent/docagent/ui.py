"""Shared navigation and Vue workspace templates."""
from html import escape
from pathlib import Path
import re

STATIC=Path(__file__).parent/'static'
PAGES={
 'renamer':('index.html','Renamer','Prepare consistent filenames while preserving original documents.'),
 'sources':('sources.html','Files','Manage authorized folders and run read-only document scans.'),
 'documents':('documents.html','Documents','Upload, search and review documents available to the Assistant.'),
 'library':('library.html','Upload & Review','Upload documents, monitor processing, and review extracted information.'),
 'training':('training.html','AI Training','Review examples and manage the documents saved to Assistant context.'),
 'assistant':('assistant-chat.html','AI Beta','Ask questions, follow up, and inspect supporting document references.')}
PAGES['rules'] = ('rules.html', 'Rules Builder', 'Edit document headings and reference rules, then test them on sample text.')
PAGES['search'] = ('search.html', 'Search and Filter', 'Find documents by words, reference number or tag.')
PAGES['files'] = ('files.html', 'Rename', 'Build naming and destination rules, then review and approve a batch.')
for key,title in [('processing','Processing'),('extraction','Data Extraction'),('classification','Classification')]:
    PAGES[key]=('processing.html',title,'')
NAV=[('processing','/processing'),('sources','/sources'),('extraction','/extraction'),('classification','/classification'),('search','/search'),('files','/files'),('assistant','/assistant')]


ICONS = ['M3 4h18M3 12h18M3 20h18M8 2v4M16 10v4M10 18v4','M3 6h7l2 2h9v12H3z M3 10h18','M5 3h10l4 4v14H5zM9 11h6M9 15h4','M3 3h9l9 9-9 9-9-9z M8 8h.1','M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0 M15 15l6 6','M4 16L16 4l4 4L8 20H4z M13 7l4 4 M13 20h8','M3 4h18v13H9l-5 4v-4H3z M7 9h10 M7 13h6']


def workspace(page, title, template):
    active=page
    if page in ('classification','extraction'):page='processing'
    links = []
    for (key, url), path in zip(NAV, ICONS):
        current = ' aria-current="page"' if key == active else ''
        label = 'Search &amp; Filter' if key == 'search' else escape(PAGES[key][1])
        links.append(f'<a href="{url}"{current}><svg viewBox="0 0 24 24" aria-hidden="true">'
                     f'<path d="{path}"/></svg>{label}</a>')
    lock = '<form action="/lock" method="post"><button>Lock workspace</button></form>'
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} · Project RICH</title>
<link rel="stylesheet" href="/assets/workspace.css">
<script src="/assets/vue.global.prod.js"></script></head><body class="rich-app rich-{page}">
<a href="#workspace" class="skip">Skip to workspace</a>
<div class="frame"><aside>
<a class="brand" href="/search"><span class="mark">R</span> Project RICH</a>
<nav aria-label="Main navigation">{''.join(links)}</nav>
<div class="access">{'<span>Public search</span>' if page=='search' else lock}
<button type="button" id="fullscreen" hidden aria-label="Full screen" title="Full screen">
<svg viewBox="0 0 24 24" aria-hidden="true"><path/></svg><span>Full screen</span></button></div></aside>
<main id="workspace" v-cloak>{template}{(STATIC/"file-actions.html").read_text("utf-8")}</main></div>
<script>
const screenButton=document.getElementById('fullscreen')
function updateScreenButton(){{
 const full=!!document.fullscreenElement
 const label=full?'Exit full screen':'Full screen'
 screenButton.title=label
 screenButton.setAttribute('aria-label',label)
 screenButton.querySelector('span').textContent=label
 screenButton.querySelector('path').setAttribute('d',full?'M3 9h6V3m6 0v6h6M3 15h6v6m6 0v-6h6':'M9 3H3v6m12-6h6v6M3 15v6h6m6 0h6v-6')
}}
if(document.fullscreenEnabled){{
 screenButton.hidden=false
 updateScreenButton()
 document.addEventListener('fullscreenchange',updateScreenButton)
 screenButton.onclick=async()=>{{
  try{{
   if(document.fullscreenElement)await document.exitFullscreen()
   else await document.documentElement.requestFullscreen()
  }}catch{{screenButton.title='Use F11 to toggle full screen'}}
 }}
}}
const {{ref,computed,onMounted,nextTick,reactive,watch}}=Vue
async function api(url,method='GET',body){{
 const form=body instanceof FormData
 const r=await fetch(url,{{method,headers:body&&!form?{{'Content-Type':'application/json'}}:{{}},
  body:form?body:JSON.stringify(body)}})
 if(r.status===403&&location.pathname!=='/search'){{location.reload();throw Error('Unlock the workspace.')}}
 const data=await r.json()
 if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:'Check the form and try again.')
 return data
}}
Vue.createApp({{setup(){{
 const busy=ref(false),error=ref(''),notice=ref('')
 async function run(action){{
  if(busy.value)return
  busy.value=true;error.value='';notice.value=''
  try{{await action()}}catch(e){{error.value=e.message}}finally{{busy.value=false}}
 }}
 {(STATIC/'file-actions.js').read_text('utf-8')}
 function scanSpeed(job){{
  const rate=job?.average_gb_min
  if(!Number.isFinite(rate))return '—'
  const value=rate>0&&rate<0.001?'<0.001':rate.toLocaleString('en-US',{{minimumFractionDigits:2,maximumFractionDigits:3}})
  return (job.speed_estimated?'≈ ':'')+value+' GB/min'
 }}
 const common={{busy,error,notice,run,viewer,fileDialog,viewFile,unlockFile,revealFile,copyValue,scanSpeed}}
 {(STATIC/(page+'.js')).read_text('utf-8')}
}}}}).mount('#workspace')
</script></body></html>"""


def render_page(page):
    if page in ('library','training'):page='documents'
    filename,title,description=PAGES[page]
    if page in dict(NAV):
        return workspace(page, title, (STATIC/filename).read_text('utf-8-sig'))
    active={'documents':'sources','rules':'files','renamer':'files'}.get(page,page)
    links=''.join('<a href="'+url+'"'+(' aria-current="page"' if key==active else '')+'>'+escape(PAGES[key][1])+'</a>' for key,url in NAV)
    shell='<a class="rich-skip" href="#rich-content">Skip to workspace</a><header class="rich-header"><div class="rich-header-inner"><div class="rich-brand"><a href="/search">Project <strong>RICH</strong></a><span>Ismoo Technologies Inc.</span><span class="rich-beta">Beta</span></div><nav class="rich-nav" aria-label="Main navigation">'+links+'</nav></div></header><div class="rich-content" id="rich-content"><section class="rich-page-heading"><h1>'+escape(title)+'</h1><p>'+escape(description)+'</p></section>'
    html=(STATIC/filename).read_text('utf-8-sig')
    html=re.sub(r'<title>.*?</title>','<title>'+escape(title)+' · Project RICH</title>',html,count=1,flags=re.S)
    html=html.replace('<rich-shell></rich-shell>',shell)
    html=html.replace('<script','</div><script',1)
    if '<body>' in html:html=html.replace('<body>','<body class="rich-app rich-'+page+'">',1)
    else:html=html.replace('<a class="rich-skip"','<body class="rich-app rich-'+page+'"><a class="rich-skip"',1).replace('</html>','</body></html>')
    html=html.replace('<rich-assets>','<link rel="stylesheet" href="/assets/app.css">')
    if page != 'search':
        html = html.replace('</nav>', '</nav><form method="post" action="/lock"><button>Lock workspace</button></form>', 1)
    return html
