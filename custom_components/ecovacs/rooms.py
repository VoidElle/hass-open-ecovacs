"""Find the room a position of the robot is in.

deebot-client only draws the outlines of the rooms, it does not return them.
The format is the one its ``src/map/map_info.rs`` reads.
"""

from collections.abc import Mapping, Sequence
import json

from deebot_client.rs.util import decompress_base64_data

type Outline = list[tuple[float, float]]

_ROOM_LAYER = "2"
_ROOM_POSITION = 4


def parse_outline(points: Sequence[str]) -> Outline:
    """Parse points written as ``x,y``, with further values ignored."""
    outline: Outline = []
    for point in points:
        if point:
            x, y = point.split(",")[:2]
            outline.append((float(x), float(y)))
    return outline


def parse_map_info(info: str) -> dict[int, Outline]:
    """Return the room outlines of a map. Raises ValueError if malformed.

    The map is a list of layers ``[<type>, <entry>, ...]``, the entry of a room
    being ``<room id>;<x>,<y>;<x>,<y>;...``.
    """
    outlines: dict[int, Outline] = {}
    for layer in json.loads(decompress_base64_data(info)):
        if not layer or layer[0] != _ROOM_LAYER:
            continue
        for entry in filter(None, layer[1:]):
            room_id, *points = entry.split(";")
            outlines[int(room_id)] = parse_outline(points)
    return outlines


def parse_sequence(subsets: str) -> list[int]:
    """Return the room ids in the saved cleaning order, none without one.

    A room is a list of strings: its id, its name, ..., and at index 4 its
    position from 1, 0 if it has none. Raises ValueError if malformed.
    """
    positions: dict[int, int] = {}
    for room in json.loads(decompress_base64_data(subsets)):
        if position := int(room[_ROOM_POSITION]):
            positions[int(room[0])] = position
    return sorted(positions, key=positions.__getitem__)


def room_at(outlines: Mapping[int, Outline], x: float, y: float) -> int | None:
    """Return the ID of the room around a point."""
    return next(
        (room_id for room_id, outline in outlines.items() if _inside(outline, x, y)),
        None,
    )


def _inside(outline: Outline, x: float, y: float) -> bool:
    """Return if a line from the point to the right leaves the outline."""
    inside = False
    for index, (x1, y1) in enumerate(outline):
        x2, y2 = outline[index - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside
