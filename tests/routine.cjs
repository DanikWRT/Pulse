const assert = require('node:assert/strict')
const html = require('node:fs').readFileSync(__dirname+'/../app/feed.html','utf8')
const script = html.split('<script>').pop().split('</script>')[0]
new Function(script)
const compute = new Function(script.slice(script.indexOf('function computeClock'),script.indexOf('function manualClock'))+';return computeClock')()
const routine={breakfast:'08:00',lunch:'13:00',dinner:'19:00',bed:'23:30',after:'15'}
function clock(anchor,offset,time=''){
 const row={anchor,offset,time}
 compute(row,routine)
 return row
}
assert.deepEqual(['breakfast','lunch','dinner'].map(k=>clock(k,-30).time),['07:30','12:30','18:30'])
assert.equal(clock('bed',0).time,'23:30')
assert.equal(clock('breakfast','after').time,'08:15')
assert.equal(clock('breakfast','before').time,'')
assert.equal(clock('bed',45).time,'')
assert.equal(clock('bed',0,'21:00').time,'21:00')
const draft=clock('breakfast',-30)
compute(draft,{breakfast:'09:00'})
assert.equal(draft.time,'08:30')
draft.manual=true
draft.time='07:45'
compute(draft,routine)
assert.equal(draft.time,'07:45')
console.log('Routine calculations OK')
