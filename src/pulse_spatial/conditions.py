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


def _link_type():
    # Imported lazily: `model` imports this module for its predicates.
    from .model import Link

    return Link


@dataclass(frozen=True, slots=True)
class Atom:
    """One membership test, optionally negated.

    ``path`` is a sequence of relations to follow from the subject before
    reading ``member``, so a rule about one object can read another's signal.
    An empty path is the subject itself, which is what every atom was before
    relations existed.
    """

    member: str
    zone: str
    predicate: str = CROSSING_PREDICATE
    negated: bool = False
    path: tuple[str, ...] = ()

    def render(self) -> str:
        target = ".".join((*self.path, self.member))
        text = f"{self.predicate}({target}, {self.zone})"
        return f"not {text}" if self.negated else text

    def resolve(self, world, subject: str) -> str | None:
        """Follow the path, returning the subject the member is read from.

        A broken link gives ``None`` rather than an error: the atom is then
        false, matching how a missing value is treated.
        """

        link_type = _link_type()
        target = subject
        for step in self.path:
            link = world.values.get((target, step))
            if not isinstance(link, link_type):
                return None
            target = link.target
        return target

    def slot(self, world, subject: str) -> tuple[str, str] | None:
        """Return the ``(subject, member)`` this atom reads, if it resolves."""

        target = self.resolve(world, subject)
        return None if target is None else (target, self.member)

    def evaluate(self, world, subject: str) -> bool:
        target = self.resolve(world, subject)
        if target is None:
            return False
        value = world.values.get((target, self.member))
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
            # A zone with a deadband is stateful, so the bit the condition reads
            # is the one the runtime is holding rather than a fresh computation
            # from the value; otherwise the two would disagree at the boundary.
            held = membership(
                value,
                zone.spec,
                self.predicate,
                world.held_bit(target, self.member, self.zone),
            )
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

    def reads(self, world, subject: str) -> frozenset[tuple[str, str]]:
        """Return every ``(subject, member)`` slot this condition reads.

        Path-free atoms resolve to the subject itself, so for a condition with
        no relations this is exactly ``{(subject, m) for m in members}`` and the
        runtime's filter is unchanged. Relations are what make it wider.
        """

        slots = (atom.slot(world, subject) for atom in self.atoms)
        return frozenset(slot for slot in slots if slot is not None)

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
