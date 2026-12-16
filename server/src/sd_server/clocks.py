import time
from collections.abc import Callable

from .protocol import NTP_UNIX_OFFSET_SECONDS

BASIS_SENDER_REPORT = "sender_report"
BASIS_ESTIMATE = "estimate"


def ntp64_to_unix(ntp: int) -> float:
    return (ntp >> 32) + (ntp & 0xFFFFFFFF) / (1 << 32) - NTP_UNIX_OFFSET_SECONDS


def unix_to_ntp_ms(unix: float) -> int:
    return round((unix + NTP_UNIX_OFFSET_SECONDS) * 1000)


def _signed32(value: int) -> int:
    value &= 0xFFFFFFFF
    return value - (1 << 32) if value >= 1 << 31 else value


class RtpClock:
    """Maps one RTP stream's media time to the sender's wall clock.

    Media time `pts` counts RTP ticks since the first frame aiortc delivered, so the absolute RTP
    timestamp is `origin + pts` modulo 2**32. The sender's wall clock is the clock of the Mac that
    captured the frame, the clock `LiveActionGate` compares against.

    With an RTCP Sender Report, which pairs an RTP timestamp with the sender's NTP time, the mapping
    is exact up to the sender's clock quality (basis `sender_report`). Before the first report the
    only information is when frames reached this server, so capture time is estimated as the
    smallest `arrival - media time` seen (basis `estimate`). That estimate carries the whole
    difference between the two machines' clocks plus the path delay, and is only usable when both
    clocks are synchronised.

    Not thread safe: the writers (`set_origin`, `note_*`) run on the event loop. Readers on other
    threads only see consistent values because each field is replaced whole.
    """

    def __init__(self, clock_rate: int, wall: Callable[[], float] = time.time):
        self.clock_rate = clock_rate
        self.origin: int | None = None
        self._wall = wall
        self._report: tuple[float, int] | None = None
        self._report_arrival: float | None = None
        self._arrival_offset: float | None = None
        self.reports = 0

    @property
    def has_report(self) -> bool:
        return self._report is not None

    def set_origin(self, origin: int) -> None:
        if self.origin is None:
            self.origin = origin & 0xFFFFFFFF

    def note_sender_report(self, ntp: int, rtp_timestamp: int) -> None:
        self._report = (ntp64_to_unix(ntp), rtp_timestamp & 0xFFFFFFFF)
        self._report_arrival = self._wall()
        self.reports += 1

    def note_arrival(self, pts: int, wall: float) -> None:
        offset = wall - pts / self.clock_rate
        if self._arrival_offset is None or offset < self._arrival_offset:
            self._arrival_offset = offset

    def capture_unix(self, pts: int) -> tuple[float, str] | None:
        report = self._report
        if report is not None and self.origin is not None:
            unix, rtp = report
            return unix + _signed32(self.origin + pts - rtp) / self.clock_rate, BASIS_SENDER_REPORT
        if self._arrival_offset is not None:
            return self._arrival_offset + pts / self.clock_rate, BASIS_ESTIMATE
        return None

    def offset_estimate(self) -> float | None:
        """Sender wall clock minus this server's wall clock, in seconds, from the last Sender Report.

        Includes the one-way path delay of the report, so it reads lower than the true clock offset by that delay.
        """
        if self._report is None or self._report_arrival is None:
            return None
        return self._report[0] - self._report_arrival
