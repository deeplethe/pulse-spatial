"""Conjunctive conditions over membership bits.

A duration-qualified rule has always been a condition that must hold for a
while.  ``leaves(x, Z) for 10 min`` starts a monitor when ``x`` stops being
covered by ``Z`` and cancels it when ``x`` is covered again, which is exactly
"the condition ``not coveredBy(x, Z)`` became true, and must stay true".

Writing that out makes the generalization to several signals fall out: a
condition is a conjunction of membership atoms, the monitor starts when the
conjunction flips false to true, and an inverse flip cancels it.  A single-atom
condition reproduces the previous behaviour exactly, which is why the change is
conservative.

Joint clock policy
------------------

Signals are sampled independently and each one holds its last value between its
own samples.  A condition is therefore re-evaluated whenever *any* signal it
mentions is sampled, against the new value of that signal and the held values
of the others.  Only conditions mentioning the sampled member can flip, so the
re-evaluation is restricted to those.

An atom whose signal has no value yet, or whose zone cannot be evaluated
against that signal, is false -- including when the atom is negated.  Without
that rule a subject with no position would satisfy ``leaves(...)`` and fire
spurious events.
"""

from __future__ import annotations

from dataclasses import dataclass

from .domains import CROSSING_PREDICATE, DomainError, domain_for_value, membership


@dataclass(frozen=True, slots=True)
class Atom:
    """One membership test, optionally negated."""

    member: str
    zone: str
    predicate: str = CROSSING_PREDICATE
    negated: bool = False

    def render(self) -> str:
        text = f"{self.predicate}({self.member}, {self.zone})"
        return f"not {text}" if self.negated else text

    def evaluate(self, world, subject: str) -> bool:
        value = world.values.get((subject, self.member))
        if value is None:
            return False
        zone = world.zones.get(self.zone)
        if zone is None:
            return False
        try:
            domain = domain_for_value(value)
        except DomainError:
            return False
        if not domain.zone_applies(value, zone.spec):
            return False
        try:
            held = membership(value, zone.spec, self.predicate)
        except DomainError:
            return False
        return not held if self.negated else held


@dataclass(frozen=True, slots=True)
class Condition:
    """A conjunction of atoms.  An empty conjunction is vacuously true."""

    atoms: tuple[Atom, ...]

    def __post_init__(self) -> None:
        if not self.atoms:
            raise ValueError("A condition requires at least one atom")

    @property
    def members(self) -> frozenset[str]:
        return frozenset(atom.member for atom in self.atoms)

    @property
    def zones(self) -> tuple[str, ...]:
        return tuple(atom.zone for atom in self.atoms)

    def mentions(self, member: str) -> bool:
        return member in self.members

    def render(self) -> str:
        return " and ".join(atom.render() for atom in self.atoms)

    def evaluate(self, world, subject: str) -> bool:
        return all(atom.evaluate(world, subject) for atom in self.atoms)


def crossing_condition(member: str, zone: str, entering: bool) -> Condition:
    """Return the condition a legacy ``enters``/``leaves`` rule stands for.

    ``enters`` is "is covered by the zone" and ``leaves`` is its negation, so a
    flip of this condition coincides with the crossing that used to drive the
    monitor directly.
    """

    return Condition((Atom(member, zone, CROSSING_PREDICATE, negated=not entering),))
