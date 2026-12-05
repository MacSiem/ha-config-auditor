const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { JSDOM, VirtualConsole } = require('jsdom');
for (const source of ['ha-config-auditor.js', 'custom_components/ha_config_auditor/www/ha-config-auditor.js']) {
 test(source + ': localized admin notice, dismiss and retained card', async () => {
  const dom = new JSDOM('', {runScripts:'dangerously', url:'http://qa.invalid/', virtualConsole:new VirtualConsole()});
  try {
   dom.window.eval(fs.readFileSync(source, 'utf8'));
   const hass = {language:'en', themes:{}, states:{}, user:{id:'qa', is_admin:true}, config:{components:[],version:'2026.9.4'}, callWS:async()=>[], callApi:async()=>({})};
   const mount = () => { const card=dom.window.document.createElement('ha-config-auditor'); card.setConfig({title:'Example',show_support:false}); dom.window.document.body.append(card); card.hass=hass; return card; };
   const card=mount(); let notice=card.shadowRoot.querySelector('.migration-notice');
   assert.ok(notice); assert.match(notice.textContent,/Dashboard \(plugin\)/); assert.match(notice.textContent,/wait for migration instructions/);
   card.hass={...hass,language:'pl-PL'}; notice=card.shadowRoot.querySelector('.migration-notice'); assert.match(notice.textContent,/poczekaj na instrukcję migracji/); assert.ok(card.shadowRoot.querySelector('.card'));
   notice.querySelector('button').click(); assert.equal(card.shadowRoot.querySelector('.migration-notice'),null); assert.equal(mount().shadowRoot.querySelector('.migration-notice'),null);
   dom.window.localStorage.clear(); card.hass={...hass,user:{id:'qa',is_admin:false}}; assert.equal(card.shadowRoot.querySelector('.migration-notice'),null);
  } finally { dom.window.close(); }
 });
}
for (const source of ['ha-config-auditor.js', 'custom_components/ha_config_auditor/www/ha-config-auditor.js']) {
 test(source + ': no migration notice when the integration is installed', () => {
  const dom = new JSDOM('', {runScripts:'dangerously', url:'http://qa.invalid/', virtualConsole:new VirtualConsole()});
  try {
   dom.window.eval(fs.readFileSync(source, 'utf8'));
   const card=dom.window.document.createElement('ha-config-auditor'); card.setConfig({title:'Example',show_support:false}); dom.window.document.body.append(card);
   card.hass={language:'en', themes:{}, states:{}, user:{id:'qa', is_admin:true}, config:{components:['ha_config_auditor'],version:'2026.12.0'}, callWS:async()=>[], callApi:async()=>({})};
   assert.equal(card.shadowRoot.querySelector('.migration-notice'), null);
   assert.ok(card.shadowRoot.querySelector('.card'));
  } finally { dom.window.close(); }
 });
}
