# Config Auditor

![Config Auditor — configuration health in one panel](banner.png)


<!-- marketing-gallery -->
<p align="center">
  <a href="docs/screenshots/marketing/showcase-01.jpg"><img src="docs/screenshots/marketing/showcase-01-800.jpg" alt="Your setup, reviewed" width="400"></a>
  <a href="docs/screenshots/marketing/showcase-02.jpg"><img src="docs/screenshots/marketing/showcase-02-800.jpg" alt="Findings you can act on" width="400"></a><br>
  <a href="docs/screenshots/marketing/showcase-03.jpg"><img src="docs/screenshots/marketing/showcase-03-800.jpg" alt="Users and access" width="400"></a>
  <a href="docs/screenshots/marketing/showcase-04.jpg"><img src="docs/screenshots/marketing/showcase-04-800.jpg" alt="How your home is reached" width="400"></a>
</p>
<!-- /marketing-gallery -->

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
   Supervisor API" info finding explains what's unavailable; there is no HA OS
   finding there, nor on Supervised, where the Supervisor reports no HA OS). On Home Assistant OS and Supervised, data that cannot be read
   is listed as *not checked*, and the status line then says how many checks
   did not run instead of only "No problems found".
2. **App (add-on) hygiene.** Installed apps are listed (`/addons`), and the
   settings of each one are read separately (`/addons/<app>/info`), because the
   list does not contain them. The card checks for disabled protection mode,
   missing auto-update, host networking (the Supervisor does not list the ports
   such an app opens, so the card calls them unknown), extra system permissions,
   full hardware access and control of Docker (both work only with protection
   off), open ports of running apps, and those with a web page but no Ingress,
   access to USB, serial and Bluetooth devices, and known "risky"
   services (SSH, Samba, FTP, Telnet; stopped ones, and SSH without an open port,
   are information only). While the settings are being read, the other results
   are already shown. Without the integration, an app that did not answer is
   asked again when you press Refresh or when its state or version changes. An
   app that does not answer does not hold up the others; the card says how many
   apps could not be read, and only those are *not checked*. The Supervisor's
   answer also contains the app's own options, which can hold passwords: the
   card keeps only the fields it checks, and never shows, stores or logs the
   options.
3. **Network & exposure.** Configured URL schemes and loaded Cloud component
   are reported as configuration evidence. Remote reachability, certificate
   validity/renewal, subscription and active tunnel status are not tested. A
   plain HTTP URL with a local address is information, not a warning.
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
   app (add-on) has its anonymous-access setting verified.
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
| Supervisor/OS/Core, app (add-on), network, user and entity checks in the card | Setting a custom card title |
| Optional: failed and warning checks as **Settings → System → Repairs** issues, refreshed every 12 hours | |
| One notification when an audit finds a new error, removed when it is fixed | Notifications for warnings or phones, in the integration options |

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
After **Save report** the card says where the report is: in Home Assistant and in
this browser, or only in this browser and why (for example because Config Auditor
is not loaded). After the next
audit or save that the integration answers, those reports are handed over to it,
each of them once. If the browser has no room for the report, it is saved only in
Home Assistant and the card says so.

If the file with the reports in Home Assistant is damaged, Home Assistant sets it
aside (`.storage/ha_config_auditor.manual_reports.corrupt.<time>`) and opens an
issue in **Settings → System → Repairs**. Until you react, the card shows only the
reports of this browser and says why. Either restore the file from a backup, or
confirm the issue to start a new list; the damaged copy is not deleted. A card that
showed this message then hands over all reports of its browser, also ones you
cleared meanwhile in another browser. A browser where the card did not show it
keeps its earlier reports and still lists them there, but does not send them to
the new list.

If the file you put back is damaged too, the card says that Home Assistant could
not read it. The file stays as it is. Put a good file in its place, or restart
Home Assistant: it then sets the damaged file aside and opens a new issue.

## Screenshots

| Light | Dark |
|---|---|
| ![Overview tab, light theme](docs/screenshots/card-overview-light.png) | ![Overview tab, dark theme](docs/screenshots/card-overview-dark.png) |

*The Overview tab of the 6.2.7 card after an audit, on made-up sample data:
the audit status line, Audit reports, the best-practice summary (Failed, Warnings,
Not checked, Passed, Info), counts and example findings. No household
configuration appears in the images. Dark mode follows your Home Assistant theme.*

## Installation

### Integration (recommended, 6.0.0+)

1. Install the integration files:
   - **HACS:** download **Config Auditor**. When HACS lists it as an
     **Integration**, continue with step 2. (Where HACS still lists it as a
     **Dashboard**, the card is ready after a browser reload and works on its
     own; the integration can be added later, see
     [Nothing to do when you update](#nothing-to-do-when-you-update).)
   - **Without HACS:** download the source archive of the
     [latest release](https://github.com/MacSiem/ha-config-auditor/releases/latest)
     and copy the folder `custom_components/ha_config_auditor` to
     `/config/custom_components/`.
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

The integration adds the card to your dashboards by itself: reload the browser
and add `custom:ha-config-auditor`.

For the resource it serves, Home Assistant's storage keeps its resource ID and
last URL, so restarts and updates change that same resource and only its `?v=`
value. A resource that 6.1.3 or older created at the integration's own address is
taken over automatically. If ownership storage cannot be read, the integration
logs a warning and leaves the resources as they are. Removing the integration
keeps a recovery copy of the reports it held (see
[Removing and adding again](#removing-and-adding-again)); resources of other
cards are never changed.

**Options** (Settings → Devices & services → Config Auditor → Configure):
show or hide the sidebar panel, and report failed/warning checks in
Settings → System → Repairs.

### Dashboard plugin only

Installing only the card (HACS → Dashboard) is a complete installation: the card
runs the full browser audit on its own. Login providers, administrator two-factor
authentication, IP banning, trusted proxies and plain-text secrets in YAML are
checked on the server by the integration; without it they are listed as not
available, never as passed.

### Nothing to do when you update

- **Installed earlier from HACS as a Dashboard (card only)?** Nothing changes.
  That entry keeps working and keeps getting updates in HACS as before.
- **Want the integration's extras** (the server-side checks above, the audit
  entities, the sidebar panel, optional Repairs issues and reports kept in Home
  Assistant)? Adding the integration is optional (how: see the last paragraph of
  this section). When both are installed, the card loads from exactly one of
  them – the newer copy, and the integration's copy when both have the same
  version – and switches by itself when either is updated or removed. You do not
  edit resources, there is no repair to confirm, and your cards and their
  settings stay as they are. The sidebar panel loads the same card.
- **Saved reports.** Reports you saved by hand stay in the browser. When an
  administrator first opens the card with the integration installed, they are
  imported once into Home Assistant for that account and card `storage_key`; the
  browser copy is not deleted, and importing again adds nothing.
- **YAML-managed resources** are never edited. The integration adds the card as a
  frontend module only when your resources do not list a copy that can load. To
  list the integration's copy yourself, use
  `/ha_config_auditor/ha-config-auditor.js?v=6.2.7` with `type: module`.
- Removing or disabling the integration hands the card back to the Dashboard
  entry, if it is still installed.

Only the integration's own path and
`/hacsfiles/ha-config-auditor/ha-config-auditor.js` or
`/local/community/ha-config-auditor/ha-config-auditor.js` are ever changed; a copy
at another path (for example a manual `/local` copy) is yours and is left as it is.

HACS keeps an installed entry in its category. To add the integration next to
the Dashboard entry, copy `custom_components/ha_config_auditor` from the source
archive of the [latest release](https://github.com/MacSiem/ha-config-auditor/releases/latest)
to `/config/custom_components/`, restart Home Assistant and add **Config
Auditor** in Settings → Devices & services. Only if you deliberately want the
Dashboard entry itself to become an Integration entry: remove it in HACS,
restart, download Config Auditor as an Integration, restart again and add the
integration. Your cards keep their settings.

### Przy aktualizacji nic nie trzeba robić

**Nowa instalacja.** W HACS pobierz **Config Auditor**. Gdy HACS pokazuje go jako
**Integration**, uruchom Home Assistant ponownie i dodaj **Config Auditor** w
menu Ustawienia → Urządzenia oraz usługi. (Tam, gdzie HACS pokazuje go jeszcze jako
**Dashboard**, karta działa samodzielnie po odświeżeniu przeglądarki, a
integrację można dodać później, patrz koniec tej sekcji.) Integracja sama dodaje
kartę do pulpitów: odśwież przeglądarkę i dodaj `custom:ha-config-auditor`.

- **Instalacja z HACS jako Dashboard (sama karta)?** Nic się nie zmienia. Ten
  wpis działa dalej i jak dotąd dostaje aktualizacje w HACS. Sama karta wykonuje
  pełny audyt w przeglądarce; kontrole serwerowe (dostawcy logowania, 2FA
  administratorów, blokowanie IP, zaufane proxy, jawne sekrety w YAML) wykonuje
  integracja, a bez niej są oznaczone jako niedostępne, nigdy jako zaliczone.
- **Dodatkowe funkcje integracji** (kontrole serwerowe, encje audytu, panel
  boczny, opcjonalne zgłoszenia w Problemach i raporty zapisane w Home Assistant)
  są opcjonalne (jak dodać: ostatni akapit tej sekcji). Gdy zainstalowane są obie,
  karta ładuje się z dokładnie jednej – nowszej kopii, a przy tej samej wersji z
  kopii integracji – i przełącza się sama, gdy którąś zaktualizujesz albo
  usuniesz. Nie edytujesz zasobów, nie ma naprawy do zatwierdzenia, a karty i ich
  ustawienia zostają bez zmian. Panel boczny ładuje tę samą kartę.
- **Zapisane raporty.** Raporty zapisane ręcznie zostają w przeglądarce. Gdy
  administrator pierwszy raz otworzy kartę z zainstalowaną integracją, zostaną
  one jednorazowo zaimportowane do Home Assistant dla tego konta i `storage_key`
  karty; kopia w przeglądarce nie jest usuwana, a ponowny import niczego nie dodaje.
- **Zasoby zarządzane w YAML** nie są edytowane. Integracja dodaje kartę jako
  moduł frontendu tylko wtedy, gdy zasoby nie wskazują działającej kopii. Kopię
  integracji możesz wpisać sam: `/ha_config_auditor/ha-config-auditor.js?v=6.2.7`
  z `type: module`.
- Usunięcie albo wyłączenie integracji oddaje kartę wpisowi Dashboard, jeśli jest
  zainstalowany.

Zmieniane są tylko zasoby pod własną ścieżką integracji oraz
`/hacsfiles/ha-config-auditor/ha-config-auditor.js` albo
`/local/community/ha-config-auditor/ha-config-auditor.js`; kopia pod inną ścieżką
(np. ręczna kopia w `/local`) należy do Ciebie i zostaje bez zmian.

HACS zostawia zainstalowany wpis w jego kategorii. Aby dodać integrację obok wpisu
Dashboard, skopiuj `custom_components/ha_config_auditor` z archiwum źródeł
najnowszego [wydania](https://github.com/MacSiem/ha-config-auditor/releases/latest)
do `/config/custom_components/`, uruchom HA ponownie i dodaj **Config Auditor** w
menu Ustawienia → Urządzenia oraz usługi. Tylko jeśli świadomie chcesz zmienić sam
wpis Dashboard na Integration: usuń go w HACS, uruchom HA ponownie, pobierz Config
Auditor jako Integration, uruchom ponownie i dodaj integrację. Karty zachowują
ustawienia.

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
integration they show "No audit data". When Home Assistant is still starting, or
the integration is not loaded or disabled, they say that instead; administrators
also see where to fix it. A **Run audit** that failed stays on the card until the
next audit. **Run audit** appears only for
administrators and only with the integration; it presses
`button.config_auditor_run_audit`. Other layout options (`tabs`, `show_header`,
`show_help`, `appearance`, `accent`, `icon`, `name`, `tap_target`, `hold_action`,
`double_tap_action`, `quick_actions`) work as in the other HA Tools cards and are
in the visual editor. The sidebar panel on a phone, or with the sidebar hidden,
uses Home Assistant's toolbar with the menu button and the title.

## Features

- **Overview, Findings, Apps & integrations, Network, Users and Tips**
  tabs.
- Pass / Warning / Failed / Info findings with actionable fix suggestions,
  plus a separate neutral Not checked summary for unavailable evidence.
- Supervisor/OS/Core update checks, app (add-on) hygiene, SSL/exposure checks,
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
Several checks (OS/Supervisor updates, app (add-on) scanning, network interfaces,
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
kept in Home Assistant's private storage for that account. When the integration
is removed they are kept in a recovery copy that a new setup restores (see
Removing and adding again). Their schema excludes raw findings, names, account IDs,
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

### Automations

The action `ha_config_auditor.run_audit` (6.2.6) runs the same audit from an
automation or script and can return a summary. It is for administrators; an
automation or script started by Home Assistant itself may use it. If an audit is
already running, the call waits for that audit instead of starting a second one.
The response has the number of results per status (`fail`, `warning`,
`skipped`, `pass`, `info`), `generated_at` and `finished_at`; it contains no
titles, paths or values.

```yaml
automation:
  - alias: Weekly configuration audit
    triggers:
      - trigger: time
        at: "04:15:00"
    conditions:
      - condition: time
        weekday: mon
    actions:
      - action: ha_config_auditor.run_audit
        response_variable: audit
      - if: "{{ audit.counts.fail > 0 }}"
        then:
          - action: notify.mobile_app_my_phone
            data:
              message: "Config Auditor: {{ audit.counts.fail }} error(s)"
```

### Notifications

Out of the box, when an audit (after start-up, every 12 hours, from the panel,
the button or the action) finds an error that was not there before, Config
Auditor creates **one** Home Assistant notification: how many new errors, how
many in total, their names and where to look. It is not repeated for the same
error, and it disappears by itself when an audit finds no errors. Home Assistant
forgets notifications when it restarts; while the error remains, Config Auditor
puts its notification back without messaging phones again, unless you closed it.
If the notification memory was damaged, phones get one message with everything
that is still open, because an earlier one may not have reached them.
A check that could not run neither creates nor removes it. Disabling or removing
the integration takes its notifications away.
In the integration options (Settings → Devices & services → Config Auditor →
Configure) you can turn error notifications off, turn on the same for warnings
(off by default), choose notify services (phones) that get the same text and
send a test notification. A chosen service that no longer exists is skipped with
a warning in the log. A notify service that is slow or refuses the message does not
hold up the audit; Config Auditor gives up on it after 30 seconds. The action `ha_config_auditor.send_test_notification`
sends the test from a script; without a user (automations, scripts) it returns
only a status and counts, not the names of notify services.

### Repairs

With the Repairs option on, each failed or warning check is an issue in
Settings → System → Repairs with a general cause and what to do, in your language;
it disappears after an audit in which the check passes. Repairs are readable by
every Home Assistant user, so an issue never contains user names, file paths,
keys or addresses (at most a count); administrators see those details in the
Config Auditor panel. Independently of that option, Config Auditor adds
one issue when the automatic audit fails three times in a row, with what to do;
it disappears after the next successful audit.

### Removing and adding again

Removing Config Auditor keeps a recovery copy of its options (panel, Repairs,
notifications), the reports kept in Home Assistant and the notification memory.
Adding it again restores them and deletes the copy. The copy is the file
`.storage/ha_config_auditor.recovery`; delete it (with Home Assistant stopped)
if you want a clean start. If the copy has unexpected content or comes from an
unknown version, it is not restored: it stays in `.storage` under a name with
`.corrupt`, and an issue in Repairs asks you to check the options. A file that is
cut off (not valid JSON) is set aside and reported in Repairs by Home Assistant itself.

### Automatyzacje, powiadomienia, Problemy (PL)

Akcja `ha_config_auditor.run_audit` uruchamia ten sam audyt z automatyzacji lub
skryptu i może zwrócić podsumowanie: liczbę wyników według statusu,
`generated_at` i `finished_at`. Jest dla administratorów; automatyzacja
uruchomiona przez Home Assistant też może jej użyć. Gdy audyt już trwa,
wywołanie czeka na niego zamiast uruchamiać drugi (przykład wyżej).

Gdy audyt znajdzie nowy błąd, Config Auditor tworzy **jedno** powiadomienie Home
Assistant (ile nowych, ile razem, nazwy, gdzie patrzeć). Nie powtarza go dla
tego samego błędu i usuwa je samo, gdy błędów już nie ma. Home Assistant przy
restarcie zapomina powiadomienia; dopóki błąd trwa, Config Auditor przywraca
swoje bez ponownego wysyłania na telefony, chyba że zostało zamknięte. Po
uszkodzeniu pamięci powiadomień telefony dostają jedną wiadomość o wszystkim,
co nadal trwa.
Wyłączenie albo usunięcie integracji zabiera jej powiadomienia. Usługa
powiadomień, która nie odpowiada lub odmawia, nie wstrzymuje audytu.
W opcjach integracji możesz wyłączyć powiadomienia o błędach, włączyć je dla
ostrzeżeń (domyślnie wyłączone), wybrać telefony (usługi `notify`) i wysłać
powiadomienie testowe.

Z włączoną opcją zgłaszania w Problemach każde nieudane sprawdzenie lub
ostrzeżenie jest zgłoszeniem w menu Ustawienia → System → Problemy z ogólną przyczyną
i opisem, co zrobić. Zgłoszenia widzą wszyscy użytkownicy, więc nie zawierają
nazw użytkowników, ścieżek, kluczy ani adresów (najwyżej liczbę); szczegóły są
w panelu Config Auditor dla administratorów. Niezależnie od tej opcji pojawia się jedno zgłoszenie, gdy
automatyczny audyt nie uda się trzy razy z rzędu.

Usunięcie Config Auditor zachowuje kopię opcji, raportów zapisanych w Home
Assistant i pamięci powiadomień; ponowne dodanie integracji je przywraca.
Kopii o nieoczekiwanej treści albo z nieznanej wersji nie przywraca: zostaje ona w `.storage`
pod nazwą z `.corrupt`, a zgłoszenie w Problemach prosi o sprawdzenie opcji. Plik ucięty
(niepoprawny JSON) odkłada na bok i zgłasza w Problemach sam Home Assistant.
