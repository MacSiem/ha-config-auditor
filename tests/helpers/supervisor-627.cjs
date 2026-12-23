'use strict';
// The apps (add-ons) the way the Supervisor answers: its source
// supervisor/api/addons.py (2025.01.0) and supervisor/api/apps.py (2026.12.4).
// The list never has protection, ports, permissions or options.
const LIST = ['name', 'slug', 'description', 'advanced', 'stage', 'version', 'version_latest', 'update_available', 'available',
  'detached', 'homeassistant', 'state', 'repository', 'build', 'url', 'icon', 'logo', 'system_managed'];
const INFO = { protected: true, auto_update: false, host_network: false, ingress: false, privileged: [], devices: [], usb: false, uart: false, full_access: false, docker_api: false, webui: null, network: null, options: {} };
const row = app => Object.fromEntries(LIST.filter(key => Object.hasOwn(app, key)).map(key => [key, app[key]]));
// undefined for an endpoint that is not about apps.
function supervisorApps(apps, endpoint) {
  if (endpoint === '/addons') return { addons: apps.map(row) };
  const slug = endpoint.match(/^\/addons\/([^/]+)\/info$/)?.[1];
  const app = slug && apps.find(item => item.slug === slug);
  return app ? { ...INFO, ...app } : undefined;
}
module.exports = { supervisorApps, LIST };
