'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {JSDOM, VirtualConsole} = require('jsdom');

async function fixture(config={}) {
 const dom=new JSDOM('',{runScripts:'dangerously',pretendToBeVisual:true,url:'http://qa.invalid/',virtualConsole:new VirtualConsole()});
 dom.window.eval(fs.readFileSync('ha-config-auditor.js','utf8'));
 const card=dom.window.document.createElement('ha-config-auditor');card.setConfig(config);dom.window.document.body.append(card);
 const hass={language:'en',user:{id:'qa',is_admin:true},config:{components:[]},states:{},themes:{},connection:{connected:true},callWS:async m=>{if(['config_entries/get','config/auth/list','auth/refresh_tokens'].includes(m.type))return [];if(['ha_config_auditor/audit','ha_config_auditor/audit/cached'].includes(m.type))return {findings:[]};throw Error('unavailable');}};
 card.hass=hass;for(let i=0;i<100&&card._loading;i++)await new Promise(r=>setImmediate(r));
 return {dom,card,hass};
}
test('five counters and findings use severity order and recommendations stay text',async()=>{
 const {dom,card}=await fixture();try{
 const one=(id)=>({id,title:id,desc:'description',fix:'Recommendation'});
 const data={...card._auditData,findings:{critical:[one('critical')],warning:[one('warning')],pass:[one('pass')],info:[{...one('unknown'),resultState:'not_checked'},one('info')]}};
 card._auditData=data;card._updateContent();
 assert.deepEqual([...card.shadowRoot.querySelectorAll('.summary-grid .stat-label')].map(e=>e.textContent.trim()),['Failed','Warnings','Not checked','Passed','Info']);
 const details=dom.window.document.createElement('div');details.innerHTML=card._renderFindings(data);
 assert.deepEqual([...details.querySelectorAll('.finding-title')].map(e=>e.textContent),['critical','warning','unknown','pass','info']);
 assert.equal(details.querySelectorAll('.finding-fix a').length,0);
 assert.match(card.shadowRoot.querySelector('style').textContent,/\.finding-fix\s*\{[^}]*color:\s*var\(--bento-text\)/);
 assert.ok(card.shadowRoot.querySelector('.audit-inventory'));
 }finally{dom.window.close();}
});
test('default tab applies once, compact has five counters and run, preserves role',async()=>{
 const {dom,card,hass}=await fixture({default_tab:'users',compact:true,unknown:'preserved'});try{
 assert.equal(card._activeTab,'users');assert.equal(card.shadowRoot.querySelectorAll('.summary-grid .stat-card').length,5);
 assert.equal(card.shadowRoot.querySelector('.audit-refresh').textContent,'Run audit');assert.ok(card.hasAttribute('data-compact'));
 card.setConfig({default_tab:'overview',compact:false,unknown:'preserved'});assert.equal(card._activeTab,'users');assert.equal(card._config.unknown,'preserved');
 card.hass={...hass,user:{id:'other',is_admin:false}};assert.equal(card.shadowRoot.querySelector('.audit-refresh'),null);
 }finally{dom.window.close();}
});
test('refresh keeps displayed results and focus until updated',async()=>{
 const {dom,card,hass}=await fixture();try{
 const button=card.shadowRoot.querySelector('.audit-refresh');button.focus();const content=card.shadowRoot.querySelector('#content');const old=content.firstChild;
 let resume;const gate=new Promise(r=>resume=r);card.hass={...hass,callWS:async m=>{await gate;return hass.callWS(m)}};
 button.click();assert.equal(content.firstChild,old);assert.equal(card.shadowRoot.activeElement,button);assert.equal(button.getAttribute('aria-busy'),'true');
 resume();for(let i=0;i<100&&card._loading;i++)await new Promise(r=>setImmediate(r));assert.equal(card.shadowRoot.activeElement,button);assert.equal(button.getAttribute('aria-busy'),'false');
 }finally{dom.window.close();}
});
