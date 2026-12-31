const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const root = path.resolve(__dirname, '../../src/test_workflow/web_static');
const script = fs.readFileSync(path.join(root, 'app.js'), 'utf8');
const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
const WorkflowView = require(path.join(root, 'workflow-view.js'));

async function workbench(job, status = 200) {
  const requests = [];
  const elements = new Map();
  const create = () => ({
    listeners:{}, children:[], disabled:true, textContent:'',
    addEventListener(name, callback) { this.listeners[name] = callback; },
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; },
  });
  const buttons = [...html.matchAll(/data-demo="([^"]+)"/g)].map(([,demo]) => ({...create(),dataset:{demo}}));
  const get = id => {
    assert.ok(html.includes('id="' + id + '"'), 'Missing element ' + id);
    if (!elements.has(id)) elements.set(id, create());
    return elements.get(id);
  };
  const context = vm.createContext({
    WorkflowView,
    document:{getElementById:get,createElement:create,querySelectorAll:selector => selector === '[data-demo]' ? buttons : []},
    sessionStorage:{getItem:()=>null,setItem:()=>{},removeItem:()=>{}},
    setTimeout,
    fetch:async (url, options) => {
      if (url === '/api/bootstrap') return {ok:true,json:async()=>({config:{ready:false,max_rounds:3,timeout:60}})};
      if (url === '/api/runs') {
        requests.push(JSON.parse(options.body));
        return {ok:true,json:async()=>({id:'job',status:'queued'})};
      }
      assert.equal(url, '/api/runs/job');
      return {ok:status === 200,status,json:async()=>job};
    },
  });
  vm.runInContext(script, context);
  await new Promise(resolve => setImmediate(resolve));
  return {buttons, get, requests, context};
}

test('offline demo sends only its name, rejects double clicks and displays verified evidence', async () => {
  const row = {status:'covered',requirement_id:'R01',requirement:'<b>100</b>',scenario_ids:['boundary'],
    test:'test_boundary',line:10,assertion:'assert discounted_total(100) == 90'};
  const summary = {mode:'offline', task_status:'completed', quality_status:'passed',
    round_details:[{round:2,quality:{status:'passed',evidence_verified:true,
      matrix:{covered:1,total:1,percent:100,rows:[row]}}}],
    messages:[{type:'quality_feedback',source_round:1,consumer_round:2,consumer_node:'test_generation',consumed:true}],
    test_diffs:[{from_round:1,to_round:2,available:true,added:1,removed:1,lines:['@@','-old','+<script>sample</script>']}]};
  const {buttons,get,requests,context} = await workbench({id:'job',status:'finished',summary,
    state:{config:{mode:'offline'},agent_state:{source_info:{source_code:'def total(): pass'},behavior_specification:'demo'}}});
  assert.deepEqual(buttons.map(b=>b.dataset.demo), ['calculation','validation','quality_boundary','discount']);
  assert.equal(get('submit').disabled, true);
  assert.ok(buttons.every(b=>!b.disabled));
  get('source').value = 'do not send';
  const launched = buttons[2].listeners.click();
  assert.ok(buttons.every(b=>b.disabled));
  await buttons[3].listeners.click();
  await launched;
  assert.deepEqual(requests,[{demo:'quality_boundary'}]);
  assert.equal(get('request-error').textContent,'');
  assert.ok(buttons.every(b=>!b.disabled));
  assert.equal(get('submit').disabled,true);
  assert.match(get('run-mode').textContent,/离线/);
  assert.equal(get('demo-source').textContent, 'def total(): pass');
  const [heading,code] = get('diffs').children[0].children;
  assert.match(heading.textContent,/质量反馈/);
  assert.deepEqual(code.children.map(item=>item.className),['range','remove','add']);
  assert.equal(code.children[2].textContent,'+<script>sample</script>\n');
  const [title,requirement] = get('matrices').children[0].children;
  assert.match(title.textContent,/1\/1/);
  assert.equal(requirement.children[2].textContent,row.assertion);
  vm.runInContext('renderEvidence({round_details:[{quality:{matrix:{},evidence_verified:false}}]})',context);
  assert.equal(get('matrix-panel').hidden,true);
  assert.equal(get('diff-panel').hidden,true);
  assert.deepEqual(get('diffs').children,[]);
  assert.deepEqual(get('matrices').children,[]);
});

test('a missing task releases demo controls without enabling the model form', async () => {
  const {buttons,get} = await workbench({error:'任务不存在'},404);
  await buttons[1].listeners.click();
  assert.equal(get('request-error').textContent,'任务不存在');
  assert.ok(buttons.every(b=>!b.disabled));
  assert.equal(get('submit').disabled,true);
});
