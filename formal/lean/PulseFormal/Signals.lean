/-
Copyright 2026 PULSE contributors.
Licensed under the Apache License, Version 2.0.

Executable multi-signal kernel for condition-driven rules.

`Integrated` composes the Core clock with position crossings, so it models one
spatial signal per subject.  This module is its counterpart one level up: it
runs directly on membership bits, which is the level at which the conjunctive
guard semantics is defined and the level at which the Python runtime's monitor
lifecycle operates.

A sample replaces one member's bits, fires due timers first, cancels monitors
whose condition stopped holding, starts monitors whose condition began holding
against the pre-immediate state, and only then applies immediate rules.  That
is the same order the implementation documents.
-/

import PulseFormal.Conditions

namespace PulseFormal

/-- Replace one member's membership bits, leaving every other member alone. -/
def updateMember (σ : Assignment) (m : Id) (bits : Id → Bool) : Assignment :=
  fun n z => if n = m then bits z else σ n z

/-- A sample is a frame-preserving update, which is what connects this
executable model to `evalCondition_stable_of_not_mentions`. -/
theorem updateMember_updatesOnly (σ : Assignment) (m : Id) (bits : Id → Bool) :
    UpdatesOnly σ (updateMember σ m bits) m := by
  intro n z different
  simp [updateMember, different]

/-- Replace the bits of every touched member at once.

A sample refreshes the member sampled *and* everything derived from it, so the
executable model updates a set rather than a single member.  `updateMember` is
the singleton case. -/
def updateTouched (σ : Assignment) (touched : List Id) (bits : Id → Id → Bool) :
    Assignment :=
  fun n z => if n ∈ touched then bits n z else σ n z

theorem updateTouched_updatesOutside
    (σ : Assignment) (touched : List Id) (bits : Id → Id → Bool) :
    UpdatesOutside σ (updateTouched σ touched bits) touched := by
  intro n z absent
  simp [updateTouched, absent]

/-- The single-member sample is the singleton touched set, so generalizing the
kernel does not change what it did before. -/
theorem updateTouched_singleton (σ : Assignment) (m : Id) (bits : Id → Bool) :
    updateTouched σ [m] (fun _ z => bits z) = updateMember σ m bits := by
  funext n z
  by_cases same : n = m
  · simp [updateTouched, updateMember, same]
  · simp [updateTouched, updateMember, same]

structure SignalEnv where
  durationRules : List ConditionRule
  immediateRules : List ConditionRule

structure SignalConfig where
  assignment : Assignment
  states : RuleState
  pending : List Monitor
  clock : Time

inductive SignalOutcome where
  | ok (config : SignalConfig) (trace : List Event)
  | error (source : SignalConfig)

def conditionRuleFor : List ConditionRule → Id → Option ConditionRule
  | [], _ => none
  | rule :: rest, name =>
      if rule.name = name then some rule else conditionRuleFor rest name

def applyDueConditionMonitor
    (state : RuleState) (rules : List ConditionRule) (monitor : Monitor) :
    RuleState :=
  match conditionRuleFor rules monitor.name with
  | none => state
  | some rule =>
      if state rule.subject = rule.fromState then
        updateRuleState state rule.subject rule.toState
      else
        state

def applyDueConditionMonitors
    (state : RuleState) (rules : List ConditionRule) (monitors : List Monitor) :
    RuleState :=
  monitors.foldl
    (fun current monitor => applyDueConditionMonitor current rules monitor) state

/-- Drop monitors whose condition stopped holding.  A monitor with no matching
rule is retained; the well-formed configurations produced here never have one. -/
def cancelComposite
    (pending : List Monitor) (rules : List ConditionRule) (σ σ' : Assignment) :
    List Monitor :=
  pending.filter fun monitor =>
    match conditionRuleFor rules monitor.name with
    | none => true
    | some rule => decide (¬ Cancels rule.condition σ σ')

def CompositeImmediateFires
    (state : RuleState) (rule : ConditionRule) (σ σ' : Assignment) : Prop :=
  state rule.subject = rule.fromState ∧ Starts rule.condition σ σ'

instance
    (state : RuleState) (rule : ConditionRule) (σ σ' : Assignment) :
    Decidable (CompositeImmediateFires state rule σ σ') := by
  unfold CompositeImmediateFires; infer_instance

def applyCompositeImmediate
    (state : RuleState) (σ σ' : Assignment) (rule : ConditionRule) :
    RuleState :=
  if CompositeImmediateFires state rule σ σ' then
    updateRuleState state rule.subject rule.toState
  else
    state

def applyCompositeImmediates
    (state : RuleState) (rules : List ConditionRule) (σ σ' : Assignment) :
    RuleState :=
  rules.foldl (fun current rule => applyCompositeImmediate current σ σ' rule) state

/-- Sample a set of members at once: the sampled one and everything derived
from it.  `signalSample` below is the underived case. -/
def signalSampleTouched
    (env : SignalEnv) (x : SignalConfig) (touched : List Id)
    (bits : Id → Id → Bool) (time : Time) : SignalOutcome :=
  if time < x.clock then
    .error x
  else
    let preImmediate :=
      applyDueConditionMonitors x.states env.durationRules (due x.pending time)
    let σ := x.assignment
    let σ' := updateTouched σ touched bits
    .ok
      { assignment := σ'
        states := applyCompositeImmediates preImmediate env.immediateRules σ σ'
        pending :=
          cancelComposite (remaining x.pending time) env.durationRules σ σ' ++
            startComposite preImmediate env.durationRules σ σ' time
        clock := time }
      (dueEvents x.pending time)

def signalSample
    (env : SignalEnv) (x : SignalConfig) (m : Id) (bits : Id → Bool)
    (time : Time) : SignalOutcome :=
  signalSampleTouched env x [m] (fun _ z => bits z) time

def signalAdvance
    (env : SignalEnv) (x : SignalConfig) (time : Time) : SignalOutcome :=
  if time < x.clock then
    .error x
  else
    .ok
      { x with
        states :=
          applyDueConditionMonitors x.states env.durationRules (due x.pending time)
        pending := remaining x.pending time
        clock := time }
      (dueEvents x.pending time)

/-- Advance across a schedule of windowed-aggregate breakpoints.

Each scheduled instant runs the same step an advance already ran, and then
replaces the bits of the windowed members.  Reusing the per-step order rather
than introducing a second one is the point: a time-driven step is a
sample-driven step without the sample. -/
def signalAdvanceOver
    (env : SignalEnv) (x : SignalConfig) (windowed : List Id) :
    List (Time × (Id → Id → Bool)) → Time → SignalOutcome
  | [], target => signalAdvance env x target
  | (instant, bits) :: rest, target =>
      match signalAdvance env x instant with
      | .error source => .error source
      | .ok next trace =>
          match
            signalAdvanceOver env
              { next with assignment := updateTouched next.assignment windowed bits }
              windowed rest target with
          | .error source => .error source
          | .ok final restTrace => .ok final (trace ++ restTrace)

/-- With no breakpoint in the interval the two coincide, so adding windowed
aggregates does not change what an advance did before. -/
theorem signalAdvanceOver_nil
    (env : SignalEnv) (x : SignalConfig) (windowed : List Id) (target : Time) :
    signalAdvanceOver env x windowed [] target = signalAdvance env x target := rfl

inductive SignalAction where
  | sample (member : Id) (bits : Id → Bool) (time : Time)
  | advance (to : Time)

def signalExecute
    (env : SignalEnv) (x : SignalConfig) : SignalAction → SignalOutcome
  | .sample m bits time => signalSample env x m bits time
  | .advance time => signalAdvance env x time

def signalRun
    (env : SignalEnv) : SignalConfig → List SignalAction → SignalOutcome
  | x, [] => .ok x []
  | x, action :: rest =>
      match signalExecute env x action with
      | .error source => .error source
      | .ok next firstTrace =>
          match signalRun env next rest with
          | .error source => .error source
          | .ok final restTrace => .ok final (firstTrace ++ restTrace)

/-! ### Properties of the executable model -/

theorem signalSampleTouched_backwards_atomic
    (env : SignalEnv) (x : SignalConfig) (touched : List Id)
    (bits : Id → Id → Bool) (time : Time) (backwards : time < x.clock) :
    signalSampleTouched env x touched bits time = .error x := by
  simp [signalSampleTouched, backwards]

theorem signalSample_backwards_atomic
    (env : SignalEnv) (x : SignalConfig) (m : Id) (bits : Id → Bool)
    (time : Time) (backwards : time < x.clock) :
    signalSample env x m bits time = .error x := by
  simp [signalSample, signalSampleTouched, backwards]

/-- Sampling members that no duration rule reads starts no monitor.  This is
the executable form of the widened frame property: the runtime may skip a rule
whose condition reads nothing in the sampled member's dependency closure. -/
theorem signalSampleTouched_starts_nothing_outside
    {env : SignalEnv} {x : SignalConfig} {touched : List Id}
    {bits : Id → Id → Bool} {time : Time}
    (absent : ∀ rule ∈ env.durationRules,
      mentionsAny rule.condition touched = false) :
    startComposite
        (applyDueConditionMonitors x.states env.durationRules (due x.pending time))
        env.durationRules x.assignment
        (updateTouched x.assignment touched bits) time
      = [] :=
  startComposite_empty_outside (updateTouched_updatesOutside _ _ _) absent

theorem signalAdvance_backwards_atomic
    (env : SignalEnv) (x : SignalConfig) (time : Time)
    (backwards : time < x.clock) :
    signalAdvance env x time = .error x := by
  simp [signalAdvance, backwards]

/-- Sampling a member that no duration rule mentions starts no monitor.  With
`updateMember_updatesOnly` this is the executable form of the joint clock
frame property: the implementation may skip such rules entirely. -/
theorem signalSample_starts_nothing_of_not_mentions
    {env : SignalEnv} {x : SignalConfig} {m : Id} {bits : Id → Bool}
    {time : Time}
    (absent : ∀ rule ∈ env.durationRules, mentions rule.condition m = false) :
    startComposite
        (applyDueConditionMonitors x.states env.durationRules (due x.pending time))
        env.durationRules x.assignment (updateMember x.assignment m bits) time
      = [] :=
  startComposite_empty_of_not_mentions (updateMember_updatesOnly _ _ _) absent

/-- Monitors surviving cancellation were already pending, so a sample never
resurrects one. -/
theorem cancelComposite_subset
    {pending : List Monitor} {rules : List ConditionRule} {σ σ' : Assignment}
    {monitor : Monitor}
    (present : monitor ∈ cancelComposite pending rules σ σ') :
    monitor ∈ pending :=
  (List.mem_filter.mp present).1

theorem cancelComposite_length_le
    (pending : List Monitor) (rules : List ConditionRule) (σ σ' : Assignment) :
    (cancelComposite pending rules σ σ').length ≤ pending.length :=
  List.length_filter_le _ _

/-! ### Emission

The trace of a step is exactly the due monitors rendered as sustained events.
Everything below pins that down, including the fact that a monitor emits at most
once: `remaining` drops precisely what `due` selected. -/

theorem mem_insertMonitor (monitor candidate : Monitor) (pending : List Monitor) :
    candidate ∈ insertMonitor monitor pending ↔
      candidate = monitor ∨ candidate ∈ pending := by
  induction pending with
  | nil => simp [insertMonitor]
  | cons head rest inductionHypothesis =>
      by_cases before : monitorBefore monitor head
      · simp [insertMonitor, before]
      · rw [insertMonitor, if_neg before]
        simp only [List.mem_cons, inductionHypothesis]
        exact ⟨fun h => h.elim (fun e => Or.inr (Or.inl e))
                 (fun rest => rest.elim Or.inl (fun t => Or.inr (Or.inr t))),
               fun h => h.elim (fun e => Or.inr (Or.inl e))
                 (fun rest => rest.elim Or.inl (fun t => Or.inr (Or.inr t)))⟩

theorem mem_sortMonitors (candidate : Monitor) (pending : List Monitor) :
    candidate ∈ sortMonitors pending ↔ candidate ∈ pending := by
  unfold sortMonitors
  induction pending with
  | nil => simp
  | cons head rest inductionHypothesis =>
      simp [List.foldr_cons, mem_insertMonitor, inductionHypothesis]

/-- Every monitor selected for emission had actually reached its deadline. -/
theorem due_deadline_reached
    {pending : List Monitor} {time : Time} {monitor : Monitor}
    (present : monitor ∈ due pending time) : monitor.deadline ≤ time := by
  rw [due] at present
  have selected := (mem_sortMonitors monitor _).mp present
  simpa using (List.mem_filter.mp selected).2

/-- A due monitor is not retained, so it emits at most once. -/
theorem due_not_remaining
    {pending : List Monitor} {time : Time} {monitor : Monitor}
    (emitted : monitor ∈ due pending time) :
    monitor ∉ remaining pending time := by
  intro retained
  have reached := due_deadline_reached emitted
  have future := remaining_future retained
  exact absurd reached (Nat.not_le_of_gt future)

theorem dueEvents_are_sustained
    {pending : List Monitor} {time : Time} {event : Event}
    (present : event ∈ dueEvents pending time) : event.kind = .sustained := by
  obtain ⟨_, _, rfl⟩ := List.mem_map.mp present
  rfl

/-- An emission carries the sample time, and the deadline it reports is not in
the future of that time. -/
theorem dueEvents_effective_le_emitted
    {pending : List Monitor} {time : Time} {event : Event}
    (present : event ∈ dueEvents pending time) :
    event.emittedAt = time ∧ event.effectiveAt ≤ event.emittedAt := by
  obtain ⟨monitor, selected, rfl⟩ := List.mem_map.mp present
  exact ⟨rfl, due_deadline_reached selected⟩

theorem signalSample_trace
    {env : SignalEnv} {x : SignalConfig} {m : Id} {bits : Id → Bool}
    {time : Time} {next : SignalConfig} {trace : List Event}
    (evaluates : signalSample env x m bits time = .ok next trace) :
    trace = dueEvents x.pending time := by
  unfold signalSample signalSampleTouched at evaluates
  split at evaluates
  · exact absurd evaluates (by simp)
  · injection evaluates with _ same
    exact same.symm

theorem signalAdvance_trace
    {env : SignalEnv} {x : SignalConfig} {time : Time} {next : SignalConfig}
    {trace : List Event}
    (evaluates : signalAdvance env x time = .ok next trace) :
    trace = dueEvents x.pending time := by
  unfold signalAdvance at evaluates
  split at evaluates
  · exact absurd evaluates (by simp)
  · injection evaluates with _ same
    exact same.symm

theorem dueEvents_length_le (pending : List Monitor) (time : Time) :
    (dueEvents pending time).length ≤ pending.length := by
  simpa [dueEvents] using due_length_le pending time

/-! ### Ordering within one sample -/

/-- Cancellation precedes creation in `signalSample`, and this records that
order structurally.  Together with `starts_cancels_exclusive` it shows the order
is not load bearing: no rule can be cancelled and started by the same sample. -/
theorem signalSample_pending_decomposition
    {env : SignalEnv} {x : SignalConfig} {m : Id} {bits : Id → Bool}
    {time : Time} {next : SignalConfig} {trace : List Event}
    (evaluates : signalSample env x m bits time = .ok next trace) :
    next.pending =
      cancelComposite (remaining x.pending time) env.durationRules
          x.assignment (updateMember x.assignment m bits) ++
        startComposite
          (applyDueConditionMonitors x.states env.durationRules (due x.pending time))
          env.durationRules x.assignment (updateMember x.assignment m bits) time := by
  unfold signalSample signalSampleTouched at evaluates
  split at evaluates
  · exact absurd evaluates (by simp)
  · injection evaluates with same _
    rw [← same, updateTouched_singleton]

/-! ### The immediate pass -/

theorem applyCompositeImmediate_no_start
    {state : RuleState} {σ σ' : Assignment} {rule : ConditionRule}
    (quiet : ¬ Starts rule.condition σ σ') :
    applyCompositeImmediate state σ σ' rule = state := by
  unfold applyCompositeImmediate
  rw [if_neg]
  intro fires
  exact quiet fires.2

theorem applyCompositeImmediate_guard_fails
    {state : RuleState} {σ σ' : Assignment} {rule : ConditionRule}
    (blocked : state rule.subject ≠ rule.fromState) :
    applyCompositeImmediate state σ σ' rule = state := by
  unfold applyCompositeImmediate
  rw [if_neg]
  intro fires
  exact blocked fires.1

theorem applyCompositeImmediate_other_subject
    (state : RuleState) (σ σ' : Assignment) (rule : ConditionRule) (other : Id)
    (different : other ≠ rule.subject) :
    applyCompositeImmediate state σ σ' rule other = state other := by
  unfold applyCompositeImmediate
  split
  · simp [updateRuleState, different]
  · rfl

/-- A sample of a member no immediate rule mentions leaves every state alone. -/
theorem applyCompositeImmediates_quiet_of_not_mentions
    {state : RuleState} {rules : List ConditionRule} {σ σ' : Assignment} {m : Id}
    (updates : UpdatesOnly σ σ' m)
    (absent : ∀ rule ∈ rules, mentions rule.condition m = false) :
    applyCompositeImmediates state rules σ σ' = state := by
  induction rules generalizing state with
  | nil => rfl
  | cons rule rest inductionHypothesis =>
      have quiet : ¬ Starts rule.condition σ σ' :=
        (no_flip_of_not_mentions updates (absent rule (by simp))).1
      simp only [applyCompositeImmediates, List.foldl_cons,
        applyCompositeImmediate_no_start quiet]
      exact inductionHypothesis (fun r member => absent r (by simp [member]))

/-- The same, once derived members widen what a sample touches. -/
theorem applyCompositeImmediates_quiet_outside
    {state : RuleState} {rules : List ConditionRule} {σ σ' : Assignment}
    {touched : List Id}
    (updates : UpdatesOutside σ σ' touched)
    (absent : ∀ rule ∈ rules, mentionsAny rule.condition touched = false) :
    applyCompositeImmediates state rules σ σ' = state := by
  induction rules generalizing state with
  | nil => rfl
  | cons rule rest inductionHypothesis =>
      have quiet : ¬ Starts rule.condition σ σ' :=
        (no_flip_outside updates (absent rule (by simp))).1
      simp only [applyCompositeImmediates, List.foldl_cons,
        applyCompositeImmediate_no_start quiet]
      exact inductionHypothesis (fun r member => absent r (by simp [member]))

/-! ### Advancing time over a schedule

A windowed aggregate changes with no sample at all, when a value leaves its
window.  That is the one way a condition can flip without an action, and it is
why an advance is no longer inert on the assignment.

The instants at which it can happen are known in advance -- an entry recorded at
`t` leaves at `t + W`, and a windowed average changes slope only at a sample or
a sample plus the window -- so the runtime walks a finite schedule.  Modelling
that schedule as a list of bit updates, each touching only the windowed members,
is enough to state why walking it is sound.

Nothing here needs to know what a window is.  An advance is an update whose
touched set is the windowed members, so the frame results already proved apply
unchanged; what is new is that they compose along the schedule. -/

def advanceWindows (windowed : List Id) (σ : Assignment) :
    List (Id → Id → Bool) → Assignment
  | [] => σ
  | bits :: rest => advanceWindows windowed (updateTouched σ windowed bits) rest

/-- An advance with no breakpoint in the interval changes nothing.  This is what
licenses walking a finite schedule instead of re-evaluating continuously: away
from the scheduled instants there is nothing to re-evaluate. -/
theorem advanceWindows_nil (windowed : List Id) (σ : Assignment) :
    advanceWindows windowed σ [] = σ := rfl

/-- However long the schedule, an advance touches only windowed members. -/
theorem advanceWindows_updatesOutside
    (windowed : List Id) (σ : Assignment) (schedule : List (Id → Id → Bool)) :
    UpdatesOutside σ (advanceWindows windowed σ schedule) windowed := by
  induction schedule generalizing σ with
  | nil => intro n z _; rfl
  | cons bits rest inductionHypothesis =>
      intro n z absent
      simp only [advanceWindows]
      rw [updateTouched_updatesOutside σ windowed bits n z absent]
      exact inductionHypothesis _ n z absent

/-- A condition reading no windowed member keeps its value across an advance,
whatever happens at the scheduled instants. -/
theorem evalCondition_stable_during_advance
    {c : Condition} {σ : Assignment} {windowed : List Id}
    {schedule : List (Id → Id → Bool)}
    (absent : mentionsAny c windowed = false) :
    evalCondition c σ = evalCondition c (advanceWindows windowed σ schedule) :=
  evalCondition_stable_outside
    (advanceWindows_updatesOutside windowed σ schedule)
    (not_mentionsAny_forall absent)

/-- Consequently such a condition neither starts nor cancels during an advance,
so the runtime may skip it there exactly as it does at a sample. -/
theorem no_flip_during_advance
    {c : Condition} {σ : Assignment} {windowed : List Id}
    {schedule : List (Id → Id → Bool)}
    (absent : mentionsAny c windowed = false) :
    ¬ Starts c σ (advanceWindows windowed σ schedule) ∧
      ¬ Cancels c σ (advanceWindows windowed σ schedule) :=
  no_flip_outside (advanceWindows_updatesOutside windowed σ schedule) absent

/-- And no monitor is created during such an advance. -/
theorem startComposite_empty_during_advance
    {state : RuleState} {rules : List ConditionRule} {σ : Assignment}
    {windowed : List Id} {schedule : List (Id → Id → Bool)} {time : Time}
    (absent : ∀ rule ∈ rules, mentionsAny rule.condition windowed = false) :
    startComposite state rules σ (advanceWindows windowed σ schedule) time = [] :=
  startComposite_empty_outside
    (advanceWindows_updatesOutside windowed σ schedule) absent

/-! ### Monitor creation observes the pre-immediate state

The regression below distinguishes the two possible orders.  One duration rule
and one immediate rule share a condition and a source state.  Running monitor
reconciliation first creates the monitor and then lets the immediate rule move
the state; running the immediate rule first would move the state and leave the
guard of the duration rule unsatisfied, creating nothing. -/

private def orderCondition : Condition :=
  [{ member := 0, zone := 10, negated := true }]

private def orderDuration : ConditionRule :=
  { name := 0, subject := 0, region := 10, condition := orderCondition
    fromState := 0, toState := 2, duration := 2 }

private def orderImmediate : ConditionRule :=
  { name := 1, subject := 0, region := 10, condition := orderCondition
    fromState := 0, toState := 1, duration := 0 }

private def orderEnv : SignalEnv :=
  { durationRules := [orderDuration], immediateRules := [orderImmediate] }

private def orderConfig : SignalConfig :=
  { assignment := fun member zone => member == 0 && zone == 10
    states := fun _ => 0
    pending := []
    clock := 0 }

private def orderOutcome : SignalOutcome :=
  signalSample orderEnv orderConfig 0 (fun _ => false) 1

private def pendingCount : SignalOutcome → Nat
  | .ok config _ => config.pending.length
  | .error config => config.pending.length

private def subjectState : SignalOutcome → Id
  | .ok config _ => config.states 0
  | .error config => config.states 0

/-- The monitor exists *and* the immediate rule fired.  Only the documented
order produces both. -/
theorem monitor_creation_precedes_immediate_regression :
    pendingCount orderOutcome = 1 ∧ subjectState orderOutcome = 1 := by
  decide

end PulseFormal
