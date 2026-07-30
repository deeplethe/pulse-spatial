/-
Copyright 2026 PULSE contributors.
Licensed under the Apache License, Version 2.0.

Proof-checked algebra for conjunctive guard conditions over membership bits.

A duration-qualified rule denotes a condition with a lifetime rather than an
event to be matched: a monitor starts when the condition flips false to true and
is cancelled when it flips back.  This module states that reading and proves the
three claims the implementation relies on.

* Conservativity.  A single positive atom starts exactly on an `enters`
  crossing and a single negated atom exactly on a `leaves` crossing, so a rule
  written before conditions existed keeps its meaning.
* Joint clock soundness.  Sampling one member changes only that member's bits,
  so a condition not mentioning it cannot flip.  This is what licenses the
  implementation's restriction of re-evaluation to mentioning conditions.
* Cancellation.  Any single conjunct going false takes the conjunction with it,
  which is why either signal recovering cancels a composite monitor.

Geometry stays abstract here exactly as it does in Core: a condition reads
membership bits and never inspects a position.
-/

import PulseFormal.Core
import PulseFormal.Monitors

namespace PulseFormal

/-- Membership bits for one subject: which member sits in which zone.  This is
the multi-signal counterpart of `Env.membership`, with the value and the
geometry both abstracted away. -/
abbrev Assignment := Id → Id → Bool

structure Atom where
  member : Id
  zone : Id
  negated : Bool
  deriving DecidableEq, Repr

def Atom.eval (a : Atom) (σ : Assignment) : Bool :=
  if a.negated then !(σ a.member a.zone) else σ a.member a.zone

/-- A conjunction of atoms.  The empty conjunction is vacuously true; the
surface language rejects it, but nothing here depends on that. -/
abbrev Condition := List Atom

def evalCondition (c : Condition) (σ : Assignment) : Bool :=
  c.all (fun a => Atom.eval a σ)

def mentions (c : Condition) (m : Id) : Bool :=
  c.any (fun a => a.member == m)

/-- Sampling member `m` leaves every other member's bits untouched.  This is the
sample-and-hold policy stated as a frame condition. -/
def UpdatesOnly (σ σ' : Assignment) (m : Id) : Prop :=
  ∀ n z, n ≠ m → σ n z = σ' n z

def Starts (c : Condition) (σ σ' : Assignment) : Prop :=
  evalCondition c σ = false ∧ evalCondition c σ' = true

def Cancels (c : Condition) (σ σ' : Assignment) : Prop :=
  evalCondition c σ = true ∧ evalCondition c σ' = false

instance (c : Condition) (σ σ' : Assignment) : Decidable (Starts c σ σ') := by
  unfold Starts; infer_instance

instance (c : Condition) (σ σ' : Assignment) : Decidable (Cancels c σ σ') := by
  unfold Cancels; infer_instance

/-! ### Conservativity -/

/-- A positive single atom becomes true exactly on an `enters` crossing. -/
theorem starts_positive_iff_enters (m z : Id) (σ σ' : Assignment) :
    Starts [{ member := m, zone := z, negated := false }] σ σ' ↔
      (σ m z = false ∧ σ' m z = true) := by
  simp [Starts, evalCondition, Atom.eval]

/-- A negated single atom becomes true exactly on a `leaves` crossing.  Together
with the previous theorem this is the sense in which conditions generalize the
previous crossing-driven lifecycle without changing it. -/
theorem starts_negated_iff_leaves (m z : Id) (σ σ' : Assignment) :
    Starts [{ member := m, zone := z, negated := true }] σ σ' ↔
      (σ m z = true ∧ σ' m z = false) := by
  simp [Starts, evalCondition, Atom.eval]

/-- The cancellation direction of the same correspondence. -/
theorem cancels_negated_iff_enters (m z : Id) (σ σ' : Assignment) :
    Cancels [{ member := m, zone := z, negated := true }] σ σ' ↔
      (σ m z = false ∧ σ' m z = true) := by
  simp [Cancels, evalCondition, Atom.eval]

/-! ### Joint clock soundness -/

theorem atom_eval_stable
    {a : Atom} {σ σ' : Assignment} {m : Id}
    (updates : UpdatesOnly σ σ' m)
    (absent : (a.member == m) = false) :
    Atom.eval a σ = Atom.eval a σ' := by
  have different : a.member ≠ m := by
    intro same
    rw [same] at absent
    simp at absent
  have bits : σ a.member a.zone = σ' a.member a.zone :=
    updates a.member a.zone different
  simp [Atom.eval, bits]

/-- A condition that does not mention the sampled member keeps its value.  The
implementation re-evaluates only mentioning conditions; this is why that is
sound rather than an optimisation that could miss a flip. -/
theorem evalCondition_stable_of_not_mentions
    {c : Condition} {σ σ' : Assignment} {m : Id}
    (updates : UpdatesOnly σ σ' m) :
    mentions c m = false → evalCondition c σ = evalCondition c σ' := by
  induction c with
  | nil => intro _; rfl
  | cons a rest inductionHypothesis =>
      intro absent
      simp only [mentions, List.any_cons, Bool.or_eq_false_iff] at absent
      have head := atom_eval_stable updates absent.1
      have tail := inductionHypothesis absent.2
      simp only [evalCondition, List.all_cons] at tail ⊢
      rw [head, tail]

/-! #### Derived members widen the frame

Once a member can be computed from others, sampling one member also refreshes
everything derived from it, and `UpdatesOnly` no longer describes what a sample
does.  The frame condition therefore quantifies over the set of touched
members -- the sampled one together with its dependency closure -- and the
implementation skips a condition only when it reads none of them. -/

def UpdatesOutside (σ σ' : Assignment) (touched : List Id) : Prop :=
  ∀ n z, n ∉ touched → σ n z = σ' n z

/-- Sampling one member is the singleton case, so the general statement below
subsumes the original rather than replacing it. -/
theorem updatesOnly_iff_outside_singleton (σ σ' : Assignment) (m : Id) :
    UpdatesOnly σ σ' m ↔ UpdatesOutside σ σ' [m] := by
  constructor
  · intro only n z absent
    exact only n z (by simpa using absent)
  · intro outside n z different
    exact outside n z (by simpa using different)

/-- What the runtime computes: does this condition read any touched member. -/
def mentionsAny (c : Condition) (touched : List Id) : Bool :=
  touched.any (fun m => mentions c m)

theorem not_mentionsAny_forall
    {c : Condition} {touched : List Id}
    (absent : mentionsAny c touched = false) :
    ∀ a ∈ c, a.member ∉ touched := by
  intro a present inside
  have reads : mentions c a.member = true :=
    List.any_eq_true.mpr ⟨a, present, by simp⟩
  have touched_true : mentionsAny c touched = true :=
    List.any_eq_true.mpr ⟨a.member, inside, reads⟩
  rw [absent] at touched_true
  exact Bool.noConfusion touched_true

/-- A condition reading no touched member keeps its value.  This is what makes
the runtime's dependency-closure skip sound once derivations exist. -/
theorem evalCondition_stable_outside
    {c : Condition} {σ σ' : Assignment} {touched : List Id}
    (updates : UpdatesOutside σ σ' touched)
    (absent : ∀ a ∈ c, a.member ∉ touched) :
    evalCondition c σ = evalCondition c σ' := by
  induction c with
  | nil => rfl
  | cons a rest inductionHypothesis =>
      have head : Atom.eval a σ = Atom.eval a σ' := by
        have bits := updates a.member a.zone (absent a (by simp))
        simp [Atom.eval, bits]
      have tail := inductionHypothesis (fun x member => absent x (by simp [member]))
      simp only [evalCondition, List.all_cons] at tail ⊢
      rw [head, tail]

theorem no_flip_outside
    {c : Condition} {σ σ' : Assignment} {touched : List Id}
    (updates : UpdatesOutside σ σ' touched)
    (absent : mentionsAny c touched = false) :
    ¬ Starts c σ σ' ∧ ¬ Cancels c σ σ' := by
  have stable :=
    evalCondition_stable_outside updates (not_mentionsAny_forall absent)
  constructor
  · rintro ⟨before, after⟩
    rw [stable, after] at before
    exact Bool.noConfusion before
  · rintro ⟨before, after⟩
    rw [stable, after] at before
    exact Bool.noConfusion before

/-- Consequently such a sample neither starts nor cancels the condition. -/
theorem no_flip_of_not_mentions
    {c : Condition} {σ σ' : Assignment} {m : Id}
    (updates : UpdatesOnly σ σ' m)
    (absent : mentions c m = false) :
    ¬ Starts c σ σ' ∧ ¬ Cancels c σ σ' := by
  have stable := evalCondition_stable_of_not_mentions updates absent
  constructor
  · rintro ⟨before, after⟩
    rw [stable, after] at before
    exact Bool.noConfusion before
  · rintro ⟨before, after⟩
    rw [stable, after] at before
    exact Bool.noConfusion before

/-! ### Cancellation and start obligations -/

/-- One false conjunct makes the conjunction false. -/
theorem evalCondition_false_of_atom_false
    {c : Condition} {a : Atom} {σ : Assignment}
    (member : a ∈ c)
    (dropped : Atom.eval a σ = false) :
    evalCondition c σ = false := by
  induction c with
  | nil => cases member
  | cons b rest inductionHypothesis =>
      rcases List.mem_cons.mp member with rfl | tail
      · simp [evalCondition, dropped]
      · have rest_false := inductionHypothesis tail
        simp only [evalCondition, List.all_cons] at rest_false ⊢
        rw [rest_false]
        simp

/-- Any conjunct going false cancels a holding condition.  This is the property
behind "either signal recovering cancels the monitor". -/
theorem cancels_of_atom_false
    {c : Condition} {a : Atom} {σ σ' : Assignment}
    (held : evalCondition c σ = true)
    (member : a ∈ c)
    (dropped : Atom.eval a σ' = false) :
    Cancels c σ σ' :=
  ⟨held, evalCondition_false_of_atom_false member dropped⟩

/-- A start obliges every conjunct, which is why no single signal can trigger a
composite rule on its own. -/
theorem starts_requires_every_atom
    {c : Condition} {σ σ' : Assignment}
    (starts : Starts c σ σ') :
    ∀ a ∈ c, Atom.eval a σ' = true := by
  intro a member
  exact List.all_eq_true.mp starts.2 a member

/-- A sample that changes nothing observable cannot start a condition. -/
theorem no_start_without_change (c : Condition) (σ : Assignment) :
    ¬ Starts c σ σ := by
  rintro ⟨before, after⟩
  rw [after] at before
  exact Bool.noConfusion before

/-- Starting and cancelling are mutually exclusive at one sample, because both
constrain the same prior value in opposite directions.

This is stronger than the ordering the implementation documents.  Cancellation
runs before creation there, but no rule can be subject to both at one sample, so
the outcome does not depend on that order.  The order is a readability choice,
not a correctness condition. -/
theorem starts_cancels_exclusive (c : Condition) (σ σ' : Assignment) :
    ¬ (Starts c σ σ' ∧ Cancels c σ σ') := by
  rintro ⟨⟨before, _⟩, ⟨held, _⟩⟩
  rw [before] at held
  exact Bool.noConfusion held

/-! ### Lifecycle for condition-driven rules -/

structure ConditionRule where
  name : Id
  subject : Id
  region : Id
  condition : Condition
  fromState : Id
  toState : Id
  duration : Time
  deriving DecidableEq, Repr

def CompositeTriggered
    (state : RuleState) (rule : ConditionRule) (σ σ' : Assignment) : Prop :=
  state rule.subject = rule.fromState ∧ Starts rule.condition σ σ'

instance
    (state : RuleState) (rule : ConditionRule) (σ σ' : Assignment) :
    Decidable (CompositeTriggered state rule σ σ') := by
  unfold CompositeTriggered; infer_instance

def compositeMonitor (rule : ConditionRule) (time : Time) : Monitor :=
  { name := rule.name
    subject := rule.subject
    region := rule.region
    deadline := time + rule.duration }

def startComposite :
    RuleState → List ConditionRule → Assignment → Assignment → Time →
      List Monitor
  | _, [], _, _, _ => []
  | state, rule :: rest, σ, σ', time =>
      if CompositeTriggered state rule σ σ' then
        compositeMonitor rule time :: startComposite state rest σ σ' time
      else
        startComposite state rest σ σ' time

theorem startComposite_characterization
    {state : RuleState} {rules : List ConditionRule} {σ σ' : Assignment}
    {time : Time} {monitor : Monitor}
    (present : monitor ∈ startComposite state rules σ σ' time) :
    ∃ rule ∈ rules,
      CompositeTriggered state rule σ σ' ∧ monitor = compositeMonitor rule time := by
  induction rules with
  | nil => simp [startComposite] at present
  | cons rule rest inductionHypothesis =>
      by_cases triggered : CompositeTriggered state rule σ σ'
      · simp only [startComposite, if_pos triggered, List.mem_cons] at present
        rcases present with rfl | present
        · exact ⟨rule, by simp, triggered, rfl⟩
        · obtain ⟨candidate, member, applies, same⟩ := inductionHypothesis present
          exact ⟨candidate, by simp [member], applies, same⟩
      · simp only [startComposite, if_neg triggered] at present
        obtain ⟨candidate, member, applies, same⟩ := inductionHypothesis present
        exact ⟨candidate, by simp [member], applies, same⟩

/-- The deadline is measured from the sample that completed the conjunction,
not from the earlier sample of whichever signal moved first. -/
theorem startComposite_deadline_exact
    {state : RuleState} {rules : List ConditionRule} {σ σ' : Assignment}
    {time : Time} {monitor : Monitor}
    (present : monitor ∈ startComposite state rules σ σ' time) :
    ∃ rule ∈ rules,
      Starts rule.condition σ σ' ∧
      monitor.name = rule.name ∧
      monitor.subject = rule.subject ∧
      monitor.deadline = time + rule.duration := by
  obtain ⟨rule, member, triggered, rfl⟩ := startComposite_characterization present
  exact ⟨rule, member, triggered.2, rfl, rfl, rfl⟩

/-- A started monitor's source-state guard held at the sample. -/
theorem startComposite_guard_holds
    {state : RuleState} {rules : List ConditionRule} {σ σ' : Assignment}
    {time : Time} {monitor : Monitor}
    (present : monitor ∈ startComposite state rules σ σ' time) :
    ∃ rule ∈ rules,
      state rule.subject = rule.fromState ∧ monitor = compositeMonitor rule time := by
  obtain ⟨rule, member, triggered, same⟩ := startComposite_characterization present
  exact ⟨rule, member, triggered.1, same⟩

def PositiveConditionDurations (rules : List ConditionRule) : Prop :=
  ∀ rule ∈ rules, 0 < rule.duration

theorem startComposite_future
    {state : RuleState} {rules : List ConditionRule} {σ σ' : Assignment}
    {time : Time}
    (positive : PositiveConditionDurations rules) :
    FutureDeadlines (startComposite state rules σ σ' time) time := by
  intro monitor present
  obtain ⟨rule, member, _, rfl⟩ := startComposite_characterization present
  simp only [compositeMonitor]
  exact Nat.lt_add_of_pos_right (positive rule member)

theorem startComposite_length_le
    (state : RuleState) (rules : List ConditionRule) (σ σ' : Assignment)
    (time : Time) :
    (startComposite state rules σ σ' time).length ≤ rules.length := by
  induction rules with
  | nil => simp [startComposite]
  | cons rule rest inductionHypothesis =>
      by_cases triggered : CompositeTriggered state rule σ σ' <;>
        simp [startComposite, triggered]
      · exact inductionHypothesis
      · exact Nat.le_trans inductionHypothesis (Nat.le_succ _)

/-- Sampling a member no rule mentions starts nothing.  This lifts the frame
property to the lifecycle: the implementation may skip such rules entirely. -/
theorem startComposite_empty_of_not_mentions
    {state : RuleState} {rules : List ConditionRule} {σ σ' : Assignment}
    {time : Time} {m : Id}
    (updates : UpdatesOnly σ σ' m)
    (absent : ∀ rule ∈ rules, mentions rule.condition m = false) :
    startComposite state rules σ σ' time = [] := by
  induction rules with
  | nil => rfl
  | cons rule rest inductionHypothesis =>
      have head : ¬ CompositeTriggered state rule σ σ' := by
        intro triggered
        exact (no_flip_of_not_mentions updates (absent rule (by simp))).1 triggered.2
      simp only [startComposite, if_neg head]
      exact inductionHypothesis (fun r member => absent r (by simp [member]))

/-- The same statement once derived members widen what a sample touches.  This
is the version that covers the implementation, which skips a rule when its
condition reads nothing in the sampled member's dependency closure. -/
theorem startComposite_empty_outside
    {state : RuleState} {rules : List ConditionRule} {σ σ' : Assignment}
    {time : Time} {touched : List Id}
    (updates : UpdatesOutside σ σ' touched)
    (absent : ∀ rule ∈ rules, mentionsAny rule.condition touched = false) :
    startComposite state rules σ σ' time = [] := by
  induction rules with
  | nil => rfl
  | cons rule rest inductionHypothesis =>
      have head : ¬ CompositeTriggered state rule σ σ' := by
        intro triggered
        exact (no_flip_outside updates (absent rule (by simp))).1 triggered.2
      simp only [startComposite, if_neg head]
      exact inductionHypothesis (fun r member => absent r (by simp [member]))

end PulseFormal
