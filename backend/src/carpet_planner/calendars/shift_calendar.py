"""Pure-Python shift calendar model for pausing work across non-working slots."""

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class ShiftCalendar:
    """Discrete-slot working calendar over a fixed planning horizon."""

    working_slots: tuple[bool, ...]

    def __post_init__(self) -> None:
        if not self.working_slots:
            raise ValueError("working_slots must not be empty")

    @property
    def horizon(self) -> int:
        """Total number of discrete slots in the planning horizon."""
        return len(self.working_slots)

    @property
    def total_working_slots(self) -> int:
        """Number of working slots available across the horizon."""
        return sum(1 for w in self.working_slots if w)

    @classmethod
    def from_daily_hours(cls, days: int, shift_hours: Iterable[int]) -> "ShiftCalendar":
        """Build a 24-hour-per-day calendar from repeating daily working hour indices."""
        if days <= 0:
            raise ValueError("days must be positive")
        hours_set = set(shift_hours)
        if not hours_set:
            raise ValueError("shift_hours must not be empty")
        if any(h < 0 or h >= 24 for h in hours_set):
            raise ValueError("shift_hours must contain integers in range 0..23")

        horizon = 24 * days
        slots = tuple((t % 24) in hours_set for t in range(horizon))
        return cls(working_slots=slots)

    def build_end_table(self, work_units: int) -> list[int]:
        """Compute completion slot for each start slot assuming work pauses off-shift.

        Returns a list of length ``horizon`` where ``table[s]`` is the completion slot
        when a job of ``work_units`` starts at slot ``s``, or ``horizon + 1`` if ``s``
        is non-working or insufficient working slots remain before the horizon ends.
        """
        if work_units <= 0:
            raise ValueError("work_units must be positive")

        horizon = self.horizon
        invalid_end = horizon + 1
        table: list[int] = []

        for start in range(horizon):
            if not self.working_slots[start]:
                table.append(invalid_end)
                continue

            left = work_units
            t = start
            while left > 0 and t < horizon:
                if self.working_slots[t]:
                    left -= 1
                t += 1

            table.append(t if left == 0 else invalid_end)

        return table
