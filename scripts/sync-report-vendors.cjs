'use strict';
// Local source/runtime provenance check. --write is explicit source propagation;
// it never runs the product or tests, downloads dependencies or changes versions.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const root = path.resolve(__dirname, '..');
const hash = value => crypto.createHash('sha256').update(value).digest('hex');
const provenance = JSON.parse(fs.readFileSync(path.join(root,'shared/config-report-provenance.json'),'utf8'));
const units = [
 ['HA TOOLS UI V3','shared/ha-tools-ui.js',s=>s.split('// Node tests use the canonical factory;')[0].trimEnd()],
 ['HA TOOLS EXPORT V3','shared/ha-tools-export.js',s=>s.replace('export function createExportDialog','function createExportDialog').trimEnd()],
 ['HA CONFIG REPORTS V1','shared/ha-config-reports.js',s=>s.split('// Node tests use the canonical factory;')[0].trimEnd()],
];
let card = fs.readFileSync(path.join(root,'ha-config-auditor.js'),'utf8');
for(const [name,file,transform]of units) {
 const source=fs.readFileSync(path.join(root,file),'utf8'),digest=hash(source),runtime=transform(source);
 if(digest!==provenance.files[file].sourceSha256 || hash(runtime)!==provenance.files[file].runtimeSha256) throw new Error('Reviewed source/provenance drift: '+file);
 const start='// BEGIN '+name, end='// END '+name;
 const first=card.indexOf(start),last=card.indexOf(end,first);
 if(first<0 || last<0 || card.indexOf(start,first+1)>=0)throw new Error('Missing or competing local vendor: '+name);
 const expected=start+' source-sha256='+digest+'\n'+runtime+'\n'+end;
 if(process.argv.includes('--write')) card=card.slice(0,first)+expected+card.slice(last+end.length);
 else if(card.slice(first,last+end.length)!==expected)throw new Error('Runtime/source drift: '+name);
}
// Card layout: byte copy of ha-tools-shared shared/ha-tools-card-layout.js 1.0.3
// (main d057bff), recorded with its source hash on a provenance line above the
// start marker. Carried over from the parked DB1 branch (claude/ca-db1, 1.0.0).
// 6.2.6: plus the name title of the button/tile variants (a cut-off name shows in
// full on hover), the same change as Energy Optimizer 4.1.2; it goes to
// ha-tools-shared 1.0.4 at the next shared release. The version label stays 1.0.3.
{
 const file='shared/ha-tools-card-layout.js', version='1.0.3', source=fs.readFileSync(path.join(root,file),'utf8');
 const runtime=source.split('// Node tests use the canonical factory;')[0].trimEnd();
 if(!runtime.includes("const LAYOUT_VERSION = '"+version+"';"))throw new Error('Card layout source is not '+version);
 const start='// HA_CARD_LAYOUT_START', end='// HA_CARD_LAYOUT_END', anchor='// END HA CONFIG REPORTS V1\n';
 const expected='// Provenance: ha-tools-shared '+file+' '+version+' SHA256 '+hash(source)+'\n'+start+'\n'+runtime+'\n'+end;
 const first=card.indexOf('// Provenance: ha-tools-shared '+file), last=card.indexOf(end,first);
 if(first>=0 && (last<0 || card.indexOf(start,card.indexOf(start)+1)>=0))throw new Error('Incomplete or competing card layout vendor');
 if(process.argv.includes('--write')) card=first>=0?card.slice(0,first)+expected+card.slice(last+end.length):card.replace(anchor,anchor+'\n'+expected+'\n');
 else if(first<0 || card.slice(first,last+end.length)!==expected)throw new Error('Runtime/source drift: card layout');
}
if((card.match(/function createCardLayoutV1\(/g)||[]).length!==1)throw new Error('Competing factories');
if((card.match(/function createUiV3\(/g)||[]).length!==1 || (card.match(/function createExportDialog\(/g)||[]).length!==1 || (card.match(/function createAuditReports\(/g)||[]).length!==1)throw new Error('Competing factories');
for(const file of ['ha-config-auditor.js','custom_components/ha_config_auditor/www/ha-config-auditor.js']) {
 const target=path.join(root,file);
 if(process.argv.includes('--write'))fs.writeFileSync(target,card);
 else if(fs.readFileSync(target,'utf8')!==card)throw new Error('Standalone/integration card drift: '+file);
}
process.stdout.write(process.argv.includes('--write')?'Reviewed vendors propagated to both card sources.\n':'Reviewed source/vendor/runtime parity confirmed.\n');
