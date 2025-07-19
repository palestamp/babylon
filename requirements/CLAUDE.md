# EARS - Easy Approach to Requirements Syntax

This folder contains feature requirements written using the EARS (Easy Approach to Requirements Syntax) methodology.

## What is EARS?

EARS is a structured approach to writing natural language requirements that are clear, concise, unambiguous, and testable. Developed at Rolls-Royce in 2009, EARS "gently constrains" natural language using keywords and templates while maintaining readability.

## EARS Patterns and Templates

### 1. Ubiquitous Requirements
Always active requirements with no preconditions or triggers.
```
Template: The <system name> shall <system response>
Example: The mobile phone shall have a mass of less than 200 grams.
```

### 2. State-Driven Requirements
Requirements active only when specific conditions are met.
```
Template: While <precondition(s)>, the <system name> shall <system response>
Example: While there is no card in the ATM, the ATM shall display 'insert card to begin'.
```

### 3. Event-Driven Requirements
Requirements triggered by specific events.
```
Template: When <trigger>, the <system name> shall <system response>
Example: When 'mute' is selected, the laptop shall suppress all audio output.
```

### 4. Optional Feature Requirements
Requirements for optional system features.
```
Template: Where <feature is included>, the <system name> shall <system response>
Example: Where the car has a sunroof, the car shall have a sunroof control panel.
```

### 5. Unwanted Behavior Requirements
Requirements handling error conditions or unwanted states.
```
Template: If <trigger>, then the <system name> shall <system response>
Example: If an invalid credit card number is entered, then the website shall display 're-enter credit card details'.
```

### 6. Complex Requirements
Requirements combining multiple conditions and triggers.
```
Template: While <precondition(s)>, when <trigger>, the <system name> shall <system response>
Example: While the aircraft is on ground, when reverse thrust is commanded, the engine control system shall enable reverse thrust.
```

## Basic Syntax Rules

- **Zero or many** preconditions (using "While")
- **Zero or one** trigger (using "When")
- **One** system name
- **One or many** system responses

## Guidelines for Feature Requirements Files

When creating feature requirement files in this folder:

1. **File Naming**: Use descriptive names like `book-management.md`, `price-tracking.md`, etc.
2. **Structure**: Group related requirements by feature area
3. **Consistency**: Use the same system name throughout (e.g., "Babylon", "the system", "the application")
4. **Clarity**: Each requirement should be independently testable
5. **Completeness**: Cover normal operation, edge cases, and error conditions

## Example Feature File Structure

```markdown
# Feature Name Requirements

## Functional Requirements

### [Requirement Category]

REQ-001: The Babylon system shall [requirement text].

REQ-002: When [trigger], the Babylon system shall [response].

## Non-Functional Requirements

REQ-NF-001: The Babylon system shall [performance/quality requirement].
```

This approach ensures that all feature requirements are written in a consistent, clear, and testable format that supports effective development and testing processes.

Document also must track which features are already implemented and suggest Agent to /compact context window after each successfully implemented REC.