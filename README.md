# Breville+ Cooking for Home Assistant

[![HACS Default](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://hacs.xyz)
[![GitHub release](https://img.shields.io/github/v/release/kedube/ha-breville-cooking)](https://github.com/kedube/ha-breville-cooking/releases)
[![CI](https://github.com/kedube/ha-breville-cooking/actions/workflows/ci.yml/badge.svg)](https://github.com/kedube/ha-breville-cooking/actions/workflows/ci.yml)
![Home Assistant 2026.2+](https://img.shields.io/badge/Home%20Assistant-2026.2%2B-41BDF5.svg)
[![License](https://img.shields.io/github/license/kedube/ha-breville-cooking)](LICENSE)

<p align="center"><img src="docs/images/joule-device.png" width="640" alt="A Joule's device page in Home Assistant during a cook: the Cook switch is on, the cook time and target temperature can be changed, and the sensors show it cooking at 56.9 °C with 78 minutes left"></p>

Control your Breville+ Cooking appliances from Home Assistant: start and stop
cooks, change the temperature and timer, and get notified when the water is
ready or the food is done. A sidebar panel draws each appliance as it is, with
every control and a set of presets. It uses the same Breville cloud as the
Breville+ Cooking app.

This integration is unofficial, and isn't affiliated with or endorsed by
Breville.

[Appliances](#supported-appliances) · [Installation](#installation) ·
[Setup](#setup) · [Sidebar panel](#sidebar-panel) · [Entities](#entities) ·
[Actions](#actions) ·
[Examples](#examples) · [Safety](#safety) ·
[Limitations](#known-limitations) · [Testing](#testing-an-appliance) ·
[Troubleshooting](#troubleshooting) · [Development](#development)

## Supported appliances

| Appliance | Model | Status |
|---|---|---|
| ChefSteps Joule Sous Vide | CSJ100 | Tested on a real appliance |
| Joule Turbo Sous Vide | BSV600 | Tested on a real appliance |
| Joule Oven Air Fryer Pro | BOV950 | Tested on a real oven: all 15 modes start, and bake, air fry and broil were run to the end, with Continue after preheating and Keep warm. Cooks started on the oven itself show up and can be stopped |

Sage-branded appliances, sold in the UK, Europe and the UAE, are supported the
same way, but nobody has tried a Sage account yet. If you have one, please
[help test it](#testing-an-appliance).

Other appliances on the account are ignored. For espresso machines, use the
[Sage Coffee](https://github.com/simonjgreen/sageha) integration instead. It's
in the HACS default store; check its README for the models it supports.

## Requirements

- Home Assistant 2026.2 or newer.
- The account you use in the Breville+ Cooking app, or in Sage's version of
  it. Accounts with multi-factor authentication aren't supported.
- The appliance set up in the app and connected to Wi-Fi. A Joule set to
  "Bluetooth only" can't be reached. To use a CSJ100 Joule over Bluetooth,
  see the [ChefSteps Joule Sous Vide](https://github.com/acato/ha-joule)
  integration.

## Installation

### HACS (recommended)

1. In Home Assistant, open **HACS**.
2. Search for **Breville+ Cooking**, open it and select **Download**.
3. Restart Home Assistant.
4. [Add the integration](#setup).

Or use this button to open Breville+ Cooking in HACS on your Home Assistant:

[![Open your Home Assistant instance and open this repository inside HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=kedube&repository=ha-breville-cooking&category=integration)

### Updating

HACS offers each new release as an update and shows its release notes.
[CHANGELOG.md](CHANGELOG.md) lists the changes in every release.
Install the update and restart Home Assistant.

### Manual installation

1. Download `breville_cooking.zip` from the
   [latest release](https://github.com/kedube/ha-breville-cooking/releases/latest).
2. Unzip it into a `breville_cooking` folder inside the `custom_components`
   folder of your Home Assistant configuration directory, creating the folders
   if needed.
3. Restart Home Assistant.

Manual installs don't get update notifications. Repeat these steps to update.

### Removing

1. Go to **Settings → Devices & services → Breville+ Cooking**, then ⋮ →
   **Delete**.
2. In HACS, open **Breville+ Cooking** and choose ⋮ → **Remove**. If you
   installed it manually, delete its `custom_components/breville_cooking`
   folder instead.
3. Restart Home Assistant.

This doesn't change anything on your Breville+ account or appliances.

## Setup

[![Start setting up Breville+ Cooking](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=breville_cooking)

Or go to **Settings → Devices & services → Add integration** and choose
**Breville+ Cooking**. Log in with your email and password, and choose your
brand: Sage in the UK, Europe and the UAE, and Breville elsewhere. Each
supported appliance on the account becomes a device, named as in the app.

Your password is only sent to Breville. Home Assistant keeps a login session,
not the password, and asks you to log in again if the session expires. To add
another account, add the integration again.

### Options

**Allow control of untested appliances** is off at first. Every appliance
supported today has been tested, so for now it changes nothing. It's for models
added before anyone has tried them: until you turn it on, Home Assistant only
shows such a model's status and can stop a cook, not start or change one.

**Show in the sidebar** is on at first. It adds the
[sidebar panel](#sidebar-panel) for everyone who uses Home Assistant. Turn it
off to hide this account's appliances from the panel; the panel leaves the
sidebar once no account shows it.

## Sidebar panel

**Breville+** in the sidebar (**Sage** when every account is a Sage one) shows
each appliance as a drawing of the real thing, with what it's doing:

<p align="center"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/panel-overview-dark.png">
  <img src="docs/images/panel-overview-light.png" width="800" alt="The Breville+ panel open from Home Assistant's sidebar, showing the Kitchen: the oven baking croissants at 175 degrees with 26 minutes left, its window glowing and its display lit, and the Joule cooking a bagged steak in its water bath at 56 degrees with 1 hour 27 minutes left">
</picture></p>

- **Overview:** a card for each appliance, grouped by area, with its status,
  the oven's display, and the temperature and time left. With only one
  appliance, the panel opens straight to it.
- **Drawings:** drawn from measurements of Breville's own photos. The Joule
  is clipped in a clear container of water, which circulates while it cooks,
  steams as it warms, and holds the bag of food once it's in. The oven shows
  its display as the real one does, the rack at the mode's position with the
  mode's accessory, the food while it cooks, the elements glowing as the mode
  uses them, and the fan turning. Its finish, brushed or black stainless, comes
  from the appliance.
- **Full view:** everything the entities offer: Start, Stop and Continue, the
  settings for the next cook, a chart of the cook's temperature against its
  target, and the appliance's details.
- **Presets:** built-in sous vide and oven presets fill in the settings; Start
  starts the cook. Administrators can save the current settings as a preset,
  and rename, update or delete saved ones. Saved presets are shared with
  everyone.
- **Screen readers:** every drawing is described in words, changes such as
  "ready for food" and "done" are announced, and everything works from the
  keyboard.

<p align="center"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/panel-oven-dark.png">
  <img src="docs/images/panel-oven-light.png" width="800" alt="The oven's full view: the drawing of the oven baking, with its time left; the oven's temperature, mode, door and a Stop button; and the settings for the next cook, locked while this one runs">
</picture></p>

<p align="center"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/panel-joule-dark.png">
  <img src="docs/images/panel-joule-light.png" width="800" alt="The Joule's full view: the drawing of the Joule in its water bath, the last of the built-in presets with a button to save the current settings as one, and a chart of the water heating to 56 degrees and holding there since the food went in">
</picture></p>

Anyone who can use Home Assistant can use the panel, as they can the
appliance's entities, and the same rules apply: a running oven cook can't be
changed, and Stop always works.

The built-in presets follow published guidance: USDA FSIS, the FDA Food Code
and Douglas Baldwin's sous vide tables. Their times assume pieces about 1 in
(25 mm) thick; thicker ones need longer. Sous vide cooks some foods below the
USDA's minimum temperatures and holds them there long enough instead, and not
every preset pasteurizes: the steak presets don't, and the salmon, white fish
and shrimp presets need seafood that's safe to eat raw. Presets are a starting
point. Follow a trusted cooking guide, especially when cooking for anyone who
is pregnant, very young, older or has a weakened immune system.

## Languages

The integration's screens, entity names and messages, and the sidebar panel,
follow your Home Assistant language. They're available in English, German,
French, Dutch, Spanish, Simplified Chinese, Italian, Polish and Swedish. Oven
modes use the Breville+ app's names where those are accurate. The printing in
the panel's drawings, such as the oven's display, stays as it is on the
appliance. If you're a native speaker and something reads wrong, please edit
`custom_components/breville_cooking/translations/<language>.json` (or, for the
sidebar panel, `frontend/src/i18n/<language>.json`) and open a pull request.

## Entities

Every appliance has:

| Entity | Type | What it does |
|---|---|---|
| Status | Sensor | What the appliance is doing: Idle, Preheating, Ready for food, Cooking, Done, Keeping warm, Press the button on the appliance, Error, Updating or Offline. |
| Temperature | Sensor | The water or oven temperature. Unknown while the oven is idle, since it stops updating it. |
| Time remaining | Sensor | Time left on the timer. Unknown for a cook without a timer, which holds its temperature until stopped. |
| Cook end | Sensor | When the timer will finish. |
| Cooking | Binary sensor | On from the start of a cook to its end, including preheating and waiting for the food. |
| Problem | Binary sensor | On while the appliance reports an error. An error during a cook leaves the cook open, and **Cook** on, until you stop it. |
| Error | Sensor (diagnostic) | The error, such as Low water level or Tipped over. |
| Preheat | Sensor | How far preheating has got, in percent, from the temperature, as the Breville+ app works it out. An oven also ends preheating after 5 minutes, so once Home Assistant has seen it start, its Preheat counts that time too. It never goes back during a preheat. 0% with no cook running, and 100% from the end of preheating until the cook ends. Unknown during a cook Home Assistant didn't see preheat, such as a broil or one already under way when Home Assistant started. |
| Target temperature | Number | The temperature for the next cook, or of the running one. |
| Cook time | Number | The timer in minutes, for the next cook or the running one. For sous vide, 0 holds the temperature until you stop it. While an oven preheats it's unknown, because the oven only reports its timer once preheating is done. |
| Cook | Switch | Turn on to start a cook with these settings, and off to stop it. |
| Continue | Button | Tells the appliance the food is in, which starts the timer, or that it's out. Available only while the appliance is waiting for this. |
| Start timer automatically | Switch (configuration) | Starts the timer as soon as the temperature is reached, instead of waiting for **Continue**. On at first for the oven, as in the app. For a Joule, Home Assistant sends the app's request to arm the timer once the cook has started. If the Joule still waits for the food, Home Assistant presses **Continue** for it a few seconds after it reaches temperature. |

The oven also has:

| Entity | Type | What it does |
|---|---|---|
| Mode | Select | Bake, Air fry, Roast, Broil, Pizza and 10 other modes. Choosing one resets the other settings to that mode's defaults. |
| Convection | Select | The fan: Off, On or Super, as the mode allows. |
| Level | Select | Broil intensity (Low, Medium or High) or slow-cook level (Low or High). These modes use it instead of Target temperature. |
| Keep warm | Switch (configuration) | Keeps the food warm when the cook finishes. |
| Frozen food | Switch (configuration) | Cooks from frozen, for the modes that offer it: Pizza, Cookies and Reheat. Choosing a mode sets it to that mode's default. |
| Door | Binary sensor | Whether the door is open. |
| Active mode | Sensor | The mode of the running cook, including cooks started on the oven. |

Settings for the next cook are kept in Home Assistant, survive restarts, and
go to the appliance only when a cook starts. Changing settings in the
Breville+ app doesn't change them here.
While a cook runs, **Target temperature** and **Cook time** show the running
cook. On a Joule Turbo, changing them changes it, until the timer has run out.
A Joule's running cook can't be changed, as in the app. It shows a new target,
but it keeps heating to the old one, so its **Cook time** shows the cook's
length, and its settings can only be changed while it's idle. On the oven, **Mode**,
**Convection** and **Level** show it too, even for a cook started on the oven
itself. As in the app, a running oven cook can't be changed: its **Cook time** shows the cook's length, and all
of its settings can only be changed while it's idle. Like the app, the
integration keeps to each model's temperature and time limits. A cook whose
settings don't fit them isn't started. Instead, you get an error that gives the
limits. For example, the oven's longest cook gets shorter as the temperature
goes up, so a 6-hour bake at 165 °C has to be shortened before it can run at
220 °C.

### A sous vide cook, step by step

1. Set **Target temperature** and **Cook time**, then turn on **Cook**.
   Status changes to Preheating.
2. At temperature, Status changes to Ready for food. Put the food in and press
   **Continue** to start the timer. With **Start timer automatically** on, the
   timer starts without waiting for **Continue**.
3. While the food cooks, **Time remaining** counts down and **Cook end** shows
   when it will finish.
4. When the timer ends, Status changes to Done. Take the food out and press
   **Continue**, or turn off **Cook**.

After a remote start, the oven waits for you to press Start on its panel, just
as it does when you start a cook from the Breville+ app. Until then, Status
shows Press the button on the appliance.

If the oven's timer doesn't start by itself, press **Continue** once Status
shows Ready for food. Pressing Start on the oven at that point cancels the
cook.

The oven decides for itself when preheating is done: when its sensor is
within 15 °C (27 °F) of the temperature it holds it at, or after 5 minutes,
whichever comes first. From a cold start that's usually the 5 minutes, so
Status can show Ready for food while Temperature still reads low. The
Breville+ app counts preheating as done at the same moment. **Preheat** counts
the 5 minutes too, so it nears 100% as preheating ends, unless Home Assistant
started partway through; then it goes by the temperature alone. In an oven
that's still warm from a broil, the sensor can cool before it heats; Preheat
holds rather than going back.

When the oven's timer runs out, the oven turns itself off. Status changes to
Done and **Cooking** turns off, but the cook stays open on the oven, so
**Cook** stays on. Turn off **Cook** to close it. The app's "a bit more" and
"keep warm" choices at this point aren't available here.

With **Keep warm** on, the oven keeps the food warm for an hour once the timer
runs out, at 160 °F (70 °C). Status shows Keeping warm, **Active mode**
keep_warm, and **Time remaining** counts down the hour; **Mode** and **Cook
time** still show the cook's. When the hour is up, the oven turns off and
Status changes to Done, the same as at the end of a cook. Turn off **Cook** to
stop keeping warm sooner.

While it cooks, the oven's Temperature reads lower than its target. The oven
holds its own sensor below the setpoint: about 320 °F (160 °C) for a 350 °F
bake. Keeping warm at 160 °F, once it had cooled from the cook, it settled at
about 125–136 °F (52–58 °C).

## Actions

### Start cook (`breville_cooking.start_cook`)

Starts a cook with the settings you give, without changing the appliance's
entities. Target the appliance's **Cook** switch.

| Field | Description |
|---|---|
| `temperature` | Target temperature, in your Home Assistant unit. |
| `duration` | Cook time, such as `"01:30:00"`. For sous vide, leave it out to hold the temperature until you stop it. |
| `mode` | Oven only: the mode, such as `bake`, `air_fry`, `roast` or `broil`. |
| `convection` | Oven only: `off`, `on` or `super`. |
| `level` | Oven only: `low`, `medium` or `high` for broil modes, and `low` or `high` for slow cook. |
| `auto_start_timer` | Start the timer once the temperature is reached. |
| `keep_warm` | Oven only: keep the food warm when the cook finishes. |

Fields you leave out come from the appliance's entities. If you set `mode`,
they come from that mode's defaults instead, apart from `auto_start_timer` and
`keep_warm`. A temperature or cook time outside the appliance's or mode's
limits is refused with an error that gives the limits, and so is a temperature
for a mode that cooks at a level (broil and slow cook). The oven takes whole
degrees, so its temperature is rounded first. As in the app, there's one cook
at a time: while a cook is running, or one just started hasn't shown up yet,
the action is refused until you stop it.

```yaml
action: breville_cooking.start_cook
target:
  entity_id: switch.joule_cook
data:
  temperature: 57
  duration: "01:30:00"
```

The standard actions work too. For example, `switch.turn_on` on **Cook**
starts a cook with the entities' settings, `switch.turn_off` stops it, and
`button.press` presses **Continue**. While a cook is running, `switch.turn_on`
does nothing, so an automation that runs twice doesn't replace it.

## Examples

These examples assume an appliance named Joule. Your entity IDs follow the
appliance's name in the Breville+ app.

Get a notification when the water is ready for the food:

```yaml
alias: Joule ready for food
triggers:
  - trigger: state
    entity_id: sensor.joule_status
    to: ready
actions:
  - action: notify.notify
    data:
      message: The water is at temperature. Add the food and press Continue.
```

Get a notification 10 minutes before the cook ends:

```yaml
alias: Joule almost done
triggers:
  - trigger: time
    at:
      entity_id: sensor.joule_cook_end
      offset: "-00:10:00"
actions:
  - action: notify.notify
    data:
      message: Ten minutes to go.
```

Heat the water before you get home, and hold it at temperature:

```yaml
alias: Preheat the Joule
triggers:
  - trigger: time
    at: "17:30:00"
actions:
  - action: breville_cooking.start_cook
    target:
      entity_id: switch.joule_cook
    data:
      temperature: 57
```

## Safety

Cooks start remotely, with nobody nearby. Only start a sous vide when it's in
water, and an oven only when there's nothing inside that shouldn't be heated.
For a delayed start, don't leave raw food sitting in unheated water.
UL-certified Joules (North America) wait for a press of their top button
before cooks above 85 °C, and the Joule Oven waits for a press of Start before
it heats.

## Data updates

Home Assistant keeps one connection open to Breville's cloud, which pushes
changes as they happen, usually within a second or two. If the connection
drops, it reconnects by itself: first after 5 seconds, then less often, up to
5 minutes apart. Entities are unavailable while it's disconnected.

It also checks the account's list of appliances every 30 minutes. New
appliances appear by themselves. Ones that have left the account become
unavailable, and you can then delete them from their device page.

## Known limitations

- A running oven cook's temperature and time can't be changed. The Breville+
  app can't change them either.
- Nobody has tried a Sage account yet.
- Accounts with multi-factor authentication can't log in.
- The BSV600's Turbo mode isn't offered.
- The oven's Toast, Bagel and Crispy reheat modes can't be started from Home
  Assistant, though **Active mode** shows them. Neither can Crispier air fry
  and Convection broil. The Breville+ app's code has them, but the app doesn't
  offer them, and sent from the cloud, either one made the oven go back to
  idle when Start was pressed.
- The BOV970 and BOV870 ovens aren't supported. The Breville+ app itself has
  no controls for them yet.
- Appliances added to the account can take up to 30 minutes to appear.
- There's no local control. Breville can change its cloud at any time, which
  could break this integration. For Bluetooth control of a CSJ100 Joule, see
  [ChefSteps Joule Sous Vide](https://github.com/acato/ha-joule).

## Testing an appliance

If you have a Sage account, you can help get it supported. A report from a
Joule Turbo helps too, by confirming the details in [docs/api.md](docs/api.md):

1. Set up the integration, and check that Status, Temperature and the timer
   match the appliance.
2. Try a short cook. Stay near the appliance, and only start a sous vide when
   it's in water. Start it with **Cook**, change **Target temperature** and
   **Cook time** (on a sous vide; an oven cook can't be changed), press
   **Continue** when asked, then turn **Cook** off.
3. Straight away, download the [diagnostics](#troubleshooting) and attach
   them to an
   [appliance report](https://github.com/kedube/ha-breville-cooking/issues/new?template=appliance_report.yml),
   whether it all worked or not.

## Troubleshooting

- **Entities are unavailable:** Home Assistant can't reach Breville's cloud,
  and keeps trying. If Status shows Offline instead, the appliance itself is
  off or disconnected; check it in the Breville+ app.
- **Asked to log in again:** the Breville session expired. Follow the prompt
  in **Settings → Devices & services** and enter your password.
- **A new appliance is missing:** it appears within 30 minutes. To add it
  straight away, go to **Settings → Devices & services → Breville+ Cooking**,
  then ⋮ → **Reload**.
- **A removed appliance is still listed:** once it's gone from your account,
  open its device page and delete it.
- **Anything else:** on the same page, choose **Enable debug logging**,
  reproduce the problem, then choose **Disable debug logging** to download the
  log.

When you report a problem or want support for a new model or firmware, attach
the integration's diagnostics: go to **Settings → Devices & services →
Breville+ Cooking**, then ⋮ → **Download diagnostics**. The file contains each
appliance's raw state and its last 50 messages from Breville's cloud, plus
Home Assistant's last 20 requests to the cloud. It also has the entry's state,
so you can download it when setup fails, and whether the cloud answers the
connection's pings (`websocket_answers_pings`). Only then does the integration
notice a connection that drops without closing. Your email, name and account
IDs, login tokens, appliance names, serial numbers and network addresses are
removed wherever they appear. Look the file over before posting it publicly.

## Development

```sh
python3 -m pip install -r requirements_test.txt
python3 -m pytest
python3 -m pip install ruff==0.15.17 && python3 -m ruff check .
```

The sidebar panel is in `frontend/` (Lit and TypeScript, built with esbuild),
and needs Node.js 22 or newer:

```sh
cd frontend
npm ci
npm run check      # typecheck, tests, and build the bundle
npm run axe        # accessibility checks, in Chrome
npm run keyboard   # a keyboard-only run of the full view, in Chrome
npm run demo       # the panel and every drawing, to open in a browser
```

The integration serves the built bundle from
`custom_components/breville_cooking/frontend/`, which is committed, so rebuild
it with every change to the panel. The panel's tests share
`tests/fixtures/panel/` with the Python tests, which write those fixtures from
the real integration: run `UPDATE_PANEL_FIXTURES=1 python3 -m pytest
tests/test_panel_fixtures.py` after changing what the panel is sent.

CI runs these, plus Home Assistant's hassfest and the HACS checks, on every
pull request and push to `main`.

### Releasing

Describe each change under **Unreleased** in [CHANGELOG.md](CHANGELOG.md) as
you make it: what users see, not how it's done.

Releases are made by hand: on GitHub, open **Actions → Release → Run
workflow**, choose the version bump, and run it on `main`. Or from a terminal:
`gh workflow run release.yml -f bump=minor` (or `bump=major`). After CI passes,
the workflow:

1. Raises the version in `manifest.json`. **minor**, the default, adds 0.01
   (0.13 → 0.14, …, 0.99 → 1.00). **major** goes to the next whole version
   (0.13 → 1.00, 1.05 → 2.00).
2. Makes the changelog's Unreleased section that version's, dated today, with
   a new empty Unreleased section above it. If nothing was written under
   Unreleased, the section lists the commits since the last release instead.
3. Commits both to `main` and tags the commit with the bare version (`0.01`,
   no `v`).
4. Publishes a GitHub release with `breville_cooking.zip`, which HACS offers as
   an update. Its notes are the version's changelog section as Highlights,
   then the commits since the last release.

To preview the next version, run `python3 scripts/bump_version.py`, with
`--bump major` for a major release. Both changelog steps are in
`scripts/changelog.py` (`rotate` and `notes`).

### Probe script

`scripts/breville_probe.py` talks to the Breville cloud directly, without Home
Assistant, and logs every request and websocket message (redacted) to
`probe-output/`. It was used to verify the protocol on a Joule. Add
`--brand sage` before the command for a Sage account.

```sh
python3 scripts/breville_probe.py login
python3 scripts/breville_probe.py watch --seconds 600
python3 scripts/breville_probe.py start --temp 55 --minutes 30 --confirm-water
```

`watch` pings the cloud once it has subscribed. When it finishes, it reports
whether a `pong` came back.

The protocol was recovered from the Breville+ Cooking Android app (1.96.0).
[docs/api.md](docs/api.md) documents the cloud API, and marks which parts were
verified on a Joule.

## Thanks

Thanks to [CityDweller](https://github.com/CityDweller) for testing and
debugging the Joule Oven Air Fryer Pro support on a real oven, one release
after another ([#1](https://github.com/kedube/ha-breville-cooking/issues/1)).
CityDweller's careful notes and diagnostics from every step tracked down the
oven's cook timer, Continue after preheating, the end of a cook, keep warm and
when preheating ends, tried every mode (finding two the oven won't start from
the cloud) and cooks started on the oven itself, caught the oven's serial
number leaking into diagnostics, and showed that a running oven cook can't be
changed. The oven is marked as tested because of that work.

Thanks to [mlamb01](https://github.com/mlamb01) for reporting that Time
remaining stood still on a Joule Turbo, and for the diagnostics that showed why
([#2](https://github.com/kedube/ha-breville-cooking/issues/2)). Those
diagnostics were the first look at what a real Turbo sends. They confirmed how
its timer works, caught a finished cook showing Ready for food, and verified
starting a cook, holding a temperature, Continue, changing the temperature and
stopping on the Turbo.

## Trademarks

Breville, Breville+ and their logos are trademarks of Breville. The icon and
logo in `custom_components/breville_cooking/brand/` are from the Breville+
Cooking app, and are used only to identify the appliances this integration
works with. Home Assistant shows them from version 2026.3.
