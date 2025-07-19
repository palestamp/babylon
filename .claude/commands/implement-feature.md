---
allowed-tools: Bash(git *:*), Read(*), Edit(*), MultiEdit(*), Write(*), Grep(*), Glob(*), LS(*), TodoWrite(*), Task(*)
description: Implement a feature based on an EARS specification file
---

## Context

**PRIMARY OBJECTIVE:** Implement a feature from an EARS specification file (provided as parameter).

**CRITICAL CONSTRAINTS:**
- NEVER proceed if git status shows uncommitted changes
- ALWAYS validate EARS spec exists and is readable before starting
- FAIL FAST on any validation errors - do not attempt workarounds

**Current State Check:**
- Git status: !`git status`
- Current branch: !`git branch --show-current` 
- Latest commits: !`git log --oneline -5`
- Master sync status: !`git fetch origin && git status`

## EXECUTION PHASES (Execute in strict order - DO NOT skip phases)

### PHASE 1: VALIDATION (MANDATORY - STOP if any step fails)
**Validation Checklist - Each step must PASS:**
- [ ] Git status is clean (no uncommitted changes)
- [ ] Currently on master/main branch
- [ ] Local master is up-to-date with origin
- [ ] EARS specification file exists and is readable
- [ ] Test suite passes (run existing tests)

**If ANY validation fails:** STOP and request user intervention.

### PHASE 2: SPECIFICATION ANALYSIS (Focus on requirements only)
**Parse ONLY the EARS specification file - ignore all other context:**
- Read the provided EARS specification file path
- Extract numbered requirements (REQ-001, REQ-002, etc.) 
- Identify critical dependencies between requirements
- Create TodoWrite list with ONLY requirements from the spec

**Output:** TodoWrite list with requirements EXACTLY as written in EARS spec.

### PHASE 3: BRANCH CREATION
- Create feature branch with name format: `feature/[requirement-name]`
- Switch to new branch
- Confirm branch creation with `git branch --show-current`

### PHASE 4: IMPLEMENTATION (One requirement at a time)
**For EACH requirement in TodoWrite list:**

**Step 1:** Mark requirement as `in_progress` in TodoWrite
**Step 2:** Implement ONLY that requirement - ignore other context
**Step 3:** Test implementation (run tests, verify functionality)
**Step 4:** Commit with message: `"Implement [REQ-XXX]: [requirement title]"`
**Step 5:** Mark requirement as `completed` in TodoWrite
**Step 6:** Move to next requirement

**CRITICAL:** Complete each requirement fully before starting the next one.

### PHASE 5: FINAL VALIDATION
**Complete this checklist - ALL items must pass:**
- [ ] All TodoWrite requirements marked as `completed`
- [ ] All tests pass (run full test suite)
- [ ] No linting/type errors
- [ ] All commits reference specific EARS requirements
- [ ] Feature works as described in EARS spec

### PHASE 6: DELIVERY
- Create pull request with title: `"Implement [Feature Name] - [EARS file name]"`
- Update EARS specification Status field to "Implemented"
- Provide summary: "Implemented X requirements from [EARS file path]"  

## EXECUTION CONSTRAINTS (Prevent prompt engineering pitfalls)

**Context Poisoning Prevention:**
- NEVER reference information from previous conversations
- ALWAYS read EARS spec fresh for each requirement
- NEVER assume code structure - always verify with Read/Grep tools
- If EARS spec conflicts with observed code, STOP and request clarification

**Context Distraction Prevention:**
- Focus ONLY on current requirement being implemented
- Ignore implementation guidelines during Phase 4 execution
- Reference ONLY the EARS spec content for implementation decisions
- Limit context to current requirement + immediate codebase verification

**Context Confusion Prevention:**
- Parse EARS requirements in strict order (REQ-001, REQ-002, etc.)
- Implement ONE requirement at a time - do not batch or optimize
- Ignore any contradictory advice in this prompt during implementation
- Trust EARS spec over general software practices when they conflict

**Context Clash Prevention:**
- If EARS spec contradicts existing code patterns, prioritize EARS spec
- If tools conflict (e.g., lint vs spec requirements), implement spec first
- Never modify EARS requirements to fit tools - request clarification instead

## ERROR HANDLING

**If EARS spec file not found:** STOP - do not create or assume content
**If git validation fails:** STOP - request user fix git state  
**If tests fail during validation:** STOP - request user fix tests
**If requirement is ambiguous:** STOP - request clarification
**If implementation conflicts with spec:** STOP - request guidance

**NEVER:**
- Proceed with assumptions
- Modify requirements to fit implementation
- Skip validation steps
- Implement multiple requirements simultaneously

## Usage:
`/implement-feature requirements/feature-name.md`

Where the parameter is the path to the EARS specification file to implement.

## Example:
`/implement-feature requirements/reading-review-functionality.md`