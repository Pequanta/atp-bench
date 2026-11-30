# Persistent ATP terminal workbench specification

**Proposed release.** Run `atp` from a terminal, type a theorem in ordinary language and read the answer there. The application owns setup, proof execution and continuity. A researcher can exit, come back later and pick up the same conversation. There is no application account, sign-in, browser, public URL or web server to configure.

Engine source references are relative to the `persistent-atp` repository at commit `cbab0f0ea234cbaff540f51cdc4751725681ecfb`.

## Two ways to run the same application

| Entry point | First use | Return to work |
|---|---|---|
| Standalone terminal application | Download the prebuilt `atp` release for the host and launch it. It creates a per-user data directory, installs its pinned private runtime once and starts a background process. Host Python, Lean, Rust, PostgreSQL and Docker installations are unnecessary for this path. | Run `atp` again from any directory. It attaches to the existing process or restarts it against the same data, then shows the most recent theorem and pending questions. |
| Docker Engine | Start the published release image as a named background container with a named data volume. The image contains the client and supervises the workbench, coordinator, storage and prover internally. Open its terminal prompt with `docker exec`. Docker Engine alone suffices on a supported platform. | Run the same `docker exec` command. Exiting the prompt leaves the container running. Recreating the container with the same volume restores the workspace and cached assets. |

The following illustrates the **proposed Docker release**. `ATP_IMAGE` stands for the exact published image reference supplied with that release. The first command runs once. The second opens a session whenever needed.

```sh
docker run -d --name persistent-atp --restart unless-stopped \
  --mount type=volume,source=persistent-atp-data,target=/var/lib/persistent-atp \
  "$ATP_IMAGE"
docker exec -it persistent-atp atp
```

**First-run behavior.** Show the supported platform, download size and required free disk space before fetching large assets. Prebuild the language runtimes, native libraries and prover in the release pipeline. Cache versioned assets once, resume interrupted initialization safely and reuse a healthy installation across sessions and theorem submissions. Store the journal, proof artifacts, task checkpoints, pending questions, internal credentials and model cache under the persistent data root. A second terminal attaches to the same workspace. Concurrent launches must start at most one backend per workspace.

**Local access.** On a standalone installation, connect over a private OS socket or named pipe accessible to the user who owns the workspace. In Docker, the client connects inside the container. Publish zero host ports. Generate internal service credentials during initialization and retain them on restart. The default fresh-install path must accept ordinary mathematical text without asking the researcher to register with a model provider or paste an API key. This requires a qualified, key-free intake and review option for a personal installation. A deployment with an already-configured provider can reuse it.

**Current implementation boundary.** The repository already has a persistent receiver, a managed Omega workflow and container initialization. Today's full deployment builds application images locally, uses a configured provider for live informal intake, and demonstrates submission through a one-shot acceptance client. The `atp` executable, standalone runtime bundle, combined Docker release image, key-free intake path and persistent terminal session service are proposed deliverables. The current native runtime targets Linux x86-64 with AES/SSE2. Each additional Docker or native platform needs a compatible tested build. Current commands (`pyproject.toml`) · Deployment (`deploy/README.md`) · Full Compose definition (`compose.full.yaml`) · Runtime manifest (`deploy/runtime-manifest.json`)

## Suggested repository layout

Create `atp-workbench` as a separate Git repository. For local development it can sit beside `persistent-atp` under `main_repo/`. The workbench owns the terminal experience, saved conversations, launcher and end-user releases. The engine repository owns Omega task execution, the receiver, CommitGate, verification, the public SDK and backend runtime artifacts. This lets a prompt or installer fix ship against the same tested engine release.

```text
main_repo/
├── persistent-atp/                 # Existing engine repository
└── atp-workbench/                  # Proposed application repository
    ├── pyproject.toml              # Application dependencies and atp entry point
    ├── src/atp_workbench/
    │   ├── cli.py                  # Terminal input, attachment and exit
    │   ├── render.py               # Human-readable progress, questions and proof results
    │   ├── protocol.py             # Private local requests, replies and events
    │   ├── service.py              # Long-lived session service
    │   ├── intake.py               # Literal input, interpretation and clarification
    │   ├── sessions.py             # Transcripts, decisions and durable delivery records
    │   ├── omega_channel.py        # Omega task delivery and receiver observations
    │   └── runtime.py              # First-run setup, process supervision and reattachment
    ├── deploy/
    │   ├── docker/                 # End-user image recipe and runtime packaging contract
    │   └── standalone/             # Per-platform release recipes
    └── tests/                      # Unit, contract and installed-application tests
```

**Integration contract.** Submit managed tasks over Omega’s channel and read status, events and proof evidence through the engine’s `persistent-atp-client` SDK. Intake may submit the spec for engine-side validation. If local preflight is needed, expose the canonical validator through the public contract. Keep changes that affect proof execution or soundness in the engine. Input validator (`src/omegaclaw/specification.py`) · Managed task channel (`src/omegaclaw/omega_plugin/persistent_atp_channel.py`) · Client SDK (`packages/persistent-atp-client/src/persistent_atp_client/client.py`)

**Release dependency.** Pin a compatible SDK wheel and immutable engine runtime artifacts in each application release. Have workbench CI build from a clean checkout of the app alone and exercise submission, detach and reattach against those pins. Document the managed task frame and acknowledgment format alongside the engine release so the two repositories can be upgraded independently. Researchers still install one executable or one Docker image.

**Installed data.** Keep writable state outside the source tree and release binaries. Use a per-user application data directory for standalone and the named volume mounted at `/var/lib/persistent-atp` for Docker. Place `workbench.sqlite3` there for conversation history, decisions and delivery records. Give Omega, the receiver, artifact storage, the provider and cached assets their own locations under that root. Session rows reference existing task and proof identities so the terminal can recover evidence from its owner.

**First implementation slice.** Register `atp = atp_workbench.cli:main` in the new application's `pyproject.toml`. Drive one submission through the existing managed task workflow, exit after “Saved,” and reopen it from a second terminal. Verify the same conversation, one task and one result.

## What the researcher sees

Illustrative session with a qualified prover and a successful independent replay:

```text
$ atp
Ready. Type a theorem or question.
> Prove that every proposition implies itself.
Saved. Checking that the formal statement matches your theorem.
> exit
Your work will continue in the background.

$ atp
Every proposition implies itself — proved.
Assume P holds. That assumption gives P directly, so P implies P.
Lean independently checked this proof.
> Show me the formal statement.
∀ P : Prop, P → P
```

| What someone types | Required behavior |
|---|---|
| “Prove …” followed by ordinary text, Unicode or LaTeX | Save the literal input and display the applicable time and search limits. Start automatically. If the proposition has materially different readings, ask one focused question, such as “Does n range over natural numbers or all integers?” Accept the answer in the same conversation. |
| “What happened?” or “Why did that tactic fail?” | Explain the latest confirmed result and any open obligation in ordinary language. Anchor explanations to the recorded attempt. “Show evidence” reveals the declaration, alignment, diagnostics or replay receipt. |
| “Try substituting zero for both variables.” | Record a suggestion for the selected theorem and obligation. Say when it will be applied, whether a previous attempt already tried it, or what blocks it. Ordinary discussion and inspection have read-only access to proof operations. |
| “Pause after this step”, “Resume” or “Stop this proof” | Apply the control to the selected investigation and report when it takes effect. If multiple theorems could be intended, ask which one by title. |
| “Show my earlier theorems” or “Open the implication proof” | List saved theorems by title with their outcomes and pending questions. Resume the selected conversation. Internal identifiers and evidence exports remain available on request. |
| `exit`, end of input or terminal disconnect | Detach the foreground client. The worker continues through completion, a required decision or a configured limit. Reopening a terminal requires no continuation prompt. |

Use the installation's default bounds for ordinary submissions. Display a clear reason for each stop. For example, “The search reached its limit. One goal remains open” should be followed by that goal. A missing provider or uncertain execution gets its own explanation. Keep operational state, mathematical outcome and the researcher's review visible as separate facts.

## Who owns each step

| Component | Responsibility |
|---|---|
| Terminal client **(new)** | Reads human input, restores the selected conversation, displays progress and evidence, and sends typed intents to the local service. Its lifetime is independent of proof execution. |
| Local workbench service **(new)** | Owns the local workspace, durable transcripts, decisions and intake. Hosts Omega's internal channel, delivers task messages, and observes receiver status. |
| Omega managed coordinator **(reuse and extend)** | Owns task sequencing, proof ownership and restart recovery. Extend its transitions for review, pause and resume. |
| Receiver, CommitGate and Lean **(reuse)** | Admit typed operations, check graph mutations, retain artifacts and independently replay claimed proofs. |
| Application supervisor **(package for each entry point)** | Initializes storage once, checks readiness and keeps services running after the prompt exits. Configure startup on host boot where supported. On next launch, recover saved work even when automatic startup was unavailable. |

The current deployed client demonstrates task submission and evidence collection. Reuse its protocol in the long-lived service along with the managed task workflow and SDK. Keep service credentials and fencing tokens internal. Deployed task client (`src/omegaclaw/container_acceptance.py`) · Managed task workflow (`src/omegaclaw/frameworks/tasks.py`) · Public client (`packages/persistent-atp-client/src/persistent_atp_client/client.py`)

## What the system supplies

**Submitting a theorem authorizes one investigation under the displayed limits.** The task must be able to reach its next decision or outcome from persisted records alone. A fresh service process with an empty chat history must be able to explain what it will do next and why.

| Input needed | Authoritative source | If it is missing or stale |
|---|---|---|
| Meaning of the theorem | Literal submission, attached definitions and answers for this version. Intake records which words or answers support each inferred domain, assumption and target. | Ask the researcher about the specific ambiguity. Preserve every requested conclusion. |
| Execution settings | The local workspace supplies the allowed deployment, environment and verification policy. The selected preset supplies cycle, research and time limits. Record the resolved values at submission. | Recheck transient readiness automatically. Name the failing component and offer its diagnostic in the terminal if configuration needs repair. |
| Task identity and commands | The workbench assigns the durable conversation, request and channel identities. Omega binds the resulting proof and prepares the SDK operation for each step. On follow-up, the service retrieves the complete committed spec and resolves `proof_id`, `expected_revision` and `expected_theorem_hash`. | Reobserve the original request or ask for review of a changed target. The user never has to find or paste an ID. |
| Input for the next worker | The receiver selects eligible work. Its context compiler binds the selected move, committed revision and lease to the goal, dependencies, relevant attempts and diagnostic artifacts. Retain the packet digest and selection manifest so the researcher can inspect what the worker saw. | On stale authority, discard the dispatch and reselect within the original allowance. Missing required evidence blocks that step with a diagnostic. |
| What happened last | Omega's saved step, the receiver's operation observation and the revision-bound audit and export. Each pending step identifies the operation, decision, retry time or deadline that will wake it. | Reattach by the saved identity. A lost acknowledgment alone cannot justify another search or replay. |

The receiver already has a validated worker handoff with the proof, selected move, base revision, fencing token, context packet and digest. Pass proof commands through the managed task channel and typed SDK. Keep user questions in the workbench discussion so asking for an explanation cannot wake an ordinary Omega agent with proof tools. Compiled dispatch (`src/context_compiler/dispatch.py`) · Context compiler guide (`src/context_compiler/README.md`) · Omega channel (`src/omegaclaw/omega_plugin/persistent_atp_channel.py`)

## Automatic execution

1. **Prepare the input.** Save the literal submission before attempting interpretation. Extract the theorem, definitions, assumptions, quantifier domains, allowed background, and targets. Add the workspace verification policy to complete the seven fields the receiver requires. Keep explicit and inferred mathematical content distinguishable. Never add a hypothesis to make a goal provable. Validate the resulting spec with the existing parser. A draft with missing essential information goes to the conversation as a pending question. Input contract (`src/omegaclaw/specification.py`)
2. **Admit one task.** Resolve the workspace, configured backend, capabilities, readiness, environment, policy limits, and deadline. Persist the exact spec, task envelope, and delivery identity before sending. Show the selected profile, including whether the workspace is scripted or can perform independent replay. If a required service is warming up, defer and recheck within the original deadline. Report a persistent configuration failure in the conversation with a concrete recovery action.
3. **Formalize and review.** Let configured intake generate Lean and the independent alignment reviewer compare it with the intended statement. Material ambiguity, changed quantifiers, a weakened target, or a requested human checkpoint stops admission to search. Display the exact difference or reviewer question. A recorded answer wakes the owner automatically. A substantive correction returns to formalization and alignment. Implement the review checkpoint at the receiver's admission boundary because today's proof cycle can formalize, review, and search in one call. Intake workflow (`src/omegaclaw/intake_runtime.py`)
4. **Search and refine.** The coordinator starts bounded search, observes completion, and uses a recorded obstruction to request research when authorized. Where the deployment supports it, the existing bounded refinement workflow can formalize a candidate, check it independently, and retry the parent with the verified lemma. Preserve candidate and parent outcomes separately. Respect the deployed policy for candidate counts, attempts, and budgets. An identical exhausted search is insufficient reason to dispatch again. Bounded workflow (`src/omegaclaw/bounded_runtime.py`)
5. **Settle and report.** Collect authoritative status, audit, and export for the same proof and revision. Check artifact hashes and bind each explanation to its evidence. Show the strongest mathematical conclusion, the last open obligation or obstruction, resources spent, and whether remote execution has settled. Mark missing evidence explicitly and retain the available report. Persist the result before printing it or notifying a connected terminal. Export validation (`src/omegaclaw/export.py`) · Evidence reporting (`src/omegaclaw/evidence_report.py`)

### What wakes the workflow

| Event | Owner and next action |
|---|---|
| Submission committed | The workbench intake worker picks up the saved draft, validates the spec and either opens a decision or queues the managed frame. A service startup scan also picks up undelivered work. |
| Managed frame accepted | Omega's heartbeat advances the saved task through creation or attachment and prepares the next typed call. Choose the ordinary cycle or an advertised bounded refinement policy once per task. The receiver owns the steps inside an admitted composite operation. |
| Receiver operation changes | Omega observes the saved operation. A settled result advances its workflow. An active operation schedules another observation. An ambiguous delivery triggers lookup or supported reconciliation against the existing identity. A missed event is recovered by polling. |
| Decision answered or Resume selected | The workbench records the intent and wakes the owner. The owner rechecks the subject version, proof ownership, remaining allowance and deadline before dispatch. Answers received while paused are saved for resume. |
| Limit reached, stop requested or component unavailable | Close admission to new mathematical work on that task as required. Continue bounded observation and evidence collection for admitted work. A recoverable outage gets a timed retry. For a persistent failure, save the last confirmed revision, observation time, cause and available recovery action. |

Check pause, stop, pending review and deadline at the same serialized boundary that reserves the next step. If a step already won that race, show it as in flight and name the next pause boundary. On recovery, service pending controls before reserving more work. A returning terminal reads the latest snapshot and events and has no role in dispatch.

The proposed task deadline starts at durable user submission. The current Omega envelope accepts a relative `timeout_seconds` and starts its clock when it accepts the frame. Extend managed intake to accept a fixed expiry and use the earlier of that expiry and its local limit. Persist this value before the first send. A delayed first delivery, a clarification, a pause or a restart must not renew the allowance. Observation and final reporting use the coordinator's separate finalization window. Task admission and deadlines (`src/omegaclaw/frameworks/tasks.py`)

## Human decisions and continuation

| Trigger | System response |
|---|---|
| The statement is ambiguous, or the researcher selected review before search | Open one durable decision with the exact text, declaration when available, relevant differences, and answer options. **Confirm intent** records the semantic judgment. Formal search still requires accepted exact alignment under the receiver's configured review policy. |
| A hint arrives during execution | Save it immediately and identify the active attempt. Apply it at the next supported, settled boundary within the authorized scope. If the suggested action needs a new attempt or more resources, show the plan and its limits for approval. |
| The researcher changes a definition, assumption, or conclusion | Preserve the original result. Create a linked theorem version with a new canonical spec and proof ID for the changed target. Offer a side-by-side diff. Each version has its own alignment and proof evidence. |
| The researcher pauses, resumes or stops | **Pause after this step** prevents dispatch after the indicated boundary. If an admitted composite operation has no finer checkpoint, show that the pause takes effect after that operation. **Resume** wakes the same owner with the remaining allowance. **Stop** prevents new work and requests cancellation where supported. Until the receiver establishes settlement, display “Stopping” or “Settlement unknown.” |
| Limits are spent or time expires | Publish the reached result. **Start follow-up** shows the change in strategy or allowance. After approval, the service recovers the complete committed spec, proof ID, current revision, and target hash and creates a new bounded intent on the same proof. Prior reservations and evidence remain attributable to the earlier task. |

Every actionable decision records its local workspace and session of origin, stable decision ID, decision version, permitted choices, and subject binding. For a draft, bind its version and spec hash. For an existing proof, also bind the proof ID, expected revision, target hash, and applicable declaration, source, and environment. Use an atomic version check when recording the answer. A stale answer returns the changed statement or evidence for review. A duplicate answer with the same identity returns the original disposition. Expired tasks cannot acquire fresh execution time from a late answer.

For example, after a functional-equation search stops, the researcher can select the open goal and write “Try substituting zero for both variables.” The terminal names the affected goal and proposed step. Once submitted, the service retrieves the pinned statement and prior attempt itself. The resulting timeline entry links the hint to the actual attempt, records which obligations it discharged, and leaves the others visible. The researcher can detach at any point after submission.

## Local service and persistence contract

Expose a private request/response and event interface between terminal and service. The human-facing interface is plain text. The client handles request identities, versions, cursors and structured payloads internally.

| Internal operation | Contract |
|---|---|
| Submit | Accept literal text, optional context, resolved limits and review preference. In one transaction save the theorem version, transcript entry, request ID and queued delivery before replying “Saved.” |
| List, open, observe | Return workspace-local history or a snapshot with the latest revision, active task, remaining limits, next expected event, outstanding decisions and event cursor. Return snapshot and cursor from the same consistent read. Replay subsequent events on reconnect, or refresh the snapshot after cursor expiry. |
| Ask, suggest, answer | Explanations cite collected evidence. Store suggestions and clarification answers against their exact subjects. Acknowledge receipt separately from their eventual application. |
| Pause, resume, stop, follow up | Validate the expected version, ownership, actual capability and remaining allowance before admission. Send a human-readable disposition. Reject a requested review-before-search mode before admitting work when the receiver cannot enforce that checkpoint. |
| Inspect evidence | Resolve the selected theorem's revision and content hash. Print human-readable evidence by default and write a structured export to a local file on explicit request. |

Persist the prepared client request identity before sending it. If the connection drops while submitting, recover that identity and query or resend it. Deduplicate retries within the workspace. A repeated ID with changed content or a stale decision returns a conflict and the current subject. A saved intent and its outbox record are atomic. New events and their corresponding conversation state are also atomic. This lets a second terminal reconnect or answer a pending decision without duplicating proof work.

For “For every proposition P, P implies P,” intake resolves the domain of P to `Prop` and includes the independent replay policy. Send the validated spec and limits through the existing `persistent_atp_task` channel field. Bind the resulting proof to the saved conversation once creation settles. The user can ask for the exact declaration at any point after it becomes available. Complete example spec (`fixtures/proof_probe/implication.json`) · Deployed frame construction (`src/omegaclaw/container_acceptance.py`)

Store transcripts, immutable input versions, decisions, task mappings and channel delivery records as application data. The coordinator retains prepared requests, deadlines and operation references. The receiver owns committed mathematical facts and artifacts. Any decision that changes proof state goes through a typed, revision-bound operation and CommitGate.

Use one durable Omega channel namespace per configured coordinator. Assign monotonic inbound sequence numbers, resend outstanding frames on reconnect, and deduplicate final replies by `client_seq` before acknowledging them. Correlate each frame to its intended task and proof even when several theorems are running. Expose the coordinator's durable task-to-proof binding to the workbench as soon as creation settles. Terminal event cursors are independent of Omega channel sequences. Channel implementation (`src/omegaclaw/omega_plugin/persistent_atp_channel.py`)

On process restart, recover the outstanding intake drafts, decisions, channel deliveries, task ownership, and SDK observations. Reconcile ambiguous admission with the same prepared request. Preserve the original deadline and resource reservation. If execution or replay delivery is uncertain, reattach and reconcile using advertised controls. If automatic recovery ends with settlement or replay evidence missing, keep conflicting work on hold and explain the unresolved operation in the saved conversation. Other theorems continue. Restoring the researcher session and restoring a prover's internal search frontier are different capabilities. Advertise frontier continuation only when the provider supports it. Recovery contract (`README.md#durable-coordinator-tasks`)

## How to present validation

Always expose three independently sourced fields. **Execution** reports running, settled, or unknown, with its reason. **Mathematical outcome** identifies the exact target and its receiver-reported proof status. **Researcher review** records pending, accepted, or changes requested for the selected version. A researcher review, completed operation, heuristic score, closed child goal, or agent summary cannot set the parent's verified status.

Use **Lean-verified** for a claim only when the gate has accepted exact statement alignment and independent replay bound to the intended declaration and environment, under production policy including rejection of `sorry`. Show stale bindings when dependencies or environment change. Show failed tactics with diagnostics and all mandatory child obligations. A replay-pending witness displays **Candidate proof · awaiting replay**. If a parent and a candidate both exhaust their search budgets, report **Unverified · search budget exhausted**, show both attempts, and let the researcher suggest the next lemma in the same conversation. Soundness gate tests (`src/commit_gate/tests/test_soundness_gates.py`)

## Delivery order

1. **Run and return.** Ship the terminal client, persistent local service and packaged launch paths. Demonstrate first launch, natural-language submission, plain-text results, detach, reattach and reboot recovery.
2. **Review and steer.** Implement the receiver-backed review checkpoint, targeted guidance and pause/resume/stop semantics. Expose controls supported end to end. The SDK already defines decision and guidance types, while the receiver currently rejects decision answers and in-place budget amendment. A bounded follow-up can use the existing attachment semantics. Receiver controls (`src/omegaclaw/receiver.py`) · SDK models (`packages/persistent-atp-client/src/persistent_atp_client/models.py`)
3. **Qualify each distribution.** Run the cases below against real persistent installations. Record supported platforms, first-download size, disk use and startup time for each published release. Require native Lean evidence for the verified case.

## Release acceptance

| Scenario | Observable pass condition |
|---|---|
| Clean terminal installation | On a supported clean host, launch the prebuilt application from an ordinary terminal with Docker and the development toolchain absent. Reach the prompt, submit a theorem and read the result. Count zero application logins, browser launches, provider registrations, manual dependency installs and source builds. |
| Docker Engine installation | Run the release image with the named volume and enter the prompt using Docker Engine alone. Verify zero published host ports. Complete the same interaction, remove and recreate the container with its volume retained, and recover the transcript, proof and evidence. |
| Return without repeating setup | Exit immediately after the app says “Saved.” From a new terminal, reopen the workspace and find the same investigation. Submit a second theorem. No dependency download or setup question repeats for an intact installation. |
| Restart and uncertain delivery | Restart before the first frame is accepted, during a search, and after a lost final acknowledgment. Show the last confirmed progress, retain identities and deadlines, and reconcile the original operation. No duplicate search, replay or budget spend. An expired task starts zero new searches. |
| Unambiguous and ambiguous input | A qualified backend independently replays the implication proof. For a theorem with an ambiguous domain, ask the question in the terminal, accept a text answer and continue. Optional review-before-search admits zero searches before the recorded review. |
| Inspection and steering | Ask about a failed tactic and get its diagnostic with zero new searches. A targeted hint or review answer from two terminals applies once to the intended version. A changed theorem gets a linked version and fresh alignment. |
| Outcome and control | Distinguish a verified theorem, a verified child with an open parent, exhaustion, unavailable services and unknown settlement. Exit leaves work running, pause takes effect at its reported boundary, and stop reports settlement only when the receiver confirms it. A scripted profile cannot report Lean verification. |

The release is complete when a researcher can open a terminal, ask a mathematical question, leave while it runs and later read or steer the result using ordinary language. Both launch paths must satisfy this interaction from the same installation across repeated sessions.
