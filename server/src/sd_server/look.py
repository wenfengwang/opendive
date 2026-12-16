"""Looking as an action: the model asks for a closer look at a place on the screen, the server cuts that place out of
the full-resolution frame, and the crop reaches the model as an extra picture in the next unit.

The model reads a small version of the screen, so a `look X,Y[,W,H]` says where to look in the coordinates of the
picture it saw. Everything the server does with that is in frame pixels. A `Region` is the crop's rectangle in the
pixels of the frame it was cut from; the crop picture is exactly that rectangle, so a point of the crop and a pixel of the
frame map to each other without loss. While a crop is the picture the model last looked at, the 0..1000 grid of a
point command refers to the crop, and `LookController.view` returns the `Region` the parser must map through.
The commands that come out of a crop are stamped with the capture time of the frame the crop was cut from.
"""

from dataclasses import dataclass, field, replace

from PIL import Image

from .model.commandlang import FrameRef, Region


POINT_TYPES = ("computer.click", "computer.move")


@dataclass(frozen=True)
class LookConfig:
    """`refine` turns the model's first point command on a screen into a look at that point: the crop around it comes next
    and the point command the model writes then is the one that is sent. The first one is sent after `ttl_units` units
    without a second. `note` is text the model is told with each crop. The model answers a crop only when it hears a request, so the last
    `replay_units` units of the user's speech are played to it again from the unit that carries the crop (0 to play nothing)."""

    side: int = 384
    margin: float = 0.25
    ttl_units: int = 4
    max_chain: int = 2
    refine: bool = False
    note: str = ""
    replay_units: int = 3


def crop_region(frame_width: int, frame_height: int, cx: float, cy: float, size: tuple[float, float] | None, config: LookConfig) -> Region:
    """The rectangle to cut for a look centred on (cx, cy) in frame pixels.

    Without a size the rectangle is `config.side` square. With one it is that size widened by `config.margin` on each side
    and never smaller than `config.side` square. It is shifted, not shrunk, to stay inside the frame, and shrunk only
    when it is larger than the frame.
    """
    w, h = (config.side, config.side) if size is None else (max(size[0] * (1 + 2 * config.margin), config.side), max(size[1] * (1 + 2 * config.margin), config.side))
    w, h = min(round(w), frame_width), min(round(h), frame_height)
    x = min(max(round(cx - w / 2), 0), frame_width - w)
    y = min(max(round(cy - h / 2), 0), frame_height - h)
    return Region(x, y, w, h)


@dataclass
class LookController:
    """Holds the crop the model asked for until a unit takes it, and the view the next point commands refer to."""

    config: LookConfig = LookConfig()
    _crop: Image.Image | None = None
    _region: Region | None = None
    _source: FrameRef | None = None
    _image: Image.Image | None = None
    _age: int = 0
    _chain: int = 0
    _fallback: tuple[dict, FrameRef, Image.Image] | None = None
    dropped: int = 0
    looks: list[dict] = field(default_factory=list)

    def handle(self, update: dict, image: Image.Image, ref: FrameRef) -> dict | None:
        """Takes every update the parser produced for a unit; returns the one to send on, or None when it was consumed here."""
        if update.get("fallback"):
            return {k: v for k, v in update.items() if k != "fallback"}
        if update["op"] == "look":
            self.look(update, image, ref)
            return None
        if update["op"] == "ready" and update["command"]["type"] in POINT_TYPES:
            if self.config.refine and self._region is None:
                command = update["command"]
                x, y = command["at"] if "at" in command else (command["x"]["absolute"], command["y"]["absolute"])
                if self.look({"center": [x, y], "size": None}, image, ref) is not None:
                    self._fallback = ({**update, "fallback": True}, ref, image)
                    return None
            self.clear()
        return update

    def look(self, update: dict, image: Image.Image, ref: FrameRef) -> Region | None:
        """Handle a `look` update decided from `image` (the frame described by `ref`). Returns the region, or None when dropped."""
        if self._chain >= self.config.max_chain:
            self.dropped += 1
            return None
        cx, cy = update["center"]
        region = crop_region(image.width, image.height, cx, cy, update.get("size"), self.config)
        self._crop = image.crop((region.x, region.y, region.x + region.w, region.y + region.h))
        self._region = region
        self._source = ref
        self._image = image
        self._age = 0
        self._chain += 1
        self.looks.append({"center": update["center"], "size": update.get("size"), "region": [region.x, region.y, region.w, region.h]})
        return region

    def take_crops(self) -> list[Image.Image]:
        """The crop for the unit about to be prefilled, once."""
        crop, self._crop = self._crop, None
        return [crop] if crop is not None else []

    def view(self, ref: FrameRef, image: Image.Image) -> tuple[FrameRef, Image.Image]:
        """The frame a unit's commands are decided from, as the parser must see it: while a crop is the model's latest
        picture that is the frame the crop was cut from, with the parser mapping the grid through the crop."""
        if self._region is None or self._source is None or self._image is None:
            return ref, image
        return replace(self._source, region=self._region), self._image

    def awaiting(self) -> bool:
        return self._region is not None

    def take_note(self) -> str:
        return self.config.note if self._crop is not None else ""

    def unit_done(self) -> tuple[dict, FrameRef, Image.Image] | None:
        """Ends a unit. Returns the point command to send as it was first written when no second one came in time."""
        if self._region is None or self._crop is not None:
            return None
        self._age += 1
        if self._age < self.config.ttl_units:
            return None
        fallback = self._fallback
        self.clear()
        return fallback

    def clear(self) -> None:
        self._region = self._source = self._crop = self._image = self._fallback = None
        self._age = self._chain = 0
