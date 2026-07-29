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

def signalSample
    (env : SignalEnv) (x : SignalConfig) (m : Id) (bits : Id → Bool)
    (time : Time) : SignalOutcome :=
  if time < x.clock then
    .error x
  else
    let preImmediate :=
      applyDueConditionMonitors x.states env.durationRules (due x.pending time)
    let σ := x.assignment
    let σ' := updateMember σ m bits
    .ok
      { assignment := σ'
        states := applyCompositeImmediates preImmediate env.immediateRules σ σ'
        pending :=
          cancelComposite (remaining x.pending time) env.durationRules σ σ' ++
            startComposite preImmediate env.durationRules σ σ' time
        clock := time }
      (dueEvents x.pending time)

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

theorem signalSample_backwards_atomic
    (env : SignalEnv) (x : SignalConfig) (m : Id) (bits : Id → Bool)
    (time : Time) (backwards : time < x.clock) :
    signalSample env x m bits time = .error x := by
  simp [signalSample, backwards]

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

end PulseFormal
