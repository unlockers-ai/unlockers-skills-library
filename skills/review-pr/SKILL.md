---
name: review-pr
description: Perform a comprehensive code review of branch or pull-request changes — bugs, design, security, test coverage. Use when you want a broad review rather than the focused testing/complexity passes.
args:
  - name: compare_ref
    description: "Branch to review, OR a PR/MR number (default: current branch). When a number is given, the source/target branches are resolved from the git platform."
    required: false
  - name: base_ref
    description: "Base branch to compare against (default: main)"
    required: false
  - name: report_path
    description: "Path the report must be written to, when a caller pins it (default: reviews/code-review-issues.md)"
    required: false
---

# Code Review Skill

Performs a comprehensive AI-powered code review of changes between refs.

## Process

1. **Read the rules first.** Your first action, before the diff or any file of the reviewed
   project, is to read the four `docs/` files below: **four reads in one message**, since none
   depends on another. All four, whatever the change contains. Do not choose by relevance: a
   diff with no test in it is where the testing rules matter most, and you cannot tell that a
   codebase is not hexagonal until you know what that means. Read each **to its last line**
   with your file-reading tool, no line range and no `head`: a document cut short loses the
   rules at its end without saying so. Paths are relative to this skill's directory. Knowing
   the topic is not knowing these rules: they record decisions you cannot guess.

   | File | What it settles |
   |------|-----------------|
   | [`../../docs/review-protocol.md`](../../docs/review-protocol.md) | Arguments, ref resolution, exhaustiveness, severity, report shape. Its § 4 *Be exhaustive* is mandatory; the lens step it refers to is step 3 below |
   | [`../../docs/code-design-rules.md`](../../docs/code-design-rules.md) | Types, functions, exceptions |
   | [`../../docs/testing-rules.md`](../../docs/testing-rules.md) | What a test must look like |
   | [`../../docs/hexagonal-architecture-rules.md`](../../docs/hexagonal-architecture-rules.md) | Where code goes. Apply it only if the codebase is actually hexagonal |
   | The reviewed project's conventions doc (`CLAUDE.md`, `AGENTS.md`, `CONTRIBUTING.md`), when it has one | What the project has already decided on purpose |

2. **Resolve refs and gather the diff** — per the protocol.

3. **Analyze changes.** Check every changed hunk twice:
   - against the *Review Criteria* below: bugs, security, design, test coverage, architecture;
   - against each rule of the documents of step 1, section by section. A finding that comes
     from a rule names it, so the author argues with a decision and not with a preference.
     A bug needs no rule.

4. **Categorize issues by severity** (Critical / Major / Minor — see criteria below).

5. **Confirm § 4 of the protocol is satisfied**, then **generate report** → `reviews/code-review-issues.md` with file locations, line numbers, clear
   problem descriptions, concrete fixes, and summary statistics.

For deeper focused passes, also run [`review-complexity`](../review-complexity/SKILL.md) and
[`review-testing`](../review-testing/SKILL.md).

## Review Criteria

### Critical Issues
- Logic errors and incorrect implementations
- Security vulnerabilities
- Breaking changes
- Missing error handling for critical paths
- Race conditions or concurrency bugs
- Resource leaks

### Major Issues
- Architecture violations (layering, dependency direction)
- Tight coupling between modules
- Missing abstractions
- Incomplete implementations
- Significant performance concerns
- Poor error-handling patterns

### Minor Issues
- Code duplication
- Dead code
- Inconsistent naming or patterns
- Test quality (missing tests, weak assertions)
- Missing documentation for complex logic
- Minor performance optimizations

## Exclusions

- Style/formatting (assumed handled by linters)
- Personal preferences without technical merit
- Issues already flagged by automated tools

## Output Format

The *Rules read* table proves step 1. Copy each heading from the file itself: a row you
cannot fill is a file you have not read, so go and read it before you finish. A report
without this table is incomplete.

```markdown
# Code Review Issues: branch-name

## Rules read
| Document | Its last `##` heading | Applied? |
|----------|-----------------------|----------|
| review-protocol.md | ... | yes |
| code-design-rules.md | ... | yes / no: why |
| testing-rules.md | ... | yes / no: why |
| hexagonal-architecture-rules.md | ... | yes / no: why |

## Critical Issues
### 1. Title
**Location:** path/to/file:123
**Issue:** Clear description
**Fix:** Concrete suggestion
**Rule:** document and section, when the finding comes from one

## Major Issues
...

## Minor Issues
...

## Summary
- X Critical, Y Major, Z Minor issues
- Overall assessment and recommendations
```

## Example Usage

```
review-pr              # Current branch vs main
review-pr feat/foo     # Specific branch
review-pr feat/foo dev # Different base
review-pr 3574         # PR/MR by number
```
