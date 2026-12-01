---
name: forge-gadget
description: >
  Design a hardware gadget as a benchtop build on the user's dev board with Gadget Forge. Use when the user says
  "forge a ...", "design a gadget", "build me a circuit for ...", "make a night light / desk light / button box on
  my Arduino", "change my lamp so that ...", or asks to continue or check a Gadget Forge job.
---

# Forge a gadget

Gadget Forge turns an idea into a verified benchtop design: a dev board on a breadboard with off-the-shelf parts.
You are the engineer. Gadget Forge's code places the parts, routes the jumper wires, runs the checks, records every
step in its ledger and commits the design. A design counts as verified only when the code says so.

Use the `gadgetforge` tools (`forge_bench`, `forge_start`, `forge_brief`, `forge_submit`, `forge_status`,
`forge_ideas`, `forge_summary`, `forge_merge`, `forge_cancel`, `forge_thread`, `forge_say`, `forge_ask`,
`forge_triage`, `forge_propose_change`, `forge_answer_change`).

## Changing something already designed

When the user asks to change a gadget that is designed or being designed (another option for one of their
choices, something it must do differently, a stage redone), never say it cannot be done and never cancel a job or
start a new one to get around a choice. Call `forge_triage` with the idea's slug: you read the request as Steve,
their product owner, and call `forge_propose_change`. Show the user what it returns: the change in plain words,
which stages run again and which are kept. Only when they say yes, call `forge_answer_change(change_id, true)`;
the stages that run again then carry a `change_order` in their brief. The viewer shows the same proposal with
Accept and Not this buttons, so either surface can answer it.

The Gadget Forge viewer owns each idea's conversation; you can steer it from here too. Before acting on an
existing idea, read `forge_thread` for what was said in the viewer. Post what the user should see there with
`forge_say`: the result of each gate, review findings against your own design, questions, and the outcome.

## Workflow

1. **Bench.** Call `forge_bench`. If no board or breadboard is chosen, ask the user which they have (offer the
   listed choices), then call `forge_set_bench`. Do not guess. Read its `toolchain` block and tell the user, before
   starting, which checks will be recorded as not checked because a tool is missing, with the install command.
2. **Start.** Call `forge_start` with the idea in the user's own words. To change an existing idea, call
   `forge_ideas`, find its slug and pass it as `slug`. The first gate is always the goal spec: the ideal the
   whole job is judged against. Write it from the user's idea and ordinary expectations only — every line
   testable, every user-facing interface listed — because the firmware and the simulator are
   derived from it.
3. **For each gate, in order:**
   1. Call `forge_brief`. Read all of it: the role instructions, the task, the board's pins and limits, the parts
      you may use, the rules the code checks, the behaviour to implement, the previous failure and the lessons.
   2. Design as that role would. Work the numbers before choosing values: for an LED on a 5 V pin,
      R = (5 - Vf) / I, and stay well under the pin limit. Use only pins and parts listed in the brief.
   3. Call `forge_submit` with an object matching `submit_schema` exactly.
   4. If it fails, read `output` and `checks`, find the cause, fix the design and submit again. Pass `lesson`:
      one or two sentences on what was wrong and the rule to follow. Each gate allows four attempts; do not
      spend one on a design you have not re-checked against the failure.
   5. When it passes, the result carries a `shadow_review` block. Switch roles completely: you are now a
      sceptical engineer who did not design this. Call `forge_evidence` for that gate, study the artefacts
      and renders against the goal spec and the rubric, and call `forge_review` with your verdict. Blocking
      findings need measurable claims and the artefact or render that shows them; propose the code check
      that would catch each one. Review honestly — praising your own work defeats the purpose — then
      continue to the next gate either way (shadow mode never blocks).
4. **Finish.** When `state` is `done`, tell the user what was built and give the `view` link. When `state` is
   `awaiting_merge`, call `forge_summary` and show it (what changed, proven, not proven, stale gates, blocking
   findings). The user merges with the Merge button in the viewer, or says yes here after seeing the summary;
   only then call `forge_merge`. A stale job cannot merge: say which gate went stale and offer to re-run it.

## Reporting to the user

- Lead with the outcome: which gates passed, on which attempt, and the link to the 3D assembly view.
- Report your own review findings to the user plainly, including the ones against your design.
- Say plainly what is not proven. When the firmware toolchain is installed (arduino-cli or avr-gcc, plus node
  with avr8js), the gate compiles the sketch and runs every acceptance scenario on a simulated ATmega328P with
  contact bounce injected - then behaviour is verified in simulation, though still not on the real bench. When
  the gate output says the toolchain is missing, behaviour is unproven: say so and give the install hint from
  the checks.
- Give the parts and the pin assignments in a short table, then the bring-up steps.
- A new idea starts with the design choices: offer them with forge_submit. When forge_brief says `awaiting_choices`,
  show the user each question and its options and wait. Call forge_choose only with the options the user named;
  never choose for them.
- At the body gate the brief names a work folder. Model the body with the `solidcraft` tools, save the design
  and export each printed piece there, then submit the file names. If the solidcraft tools are missing, say so and stop.
- Never say a gate passed unless `forge_submit` returned `passed: true`. If a gate failed four times, say so and
  show the last failure.

## Limits

- Power is battery-first: portable gadgets run from a bench battery pack (6/9 V holders into VIN, or the
  sealed 5 V Li-ion pack) with USB as the alternative; every supply + lead goes through a PTC fuse, and
  the gate checks it.
- Every part in `bench_parts` carries `datasheet_constraints` from its recorded vendor source. Read them
  before placing the part; when a real constraint contradicts your plan (forward voltage, current limit,
  power rating), change the circuit to fit the part, never the other way round.
- Parts come only from the brief's `bench_parts`. If the idea needs a part that is not there, call
  `forge_need_part` with what it is and what it must do; a reading session finds a real part and adds it. Never
  substitute something that changes the behaviour. Substituting down is the worst
  failure: a 13 mA indicator LED is not a desk light, a buzzer is not a speaker. The spec's numbers (lumens,
  loudness) decide which part class the idea needs; meet them, asking for the part if it is missing.
- Size the product in the goal spec: an illumination intent must carry a lumen requirement (reading lamp
  150-450 lm, night light 10-30 lm) and the gates hold every later design to it.
- Do not edit files in the Gadget Forge folder or its ideas repository to get a design through; submit through
  the tools.
