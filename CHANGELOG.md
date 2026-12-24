## 6.2.7 (2026-12-23)

**Added**

- Page buttons for the app (add-on) and user lists, shown when a list has more than 10 rows. You can choose 10, 15, 25 or 50 per page. The page stays the same when the data refreshes.
- The card, also in the small sizes, tells apart why there is no result: Home Assistant is starting, Config Auditor is not loaded, disabled, or its entities are disabled. Administrators see where to fix it; other household members see only the state.
- After "Save report" the card says where the report is: in Home Assistant and in this browser, or only in this browser and why. Reports kept only in the browser are handed over to Home Assistant after the next audit or save that it answers, each of them once. If the browser has no room for the report, it is still sent to Home Assistant, and the card says so. A report saved with 6.2.6 that Home Assistant did not accept at that time stays only in that browser: 6.2.6 did not note it, so it is not sent later.

**Changed**

- Small cards with warnings or errors use the same background tint as other HA Tools cards.
- The comparison of saved reports shows the names of the checks instead of their identifiers, in English and Polish.
- Add-ons are called apps, as in Home Assistant 2026.12, with the older name beside it: "apps (add-ons)". The tab is now "Apps & integrations".
- Set-up states of integrations and apps are words instead of identifiers, and advice uses the menu names of the current Home Assistant.
- When an app (add-on) is slow, the other results are shown at once, with a note that app settings are still being read. Without the integration, an app that did not answer is asked again only when you press Refresh or when its state or version changes.
- Messages to phones are sent in the background, so a notify service that is slow or refuses does not hold up the audit.

**Fixed**

- The keyboard focus stays in the card after "Save report", in the export window after "Refresh preview" and "Save", after closing that window while an audit runs, and when the report section is redrawn.
- The question that "Clear saved reports" asks stays while the card refreshes in the background. It goes away only when the account, the card, the connection or the saved reports change. A redraw waits until a pressed button of the report section is released (at most 10 s), so the press is not lost.
- A few findings that were partly in English are now fully in Polish: more secrets than the list shows, no login provider, and the state of risky apps (add-ons).
- The certificate advice no longer shows two apostrophes in "Let's Encrypt".
- If setting up Config Auditor fails, it removes what that attempt added. Your settings, saved reports and earlier card resource stay.
- Status labels, states in the lists, the active tab, the time of the last audit and buttons under the pointer have stronger contrast in the light and dark theme, so they are easy to read.
- A card left open during a restart or a reload of the integration reads the audit again once Config Auditor is ready.
- After a restart of Home Assistant, the notification comes back while the error remains, unless you closed it; phones are not messaged again. Disabling or removing Config Auditor takes its notifications away.
- When the entity with the number of errors or warnings is disabled, the cards no longer say "No problems" or "Not audited yet". They say that the entities are disabled and, when the checks found problems, that too.
- When another user takes over the card while a report is being saved, they no longer see "Saving the report…" of the first user. The same applies to "Undo" after clearing saved reports: only the user who cleared them sees it.
- Cards you leave or remove no longer stay in the memory of the browser page until it is reloaded.
- When Home Assistant cannot write the memory of notifications, for example on a full disk, Config Auditor notices it and tries again after the next audit.
- Polish notifications name the checks in Polish; the names were in English.
- Polish advice uses the name of the menu item in Home Assistant: "Wczytaj ponownie".
- With two Config Auditor cards open in one browser, saving a report in one no longer brings back the reports cleared in the other.
- A file name that contains "and" no longer turns the number of further secrets into "NaN" in the Polish card.
- Disabling or reloading Config Auditor during an audit that fails no longer ends with an internal error.
- An audit started from a small card that failed stays visible until the next audit, instead of a message that disappears. The "Run audit" button now reports the failure too.
- Error messages of the card are announced by screen readers and are in Polish in the Polish card.
- Saving reports and the recovery copy is confirmed by reading the file back. If the reports file cannot be read, the card says so instead of showing an empty list, and the file is not replaced. Home Assistant sets a damaged file (one that is not valid JSON) aside under a new name; the card then says how to go on: restore the file from a backup (also while Home Assistant is running), or confirm the issue about it in Settings → System → Repairs to start a new list. A restored file is read from the disk and never replaced with an empty list. The recovery copy keeps the reports of an earlier removal when the current file cannot be read.
- Saved reports show their time in the time zone chosen in your Home Assistant profile.
- On a narrow compact card the default name gives its room to the value.
- Tabs with thousands of findings open faster in the Polish card.
- The card no longer says only "No problems found" when some checks did not run: it gives their number. Unreadable update, app (add-on), backup, user, token and MQTT data is listed as not checked.
- A Container installation no longer reports "HA OS update status not checked".
- A plain HTTP URL with a local address and a stopped file-sharing app are information, not warnings.
- Home Assistant's own system accounts are not counted as users.
- The list of integrations says in words how each one was added, and the Home Assistant network adapter list says whether Home Assistant uses the adapter.
- With no errors or warnings, a small card no longer says only "No problems": it says that this covers the automatic checks, and where Home Assistant has apps (add-ons) it sends an administrator to the full card to check them.
- A small card with a disabled "Not checked" sensor no longer says "No problems" unless the Problem entity is off.
- The selected tab is easier to see, and the sidebar panel has margins.
- When the integration fails to start after a restart, the card still loads and says why.
- A damaged notification memory is kept as a `.corrupt` copy and logged, and is not replaced until that copy exists. Each phone then gets one message with everything that is still open, not repeated by later audits or restarts. A phone that was not available gets it after a later audit. A memory or recovery file restored while Home Assistant runs is read instead of being treated as missing.
- On Home Assistant OS and Supervised, the app (add-on) checks now work: protection, ports, extra permissions, host network, Ingress, USB, serial and Bluetooth devices, full hardware access, control of Docker and automatic updates. The card reads the settings of each app, which the Supervisor's list does not contain; before, it always said that protection was not checked. An app that cannot be read does not hold up the others, and the card gives the number of such apps. App options, which can hold passwords, are never kept, shown or logged.
- Supervised without Home Assistant OS no longer reports "HA OS update status not checked".
- The same open ports of apps are reported once instead of twice, and only ports that are open on the host are listed. A stopped app is not said to expose ports.
- Apps on the host network (for example Samba, ESPHome or Node-RED) are in the list of open ports with "ports unknown", because the Supervisor does not list the ports they open there.
- Ingress is advised only for apps with a web page, not for a broker or a database.
- An SSH app (add-on) that is starting or failed is no longer described as stopped, and app states in findings are words. SSH without an open port is information, and an app whose state could not be read is listed as not checked.
- The Home Assistant Cloud system account is not counted as an owner or a local-only user.
- The integration and the card use the same rules for a local address: also names without a dot, `.home`, `.lan`, `.localdomain`, `.internal`, `home.arpa`, `.ts.net` (Tailscale) and 100.64.0.0/10. Both read an address the way a browser does. A public address written in an unusual way is not taken for a local one.
- Integrations added by signing in again or by reconfiguration are described in words, and an integration that failed to start shows the reason. A reason is not shown when it mentions a password or passphrase, key, token, secret, credentials, cookie, authorization or bearer header, PIN or OTP; or an access, user, installer, setup, pairing, verification, confirmation, one-time, authentication (auth), OAuth, 2FA, MFA, security, activation, master or admin code, also written as one word; or in Polish: hasło, klucz, sekret, poświadczenia, or a kod dostępu, parowania, weryfikacyjny, jednorazowy, aktywacyjny, zabezpieczający, użytkownika, instalatora, bezpieczeństwa, autoryzacyjny (autoryzacji), uwierzytelniający (uwierzytelnienia), potwierdzający (potwierdzenia), główny or administratora; the card says that it may contain a password or key and points to the Home Assistant log. In other reasons the user name and password in an address, its query, webhook addresses and long identifiers are replaced with ***. On a narrow card the reason is in the details, not in the heading.
- A report that reaches Home Assistant while Config Auditor is being removed is either in the recovery copy or stays in the browser; it is no longer lost.
- A recovery copy with unexpected content or from an unknown version is set aside, and an issue in Repairs asks you to check the options, instead of the settings disappearing without a word.
- On the card and on small cards, holding Enter presses a button once, and a second tap on the same spot right after the first does nothing. The second tap on a small card no longer closes the window it opened.
- After Refresh and after closing a tip, the keyboard focus stays in the card. Tabs can be changed while an audit is running.
- An error while updating Repairs no longer leaves the audit entities and the card on the previous results.
- Large report files are prepared for saving outside the main loop of Home Assistant.

## 6.2.6 (2026-12-18)

**Added**

- New action `ha_config_auditor.run_audit` for automations and scripts (administrators). It can return a summary: results per status and the finish time. A call while an audit is running waits for that audit instead of starting another.
- Notifications without setup: when an audit finds a new error, one Home Assistant notification says how many, which and where to look. It is not repeated for the same error, also not after a restart, and disappears by itself when no errors remain. In the options you can turn it off, turn it on for warnings (off by default), send it to phones (`notify` services) and send a test notification.
- A Repairs issue when the automatic audit fails three times in a row, with what to do. It disappears after the next successful audit.
- Clearing saved reports in the card can be undone for 30 seconds.

**Security**

- Repairs issues no longer contain the details of a finding. Every Home Assistant user can read Repairs (the core command `repairs/list_issues` needs no administrator), and the issues carried the names of administrators without two-factor authentication, the files, lines and keys of plain-text secrets and the trusted proxy addresses. An issue now has only a general title and description for its check, in English or Polish, with at most a count, and points to the Config Auditor panel (administrators) for the details. Issues created by earlier versions are replaced at the next audit. Notifications (Home Assistant and `notify`), entities and attributes carry no such details.
- `send_test_notification` rejects an inactive user, and a call without a user (automation, script) returns only a status and counts, not the names of the notify services. `run_audit` also rejects an inactive user.

**Changed**

- Repairs issues for checks always say what to do and point to the Config Auditor panel for the details.
- Removing and adding Config Auditor again keeps its options, the reports kept in Home Assistant and the notification memory.
- Small cards show Run audit only to administrators. For household members, hovering over the card or using a screen reader says that only an administrator can run the audit.
- For household members the full card shows an information panel instead of a bare line: an administrator runs the full audit, and when the integration is installed it shows the results of the automatic checks (errors, warnings, not checked, last run). Right after Home Assistant starts, before the integration's first audit, it says that the automatic checks start on their own and their results show here once they finish. It has no links to administrator settings.
- A double tap on Save report stores one report for the audit.
- The Overview starts with a plain line, above Audit reports, saying when the audit ran on this Home Assistant and what to do next (before the first audit: "The audit has not run yet. Run it with the “Refresh” button…"). A quick check run only because the card opened is not called an audit: the line says when it ran, and the "Last audit" footer appears only after a real audit. The audit the integration runs by itself after Home Assistant starts and every 12 hours is the same audit as Run audit, so the line says "Audit done" with its time; an open card shows it as soon as that audit finishes, without a reload. Without the integration, the check the card runs when it opens is the whole audit the card can do (the same as Refresh), so it is called an audit too. While an installed integration is still starting after a restart, that check is not called an audit and does not say "No problems found"; the line says the audit has not run until the integration's result arrives. The report status, its limits and the source and account confirmation moved into a folded "Technical details" section, in the Overview and in Audit reports.
- The note about saved reports and the names of saved reports are in plain words: a report is named by its local date and time instead of a timestamp and a status. The " · 1" number after the name is gone; two reports saved in the same minute are told apart by "(2)". The report you just saved is shown as the current report, and after a reload the newest saved report is preselected as current (and the one before it as earlier, when the two can be compared), so a saved report no longer looks missing.
- Findings from the integration carry an "Automatic check" badge ("Kontrola automatyczna") instead of "Server-verified" ("Zweryfikowano na serwerze").

**Fixed**

- Repairs issues for checks are in your Home Assistant language (English or Polish) instead of the English text of the audit.
- The card resource address in the README uses the current version.
- When some errors (or warnings) are solved and none is new, the notification is rewritten quietly with the ones that remain ("2 configuration error(s)"), instead of keeping the old list and count; phones get nothing. This also corrects a notification shown before the integration reloads. A notification you dismissed is not shown again.
- A value Home Assistant does not report reads "No data" ("Brak danych" in Polish) in the add-on, integration, user and network tables, instead of "N/A", "unknown" or "Nieznany". Reported states are shown as before.
- The full card and the panel show when the integration actually ran the audit, the same time as the small cards and the sensor, instead of the time the page was opened. This also fixes the "Last scan" footer, which showed the page load time since 6.2.4. The footer now reads "Last audit: 6:49 AM" ("Ostatni audyt: 06:49"), with "yesterday" or the date when the audit was not today, in your Home Assistant time format and time zone.
- On a 12-hour clock the small card shows the audit time as "9:05 AM", not "09:05 AM", and follows the time format set in your Home Assistant profile.
- Refresh and the saved-report buttons look like the card's other buttons in light and dark themes, and a disabled one looks disabled.
- A cut-off card name, count or summary line on the button, tile and compact sizes shows in full on hover.
- The counter labels on the Overview (for example "Niezaliczone", "Ostrzeżenia" and "Nie sprawdzono" in Polish) fit inside their boxes on phones and narrow cards; a label too long for its box wraps instead of running past it.
- The button, tile and compact sizes count only the automatic checks, while the full audit in the panel also checks add-ons, updates, backups, user accounts and network access, so it can find more. The button and compact sizes now say "Automatic checks" under the count, every size explains this when you hover over it or use a screen reader, and the Overview says how many of its results the small cards and sensors show.
- The add-ons tab is called "Add-ons & integrations" ("Dodatki i integracje") in the card, as in the card editor.
- Counts read naturally in English ("1 administrator without two-factor authentication", "3 addons have updates", "1 entry") instead of "administrator(s)", in the card, the integration's results and the notifications ("1 new configuration error"). In Polish the number agrees with the noun where it follows it ("po 1 nieudanej próbie logowania", "Przeskanowano 3 pliki YAML", "przez 1 dzień"). The incomplete YAML secret scan says "the scan limit was reached" instead of "limit reached: True".
- While Home Assistant is unreachable (for example during a restart) the card shows one calm notice, "No connection to Home Assistant. Results come back once the connection is restored." ("Brak połączenia z Home Assistant. Wyniki wrócą po ponownym połączeniu."), instead of "Audit failed", an empty "not run yet" line and a user identity error under Audit reports, which now says that saving comes back once Home Assistant is connected again. As before, results are not kept while the connection is lost; after it comes back the card reads the latest audit again.
- Right after a Home Assistant restart, before the integration's automatic checks finish their first run, the Overview no longer says the small cards and sensors show "0 failed, 0 warnings, 0 not checked". It says "The automatic checks' result appears once their first run finishes." ("Wynik kontroli automatycznych pojawi się po zakończeniu ich pierwszego przebiegu." in Polish), and the counts appear once that result arrives.
- Removed unused page-navigation code. The card's lists show every row on one page, as before.

## 6.2.5 (2026-12-08)

**Fixed**

- Reloading the integration after Home Assistant starts no longer logs an error when removing its startup listener.

## 6.2.4 (2026-12-08)

**Fixed**

- Cards read the integration's shared audit result on automatic refresh; a manual refresh runs a new audit. The integration runs an audit at startup and refreshes its result every 12 hours.
- Fixed card header framing.
- Successful manual audits update optional Repairs. Incomplete checks retain existing issues until a complete audit can resolve them.

## 6.2.3 (2026-12-07)

**Fixed**

- Opening the card as an administrator no longer makes Home Assistant log an HTTP 405 error from the Supervisor. The MQTT check read the Mosquitto add-on settings with a GET on `/addons/<slug>/options`, which the Supervisor accepts only as POST; it now reads the same settings, read-only, from `/addons/<slug>/info`. The result of the check is unchanged; when the add-on cannot be read the check stays an informational note.
- With the official Mosquitto add-on, which has no anonymous option, the MQTT check now passes when no custom configuration is active (the add-on then accepts only Home Assistant users and its logins) instead of always reporting "not checked". With a custom configuration active it still asks you to check `allow_anonymous` yourself.

## 6.2.2 (2026-12-07)

**Changed**

- Nothing to migrate. A Dashboard (card-only) install from HACS keeps working and keeps getting updates; adding the integration is optional and needs no further steps.
- With both installed, the card loads from exactly one of them: the newer copy, and the integration's copy when both have the same version. The integration settles this at start-up and again whenever dashboard resources change, so removing, updating or downloading the Dashboard entry again in HACS needs no restart and no repair. A resource is switched in place (same entry), and only at the integration's own path, `/hacsfiles/ha-config-auditor/ha-config-auditor.js` or `/local/community/ha-config-auditor/ha-config-auditor.js`; copies at other paths are left as they are. The integration keeps remembering the resource it serves (taken over from 6.1.3 or older as before), so restarts and updates keep its ID.
- With YAML-managed resources nothing is edited; the integration adds the card as a frontend module only when the resources list no copy that can load, also after the Dashboard entry is removed while Home Assistant runs.
- Removing or disabling the integration hands the card back to the Dashboard entry if it is still installed, instead of removing the resource.
- The sidebar panel loads the same card module as the dashboards.
- Without the integration, the server-side checks are still listed as not available; their note now says neutrally that the Config Auditor integration runs them.

**Fixed**

- The button, tile and compact sizes render as soon as the dashboard shows them, also without the integration (Dashboard install) and for household members; before they could stay empty until the next state change. A tap opens the full card.

**Removed**

- The repair *Switch the Config Auditor resource*. An existing one is removed when Home Assistant starts. Repairs for audit findings (option *Report failed and warning checks in Settings → Repairs*) stay as they are.
- The migration notices in the card (card-only and double-load).
- The README migration steps, replaced by *Nothing to do when you update*.

## 6.2.1 (2026-12-07)

- Moving from the Dashboard install to the Integration has no downtime: the repair **Switch the Config Auditor resource** in Settings → Repairs points the existing HACS resource (`/hacsfiles/ha-config-auditor/…` or `/local/community/ha-config-auditor/…`) at the integration's copy in place, so cards never lose their module, and afterwards removing the Dashboard entry in HACS deletes only its files. Nothing changes until you submit the repair. Copies at other paths and YAML-managed resources are left to the administrator, an outdated `?v=` on the integration's resource is updated at start-up, and removing the integration also removes its resource.
- The migration notice for administrators replaces the HACS transition banner: with the integration installed and a copy of the card still loading from outside it, it names that copy and points to the repair in Settings → Repairs. Without the integration, a separate notice says that HACS installed only the card, that the card keeps working, and links to the README migration steps. Each notice is in English or Polish, has a × in its corner and is closed separately, remembered in that browser. Household members (non-admin users) see neither.
- With the integration, manual reports of administrators are kept in Home Assistant per account and card `storage_key` (at most 20, validated, private storage), so they are no longer tied to one browser. Reports already saved in the browser are imported once on the first open of the card; the browser copy is kept, a repeated import adds nothing, and the card falls back to the browser copy when the integration is unavailable.
- New card sizes: `variant: button`, `tile` and `compact` show the error, warning and not-checked counts from the audit entities, also to household members, with a Run audit action for administrators; a tap opens the full auditor in a dialog that shows the title once. Without `variant` the card looks exactly as in 6.2.0. The card editor uses Home Assistant's form fields.
- The sidebar panel on a phone, or with the sidebar hidden, uses Home Assistant's toolbar with the menu button and the title.
- The README explains how to migrate from the Dashboard install with no downtime, or through HACS only with a short break until the integration is added; card settings and saved reports carry over.

## 6.2.0 (2026-12-05)

- New entities for automations and dashboards: error, warning and not-checked counts, the time of the last audit, a problem binary sensor and a Run audit button. They are grouped under a Config Auditor device, named in English or Polish, and have the same entity IDs in every language (for example `button.config_auditor_run_audit`). They show counts only, never findings.
- The Run audit button works for administrators and from automations and scripts. A non-administrator gets an error and no audit runs.
- The background audit after Home Assistant starts and every 12 hours now always runs, so the entities have values right after installation. The Repairs option only decides whether issues are created.
- Compact card option (`compact: true`): the five result counters and a Run audit button. `default_tab` chooses the first tab.
- The integration remembers the dashboard resource it created, also across restarts, and updates only that resource on upgrade. The resource created by 6.1.3 or older is taken over automatically. A resource you changed later, or a card copy installed from HACS, is left alone.
- On phones and in the compact card the result counters wrap into rows instead of splitting words and numbers; unavailable inventory counts show a dash.
- The HACS transition notice is no longer shown once the integration is installed.

## 6.1.3 (2026-12-04)

- Use the 6.1.3 version in the integration's card and resource URLs. 6.1.2 still served its card under the 6.1.1 address, so a browser could keep the older cached card after the update.
- The HACS transition notice now dates the transition period from 6.1.2 (4 December 2026), so this update does not restart it.
- On phones, a finding with both a severity and a Server-verified badge kept its title one letter wide. Badges now move below the title, and badge and integration status labels no longer break mid-word.
- The automatic re-audit every five minutes no longer replaces the results with a spinner. The results stay on screen while the audit runs, the Refresh button shows Refreshing…, and nothing on the page moves when the results are unchanged.
- The card appears only once in the card picker even if its script is loaded twice.

## 6.1.2 (2026-12-04)

- Notify administrators in English or Polish about the planned HACS Dashboard to Integration transition; retain the existing card and resource.

## 6.1.1 (2026-10-30)

- Report the YAML secret scan as incomplete when a file could be read only in part, changed while it was read, is not valid UTF-8, or is a FIFO, device or linked directory. 6.1.0 could count such a file as scanned and the audit as complete; a FIFO could block the scan.
- Treat add-on update status as confirmed only when the Supervisor reports a boolean. Missing or malformed status appears as Not checked in Overview and Findings, never as "All addons up to date", and the Add-ons table shows an update arrow only for a confirmed update.
- Keep the complete card and integration bundles identical.

## 6.1.0 (2026-10-14)

- Show incomplete or malformed HA OS update metadata in a separate neutral Not checked summary counter and visible Overview rows, without increasing Passed or double-counting Info.
- Add manually saved local audit reports, stable-check comparison and reviewed JSON/CSV/TXT export. Missing checks remain unknown rather than resolved.
- Summarize resolved, new and not checked changes between the two selected reports; preserve readable labels and result colors in light and dark themes.
- Retain at most 20 redacted reports from the last 30 days per account and card namespace; confirm only matching sources after reload and require confirmation before clearing reports.
- Read an existing HA instance identity without creating, migrating or repairing storage; recheck administrator authority and loaded state after asynchronous reads.
- Add native export dialogs with explicit Included/Excluded scope, filename and format review, exact frozen previews and private aggregate counts off by default.
- Preserve every inventory field in narrow cards, 44px navigation, Polish/English result labels and editor focus, selection and unknown configuration fields.
- Keep the complete card and integration bundles identical.

## 6.0.2 (2026-10-11)

- Translate tabs, loading, summaries, findings, severities, tips and unavailable/empty states into Polish from the Home Assistant profile language.
- Apply live EN/PL changes immediately, retaining the active tab, focused tab button, cached audit evidence and counters without repeating an audit.
- Match Polish introductory tab references to Wyniki/Wskazówki and translate the integration entry count on Network.
- Preserve raw host, network, interface and inventory names when they match translated UI labels.
- Keep card and integration frontend bundles identical.

## 6.0.1 (2026-10-07)

- Distinguish unavailable integration inventories from measured empty lists in Overview, Integrations and Network; display config-flow source without guessing Core/HACS origin.
- Describe configured URL schemes and a loaded Cloud component without claiming tested TLS, active remote access or a default internal URL; preserve unknown adapter state and zero signal.
- Count only explicitly typed long-lived tokens in current-account metadata from the supported API, exclude login sessions, and show unavailable checks explicitly without storing metadata.

- Keep completed findings visible and keyboard focus intact when the Home Assistant language changes; configuration edits and programmatic tab changes also retain visible results.
- Add a visible Refresh action to the card and sidebar panel so unavailable checks can be retried without navigation.
- Stop pending card reads after the card is detached; reconnecting starts a fresh audit.
- Reject server audit commands when the integration is unloaded, and discard pending replies after unload or administrator permission loss.
- Describe narrowly bounded public proxy addresses accurately instead of calling them private.
- Remove only the integration-owned YAML fallback module during unload and register it again on setup, preserving foreign modules.
- Validate against Home Assistant 2025.2.0, 2026.9.4 and 2026.10.0b2.

- Translate first-run guidance and optional support labels during ordinary Polish/English locale updates; preserve dismissal choices and existing audit results.

- Correct first-run wording to describe the available controls and manual reference review.

- Remove cached audit data immediately when administrator authority or account identity changes.
- Stop further audit reads and discard late results from the previous authority, including pending scans.
- Require confirmed administrator permission before scanning; show the permission message in the current Home Assistant language (Polish/English).
- Preserve an active scan across ordinary same-account Home Assistant updates and begin a fresh scan when administrator permission returns.

- Keep the selected tab announced to assistive technology in sync with visible content immediately after navigation.
- Show unavailable user inventory as N/A instead of zero when permissions, malformed responses or connection failures prevent reading it; retain measured empty and populated counts.

- Allow wide add-on tables to scroll within narrow cards so all metadata columns remain accessible.
- Read installed add-ons from the Supervisor inventory without requiring an absent installed flag; show unavailable inventory and missing protection, auto-update, host-network and port metadata explicitly.
- Security: incomplete YAML scans and browser heuristics no longer report a verified PASS; HTTPS configured in a URL is not presented as a tested endpoint.
- Security: failed audit exception details are redacted from logs.
- UI: support prompts are optional and visible only to administrators; current light and dark screenshots reflect the corrected findings.
- Tests: Home Assistant runtime coverage includes the minimum supported version and current/beta Core.

## 6.0.0 (2026-09-24)

- New: **Config Auditor integration** (`custom_components/ha_config_auditor`). It verifies on the server what a browser card cannot read: enabled login providers (`legacy_api_password`, `trusted_networks` with or without login bypass), administrators without two-factor authentication, HTTPS, `trusted_proxies`, IP ban after failed logins, and plain-text secrets in YAML files (reported as file, line and key only; values are never returned).
- New: admin-only **Config Auditor** sidebar panel and automatic dashboard registration of the card (a Lovelace resource in storage mode; skipped when the card is already loaded from a HACS Dashboard install). Both can be controlled in the integration options.
- New: optional **Repairs** issues for failed and warning checks, refreshed after start-up and every 12 hours, removed once a check passes.
- Fix: the card no longer reports browser-side guesses as results. Removed checks that could never be true or false in a browser (`config/core/info`, `config/ip_ban`, `hass.config.auth_providers`, `hass.config.login_attempts_threshold` — the last one always produced a false warning). Without the integration the card says these checks are unavailable.
- Fix: integrations are listed again (`config_entries/get`; the previous `config_entries/list` command does not exist).
- Server-verified findings carry a **Server-verified** badge; checks that could not run are shown as *not checked*.
- Minimum Home Assistant version for the integration: 2025.2.0. The Dashboard plugin install keeps working.
- New banner and brand icons (the old banner still said "Security Check").

## 5.0.6 (2026-08-28)

- Isolation: Bento CSS is component-local and cannot be captured from `window.HAToolsBentoCSS` by load order.
- Isolation: persistence is now card-local, removing `window._haToolsPersistence` load-order coupling while retaining existing localStorage keys.
- Security: remove the suite-wide DOM/shadow-root injector; intro and support UI now render only inside this card.
- Security: normalize non-string values before inherited escaping and escape audit/network data at final HTML sinks.
- Test: add foreign-card isolation, no-document-observer, persisted dismiss, editor and hostile-array runtime checks.

## 5.0.5 (2026-07-18)

- Fix (UI): the small accent dot before section titles no longer detaches from the title text (it was pushed to the opposite edge by the header's flex space-between); it is now pinned next to the title.

# Changelog — Config Auditor

## [5.0.2] - 2026-06-15

- Theme: dark/light now follows the active Home Assistant theme (luminance of --card-background-color) instead of OS prefers-color-scheme.


## [5.0.1] - 2026-06-15

- Theme: dark/light now follows the active Home Assistant theme (luminance of --card-background-color) instead of OS prefers-color-scheme.


## [4.1.3] - 2026-05-12

### Fixed
- Removed Google Fonts CDN @import (1 occurrence(s)); now uses system font stack with Inter as the preferred locally-installed face.
- Normalized bare `font-family: "Inter", sans-serif` declarations to a complete cross-platform system stack.
- Privacy section in README: claim now matches behaviour (no CDN dependencies).

All notable changes to **Config Auditor** are documented here.

## [4.0.0] - 2026-05-10

### Major
- **Split from `MacSiem/ha-tools` monorepo** into a dedicated standalone HACS plugin.
- Bundled Bento Design System CSS inline — no shared dependency required.
- Inlined `_haToolsEsc` XSS sanitizer.
- Persistence keys migrated to per-tool namespace `ha-config-auditor-…` (clean break — old data under `ha-tools-…` is **not** migrated automatically).
- Donation/support footer added to the panel.
- Cross-tool discovery banner removed; each tool stands on its own.

### Compatibility

- Home Assistant ≥ 2024.1.0
