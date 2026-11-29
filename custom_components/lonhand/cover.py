"""Volets roulants : un relais maintenu pour monter, un autre pour descendre."""
from __future__ import annotations

import asyncio
import logging

import voluptuous as vol

from homeassistant.components.cover import (
    ATTR_CURRENT_POSITION,
    ATTR_POSITION,
    PLATFORM_SCHEMA,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.const import (
    CONF_HOST,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_PORT,
    EVENT_HOMEASSISTANT_STOP,
)
from homeassistant.exceptions import HomeAssistantError
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers import discovery
from homeassistant.helpers.restore_state import RestoreEntity

from .client import RelayBoard, RelayError

_LOGGER = logging.getLogger(__name__)

CONF_COVERS = "covers"
CONF_OPEN = "open_relay"
CONF_CLOSE = "close_relay"
CONF_TRAVEL = "travel_time"

UP = 1
DOWN = -1
REVERSE_PAUSE = 1.0  # repos imposé au moteur avant d'inverser le sens (s)
END_MARGIN = 2.0     # dépassement en fin de course pour recaler la position (s)

RELAY = vol.All(vol.Coerce(int), vol.Range(min=1, max=16))


def _distinct_relays(config):
    relays = [c[key] for c in config[CONF_COVERS] for key in (CONF_OPEN, CONF_CLOSE)]
    if len(relays) != len(set(relays)):
        raise vol.Invalid("un même relais est utilisé deux fois")
    return config


PLATFORM_SCHEMA = vol.All(
    PLATFORM_SCHEMA.extend(
        {
            vol.Required(CONF_HOST): cv.string,
            vol.Optional(CONF_PORT, default=8899): cv.port,
            vol.Optional(CONF_PASSWORD, default="admin"): cv.string,
            vol.Required(CONF_COVERS): [
                vol.Schema(
                    {
                        vol.Required(CONF_NAME): cv.string,
                        vol.Required(CONF_OPEN): RELAY,
                        vol.Required(CONF_CLOSE): RELAY,
                        vol.Optional(CONF_TRAVEL, default=20): vol.All(
                            vol.Coerce(float), vol.Range(min=1, max=120)
                        ),
                    }
                )
            ],
        }
    ),
    _distinct_relays,
)


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    board = RelayBoard(config[CONF_HOST], config[CONF_PORT], config[CONF_PASSWORD])
    covers = [LonHandCover(board, item) for item in config[CONF_COVERS]]
    async_add_entities(covers)
    # Réglages des temps de course, modifiables depuis l'interface.
    hass.async_create_task(
        discovery.async_load_platform(hass, "number", "lonhand", {"covers": covers}, config)
    )


class LonHandCover(CoverEntity, RestoreEntity):
    _attr_device_class = CoverDeviceClass.SHUTTER
    _attr_should_poll = False
    # Aucun retour de position : les deux boutons restent toujours actifs.
    _attr_assumed_state = True
    _attr_supported_features = (
        CoverEntityFeature.OPEN
        | CoverEntityFeature.CLOSE
        | CoverEntityFeature.STOP
        | CoverEntityFeature.SET_POSITION
    )

    def __init__(self, board: RelayBoard, config: dict) -> None:
        self._board = board
        self._relays = {UP: config[CONF_OPEN], DOWN: config[CONF_CLOSE]}
        # Durée d'une course complète par sens ; modifiée par les entités "number".
        self.travel = {UP: config[CONF_TRAVEL], DOWN: config[CONF_TRAVEL]}
        self._moving_travel = config[CONF_TRAVEL]  # figée pendant un mouvement
        self._attr_name = config[CONF_NAME]
        self._attr_unique_id = f"lonhand_{board.host}_{config[CONF_OPEN]}_{config[CONF_CLOSE]}"
        self._position: float | None = None  # 0 = fermé, 100 = ouvert
        self._direction = 0
        self._started = 0.0
        self._last_direction = 0
        self._stopped = 0.0
        self._timer: asyncio.Task | None = None
        self._lock = asyncio.Lock()  # une seule action à la fois par volet

    # --- état ---------------------------------------------------------------

    def _estimate(self) -> float | None:
        if self._position is None or not self._direction:
            return self._position
        elapsed = self.hass.loop.time() - self._started
        moved = self._direction * elapsed / self._moving_travel * 100
        return min(100.0, max(0.0, self._position + moved))

    @property
    def current_cover_position(self) -> int | None:
        position = self._estimate()
        return None if position is None else round(position)

    @property
    def is_closed(self) -> bool | None:
        position = self.current_cover_position
        return None if position is None else position == 0

    @property
    def is_opening(self) -> bool:
        return self._direction == UP

    @property
    def is_closing(self) -> bool:
        return self._direction == DOWN

    # --- cycle de vie -------------------------------------------------------

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (state := await self.async_get_last_state()) is not None:
            self._position = state.attributes.get(ATTR_CURRENT_POSITION)
        self.async_on_remove(
            self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self._shutdown)
        )
        # Un relais a pu rester collé après un arrêt brutal.
        await self._shutdown()

    async def async_will_remove_from_hass(self) -> None:
        await self._shutdown()

    async def _shutdown(self, _event=None) -> None:
        try:
            async with self._lock:
                await self._halt()
        except HomeAssistantError as err:
            _LOGGER.warning("%s : relais non coupés (%s)", self.name, err)

    # --- commandes ----------------------------------------------------------

    async def async_open_cover(self, **kwargs) -> None:
        await self._move(UP)

    async def async_close_cover(self, **kwargs) -> None:
        await self._move(DOWN)

    async def async_stop_cover(self, **kwargs) -> None:
        async with self._lock:
            await self._halt()

    async def async_set_cover_position(self, **kwargs) -> None:
        target = kwargs[ATTR_POSITION]
        if target in (0, 100):
            await self._move(UP if target else DOWN)
            return
        position = self._estimate()
        if position is None:
            raise HomeAssistantError(
                "Position inconnue : faites d'abord une ouverture ou fermeture complète."
            )
        if round(position) == target:
            await self.async_stop_cover()
            return
        direction = UP if target > position else DOWN
        await self._move(direction, target)

    # --- pilotage des relais ------------------------------------------------

    async def _move(self, direction: int, target: int | None = None) -> None:
        """Sans cible : course complète. Avec cible : arrêt à la position estimée."""
        async with self._lock:
            await self._halt()  # coupe les deux sens avant tout démarrage
            if self._last_direction == -direction:
                pause = REVERSE_PAUSE - (self.hass.loop.time() - self._stopped)
                if pause > 0:
                    await asyncio.sleep(pause)
            travel = self.travel[direction]
            if target is None:
                duration = travel + END_MARGIN
            else:
                # Calculée après l'arrêt, d'où la position à jour.
                duration = max(0.0, direction * (target - self._position)) / 100 * travel
                if not duration:
                    return
            try:
                await self._board.set_relay(self._relays[direction], True)
            except RelayError as err:
                # La carte a pu recevoir l'ordre sans que la réponse nous parvienne.
                await self._release()
                raise HomeAssistantError(str(err)) from err
            self._direction = direction
            self._moving_travel = travel
            self._started = self.hass.loop.time()
            self._timer = self.hass.async_create_background_task(
                self._run(duration, target), f"lonhand {self.name}"
            )
            self.async_write_ha_state()

    async def _run(self, duration: float, target: int | None) -> None:
        end = self._started + duration
        while (remaining := end - self.hass.loop.time()) > 0:
            await asyncio.sleep(min(1.0, remaining))
            self.async_write_ha_state()
        async with self._lock:
            try:
                await self._halt()
            except HomeAssistantError as err:
                _LOGGER.error("%s : impossible de couper le relais (%s)", self.name, err)
                return
            # Une course complète recale la position, même si elle était inconnue.
            if target is None:
                self._position = 100.0 if self._last_direction == UP else 0.0
            else:
                self._position = float(target)
            self.async_write_ha_state()

    async def _halt(self) -> None:
        """Coupe les deux relais et fige la position. Appeler avec le verrou."""
        if self._timer is not None and self._timer is not asyncio.current_task():
            self._timer.cancel()
        self._timer = None
        await self._release()
        if self._direction:
            self._position = self._estimate()
            self._last_direction = self._direction
            self._stopped = self.hass.loop.time()
            self._direction = 0
        self.async_write_ha_state()

    async def _release(self) -> None:
        """Coupe les deux relais, avec plusieurs essais."""
        pending = list(self._relays.values())
        error = None
        for attempt in range(3):
            for relay in list(pending):
                try:
                    await self._board.set_relay(relay, False)
                    pending.remove(relay)
                except RelayError as err:
                    error = err
            if not pending:
                return
            await asyncio.sleep(1)
        raise HomeAssistantError(f"relais {pending} non coupés : {error}")
