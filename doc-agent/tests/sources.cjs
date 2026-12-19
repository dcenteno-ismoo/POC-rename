// Run with node tests/sources.cjs. Exercise the Files filters without a browser.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const assets = path.join(__dirname, '../docagent/static')
const context = {}
vm.runInNewContext(fs.readFileSync(path.join(assets, 'vue.global.prod.js'), 'utf8'), context)
const setup = new Function('ref', 'computed', 'watch', 'onMounted', 'setInterval', 'common',
  fs.readFileSync(path.join(assets, 'sources.js'), 'utf8'))
const {ref, computed, watch} = context.Vue
const model = setup(ref, computed, watch, () => {}, () => {}, {})
model.job.value = {files: [
  {path:'pending', status:'Pending'},
  {path:'read', status:'Indexed', needs_review:1},
  {path:'same', status:'Skipped'},
  {path:'broken', status:'Failed', needs_review:1},
  {path:'folder', status:'Failed', change_kind:'directory', error:'Unavailable', needs_review:1}
]}
const expected = {
  discovered:['pending','read','same','broken'],
  processed:['read','same','broken'],
  successful:['read'],
  skipped:['same'],
  failed:['broken'],
  needs_review:['read','broken'],
  directory_errors:['folder']
}
for (const key of Object.keys(model.scanLabels)) {
  model.scanFilter.value = key
  assert.deepEqual(Array.from(model.scanRows.value, row => row.path), expected[key], key)
}
model.scanFilter.value = ''
assert.equal(model.scanRows.value.length, 5)
model.files.value = [
  {state:'Read Failed', relative:'order.pdf'},
  {state:'Read Failed', relative:'invoice.pdf'},
  {state:'Rename Success', relative:'order.txt'}
]
model.state.value = 'Read Failed'
assert.equal(model.stateCounts.value['Read Failed'], 2)
model.term.value = 'ORDER'
assert.deepEqual(Array.from(model.filtered.value, row => row.relative), ['order.pdf'])
model.tab.value = 'activity'
model.bySize.value = true
model.job.value.files.forEach((row,i)=>{row.size=[0,1000000,250,null,999][i]})
assert.equal(model.scanSizes.value.discovered.bytes,1000250)
assert.equal(model.scanSizes.value.processed.missing,1)
assert.equal(model.sizeLabel(model.scanSizes.value.successful),'1 MB')
assert.equal(model.sizeLabel(model.scanSizes.value.failed),'Unknown')
assert.equal(model.sizeLabel(model.scanSizes.value.needs_review),'1 MB+')
assert.equal(model.sizeLabel(model.scanSizes.value.skipped),'250 B')
assert.equal(model.formatSize(0),'0 B')
model.tab.value = 'status'
model.states.value=['Read Failed','Rename Success']
model.files.value.forEach((row,i)=>{row.size=1000*(i+1)})
assert.equal(model.stateSizes.value['Read Failed'].bytes,3000)
assert.equal(model.selectedSize.value.bytes,1000)
