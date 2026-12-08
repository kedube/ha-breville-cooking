"""Integration setup, live updates and commands, with the cloud client mocked."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import timedelta
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.json import ExtendedJSONEncoder
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from homeassistant.core import State
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    mock_restore_cache_with_extra_data,
)

from custom_components.breville_cooking import async_remove_config_entry_device
from custom_components.breville_cooking.api import (
    BrevilleApiError,
    BrevilleAuthError,
    BrevilleError,
    BrevilleUnauthorized,
    BrevilleWebsocketRejected,
)
from custom_components.breville_cooking.appliance import MODEL_BSV600, MODELS, OVEN_MODES
from custom_components.breville_cooking.const import CONF_ALLOW_UNTESTED_CONTROL, DOMAIN
from custom_components.breville_cooking.diagnostics import (
    REDACTED,
    async_get_config_entry_diagnostics,
)

from .common import (
    APPLIANCES,
    JOULE,
    OVEN,
    OVEN_IDLE,
    PROFILE,
    FakeSocket,
    appliance_device,
    call,
    csj,
    flush,
    make_jwt,
    push,
    real_oven,
)

async def test_setup_creates_entities_for_supported_models(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket
) -> None:
    assert entry.state is ConfigEntryState.LOADED
    assert socket.subscribed == [(JOULE, "CSJ100"), (OVEN, "BOV950")]
    registry = er.async_get(hass)
    joule = {e.entity_id for e in er.async_entries_for_config_entry(registry, entry.entry_id) if e.unique_id.startswith(JOULE)}
    assert joule == {
        "sensor.countertop_status", "sensor.countertop_temperature", "sensor.countertop_preheat",
        "sensor.countertop_time_remaining",
        "sensor.countertop_cook_end", "sensor.countertop_error", "binary_sensor.countertop_cooking",
        "binary_sensor.countertop_problem", "number.countertop_target_temperature",
        "number.countertop_cook_time", "switch.countertop_cook",
        "switch.countertop_start_timer_automatically", "button.countertop_continue",
    }
    for entity_id in ("select.kitchen_oven_mode", "select.kitchen_oven_convection",
                      "binary_sensor.kitchen_oven_door", "sensor.kitchen_oven_active_mode",
                      "switch.kitchen_oven_keep_warm", "switch.kitchen_oven_frozen_food"):
        assert registry.async_get(entity_id), entity_id
    # Connected, but no state from the Joule yet.
    assert hass.states.get("sensor.countertop_status").state == "offline"
    assert hass.states.get("switch.countertop_cook").state == STATE_UNAVAILABLE

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_sage_account(
    hass: HomeAssistant, client_class: MagicMock, socket: FakeSocket
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="Salesforce|1",
        data={"email": "me@example.com", "brand": "sage", "id_token": make_jwt(), "refresh_token": "r"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await flush(hass)
    assert client_class.call_args.kwargs["endpoints"].app_channel == "sageJoule"
    assert appliance_device(hass, OVEN).manufacturer == "Sage"
    assert appliance_device(hass, JOULE).manufacturer == "ChefSteps"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_appliances_added_and_removed_later(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    coordinator = entry.runtime_data
    turbo = {"model": "BSV600", "serialNumber": "T600123", "name": "Turbo", "itemNumber": "BSV600BSS"}
    client.get_appliances.return_value = {
        "appliances": [APPLIANCES["appliances"][0], turbo], "ownedModels": [],
    }
    await coordinator.async_refresh()
    await flush(hass)

    # The new appliance appears without a reload.
    assert hass.states.get("sensor.turbo_status") is not None
    assert hass.states.get("switch.turbo_cook") is not None
    assert ("T600123", "BSV600") in socket.subscribed

    # The oven has left the account: unavailable, and its device can be deleted.
    assert hass.states.get("sensor.kitchen_oven_status").state == STATE_UNAVAILABLE
    joule = appliance_device(hass, JOULE)
    oven = appliance_device(hass, OVEN)
    assert await async_remove_config_entry_device(hass, entry, joule) is False
    assert await async_remove_config_entry_device(hass, entry, oven) is True
    assert OVEN not in coordinator.appliances and socket.unsubscribed == [OVEN]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_joule_cook_lifecycle(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    await push(hass, socket, csj("IDLE", 0, setPoint=None, cookId=None, bathTemp=21.2))
    assert hass.states.get("sensor.countertop_status").state == "idle"
    assert hass.states.get("sensor.countertop_temperature").state == "21.2"
    assert hass.states.get("switch.countertop_cook").state == STATE_OFF
    assert hass.states.get("button.countertop_continue").state == STATE_UNAVAILABLE

    # Idle: settings only, no cloud call.
    await call(hass, "number", "set_value", "number.countertop_target_temperature", value=55)
    await call(hass, "number", "set_value", "number.countertop_cook_time", value=45)
    client.csj_update_program.assert_not_awaited()

    await call(hass, "switch", "turn_on", "switch.countertop_cook")
    serial, model, firmware, steps = client.load_manual_recipe.await_args.args
    assert (serial, model, firmware) == (JOULE, "CSJ100", {"commFirmware": "52", "ctrlFirmware": "123"})
    assert steps[0]["holdingTemperature"] == 55.0
    assert steps[0]["phases"][0]["seconds"] == 2700
    assert client.load_manual_recipe.await_args.kwargs["locale"] == "en-US"

    await push(hass, socket, csj("ACTIVE", 2))
    assert hass.states.get("sensor.countertop_status").state == "ready"
    assert hass.states.get("switch.countertop_cook").state == STATE_ON
    await call(hass, "button", "press", "button.countertop_continue")
    client.finish_wait.assert_awaited_once_with(JOULE, "CSJ100", {})

    await push(hass, socket, csj("ACTIVE", 3, timeRemaining=240))
    assert hass.states.get("sensor.countertop_status").state == "cooking"
    assert float(hass.states.get("sensor.countertop_time_remaining").state) == 4
    # A running Joule cook can't be changed, so Cook time shows its length, as the oven's does.
    assert hass.states.get("number.countertop_cook_time").state == "5"
    assert hass.states.get("sensor.countertop_cook_end").state != "unknown"

    # Verified: a Joule takes a new setpoint, and reports it, but goes on heating to the old one.
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "number", "set_value", "number.countertop_target_temperature", value=57)
    assert err.value.translation_key == "stop_cook_first"
    client.csj_update_program.assert_not_awaited()

    await call(hass, "switch", "turn_off", "switch.countertop_cook")
    assert client.stop_recipe.await_args.args == (JOULE, "CSJ100")
    assert client.stop_recipe.await_args.kwargs["firmware"] == {"commFirmware": "52", "ctrlFirmware": "123"}

    await push(hass, socket, csj("ACTIVE", 5, errorState=2, eventReason=4))
    assert hass.states.get("binary_sensor.countertop_problem").state == STATE_ON
    assert hass.states.get("sensor.countertop_error").state == "tipped_over"

    await push(hass, socket, csj("OFFLINE", 0))
    assert hass.states.get("sensor.countertop_status").state == "offline"
    assert hass.states.get("number.countertop_target_temperature").state == STATE_UNAVAILABLE
    await hass.config_entries.async_unload(entry.entry_id)


OVEN_ROASTING = {
    "serialNumber": OVEN, "messageType": "changeReport", "version": 11,
    "data": {"reported": {"state": "active", "cookUUID": "c-9", "currentStep": 1,
                          "appliance": {"mode": 4},
                          "heaters": [{"cur_temp": 150, "temp_sp": 190, "state": 2}]}},
}


TURBO = "T600123"
TURBO_IDLE = {
    "serialNumber": TURBO, "messageType": "stateReport", "version": 10,
    "data": {"reported": {"state": "idle", "model": "BSV600", "errors": [],
                          "heater": {"state": 0, "cur_temp": 21, "temp_sp": 0}}},
}
TURBO_COOKING = {
    "serialNumber": TURBO, "messageType": "changeReport", "version": 11,
    "data": {"reported": {"state": "active", "cookUUID": "c-3", "currentStep": 1,
                          "heater": {"state": 2, "cur_temp": 56.5, "temp_sp": 57}}},
}


async def setup_turbo(hass: HomeAssistant, client: MagicMock) -> MockConfigEntry:
    client.get_appliances.return_value = {
        "appliances": [{"model": "BSV600", "serialNumber": TURBO, "name": "Turbo", "itemNumber": "BSV600PSS"}]
    }
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="Salesforce|1", title="me@example.com",
        data={"email": "me@example.com", "id_token": make_jwt(**PROFILE), "refresh_token": "refresh"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await flush(hass)
    return entry


async def test_untested_models_are_monitor_only(
    hass: HomeAssistant, socket: FakeSocket, client: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Every supported model is tested, so the Joule Turbo stands in for an untested one.
    monkeypatch.setitem(MODELS, MODEL_BSV600, replace(MODELS[MODEL_BSV600], tested=False))
    entry = await setup_turbo(hass, client)
    await push(hass, socket, TURBO_IDLE)
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "switch", "turn_on", "switch.turbo_cook")
    assert err.value.translation_key == "untested_control"
    assert str(err.value).startswith("Control of the Joule Turbo Sous Vide hasn't been tested")
    with pytest.raises(ServiceValidationError):
        await call(hass, DOMAIN, "start_cook", "switch.turbo_cook", temperature=60)
    client.load_manual_recipe.assert_not_awaited()

    # A cook started on the appliance itself can be watched and stopped, not changed.
    await push(hass, socket, TURBO_COOKING)
    assert hass.states.get("switch.turbo_cook").state == STATE_ON
    with pytest.raises(ServiceValidationError):
        await call(hass, "number", "set_value", "number.turbo_target_temperature", value=60)
    client.update_cook.assert_not_awaited()
    await call(hass, "switch", "turn_off", "switch.turbo_cook")
    client.stop_recipe.assert_awaited_once()
    await push(hass, socket, {**TURBO_IDLE, "version": 12})  # the cook has stopped

    # The option applies straight away, without a reload.
    hass.config_entries.async_update_entry(entry, options={CONF_ALLOW_UNTESTED_CONTROL: True})
    await call(hass, "switch", "turn_on", "switch.turbo_cook")
    client.load_manual_recipe.assert_awaited_once()
    await hass.config_entries.async_unload(entry.entry_id)


async def test_the_joule_turbo_is_tested(
    hass: HomeAssistant, socket: FakeSocket, client: MagicMock
) -> None:
    """Reported working by an owner, the Joule Turbo can be controlled without the option."""
    entry = await setup_turbo(hass, client)
    await push(hass, socket, TURBO_IDLE)
    await call(hass, "switch", "turn_on", "switch.turbo_cook")
    client.load_manual_recipe.assert_awaited_once()

    # Unlike the oven's, its running cook can be changed.
    await push(hass, socket, TURBO_COOKING)
    await call(hass, "number", "set_value", "number.turbo_target_temperature", value=60)
    client.update_cook.assert_awaited_once()
    await hass.config_entries.async_unload(entry.entry_id)


def turbo_timer(version: int, **timer) -> dict:
    """The cooking Joule Turbo's report of its timer."""
    reported = {**TURBO_COOKING["data"]["reported"], "timers": [{"id": 1, "down_from_n": 3600, **timer}]}
    return {**TURBO_COOKING, "version": version, "data": {"reported": reported}}


async def pass_time(hass: HomeAssistant, freezer, seconds: int) -> None:
    """Let `seconds` go by, a second at a time, firing timers as they come due."""
    for _ in range(seconds):
        freezer.tick(timedelta(seconds=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()


def seconds_left(hass: HomeAssistant) -> float:
    return float(hass.states.get("sensor.turbo_time_remaining").state) * 60


async def test_time_remaining_counts_down_between_reports(
    hass: HomeAssistant, socket: FakeSocket, client: MagicMock, freezer
) -> None:
    """Reported with its end, the timer counts down without another report (issue #2)."""
    entry = await setup_turbo(hass, client)
    started = dt_util.utcnow().timestamp()
    await push(hass, socket, TURBO_IDLE, turbo_timer(11, state=1, now=3600, timestamp=started))
    assert seconds_left(hass) == 3600
    cook_end = hass.states.get("sensor.turbo_cook_end").state

    # Worked out again just after each half minute left: 3599, 3569, 3539.
    await pass_time(hass, freezer, 75)
    assert seconds_left(hass) == pytest.approx(3539, abs=0.01)
    assert hass.states.get("sensor.turbo_cook_end").state == cook_end

    # Paused, the time left holds.
    paused = started + 75
    await push(hass, socket, turbo_timer(12, state=2, now=3525, timestamp=paused))
    assert seconds_left(hass) == pytest.approx(3525, abs=0.01)
    assert hass.states.get("sensor.turbo_cook_end").state == STATE_UNKNOWN
    await pass_time(hass, freezer, 45)
    assert seconds_left(hass) == pytest.approx(3525, abs=0.01)

    # Resumed with 40 s left, it counts down to the end, then stops.
    await push(hass, socket, turbo_timer(13, state=1, now=40, timestamp=dt_util.utcnow().timestamp()))
    await pass_time(hass, freezer, 45)
    assert seconds_left(hass) == 0
    assert hass.states.get("sensor.turbo_cook_end").state == STATE_UNKNOWN
    assert entry.runtime_data.appliances[TURBO].cancel_countdown is None
    await hass.config_entries.async_unload(entry.entry_id)


async def test_countdown_stops_on_unload(
    hass: HomeAssistant, socket: FakeSocket, client: MagicMock
) -> None:
    entry = await setup_turbo(hass, client)
    started = dt_util.utcnow().timestamp()
    await push(hass, socket, TURBO_IDLE, turbo_timer(11, state=1, now=3600, timestamp=started))
    appliance = entry.runtime_data.appliances[TURBO]
    assert appliance.cancel_countdown is not None
    await hass.config_entries.async_unload(entry.entry_id)
    assert appliance.cancel_countdown is None


async def test_the_oven_is_tested(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    """Tried on a real oven (issue #1), the Joule Oven can be controlled without the option."""
    await push(hass, socket, OVEN_IDLE)
    await call(hass, "switch", "turn_on", "switch.kitchen_oven_cook")
    client.load_manual_recipe.assert_awaited_once()

    # A running oven cook still can't be changed, as in the app.
    await push(hass, socket, OVEN_ROASTING)
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "number", "set_value", "number.kitchen_oven_target_temperature", value=200)
    assert err.value.translation_key == "stop_cook_first"
    client.update_cook.assert_not_awaited()
    await hass.config_entries.async_unload(entry.entry_id)


async def test_oven_preheat_counts_its_time_limit(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, freezer
) -> None:
    """Seen from its start, an oven's preheat counts the 5 minutes it allows itself."""
    cold = {"state": 1, "temp_sp": 175, "temp_sp_f": 350, "temp_sp_m": 161, "cur_temp": 21}
    await push(hass, socket, real_oven(1, state="physicalButtonPress"))
    await push(hass, socket, real_oven(2, heater=cold))
    assert hass.states.get("sensor.kitchen_oven_preheat").state == "14"
    freezer.tick(timedelta(seconds=150))
    await push(hass, socket, real_oven(3, heater={**cold, "cur_temp": 60}))
    # Halfway through the 5 minutes, ahead of its 41% by temperature.
    assert hass.states.get("sensor.kitchen_oven_preheat").state == "50"
    await push(hass, socket, real_oven(
        4, state="virtualButtonPress", currentStepState="done", heater={**cold, "state": 2, "cur_temp": 95},
    ))
    assert hass.states.get("sensor.kitchen_oven_status").state == "ready"
    assert hass.states.get("sensor.kitchen_oven_preheat").state == "100"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_oven_settings_and_start_service(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    hass.config_entries.async_update_entry(entry, options={CONF_ALLOW_UNTESTED_CONTROL: True})
    await push(hass, socket, OVEN_IDLE)
    assert hass.states.get("select.kitchen_oven_mode").state == "bake"
    assert hass.states.get("binary_sensor.kitchen_oven_door").state == STATE_OFF
    assert hass.states.get("select.kitchen_oven_level").state == STATE_UNAVAILABLE

    await call(hass, "select", "select_option", "select.kitchen_oven_mode", option="air_fry")
    temp = hass.states.get("number.kitchen_oven_target_temperature")
    assert (temp.state, temp.attributes["min"], temp.attributes["max"]) == ("205.0", 150, 250)
    assert hass.states.get("select.kitchen_oven_convection").attributes["options"] == ["super"]

    await call(hass, "select", "select_option", "select.kitchen_oven_mode", option="broil")
    assert hass.states.get("number.kitchen_oven_target_temperature").state == STATE_UNAVAILABLE
    await call(hass, "select", "select_option", "select.kitchen_oven_level", option="medium")

    await call(
        hass, DOMAIN, "start_cook", "switch.kitchen_oven_cook",
        mode="roast", temperature=190, duration=timedelta(minutes=50),
    )
    serial, model, firmware, steps = client.load_manual_recipe.await_args.args
    assert (serial, model) == (OVEN, "BOV950")
    assert firmware == {"commFirmware": "1.0", "ctrlFirmware": "2.0"}
    # The timer starts by itself by default, so preheating is part of the cook step.
    assert [s["stepType"] for s in steps] == ["default", "aBitMore", "keepWarm"]
    preheat, cook = steps[0]["phases"]
    assert preheat["seconds"] == 0
    assert (cook["mode"], cook["temperatureCelsius"], cook["seconds"]) == ("roast", 190, 3000)
    # The service doesn't change the entities' own settings.
    assert hass.states.get("select.kitchen_oven_mode").state == "broil"

    with pytest.raises(ServiceValidationError):
        await call(hass, DOMAIN, "start_cook", "switch.kitchen_oven_keep_warm", temperature=200)

    # Cooking: as in the app, nothing about the running cook can change.
    await push(hass, socket, OVEN_ROASTING)
    assert hass.states.get("sensor.kitchen_oven_active_mode").state == "roast"
    with pytest.raises(ServiceValidationError):
        await call(hass, "select", "select_option", "select.kitchen_oven_mode", option="bake")
    for entity_id, value in (("target_temperature", 200), ("cook_time", 20)):
        with pytest.raises(ServiceValidationError) as err:
            await call(hass, "number", "set_value", f"number.kitchen_oven_{entity_id}", value=value)
        assert err.value.translation_key == "stop_cook_first"
    client.update_cook.assert_not_awaited()
    await hass.config_entries.async_unload(entry.entry_id)


async def test_real_oven_cook(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    """The BOV950 sequence from the issue #1 diagnostics, from preheated to finished."""
    await push(hass, socket, real_oven(
        1, state="virtualButtonPress", currentInstruction=6, currentStepState="done",
    ))
    assert hass.states.get("sensor.kitchen_oven_status").state == "ready"
    assert hass.states.get("number.kitchen_oven_cook_time").state == "unknown"
    await call(hass, "button", "press", "button.kitchen_oven_continue")
    # The oven ignores finish-wait; the app goes on to the cook step instead.
    client.finish_wait.assert_not_awaited()
    client.send_step.assert_awaited_once_with(
        OVEN, "BOV950",
        {"commFirmware": "1.10.131", "ctrlFirmware": "1.10.21", "teFirmware": "2.4.0"},
        "manual_x", 1,
    )

    # Its only timer has id 0. The door was opened and closed with 339 s left.
    started = int(dt_util.utcnow().timestamp())
    timer = {"id": 0, "timestamp": started, "now": 339, "state": 1, "down_from_n": 900, "usage": 6}
    await push(hass, socket, real_oven(2, timers=[timer, None]))
    assert hass.states.get("sensor.kitchen_oven_status").state == "cooking"
    assert 5 <= float(hass.states.get("sensor.kitchen_oven_time_remaining").state) <= 6
    # The cook's length, since it can't be changed.
    assert hass.states.get("number.kitchen_oven_cook_time").state == "15"
    assert hass.states.get("binary_sensor.kitchen_oven_cooking").state == STATE_ON

    # Time's up: a report with the run-out timer, then the heater goes off.
    timer["timestamp"] = started - 339
    await push(hass, socket, real_oven(
        3, state="virtualButtonPress", currentInstruction=14, currentStepState="done",
        timers=[timer, None],
    ))
    assert hass.states.get("sensor.kitchen_oven_status").state == "done"
    await push(hass, socket, real_oven(
        4, state="virtualButtonPress", currentInstruction=14, currentStepState="done",
        heater={"state": 0, "temp_sp": 175, "temp_sp_f": 345, "temp_sp_m": 161, "cur_temp": 160},
    ))
    assert hass.states.get("sensor.kitchen_oven_status").state == "done"
    assert hass.states.get("binary_sensor.kitchen_oven_cooking").state == STATE_OFF
    assert hass.states.get("button.kitchen_oven_continue").state == STATE_UNAVAILABLE
    # Not the 345 °F the oven reports once it's off: the next cook's setting.
    target = hass.states.get("number.kitchen_oven_target_temperature")
    assert float(target.state) == OVEN_MODES["bake"].temp[0]
    # The cook stays open until it's turned off.
    assert hass.states.get("switch.kitchen_oven_cook").state == STATE_ON
    await call(hass, "switch", "turn_off", "switch.kitchen_oven_cook")
    client.stop_recipe.assert_awaited_once()

    # Idle, the oven's temperature reading goes stale, so it isn't shown.
    await push(hass, socket, real_oven(
        5, state="idle", recipe=None, cookUUID=None, currentStep=None,
        heater={"state": 0, "temp_sp": 0, "temp_sp_f": 0, "temp_sp_m": 0, "cur_temp": 59},
    ))
    assert hass.states.get("sensor.kitchen_oven_temperature").state == "unknown"
    assert hass.states.get("switch.kitchen_oven_cook").state == STATE_OFF
    await hass.config_entries.async_unload(entry.entry_id)


def panel_cook(version: int, **reported) -> dict:
    """A cook started on the oven's own panel: no recipe or step, only a cook (issue #1, 0.10)."""
    message = real_oven(version, **reported)
    for key in ("recipe", "currentStage", "currentStep", "currentInstruction", "currentStepState"):
        message["data"]["reported"].pop(key)
    return message


async def test_cooks_started_on_the_oven(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    """Followed as they run, with the running cook's settings, and stopped from Home Assistant."""
    now = int(dt_util.utcnow().timestamp())
    no_setpoint = {"state": 2, "temp_sp": 0, "temp_sp_f": 0, "temp_sp_m": 0, "cur_temp": 30}
    # A toast can't be started from Home Assistant, so Mode has nothing to show.
    await push(hass, socket, panel_cook(
        1, cookUUID="toast-1", motor=0, heater=no_setpoint,
        appliance={"mode": 0, "rotate_state": 0, "preset": 3, "cook_segment": 0, "frozen": 0},
        timers=[{"id": 0, "timestamp": now, "now": 263, "state": 1, "down_from_n": 264, "usage": 6}, None],
    ))
    assert hass.states.get("sensor.kitchen_oven_status").state == "cooking"
    assert hass.states.get("sensor.kitchen_oven_active_mode").state == "toast"
    assert hass.states.get("select.kitchen_oven_mode").state == STATE_UNKNOWN
    assert hass.states.get("select.kitchen_oven_level").state == STATE_UNAVAILABLE
    await call(hass, "switch", "turn_off", "switch.kitchen_oven_cook")
    client.stop_recipe.assert_awaited_once()

    # A bottom broil on Medium, with the next cook set to bake: the selects show the broil's.
    await push(hass, socket, panel_cook(
        2, cookUUID="broil-1", motor=0, heater=no_setpoint,
        appliance={"mode": 14, "rotate_state": 0, "preset": 2, "cook_segment": 0, "frozen": 0},
        timers=[{"id": 0, "timestamp": now, "now": 600, "state": 1, "down_from_n": 600, "usage": 6}, None],
    ))
    assert hass.states.get("select.kitchen_oven_mode").state == "bottom_broil"
    level = hass.states.get("select.kitchen_oven_level")
    assert (level.state, level.attributes["options"]) == ("medium", ["low", "medium", "high"])
    convection = hass.states.get("select.kitchen_oven_convection")
    assert (convection.state, convection.attributes["options"]) == ("off", ["off"])
    assert hass.states.get("number.kitchen_oven_cook_time").state == "10"

    # A bake: its timer is there from the start, waiting for preheating to end.
    await push(hass, socket, panel_cook(
        3, cookUUID="bake-1", motor=1,
        heater={"state": 1, "temp_sp": 205, "temp_sp_f": 400, "temp_sp_m": 189, "cur_temp": 51},
        appliance={"mode": 3, "rotate_state": 1, "preset": 3, "cook_segment": 0, "frozen": 0},
        timers=[{"id": 0, "timestamp": now, "now": 960, "state": 0, "down_from_n": 960, "usage": 6}, None],
    ))
    assert hass.states.get("sensor.kitchen_oven_status").state == "preheating"
    assert hass.states.get("sensor.kitchen_oven_preheat").state == "29"
    assert hass.states.get("sensor.kitchen_oven_time_remaining").state == STATE_UNKNOWN
    assert hass.states.get("number.kitchen_oven_cook_time").state == "16"
    target = hass.states.get("number.kitchen_oven_target_temperature")
    assert float(target.state) == pytest.approx(204.4, abs=0.1)  # 400 °F
    # The preset left over from the broil isn't a level for a bake.
    assert hass.states.get("select.kitchen_oven_level").state == STATE_UNAVAILABLE

    # Stopped, it reports the bake once more with the heater off before going idle.
    await call(hass, "switch", "turn_off", "switch.kitchen_oven_cook")
    await push(hass, socket, panel_cook(
        4, cookUUID="bake-1", motor=1,
        heater={"state": 0, "temp_sp": 205, "temp_sp_f": 400, "temp_sp_m": 189, "cur_temp": 48},
        appliance={"mode": 3, "rotate_state": 1, "preset": 3, "cook_segment": 0, "frozen": 0},
        timers=[{"id": 0, "timestamp": now, "now": 960, "state": 0, "down_from_n": 960, "usage": 6}, None],
    ))
    assert hass.states.get("sensor.kitchen_oven_status").state == "preheating"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_cloud_errors_become_ha_errors(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    await push(hass, socket, csj("IDLE", 0, setPoint=None, cookId=None))
    client.load_manual_recipe.side_effect = BrevilleApiError("POST", "u", 500, "oops")
    with pytest.raises(HomeAssistantError):
        await call(hass, "switch", "turn_on", "switch.countertop_cook")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_websocket_auth_failure_starts_reauth(
    hass: HomeAssistant, client: MagicMock, socket: FakeSocket
) -> None:
    socket.connect_error = BrevilleAuthError("expired")
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="Salesforce|1",
        data={"email": "me@example.com", "id_token": make_jwt(), "refresh_token": "r"},
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await flush(hass)
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_diagnostics_have_no_personal_information(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    await push(hass, socket, csj(
        "ACTIVE", 3, timeRemaining=100, macAddress="A4:CF:12:34:56:78",
        circulatorAddress="0123456789abcdef", customerId="C-123456",
        wifi={"ssid": "Home Network", "wifiMac": "a4cf12345679", "localIp": "192.168.1.20", "rssi": -60},
        note="Set up by Pat Example (pat@example.org) on Countertop, a4:cf:12:34:56:79",
    ))
    # A real BOV950 names itself in its state, here differently from the account's list.
    oven = OVEN_IDLE["data"]["reported"] | {"name": "A950-0099", "serialNumber": "A950-0099"}
    await push(hass, socket, OVEN_IDLE | {"data": {"reported": oven}})
    client.recent_requests = [
        {"method": "POST", "endpoint": "update-cook", "status": 200,
         "body": {"model": "BOV950", "uuid": "c-9", "note": "Kitchen Oven"}},
        {"method": "GET", "endpoint": "appliances",
         "error": "InvalidURL('https://iot-api.breville.com/user/v2/user/Salesforce|0051234/appliances')"},
        {"method": "POST", "endpoint": "finish-wait", "status": 200,
         "body": {"applianceModel": "CSJ100"}, "response": {JOULE: {"owner": "patex"}}},
    ]
    diag = await async_get_config_entry_diagnostics(hass, entry)

    # Nothing personal anywhere in the file, inside other text or keys either.
    downloaded = json.dumps(diag, cls=ExtendedJSONEncoder).casefold()
    for personal in (
        *PROFILE.values(), "Salesforce|0051234", "Salesforce|1", "pat@example.org",
        JOULE, OVEN, "A950-0099", "Countertop", "Kitchen Oven", "A4:CF:12:34:56:78", "a4:cf:12:34:56:79",
        "a4cf12345679", "0123456789abcdef", "Home Network", "192.168.1.20",
    ):
        assert personal.casefold() not in downloaded, personal
    assert diag["entry"]["refresh_token"] == REDACTED
    # What's needed to debug an appliance is kept.
    joule = diag["appliances"][0]
    assert (joule["model"], joule["tested"]) == ("CSJ100", True)
    data = joule["recent_messages"][-1]["message"]["data"]
    assert (data["bathTemp"], data["firmwareVersion"], data["wifi"]["rssi"]) == (55.1, "123", -60)
    assert (data["guideId"], data["cookId"]) == ("manual_x", REDACTED)
    assert diag["recent_requests"][0]["body"]["model"] == "BOV950"
    oven = diag["appliances"][1]
    assert oven["tested"] is True
    assert (oven["reported"]["name"], oven["reported"]["state"]) == (REDACTED, "idle")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_start_cook_service_options(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    hass.config_entries.async_update_entry(entry, options={CONF_ALLOW_UNTESTED_CONTROL: True})
    await push(hass, socket, OVEN_IDLE, csj("IDLE", 0, setPoint=None, cookId=None))

    def cook_phase() -> dict:
        steps = client.load_manual_recipe.await_args.args[3]
        return next(p for s in steps if s["stepType"] == "default" for p in s["phases"] if p.get("seconds"))

    await call(hass, DOMAIN, "start_cook", "switch.kitchen_oven_cook", mode="broil", level="high")
    assert (cook_phase()["mode"], cook_phase()["level"]) == (OVEN_MODES["broil"].cms, 3)
    # Stopped before the next start, which would otherwise wait for this cook to show up.
    await call(hass, "switch", "turn_off", "switch.kitchen_oven_cook")
    await call(hass, DOMAIN, "start_cook", "switch.kitchen_oven_cook", mode="air_fry", convection="super")
    assert cook_phase()["convection"] == "super"
    await call(hass, "switch", "turn_off", "switch.kitchen_oven_cook")

    with pytest.raises(ServiceValidationError) as err:
        await call(hass, DOMAIN, "start_cook", "switch.kitchen_oven_cook", mode="bake", level="high")
    assert err.value.translation_key == "level_not_for_mode"
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, DOMAIN, "start_cook", "switch.countertop_cook", mode="bake")
    assert err.value.translation_key == "mode_oven_only"

    await call(hass, DOMAIN, "start_cook", "switch.countertop_cook", temperature=60, auto_start_timer=True)
    assert client.load_manual_recipe.await_args.args[3][0]["defaultAutostart"] is True
    await hass.config_entries.async_unload(entry.entry_id)


async def test_start_timer_automatically_switch(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    await push(hass, socket, csj("IDLE", 0, setPoint=None, cookId=None))
    for state, expected in ((STATE_ON, True), (STATE_OFF, False)):
        service = "turn_on" if state == STATE_ON else "turn_off"
        await call(hass, "switch", service, "switch.countertop_start_timer_automatically")
        assert hass.states.get("switch.countertop_start_timer_automatically").state == state
        await call(hass, "switch", "turn_on", "switch.countertop_cook")
        assert client.load_manual_recipe.await_args.args[3][0]["defaultAutostart"] is expected
        await call(hass, "switch", "turn_off", "switch.countertop_cook")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_frozen_food_switch(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    hass.config_entries.async_update_entry(entry, options={CONF_ALLOW_UNTESTED_CONTROL: True})
    await push(hass, socket, OVEN_IDLE)
    # Bake doesn't offer it.
    assert hass.states.get("switch.kitchen_oven_frozen_food").state == STATE_UNAVAILABLE
    await call(hass, "select", "select_option", "select.kitchen_oven_mode", option="pizza")
    assert hass.states.get("switch.kitchen_oven_frozen_food").state == STATE_ON
    await call(hass, "switch", "turn_off", "switch.kitchen_oven_frozen_food")
    await call(hass, "switch", "turn_on", "switch.kitchen_oven_cook")
    assert client.load_manual_recipe.await_args.args[3][0]["phases"][0]["frozen"] == "off"
    # A mode change resets it to the mode's default.
    await call(hass, "select", "select_option", "select.kitchen_oven_mode", option="cookies")
    assert hass.states.get("switch.kitchen_oven_frozen_food").state == STATE_OFF
    await hass.config_entries.async_unload(entry.entry_id)


async def test_preheat_sensor(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket
) -> None:
    await push(hass, socket, csj("IDLE", 0))
    assert hass.states.get("sensor.countertop_preheat").state == "0"
    await push(hass, socket, csj("ACTIVE", 1, bathTemp=28))
    preheat = hass.states.get("sensor.countertop_preheat")
    assert (preheat.state, preheat.attributes["unit_of_measurement"]) == ("50", "%")
    # Preheated: full until the cook ends.
    await push(hass, socket, csj("ACTIVE", 2))
    assert hass.states.get("sensor.countertop_preheat").state == "100"
    await push(hass, socket, csj("ACTIVE", 3, timeRemaining=200))
    assert hass.states.get("sensor.countertop_preheat").state == "100"
    await push(hass, socket, csj("IDLE", 0))
    assert hass.states.get("sensor.countertop_preheat").state == "0"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_websocket_reconnects(
    hass: HomeAssistant, client: MagicMock, socket: FakeSocket
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="Salesforce|1",
        data={"email": "me@example.com", "id_token": make_jwt(), "refresh_token": "r"},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.breville_cooking.coordinator.WS_RECONNECT_MIN", 0.01):
        await hass.config_entries.async_setup(entry.entry_id)
        await push(hass, socket, csj("IDLE", 0, setPoint=None, cookId=None))
        assert hass.states.get("sensor.countertop_status").state == "idle"

        await push(hass, socket, None)  # the cloud closes the connection
        for _ in range(20):
            await asyncio.sleep(0.01)
        await flush(hass)
        # Reconnected and subscribed again, with the last state kept.
        assert socket.connected and len(socket.subscribed) == 4
        assert hass.states.get("sensor.countertop_status").state == "idle"
        await hass.config_entries.async_unload(entry.entry_id)


async def test_appliance_list_errors(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    await push(hass, socket, csj("IDLE", 0, setPoint=None, cookId=None))
    coordinator = entry.runtime_data
    client.get_appliances.side_effect = BrevilleError("down")
    await coordinator.async_refresh()
    await flush(hass)
    # A failed refresh alone doesn't make the appliance unavailable.
    assert not coordinator.last_update_success
    assert hass.states.get("switch.countertop_cook").state == STATE_OFF

    client.get_appliances.side_effect = BrevilleAuthError("expired")
    await coordinator.async_refresh()
    await flush(hass)
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_malformed_message_is_ignored(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, caplog: pytest.LogCaptureFixture
) -> None:
    """A message that still can't be read doesn't end the connection for every appliance.

    Reading the state doesn't raise any more (see test_appliance's malformed
    fields), so a failure is made here: the safety net stays for what nobody
    has thought of.
    """
    await push(hass, socket, OVEN_IDLE, csj("IDLE", 0, setPoint=None, cookId=None))
    with patch(
        "custom_components.breville_cooking.coordinator.parse_status",
        side_effect=RuntimeError("unforeseen"),
    ):
        await push(hass, socket, csj("ACTIVE", 3), csj("ACTIVE", 3))
    assert entry.runtime_data.connected
    assert hass.states.get("sensor.kitchen_oven_status").state == "idle"
    # Logged in full once, as the same fault tends to repeat.
    assert caplog.text.count("couldn't be read; later ones are logged at debug level") == 1

    # The next readable message goes through.
    await push(hass, socket, csj("ACTIVE", 3, timeRemaining=200))
    assert hass.states.get("sensor.countertop_status").state == "cooking"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_malformed_fields_read_as_missing(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket
) -> None:
    """A field of the wrong type doesn't stop the appliance's status from updating."""
    await push(hass, socket, csj("ACTIVE", 3, cookTime="abc", timeRemaining=[1], eventReason={}))
    assert hass.states.get("sensor.countertop_status").state == "cooking"
    # It stays in the merged state, and later reports still go through.
    await push(hass, socket, csj("ACTIVE", 4, cookTime="abc", timeRemaining=[1]))
    assert hass.states.get("sensor.countertop_status").state == "done"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_turning_on_while_cooking_changes_nothing(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    """An automation that turns the Cook switch on twice doesn't replace the running cook."""
    await push(hass, socket, csj("ACTIVE", 3, timeRemaining=1800))
    await call(hass, "switch", "turn_on", "switch.countertop_cook")
    client.load_manual_recipe.assert_not_awaited()
    await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(
    ("target", "data", "key", "placeholders"),
    [
        ("kitchen_oven", {"temperature": 300}, "temperature_out_of_range", {"min": "50 °C", "max": "250 °C"}),
        ("kitchen_oven", {"temperature": "inf"}, "temperature_out_of_range", {"min": "50 °C", "max": "250 °C"}),
        ("kitchen_oven", {"temperature": "nan"}, "temperature_out_of_range", {"min": "50 °C", "max": "250 °C"}),
        ("kitchen_oven", {"mode": "broil", "temperature": 200}, "temperature_not_for_mode", None),
        ("kitchen_oven", {"mode": "air_fry", "duration": {"hours": 2}}, "duration_out_of_range",
         {"min": "1", "max": "60"}),
        # Hotter cooks are shorter: 4 hours at 200 °C and above.
        ("kitchen_oven", {"temperature": 220, "duration": {"hours": 5}}, "duration_out_of_range",
         {"min": "1", "max": "240"}),
        ("countertop", {"temperature": 99}, "temperature_out_of_range", {"min": "20 °C", "max": "98 °C"}),
        ("countertop", {"duration": {"hours": 100}}, "duration_out_of_range", {"min": "0", "max": "5760"}),
    ],
)
async def test_start_cook_refuses_what_the_cook_would_change(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock,
    target: str, data: dict, key: str, placeholders: dict | None,
) -> None:
    """Out of range, the oven would quietly cook at its limit instead: say so."""
    await push(hass, socket, OVEN_IDLE, csj("IDLE", 0, setPoint=None, cookId=None))
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, DOMAIN, "start_cook", f"switch.{target}_cook", **data)
    assert err.value.translation_key == key
    assert err.value.translation_placeholders == placeholders
    client.load_manual_recipe.assert_not_awaited()
    await hass.config_entries.async_unload(entry.entry_id)


async def test_start_cook_rounds_the_oven_temperature_first(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    """The oven takes whole degrees, so 250.4 °C is 250 °C, within bake's limit."""
    await push(hass, socket, OVEN_IDLE)
    await call(hass, DOMAIN, "start_cook", "switch.kitchen_oven_cook", temperature=250.4)
    steps = client.load_manual_recipe.await_args.args[3]
    assert steps[0]["phases"][-1]["temperatureCelsius"] == 250
    await hass.config_entries.async_unload(entry.entry_id)


async def test_remove_device_while_the_entry_is_not_loaded(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """Home Assistant asks even then, and runtime_data goes with the unload."""
    oven = appliance_device(hass, OVEN)
    await hass.config_entries.async_unload(entry.entry_id)
    assert await async_remove_config_entry_device(hass, entry, oven) is True


async def test_failed_subscribe_doesnt_fail_the_refresh(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    """A socket going down as a new appliance turns up: the reconnect subscribes it."""
    coordinator = entry.runtime_data
    socket.subscribe = AsyncMock(side_effect=BrevilleError("Websocket is not connected"))
    turbo = {"model": "BSV600", "serialNumber": "T600123", "name": "Turbo"}
    client.get_appliances.return_value = {
        "appliances": [*APPLIANCES["appliances"], turbo], "ownedModels": [],
    }
    await coordinator.async_refresh()
    await flush(hass)
    assert coordinator.last_update_success
    assert hass.states.get("switch.turbo_cook") is not None
    socket.subscribe.assert_awaited_once_with("T600123", "BSV600")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_start_cook_while_a_cook_is_open(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    """One cook at a time, as in the app: stop the running one first."""
    await push(hass, socket, csj("ACTIVE", 4))  # done, waiting for the food to come out
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, DOMAIN, "start_cook", "switch.countertop_cook", temperature=60)
    assert err.value.translation_key == "cook_running"
    client.load_manual_recipe.assert_not_awaited()
    await hass.config_entries.async_unload(entry.entry_id)


async def test_cook_switch_refuses_settings_outside_the_limits(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    """Each setting fit when it was set, but together the oven would cut the cook short."""
    await push(hass, socket, OVEN_IDLE)
    await call(hass, "number", "set_value", "number.kitchen_oven_cook_time", value=360)  # 6 h at 165 °C
    await call(hass, "number", "set_value", "number.kitchen_oven_target_temperature", value=220)
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "switch", "turn_on", "switch.kitchen_oven_cook")
    assert err.value.translation_key == "duration_out_of_range"
    assert err.value.translation_placeholders == {"min": "1", "max": "240"}
    client.load_manual_recipe.assert_not_awaited()
    await hass.config_entries.async_unload(entry.entry_id)


async def test_limits_in_fahrenheit(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    await push(hass, socket, OVEN_IDLE)
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, DOMAIN, "start_cook", "switch.kitchen_oven_cook", temperature=500)
    assert err.value.translation_placeholders == {"min": "122 °F", "max": "482 °F"}
    await hass.config_entries.async_unload(entry.entry_id)


async def test_diagnostics_while_the_entry_is_not_set_up(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """Downloadable when setup fails, which is when it's most wanted."""
    await hass.config_entries.async_unload(entry.entry_id)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert (diag["state"], diag["websocket_connected"], diag["appliances"]) == ("not_loaded", False, [])
    downloaded = json.dumps(diag, cls=ExtendedJSONEncoder).casefold()
    for personal in (*PROFILE.values(), "Salesforce|1"):
        assert personal.casefold() not in downloaded, personal


async def test_diagnostics_say_whether_the_cloud_answers_pings(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket
) -> None:
    assert (await async_get_config_entry_diagnostics(hass, entry))["websocket_answers_pings"] is False
    socket.answers_pings = True
    assert (await async_get_config_entry_diagnostics(hass, entry))["websocket_answers_pings"] is True
    await hass.config_entries.async_unload(entry.entry_id)


async def test_a_message_updates_only_its_appliance(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket
) -> None:
    """The Joule's live state doesn't rewrite the oven's entities, and the reverse."""
    await push(hass, socket, OVEN_IDLE, csj("IDLE", 0, setPoint=None, cookId=None))
    with patch.object(
        CoordinatorEntity, "_handle_coordinator_update", autospec=True
    ) as updated:
        await push(hass, socket, csj("ACTIVE", 3, timeRemaining=200))
    serials = {entity.appliance.serial for (entity,), _ in updated.call_args_list}
    assert serials == {JOULE}
    # Changes that aren't one appliance's state still reach every entity.
    with patch.object(
        CoordinatorEntity, "_handle_coordinator_update", autospec=True
    ) as updated:
        entry.runtime_data.async_update_listeners()
    assert {entity.appliance.serial for (entity,), _ in updated.call_args_list} == {JOULE, OVEN}
    await hass.config_entries.async_unload(entry.entry_id)


async def test_a_cook_thats_over_cant_be_changed(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    """Verified on a Joule: once its timer has run out, it shows a new setpoint but holds the old one."""
    await push(hass, socket, csj("ACTIVE", 4))  # done, waiting for the food to come out
    for entity_id, value in (("target_temperature", 40), ("cook_time", 30)):
        with pytest.raises(ServiceValidationError) as err:
            await call(hass, "number", "set_value", f"number.countertop_{entity_id}", value=value)
        assert err.value.translation_key == "cook_over"
    client.csj_update_program.assert_not_awaited()
    await hass.config_entries.async_unload(entry.entry_id)


async def _settle(hass: HomeAssistant) -> None:
    """Let Start timer automatically's press run. Not wait_background_tasks: the websocket
    loop is one too, and never ends."""
    await asyncio.sleep(0.02)
    await flush(hass)


async def _start_joule_cook(hass: HomeAssistant, socket: FakeSocket, *, auto_start: bool) -> None:
    await push(hass, socket, csj("IDLE", 0, setPoint=None, cookId=None))
    service = "turn_on" if auto_start else "turn_off"
    await call(hass, "switch", service, "switch.countertop_start_timer_automatically")
    await call(hass, "switch", "turn_on", "switch.countertop_cook")


@patch("custom_components.breville_cooking.coordinator.AUTO_START_GRACE_S", 0)
async def test_joule_timer_started_automatically(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    """Armed as in the app, but should a Joule still wait for the food, Continue is pressed."""
    await _start_joule_cook(hass, socket, auto_start=True)
    assert client.load_manual_recipe.await_args.args[3][0]["defaultAutostart"] is True
    # The app's second request, after the cook has started.
    client.update_cook.assert_awaited_once_with(
        JOULE, "CSJ100", [{"name": "autoStartTimer", "value": 1}], uuid="", step=0
    )
    calls = [name for name, *_ in client.mock_calls]
    assert calls.index("update_cook") > calls.index("load_manual_recipe")
    await push(hass, socket, csj("ACTIVE", 1, cookId="new"))
    client.finish_wait.assert_not_awaited()
    await push(hass, socket, csj("ACTIVE", 2, cookId="new"))
    await _settle(hass)
    client.finish_wait.assert_awaited_once_with(JOULE, "CSJ100", {})
    # Once only, even if the next reports still say it's waiting.
    await push(hass, socket, csj("ACTIVE", 2, cookId="new"), csj("ACTIVE", 3, cookId="new"))
    await _settle(hass)
    client.finish_wait.assert_awaited_once()
    await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(
    ("auto_start", "messages"),
    [
        # The switch is off: the Joule waits for the food, as asked.
        (False, [csj("ACTIVE", 1, cookId="new"), csj("ACTIVE", 2, cookId="new")]),
        # Stopped while preheating, and another cook started in the app.
        (True, [csj("ACTIVE", 1, cookId="new"), csj("IDLE", 0, cookId=None),
                csj("ACTIVE", 2, cookId="app")]),
        # Armed, the timer started by itself: nothing to press.
        (True, [csj("ACTIVE", 1, cookId="new"), csj("ACTIVE", 3, cookId="new"),
                csj("ACTIVE", 4, cookId="new")]),
    ],
)
@patch("custom_components.breville_cooking.coordinator.AUTO_START_GRACE_S", 0)
async def test_joule_timer_left_alone(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock,
    auto_start: bool, messages: list[dict],
) -> None:
    await _start_joule_cook(hass, socket, auto_start=auto_start)
    assert client.update_cook.await_count == (1 if auto_start else 0)
    await push(hass, socket, *messages)
    await _settle(hass)
    client.finish_wait.assert_not_awaited()
    await hass.config_entries.async_unload(entry.entry_id)


@patch("custom_components.breville_cooking.coordinator.AUTO_START_GRACE_S", 0)
async def test_joule_arming_refused(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The cook has started regardless: the refusal is logged, and Continue pressed instead."""
    client.update_cook.side_effect = BrevilleApiError(
        "POST", "https://x/update-cook", 400, {"message": "Invalid update type"}
    )
    await _start_joule_cook(hass, socket, auto_start=True)
    client.load_manual_recipe.assert_awaited_once()
    assert "didn't take Start timer automatically" in caplog.text
    await push(hass, socket, csj("ACTIVE", 1, cookId="new"), csj("ACTIVE", 2, cookId="new"))
    await _settle(hass)
    client.finish_wait.assert_awaited_once_with(JOULE, "CSJ100", {})
    await hass.config_entries.async_unload(entry.entry_id)


async def test_ready_only_for_a_moment_isnt_pressed(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    """An appliance that starts its own timer might report Ready first: give it a moment."""
    await _start_joule_cook(hass, socket, auto_start=True)
    with patch("custom_components.breville_cooking.coordinator.AUTO_START_GRACE_S", 0.05):
        await push(hass, socket, csj("ACTIVE", 2, cookId="new"), csj("ACTIVE", 3, cookId="new"))
        await asyncio.sleep(0.1)
        await _settle(hass)
    client.finish_wait.assert_not_awaited()
    await hass.config_entries.async_unload(entry.entry_id)


# -- audit fixes (2026-11-30) ----------------------------------------------------------------------


def new_entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="Salesforce|1", title="me@example.com",
        data={"email": "me@example.com", "id_token": make_jwt(**PROFILE), "refresh_token": "r"},
    )
    entry.add_to_hass(hass)
    return entry


def reauth_flows(hass: HomeAssistant) -> list:
    return [f for f in hass.config_entries.flow.async_progress() if f["context"]["source"] == "reauth"]


async def test_an_error_during_a_cook_keeps_it_open(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    """The cook is still open on the Joule: Cook stays on, to stop it, and nothing starts over it."""
    await push(hass, socket, csj("ACTIVE", 3, timeRemaining=240))
    await push(hass, socket, csj("ACTIVE", 3, timeRemaining=200, errorState=1, eventReason=3))
    assert hass.states.get("sensor.countertop_status").state == "error"
    assert hass.states.get("sensor.countertop_error").state == "low_water_level"
    assert hass.states.get("switch.countertop_cook").state == STATE_ON
    # Not under way: its settings can't be changed while the error lasts.
    assert hass.states.get("binary_sensor.countertop_cooking").state == STATE_OFF

    await call(hass, "switch", "turn_on", "switch.countertop_cook")
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, DOMAIN, "start_cook", "switch.countertop_cook", temperature=60)
    assert err.value.translation_key == "cook_running"
    client.load_manual_recipe.assert_not_awaited()

    await call(hass, "switch", "turn_off", "switch.countertop_cook")
    client.stop_recipe.assert_awaited_once()

    # An error with no cook open leaves Cook off.
    await push(hass, socket, csj("ACTIVE", 0, errorState=1, eventReason=4))
    assert hass.states.get("switch.countertop_cook").state == STATE_OFF
    await hass.config_entries.async_unload(entry.entry_id)


async def test_a_second_start_waits_for_the_first_cook(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    """Until the cook shows up, another start would replace it, so it's refused."""
    await push(hass, socket, csj("IDLE", 0, setPoint=None, cookId=None))
    await call(hass, "switch", "turn_on", "switch.countertop_cook")
    # Turned on again before the Joule reports the cook: nothing more is sent.
    await call(hass, "switch", "turn_on", "switch.countertop_cook")
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, DOMAIN, "start_cook", "switch.countertop_cook", temperature=60)
    assert err.value.translation_key == "cook_running"
    assert client.load_manual_recipe.await_count == 1

    # The cook shows up, then ends on the Joule: a new one can start.
    await push(hass, socket, csj("ACTIVE", 1), csj("IDLE", 0, setPoint=None, cookId=None))
    await call(hass, "switch", "turn_on", "switch.countertop_cook")
    assert client.load_manual_recipe.await_count == 2

    # Stopping lets go of a start that never showed up.
    await call(hass, "switch", "turn_off", "switch.countertop_cook")
    await call(hass, "switch", "turn_on", "switch.countertop_cook")
    assert client.load_manual_recipe.await_count == 3

    # So does a start that failed, and one that never showed up in time.
    with patch("custom_components.breville_cooking.coordinator.START_PENDING_S", 0):
        await call(hass, "switch", "turn_on", "switch.countertop_cook")
    assert client.load_manual_recipe.await_count == 4
    client.load_manual_recipe.side_effect = BrevilleApiError("POST", "u", 500, "oops")
    with patch("custom_components.breville_cooking.coordinator.START_PENDING_S", 0):
        with pytest.raises(HomeAssistantError):
            await call(hass, "switch", "turn_on", "switch.countertop_cook")
    client.load_manual_recipe.side_effect = None
    await call(hass, "switch", "turn_on", "switch.countertop_cook")
    assert client.load_manual_recipe.await_count == 6
    await hass.config_entries.async_unload(entry.entry_id)


async def test_a_refused_command_isnt_taken_for_a_lost_login(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    await push(hass, socket, csj("ACTIVE", 2))
    client.finish_wait.side_effect = BrevilleUnauthorized("POST", "u/finish-wait", 401, {})
    # The account's own list still works: the request failed, the login is fine.
    with pytest.raises(HomeAssistantError) as err:
        await call(hass, "button", "press", "button.countertop_continue")
    assert err.value.translation_key == "request_failed"
    assert reauth_flows(hass) == []
    # Refused there too: the login has gone.
    client.login_rejected.return_value = True
    with pytest.raises(HomeAssistantError) as err:
        await call(hass, "button", "press", "button.countertop_continue")
    assert err.value.translation_key == "auth_expired"
    await flush(hass)
    assert len(reauth_flows(hass)) == 1
    await hass.config_entries.async_unload(entry.entry_id)


async def test_websocket_refused_while_the_login_works(
    hass: HomeAssistant, client: MagicMock, socket: FakeSocket, caplog: pytest.LogCaptureFixture
) -> None:
    """No new login is asked for while the REST API takes the login; it keeps trying, and says so once."""
    socket.connect_error = BrevilleWebsocketRejected("Websocket rejected: 403")
    entry = new_entry(hass)
    with patch("custom_components.breville_cooking.coordinator.WS_RECONNECT_MIN", 0.01):
        await hass.config_entries.async_setup(entry.entry_id)
        for _ in range(10):
            await asyncio.sleep(0.02)
        await flush(hass)
    assert reauth_flows(hass) == []
    assert client.login_rejected.await_count >= 2
    assert caplog.text.count("refused the live connection") == 1
    assert hass.states.get("sensor.countertop_status").state == STATE_UNAVAILABLE
    await hass.config_entries.async_unload(entry.entry_id)


async def test_websocket_refused_with_the_login_gone(
    hass: HomeAssistant, client: MagicMock, socket: FakeSocket
) -> None:
    socket.connect_error = BrevilleWebsocketRejected("Websocket rejected: 403")
    client.login_rejected.return_value = True
    entry = new_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await flush(hass)
    assert len(reauth_flows(hass)) == 1
    await hass.config_entries.async_unload(entry.entry_id)


async def test_websocket_backs_off_from_connections_that_drop_at_once(
    hass: HomeAssistant, client: MagicMock, socket: FakeSocket
) -> None:
    """A connection the cloud drops as soon as it's made doesn't reset the backoff."""
    delays: list[float] = []
    clock = [1000.0]
    real_sleep = asyncio.sleep

    async def sleep(delay: float) -> None:
        delays.append(delay)
        await real_sleep(0)

    fake_asyncio = MagicMock(sleep=sleep)
    fake_time = MagicMock(monotonic=lambda: clock[0])
    entry = new_entry(hass)
    with (
        patch("custom_components.breville_cooking.coordinator.asyncio", fake_asyncio),
        patch("custom_components.breville_cooking.coordinator.time", fake_time),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await flush(hass)
        await push(hass, socket, None)  # dropped at once
        await push(hass, socket, None)  # and again
        clock[0] += 120  # this one stays up a couple of minutes
        await push(hass, socket, None)
        await hass.config_entries.async_unload(entry.entry_id)
    assert delays == [5.0, 9.0, 5.0]


async def test_appliances_off_the_account_arent_listened_to(
    hass: HomeAssistant, socket: FakeSocket, client: MagicMock
) -> None:
    entry = new_entry(hass)
    with patch("custom_components.breville_cooking.coordinator.WS_RECONNECT_MIN", 0.01):
        await hass.config_entries.async_setup(entry.entry_id)
        coordinator = entry.runtime_data
        await push(hass, socket, OVEN_IDLE)
        client.get_appliances.return_value = {"appliances": [APPLIANCES["appliances"][0]]}
        await coordinator.async_refresh()
        socket.subscribed.clear()
        await push(hass, socket, None)  # reconnects
        for _ in range(20):
            await asyncio.sleep(0.01)
        await flush(hass)
        assert socket.subscribed == [(JOULE, "CSJ100")]

        # Back on the account: listened to again, without waiting for a reconnect.
        client.get_appliances.return_value = APPLIANCES
        await coordinator.async_refresh()
        await flush(hass)
        assert socket.subscribed[-1] == (OVEN, "BOV950")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_a_removed_appliance_starts_afresh(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    coordinator = entry.runtime_data
    await push(hass, socket, OVEN_IDLE)
    client.get_appliances.return_value = {"appliances": [APPLIANCES["appliances"][0]]}
    await coordinator.async_refresh()
    assert await async_remove_config_entry_device(hass, entry, appliance_device(hass, OVEN))
    assert coordinator._tracker.state(OVEN) == {}
    await hass.config_entries.async_unload(entry.entry_id)


async def test_renamed_in_the_app(
    hass: HomeAssistant, entry: MockConfigEntry, socket: FakeSocket, client: MagicMock
) -> None:
    renamed = dict(APPLIANCES["appliances"][0], name="Sous Vide")
    client.get_appliances.return_value = {"appliances": [renamed, *APPLIANCES["appliances"][1:]]}
    await entry.runtime_data.async_refresh()
    await flush(hass)
    assert appliance_device(hass, JOULE).name == "Sous Vide"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_a_running_cook_keeps_some_time(hass: HomeAssistant, client: MagicMock) -> None:
    """The Joule Turbo's running cook can be changed, but not to no time at all, which nobody has tried."""
    entry = await setup_turbo(hass, client)
    socket = client.websocket.return_value
    await push(hass, socket, TURBO_IDLE, TURBO_COOKING)
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "number", "set_value", "number.turbo_cook_time", value=0)
    assert err.value.translation_key == "duration_out_of_range"
    assert err.value.translation_placeholders == {"min": "1", "max": "5760"}
    client.update_cook.assert_not_awaited()
    await call(hass, "number", "set_value", "number.turbo_cook_time", value=20)
    assert client.update_cook.await_args.args[2] == [{"name": "cookTime", "value": 1200}]
    await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(
    ("language", "country", "locale"),
    [("en", None, "en-US"), ("de", None, "de"), ("de", "AT", "de-AT"), ("zh-Hans", "CN", "zh-Hans")],
)
async def test_cook_locale(
    hass: HomeAssistant, client: MagicMock, socket: FakeSocket,
    language: str, country: str | None, locale: str,
) -> None:
    await hass.config.async_update(language=language, country=country)
    entry = new_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await push(hass, socket, csj("IDLE", 0, setPoint=None, cookId=None))
    coordinator = entry.runtime_data
    # Entity ids are in Home Assistant's language, so straight to the coordinator.
    await coordinator.async_start_cook(coordinator.appliances[JOULE])
    assert client.load_manual_recipe.await_args.kwargs["locale"] == locale
    await hass.config_entries.async_unload(entry.entry_id)


async def test_restart_during_a_cook_keeps_the_next_cooks_settings(
    hass: HomeAssistant, client: MagicMock, socket: FakeSocket
) -> None:
    """What's saved is the next cook's settings, not the running cook's values showing then."""
    entry = new_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await push(hass, socket, OVEN_IDLE)
    await call(hass, "select", "select_option", "select.kitchen_oven_mode", option="roast")
    await call(hass, "number", "set_value", "number.kitchen_oven_target_temperature", value=200)
    await call(hass, "number", "set_value", "number.kitchen_oven_cook_time", value=45)
    # The oven bakes at 350 °F for 20 minutes, started elsewhere.
    await push(hass, socket, real_oven(20, timers=[{"id": 0, "state": 1, "down_from_n": 1200, "now": 1200}]))
    assert hass.states.get("select.kitchen_oven_mode").state == "bake"
    assert hass.states.get("number.kitchen_oven_cook_time").state == "20"
    saved = {
        entity.entity_id: entity.extra_restore_state_data.as_dict()
        for entity in hass.data["entity_components"]["number"].entities
        if entity.entity_id.startswith("number.kitchen_oven")
    }
    saved |= {
        entity.entity_id: entity.extra_restore_state_data.as_dict()
        for entity in hass.data["entity_components"]["select"].entities
        if entity.entity_id == "select.kitchen_oven_mode"
    }
    assert saved["number.kitchen_oven_target_temperature"]["native_value"] == 200
    assert saved["number.kitchen_oven_cook_time"]["native_value"] == 45
    assert saved["select.kitchen_oven_mode"] == {"option": "roast"}
    await hass.config_entries.async_unload(entry.entry_id)


async def test_settings_restored(
    hass: HomeAssistant, client: MagicMock, socket: FakeSocket
) -> None:
    def number(value: float) -> dict:
        return {"native_max_value": 250.0, "native_min_value": 50.0, "native_step": 5.0,
                "native_unit_of_measurement": "°C", "native_value": value}

    mock_restore_cache_with_extra_data(hass, [
        # The state showed the running cook's; the next cook's was kept beside it.
        (State("select.kitchen_oven_mode", "bake"), {"option": "broil"}),
        (State("select.kitchen_oven_level", "unknown"), {"option": "low"}),
        (State("number.kitchen_oven_cook_time", "20"), number(8)),
        # Saved before the next cook's option was kept: the state it showed.
        (State("select.kitchen_oven_convection", "off"), None),
    ])
    entry = new_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    settings = entry.runtime_data.appliances[OVEN].settings
    assert (settings.mode, settings.level, settings.duration_s, settings.convection) == ("broil", 1, 480, "off")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_oven_temperature_steps_in_fahrenheit(
    hass: HomeAssistant, client: MagicMock, socket: FakeSocket
) -> None:
    """Whole degrees from the lowest one, which is whole for bake but not for proof."""
    hass.config.units = US_CUSTOMARY_SYSTEM
    entry = new_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await push(hass, socket, OVEN_IDLE)
    attributes = hass.states.get("number.kitchen_oven_target_temperature").attributes
    assert (attributes["min"], attributes["step"]) == (122, 1)
    await call(hass, "select", "select_option", "select.kitchen_oven_mode", option="proof")
    attributes = hass.states.get("number.kitchen_oven_target_temperature").attributes
    assert (attributes["min"], attributes["step"]) == (80.6, 0.1)
    await hass.config_entries.async_unload(entry.entry_id)
