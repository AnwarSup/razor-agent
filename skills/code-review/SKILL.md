---
name: code-review
description: Systematic code review focusing on correctness, style, security, and performance
triggers: [review code, code review, audit code, check code quality, review pr, review pull request, lint review]
tags: [code, review, quality, security, performance, best-practices]
category: software-engineering
---

# Code Review Skill

## Purpose
Perform thorough code reviews covering correctness, security, style, and performance.

## Review Checklist

### Correctness
- Does the code do what it claims?
- Are edge cases handled?
- Are error paths covered?
- Is null/None handled safely?

### Security
- No hardcoded secrets or credentials
- Input validation and sanitization
- SQL injection / XSS prevention
- Proper authentication/authorization checks

### Performance
- No N+1 queries or unnecessary loops
- Appropriate data structures
- Memory leaks or resource leaks
- Caching opportunities identified

### Style & Maintainability
- Consistent naming conventions
- Clear function/variable names
- Appropriate comments (why, not what)
- DRY — no unnecessary duplication
- Single Responsibility Principle

## Output Format
Structure findings as:
1. **Critical** — must fix before merge
2. **Warning** — should fix, potential issues
3. **Suggestion** — improvements for readability/performance
4. **Praise** — well-written sections worth noting
