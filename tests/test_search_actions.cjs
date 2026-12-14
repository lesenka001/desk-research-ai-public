const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');
const source = readFileSync(require('node:path').join(__dirname,'../web/site.js'),'utf8');

function setup() {
  const documentEvents = {};
  const formEvents = {};
  const clearEvents = {};
  const submit = {disabled:false,innerHTML:'Найти похожие проекты'};
  const query = {value:'Покупатели\nкофе',focus(){this.focused=true;}};
  const target = {innerHTML:'cards',setAttribute(){},removeAttribute(){},
                  replaceChildren(){this.innerHTML='';},focus(){}};
  const form = {dataset:{},elements:{query},querySelector(){return submit;},
                addEventListener(name,callback){formEvents[name]=callback;}};
  const clear = {disabled:false,addEventListener(name,callback){clearEvents[name]=callback;}};
  const status = {textContent:''};
  const copyStatus = {textContent:''};
  const nodes = {'crm-search-form':form,'clear-audience':clear,'search-status':status,
                 'crm-search-results':target,'copy-status':copyStatus};
  const writes = [];
  const clipboard = {async writeText(value){writes.push(value);}};
  const document = {getElementById(id){return nodes[id];},
                    addEventListener(name,callback){(documentEvents[name]??=[]).push(callback);}};
  const context = {document,navigator:{clipboard},URLSearchParams,AbortController,setTimeout,clearTimeout,
                   fetch:async()=>{throw new Error('unexpected fetch');}};
  vm.runInNewContext(source,context);
  return {formEvents,clearEvents,documentEvents,context,clear,submit,query,target,copyStatus,writes,
    copy(value){const button={dataset:{copy:value}};return Promise.all(documentEvents.click.map(
      callback=>callback({target:{closest(selector){return selector==='[data-copy]'?button:null;}}})));}};
}

test('clear changes only the field and focus without requests',()=>{
  const app=setup();
  app.clearEvents.click();
  assert.equal(app.query.value,'');
  assert.equal(app.query.focused,true);
  assert.equal(app.target.innerHTML,'cards');
});

test('clear is locked during search and restored after success or failure',async()=>{
  for(const fail of [false,true]) {
    const app=setup();
    let resolve;
    app.context.fetch=()=>new Promise(done=>{resolve=done;});
    const pending=app.formEvents.submit({preventDefault(){},currentTarget:app.context.document.getElementById('crm-search-form')});
    assert.equal(app.clear.disabled,true);
    assert.equal(app.submit.disabled,true);
    app.clearEvents.click();
    assert.equal(app.query.value,'Покупатели\nкофе');
    resolve({ok:!fail,json:async()=>fail?{error:'Сбой'}:{html:'new cards'}});
    await pending;
    assert.equal(app.clear.disabled,false);
    assert.equal(app.submit.disabled,false);
    app.clearEvents.click();
    assert.equal(app.query.value,'');
  }
});

test('delegated clicks copy exact identifiers including new cards',async()=>{
  const app=setup();
  for(const value of ['00330100','PN000123','PN257150']) {
    await app.copy(value);
    assert.equal(app.writes.at(-1),value);
    assert.equal(app.copyStatus.textContent,'Скопировано');
  }
  assert.equal(app.writes.length,3);
});

test('clipboard denial or absence never reports success',async()=>{
  for(const missing of [false,true]) {
    const app=setup();
    if(missing) app.context.navigator.clipboard=undefined;
    else app.context.navigator.clipboard.writeText=async()=>{throw new Error('denied');};
    await app.copy('PN000123');
    assert.match(app.copyStatus.textContent,/скопируйте вручную/);
    assert.doesNotMatch(app.copyStatus.textContent,/Скопировано/);
  }
});

test('success waits for clipboard and stale completions do not overwrite latest click',async()=>{
  const app=setup();
  const pending=[];
  app.context.navigator.clipboard.writeText=()=>new Promise((resolve,reject)=>pending.push({resolve,reject}));
  const first=app.copy('00330100');
  assert.equal(app.copyStatus.textContent,'');
  const second=app.copy('PN000123');
  pending[1].reject(new Error('denied'));
  await second;
  pending[0].resolve();
  await first;
  assert.match(app.copyStatus.textContent,/скопируйте вручную/);
});
