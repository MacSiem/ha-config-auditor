# Config Auditor

![Config Auditor — configuration health in one panel](banner.png)

Configuration best-practices audit for Home Assistant. Since 6.0.0 the
repository contains a **Home Assistant integration** that verifies login,
administrator and HTTP settings on the server and scans YAML files for
plain-text secrets, plus the Config Auditor card and an admin-only sidebar
panel. It reports Pass / Warning / Failed / Info / Not checked findings with fixes and
changes nothing on its own. It is a review aid, not a security scanner.

[![Version](https://img.shields.io/github/v/release/MacSiem/ha-config-auditor)](https://github.com/MacSiem/ha-config-auditor/releases) [![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

The card and sidebar panel follow the Home Assistant profile language (English or
Polish, including `pl-PL`). Since 6.0.2, changing that language translates the
visible results immediately, preserving the active tab and cached audit data
without making another audit request. Other profile languages use English.

Version 6.1 adds manual local audit reports and comparison by stable check IDs.
An unavailable or skipped check stays unknown and cannot appear as resolved.

## HACS Dashboard transition

HACS lists Config Auditor today as a Dashboard (plugin), so updating it in HACS
updates only the card. With the card already installed, add the Integration as
described in
[Migrating from the Dashboard (card-only) install – no downtime](#migrating-from-the-dashboard-card-only-install--no-downtime).
The HACS category changes once the listing is moved in the HACS catalog.

HACS ma dziś Config Auditor jako Dashboard (plugin), więc aktualizacja w HACS
odświeża tylko kartę. Przy już zainstalowanej karcie dodaj integrację wg
[Migracja z instalacji Dashboard (sama karta) – bez przerwy](#migracja-z-instalacji-dashboard-sama-karta--bez-przerwy).
Kategoria w HACS zmieni się po przeniesieniu wpisu w katalogu HACS.

## How it works

**Server-verified checks (integration).** The integration runs these on the
Home Assistant server, where the real settings are available, and returns
them through an admin-only WebSocket command (`ha_config_auditor/audit`):

| Check | What is read |
|---|---|
| Login providers | Enabled auth providers; `legacy_api_password` fails, `trusted_networks` warns (fails with `allow_bypass_login`) |
| Administrator MFA | Active administrators who can log in remotely and have no MFA module enabled |
| HTTPS | Whether HA serves TLS itself; an HTTPS external URL is reported as configured, without claiming the remote endpoint was probed |
| Trusted proxies | `trusted_proxies` of the running HTTP server; `0.0.0.0/0` fails, large public ranges warn |
| IP ban | Whether failed logins lead to an IP ban (`ip_ban_enabled` + `login_attempts_threshold`) |
| Plain-text secrets | A bounded heuristic scan of configuration YAML for `password`/`token`/`api_key`/`secret` literals. Findings show file, line and key, never values; an incomplete scan is not a pass. No match is informational, not proof that every secret is protected. |

A check that cannot run is shown as *not checked* with the reason — never as
passed. Without the integration the card says these checks are unavailable
instead of guessing.

**Browser checks (card).** The card adds what the frontend can read itself:

1. **Supervisor & core status.** On load, the card reads Home Assistant Core,
   Supervisor, OS and host info via the Supervisor API (`/core/info`,
   `/supervisor/info`, `/os/info`, `/host/info`) and flags available updates.
   These checks are skipped gracefully on non-Supervised installs (a "No
   Supervisor API" info finding explains what's unavailable).
2. **Add-on hygiene.** Installed add-ons are listed (`/addons`) and checked
   for disabled protection mode, missing auto-update, host networking,
   privileged access, exposed ports without Ingress, and known "risky"
   services (SSH, Samba, FTP, Telnet).
3. **Network & exposure.** Configured URL schemes and loaded Cloud component
   are reported as configuration evidence. Remote reachability, certificate
   validity/renewal, subscription and active tunnel status are not tested.
   Supervisor interface metadata preserves explicit enabled/connected states;
   unavailable values are N/A, and enabled configuration does not prove an UP link.
4. **Users & auth.** Registered users (`config/auth/list`) are checked for
   multiple owner accounts and local-only restriction. `auth/refresh_tokens`
   provides metadata for the **current account only**: only entries explicitly
   typed `long_lived_access_token` count as long-lived tokens; ordinary sessions
   are excluded. No token values or metadata are stored. Denied, unsupported or
   malformed metadata is explicitly **not checked**; other users' tokens are not
   measured. The integration separately checks configured auth providers.
5. **Integrations, entities & backups.** Integrations (`config_entries/get`)
   are listed by config-flow source and setup status, which do not prove Core/HACS origin. A measured empty inventory differs from an unavailable inventory; entity IDs are scanned for cameras,
   person trackers, shell commands and webhook triggers; backups
   (`/backups`) are checked for missing encryption; a running Mosquitto
   add-on has its anonymous-access setting verified.
6. **Findings, not fixes.** Every check produces a Pass, Warning, Failed or
   Info finding with a description and, where relevant, a one-line
   suggested fix. The audit re-runs on Home Assistant updates after five minutes while the
   card is visible — nothing is changed in your configuration automatically.

### What is automatic vs. manual

| Automatic | Manual (optional) |
|---|---|
| Server-side checks every time the card or panel audits | Adding the integration once (Settings → Devices & services) |
| Admin-only **Config Auditor** sidebar panel | Turning the panel off, or turning on Repairs, in the integration options |
| Card registered for dashboards (no resource to add) | Applying any suggested fix yourself |
| Supervisor/OS/Core, add-on, network, user and entity checks in the card | Setting a custom card title |
| Optional: failed and warning checks as **Settings → Repairs** issues, refreshed every 12 hours | |

### Local reports and comparison

After an audit, choose **Save report** to retain a redacted snapshot in this
browser. Reports belong to the current account and card `storage_key`; retention
is at most 20 reports from the last 30 days. No report is saved automatically.
Choose two saved reports to see new, still present, resolved and unknown checks.
The comparison summarizes resolved, new and not checked counts separately;
missing or unverified evidence never increases the resolved count.
Only confirmed matching HA sources, accounts, methods, versions and scopes can
be compared after a reload. If identity or evidence is unavailable, the result
explains the limitation instead of declaring a fix.

**Export selected report** opens a review dialog with filename, JSON/CSV/TXT
format, Included/Excluded scope and the exact preview before Save. Private
inventory counts are off by default; opting in adds only aggregate counts.
Names, addresses, users, tokens, raw findings and configuration are excluded.
The adapter distinguishes confirmed saves from unconfirmed download initiation.
**Clear saved reports** requires confirmation and affects only this report
namespace, preserving other browser data.

With the integration installed, an administrator's reports are kept in Home
Assistant for that account and card `storage_key` (the same limits), so they are
no longer tied to one browser. On the first open of the card after the
integration is added, the reports already saved in that browser are imported
once; the browser copy is kept and a second import adds nothing. If the
integration cannot be reached, the card shows the reports saved in the browser.

## Screenshots

| Light | Dark |
|---|---|
| ![Overview tab, light theme](docs/screenshots/card-overview-light.png) | ![Overview tab, dark theme](docs/screenshots/card-overview-dark.png) |

*Overview summary with synthetic checks: Failed, Warnings, Passed, Info and
the separate Not checked count, plus example findings. No household configuration appears in the image. Dark
mode follows your Home Assistant theme.*

## Installation

### Integration (recommended, 6.0.0+)

1. Install the integration files:
   - **HACS:** once the HACS default catalog lists this repository as an
     **Integration**, install **Config Auditor** from HACS → Integrations.
     Until then HACS installs it as a Dashboard plugin (card only), and HACS
     does not allow adding it again as a custom Integration repository.
   - **Manual:** copy `custom_components/ha_config_auditor` from the
     [latest release](https://github.com/MacSiem/ha-config-auditor/releases)
     into your `config/custom_components/` folder.
2. Restart Home Assistant.
3. **Settings → Devices & services → Add integration → Config Auditor.**
   No questions are asked.
4. Open **Config Auditor** in the sidebar (administrators only), or add the
   card to a dashboard:

```yaml
type: custom:ha-config-auditor
```

Optional card configuration: `default_tab` chooses the initial tab (`overview`,
`critical`, `addons`, `network`, `users`, or `tips`); the default is `overview`.
Set `compact: true` to show the five result counters and a Run audit button.
Existing card settings are retained. The full card remains restricted to
administrators; for smaller cards see [Card sizes](#card-sizes).

The integration registers the card for dashboards itself. If the card is
already loaded from a HACS Dashboard install, it does not add a second copy and
opens the repair described in
[Migrating from the Dashboard (card-only) install – no downtime](#migrating-from-the-dashboard-card-only-install--no-downtime).

For a resource created by the integration, Home Assistant's storage keeps its
resource ID and last managed URL. On upgrade the integration updates that same
resource when both still match; a changed resource is left alone. A resource
that 6.1.3 or older created at the integration's own address is taken over on
the first start of 6.2.0 and its `?v=` value is updated, so no manual step is
needed. If ownership storage cannot be read or saved, the integration logs a
warning and preserves unconfirmed resources. Since 6.2.1 an outdated `?v=` on
any resource at the integration's own address is updated at start-up, and
removing the integration removes the resources at its own address (and the
manual reports it kept); resources of other cards are never changed.

**Options** (Settings → Devices & services → Config Auditor → Configure):
show or hide the sidebar panel, and report failed/warning checks in
Settings → Repairs.

### Dashboard plugin only

Installing only the card (HACS → Dashboard) still works, but server-side
checks are then reported as unavailable.

### Migrating from the Dashboard (card-only) install – no downtime

Your cards keep working at every step, and their settings carry over: the card
configuration lives in your dashboards and the card's preferences (closed hints,
saved reports) in the browser, and neither depends on how the card is installed.
Your dashboard cards are not edited at any step.

1. Back up Home Assistant. Download `ha-config-auditor-<version>.zip` from the
   latest [GitHub release](https://github.com/MacSiem/ha-config-auditor/releases/latest)
   and copy the folder `custom_components/ha_config_auditor` to
   `/config/custom_components/`. Do not touch the Dashboard entry in HACS yet.
2. Restart Home Assistant and add **Config Auditor** in Settings → Devices &
   services → Add integration. Your cards keep working from the old resource: the
   integration leaves it in place, does not add a second copy and opens a repair.
3. Open Settings → System → Repairs, select **Switch the Config Auditor resource**
   and submit it. The same resource entry now points to the integration's copy
   (`/ha_config_auditor/ha-config-auditor.js?v=6.2.1…`) in one step, so there is no
   moment without the card. Refresh the browser.
4. Remove the Config Auditor **Dashboard** entry in HACS. It now deletes only its
   own files; the resource stays with the integration.
5. Restart Home Assistant. Once HACS lists Config Auditor as an **Integration**,
   download it there to get updates through HACS.

The repair switches only a resource at
`/hacsfiles/ha-config-auditor/ha-config-auditor.js` or
`/local/community/ha-config-auditor/ha-config-auditor.js`. A copy at another path
(for example a manual `/local` copy) is left to you: remove that entry on the
Resources screen and add exactly `/ha_config_auditor/ha-config-auditor.js?v=6.2.1`
as a **JavaScript module**. For YAML-managed resources, remove the old Config
Auditor entry from `lovelace.resources`, restart Home Assistant and refresh the
browser: in YAML mode the integration loads the card itself, without a resource
entry. Keep all other entries; the integration never changes a resource of another
card.

**HACS only (with a short break).** Remove the Dashboard entry in HACS, restart,
download Config Auditor as an Integration in HACS, restart and add the
integration. Between removing the Dashboard entry and adding the integration your
Config Auditor cards show an error ("Custom element doesn't exist"); they work
again once the integration is added and the browser is refreshed.

**Saved reports.** Reports you saved by hand stay in the browser. When an
administrator first opens the card with the integration installed, they are
imported once into Home Assistant for that account and card `storage_key`; the
browser copy is not deleted, and importing again adds nothing.

To go back, remove the Integration (this also removes its resource), reinstall the
Dashboard card in HACS and refresh the browser.

Administrators see a notice at the top of the full card while the migration is not
finished: without the integration it says that HACS installed only the card and
links here; with the integration and a copy still loading from outside it, it names
that copy and points to Settings → Repairs. The × in its corner hides it in this
browser. Household members (non-admin users) never see it.

### Migracja z instalacji Dashboard (sama karta) – bez przerwy

Karty działają na każdym kroku, a ustawienia przechodzą bez zmian: konfiguracja
karty jest w dashboardach, a preferencje karty (zamknięte podpowiedzi, zapisane
raporty) w przeglądarce i żadne z nich nie zależy od sposobu instalacji. Karty nie
są edytowane.

1. Zrób kopię zapasową HA. Pobierz `ha-config-auditor-<wersja>.zip` z najnowszego
   [wydania na GitHubie](https://github.com/MacSiem/ha-config-auditor/releases/latest)
   i skopiuj folder `custom_components/ha_config_auditor` do
   `/config/custom_components/`. Wpisu Dashboard w HACS jeszcze nie ruszaj.
2. Uruchom HA ponownie i dodaj **Config Auditor** w Ustawienia → Urządzenia oraz
   usługi → Dodaj integrację. Karty działają dalej ze starego zasobu: integracja go
   zostawia, nie dodaje drugiej kopii i otwiera naprawę.
3. Otwórz Ustawienia → System → Naprawy, wybierz **Przełącz zasób Config Auditor**
   i zatwierdź. Ten sam wpis zasobu wskazuje teraz kopię integracji
   (`/ha_config_auditor/ha-config-auditor.js?v=6.2.1…`) w jednym kroku, więc karta
   nie znika ani na chwilę. Odśwież przeglądarkę.
4. Usuń wpis Config Auditor **Dashboard** w HACS. Usuwa on już tylko własne pliki;
   zasób zostaje przy integracji.
5. Uruchom HA ponownie. Gdy HACS pokaże Config Auditor jako **Integration**, pobierz
   ją tam, żeby dostawać aktualizacje przez HACS.

Naprawa przełącza tylko zasób pod
`/hacsfiles/ha-config-auditor/ha-config-auditor.js` albo
`/local/community/ha-config-auditor/ha-config-auditor.js`. Kopię pod inną ścieżką
(np. ręczną kopię w `/local`) usuń sam na ekranie Zasoby i dodaj jako **moduł
JavaScript** dokładnie `/ha_config_auditor/ha-config-auditor.js?v=6.2.1`. Dla
zasobów YAML usuń stary wpis Config Auditor z `lovelace.resources`, uruchom HA
ponownie i odśwież przeglądarkę: w trybie YAML integracja wczytuje kartę sama, bez
wpisu w zasobach. Pozostałe wpisy zostaw; integracja nie zmienia zasobów innych kart.

**Tylko przez HACS (z krótką przerwą).** Usuń wpis Dashboard w HACS, uruchom HA
ponownie, pobierz Config Auditor w HACS jako Integration, uruchom ponownie i dodaj
integrację. Od usunięcia wpisu Dashboard do dodania integracji karty Config Auditor
pokazują błąd („Custom element doesn't exist”); działają znowu po dodaniu integracji
i odświeżeniu przeglądarki.

**Zapisane raporty.** Raporty zapisane ręcznie zostają w przeglądarce. Gdy
administrator pierwszy raz otworzy kartę z zainstalowaną integracją, zostaną one
jednorazowo zaimportowane do Home Assistant dla tego konta i `storage_key` karty;
kopia w przeglądarce nie jest usuwana, a ponowny import niczego nie dodaje.

Aby wrócić, usuń integrację (usuwa też swój zasób), zainstaluj ponownie kartę
Dashboard w HACS i odśwież przeglądarkę.

Dopóki migracja nie jest skończona, administratorzy widzą na górze pełnej karty
komunikat: bez integracji, że HACS zainstalował tylko kartę, z odnośnikiem do tej
sekcji; z integracją i kopią karty ładowaną spoza niej – ścieżkę tej kopii i
wskazanie na Ustawienia → Naprawy. Przycisk × w jego rogu ukrywa go w tej
przeglądarce. Domownicy (użytkownicy bez uprawnień administratora) go nie widzą.

## Card sizes

Without `variant` the card is the full auditor shown above, exactly as before
(`compact: true` keeps its 6.2 look). For a dashboard row of small buttons choose
a smaller size; a tap opens the full auditor in a dialog that shows the title once,
in its header.

| `variant` | Shows |
|---|---|
| `button` | Icon, name and the number of errors (or warnings, not checked, No problems) |
| `tile` | The same with warnings and the time of the last audit |
| `compact` | Name, the value, a summary line and the Run audit action |
| `full` | The full auditor |

The small sizes read the integration's [audit entities](#audit-entities), so every
household member sees the summary without any administrator request; without the
integration they show "No audit data". **Run audit** appears only for
administrators and only with the integration; it presses
`button.config_auditor_run_audit`. Other layout options (`tabs`, `show_header`,
`show_help`, `appearance`, `accent`, `icon`, `name`, `tap_target`, `hold_action`,
`double_tap_action`, `quick_actions`) work as in the other HA Tools cards and are
in the visual editor. The sidebar panel on a phone, or with the sidebar hidden,
uses Home Assistant's toolbar with the menu button and the title.

## Features

- **Overview, Findings, Add-ons & Integrations, Network, Users and Tips**
  tabs.
- Pass / Warning / Failed / Info findings with actionable fix suggestions,
  plus a separate neutral Not checked summary for unavailable evidence.
- Supervisor/OS/Core update checks, add-on hygiene, SSL/exposure checks,
  user review and current-account token counts, backup-encryption and MQTT-auth checks.
- Bundled Bento Design System (light + dark mode, follows your HA theme,
  mobile-friendly).
- Self-contained — no shared HA Tools dependency.
- Last-scan timestamp is cached in browser `localStorage`; audit results
  are recomputed on each scan. Redacted report snapshots are stored only after
  an explicit Save report action, with the retention limits above.
- Stable-check comparison and reviewed redacted JSON/CSV/TXT export; unknown
  evidence is never counted as resolved.
- Responsive inventories retain every original field and action in narrow
  cards; keyboard navigation and configuration input keep their focus.
- Integration: server-verified checks, admin-only sidebar panel, optional
  Repairs issues, automatic card registration.

## FAQ

**Do I have to configure anything?**
No. Add the integration (no questions) and open the sidebar panel, or add the
card. Server-side checks and the panel require an administrator.

**Why are some checks missing / show "No Supervisor API detected"?**
Several checks (OS/Supervisor updates, add-on scanning, network interfaces,
backups) require Home Assistant OS or Supervised. On Core-only or Container
installs, those sections show an info finding instead of failing silently.

**Will this change my configuration?**
No. Config Auditor only reads state via the Home Assistant WebSocket/REST
API — it never calls a service that changes configuration. Every finding
includes a fix you apply yourself.

**Does this send data anywhere?**
No. Server checks run inside your Home Assistant and browser checks run in
your browser against your own instance — no telemetry, no analytics, no
external network calls and no CDN-hosted assets. The YAML scan reports file,
line and key names only, never secret values.

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

## Support

If this tool makes your Home Assistant life easier, consider supporting
development:

- [Buy Me a Coffee](https://buymeacoffee.com/macsiem)
- [PayPal](https://www.paypal.com/donate/?hosted_button_id=Y967H4PLRBN8W)

The optional in-card support link is shown only to administrators. Dismiss it in the card or set `show_support: false` in the card configuration.

## License

MIT, see [LICENSE](LICENSE).

## Privacy and data

The integration reads security settings and allowed configuration files on your Home Assistant server. Audit results can reveal security weaknesses. Treat findings and YAML as private, and share only a minimal redacted reproduction. The audit itself does not modify the configuration.

Manual report snapshots persist locally in this browser for the current account
and card namespace; with the integration, an administrator's snapshots are also
kept in Home Assistant's private storage for that account and are removed with
the integration. Their schema excludes raw findings, names, account IDs,
tokens, addresses and configuration. Local namespace references are not export
fields. The integration reads the existing HA instance identity through bounded
read-only access to confirm comparisons; it does not create, repair or migrate
that storage. Missing identity leaves cross-session comparison unavailable.

See [SECURITY.md](SECURITY.md) for safe vulnerability reporting and [NOTICE](NOTICE) for licensing notices.

First-run guidance, Refresh and optional support labels follow the Home Assistant language (Polish or English, including Polish regional locales). Switching language preserves visible findings, keyboard focus, the selected tab, authored title and dismissal choices, and does not trigger another audit. The Findings and Tips names in the guidance match the current tab labels. Use Refresh in the card or sidebar panel to retry unavailable checks without navigating away. Tabs, summaries, findings, tips and unavailable states also follow the profile language. Raw names, versions and network evidence are preserved.

Unloading the integration disables its server audit command and removes its own YAML fallback module. Pending replies are discarded if the integration is unloaded or administrator permissions are lost. Foreign dashboard resources and modules are preserved.

### Audit entities

The integration exposes server-side error, warning and not-checked counts, the
last completed audit time, a problem binary sensor, and a Run audit button.
Counts are unavailable until the first server audit (a few seconds after
start); they reset on integration reload and do not include checks performed only in the browser.
The problem state is unknown when checks were skipped and no problem was found.
Entities expose aggregate values only, not findings.

The Run audit button works from the dashboard for active administrators and
from automations and scripts that Home Assistant starts itself. A non-administrator
who presses it, directly or through a script, gets an error and no audit runs.
A background audit after Home Assistant starts and every 12 hours updates the
entities, whether or not Repairs is turned on; the Repairs option only decides
whether issues are created. Entity IDs are the same in every language
(`sensor.config_auditor_errors`, `sensor.config_auditor_warnings`,
`sensor.config_auditor_not_checked`, `sensor.config_auditor_last_audit`,
`binary_sensor.config_auditor_problem`, `button.config_auditor_run_audit`);
names follow the Home Assistant language. To refresh more often, press the
button from an automation, for example once a day:

```yaml
automation:
  - alias: Daily configuration audit
    triggers:
      - trigger: time
        at: "04:15:00"
    actions:
      - action: button.press
        target:
          entity_id: button.config_auditor_run_audit
```
