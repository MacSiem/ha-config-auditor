'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {JSDOM, VirtualConsole} = require('jsdom');

test('automatic reads reuse the last result, manual audit refreshes both cards', async () => {
  const dom = new JSDOM('', {runScripts:'dangerously', url:'http://qa.invalid/', virtualConsole:new VirtualConsole()});
  try {
    dom.window.eval(fs.readFileSync('ha-config-auditor.js','utf8'));
    const source={schema:1,source:'core_uuid_readonly',confirmed:true,instance:'c-'+ '1'.repeat(32),owner:'c-'+ '2'.repeat(32),scope:'c-'+ '3'.repeat(32)};
    let generation=1, scans=0, browserReads=0;
    const connection={connected:true};
    const hass={connection,user:{id:'qa',is_admin:true},language:'en',states:{},themes:{},config:{components:[]},
      callWS:async m=>{
        if(m.type==='ha_config_auditor/audit') { scans++; generation++; }
        else if(m.type!=='ha_config_auditor/audit/cached') { browserReads++; if(m.type==='config_entries/get'||m.type==='config/auth/list') return []; throw Error('unavailable'); }
        return {generated_at:String(generation),version:'6.2.4',report_source:source,findings:[{id:'sample',status:'pass',title:'scan '+generation,detail:'synthetic'}]};
      },callApi:async()=>{throw Error('unavailable')}};
    const cards=[0,1].map(()=>{const card=dom.window.document.createElement('ha-config-auditor');card.setConfig({show_support:false});dom.window.document.body.append(card);card.hass=hass;return card});
    for(let i=0;i<100 && cards.some(c=>c._loading||!c._auditData);i++) await new Promise(r=>setTimeout(r,5));
    assert.equal(scans,0); assert.ok(cards.every(c=>c._auditData));
    const before=browserReads;
    for (let i=0; i<12; i++) await Promise.all(cards.map(c=>c._runAudit(false)));
    assert.equal(browserReads,before, 'an hour of unchanged periodic reads avoids new browser audits');
    await cards[0]._runAudit(); assert.equal(scans,1);
    await cards[1]._runAudit(false);
    assert.equal(cards[1]._auditData.findings.pass.find(f=>f.id==='server_sample').title,'scan 2');
    source.instance='c-'+'4'.repeat(32); generation++;
    await cards[1]._runAudit(false);
    assert.equal(cards[1]._auditData.reportSource.instance,source.instance);
    assert.equal(cards[1]._auditData.findings.pass.find(f=>f.id==='server_sample').title,'scan 3');
  } finally {dom.window.close()}
});

test('new result for the same source keeps the prior view during refresh', async () => {
  const dom = new JSDOM('', {runScripts:'dangerously', url:'http://qa.invalid/', virtualConsole:new VirtualConsole()});
  try {
    dom.window.eval(fs.readFileSync('ha-config-auditor.js','utf8'));
    const source={schema:1,source:'core_uuid_readonly',confirmed:true,instance:'c-'+ '1'.repeat(32),owner:'c-'+ '2'.repeat(32),scope:'c-'+ '3'.repeat(32)};
    let generation=1, pause=false, release;
    const gate=new Promise(r=>release=r);
    const hass={connection:{connected:true},user:{id:'qa',is_admin:true},language:'en',states:{},themes:{},config:{components:[]},
      callWS:async m=>{if(m.type.startsWith('ha_config_auditor/audit')) return {generated_at:String(generation),version:'6.2.4',report_source:source,findings:[{id:'sample',status:'pass',title:'scan '+generation,detail:'synthetic'}]};if(pause){pause=false;await gate}if(m.type==='config_entries/get'||m.type==='config/auth/list')return [];throw Error('unavailable')},callApi:async()=>{throw Error('unavailable')}};
    const card=dom.window.document.createElement('ha-config-auditor');card.setConfig({show_support:false});dom.window.document.body.append(card);card.hass=hass;
    for(let i=0;i<100 && (card._loading||!card._auditData);i++)await new Promise(r=>setTimeout(r,5));
    const previous=card._auditData;assert.ok(previous);generation++;pause=true;
    const pending=card._runAudit(false);await new Promise(r=>setTimeout(r,5));
    assert.equal(card._auditData,previous,'same source remains visible while refreshing');release();await pending;
    assert.equal(card._auditData.findings.pass.find(f=>f.id==='server_sample').title,'scan 2');
  } finally {dom.window.close()}
});
