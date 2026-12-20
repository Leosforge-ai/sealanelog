"""One privacy filter for every intake path: Digitraffic, BarentsWatch, Kystverket, Open Waters,
replay.

SeaLaneLog holds no personal data, so the following never reach Bronze, the live store, the
WebSocket stream, the API or the lake: Class B transponders (AIS messages 18, 19 and 24),
military (35), sailing (36) and leisure (37) craft, non-vessel MMSIs (aids to navigation, SAR,
beacons) and every MMSI on ``mmsi_blocklist``. The ship-type rules are the ones the historical
backfill uses (``historical_backfill.exclusion_reason``).

A vessel whose ship type is still unknown is held back in memory only (see
``LiveStore.held``) until static data confirms that it is not excluded.
Drops are counted per rule and never logged per MMSI.
"""

from collections import Counter
from collections.abc import Iterable

from app.ingestion.historical_backfill import exclusion_reason

# Value for an f-string SQL fragment: rows of blocklisted MMSIs, for API queries and exports.
BLOCKLIST_SQL = "SELECT mmsi FROM mmsi_blocklist"
RULES = ("blocklist", "not_a_vessel", "class_b", "military", "leisure")
# AIS message ids sent only by Class B transponders (24 = Class B static data, parts A and B).
CLASS_B_MESSAGES = frozenset({18, 19, 24})


class PrivacyFilter:
    def __init__(self, blocklist: Iterable[int] = ()):
        self.blocked: set[int] = set(blocklist)
        # MMSIs a feed identified as Class B. Feeds without a class flag (Digitraffic) are
        # covered once any other feed or message has shown the MMSI to be Class B.
        self.class_b: set[int] = set()
        # MMSIs whose static data showed a military, sailing or leisure ship type.
        self.excluded: dict[int, str] = {}
        self.dropped: Counter[str] = Counter()
        self.held = 0

    def evaluate(
        self, mmsi: int, *, ship_type: int | None = None, class_b: bool = False
    ) -> str | None:
        """Return the rule that excludes this message, counting it, or None to let it pass."""
        if class_b:
            self.class_b.add(mmsi)
        reason = (
            "blocklist" if mmsi in self.blocked
            else exclusion_reason(
                ship_type=ship_type,
                mmsi=mmsi,
                mobile="Class B" if class_b or mmsi in self.class_b else None,
            )
            or self.excluded.get(mmsi)
        )
        if reason in ("military", "leisure") and ship_type is not None:
            self.excluded[mmsi] = reason
        if reason:
            self.dropped[reason] += 1
        return reason

    def metrics(self) -> dict[str, int]:
        return {**{rule: self.dropped[rule] for rule in RULES}, "held_unknown_type": self.held}
