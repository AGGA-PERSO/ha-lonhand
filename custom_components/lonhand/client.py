"""Client TCP de la carte relais (sans dépendance à Home Assistant).

Trame : 55 AA <longueur sur 2 octets> <id> <commande> [paramètres] <somme>
  commande : 01 = relais au repos, 02 = relais activé, 0A = lire l'état
"""
from __future__ import annotations

import asyncio

CMD_OFF = 0x01
CMD_ON = 0x02


class RelayError(Exception):
    """La carte est injoignable ou n'a pas confirmé la commande."""


def build_frame(command: int, *params: int) -> bytes:
    body = bytes([0x00, 2 + len(params), 0x00, command, *params])
    return b"\x55\xaa" + body + bytes([sum(body) & 0xFF])


class RelayBoard:
    def __init__(self, host: str, port: int = 8899, password: str = "admin",
                 timeout: float = 5.0) -> None:
        self.host = host
        self.port = port
        self.password = password
        self.timeout = timeout
        # La carte est petite : une seule connexion à la fois.
        self._lock = asyncio.Lock()

    async def set_relay(self, channel: int, on: bool) -> None:
        """Active ou coupe un relais (canal numéroté à partir de 1)."""
        await self._send(build_frame(CMD_ON if on else CMD_OFF, channel))

    async def _send(self, frame: bytes) -> None:
        async with self._lock:
            writer = None
            try:
                async with asyncio.timeout(self.timeout):
                    reader, writer = await asyncio.open_connection(self.host, self.port)
                    writer.write(self.password.encode() + b"\r\n")
                    await writer.drain()
                    if not (await reader.read(64)).startswith(b"OK"):
                        raise RelayError("mot de passe refusé")
                    writer.write(frame)
                    await writer.drain()
                    # La réponse commence par AA 55 (en-tête inversé).
                    await reader.readuntil(b"\xaa\x55")
            except (OSError, TimeoutError, asyncio.IncompleteReadError) as err:
                raise RelayError(f"échec de communication avec {self.host}: {err!r}") from err
            finally:
                if writer is not None:
                    writer.close()
